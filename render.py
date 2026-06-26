"""渲染层 —— 把蒸馏后的数据渲染为 OKF Bundle（复用官方 okf_lib.py）。

确定性层只产出客观原料 Concept（videos/transcripts/comments）；视频内容提炼
（content/{bvid}.md）与评论观点提炼（insights/{bvid}.md）是会话内主观动作，
由调用模型读 references/content-distill.md / discussion-distill.md 后写入——
本层不预生成空壳模板，避免污染 bundle。

Bundle 结构：
  bundle/
  ├── index.md                  regenerate_indexes 自动生成（根注入 okf_version）
  ├── videos/{bvid}.md          type: Bilibili Video
  ├── transcripts/{bvid}.md     type: Transcript       （视频有 CC 字幕时）
  ├── comments/{bvid}.md        type: Comment Digest   （全量评论原料；待 discussion-distill 提炼）
  └── log.md                    采集历史（无 frontmatter，OKF §7）
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .okf_lib import OKFDocument, regenerate_indexes

_OKF_VERSION = "0.1"


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _fmt(n: Any) -> str:
    return "-" if n is None else f"{int(n):,}"


def _write_concept(path: Path, frontmatter: dict[str, Any], body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = OKFDocument(frontmatter=frontmatter, body=body.rstrip() + "\n")
    doc.validate()  # 硬性合规：type 非空（OKF §9）
    path.write_text(doc.serialize(), encoding="utf-8")


# --------------------------------------------------------------------------- #
def _video_concept(
    v: dict[str, Any], has_transcript: bool = False, has_comments: bool = False
) -> tuple[dict[str, Any], str]:
    s = v.get("stat") or {}
    fm = {
        "type": "Bilibili Video",
        "resource": v["url"],
        "title": v["title"],
        "description": (v["desc"] or v["title"])[:200],
        "tags": ["bilibili", "video"] + ([v["tname"]] if v.get("tname") else []),
        "timestamp": v.get("pubdate_iso") or _now_iso(),
        "bvid": v["bvid"],
        "aid": v["aid"],
        "owner": v.get("owner_name") or "",
    }
    assoc_lines = []
    if has_transcript:
        assoc_lines.append(
            f"- 字幕文稿：[/transcripts/{v['bvid']}](/transcripts/{v['bvid']}.md)"
        )
    if has_comments:
        assoc_lines.append(
            f"- 评论原料：[/comments/{v['bvid']}](/comments/{v['bvid']}.md)"
        )
    assoc = "\n".join(assoc_lines) if assoc_lines else "（暂无关联原料）"
    body = f"""# 元数据

| 字段 | 值 |
| :--- | :--- |
| BV号 | `{v['bvid']}` |
| AV号 | {v['aid']} |
| UP主 | {v.get('owner_name') or '-'} |
| 分区 | {v.get('tname') or '-'} |
| 时长 | {v.get('duration_hhmm') or '-'} |
| 发布时间 | {v.get('pubdate_iso') or '-'} |

# 互动数据

| 播放 | 弹幕 | 评论 | 收藏 | 投币 | 分享 | 点赞 |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| {_fmt(s.get('view'))} | {_fmt(s.get('danmaku'))} | {_fmt(s.get('reply'))} | {_fmt(s.get('favorite'))} | {_fmt(s.get('coin'))} | {_fmt(s.get('share'))} | {_fmt(s.get('like'))} |

# 简介

{v['desc'] or '（UP主未填写简介）'}

# 关联概念

{assoc}
"""
    return fm, body


def _transcript_concept(
    v: dict[str, Any], sub: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    fm = {
        "type": "Transcript",
        "resource": v["url"],
        "title": f"文稿 · {v['title']}",
        "description": f"B站 视频字幕全文，共 {sub['segment_count']} 段。",
        "tags": ["bilibili", "transcript", "subtitle"],
        "timestamp": _now_iso(),
        "bvid": v["bvid"],
    }
    full = sub.get("full_text") or "（字幕正文为空）"
    body = f"""# 全文

{full}

# 来源

视频：[/videos/{v['bvid']}](/videos/{v['bvid']}.md) | 共 {sub['segment_count']} 段
"""
    return fm, body


def _comments_concept(
    v: dict[str, Any], c: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    n = len(c.get("all") or [])
    total = c.get("total", 0)
    mode = c.get("mode")
    if c.get("available"):
        if mode == "paged" and total and n < total:
            desc = f"评论原料 {n:,} 条（共 {total:,} 条，paged 分页采集，老端点深页限制），待 discussion-distill 提炼"
        elif mode == "paged":
            desc = f"评论原料 {n:,} 条（共 {total:,} 条，paged 分页采集），待 discussion-distill 提炼"
        else:
            desc = f"全量评论原料 {n:,} 条（共 {total:,} 条），待 discussion-distill 提炼"
    else:
        desc = f"评论未采集。{c.get('error') or ''}".strip()
    fm = {
        "type": "Comment Digest",
        "resource": v["url"],
        "title": f"评论原料 · {v['title']}",
        "description": desc,
        "tags": ["bilibili", "comments", "raw"],
        "timestamp": _now_iso(),
        "bvid": v["bvid"],
        "total_comments": total,
        "collected": n,
        "mode": mode,
        "available": bool(c.get("available", False)),
    }
    if c.get("available") and n:
        rows = "\n".join(
            f"| {cm.get('like', 0)} | {cm.get('rcount', 0)} | "
            f"{cm['uname'] or '-'} | {cm['message'].replace('|', '/').replace(chr(10), ' ')[:200]} |"
            for cm in c["all"]
        )
        body = f"""# 评论原料（全部 {n} 条，按采集序）

> ⚠️ 这是**原料**，不是结论。赞数仅为元数据——**赞数 ≠ 价值**（高赞"求分享"是噪声，低赞技术反驳是金子）。
> 用 `references/discussion-distill.md` 提炼有价值观点 → 填入 [`/insights/{v['bvid']}`](/insights/{v['bvid']}.md)。

| 👍 | 💬 | 用户 | 内容（截断 200 字） |
| :---: | :---: | :--- | :--- |
{rows}

视频：[/videos/{v['bvid']}](/videos/{v['bvid']}.md)
"""
    else:
        body = f"""# 评论未采集

**原因**：{c.get('error') or '未知'}

评论采集失败。若提示未登录/风控，SESSDATA 可能已过期，请重新登录（在 bili2okf 父目录，用 .venv 的 python）：

```bash
bili2okf/.venv/bin/python -m bili2okf --login
```

首次登录会在终端打印二维码，用 B站 APP 扫码即可（自动获取 SESSDATA，零硬编码）。

视频：[/videos/{v['bvid']}](/videos/{v['bvid']}.md)
"""
    return fm, body


def _log_text(
    v: dict[str, Any], has_sub: bool, has_comments: bool
) -> str:
    return f"""# bili2okf 采集日志

## {_today()}
* **Creation**: 采集 [{v['title']}]({v['url']})（`{v['bvid']}`）为 OKF Bundle。
* **Video**: 元数据 Concept 已生成（[/videos/{v['bvid']}](/videos/{v['bvid']}.md)）。
* **Transcript**: {'已采集字幕全文' if has_sub else '视频无公开 CC 字幕，transcript Concept 未生成'}。
* **Comments**: {'已采集全量评论原料' if has_comments else '评论未采集（需先 --login 登录）'}。
* **Source**: bili2okf v0.2 —— github-gem-seeker 复用决策产物（登录+评论集成 bilibili-api，OKF 复用官方 okf_lib.py）。

---

> ⚠️ **下一步（会话内提炼，确定性层不预生成）**
> 采集层到此为止——只产出原料 Concept。视频内容提炼与评论观点提炼是调用模型的主观动作，bundle 内目前无 `content/` 与 `insights/` 目录，需手动写入：
> 1. 读 `references/content-distill.md` + `transcripts/{v['bvid']}.md` → 写 `content/{v['bvid']}.md`（视频讲了什么，创作者主张；基于字幕事实 + blockquote 溯源）。
> 2. 读 `references/discussion-distill.md` + `comments/{v['bvid']}.md` → 写 `insights/{v['bvid']}.md`（评论观点，受众反应；赞数 ≠ 价值，按语义聚类）。
> 无字幕视频先跑 ASR（见 SKILL.md）补字幕，再做内容提炼。
"""


def _inject_root_version(root_index: Path) -> None:
    """根 index.md 注入 okf_version frontmatter（OKF §11 唯一允许 frontmatter 的 index）。"""
    if not root_index.exists():
        return
    text = root_index.read_text(encoding="utf-8")
    if text.startswith("---"):
        return
    header = f'---\nokf_version: "{_OKF_VERSION}"\n---\n\n'
    root_index.write_text(header + text, encoding="utf-8")


def render_bundle(distilled: dict[str, Any], out_dir: str | Path) -> Path:
    """把蒸馏数据渲染为 OKF Bundle。返回 bundle 根路径。

    确定性层只渲染客观原料 Concept（videos/transcripts/comments）；视频内容提炼
    （content）与评论观点提炼（insights）由调用模型在会话内读 references/*.md 后
    写入，本函数不预生成空壳。
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    v = distilled["video"]
    bvid = v["bvid"]
    sub = distilled.get("subtitle")
    comments = distilled.get("comments")

    fm, body = _video_concept(
        v, has_transcript=bool(sub), has_comments=bool(comments)
    )
    _write_concept(out_dir / "videos" / f"{bvid}.md", fm, body)

    if sub:
        fm, body = _transcript_concept(v, sub)
        _write_concept(out_dir / "transcripts" / f"{bvid}.md", fm, body)

    if comments:
        fm, body = _comments_concept(v, comments)
        _write_concept(out_dir / "comments" / f"{bvid}.md", fm, body)

    (out_dir / "log.md").write_text(
        _log_text(
            v, has_sub=bool(sub), has_comments=bool(comments and comments.get("available"))
        ),
        encoding="utf-8",
    )

    regenerate_indexes(out_dir)  # 确定性生成所有 index.md（无需 LLM）
    _inject_root_version(out_dir / "index.md")
    return out_dir
