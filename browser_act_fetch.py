"""browser-act CLI 封装 —— fallback 方法的 cookie 源(主方法 DrissionPage 的后备)。

为何需要:DrissionPage 主方法在 IP 风控过热(连第 1 页 412)或 412 升级成滑块时
拿不到有效 cookie。browser-act chrome 模式指纹更干净(B站 ExClimbWuzhi 风控采集
端点全 200),且可扩展 --custom-proxy 换 IP、solve-captcha 解滑块,作为 fallback。

两者职责相同:解 B站 412 拿完整 cookie 集 → 交给 bilibili-api curl_cffi 翻页。
翻页逻辑共用 bili2okf.fetch.fetch_comments,零重复代码,只换 cookie 源。缓存逻辑
共用 bili2okf.cookie_cache(与 DrissionPage 对称),本模块只保留 browser-act 特有的
解挑战机制(subprocess 调 CLI)。

验证(2026-06-23 BV1YhzMB6EMQ):chrome 模式注入 SESSDATA → eval fetch reply
返回 code=0/replies=20/total=4186(过 412),指纹通过 ExClimbWuzhi(405 请求全 200)。
cookies export 格式:JSON 数组 [{name,value,domain,...}] → dict 即可喂 Credential。
所有命令加 --format json 返回 {ok:true,...},规整可解析。

依赖:browser-act-cli(uv tool install browser-act-cli --python 3.12)+ 系统 chromium。
chrome 模式免费、无需 API key(stealth/solve-captcha 需登录账号,本模块暂不用,
留作后续 --custom-proxy 突破 IP 风控的扩展点)。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from .cookie_cache import CookieCache, load_session_login_cookies

_CACHE = CookieCache("browser_act")

# 进程生命期内不变,模块级缓存(避免每次 _run 重复 PATH 扫描 + env 复制)
_BA_BIN: str | None = None
_ENV = {**os.environ, "PATH": os.path.expanduser("~/.local/bin") + ":" + os.environ.get("PATH", "")}


def _ba_bin() -> str:
    global _BA_BIN
    if _BA_BIN is None:
        found = shutil.which("browser-act") or os.path.expanduser("~/.local/bin/browser-act")
        if not (os.path.isfile(found) and os.access(found, os.X_OK)):
            raise RuntimeError(
                "browser-act 未安装。安装: uv tool install browser-act-cli --python 3.12"
            )
        _BA_BIN = found
    return _BA_BIN


def _run(*args: str, timeout: int = 60) -> dict:
    """调 browser-act CLI,强制 --format json,解析返回 dict;ok=false 抛异常。"""
    cmd = [_ba_bin(), "--format", "json", *args]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=_ENV)
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"browser-act {args[:2]} 超时（{timeout}s）") from e
    out = r.stdout.strip()
    try:
        d = json.loads(out)
    except json.JSONDecodeError as e:
        raise RuntimeError(
            f"browser-act {args[:2]} 非 JSON: {out[:200]} | stderr: {r.stderr[:200]}"
        ) from e
    if not d.get("ok"):
        raise RuntimeError(f"browser-act {args[:2]} 失败: {d.get('error') or d}")
    return d


def _cleanup(session: str, bid: str | None) -> None:
    """可靠清理:先关 session(解绑 browser),再删 browser。任一失败不阻塞另一个。"""
    if session:
        try:
            _run("session", "close", session, timeout=15)
        except Exception:  # noqa: BLE001 — 清理兜底
            pass
    if bid:
        try:
            _run("browser", "delete", bid, timeout=15)
        except Exception:  # noqa: BLE001
            pass


def get_cookies_via_browser_act(bvid: str) -> dict:
    """启动 browser-act chrome 浏览器,注入登录态,访问视频页解 412,导出完整 cookie。

    流程:create chrome browser → open 首页种设备 cookie(buvid/_uuid/bili_ticket)
    → cookies set 注入 SESSDATA 登录态 → navigate 视频页(浏览器跑 412.js 解挑战)
    → cookies export → 转 dict。
    """
    session = f"okf-{os.getpid()}"
    bid: str | None = None
    try:
        d = _run(
            "browser", "create", "--type", "chrome", "--name", session,
            "--desc", "bili2okf fallback (browser-act)",
        )
        bid = d["id"]

        _run("--session", session, "browser", "open", bid, "https://www.bilibili.com", timeout=60)
        time.sleep(3)  # 首页设备 cookie 种入

        for name, val in load_session_login_cookies().items():
            _run(
                "--session", session, "cookies", "set", name, str(val),
                "--domain", ".bilibili.com", "--path", "/",
            )

        _run("--session", session, "navigate", f"https://www.bilibili.com/video/{bvid}", timeout=60)
        time.sleep(6)  # 给 412.js 跑完

        export_path = _CACHE.cookie_file.parent / f"ba_export_{os.getpid()}.json"
        d = _run("--session", session, "cookies", "export", str(export_path), timeout=30)
        cookies_list = json.loads(Path(d["file"]).read_text(encoding="utf-8"))
        try:
            Path(d["file"]).unlink()
        except OSError:
            pass
        return {c["name"]: c["value"] for c in cookies_list}
    finally:
        _cleanup(session, bid)


def get_fresh_cookies(bvid: str, force: bool = False) -> dict:
    """获取新鲜 browser-act cookie:缓存新鲜则复用,否则重跑浏览器解 412 刷新。"""
    return _CACHE.get_fresh(bvid, get_cookies_via_browser_act, force)
