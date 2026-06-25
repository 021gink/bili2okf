"""bili2okf search 模块:用 bilibili-api 的 search 接口搜 B站视频。

纯确定性(不调 LLM)。返回清洗后的候选列表(空 bvid 已过滤),供会话内 Claude
用 references/search-distill.md 重排选"最契合"视频。search 结果**不进 OKF Bundle**
——这是发现层,选中后用 `bili2okf <bvid>` 走萃取流程才产 Bundle。

免登录:bilibili-api.search.search_by_type 处理 wbi 签名,无 412 风控。
设计对齐 fetch.py 的 _classify_error / error_kind / dict 骨架思路。

返回(对齐 fetch 的 dict 骨架风格):
  {
    "results": [{...清洗后候选...}],          # 已过滤空 bvid
    "total": numResults,                       # 注意:B站恒返回 1000(推荐流),不当命中信号
    "fetched": bool,
    "query", "order", "page", "page_size",
    "error", "error_kind",                     # param_error(-400)/fetch_error(网络)
    "suggest_keyword", "rec_reason",           # 非空=B站推荐流结果,重排时降权
  }
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

from bilibili_api import search as search_api
from bilibili_api.search import OrderVideo, SearchObjectType

_EM_RE = re.compile(r"</?em[^>]*>")


def _strip_em(s: str) -> str:
    """去掉 B站搜索高亮的 <em> 标签（含带属性的，如 <em class="keyword">）。"""
    return _EM_RE.sub("", s) if s else s


def _parse_duration(s: Any) -> Optional[int]:
    """'H:MM:SS' / 'MM:SS' / 'SS' → 秒;空/异常 → None。"""
    if not s:
        return None
    try:
        parts = [int(x) for x in str(s).split(":")]
    except (ValueError, AttributeError):
        return None
    total = 0
    for p in parts:
        total = total * 60 + p
    return total


def _iso(ts: Any) -> Optional[str]:
    """unix 秒 → ISO8601(UTC);无效 → None。"""
    if not ts:
        return None
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
    except (ValueError, OSError, OverflowError, TypeError):
        return None


def _fix_pic(pic: str) -> Optional[str]:
    """补 https: 前缀(B站返回 //i0.hdslb.com/...)。"""
    if not pic:
        return None
    if pic.startswith("//"):
        return "https:" + pic
    return pic


def _classify_error(e: BaseException) -> str:
    """对齐 fetch._classify_error。-400(参数错:空词/page_size 越界)→ param_error;否则 fetch_error。
    str(e) 自身可能抛(如 aiohttp 某些异常路径),用 repr 兜底——否则在 except 体内二次抛 RuntimeError
    会逃出 search_videos 的 except Exception 兜底,导致 CLI 崩溃而非降级返回。"""
    try:
        msg = str(e)
    except Exception:
        msg = repr(e)
    if getattr(e, "code", None) == -400 or "-400" in msg:
        return "param_error"
    return "fetch_error"


def _clean_candidate(raw: dict) -> Optional[dict]:
    """清洗一条搜索结果。bvid 为空(付费课/直播/推荐插入行,实测 ~15%)→ None(调用方过滤)。"""
    bvid = (raw.get("bvid") or "").strip()
    if not bvid:
        return None
    title_raw = raw.get("title") or ""
    return {
        "bvid": bvid,
        "aid": raw.get("aid"),
        "title": _strip_em(title_raw),
        "title_raw": title_raw,
        "desc": raw.get("description") or "",  # description 有效;desc 字段实测恒空
        "author": raw.get("author") or "",
        "mid": raw.get("mid"),
        "play": raw.get("play") or 0,
        "like": raw.get("like") or 0,
        "favorites": raw.get("favorites") or 0,
        "video_review": raw.get("video_review") or 0,  # 弹幕数
        "review": raw.get("review") or 0,              # 评论数
        "duration_seconds": _parse_duration(raw.get("duration")),
        "duration_raw": raw.get("duration") or "",
        "pubdate_iso": _iso(raw.get("pubdate")),
        "pic": _fix_pic(raw.get("pic")),
        "tag": raw.get("tag") or "",
        "typeid": raw.get("typeid"),
        "typename": raw.get("typename") or "",
        "url": f"https://www.bilibili.com/video/{bvid}",
    }


async def search_videos(
    keyword: str,
    order: OrderVideo = OrderVideo.TOTALRANK,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    """搜 B站视频。返回 dict(results 已过滤空 bvid)。

    order: OrderVideo.TOTALRANK(综合)/CLICK(播放)/PUBDATE(最新)/SCORES/STOW/DM
    page_size 实测 ≤50 安全,>50(如 100)抛 ResponseCodeException(-400)。
    """
    out = {
        "results": [],
        "total": 0,
        "fetched": False,
        "query": keyword,
        "order": getattr(order, "name", str(order)),
        "page": page,
        "page_size": page_size,
        "error": None,
        "error_kind": None,
        "suggest_keyword": "",
        "rec_reason": "",
    }
    if not (keyword and keyword.strip()):
        out["error"] = "空关键词"
        out["error_kind"] = "param_error"
        return out
    try:
        res = await search_api.search_by_type(
            keyword=keyword,
            search_type=SearchObjectType.VIDEO,
            order_type=order,
            page=page,
            page_size=page_size,
        )
    except Exception as e:  # noqa: BLE001 — 网络层统一兜底
        try:
            out["error"] = str(e)[:200]
        except Exception:
            out["error"] = repr(e)[:200]  # 异常 __str__ 自抛时(如 aiohttp 某些路径),repr 兜底
        out["error_kind"] = _classify_error(e)
        return out

    raw_list = (res or {}).get("result") or []
    out["results"] = [c for c in (_clean_candidate(x) for x in raw_list) if c]
    out["total"] = (res or {}).get("numResults") or 0
    out["fetched"] = True
    out["suggest_keyword"] = (res or {}).get("suggest_keyword") or ""
    out["rec_reason"] = (res or {}).get("rec_reason") or ""
    return out
