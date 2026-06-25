"""Cookie 缓存共享层 —— 主(DrissionPage)/ fallback(browser-act)共用的 412 token 缓存。

抽取自 browser_cookie.py 与 browser_act_fetch.py 的逐字克隆:save/load/is_fresh/
get_fresh 四个函数体仅 COOKIE_FILE 路径 + source 标签不同。两者底层解挑战机制不同
(DrissionPage API vs browser-act subprocess CLI),各自保留 solve 函数;本模块只共享
缓存逻辑(文件路径 + JSON 读写 + 新鲜度判定),不共享获取机制。

session.json 登录态注入映射(SESSION_LOGIN_COOKIE_MAP)也集中在此:auth.save_credential
写 6 字段,浏览器注入只用 4(SESSDATA/bili_jct/DedeUserID/ac_time_value),buvid3/buvid4
由浏览器自种。映射单一来源,避免两模块各持副本漂移。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Callable, Optional

DATA_DIR = Path.home() / ".bili2okf"
SESSION_FILE = DATA_DIR / "session.json"
# 412 token 有效期未知,保守 3h;过期则重跑浏览器解挑战
FRESH_SECONDS = 3 * 3600

# auth.save_credential 写 6 字段;浏览器注入只用这 4(buvid3/buvid4 由浏览器自种)
SESSION_LOGIN_COOKIE_MAP = [
    ("SESSDATA", "sessdata"),
    ("bili_jct", "bili_jct"),
    ("DedeUserID", "dedeuserid"),
    ("ac_time_value", "ac_time_value"),
]


def load_session_login_cookies() -> dict:
    """读 session.json,返回准备注入浏览器的 {cookie_name: value}(缺失字段跳过)。"""
    if not SESSION_FILE.exists():
        return {}
    try:
        sess = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — 损坏的 session.json 不阻塞
        return {}
    return {name: sess[key] for name, key in SESSION_LOGIN_COOKIE_MAP if sess.get(key)}


class CookieCache:
    """单个 cookie 源的磁盘缓存。name 决定文件名(<name>_cookie.json)+ source 标签。"""

    def __init__(self, name: str, fresh_seconds: int = FRESH_SECONDS):
        self.cookie_file = DATA_DIR / f"{name}_cookie.json"
        self.source = name
        self.fresh_seconds = fresh_seconds

    def save(self, cookies: dict) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        payload = {"cookies": cookies, "saved_at": int(time.time()), "source": self.source}
        self.cookie_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(self.cookie_file, 0o600)
        except OSError:
            pass

    def load(self) -> Optional[dict]:
        if not self.cookie_file.exists():
            return None
        try:
            return json.loads(self.cookie_file.read_text(encoding="utf-8")).get("cookies")
        except Exception:  # noqa: BLE001 — 损坏的缓存不阻塞,触发重刷
            return None

    def is_fresh(self) -> bool:
        if not self.cookie_file.exists():
            return False
        try:
            d = json.loads(self.cookie_file.read_text(encoding="utf-8"))
            return (int(time.time()) - d.get("saved_at", 0)) < self.fresh_seconds
        except Exception:  # noqa: BLE001
            return False

    def get_fresh(self, bvid: str, solver: Callable[[str], dict], force: bool = False) -> dict:
        """缓存新鲜则复用,否则调 solver(bvid) 解挑战刷新并持久化。"""
        if not force and self.is_fresh():
            cached = self.load()
            if cached:
                return cached
        cookies = solver(bvid)
        self.save(cookies)
        return cookies
