#!/usr/bin/env python3
"""bili2okf 端到端验证:检查每一步可正常运行。

用法(在 bili2okf 父目录运行,须用 venv python——与 `bili2okf/.venv/bin/python -m bili2okf` 一致):
  bili2okf/.venv/bin/python bili2okf/tools/verify_pipeline.py [BV号] [--max-pages N] [--no-network]

默认测 BV1uYLJ6jEvx(已知无 CC 字幕 + 702 评论,正好验证"无字幕→跳过"分支)。
每步独立报告 PASS/FAIL/SKIP,失败不中断(继续看哪些步坏)。
真实采集,但限页(默认 3 页)避免长时间等待 / 触发风控。

验证 8 步:环境 → 登录态 → 元数据 → 字幕 → 评论 → 蒸馏 → 渲染 → 产出结构 + OKF 合规。
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import shutil
import sys
import tempfile
from pathlib import Path

# 让 `import bili2okf` 可用:把 bili2okf 的父目录加入 sys.path
_BILI2OKF_PARENT = Path(__file__).resolve().parents[2]
if str(_BILI2OKF_PARENT) not in sys.path:
    sys.path.insert(0, str(_BILI2OKF_PARENT))

results: list[tuple[str, str, str]] = []  # (step, status, detail)
_MARK = {"PASS": "✅", "FAIL": "❌", "SKIP": "⏭️"}


def report(step: str, status: str, detail: str) -> None:
    print(f"  {_MARK.get(status, '•')} {step}: {detail}")
    results.append((step, status, detail))


def _summary() -> int:
    print(f"\n{'=' * 60}\n汇总\n{'=' * 60}")
    for step, status, _ in results:
        print(f"  {_MARK[status]} {step}")
    n_pass = sum(1 for _, s, _ in results if s == "PASS")
    n_fail = sum(1 for _, s, _ in results if s == "FAIL")
    n_skip = sum(1 for _, s, _ in results if s == "SKIP")
    print(f"\n  PASS={n_pass}  FAIL={n_fail}  SKIP={n_skip}")
    print(f"  {'管线就绪' if n_fail == 0 else '存在失败步骤,见上'}")
    return 0 if n_fail == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="bili2okf 端到端验证")
    ap.add_argument("bvid", nargs="?", default="BV1uYLJ6jEvx",
                    help="测试 BV号(默认 BV1uYLJ6jEvx)")
    ap.add_argument("--max-pages", type=int, default=3,
                    help="评论采集最大页数(默认 3,降低风控风险)")
    ap.add_argument("--no-network", action="store_true",
                    help="跳过真实网络采集(仅验证本地环节)")
    args = ap.parse_args()
    bvid = args.bvid

    print(f"\n{'=' * 60}\nbili2okf 端到端验证 · {bvid}\n{'=' * 60}")

    # ===== Step 0: 环境 =====
    print("\n[Step 0] 环境")
    try:
        import yaml
        import bilibili_api  # noqa: F401
        ff = shutil.which("ffmpeg")
        venv = _BILI2OKF_PARENT / "bili2okf" / ".venv"
        report("核心依赖(pyyaml/bilibili-api)", "PASS",
               f"py{sys.version.split()[0]}; ffmpeg={'有' if ff else '无'}; .venv={'有' if venv.exists() else '无'}")
    except Exception as e:
        report("核心依赖", "FAIL", str(e)[:80])
        return _summary()

    miss = []
    for m in ("torch", "funasr", "bertopic", "jieba"):
        try:
            importlib.import_module(m)
        except Exception:
            miss.append(m)
    report("ASR/聚类依赖就绪度", "PASS" if not miss else "SKIP",
           "torch/funasr/bertopic/jieba 全可用" if not miss
           else f"缺失 {miss}(阶段3 ASR / 阶段4 聚类需要)")

    # ===== Step 0.5: search 模块(确定性,免登录,独立——失败不阻塞主流程) =====
    print("\n[Step 0.5] search 模块(确定性,免登录)")
    try:
        from bili2okf import search
        sr = asyncio.run(search.search_videos("LLM agent", page_size=5))
        if sr["fetched"] and any(c["bvid"] for c in sr["results"]):
            report("search_videos", "PASS",
                   f"返回 {len(sr['results'])} 条候选,首条 {sr['results'][0]['bvid']}")
        elif sr.get("error"):
            report("search_videos", "FAIL", f"{sr['error'][:60]} ({sr.get('error_kind')})")
        else:
            report("search_videos", "FAIL", "fetched=True 但无候选")
    except Exception as e:
        report("search_videos", "FAIL", str(e)[:80])

    # ===== Step 1: 登录态 =====
    print("\n[Step 1] 登录态")
    cred = None
    try:
        from bili2okf import auth
        cred = auth.get_credential()
        report("session.json", "PASS" if cred else "FAIL",
               "登录态有效" if cred else "无效/不存在(需 bili2okf/.venv/bin/python -m bili2okf --login)")
    except Exception as e:
        report("session.json", "FAIL", str(e)[:80])

    # ===== Step 2: 元数据采集(免认证) =====
    print("\n[Step 2] 元数据采集(免认证 view 接口)")
    meta = None
    try:
        from bili2okf import fetch
        meta = fetch.fetch_video_meta(bvid)
        report("fetch_video_meta", "PASS",
               f"{meta['title'][:30]}… (aid={meta['aid']}, cid={meta['cid']})")
    except Exception as e:
        report("fetch_video_meta", "FAIL", str(e)[:80])
        return _summary()  # 元数据挂了,后续全无法跑

    # ===== Step 3: 字幕(CC 字幕检测) =====
    print("\n[Step 3] 字幕(CC 字幕检测)")
    sub_raw = None
    try:
        subs = meta.get("subtitle_list") or []
        if not subs:
            report("CC 字幕", "SKIP", "视频无公开 CC 字幕(当前行为:跳过 → 阶段3 将改 ASR 补字幕)")
        else:
            sub_raw = fetch.fetch_subtitle(subs[0]["subtitle_url"])
            if sub_raw and "error" not in sub_raw:
                report("fetch_subtitle", "PASS", f"CC 字幕 {len(sub_raw['segments'])} 段")
            else:
                report("fetch_subtitle", "FAIL",
                       str((sub_raw or {}).get("error", "空响应"))[:80])
    except Exception as e:
        report("CC 字幕", "FAIL", str(e)[:80])

    # ===== Step 4: 评论采集(真实网络) =====
    print(f"\n[Step 4] 评论采集(真实网络, max_pages={args.max_pages})")
    c_raw = None
    if cred is None:
        report("fetch_comments", "SKIP", "无登录态")
    elif args.no_network:
        report("fetch_comments", "SKIP", "--no-network")
    else:
        try:
            c_raw = asyncio.run(
                fetch.fetch_comments(meta["aid"], cred, max_pages=args.max_pages)
            )
            if c_raw["fetched"]:
                n, total = len(c_raw["comments"]), c_raw["total"]
                tag = f"  ⚠ {c_raw['error']}" if c_raw.get("error") else ""
                report("fetch_comments", "PASS",
                       f"{n} 条 / 共 {total:,} ({c_raw['mode']}, {c_raw['pages']} 页){tag}")
            else:
                report("fetch_comments", "FAIL",
                       f"fetched=False: {c_raw.get('error')}"[:80])
        except Exception as e:
            report("fetch_comments", "FAIL", str(e)[:80])

    # ===== Step 5: 蒸馏(确定性) =====
    print("\n[Step 5] 蒸馏(确定性规则)")
    distilled = None
    try:
        from bili2okf import distill
        c_for = c_raw or {"fetched": False, "total": 0, "comments": [], "mode": None}
        distilled = {
            "video": distill.distill_video(meta),
            "subtitle": distill.distill_subtitle(sub_raw),
            "comments": distill.distill_comments(c_for),
        }
        v, s, c = distilled["video"], distilled["subtitle"], distilled["comments"]
        report("distill", "PASS",
               f"video='{v['title'][:12]}…'; subtitle={'有' if s else '无'}; "
               f"comments available={c['available']}, all={len(c['all'])}")
    except Exception as e:
        report("distill", "FAIL", str(e)[:80])
        return _summary()

    # ===== Step 6: 渲染(OKF Bundle + validate) =====
    print("\n[Step 6] 渲染(OKF Bundle + 内置 validate)")
    out = Path(tempfile.mkdtemp(prefix="bili2okf_verify_"))
    try:
        from bili2okf import render
        bundle = render.render_bundle(distilled, out)
        report("render_bundle", "PASS", f"渲染到临时目录 {bundle}")
    except Exception as e:
        report("render_bundle", "FAIL", str(e)[:80])
        return _summary()

    # ===== Step 7: 产出结构 =====
    print("\n[Step 7] 产出结构")
    # content/insights 由会话提炼后写入（采集层不预生成空壳），故 must=False
    specs = [
        ("videos", True, ""),
        ("transcripts", bool(sub_raw), "无字幕,预期不生成"),
        ("comments", True, ""),
        ("content", False, "由会话提炼后写入,采集层不预生成"),
        ("insights", False, "由会话提炼后写入,采集层不预生成"),
    ]
    for sub_dir, must, skip_reason in specs:
        p = out / sub_dir / f"{bvid}.md"
        if p.exists():
            report(f"{sub_dir}/{bvid}.md", "PASS", "存在")
        elif must:
            report(f"{sub_dir}/{bvid}.md", "FAIL", "缺失(应生成)")
        else:
            report(f"{sub_dir}/{bvid}.md", "SKIP", skip_reason)

    # ===== Step 7b: OKF 合规(每个 Concept 有非空 type) =====
    print("\n[Step 7b] OKF 合规(type 非空,§9 硬要求)")
    bad = []
    for md in out.rglob("*.md"):
        if md.name in ("index.md", "log.md"):
            continue
        text = md.read_text(encoding="utf-8")
        if text.startswith("---"):
            end = text.find("---", 3)
            fm = yaml.safe_load(text[3:end]) if end > 0 else {}
            if not (fm or {}).get("type"):
                bad.append(str(md.relative_to(out)))
    report("OKF type 非空", "PASS" if not bad else "FAIL",
           "全部 Concept 合规" if not bad else f"type 缺失: {bad}")

    print(f"\n  (临时产出目录: {out})")
    return _summary()


if __name__ == "__main__":
    sys.exit(main())
