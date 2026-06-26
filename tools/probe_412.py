#!/usr/bin/env python3
"""注入浏览器 cookie 测试 reply 端点能否过 412 挑战（方案 C 手动 cookie 快验）。

背景：B站 reply 端点连续请求触发 412，返回 JS+captcha 挑战页（412.js）。浏览器跑 JS
解挑战后，cookie 里写入通过 token。本脚本注入「浏览器跑过 412.js 后的完整 cookie」，
验证 bilibili-api 带此 cookie 翻页能否过挑战——这就是「浏览器能看、脚本不能」的验证闭环。

机制（已查源码确认）：
  - Credential.from_cookies() 把所有额外 cookie setattr 到对象
  - Credential.get_cookies() 把 self.__dict__ 全部纳入返回
  → comment.get_comments(credential=cred) 会带上浏览器全部 cookie（含 412 token）

用法（在 worktree root 跑）：
  1. 浏览器访问 https://www.bilibili.com/video/BV1YhzMB6EMQ，滚到评论区（让 412.js 解挑战）
  2. F12 → Network → 任一 api.bilibili.com/...reply... 请求 → Request Headers → cookie: 复制整行值
  3. 粘贴到 ~/.bili2okf/browser_cookie.txt（一行），或 export BILI_BROWSER_COOKIE='...'
  4. bili2okf/.venv/bin/python bili2okf/tools/probe_412.py BV1YhzMB6EMQ [页数, 默认 8]
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bili2okf import fetch  # noqa: E402
from bilibili_api import comment  # noqa: E402
from bilibili_api.utils.network import Credential, get_selected_client  # noqa: E402

CORE_KEYS = {"SESSDATA", "bili_jct", "buvid3", "buvid4", "DedeUserID", "ac_time_value"}


def parse_cookie_header(hdr: str) -> dict:
    out: dict[str, str] = {}
    for part in hdr.split(";"):
        if "=" in part:
            k, _, v = part.strip().partition("=")
            out[k.strip()] = v.strip()
    return out


async def main() -> int:
    bvid = sys.argv[1] if len(sys.argv) > 1 else "BV1YhzMB6EMQ"
    pages = int(sys.argv[2]) if len(sys.argv) > 2 else 8

    ck_path = Path.home() / ".bili2okf" / "browser_cookie.txt"
    raw = ""
    if ck_path.exists():
        raw = ck_path.read_text(encoding="utf-8").strip()
    elif os.environ.get("BILI_BROWSER_COOKIE"):
        raw = os.environ["BILI_BROWSER_COOKIE"].strip()
    else:
        print(
            f"✗ 无 cookie。请把浏览器复制的 cookie 整行粘到 {ck_path}（一行），"
            "或 export BILI_BROWSER_COOKIE='...'"
        )
        return 2

    cookies = parse_cookie_header(raw)
    cred = Credential.from_cookies(cookies)
    extra = sorted(k for k in cookies if k not in CORE_KEYS)

    print(f"底层 client: {get_selected_client()[0]}（curl_cffi 浏览器级 TLS）")
    print(
        f"注入 cookie：{len(cookies)} 个"
        f"（核心 {sum(1 for k in CORE_KEYS if k in cookies)}/6，额外 {len(extra)}：{extra}）"
    )
    token_candidates = [
        k for k in extra
        if k in ("b_nut", "_uuid", "b_lsid", "CURRENT_FNVAL") or "token" in k.lower()
    ]
    print(f"  ★ 412 挑战 token 候选：{token_candidates or '（无——可能 token 藏在核心 cookie 或单次有效）'}")

    meta = fetch.fetch_video_meta(bvid)
    print(f"\n视频：{meta['title'][:34]}  aid={meta['aid']}  stat.reply={meta['stat'].get('reply')}")

    ok = 0
    print(f"\n>>> 翻 {pages} 页测试 get_comments（每页间隔 1.5s，reply 风控严）...")
    for p in range(1, pages + 1):
        try:
            res = await comment.get_comments(
                oid=meta["aid"],
                type_=comment.CommentResourceType.VIDEO,
                page_index=p,
                order=comment.OrderType.TIME,
                credential=cred,
            )
            replies = res.get("replies") or []
            cnt = (res.get("page") or {}).get("count")
            suffix = f"（总 {cnt:,}）" if p == 1 else ""
            print(f"  第 {p:>2} 页：✅ {len(replies)} 条{suffix}")
            ok += 1
            await asyncio.sleep(1.5)
        except Exception as e:  # noqa: BLE001
            msg = str(e)[:140]
            tag = "412 挑战" if ("412" in msg or "Precondition" in msg) else type(e).__name__
            print(f"  第 {p:>2} 页：❌ [{tag}] {msg}")
            if "412" in msg:
                print(
                    "\n→ 仍 412：浏览器 cookie 桥接未生效。可能 412.js 写的 token 不在 request "
                    "header 里、已过期、或与 IP 绑定。需改用 Playwright 真浏览器采集（方案 A）。"
                )
            break

    if ok >= 2:
        print(f"\n✅ cookie 桥接有效！连过 {ok} 页 → 根因闭环证实（412 = JS 挑战，浏览器 cookie 带 token 可过）。")
        print("   下一步：把浏览器 cookie 路径集成进 auth/fetch，或定时刷新 cookie，即可全量采集。")
    elif ok == 1:
        print("\n⚠ 仅过第 1 页：token 可能单次有效，或翻页触发二次挑战。")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
