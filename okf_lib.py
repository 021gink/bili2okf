"""Open Knowledge Format (OKF) core library — vendor-neutral, dependency-light.

Ports the document/paths/index logic from the OKF reference implementation
(Google Cloud `knowledge-catalog`) with the Google ADK / Gemini / BigQuery
pieces removed. The only third-party dependency is PyYAML.

Implements OKF v0.1 (see SPEC.md):
  - parse / serialize concept documents (YAML frontmatter + markdown body)
  - conformance validation
  - concept-id <-> path mapping
  - deterministic index.md regeneration (no LLM required)

Usable as a library or via the sibling CLIs (okf_validate.py, okf_index.py,
okf_visualize.py).
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

# Per SPEC §9 (Conformance), the only hard requirement is a parseable
# frontmatter block containing a non-empty `type`. The remaining keys are
# "recommended" (§4.1); we surface them as warnings, never errors.
REQUIRED_FRONTMATTER_KEYS = ("type",)
RECOMMENDED_FRONTMATTER_KEYS = ("title", "description", "timestamp")

# Reserved filenames (SPEC §3.1) — never treated as concept documents.
RESERVED_FILENAMES = ("index.md", "log.md")

_FRONTMATTER_DELIM = "---"
_INDEX_FILE = "index.md"

# Preferred frontmatter key ordering when serializing (SPEC §4.1 priority).
_PREFERRED_KEY_ORDER = ("type", "resource", "title", "description", "tags", "timestamp")

_SEGMENT_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*")


class OKFDocumentError(ValueError):
    """Raised when a document cannot be parsed or fails hard validation."""


# --------------------------------------------------------------------------- #
# Concept documents
# --------------------------------------------------------------------------- #
@dataclass
class OKFDocument:
    """A single OKF concept: YAML frontmatter + markdown body."""

    frontmatter: Dict[str, Any] = field(default_factory=dict)
    body: str = ""

    @classmethod
    def parse(cls, text: str) -> "OKFDocument":
        lines = text.splitlines()
        if not lines or lines[0].strip() != _FRONTMATTER_DELIM:
            # No frontmatter block — treat the whole file as body.
            return cls(frontmatter={}, body=text)

        end_idx = None
        for i in range(1, len(lines)):
            if lines[i].strip() == _FRONTMATTER_DELIM:
                end_idx = i
                break
        if end_idx is None:
            raise OKFDocumentError("Unterminated YAML frontmatter block")

        fm_text = "\n".join(lines[1:end_idx])
        try:
            fm = yaml.safe_load(fm_text) or {}
        except yaml.YAMLError as e:
            raise OKFDocumentError(f"Invalid YAML in frontmatter: {e}") from e
        if not isinstance(fm, dict):
            raise OKFDocumentError("Frontmatter must be a YAML mapping")

        body = "\n".join(lines[end_idx + 1:])
        if body.startswith("\n"):
            body = body[1:]
        return cls(frontmatter=fm, body=body)

    def serialize(self) -> str:
        fm = reorder_frontmatter(self.frontmatter)
        fm_text = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True).rstrip()
        body = self.body if self.body.endswith("\n") else self.body + "\n"
        return f"{_FRONTMATTER_DELIM}\n{fm_text}\n{_FRONTMATTER_DELIM}\n\n{body}"

    def validate(self) -> None:
        """Raise OKFDocumentError if the document is non-conformant (hard rules)."""
        missing = [k for k in REQUIRED_FRONTMATTER_KEYS if not self.frontmatter.get(k)]
        if missing:
            raise OKFDocumentError(
                f"Missing required frontmatter keys: {', '.join(missing)}"
            )

    def warnings(self) -> List[str]:
        """Soft (non-fatal) guidance issues — missing recommended fields."""
        out: List[str] = []
        for k in RECOMMENDED_FRONTMATTER_KEYS:
            if not self.frontmatter.get(k):
                out.append(f"missing recommended frontmatter key: {k}")
        return out


def reorder_frontmatter(fm: Dict[str, Any]) -> Dict[str, Any]:
    ordered: Dict[str, Any] = {}
    for key in _PREFERRED_KEY_ORDER:
        if key in fm:
            ordered[key] = fm[key]
    for key, value in fm.items():
        if key not in ordered:
            ordered[key] = value
    return ordered


# --------------------------------------------------------------------------- #
# Concept ids <-> paths  (SPEC §2: concept id = file path minus .md)
# --------------------------------------------------------------------------- #
def _validate_segment(seg: str) -> None:
    if not _SEGMENT_RE.fullmatch(seg):
        raise ValueError(f"Invalid concept id segment: {seg!r}")


def parse_concept_id(s: str) -> Tuple[str, ...]:
    parts = tuple(p for p in s.split("/") if p)
    if not parts:
        raise ValueError(f"Empty concept id: {s!r}")
    for p in parts:
        _validate_segment(p)
    return parts


def concept_id_to_path(bundle_root: Path, concept_id: Tuple[str, ...]) -> Path:
    if not concept_id:
        raise ValueError("concept_id must have at least one segment")
    for seg in concept_id:
        _validate_segment(seg)
    *dirs, name = concept_id
    return bundle_root.joinpath(*dirs, f"{name}.md")


def path_to_concept_id(bundle_root: Path, path: Path) -> str:
    rel = path.relative_to(bundle_root).with_suffix("")
    return "/".join(rel.parts)


def is_reserved(path: Path) -> bool:
    return path.name in RESERVED_FILENAMES


# --------------------------------------------------------------------------- #
# Bundle traversal
# --------------------------------------------------------------------------- #
def iter_concept_files(bundle_root: Path) -> List[Path]:
    """All non-reserved .md files under the bundle, sorted."""
    return sorted(
        p
        for p in bundle_root.rglob("*.md")
        if not is_reserved(p)
    )


def load_doc(path: Path) -> Optional[OKFDocument]:
    try:
        return OKFDocument.parse(path.read_text(encoding="utf-8"))
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# Index regeneration (deterministic — no LLM)  (SPEC §6)
# --------------------------------------------------------------------------- #
def _build_index_text(entries: List[Tuple[str, str, str, str]]) -> str:
    # entries: (type, title, relative_link, description)
    grouped: Dict[str, List[Tuple[str, str, str]]] = defaultdict(list)
    for typ, title, link, desc in entries:
        grouped[typ or "Other"].append((title, link, desc))

    sections: List[str] = []
    for typ in sorted(grouped):
        lines = [f"# {typ}", ""]
        for title, link, desc in sorted(grouped[typ], key=lambda e: e[0].lower()):
            suffix = f" - {desc}" if desc else ""
            lines.append(f"* [{title}]({link}){suffix}")
        sections.append("\n".join(lines))
    return "\n\n".join(sections) + "\n"


def _directories_to_index(bundle_root: Path) -> List[Path]:
    dirs = {bundle_root}
    for md in bundle_root.rglob("*.md"):
        cur = md.parent
        while True:
            dirs.add(cur)
            if cur == bundle_root:
                break
            cur = cur.parent
    return sorted(dirs)


def _synthesize_dir_description(children: List[Tuple[str, str]]) -> str:
    """Deterministic directory summary (replaces the reference Gemini call)."""
    if not children:
        return ""
    titles = ", ".join(t for t, _ in children if t) or "no titled entries"
    return f"{len(children)} entries: {titles}."


def regenerate_indexes(bundle_root: Path) -> List[Path]:
    """(Re)write index.md in every directory of the bundle. Returns paths written."""
    bundle_root = Path(bundle_root)
    written: List[Path] = []
    if not bundle_root.exists():
        return written

    # Deepest directories first so child descriptions exist before parents.
    directories = sorted(
        _directories_to_index(bundle_root),
        key=lambda p: (-len(p.relative_to(bundle_root).parts), str(p)),
    )

    dir_descriptions: Dict[Path, str] = {}

    for directory in directories:
        entries: List[Tuple[str, str, str, str]] = []

        for child in sorted(directory.iterdir()):
            if child.name == _INDEX_FILE:
                continue
            if child.is_file() and child.suffix == ".md":
                if child.name in RESERVED_FILENAMES:
                    continue
                doc = load_doc(child)
                if doc is None:
                    continue
                fm = doc.frontmatter
                title = str(fm.get("title") or child.stem)
                desc = str(fm.get("description") or "")
                typ = str(fm.get("type") or "")
                entries.append((typ, title, child.name, desc))
            elif child.is_dir():
                desc = dir_descriptions.get(child, "")
                entries.append(
                    ("Subdirectories", child.name, f"{child.name}/{_INDEX_FILE}", desc)
                )

        if not entries:
            continue

        index_path = directory / _INDEX_FILE
        index_path.write_text(_build_index_text(entries), encoding="utf-8")
        written.append(index_path)

        if directory == bundle_root:
            continue

        pairs = [(title, desc) for _, title, _, desc in entries]
        if len(pairs) == 1 and pairs[0][1]:
            dir_descriptions[directory] = pairs[0][1]
        else:
            dir_descriptions[directory] = _synthesize_dir_description(pairs)

    return written
