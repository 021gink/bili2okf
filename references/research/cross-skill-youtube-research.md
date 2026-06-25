# 跨技能对比:youtube-video-research × bili2okf(取长补短,2026-06-23)

## 背景

用户提出:把 bili2okf 与 `F:\prompt\manus-agent\skills\youtube-video-research.zip`(6 文件:SKILL.md
+ references/prompt-templates.md + company/person/travel-research.md)对比,取长补短。

## 两者本质定位

| 维度 | youtube-video-research | bili2okf |
|:---|:---|:---|
| **数据源** | YouTube **视频本身**(画面+音频,多模态) | B站 **评论 + 字幕**(UGC 文本) |
| **核心工具** | `manus-analyze-video`(多模态 LLM 看视频) | curl_cffi + browser-act(采文本)+ bilibili-api |
| **形态** | 纯 skill(无代码,假设 manus 工具可用) | Python 采集工具 + skill(自写采集层) |
| **解决的核心难题** | prompt 如何榨干视频信息密度 | WAF/412/登录/分页反爬 |
| **产出** | quote-rich 研究报告(线性长文) | OKF bundle(结构化可检索:videos/transcripts/comments/insights) |
| **量级** | 高音量:12-20 视频 × 多主题 | 单视频全量评论(几百~上千条) |
| **价值判断哲学** | 按权威性/播放量选视频(隐式热度) | 赞数 ≠ 价值(显式反热度) |

## 根本差异(诚实,不可直接合并)

**数据源不同导致不可互换**:youtube-video-research 分析「视频里说了什么」(CEO 访谈/会议演讲/纪录片),
需要多模态理解画面+语音;bili2okf 分析「观众对视频的反应」(评论区讨论),只需文本理解。两者是
**互补的研究维度**(创作者主张 vs 受众反应),不是替代关系。

**能力盲区**:bili2okf **没有视频内容分析层**——它采 CC 字幕(UP 主主张的文本),但不分析视频
画面/音频;youtube-video-research **没有采集韧性层**——完全依赖 manus 工具,工具不可用即停摆。

## bili2okf 可借鉴 youtube-video-research 的(按 ROI 排序)

### 1.【高 ROI】高密度 prompt 工程 → 强化 discussion-distill.md

youtube-video-research 的核心论据(有 A/B 测试支撑):**prompt 设计完全决定输出质量**——结构化
引用型 prompt 比泛「summarize」产出 **2.4x 内容、12 直接引用 vs 0、18 数据点 vs 6**(同一视频)。
它的 5 条硬规则:bilibili2okf 的 discussion-distill.md 已做到 2 条(结构化分节、信息密度判断),
缺 3 条:

| youtube 硬规则 | bili2okf 现状 | 差距 |
|:---|:---|:---|
| 强制直接引用原文(8-10 条,带引号) | 「保留发言者标识 [用户名]」但允许 LLM 转述 | **缺**:未强制引用评论原文 |
| 强制穷尽数据(所有数字/日期/链接) | 「数字、专有名词、链接原样保留」(压缩阶段) | 基本到位 |
| 结构化分节(A-F) | 主题分组输出 | 到位 |
| 情感/立场评级 | 有「类型」(主张/反驳/补充)但无情感强度 | **缺**:无立场强度 |
| 明确允许长输出 | 「密度优先」但未明确反「过度压缩」 | **弱**:穴居人压缩可能伤信息 |

### 2.【高 ROI】引用密度规则 → insights 产出格式

youtube Rule 1:**每 300 字 ≥1 blockquote 引用**,每个引用带数字溯源 [n] + 发言者归属。
bili2okf 现在的 insights 输出是 bullet 点(主题分组),**没有强制引用评论原文**——LLM 可能
转述失真。借鉴:每个主题的关键观点必须带评论原文 blockquote + `[用户名]`,而非转述。

### 3.【中 ROI】轻量三角验证 → 标注「事实声明 vs 主观意见」

youtube Step 4:视频声明 ≠ 事实,必须 web search 交叉验证。
bili2okf 的 discussion-distill 只在评论内部做图谱,**不验证评论主张的真实性**。借鉴(轻量版,
不强求 web search):对评论中的**事实性主张**(「作者数据造假」「这技术有毒」),标注「待验证/
事实声明」;对主观意见(「不好看」「牛逼」)标注「主观」。让 insights 读者知道哪些可验证、
哪些是情绪。

### 4.【中 ROI】质量护栏表 → 写进 SKILL.md

youtube 的 Quality Safeguards 表(9 条常见错误 vs 正确做法)非常实用。bili2okf 的 SKILL.md 有
「能力边界」表(数据维度)但**没有「提炼常见错误」护栏表**。借鉴:加一张 distill 护栏表
(评论太少怎么办/全是噪声怎么办/高赞全是求资源怎么办/分歧被压平怎么办)。

### 5.【低 ROI·未来扩展】主题分解研究法 → 多视频跨视频研究

youtube:研究目标 → 4-6 主题 → 每主题 2-3 视频 → 12-20 视频。
bili2okf 现在是**单视频**。借鉴(若未来扩展到「UP 主多视频研究」或「某话题跨 B站视频舆情」):
先分解主题,再跨视频聚类评论。**当前单视频 scope 不做**,记录为扩展点。

### 6.【低 ROI】失败兜底清单 → discussion-distill 的边界处理

youtube:视频删除/无转录/太长 → search 找替代,不中断。
bili2okf:评论采集 412 已有 fallback(browser-act)。但 discussion-distill prompt **没说**
评论太少(<10 条)怎么办、全是噪声(全是「三连」「求资源」)怎么办。借鉴:加兜底(评论不足
时诚实声明「样本不足」,而非硬凑主题)。

## youtube-video-research 可借鉴 bili2okf 的(反向)

1. **采集韧性层**:youtube 假设 manus 工具可用,无 fallback;bili2okf 的「主方法+fallback」
   韧性设计(主 412 → 切 browser-act)是它缺的。
2. **结构化产出**:youtube 是线性报告;bili2okf 的 OKF bundle(videos/transcripts/comments/insights
   分层 + frontmatter + index)是**可检索知识库**,可二次加工。youtube 报告可考虑结构化。
3. **赞数≠价值哲学**:youtube 选视频仍隐式依赖播放量/权威性;bili2okf 的「低赞金子也要留」
   是对「按热度排序」的根本修正。youtube 可借鉴:低播放的深度技术视频可能比百万播放营销视频
   更有研究价值。
4. **观点图谱(多关系)**:youtube 的 bull-bear 是二分;bili2okf 的观点图谱更细
   (主张/反驳/补充/追问的图谱边)。多视频综合时可借鉴图谱式关系建模。

## 本次应用的改动(低风险高 ROI)

只动 `references/discussion-distill.md`(会话内 LLM 提炼的核心 prompt),不动采集/蒸馏/render 代码:

1. **加「直接引用评论原文」约束**(强化现有「保留 [用户名]」理念,非新理念):
   每个主题的关键观点必须带评论原文 blockquote,而非 LLM 转述——防转述失真。
2. **加「事实声明 vs 主观意见」标注**(轻量三角验证):让 insights 读者区分可验证与情绪。
3. **加「立场强度」维度**(扩充现有「类型」):每条观点标注立场强度(强/中/弱/中立)。

未应用(记录供选):
- 引用密度硬指标(每 300 字 ≥1 引用):B站评论短,硬指标可能伤可读性,改为「每主题 ≥1 原文引用」。
- 情感评级用数值(1-5):过重,用「强/中/弱」定性。
- SKILL.md 护栏表:单独改动,本次只聚焦 prompt 核心。
- 多视频主题分解:超当前 scope。

## 验证

- 改动后重读 discussion-distill.md 确认与现有铁律(赞数≠价值、分歧显式化、穴居人压缩)无矛盾。
- 未跑实际提炼(需先有采集好的评论原料 + 会话内 LLM 执行,非确定性,无法单元测试)。prompt
  自洽性靠静态 review。
