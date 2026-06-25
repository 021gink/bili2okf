"""bili2okf — 把 B站 视频内容蒸馏为 OKF (Open Knowledge Format) Bundle。

三段式：fetch（采集）→ distill（蒸馏）→ render（渲染为 OKF）。
复用决策（github-gem-seeker）：登录+全量评论集成 bilibili-api；OKF 序列化复用官方 okf_lib.py。
"""

__version__ = "0.2.0"
