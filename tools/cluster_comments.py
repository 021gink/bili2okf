#!/usr/bin/env python3
"""评论主题分桶预处理 —— 调用 bili2okf.topics 把评论按语义聚成主题桶。

BERTopic 核心已抽到通用模块 `bili2okf/topics.py`（支持评论 / 视频内容 / 多视频
等任意文本集合的主题提取）。本脚本只负责评论特有部分:
  - 解析 comments/{bvid}.md 的评论表格(parse_comments)
  - 评论特有渲染(每条带 [uname] 出处 + like/rcount 上下文)
  - CLI 入口

设计依据:
  - references/discussion-distill.md「聚类策略」:>1000 评论(超 Claude context)用算法预处理
  - references/research/comment-opinion-mining-survey.md:arXiv:2509.19365 验证 BERTopic+LLM 混合方法在短文本最优

关键边界(不可绕过):
  BERTopic 只做「按主题分桶」。向量聚类只算语义相似度,做不出「反驳 / 支持 / 补充」
  这种图谱边——那仍需 LLM 在每桶内做观点图谱提炼(见 references/discussion-distill.md
  Step 2-3)。即 BERTopic 负责规模、LLM 负责关系,互补不替代。

依赖(可选,装在 venv,不污染系统 Python,避开 PEP 668)——见 requirements-cluster.txt:
    python3 -m venv bili2okf/.venv
    bili2okf/.venv/bin/pip install -r bili2okf/requirements-cluster.txt
    # 拖入 torch / sentence-transformers / umap-learn / hdbscan / scikit-learn / jieba / bertopic

用法(在 bili2okf 父目录):
    bili2okf/.venv/bin/python bili2okf/scripts/cluster_comments.py okf_bundle/comments/BVxxxx.md
    bili2okf/.venv/bin/python bili2okf/scripts/cluster_comments.py okf_bundle/comments/BVxxxx.md \\
        --out okf_bundle/topics --min-topic-size 3
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

# 脚本直接运行时 sys.path[0] 是 scripts/,而非 bili2okf 包父目录——补上以便导入包内 topics 模块。
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bili2okf import topics  # 通用 BERTopic 模块(cluster / buckets)


def _fm_field(text: str, key: str) -> str | None:
    m = re.search(rf"^\s*{re.escape(key)}\s*:\s*'?(?P<val>[^\n']*?)'?\s*$", text, re.MULTILINE)
    return m.group("val").strip() if m else None


def parse_comments(text: str) -> list[dict]:
    """解析 comments/{bvid}.md 的评论表格（与 render._comments_concept 生成格式对称）。

    render 生成的行：`| {like} | {rcount} | {uname} | {message[:200]} |`
    message 内的 `|` 已被 render 替换为 `/`、换行替换为空格，故行内无额外 `|`。
    """
    comments: list[dict] = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 6 or not parts[1].isdigit():
            continue  # 跳过表头 / 分隔行
        msg = "|".join(parts[4:-1]).strip()
        if not msg:
            continue
        comments.append({
            "uname": parts[3],
            "message": msg,
            "like": int(parts[1]),
            "rcount": int(parts[2]),
        })
    return comments


def _truncate(s: str, n: int) -> str:
    s = s.replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def render_topics_md(bvid: str, comments: list[dict], result: topics.TopicResult) -> str:
    """评论特有渲染:每桶成员带 [uname] 出处(通用 topics.render_buckets_md 无此列)。

    数据来自 topics.buckets(result):doc_idx 指回原序,与 comments 同序,故 comments[i] 可取。
    """
    bs = topics.buckets(result)
    real = [b for b in bs if b["topic_id"] != -1]
    noise = next((b for b in bs if b["topic_id"] == -1), None)
    noise_count = noise["count"] if noise else 0

    frontmatter = [
        "---",
        "type: Comment Topic Buckets",
        f"resource: https://www.bilibili.com/video/{bvid}",
        f"title: 主题分桶 · {bvid}",
        f"description: BERTopic 主题分桶（{len(comments)} 条 → {len(real)} 主题），discussion-distill 预处理（非观点图谱）",
        "tags:",
        "- bilibili",
        "- topics",
        "- bertopic",
        f"timestamp: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}",
        f"bvid: {bvid}",
        f"model: {result.model_name}",
        f"doc_count: {len(comments)}",
        f"topic_count: {len(real)}",
        f"noise_count: {noise_count}",
        "status: preprocessed",
        "---",
        "",
    ]

    body = [
        f"# 主题分桶 · {bvid}（{len(comments)} 条评论 → {len(real)} 主题）",
        "",
        "> ⚠️ **边界**：这是 BERTopic **主题分桶预处理**，不是观点图谱。",
        "> 向量聚类只算语义相似度，做不出「反驳 / 支持 / 补充」关系。",
        f"> 分桶后**仍需 LLM 在每桶内做观点图谱提炼** → `insights/{bvid}.md`（见 `references/discussion-distill.md` Step 2–3）。",
        "> BERTopic 负责规模、LLM 负责关系，互补不替代。",
        "",
        "## 模型与参数",
        "",
        f"- embedding: `{result.model_name}`（sentence-transformers，多语言含中文）",
        "- 降维/聚类: UMAP(cosine) → HDBSCAN",
        f"- min_cluster_size: {result.min_topic_size}",
        "- 主题词: c-TF-IDF（jieba 中文分词，≥2 字符，B 站表情码已剔除）",
        f"- 噪声（HDBSCAN 未归簇）: {noise_count} 条",
        "",
        "## 主题桶",
        "",
    ]

    for b in real:
        members = [comments[i] for i in b["doc_idx"]]
        word_str = " ".join(f"{w}({s:.2f})" for w, s in b["words"]) or "(无)"
        body.append(f"### 主题 {b['topic_id']} · {b['count']} 条  —  {b['label']}")
        body.append("")
        body.append(f"- **c-TF-IDF 代表词**: {word_str}")
        shown = members[:5]
        body.append(f"- **代表评论**（{len(members)} 条，展示 {len(shown)}）:")
        for c in shown:
            body.append(f"  - [{c['uname']}] {_truncate(c['message'], 120)}")
        body.append("")

    body.append("## 噪声（HDBSCAN 未归簇）")
    body.append("")
    if noise_count:
        noise_members = [comments[i] for i in noise["doc_idx"]]
        shown = noise_members[:20]
        body.append(
            f"密度不足以成簇的评论（共 {noise_count} 条，多为「求分享/已三连」短噪声"
            f"或孤立观点，展示 {len(shown)}）:"
        )
        body.append("")
        for c in shown:
            body.append(f"- [{c['uname']}] {_truncate(c['message'], 100)}")
    else:
        body.append("（无噪声，全部评论已归簇）")
    body.append("")
    body.append("---")
    body.append(
        f"输入: [/comments/{bvid}](/comments/{bvid}.md) | "
        f"下游: [/insights/{bvid}](/insights/{bvid}.md)（LLM 观点图谱提炼，赞数≠价值）"
    )

    return "\n".join(frontmatter + body) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(
        description=(
            "BERTopic 主题分桶：把 comments/{bvid}.md 的评论按语义聚成主题桶"
            "（discussion-distill 的 >1000 评论可选预处理）"
        ),
    )
    ap.add_argument("comments_file", help="comments/{bvid}.md 路径")
    ap.add_argument("--out", help="输出目录（默认 {comments 的父目录}/topics/）")
    ap.add_argument("--bvid", help="覆盖 BV 号（默认从 frontmatter 或文件名推断）")
    ap.add_argument(
        "--model", default=topics.DEFAULT_MODEL,
        help=f"sentence-transformers 模型（默认 {topics.DEFAULT_MODEL}，多语言含中文）",
    )
    ap.add_argument(
        "--min-topic-size", type=int, default=5, dest="min_topic_size",
        help="HDBSCAN min_cluster_size（越小主题越细；百条规模建议 3–5）",
    )
    ap.add_argument("--no-write", action="store_true", help="只打印到 stdout，不写 topics/{bvid}.md")
    args = ap.parse_args()

    comments_path = Path(args.comments_file)
    if not comments_path.is_file():
        sys.exit(f"[error] 找不到评论文件: {comments_path}")
    text = comments_path.read_text(encoding="utf-8")
    comments = parse_comments(text)
    if not comments:
        sys.exit(f"[error] 未从 {comments_path} 解析到评论（表格行格式: | like | rcount | uname | message |）")
    if len(comments) < 10:
        print(
            f"[warn] 仅 {len(comments)} 条评论，BERTopic 聚类质量可能不佳"
            f"（本脚本触发场景是 >1000 条超 context；少量评论 LLM 直聚类即可）",
            file=sys.stderr,
        )

    bvid = args.bvid or _fm_field(text, "bvid") or comments_path.stem
    docs = [c["message"] for c in comments]

    print(
        f"[info] 聚类 {len(docs)} 条评论 | model={args.model} | "
        f"min_topic_size={args.min_topic_size} | bvid={bvid}",
        file=sys.stderr,
    )

    # BERTopic 核心在 bili2okf.topics.cluster(通用模块);缺依赖或空输入返回 None。
    result = topics.cluster(docs, min_topic_size=args.min_topic_size, model=args.model)
    if result is None:
        sys.exit(
            "[error] 聚类失败(缺依赖或 docs 为空)。装依赖见上方 [topics] 提示或 "
            "requirements-cluster.txt;少量评论可直接交 LLM 聚类。"
        )

    md = render_topics_md(bvid, comments, result)
    print("\n" + md)

    if not args.no_write:
        out_dir = Path(args.out) if args.out else comments_path.parent.parent / "topics"
        out_path = out_dir / f"{bvid}.md"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")
        print(f"\n[done] 写入 {out_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
