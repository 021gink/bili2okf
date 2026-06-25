"""蒸馏层 —— 把 fetch 的原始数据结构化为供 render 用的价值切片。

确定性规则（不调用 LLM）：
  - 评论保留全部（去重去空）作为 Claude 提炼原料——赞数 ≠ 价值，不按赞排序截断
  - 字幕保留全文 + 时间轴段；无字幕时标记不可用
  - 时长/时间转人类可读
主观价值判断（讨论观点提炼）由 Claude 会话用 references/discussion-distill.md 完成。
"""

from __future__ import annotations

import time
from typing import Any


def _hms(seconds: int | None) -> str:
    if not seconds:
        return ""
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _iso(ts: int | None) -> str:
    if not ts:
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(ts)))


def distill_video(meta: dict[str, Any]) -> dict[str, Any]:
    stat = meta.get("stat") or {}
    return {
        "bvid": meta["bvid"],
        "aid": meta["aid"],
        "title": meta["title"],
        "desc": meta["desc"],
        "owner_name": meta.get("owner_name"),
        "owner_mid": meta.get("owner_mid"),
        "url": meta["url"],
        "pic": meta.get("pic"),
        "duration_hhmm": _hms(meta.get("duration")),
        "pubdate_iso": _iso(meta.get("pubdate")),
        "tid": meta.get("tid"),
        "tname": meta.get("tname"),
        "stat": {
            "view": stat.get("view"),
            "danmaku": stat.get("danmaku"),
            "reply": stat.get("reply"),
            "favorite": stat.get("favorite"),
            "coin": stat.get("coin"),
            "share": stat.get("share"),
            "like": stat.get("like"),
        },
    }


def distill_subtitle(sub: dict[str, Any] | None) -> dict[str, Any] | None:
    if not sub or "error" in sub or not sub.get("segments"):
        return None
    segs = sub["segments"]
    return {
        "segment_count": len(segs),
        "full_text": sub.get("full_text", ""),
        "segments": segs,
    }


def distill_comments(comments: dict[str, Any]) -> dict[str, Any]:
    """评论蒸馏：保留全部（去重去空）作为 Claude 提炼原料。

    赞数 ≠ 价值——不按赞排序截断；保持采集顺序，让 Claude 看到讨论流。
    主观价值判断（观点提炼）由 references/discussion-distill.md 在会话内完成。
    """
    if not comments.get("fetched"):
        return {
            "available": False,
            "total": comments.get("total", 0),
            "error": comments.get("error"),
            "mode": comments.get("mode"),
            "all": [],
        }
    items = comments.get("comments") or []
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for c in items:
        msg = (c.get("message") or "").strip()
        if not msg or msg in seen:
            continue
        seen.add(msg)
        uniq.append({**c, "message": msg[:2000]})
    return {
        "available": True,
        "total": comments.get("total", 0),
        "error": None,
        "mode": comments.get("mode"),
        "all": uniq,
    }
