# browser-act 集成评估（2026-06-23）

## 背景

用户提出：评估 `browser-act/skills`（★2810，Claude Code skill + PyPI CLI）是否优于现有
DrissionPage 方案，可用则集成为「主方法 + fallback」双方案。

## browser-act 是什么

- **定位**：「Browser automation CLI for AI agents. Break through anti-bot walls」
- **形态**：PyPI CLI（`uv tool install browser-act-cli --python 3.12`）+ Claude Code skill
- **三层绕过**：环境层（fingerprint spoofing + TLS rotation + proxy）→ 执行层
  （solve-captcha + stealth-extract）→ 人工层（remote-assist）

## 免费边界（决定性）

| 类别 | 功能 |
|---|---|
| 免费无需注册 | Chrome / Chrome-direct 自动化 |
| 免费仅需登录 | stealth 浏览器 ≤5、stealth-extract、**solve-captcha**、remote-assist、privacy mode |
| 付费 | 托管代理（Dynamic/Static）、stealth 浏览器 >5 |
| **BYO 代理**（`--custom-proxy`） | **免费**（用户自带 VPS/代理换 IP） |

**对本项目含义**：chrome 模式（免费零账号）即满足「解 412 拿 cookie」；stealth + solve-captcha
（免费需登录）留作 412 升级成滑块时的扩展点。

## 评估结论：可用，且与 DrissionPage 互补（非替代）

两者职责相同（解 B站 412 拿 cookie），独占能力互补：

| 维度 | DrissionPage（现有主） | browser-act（fallback） |
|---|---|---|
| 解 412 无感 JS 挑战 | ✅ 已验证 | ✅ 实测（reply 200） |
| 反检测强度 | 弱（`--disable-blink-features`） | 强（ExClimbWuzhi 全 200） |
| **换 IP 突破风控** | ❌ 固定本地 IP | ✅ `--custom-proxy`（BYO 免费） |
| **解滑块/点选 captcha** | ❌ | ✅ solve-captcha（免费） |
| 人工接管 | ❌ | ✅ remote-assist |
| Python 原生 import | ✅ | ❌ subprocess CLI |
| 零账号 | ✅ | ⚠️ stealth 需登录（chrome 无需） |

## 本机实测验证（铁证）

```
1. 安装：uv tool install browser-act-cli --python 3.12 → v0.1.30（Python 3.12 + Chromium 全齐）
2. chrome 模式驱动 Chromium 访问 B站：title=bilibili.com ✓
3. cookies set 注入 SESSDATA/bili_jct/DedeUserID：3 个 verified ✓
4. 访问视频页：405 请求全 200（含 ExClimbWuzhi 指纹风控采集）✓
5. eval fetch reply：code=0 / replies=20 / total=4186（过 412）✓
6. cookies export：JSON 数组 [{name,value,...}]，14 个设备 cookie ✓
7. browser-act cookie 跨到 bilibili-api curl_cffi 翻页：code=0 / 20 条 / 总 4186 ✓
8. 完整 get_cookies_via_browser_act()：23 个 cookie（登录态 + 6 设备会话）✓
```

## 集成架构

```
bili2okf/scripts/collect.py（统一入口，主/fallback 自动调度）
  ├─ 主方法（95%）：browser_cookie.get_fresh_cookies（DrissionPage）→ fetch.fetch_comments
  └─ fallback（硬骨头）：browser_act_fetch.get_fresh_cookies（browser-act）→ fetch.fetch_comments
                          ↑ 仅当主方法第 1 页 412（IP 累积风控）时启用
```

**关键设计**：两个方案共用 `fetch.fetch_comments`（bilibili-api curl_cffi 翻页）+ 共享
`cookie_cache.py`（412 token 缓存逻辑），只换 cookie 源（各自的解挑战机制）。两个 cookie
缓存文件（`browser_cookie.json` / `browser_act_cookie.json`）独立，避免主/fallback 互相污染。

**为何 DrissionPage 主、browser-act fallback**（诚实）：DrissionPage 是 Python 原生 import、
零账号、翻页成熟；browser-act 是 subprocess CLI（批量翻页有进程开销），其杀手锏（换 IP / 解
captcha）只在硬骨头场景才需要。日常 95% 场景 DrissionPage 足够。

## 文件清单

- `bili2okf/cookie_cache.py`（新增，/simplify）：412 token 缓存共享层（CookieCache）+ session.json
  登录态注入映射（SESSION_LOGIN_COOKIE_MAP），主/fallback 共用，消除两模块逐字克隆。
- `bili2okf/browser_act_fetch.py`（新增）：browser-act CLI 封装，`get_fresh_cookies()` 委托 cookie_cache。
- `bili2okf/scripts/collect.py`（新增）：统一入口，主/fallback 自动调度（用 error_kind 判定切 fallback）。
- `bili2okf/browser_cookie.py`（现有）：主方法 DrissionPage cookie 源，委托 cookie_cache。
- `bili2okf/scripts/probe_412.py`（重命名自 test_browser_cookie.py）：手动 cookie 探针，调试用。

## 扩展点（后续按需）

1. `--custom-proxy`：用户配 VPS/代理时，browser_act_fetch 加 proxy 参数换 IP，突破本地 IP 风控。
2. `solve-captcha`：412 升级成滑块时，eval 触发后调 `browser-act --session X solve-captcha`。
3. stealth 模式：需更强反检测时，`--type stealth`（需 `browser-act auth login` 拿 API key，免费）。

## 限制

- 完整端到端（主→fallback 自动切换 + 全量 209 页）未跑：受 IP 累积风控制约（密集测试推过阈值）。
  组件全部单独验证通过，编排逻辑语法/import 正确。IP 冷却后 `python3 bili2okf/scripts/collect.py BV1YhzMB6EMQ` 可验证全链路。
- 反爬无银弹：browser-act 和 DrissionPage 都受 IP 风控制约；换 IP 是唯一结构性突破口（BYO 免费 / 托管付费）。
