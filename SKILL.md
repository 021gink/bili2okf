---
name: bili2okf
description: 把 B站（bilibili）视频蒸馏为 OKF (Open Knowledge Format) 知识库 Bundle 的工具——**视频知识萃取**，不是单纯的评论采集。当用户想"把这个 B站视频整理成笔记/知识库""把这个视频讲了什么压缩成文档""采集某个 BV 号的评论和字幕""分析这个视频下的讨论""提取视频字幕做摘要""把 up 主的视频沉淀成可检索的概念"时使用。它采集视频元数据 + CC 字幕全文 + 全量评论（登录态自动获取，非首页 4 条样本），蒸馏为符合 OKF v0.1 的结构化 Concept，再由 Claude 做**两层提炼**——① 用 `content-distill` 把视频内容（字幕）压缩成结构化知识文档（类 LLM-WIKI，创作者主张）② 用 `discussion-distill` 从评论中提炼有价值的讨论观点（受众反应，赞数 ≠ 价值，低赞技术反驳是金子，高赞"求资源"是噪声，按语义聚类分组、让分歧显式）。无 CC 字幕时走 ASR（FunASR）补字幕再提炼。登录认证集成 bilibili-api 的扫码登录（终端二维码，自动获取/持久化 SESSDATA，零硬编码）。务必在以下场景主动触发：用户给了一个 bilibili.com/video/BV... 链接并想留存/分析其内容；用户要做 B站 视频内容研究、舆情分析、评论挖掘、字幕提取；用户要把视频内容接入 Claude 会话做二次加工（视频内容压缩、讨论观点提炼）。另：用户给**模糊需求**（非具体 BV 号）想找最契合的 B站视频时，先用 `search` 子命令召回候选（`references/search-distill.md` 重排选最契合），再采集——先发现后萃取。
---

# bili2okf

把一个 B站 视频蒸馏成一份 OKF 知识库 Bundle——采集结构化元数据、字幕全文、**全量评论原料**，再由 Claude 会话做**两层提炼**：① `references/content-distill.md` 把视频内容压缩成知识文档（创作者主张）② `references/discussion-distill.md` 从评论中提炼有价值观点（受众反应，赞数 ≠ 价值，按语义聚类分组，让分歧显式）。两层合起来才是完整的视频知识文档（类 LLM-WIKI）。

## 何时用 / 何时改用别的

**用本 skill**：用户给了 B站 视频链接（BV 号），想把它的内容（元数据 / 字幕 / 评论）变成可检索、可二次加工的知识结构——尤其当后续要做**视频内容压缩**、评论价值判断、字幕摘要、讨论分析时。OKF Concept 是天然的 Claude 加工对象。

**用户只有模糊需求（没有 BV 号）**：先 `bili2okf search "<需求>"` 召回候选，让 Claude 用 `references/search-distill.md` 重排选最契合的，再 `bili2okf <bvid>` 采集——**先发现后萃取**。

**改用通用网页抓取**：用户要的是视频本身（下载 mp4）或弹幕，不是"内容蒸馏为知识库"——本 skill 不下载媒体文件（ASR 只为补字幕临时取音频，不落盘成产出物）。

## 前置（一次性）

> ⚠️ **运行目录与 Python**：在 **bili2okf 的父目录**执行，且**必须用 `.venv/bin/python`**——ASR 的 funasr/yt-dlp 装在 venv，用系统 `python3` 跑到 ASR 阶段会报 `No module named 'funasr'`。在 bili2okf 目录内运行则报 `No module named bili2okf`。

```bash
# 1. 创建 .venv 并装依赖（在 bili2okf 父目录执行）—— ASR/聚类是重依赖（funasr/torch ~800MB / bertopic），必须装 venv，不能系统 python
python3 -m venv bili2okf/.venv
bili2okf/.venv/bin/pip install -r bili2okf/requirements.txt   # PyYAML/bilibili-api + funasr/bertopic 全装进 venv

# 2. 首次登录（终端打印二维码，用 B站 APP 扫一次码；自动获取 SESSDATA 并持久化到 ~/.bili2okf/session.json）
bili2okf/.venv/bin/python -m bili2okf --login
```

登录是**自动获取**的：终端 ASCII 二维码 → 用户 B站 APP 扫码 → 自动拿到 SESSDATA（零硬编码，不要求用户手动从浏览器复制 cookie）。SESSDATA 半年有效，持久化后下次直接复用，过期再扫一次。

## 用法

```bash
# 在 bili2okf 父目录运行，用 .venv 的 python（系统 python3 找不到 funasr/yt-dlp → ASR 失败）
bili2okf/.venv/bin/python -m bili2okf BV1xxxxxx                       # 采集（全量评论 + 无CC字幕自动 ASR）→ okf_bundle/
bili2okf/.venv/bin/python -m bili2okf BV1xxxxxx --out my_notes/       # 指定输出目录（默认 okf_bundle/）
bili2okf/.venv/bin/python -m bili2okf BV1xxxxxx --no-asr             # 无 CC 字幕时不走 ASR（默认自动 ASR，需 venv 里的 funasr）
bili2okf/.venv/bin/python -m bili2okf BV1xxxxxx --only comments      # 只采评论（字幕/评论解耦：跳过字幕与 ASR）
bili2okf/.venv/bin/python -m bili2okf BV1xxxxxx --only meta,transcript  # 只采元数据+字幕（跳过评论，不要求登录）
bili2okf/.venv/bin/python -m bili2okf search "LLM agent 架构" --top 5  # 模糊需求搜视频（确定性，免登录，结果不进 Bundle）
bili2okf/.venv/bin/python -m bili2okf search "AI 教程" --order pubdate  # 最新排序（totalrank/click/pubdate/scores/stow/dm）
# 模糊需求编排：search 召回候选 → references/search-distill.md 重排选最契合 → bili2okf <bvid> 采集 → content/discussion-distill 提炼
# 采集后：① 读 transcripts/{bvid}.md + videos/{bvid}.md → 用 references/content-distill.md 提炼视频内容 → content/{bvid}.md
#         ② 读 comments/{bvid}.md + videos/{bvid}.md → 用 references/discussion-distill.md 提炼评论观点 → insights/{bvid}.md
```

Claude 会话里，确保 cwd 是 bili2okf 的父目录（本仓库即仓库根），用 `bili2okf/.venv/bin/python -m bili2okf <BV>` 启动——**勿用系统 python3**，否则无 CC 字幕时 ASR 报 `No module named 'funasr'`。

## 产出（OKF Bundle）

```
okf_bundle/
├── index.md              # 自动生成（okf_version: "0.1"）
├── videos/{bvid}.md      # type: Bilibili Video（元数据/互动数据/简介）
├── transcripts/{bvid}.md # type: Transcript（字幕全文带时间轴；视频有 CC 字幕时，无字幕待 ASR）
├── comments/{bvid}.md    # type: Comment Digest（全量评论原料，赞数≠价值，待提炼）
├── content/{bvid}.md     # ⚠ 采集层不生成——由 Claude 读 references/content-distill.md 从字幕提炼后写入
├── insights/{bvid}.md    # ⚠ 采集层不生成——由 Claude 读 references/discussion-distill.md 提炼评论观点后写入
└── log.md                # 采集历史
```

每个 Concept 符合 OKF v0.1（YAML frontmatter + 非空 `type`）。用验证器确认（脚本在 `tools/`，非仓库根）：

```bash
bili2okf/.venv/bin/python bili2okf/tools/okf_validate.py okf_bundle/ --strict   # → ✅ conformant (OKF v0.1): 全部 Concept 合规
```

## 价值提炼闭环（采集后由 Claude 会话加工，两层互补）

bili2okf 只做**确定性蒸馏**（全量评论去重去空、字幕时间轴）——客观、可复现，**绝不按赞数预筛、绝不 LLM 脑补**。主观提炼由 Claude 会话完成，**两层互补**——视频内容（创作者主张）+ 评论观点（受众反应）合起来才是完整的视频知识文档。

### ① 视频内容提炼 → `content/{bvid}.md`（创作者主张）

用 `references/content-distill.md`：读 `transcripts/{bvid}.md`（字幕全文）+ `videos/{bvid}.md`（上下文），把**视频本身讲了什么**压缩成结构化知识文档（类 LLM-WIKI）。

- **基于字幕事实，不脑补**：每条核心论点至少 1 条字幕原文 blockquote（逐字，带时间戳 `[mm:ss]`），防转述失真。字幕没说的标「UP 主未明说」或「待验证」。
- **时间轴可定位**：关键要点标 `[mm:ss]`，读者可跳转视频片段。
- **压缩但保密度**：数字/专有名词/链接原样保留，宁可密集不过度概括（借鉴 youtube-video-research 实证：结构化引用型 prompt 比泛 summarize 产出 **2.4x 内容、12 直接引用 vs 0、18 数据点 vs 6**）。
- **无字幕**：标「无字幕，内容提炼不可用——需先 ASR」（见能力边界），诚实声明优于基于简介硬凑。

### ② 评论观点提炼 → `insights/{bvid}.md`（受众反应）

用 `references/discussion-distill.md`：

- **核心铁律——赞数 ≠ 价值**：高赞"已三连求分享"是噪声（丢弃），低赞详细技术反驳是金子（保留）。只按信息密度判断。
- **语义聚类（默认，零依赖）**：LLM 理解语义关系（反驳/补充/追问）做图谱聚类 + 主题分组，能让分歧显式（`[A] 主张 X → [B] 用 Y 反驳`）。
- **算法聚类（可选，评论 >1000 超出 context 时）**：`tools/cluster_comments.py`（BERTopic 主题分桶，核心在 `bili2okf/topics.py`）做预处理，再由 LLM 做观点图谱——向量聚类做不出「反驳」关系，分桶后仍需 LLM 归约。详见 `references/discussion-distill.md` 聚类策略。
- **流程**：读 `comments/{bvid}.md` 原料 + `videos/{bvid}.md` 上下文 → 4 步提炼（理解视频 → 观点图谱 → 主题聚类 → 中文穴居人压缩）→ 写 `insights/{bvid}.md`。

典型闭环：`bili2okf 采集 → content-distill 提炼视频内容 → discussion-distill 提炼评论观点 → 双 Concept 沉淀`。

## 能力边界（诚实声明）

| 数据 | 免登录 | 说明 |
|:---|:---:|:---|
| 视频元数据（标题/简介/封面/互动数据） | ✅ | `view` 接口 |
| 字幕（CC 字幕全文） | ✅ | 仅当视频有公开 CC 字幕；无字幕/版权锁定视频跳过 |
| **ASR 补字幕（无 CC 字幕时）** | ✅ 可选依赖 | `bili2okf/asr.py`：yt-dlp 取音频 + FunASR 转写（fsmn-vad + SenseVoiceSmall + ct-punc）生成带时间轴 transcript（与 CC 字幕下游等价，自动触发），再走 content-distill。依赖装在 `.venv`（funasr/pydub/yt-dlp，见 requirements.txt）+ 系统 ffmpeg，须用 `.venv/bin/python` 启动才生效；`--no-asr` 可禁用。参考本地 `视频字幕.py` |
| **视频搜索（模糊需求找视频）** | ✅ | `bili2okf search.py`：bilibili-api.search 免登录召回候选（综合/播放/最新排序），空 bvid 已过滤；结果不进 Bundle，配合 `references/search-distill.md` 重排选最契合 |
| 全量评论 | ⚠️ 需登录 | 扫码登录后（`--login`）采全量；不登录只采免认证的首页样本 |

## 设计

| 原子 | 决策 | 复用对象 |
|:---|:---|:---|
| OKF 序列化 + index 生成 | **直接复用** | 官方 `okf_lib.py`（patelisii/OKF-Claude-Code） |
| B站 登录认证（QR + 持久化） | **集成** | bilibili-api `QrCodeLogin` + `Credential` |
| 全量评论采集 | **集成** | bilibili-api `get_comments_lazy`（offset 链表分页） |
| 蒸馏（去重 / 去空 / 时间轴） | **自建** | 确定性规则，不调 LLM，不按赞预筛 |
| 视频内容提炼（字幕→知识文档） | **会话内** | `references/content-distill.md`（基于字幕事实 + 时间轴 + blockquote 溯源） |
| 讨论观点提炼（聚类 / 提炼） | **会话内** | `references/discussion-distill.md`（语义聚类 + 赞数≠价值） |
| 视频搜索（模糊需求→最契合视频） | **混合** | `bili2okf search.py`（确定性召回，免登录）+ `references/search-distill.md`（会话内重排，契合度>热度，引字段原文） |

集成 bilibili-api 的理由：登录认证 + 全量评论是协议复杂、易变、坑多的原子（-352 风控、wbi 签名、cookie 刷新、分页边界、楼中楼结构），工业级库已解决，手写会反复踩坑（参见 bilibili-api issue #979：QR 登录 cookie 缺 buvid3）。

## 测试（`evals/evals.json`）

三大核心场景，覆盖双层提炼 + ASR + 去噪：(1) 有字幕视频完整知识萃取（content+insights 双 Concept）(2) 无字幕视频自动 ASR 补字幕 (3) 评论去噪保金子（赞数≠价值）。bundle 结构合规性由 `tools/okf_validate.py` 客观校验，知识文档质量以人工评审为主。
