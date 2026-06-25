"""渲染层 —— 把蒸馏后的数据渲染为 OKF Bundle（复用官方 okf_lib.py）。

Bundle 结构：
  bundle/
  ├── index.md                  regenerate_indexes 自动生成（根注入 okf_version）
  ├── videos/{bvid}.md          type: Bilibili Video
  ├── transcripts/{bvid}.md     type: Transcript       （视频有 CC 字幕时）
  ├── comments/{bvid}.md        type: Comment Digest   （全量评论原料；待 discussion-distill 提炼）
  ├── insights/{bvid}.md        type: Discussion Insights（模板，由 Claude 会话填充）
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
    v: dict[str, Any], has_transcript: bool = True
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
    assoc_lines = [
        f"- 视频内容：[/content/{v['bvid']}](/content/{v['bvid']}.md)",
        f"- 讨论洞察：[/insights/{v['bvid']}](/insights/{v['bvid']}.md)",
        f"- 评论原料：[/comments/{v['bvid']}](/comments/{v['bvid']}.md)",
    ]
    if has_transcript:
        assoc_lines.insert(
            0, f"- 字幕文稿：[/transcripts/{v['bvid']}](/transcripts/{v['bvid']}.md)"
        )
    assoc = "\n".join(assoc_lines)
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

评论采集失败。若提示未登录/风控，SESSDATA 可能已过期，请重新登录：

```bash
python3 -m bili2okf --login
```

首次登录会在终端打印二维码，用 B站 APP 扫码即可（自动获取 SESSDATA，零硬编码）。

视频：[/videos/{v['bvid']}](/videos/{v['bvid']}.md)
"""
    return fm, body


def _insights_concept(
    v: dict[str, Any], c: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    """讨论洞察模板——由 Claude 会话用 references/discussion-distill.md 填充。"""
    n = len(c.get("all") or [])
    fm = {
        "type": "Discussion Insights",
        "resource": v["url"],
        "title": f"讨论洞察 · {v['title']}",
        "description": f"由 Claude 用 discussion-distill 从 {n} 条评论原料提炼的有价值观点（赞数≠价值）",
        "tags": ["bilibili", "insights", "distilled"],
        "timestamp": _now_iso(),
        "bvid": v["bvid"],
        "status": "pending",
    }
    body = f"""# 讨论洞察（待提炼）

> **状态：待提炼**。这是模板，由 Claude 会话用 `references/discussion-distill.md` 填充下方"提炼区"。

## 提炼流程

1. 读原料：[/comments/{v['bvid']}](/comments/{v['bvid']}.md)（全部 {n} 条评论）
2. 读视频上下文：[/videos/{v['bvid']}](/videos/{v['bvid']}.md)
3. 按 prompt 的 4 步提炼：理解视频 → 观点图谱 → 主题聚类 → 中文穴居人压缩
4. 用提炼结果**替换**下方"提炼区"

## 核心原则

**赞数 ≠ 价值**。删除"求分享/已三连/纯表情"噪声（哪怕高赞），保留高密度观点（哪怕 0 赞），让分歧（A 主张 X → B 反驳 Y）显式。

## 提炼区

<!-- Claude：在此按主题分组输出提炼观点，删除本注释与下方"_（待提炼）_" -->

_（待提炼）_

---
视频：[/videos/{v['bvid']}](/videos/{v['bvid']}.md) | 原料：[/comments/{v['bvid']}](/comments/{v['bvid']}.md)
"""
    return fm, body


def _content_concept(
    v: dict[str, Any], has_subtitle: bool
) -> tuple[dict[str, Any], str]:
    """视频内容知识文档模板——由 Claude 会话用 references/content-distill.md 填充。

    与 _insights_concept 互补：insights 提炼评论观点（受众），
    content 提炼视频本身讲了什么（创作者主张）——两者合起来才是完整的视频知识文档。
    """
    status = "pending" if has_subtitle else "no-subtitle"
    desc = (
        f"由 Claude 用 content-distill 从字幕提炼的视频内容知识文档（类 wiki）"
        if has_subtitle
        else "无字幕（待 ASR 补字幕后再用 content-distill 提炼）"
    )
    fm = {
        "type": "Video Content",
        "resource": v["url"],
        "title": f"视频内容 · {v['title']}",
        "description": desc,
        "tags": ["bilibili", "content", "distilled"],
        "timestamp": _now_iso(),
        "bvid": v["bvid"],
        "status": status,
    }
    sub_hint = (
        f"读字幕：[/transcripts/{v['bvid']}](/transcripts/{v['bvid']}.md) + 视频上下文：[/videos/{v['bvid']}](/videos/{v['bvid']}.md)"
        if has_subtitle
        else "⚠ 视频无 CC 字幕且 ASR 未跑。先跑 ASR 补字幕（见 SKILL.md 阶段3 / bili2okf/asr.py），再用 content-distill 提炼。"
    )
    body = f"""# 视频内容知识文档（待提炼）

> **状态：{"待提炼" if has_subtitle else "无字幕，待 ASR"}**。这是模板，由 Claude 会话用 `references/content-distill.md` 填充下方"提炼区"。
> 与讨论洞察（[/insights/{v['bvid']}](/insights/{v['bvid']}.md)）互补：这里提炼**视频本身讲了什么**（创作者主张），那里提炼**观众评论观点**（受众反应）。

## 提炼流程

1. {sub_hint}
2. 按 prompt 的 4 步提炼：通读建立认知 → 抽核心结构（论点/要点/实体/数据/边界）→ 溯源引用（防脑补）→ 中文穴居人压缩
3. 用提炼结果**替换**下方"提炼区"

## 核心铁律

**基于字幕事实，不脑补**。只从字幕提取；字幕没说的标「UP 主未明说」或「待验证」。每个核心论点至少 1 条字幕原文 blockquote（逐字，带时间戳 `[mm:ss]`），防转述失真。**时间轴可定位**（关键要点带时间戳）。**压缩但保密度**（数字/专有名词/链接原样，宁可密集不过度概括）。

## 提炼区

<!-- Claude：在此按 content-distill 模板输出（一句话定性/核心论点带 blockquote/关键要点带时间戳/实体清单/适用边界/待验证），删除本注释与下方占位 -->

_（{"待提炼" if has_subtitle else "无字幕，内容提炼不可用——需先 ASR 补字幕"}）_

---
视频：[/videos/{v['bvid']}](/videos/{v['bvid']}.md) | 字幕：[/transcripts/{v['bvid']}](/transcripts/{v['bvid']}.md) | 评论观点：[/insights/{v['bvid']}](/insights/{v['bvid']}.md)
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
* **Comments**: {'已采集全量评论原料（待 discussion-distill 提炼）' if has_comments else '评论未采集（需先 --login 登录）'}。
* **Insights**: 讨论洞察模板已生成（[/insights/{v['bvid']}](/insights/{v['bvid']}.md)），待 Claude 会话用 references/discussion-distill.md 提炼填充。
* **Content**: 视频内容知识文档模板已生成（[/content/{v['bvid']}](/content/{v['bvid']}.md)），待 Claude 会话用 references/content-distill.md 从字幕提炼填充（无字幕则需先 ASR）。
* **Source**: bili2okf v0.2 —— github-gem-seeker 复用决策产物（登录+评论集成 bilibili-api，OKF 复用官方 okf_lib.py）。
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
    """把蒸馏数据渲染为 OKF Bundle。返回 bundle 根路径。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    v = distilled["video"]
    bvid = v["bvid"]
    sub = distilled.get("subtitle")
    comments = distilled["comments"]

    fm, body = _video_concept(v, has_transcript=bool(sub))
    _write_concept(out_dir / "videos" / f"{bvid}.md", fm, body)

    if sub:
        fm, body = _transcript_concept(v, sub)
        _write_concept(out_dir / "transcripts" / f"{bvid}.md", fm, body)

    fm, body = _comments_concept(v, comments)
    _write_concept(out_dir / "comments" / f"{bvid}.md", fm, body)

    fm, body = _insights_concept(v, comments)
    _write_concept(out_dir / "insights" / f"{bvid}.md", fm, body)

    fm, body = _content_concept(v, has_subtitle=bool(sub))
    _write_concept(out_dir / "content" / f"{bvid}.md", fm, body)

    (out_dir / "log.md").write_text(
        _log_text(v, has_sub=bool(sub), has_comments=bool(comments.get("available"))),
        encoding="utf-8",
    )

    regenerate_indexes(out_dir)  # 确定性生成所有 index.md（无需 LLM）
    _inject_root_version(out_dir / "index.md")
    return out_dir
