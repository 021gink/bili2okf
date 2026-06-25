"""B站 采集层。

视频元数据 / 字幕：免认证接口，纯标准库 HTTP（简单稳定，无需登录态）。
全量评论：集成 bilibili-api（github-gem-seeker 复用决策）——库处理 wbi/buvid/pagination。
  优先 get_comments（pn 分页, 可靠）；该端点失败才 fallback get_comments_lazy
  （offset 链表, 全量但部分环境被 412 风控, 且其 412 会连带风控紧随其后的 paged）。

接口能力（本环境实测）：
  view            视频元数据/简介/封面/stat/subtitle 列表   免认证 ✓
  subtitle        字幕正文 JSON                              免认证 ✓
  reply(wbi/main) 评论                                       需登录态（auth.qr_login 自动获取）
"""

from __future__ import annotations

import asyncio
import json
import urllib.parse
import urllib.request
from typing import Optional

from bilibili_api.utils.network import Credential

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
BASE = "https://api.bilibili.com"
TIMEOUT = 12


def _get(path: str, params: dict | None = None) -> dict:
    qs = "?" + urllib.parse.urlencode(params) if params else ""
    headers = {
        "User-Agent": UA,
        "Referer": "https://www.bilibili.com/",
        "Accept": "application/json, text/plain, */*",
    }
    req = urllib.request.Request(BASE + path + qs, headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_video_meta(bvid: str) -> dict:
    """视频元数据（view 接口，免认证）。失败抛 RuntimeError。"""
    d = _get("/x/web-interface/view", {"bvid": bvid})
    if d.get("code") != 0:
        raise RuntimeError(
            f"view 接口失败: code={d.get('code')} {d.get('message')}"
        )
    data = d["data"]
    subs = [
        {
            "lan": s.get("lan"),
            "lan_doc": s.get("lan_doc"),
            "subtitle_url": (s.get("subtitle_url") or "").strip(),
        }
        for s in (data.get("subtitle") or {}).get("list") or []
    ]
    return {
        "bvid": bvid,
        "aid": data["aid"],
        "cid": data["cid"],
        "title": data.get("title", ""),
        "desc": data.get("desc") or "",
        "owner_name": (data.get("owner") or {}).get("name"),
        "owner_mid": (data.get("owner") or {}).get("mid"),
        "pic": data.get("pic"),
        "pubdate": data.get("pubdate"),
        "duration": data.get("duration"),
        "tid": data.get("tid"),
        "tname": data.get("tname"),
        "stat": data.get("stat") or {},
        "subtitle_list": subs,
        "url": f"https://www.bilibili.com/video/{bvid}",
    }


def fetch_subtitle(subtitle_url: str) -> Optional[dict]:
    """下载字幕正文。返回 {segments, full_text}，失败/无字幕返回 None 或 {error}。"""
    if not subtitle_url:
        return None
    url = subtitle_url
    if url.startswith("//"):
        url = "https:" + url
    elif not url.startswith("http"):
        return None
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": UA, "Referer": "https://www.bilibili.com/"}
        )
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001 — 网络层统一兜底
        return {"error": f"字幕下载失败: {e}"}
    segs = [
        {
            "from": b.get("from"),
            "to": b.get("to"),
            "text": (b.get("content") or "").strip(),
        }
        for b in (d.get("body") or [])
    ]
    return {
        "segments": segs,
        "full_text": " ".join(s["text"] for s in segs if s["text"]),
    }


def _extract_reply(rp: dict) -> dict:
    """从 bilibili-api 的 reply 对象提取蒸馏所需字段。"""
    member = rp.get("member") or {}
    content = rp.get("content") or {}
    return {
        "rpid": rp.get("rpid"),
        "uname": member.get("uname"),
        "mid": member.get("mid"),
        "message": content.get("message", ""),
        "like": rp.get("like", 0),
        "rcount": rp.get("rcount", 0),
        "ctime": rp.get("ctime"),
        "sub_count": rp.get("count", 0),
    }


def _empty_result(mode: str) -> dict:
    """统一的采集结果骨架(paged/lazy 共用)。error_kind 见 _classify_error。"""
    return {
        "comments": [],
        "total": 0,
        "fetched": False,
        "pages": 0,
        "mode": mode,
        "error": None,
        "error_kind": None,
    }


def _collect_reply(out: dict, seen: set, rp: dict) -> None:
    """按 rpid 去重并 append 蒸馏后的 reply(paged/lazy 共用)。"""
    rpid = rp.get("rpid")
    if rpid in seen:
        return
    seen.add(rpid)
    out["comments"].append(_extract_reply(rp))


def _classify_error(e: BaseException) -> str:
    """分类采集异常:error_kind 供调用方判断是否切 fallback。412 风控 → 切 fallback。"""
    return "rate_limited_412" if "412" in str(e) else "fetch_error"


async def _fetch_lazy(
    aid: int, cred: Credential, comment_mod, max_pages: int
) -> dict:
    """lazy 端点（offset 链表）—— 全量遍历。部分环境被 412 风控，异常上抛由调用方 fallback。"""
    out = _empty_result("lazy")
    seen: set = set()
    offset = ""
    for page in range(max_pages):
        res = await comment_mod.get_comments_lazy(
            oid=aid,
            type_=comment_mod.CommentResourceType.VIDEO,
            offset=offset,
            order=comment_mod.OrderType.TIME,
            credential=cred,
        )
        replies = res.get("replies") or []
        cursor = res.get("cursor") or {}
        out["total"] = cursor.get("all_count", out["total"])
        for rp in replies:
            _collect_reply(out, seen, rp)
        out["pages"] = page + 1
        next_off = (cursor.get("pagination_reply") or {}).get("next_offset")
        if not next_off or not replies:
            break
        offset = next_off
        await asyncio.sleep(0.3)
    out["fetched"] = True
    return out


async def _fetch_paged(
    aid: int, cred: Credential, comment_mod, max_pages: int
) -> dict:
    """get_comments（pn 分页）—— 老端点，可靠但深页有上限（~pn 150-200 后返回空）。"""
    out = _empty_result("paged")
    seen: set = set()
    try:
        for page in range(1, max_pages + 1):
            res = await comment_mod.get_comments(
                oid=aid,
                type_=comment_mod.CommentResourceType.VIDEO,
                page_index=page,
                order=comment_mod.OrderType.TIME,
                credential=cred,
            )
            replies = res.get("replies") or []
            page_info = res.get("page") or {}
            out["total"] = page_info.get("count", out["total"])
            for rp in replies:
                rpid = rp.get("rpid")
                if rpid in seen:
                    continue
                seen.add(rpid)
                out["comments"].append(_extract_reply(rp))
            out["pages"] = page
            if not replies:
                break  # 深页空 = 老端点上限
            await asyncio.sleep(0.3)
        out["fetched"] = True
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{e}"
        out["error_kind"] = _classify_error(e)
    return out


async def fetch_comments(
    aid: int, cred: Credential, max_pages: int = 300
) -> dict:
    """全量评论采集。优先 get_comments（pn 分页, 可靠）；该端点失败才 fallback
    get_comments_lazy（offset 链表, 全量）。

    为何 paged 优先: lazy 端点（/x/v2/reply/wbi/main）在部分环境持续 412 风控,
    且其 412 请求会连带风控紧随其后的 paged（滑动窗口失败累计, 实测 sleep 6s 仍
    412）。先 paged 可避开 lazy 的自我毒化。paged 老端点深页有上限（~pn 150-200）,
    拿不到全部时 error 字段标注 collected/total 供上层诚实声明。价值排序留给 distill 层。
    返回 {comments, total, fetched, pages, mode, error}。"""
    from bilibili_api import comment

    paged = await _fetch_paged(aid, cred, comment, max_pages)
    if paged["fetched"]:
        if paged.get("total") and len(paged["comments"]) < paged["total"]:
            paged["error"] = (
                f"paged 采集 {len(paged['comments'])}/{paged['total']}"
                f"（老端点深页限制 ~pn 150-200）"
            )
        return paged

    # paged 失败 → fallback lazy（全量 offset 链表, 可能在其他环境可用）
    paged_err = paged.get("error") or "paged 未采集到"
    try:
        lazy = await _fetch_lazy(aid, cred, comment, max_pages)
        if lazy["fetched"]:
            return lazy
    except Exception as e:  # noqa: BLE001
        paged_err = f"{paged_err}; lazy 亦失败: {str(e)[:60]}"
    paged["error"] = paged.get("error") or paged_err
    return paged
