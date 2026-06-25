"""主题提取模块(BERTopic):把任意文本集合按语义聚成主题桶。

模块化自 scripts/cluster_comments.py 的 BERTopic 核心支持:
  - 评论主题(scripts/cluster_comments.py 调用——评论观点分桶预处理)
  - 视频内容主题(未来:多个 content-distill 结果做主题归纳)
  - 多视频主题(未来:跨视频主题挖掘)

任意文本输入(不绑评论结构),输出主题桶 + 代表词 + 成员索引,供上层渲染。

设计依据:references/research/comment-opinion-mining-survey.md(arXiv:2509.19365)
—— BERTopic 分桶 + LLM 归约 > BERTopic 内置归约(短文本最优)。

边界(不可绕过):BERTopic 只做主题分桶(向量语义相似度),做不出「反驳/支持/补充」
这种图谱边——仍需 LLM 在每桶内做观点图谱提炼。BERTopic 负责规模、LLM 负责关系。
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from typing import Any, Optional

DEFAULT_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"  # sentence-transformers 多语言含中文
_EMOJI_RE = re.compile(r"\[[^\]]*\]")  # B 站表情码:[doge] [星星眼]


@dataclass
class TopicResult:
    """BERTopic 聚类结果。通用,不绑评论。"""
    docs: list[str]              # 输入文本(原序)
    topics: list[int]            # 每篇文档的主题 id(-1 = HDBSCAN 噪声)
    topic_model: Any             # BERTopic 实例(可调 get_topic / get_topic_info)
    model_name: str
    min_topic_size: int


def _zh_tokenizer(text: str) -> list[str]:
    """c-TF-IDF 中文分词:去表情码 + jieba 切词 + 丢单字噪声。"""
    import jieba  # 延迟导入,缺依赖时 cluster() 友好报错
    cleaned = _EMOJI_RE.sub(" ", text)
    return [w for w in (x.strip() for x in jieba.lcut(cleaned)) if len(w) >= 2]


def cluster(
    docs: list[str],
    min_topic_size: int = 5,
    model: str = DEFAULT_MODEL,
) -> Optional[TopicResult]:
    """BERTopic 聚类任意文本集合 → TopicResult。

    docs: 任意文本(评论 / 视频内容摘要 / 多视频标题...)。
    min_topic_size: HDBSCAN min_cluster_size(越小主题越细;百条规模建议 3–5)。
    缺依赖或空输入返回 None(调用方优雅降级)。
    """
    if not docs:
        return None
    try:
        from bertopic import BERTopic
        from sentence_transformers import SentenceTransformer
        from sklearn.feature_extraction.text import CountVectorizer
    except ImportError as e:
        print(
            f"[topics] 缺聚类依赖:{e}\n"
            "  pip install bertopic jieba(或 requirements-cluster.txt)",
            file=sys.stderr,
        )
        return None
    embedding = SentenceTransformer(model)
    vectorizer = CountVectorizer(tokenizer=_zh_tokenizer, token_pattern=None)
    tm = BERTopic(
        embedding_model=embedding,
        vectorizer_model=vectorizer,
        min_topic_size=min_topic_size,
        calculate_probabilities=False,
        verbose=True,
    )
    topics, _ = tm.fit_transform(docs)
    return TopicResult(
        docs=docs, topics=topics, topic_model=tm,
        model_name=model, min_topic_size=min_topic_size,
    )


def buckets(result: TopicResult, top_words: int = 10) -> list[dict]:
    """提取主题桶:[{topic_id, count, label, words:[(w,score)], doc_idx:[int]}]。

    topic_id == -1 为噪声桶(HDBSCAN 未归簇)。
    doc_idx 指回 result.docs,供上层取原文(评论内容/视频标题等)。
    """
    info = result.topic_model.get_topic_info().to_dict("records")
    docs_by: dict[int, list[int]] = {}
    for i, tid in enumerate(result.topics):
        docs_by.setdefault(tid, []).append(i)
    out = []
    for r in info:
        tid = int(r["Topic"])
        words = result.topic_model.get_topic(tid) or []
        name = str(r["Name"])
        out.append({
            "topic_id": tid,
            "count": int(r["Count"]),
            "label": name.split("_", 1)[1] if "_" in name else name,
            "words": [(w, round(float(s), 3)) for w, s in words[:top_words]],
            "doc_idx": docs_by.get(tid, []),
        })
    return out


def render_buckets_md(
    title: str,
    result: TopicResult,
    source_label: str,
    source_path: str,
    downstream_path: str = "",
    show_members_per_bucket: int = 5,
    extra_meta: Optional[dict] = None,
) -> str:
    """通用主题桶 Markdown 渲染(不绑评论结构)。

    title / source_label / source_path / downstream_path 由调用方提供,
    使本模块可用于评论、视频内容、多视频等任意来源。
    """
    import time
    bs = buckets(result)
    real = [b for b in bs if b["topic_id"] != -1]
    noise = next((b for b in bs if b["topic_id"] == -1), None)
    meta = {
        "type": "Topic Buckets",
        "title": title,
        "description": f"BERTopic 主题分桶({len(result.docs)} 篇 → {len(real)} 主题);{source_label}预处理(非观点图谱)",
        "tags": ["bertopic", "topics"],
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "model": result.model_name,
        "min_topic_size": result.min_topic_size,
        "doc_count": len(result.docs),
        "topic_count": len(real),
        "noise_count": noise["count"] if noise else 0,
        "status": "preprocessed",
    }
    if extra_meta:
        meta.update(extra_meta)

    fm = ["---"]
    for k, v in meta.items():
        if isinstance(v, list):
            fm.append(f"{k}:")
            fm += [f"- {x}" for x in v]
        else:
            fm.append(f"{k}: {v}")
    fm += ["---", ""]

    body = [
        f"# {title}（{len(result.docs)} 篇 → {len(real)} 主题）",
        "",
        "> ⚠️ **边界**：BERTopic **主题分桶**,不是观点图谱。",
        "> 向量聚类只算语义相似度,做不出「反驳/支持/补充」关系。",
        f"> 分桶后仍需 LLM 归约/观点图谱提炼（见 {downstream_path}）。BERTopic 负责规模、LLM 负责关系。",
        "",
        "## 模型与参数",
        "",
        f"- embedding: `{result.model_name}`（sentence-transformers，多语言含中文）",
        "- 降维/聚类: UMAP(cosine) → HDBSCAN",
        f"- min_cluster_size: {result.min_topic_size}",
        "- 主题词: c-TF-IDF（jieba 中文分词，≥2 字符，表情码已剔除）",
        f"- 噪声（HDBSCAN 未归簇）: {noise['count'] if noise else 0} 篇",
        "",
        "## 主题桶",
        "",
    ]
    for b in real:
        word_str = " ".join(f"{w}({s})" for w, s in b["words"]) or "(无)"
        body.append(f"### 主题 {b['topic_id']} · {b['count']} 篇  —  {b['label']}")
        body.append("")
        body.append(f"- **c-TF-IDF 代表词**: {word_str}")
        members = b["doc_idx"][:show_members_per_bucket]
        body.append(f"- **代表文本**（{b['count']} 篇，展示 {len(members)}）:")
        for idx in members:
            doc = result.docs[idx].replace("\n", " ")
            body.append(f"  - {_truncate(doc, 120)}")
        body.append("")

    body.append("## 噪声（HDBSCAN 未归簇）")
    body.append("")
    if noise and noise["count"]:
        shown = noise["doc_idx"][:20]
        body.append(f"密度不足以成簇的文本（共 {noise['count']} 篇，展示 {len(shown)}）:")
        body.append("")
        for idx in shown:
            body.append(f"- {_truncate(result.docs[idx].replace(chr(10), ' '), 100)}")
    else:
        body.append("（无噪声，全部文本已归簇）")
    body.append("")
    body.append("---")
    link = f"输入: {source_path}"
    if downstream_path:
        link += f" | 下游: {downstream_path}"
    body.append(link)
    return "\n".join(fm + body) + "\n"


def _truncate(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"
