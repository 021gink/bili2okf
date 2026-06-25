"""浏览器 cookie 自动获取 —— DrissionPage 解 B站 412 挑战(主方法,像 QR 登录一样无感)。

为何需要:reply 端点连续请求触发 412 JS+captcha 挑战页。纯协议(bilibili-api
curl_cffi)不会跑挑战 JS 而被拦;浏览器跑 412.js 解挑战后,cookie 写入放行 token。
本模块用 DrissionPage(headless chromium)自动完成「注入登录态 → 访问评论页 →
解挑战 → 导出 cookie」,用户无感,cookie 过期自动再跑一次。

验证(2026-06-23 BV1YhzMB6EMQ):headless DrissionPage 连过 5 页 reply,
navigator.webdriver=False,412 无感解(无滑块)。cookie 集 23 个(QR 登录仅 6 个),
含 _uuid/b_lsid/b_nut/bili_ticket/buvid_fp 等。

依赖:DrissionPage(pip install --user --break-system-packages DrissionPage)
+ 系统 chromium(/home/bob/.local/bin/chromium)。首次部署后零维护。
"""

from __future__ import annotations

import os

from .cookie_cache import CookieCache, load_session_login_cookies

# 系统 chromium 路径(本机实测);可被环境变量覆盖
CHROME = os.environ.get("BILI2OKF_CHROME", "/home/bob/.local/bin/chromium")

_CACHE = CookieCache("browser")


def _base_browser_options(headless: bool):
    from DrissionPage import ChromiumOptions

    co = ChromiumOptions().set_browser_path(CHROME)
    if headless:
        co.headless()
    co.set_argument("--no-sandbox").set_argument("--disable-dev-shm-usage")
    co.set_argument("--disable-gpu")
    co.set_argument("--disable-blink-features=AutomationControlled")  # 隐藏 webdriver
    return co


def get_browser_cookies(bvid: str, headless: bool = True, wait: int = 6) -> dict:
    """启动 headless chromium,注入 QR 登录态,访问评论页让浏览器解 412,返回完整 cookie。

    流程:访问首页种设备 cookie(buvid/_uuid/b_nut)→ 注入 session.json 登录态
    → 访问视频评论页触发 reply → 412 挑战 → 浏览器自动跑 412.js 解 → 导出全部 cookie。
    """
    from DrissionPage import ChromiumPage

    page = ChromiumPage(_base_browser_options(headless))
    try:
        page.get("https://www.bilibili.com/", timeout=20)

        for name, val in load_session_login_cookies().items():
            try:
                page.set.cookies(
                    {"name": name, "value": str(val), "domain": ".bilibili.com", "path": "/"}
                )
            except Exception:  # noqa: BLE001 — 单个 cookie 失败不阻塞
                pass

        page.get(f"https://www.bilibili.com/video/{bvid}", timeout=20)
        page.wait(wait)  # 给 412.js 跑完

        try:
            return page.cookies(as_dict=True)
        except Exception:  # noqa: BLE001 — API 版本差异兜底
            return {c["name"]: c["value"] for c in page.cookies()}
    finally:
        page.quit()


def get_fresh_cookies(bvid: str, force: bool = False) -> dict:
    """获取新鲜 DrissionPage cookie:缓存新鲜则复用,否则重跑浏览器解 412 刷新。"""
    return _CACHE.get_fresh(bvid, lambda bv: get_browser_cookies(bv), force)
