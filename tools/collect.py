#!/usr/bin/env python3
"""bili2okf 统一采集入口 —— 主方法 DrissionPage / Fallback browser-act 自动调度。

架构（两个方案做同一件事：解 B站 412 拿 cookie，翻页逻辑共用 fetch.fetch_comments）：
  主方法（95% 场景）：DrissionPage 解 412 拿 cookie → bilibili-api curl_cffi 翻全量。
                      Python 原生、零账号、翻页成熟、已验证。
  Fallback（硬骨头）：主方法第 1 页 412（IP 累积风控）时启用。browser-act chrome
                      模式指纹更干净（ExClimbWuzhi 全 200）拿 cookie。可扩展
                      --custom-proxy 换 IP / solve-captcha 解滑块（DrissionPage 做不到）。

用法（worktree root，即 bili2okf 父目录）：
  bili2okf/.venv/bin/python bili2okf/tools/collect.py BV1YhzMB6EMQ [out_dir] [--force] [--no-fallback]

验证状态（2026-06-23）：browser-act chrome 模式实测过 412（reply code=0/20 条/总 4186），
主/fallback 桥接逻辑就绪。完整全量采集受 IP 累积风控制约：风控低时主方法直出，
风控过热时 fallback 接管。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bili2okf import distill, fetch  # noqa: E402
from bili2okf.browser_act_fetch import get_fresh_cookies as ba_cookies  # noqa: E402
from bili2okf.browser_cookie import get_fresh_cookies as dp_cookies  # noqa: E402
from bili2okf.render import render_bundle  # noqa: E402
from bilibili_api.utils.network import Credential  # noqa: E402


async def _try(method: str, bvid: str, aid: int, getter, force: bool) -> dict:
    print(f"▶ [{method}] 解 412 拿 cookie ...")
    cookies = getter(bvid, force=force)
    cred = Credential.from_cookies(cookies)
    print(f"  ✓ {len(cookies)} 个 cookie")
    return await fetch.fetch_comments(aid, cred)


async def main() -> int:
    bvid = sys.argv[1] if len(sys.argv) > 1 else "BV1YhzMB6EMQ"
    out = sys.argv[2] if len(sys.argv) > 2 else "okf_bundle"
    force = "--force" in sys.argv
    use_fallback = "--no-fallback" not in sys.argv

    meta = fetch.fetch_video_meta(bvid)
    print(f"▶ [{bvid}] {meta['title'][:34]} (UP: {meta.get('owner_name')}, aid={meta['aid']})")

    c_raw = await _try("主 DrissionPage", bvid, meta["aid"], dp_cookies, force)

    # 主方法 412（IP 累积风控）→ 切 browser-act fallback（指纹更干净，可扩展换 IP/解 captcha）
    if not c_raw["fetched"] and use_fallback and c_raw.get("error_kind") == "rate_limited_412":
        print("  ✗ 主方法 412（IP 风控过热），切 fallback [browser-act] ...")
        c_raw = await _try("fallback browser-act", bvid, meta["aid"], ba_cookies, force=False)

    if not c_raw["fetched"]:
        err = (c_raw.get("error") or "")[:140]
        print(f"  ✗ {err}")
        if c_raw.get("error_kind") == "rate_limited_412":
            print("  → 两方案均 412：IP 风控过深。等数小时冷却，或配代理换 IP 出口。")
        return 1

    n, total, pages, mode = len(c_raw["comments"]), c_raw["total"], c_raw["pages"], c_raw.get("mode")
    partial = total and n < total
    tag = "⚠" if (mode == "paged" and partial) else "✓"
    print(f"  {tag} {n:,} / 共 {total:,}（{pages} 页, {mode}）")

    distilled = {
        "video": distill.distill_video(meta),
        "subtitle": None,
        "comments": distill.distill_comments(c_raw),
    }
    bundle = render_bundle(distilled, out)
    print(f"\n✅ 完成: {bundle}")
    print(f"   评论原料: {bundle}/comments/{bvid}.md（{len(c_raw['comments'])} 条）")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
