#!/usr/bin/env python3
"""OKF Bundle 验证器:检查 bundle 目录合规性(每个 Concept 有非空 type,OKF §9 硬要求)。

用法:
  bili2okf/.venv/bin/python bili2okf/tools/okf_validate.py okf_bundle/        # 验证（用 venv python，含 yaml）
  bili2okf/.venv/bin/python bili2okf/tools/okf_validate.py okf_bundle/ --strict

替代此前 SKILL.md / README 引用但仓库中不存在的 okf_validate.py(L5 文档修复)。
与 render 内部的 OKFDocument.validate() 互补:那个在写入时校验单个 Concept,
本脚本在写入后校验整个 bundle 目录(命令行可调,供 verify_pipeline / CI 用)。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml


def validate(bundle_dir: str | Path, strict: bool = False) -> int:
    bundle = Path(bundle_dir)
    if not bundle.is_dir():
        print(f"❌ 不是目录: {bundle}", file=sys.stderr)
        return 2

    md_files = sorted(
        p for p in bundle.rglob("*.md") if p.name not in ("index.md", "log.md")
    )
    errors: list[str] = []
    for md in md_files:
        text = md.read_text(encoding="utf-8")
        rel = md.relative_to(bundle)
        if not text.startswith("---"):
            errors.append(f"{rel}: 无 frontmatter")
            continue
        end = text.find("---", 3)
        if end < 0:
            errors.append(f"{rel}: frontmatter 未闭合")
            continue
        fm = yaml.safe_load(text[3:end]) or {}
        if not fm.get("type"):
            errors.append(f"{rel}: type 缺失/空(OKF §9 硬要求)")

    print(f"检查 {len(md_files)} 个 Concept")
    if errors:
        print(f"❌ {len(errors)} 处不合规:")
        for e in errors:
            print(f"  - {e}")
        return 1
    print(f"✅ conformant (OKF v0.1): 全部 {len(md_files)} 个 Concept 合规")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="OKF Bundle 验证器")
    ap.add_argument("bundle", help="OKF bundle 目录")
    ap.add_argument("--strict", action="store_true", help="严格模式(预留扩展)")
    args = ap.parse_args()
    return validate(args.bundle, args.strict)


if __name__ == "__main__":
    sys.exit(main())
