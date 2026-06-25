"""B站 登录认证 —— 集成 bilibili-api 的 QrCodeLogin + Credential 持久化（零硬编码）。

SESSDATA 全部运行时获取，绝不硬编码：
  - 首次：终端打印 ASCII 二维码（bilibili-api 渲染），用 B站 APP 扫一次码。
  - 持久化：Credential 字段存 ~/.bili2okf/session.json（0600 权限）。
  - 复用：下次直接从 session.json 恢复 Credential，无需再扫码。
  - 失效：SESSDATA 过期则重新扫码（半年量级）。

为什么集成而非手写：bilibili-api 封装了 QR 轮询状态机（SCAN/CONF/DONE/TIMEOUT）
+ Credential 管理 + buvid3 自动补全（避开 issue #979：QR 登录 cookie 缺 buvid3），
工业级稳定，避免手写踩 -352 / refresh correspond / 分页边界等协议坑。
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.request
from pathlib import Path

from bilibili_api import login_v2
from bilibili_api.utils.network import Credential

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
SESSION_DIR = Path(os.path.expanduser("~/.bili2okf"))
SESSION_FILE = SESSION_DIR / "session.json"


def save_credential(cred: Credential) -> None:
    """持久化 Credential 到 session.json（0600 权限，含敏感 SESSDATA）。"""
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    data = {
        "sessdata": cred.sessdata,
        "bili_jct": cred.bili_jct,
        "buvid3": cred.buvid3,
        "buvid4": cred.buvid4,
        "dedeuserid": cred.dedeuserid,
        "ac_time_value": cred.ac_time_value,
        "saved_at": int(time.time()),
    }
    SESSION_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    try:
        os.chmod(SESSION_FILE, 0o600)
    except OSError:
        pass


def load_credential() -> Credential | None:
    """从 session.json 恢复 Credential。无/损坏返回 None。"""
    if not SESSION_FILE.exists():
        return None
    try:
        d = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not d.get("sessdata"):
        return None
    return Credential(
        sessdata=d.get("sessdata"),
        bili_jct=d.get("bili_jct"),
        buvid3=d.get("buvid3"),
        buvid4=d.get("buvid4"),
        dedeuserid=d.get("dedeuserid"),
        ac_time_value=d.get("ac_time_value"),
    )


def get_credential() -> Credential | None:
    """获取已持久化的 Credential（不校验有效性，有效性由使用方自然错误处理）。
    返回 None 表示需要先 --login。"""
    return load_credential()


async def _ensure_buvid(cred: Credential) -> None:
    """补全 buvid3/buvid4（issue #979：QR 登录 cookie 缺 buvid3，评论会触发 -352）。
    用 /x/frontend/finger/spi 获取浏览器指纹。失败不阻塞。"""
    if cred.buvid3:
        return
    try:
        req = urllib.request.Request(
            "https://api.bilibili.com/x/frontend/finger/spi",
            headers={"User-Agent": UA, "Referer": "https://www.bilibili.com/"},
        )
        with urllib.request.urlopen(req, timeout=12) as r:
            d = json.loads(r.read().decode("utf-8"))
        cred.buvid3 = d["data"]["b_3"]
        cred.buvid4 = d["data"]["b_4"]
    except Exception:  # noqa: BLE001 — 补全失败不阻塞主流程
        pass


async def qr_login(timeout: int = 180) -> Credential:
    """QR 扫码登录闭环。终端打印 ASCII 二维码，轮询至登录成功/过期/超时。
    成功后补 buvid3 + 持久化，返回 Credential。"""
    qr = login_v2.QrCodeLogin(login_v2.QrCodeLoginChannel.WEB)
    await qr.generate_qrcode()

    terminal = qr.get_qrcode_terminal()
    print(
        "\n请用 B站 APP 扫描下方二维码登录（我的 → 右上角扫一扫）：\n",
        flush=True,
    )
    if terminal:
        print(terminal, flush=True)
    else:
        # 降级：库未渲染终端二维码时，提示（理论上 qrcode_terminal 已随库安装）
        print("（终端二维码渲染失败，请确认 qrcode_terminal 已安装）", flush=True)

    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        event = await qr.check_state()
        if event == login_v2.QrCodeLoginEvents.DONE:
            cred = qr.get_credential()
            await _ensure_buvid(cred)
            save_credential(cred)
            print("✓ 登录成功，session 已保存到", SESSION_FILE, flush=True)
            return cred
        if event == login_v2.QrCodeLoginEvents.TIMEOUT:
            raise RuntimeError("二维码已过期，请重新运行 --login")
        # SCAN（未扫）/ CONF（已扫未确认）→ 继续等
        await asyncio.sleep(2)
    raise RuntimeError("扫码超时")
