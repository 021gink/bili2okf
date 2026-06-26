"""bili2okf CLI —— 把 B站 视频内容（元数据 / 字幕 / 全量评论）蒸馏为 OKF Bundle。

用法（在 bili2okf 父目录运行，须用 .venv 的 python——ASR 的 funasr/yt-dlp 装在 venv，
     系统 python3 跑到 ASR 会报 No module named 'funasr'）：
  bili2okf/.venv/bin/python -m bili2okf --login       # 首次：扫码登录（终端二维码，自动获取 SESSDATA）
  bili2okf/.venv/bin/python -m bili2okf BV1xxxxxx     # 采集（元数据+字幕+全量评论，复用已登录 session）
  bili2okf/.venv/bin/python -m bili2okf BV1xxxxxx --out dir/        # 指定输出目录
  bili2okf/.venv/bin/python -m bili2okf BV1xxxxxx --only comments            # 只采评论（字幕/评论解耦）
  bili2okf/.venv/bin/python -m bili2okf BV1xxxxxx --only meta,transcript     # 只采元数据+字幕（跳过评论与 ASR）
  # 采集后，由调用模型读 references/{content,discussion}-distill.md 提炼 → content/insights/{bvid}.md
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from . import __version__
from . import auth
from .distill import distill_comments, distill_subtitle, distill_video
from .fetch import fetch_comments, fetch_subtitle, fetch_video_meta
from .render import render_bundle
from bilibili_api.search import OrderVideo


async def collect(args: argparse.Namespace) -> int:
    bvid = args.bvid.strip()
    only = set(args.only.split(",")) if args.only else None

    def want(seg: str) -> bool:
        return only is None or seg in only

    # --- meta 段：始终跑（免登录；aid/subtitle_list 为后续段前置）---
    print(f"▶ 采集视频元数据 {bvid} ...")
    try:
        meta = fetch_video_meta(bvid)
    except Exception as e:  # noqa: BLE001
        print(f"✗ 元数据采集失败: {e}", file=sys.stderr)
        return 2
    print(f"  ✓ {meta['title']}  (UP: {meta.get('owner_name')})")

    # --- transcript 段（CC 字幕下载 + ASR）；--only 未含 transcript 则整段跳过（含 ASR）---
    sub_raw = None
    if want("transcript"):
        sub_url = next(
            (s["subtitle_url"] for s in meta["subtitle_list"] if s["subtitle_url"]), None
        )
        if sub_url:
            print("▶ 下载字幕 ...")
            sub_raw = fetch_subtitle(sub_url)
            if sub_raw and "error" in sub_raw:
                print(f"  ⚠ 字幕下载失败: {sub_raw['error']}")
                sub_raw = None
            elif sub_raw:
                print(f"  ✓ 字幕 {len(sub_raw['segments'])} 段")
        else:
            print("  · 视频无公开 CC 字幕（稍后尝试 ASR 补字幕）")
    else:
        print("· 跳过 transcript（--only 未含 transcript；ASR 一并跳过）")

    # cred：ASR 与 comments 共用；仅在需要某段时获取（--only meta 不取）
    cred = auth.get_credential() if (want("transcript") or want("comments")) else None
    if cred is None and want("comments"):
        print(
            "\n✗ 未登录，无法采集评论。请先运行：bili2okf/.venv/bin/python -m bili2okf --login",
            file=sys.stderr,
        )
        return 3

    # ASR：仅 transcript 段、无 CC 字幕、未 --no-asr 时跑
    if want("transcript") and sub_raw is None and not args.no_asr:
        if cred is None:
            print("  ⚠ 未登录，ASR 跳过（取音频需登录态）；如需 ASR：bili2okf/.venv/bin/python -m bili2okf --login")
        else:
            print("▶ 无 CC 字幕，尝试 ASR 补字幕（FunASR；首次下模型 + CPU 转写，可能数分钟）...")
            try:
                from . import asr
                sub_raw = asr.transcribe(bvid, cred)
            except Exception as e:  # noqa: BLE001
                print(f"  ⚠ ASR 失败: {e}")
                sub_raw = None
            if sub_raw:
                print(f"  ✓ ASR 字幕 {len(sub_raw['segments'])} 段")
            else:
                print("  · ASR 不可用（未装 funasr/yt-dlp，或音频下载失败）→ transcript 将缺失")

    # --- comments 段（--only 未含 comments 则跳过，且不要求登录）---
    c_raw = None
    if want("comments"):
        print("▶ 采集评论（全量，登录态）...")
        c_raw = await fetch_comments(meta["aid"], cred)
        if c_raw["fetched"]:
            partial = c_raw.get("total") and len(c_raw["comments"]) < c_raw["total"]
            if c_raw.get("mode") == "paged" and partial:
                print(
                    f"  ⚠ 采集 {len(c_raw['comments'])} 条 / 共 {c_raw['total']:,}"
                    f"（{c_raw['pages']} 页，paged 模式，老端点深页限制）"
                )
            else:
                print(
                    f"  ✓ 采集 {len(c_raw['comments'])} 条 / 共 {c_raw['total']:,}"
                    f"（{c_raw['pages']} 页，{c_raw.get('mode', 'lazy')}）"
                )
        else:
            print(f"  · 评论采集失败: {c_raw['error']}")
            print(
                "    若提示未登录/风控，SESSDATA 可能已过期，请重新运行："
                "bili2okf/.venv/bin/python -m bili2okf --login"
            )
    else:
        print("· 跳过 comments（--only 未含 comments）")

    distilled = {
        "video": distill_video(meta),
        "subtitle": distill_subtitle(sub_raw),
        "comments": distill_comments(c_raw) if c_raw is not None else None,
    }
    print(f"▶ 渲染 OKF Bundle → {args.out}/ ...")
    bundle = render_bundle(distilled, args.out)
    print(f"\n✅ 完成: {bundle}")
    print(f"   视频: {bundle}/videos/{bvid}.md")
    if distilled["subtitle"]:
        print(f"   字幕: {bundle}/transcripts/{bvid}.md")
    if distilled["comments"]:
        print(f"   评论原料: {bundle}/comments/{bvid}.md")
    print("   ⚠ 下一步（会话内提炼，采集层不预生成 content/insights）:")
    print(f"     · 读 references/content-distill.md → 写 content/{bvid}.md（视频内容·创作者主张）")
    print(f"     · 读 references/discussion-distill.md → 写 insights/{bvid}.md（评论观点·受众反应）")
    return 0


_ORDER_MAP = {
    "totalrank": OrderVideo.TOTALRANK,
    "click": OrderVideo.CLICK,
    "pubdate": OrderVideo.PUBDATE,
    "scores": OrderVideo.SCORES,
    "stow": OrderVideo.STOW,
    "dm": OrderVideo.DM,
}


def _fmt_duration(sec) -> str:
    if not sec:
        return "—"
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _print_candidates(result: dict, top_n: int) -> int:
    """渲染搜索候选表。返回退出码。"""
    if result.get("error"):
        kind = result.get("error_kind")
        hint = "（换关键词或参数）" if kind == "param_error" else "（检查网络后重试）"
        print(f"✗ 搜索失败: {result['error']} {hint}", file=sys.stderr)
        return 4
    cands = result["results"]
    print(f"\n▶ 搜索 '{result['query']}'（{result['order']} 排序）→ 返回 {len(cands)} 条候选")
    if result.get("suggest_keyword") or result.get("rec_reason"):
        print("  ⚠ B站返回含推荐流结果（非直接命中）；重排时按 references/search-distill.md 降权，优先 query 精确命中")
    if not cands:
        print("  · 无候选（换个更具体的关键词试试）")
        return 0
    print(f"{'#':>2} {'BV号':<13} {'标题':<40} {'UP':<14} {'播放':>9} {'赞':>7} {'时长':>7} {'发布'}")
    print("-" * 110)
    for i, c in enumerate(cands[:top_n], 1):
        title = c["title"][:38] + ("…" if len(c["title"]) > 38 else "")
        print(f"{i:>2} {c['bvid']:<13} {title:<40} {c['author'][:12]:<14} "
              f"{c['play']:>9,} {c['like']:>7,} {_fmt_duration(c['duration_seconds']):>7} "
              f"{(c['pubdate_iso'] or '—')[:10]}")
    print(f"\n  选中后走萃取: bili2okf/.venv/bin/python -m bili2okf {cands[0]['bvid']}")
    print("  重排选最契合: 让 Claude 读 references/search-distill.md 做两阶段（生词→重排）")
    return 0


def _run_search(rest_argv: list[str]) -> int:
    sp = argparse.ArgumentParser(
        prog="bili2okf search",
        description="搜 B站视频（确定性，不进 Bundle；选中后 bili2okf <bvid> 走萃取）",
    )
    sp.add_argument("keyword", nargs="+", help="搜索关键词（可多词，会拼成一个查询）")
    sp.add_argument("--order", default="totalrank", choices=list(_ORDER_MAP),
                    help="排序：totalrank(综合)/click(播放)/pubdate(最新)/scores/stow(收藏)/dm(弹幕)")
    sp.add_argument("--top", type=int, default=10, help="显示前 N 条（默认 10）")
    sp.add_argument("--page-size", dest="page_size", type=int, default=20,
                    help="每页拉取数（默认 20；实测 ≤50 安全，>50 抛 -400，本处自动 clamp）")
    args = sp.parse_args(rest_argv)
    keyword = " ".join(args.keyword)
    page_size = max(1, min(50, args.page_size))  # clamp [1,50]（实测 page_size=100 抛 ResponseCodeException -400）
    if args.top < page_size:
        page_size = args.top  # 不多拉
    from . import search as search_mod
    result = asyncio.run(search_mod.search_videos(
        keyword, order=_ORDER_MAP[args.order], page_size=page_size))
    return _print_candidates(result, args.top)


def main(argv: list[str] | None = None) -> int:
    # argv 预处理：search 子命令分流，原 parser（bvid/--login/--out/--no-asr）零改动。
    # 关键：`bili2okf BV1xx --no-asr` 的 raw[0]="BV1xx"≠"search"，走原 parser，--no-asr 正常。
    # （不用 REMAINDER——它会贪婪吞掉 --no-asr/--out，造成旧用法回归。）
    raw = sys.argv[1:] if argv is None else argv
    if raw and raw[0] == "search":
        return _run_search(raw[1:])

    p = argparse.ArgumentParser(
        prog="bili2okf", description="把 B站 视频内容蒸馏为 OKF Bundle（或: search <关键词> 搜视频）"
    )
    p.add_argument("bvid", nargs="?", help="B站视频 BV号（如 BV1GJ411x7h7）")
    p.add_argument(
        "--login",
        action="store_true",
        help="扫码登录（自动获取 SESSDATA，首次需要；之后复用 ~/.bili2okf/session.json）",
    )
    p.add_argument(
        "--out", default="okf_bundle", help="OKF Bundle 输出目录（默认 okf_bundle/）"
    )
    p.add_argument(
        "--no-asr", action="store_true",
        help="禁用 ASR 补字幕（无 CC 字幕时不再下载音频转写，transcript 缺失）",
    )
    p.add_argument(
        "--only",
        default=None,
        help="只采集指定段（逗号分隔: meta/transcript/comments）；默认全量。"
             "例: --only comments 只采评论（不需字幕/ASR）；--only meta,transcript 不采评论",
    )
    p.add_argument("--version", action="version", version=f"bili2okf {__version__}")
    args = p.parse_args(raw)

    if args.login:
        asyncio.run(auth.qr_login())
        return 0
    if not args.bvid:
        p.error("需要 BV号，或使用 --login 扫码登录，或: search <关键词> 搜视频")
    return asyncio.run(collect(args))


if __name__ == "__main__":
    sys.exit(main())
