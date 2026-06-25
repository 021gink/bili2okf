# B站 WAF 412 绕过研究 · github-gem-seeker · BV1YhzMB6EMQ

> 起因：用户证实「浏览器能看评论，脚本不能」→ 脚本请求模式被 WAF 风控。
> 方法：`github-gem-seeker` skill 7 阶段（理解需求→原子拆解→门禁库→血缘搜索→质量评估→复用决策→执行）。
> 核心原则：**先复用后创造**。结论必须由证据支撑（§2.3 Verify Then Claim）。

## 一句话结论

**根因不是 TLS 指纹、不是 cookie 主集（两者 bilibili-api 17.4.2 已自动解决），而是 B站「安全盾」412 JS+captcha 挑战页——reply 端点连续请求（~2 次）即触发，返回需 JS 求解的挑战页，浏览器自动解、脚本卡住。** 推荐方案：**Playwright cookie 桥接**（业界已有现成实现 ★68），或**用户手动导出 cookie**（5 分钟验证）。

## 根因分层（4 层，逐层验证）

| 层 | 假设 | 验证 | 结论 |
| :-- | :-- | :-- | :-- |
| 1. TLS/JA3 指纹 | aiohttp 的 TLS 指纹被 WAF 识别（issue #877） | `bilibili-api 17.4.2` **默认** `CurlCFFIClient`（`get_selected_client()` 实测确认）；`curl_cffi 0.15.0` 已装 | ✅ **已解决**——库自动用 curl_cffi 模拟 Chrome TLS |
| 2. Cookie 完整性 | QR 登录缺 buvid3/buvid4（issue #979） | `session.json` 实测：buvid3(len46)/buvid4(len76)/SESSDATA/bili_jct/ac_time_value **齐全**；#979 在 17.4.2 已修 | ✅ **已解决** |
| 3. WBI 签名 | reply/wbi/main 需 wbi 签名 | bilibili-api 自动处理 | ✅ **已解决** |
| 4. **412 挑战页** | 连续请求触发 JS 挑战 | 单次 `get_comments(pn=1)` **成功**（code=0, 20 条, total=4185）→ 紧接着完整采集第 1 页即 **412**；412 返回体加载 `412.js`(jsjiami v7 混淆) + `security.bilibili.com/th/captcha/get` + `sha256` + cookie 库 | ❌ **真根因**——需 JS 求解挑战 |

**关键证据（412 返回体片段）**：
```html
<script src="//security.bilibili.com/static/js/412.js"></script>      <!-- jsjiami.com.v7 混淆, 30KB -->
<script src="//security.bilibili.com/static/js/sha256.min.js"></script>
<script src="//security.bilibili.com/static/js/js.cookie.min.js"></script>
<noscript>错误：412</noscript>
<!-- 412.js 内明文端点: getCaptherUrl='.../th/captcha/get', getIPUrl='.../412' -->
```

## 决定性实验

```
底层 client: curl_cffi  (浏览器级TLS)
>>> 单页 get_comments(pn=1):
✅ 成功! replies=20 条, page.count=4185
>>> 紧接着完整采集 (python3 -m bili2okf):
❌ 第 1 页即 412: "由于触发哔哩哔哩安全风控策略，该次访问请求被拒绝"
```
→ 单次过、连续 2 次触发 → **reply 端点请求计数极严 + 触发后需 JS 解挑战**。浏览器会跑 412.js 自动解；脚本无 JS 引擎，卡在挑战页。**这就是「浏览器能、脚本不能」的最终答案。**

## github-gem-seeker 阶段记录

**阶段 3 门禁库 + 血缘搜索**（gh CLI 未装、无 GITHUB_TOKEN → 降级走未认证 GitHub API 10 req/h + raw README）：
- 门禁库候选：`lexiforest/curl_cffi` ★5877（模拟 Chrome TLS）→ **已被 bilibili-api 默认集成，无需自己接**
- 血缘命中：`ManiaAmaeOvo/bilibili_comment_scraper_webui` ★68 —— **基于 Playwright 的 B站评论抓取**，印证 Playwright 是业界公认解法
- `Nemo2011/bilibili-api` 关键 issues：#877（curl_cffi 绕指纹请求）、#979（QR 缺 buvid3，已修）、#1012（412 普遍）、#940/#946（CurlCFFIClient 已内置）

**阶段 4-5 质量评估 + 复用决策**：

| 方案 | 门禁库 | 可靠性 | 复杂度 | 现成轮子 | 裁决 |
| :-- | :-- | :--: | :--: | :-- | :-- |
| **A. Playwright cookie 桥接** | playwright | ★★★★★ | 中 | ★68 现成 | ✅ **首选（工程化）** |
| **C. 用户手动导出 cookie** | 无（用户 F12） | ★★★★★ | 低 | — | ✅ **首选（5 分钟验证根因）** |
| B. 逆向 412.js | 手写 | ★ | 极高 | 无（jsjiami v7 + captcha） | ❌ 不划算 |
| D. 移动端/cursor API | bilibili-api app | ★★ | 中 | 未验证 | ⚠ 待验证 |
| E. 降频规避（sleep 30s） | fetch.py | ★★ | 低 | — | ❌ 209 页×30s=1.7h，且阈值波动 |

## 推荐方案：Playwright cookie 桥接（方案 A）

**原理**：412 挑战必须 JS 求解 → 让真浏览器解一次 → 导出通过后的 cookie/token → 注入 `Credential` → 后续 bilibili-api（curl_cffi）翻页带此 cookie 即可过。**不是每次都开浏览器采集**，而是「浏览器解 1 次挑战，token 有效期内纯协议翻页」。

**实现要点**（参考 `bilibili_comment_scraper_webui`）：
1. `playwright` 启动 headless Chrome（或复用用户已登录的浏览器 `storage_state`）
2. 访问 `https://www.bilibili.com/video/BV1YhzMB6EMQ#reply` → 412.js 自动解挑战（若需滑块，Playwright 可注入交互）
3. `context.cookies()` 导出完整 cookie 集（含 412.js 写的验证 token）
4. 注入 `Credential(sessdata=..., buvid3=..., dedeuserid=..., <token cookie>)`
5. `comment.get_comments` 翻页（curl_cffi 默认），带 token cookie 过挑战

**降级/最快验证（方案 C）**：用户浏览器访问该视频 → F12 → Application/Network 复制完整 cookie → 粘贴注入，5 分钟验证「cookie 桥接是否真能过翻页」。**先 C 验证根因，再决定是否工程化 A。**

## 诚实声明

**已验证（有直接证据）**：
- curl_cffi 是 bilibili-api 17.4.2 默认 client（`get_selected_client()` 实测）
- session.json cookie 主集齐全（buvid3/4/SESSDATA/bili_jct/ac_time_value）
- 单次 get_comments 成功（code=0, 20 条, total=4185）
- 412 返回体加载 412.js（jsjiami v7）+ captcha 端点
- 存在 Playwright 做 B站评论的现成项目（★68）

**推断（基于证据，未完整验证）**：
- 412.js 是「captcha + sha256 token」挑战（基于混淆中露出的 `th/captcha/get` 端点名 + sha256 库，**未完整逆向**——jsjiami v7 混淆，刻意不逆向以控成本 §5）
- Playwright cookie 桥接「必然有效」（基于「浏览器能看」这一用户铁证 + 现成项目存在，但**未在本环境实测** Playwright 路径——需用户决策后实现）

**未验证**：方案 D（移动端 API 风控阈值是否更低）—— 留作备选。
