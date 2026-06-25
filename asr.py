"""bili2okf ASR 模块:无 CC 字幕时,下载 B站音频 + FunASR 转写 → 生成 transcript。

管道:
  yt-dlp 取音频流(m4a) → fsmn-vad VAD 静音切分 → 智能分段(60s 上限 + 2s 重叠退路)
  → SenseVoiceSmall 逐段 ASR(use_itn=True)→ rich_transcription_postprocess 清洗标签 → 去重合并
  → 输出与 fetch.fetch_subtitle 同格式,供 distill.distill_subtitle / render 消费。

输出对齐 fetch_subtitle:
  {"segments": [{"from": 秒, "to": 秒, "text": str}], "full_text": str, "source": "asr"}
故 render 的 transcript Concept 无需改动即可吃 ASR 结果——CC 字幕与 ASR 字幕在下游等价。

依赖:.venv(torch 已有)+ funasr + pydub + yt-dlp + 系统 ffmpeg。
模型首次运行从 modelscope/huggingface 下载(fsmn-vad / SenseVoiceSmall / ct-punc);
HF 不通时设 HF_ENDPOINT=https://hf-mirror.com。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

from funasr.utils.postprocess_utils import rich_transcription_postprocess

# 可调参数(移植自 视频字幕.py)
VAD_MODEL = "fsmn-vad"
VAD_REVISION = "v2.0.4"
ASR_MODEL = "iic/SenseVoiceSmall"
PUNC_MODEL = "ct-punc"
MAX_SEGMENT_S = 60
OVERLAP_S = 2.0
SILENCE_MIN_S = 1.0
SILENCE_THRESH_DB = -40
TAIL_MIN_S = 0.2
MERGE_MARGIN_S = 0.3

_MODELS: dict[str, Any] = {}  # 模块级缓存,避免每次 transcribe 重复加载
_DEVICE: Optional[str] = None


def _device() -> str:
    global _DEVICE
    if _DEVICE is None:
        import torch
        _DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
    return _DEVICE


def _get_models() -> dict[str, Any]:
    """懒加载 + 缓存 3 个 FunASR 模型。首次调用会下模型(几百 MB)。"""
    if _MODELS:
        return _MODELS
    from funasr import AutoModel
    print("🤖 加载 FunASR 模型(fsmn-vad / SenseVoiceSmall / ct-punc,首次下载)...")
    dev = _device()
    _MODELS["vad"] = AutoModel(model=VAD_MODEL, model_revision=VAD_REVISION)
    _MODELS["asr"] = AutoModel(model=ASR_MODEL, device=dev)
    _MODELS["punc"] = AutoModel(model=PUNC_MODEL, device=dev)
    return _MODELS


# ---------------- 音频获取 ----------------
def _cookies_file(cred: Any) -> Optional[Path]:
    """从 bilibili-api Credential 生成 Netscape cookies.txt(供 yt-dlp)。
    普通视频音频流免登录;cookies 仅用于会员/高画质/地区限制。无 cred 或缺字段返回 None。"""
    if cred is None:
        return None
    vals = {}
    for attr, name in (("sessdata", "SESSDATA"), ("bili_jct", "bili_jct"),
                       ("buvid3", "buvid3"), ("dedeuserid", "DedeUserID")):
        v = getattr(cred, attr, None)
        if v:
            vals[name] = str(v)
    if not vals:
        return None
    f = tempfile.NamedTemporaryFile(
        suffix=".txt", delete=False, prefix="bili2okf_cookies_", mode="w"
    )
    f.write("# Netscape HTTP Cookie File\n")
    for name, v in vals.items():
        f.write(f".bilibili.com\tTRUE\t/\tTRUE\t0\t{name}\t{v}\n")
    f.close()
    return Path(f.name)


def download_audio(bvid: str, cred: Any = None, work_dir: Optional[Path] = None) -> Optional[Path]:
    """yt-dlp 下载 B站音频流(m4a)。返回音频路径,失败返回 None。"""
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        print("❌ 未装 yt-dlp:pip install yt-dlp", file=sys.stderr)
        return None
    work_dir = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="bili2okf_asr_"))
    work_dir.mkdir(parents=True, exist_ok=True)
    out_tpl = str(work_dir / f"{bvid}.%(ext)s")
    url = f"https://www.bilibili.com/video/{bvid}"
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "-f", "bestaudio[ext=m4a]/bestaudio/best",
        "--no-playlist", "--no-warnings",
        "-o", out_tpl, url,
    ]
    cookies = _cookies_file(cred)
    if cookies:
        cmd += ["--cookies", str(cookies), "--add-header", "Referer:https://www.bilibili.com"]
    print(f"🎧 yt-dlp 下载音频:{bvid}")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if cookies and cookies.exists():
        cookies.unlink()  # 含 SESSDATA,用完即删
    if r.returncode != 0:
        print(f"❌ yt-dlp 失败:{r.stderr[:200]}", file=sys.stderr)
        return None
    for p in sorted(work_dir.glob(f"{bvid}.*"), reverse=True):
        if p.suffix.lower() in (".m4a", ".opus", ".webm", ".mp3", ".aac"):
            return p
    print("❌ yt-dlp 未产出音频文件", file=sys.stderr)
    return None


def _extract_wav(audio_path: Path, wav_path: Path) -> bool:
    """ffmpeg 提取 16kHz 单声道 wav(FunASR 要求)。"""
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(audio_path),
         "-vn", "-ac", "1", "-ar", "16000", str(wav_path)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )
    return wav_path.exists()


# ---------------- VAD / 分段 / 合并(移植自 视频字幕.py,通用逻辑)----------------
def _run_vad(vad_model, wav_path: Path) -> list[list[int]]:
    res = vad_model.generate(input=str(wav_path))
    if not res or "value" not in res[0]:
        return []
    return res[0]["value"]


def _chunk_by_max_duration(start_ms, end_ms, max_len_ms, overlap_ms):
    chunks, pos, first = [], start_ms, True
    while pos < end_ms:
        chunk_end = min(pos + max_len_ms, end_ms)
        is_last = chunk_end == end_ms
        chunks.append((pos, chunk_end, not first))
        first = False
        if is_last:
            break
        pos = chunk_end - int(overlap_ms)
    return chunks


def _segment_audio(audio, vad_segments):
    """VAD 段 + 静音边界 + 重叠退路 → chunk 列表。移植自 视频字幕.py。"""
    from pydub.silence import detect_silence
    MIN_CHUNK_MS, MAX_LEN_MS, OVERLAP_MS = 300, MAX_SEGMENT_S * 1000, OVERLAP_S * 1000
    all_ranges = []
    for seg_start, seg_end in vad_segments:
        seg_dur_ms = seg_end - seg_start
        if seg_dur_ms <= MAX_LEN_MS:
            all_ranges.append((seg_start, seg_end, False))
            continue
        clip = audio[seg_start:seg_end]
        cut_points = [seg_start + s for s, _ in detect_silence(
            clip, min_silence_len=int(SILENCE_MIN_S * 1000),
            silence_thresh=SILENCE_THRESH_DB)]
        if cut_points:
            prev = seg_start
            for cp in cut_points:
                if cp - prev >= MIN_CHUNK_MS:
                    all_ranges.append((prev, cp, False))
                    prev = cp
            if seg_end - prev >= TAIL_MIN_S * 1000:
                all_ranges.append((prev, seg_end, False))
            continue
        all_ranges.extend(_chunk_by_max_duration(seg_start, seg_end, MAX_LEN_MS, OVERLAP_MS))

    final_ranges = []
    for s, e, ov in all_ranges:
        if ov or (e - s) <= MAX_LEN_MS:
            final_ranges.append((s, e, ov))
        else:
            final_ranges.extend(_chunk_by_max_duration(s, e, MAX_LEN_MS, OVERLAP_MS))

    result = []
    for start_ms, end_ms, overlap_flag in final_ranges:
        chunk = audio[start_ms:end_ms]
        tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False, prefix="asr_chunk_")
        chunk.export(tmp.name, format="wav")
        result.append({
            "path": tmp.name,
            "offset": start_ms / 1000.0,
            "overlap": overlap_flag,
            "end_s": end_ms / 1000.0,
        })
    return result


def _merge_results(asr_model, punc_model, segments):
    """逐段 ASR(use_itn=True) + 批量标点 + rich_transcription_postprocess 清洗标签 → [(start_s, end_s, text)]。"""
    all_utterances, prev_end_s, pending_punc = [], -10.0, []
    for seg in segments:
        res = asr_model.generate(input=seg["path"], use_itn=True)
        for utt in (res or []):
            raw_text = utt.get("text", "").strip()
            if not raw_text:
                continue
            text = rich_transcription_postprocess(raw_text)
            if not text:
                continue
            ts = utt.get("timestamp", [])
            if ts:
                start_s = ts[0][0] / 1000.0 + seg["offset"]
                end_s = ts[-1][1] / 1000.0 + seg["offset"]
            else:
                start_s, end_s = seg["offset"], seg["end_s"]
            pending_punc.append((text, start_s, end_s, seg["overlap"]))
    if pending_punc:
        texts = [item[0] for item in pending_punc]
        try:
            punc_res = punc_model.generate(input=texts)
            if isinstance(punc_res, list) and len(punc_res) == len(texts):
                for i, item in enumerate(punc_res):
                    if isinstance(item, dict) and "text" in item:
                        pending_punc[i] = (item["text"],) + pending_punc[i][1:]
        except Exception as e:
            print(f"⚠️ 标点恢复失败,保留原文:{e}", file=sys.stderr)
    for text, start_s, end_s, overlap in pending_punc:
        if overlap and start_s < prev_end_s - MERGE_MARGIN_S:
            continue
        all_utterances.append((start_s, end_s, text))
        prev_end_s = end_s
    return all_utterances


# ---------------- 主入口 ----------------
def transcribe(bvid: str, cred: Any = None, work_dir: Optional[Path] = None) -> Optional[dict]:
    """无 CC 字幕时:下载音频 + FunASR 转写,返回 fetch_subtitle 同格式。
    成功:{"segments": [{from,to,text}], "full_text": str, "source": "asr"}
    失败:None(调用方回退到"无字幕")。"""
    if shutil.which("ffmpeg") is None:
        print("❌ 未找到 ffmpeg", file=sys.stderr)
        return None
    own_work = work_dir is None
    work_dir = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="bili2okf_asr_"))
    work_dir.mkdir(parents=True, exist_ok=True)
    chunks = []
    try:
        audio_path = download_audio(bvid, cred, work_dir)
        if not audio_path:
            return None
        wav_path = work_dir / f"{bvid}.wav"
        if not _extract_wav(audio_path, wav_path):
            return None
        models = _get_models()
        vad_segs = _run_vad(models["vad"], wav_path)
        if not vad_segs:
            print("⚠️ 未检测到语音段", file=sys.stderr)
            return None
        from pydub import AudioSegment
        import torch
        torch.set_num_threads(2)
        audio = AudioSegment.from_file(wav_path)
        chunks = _segment_audio(audio, vad_segs)
        print(f"📦 分 {len(chunks)} 段(ASR 中,CPU 可能数分钟)...")
        utterances = _merge_results(models["asr"], models["punc"], chunks)
        if not utterances:
            return None
        segments = [
            {"from": round(s, 3), "to": round(e, 3), "text": t}
            for s, e, t in utterances
        ]
        return {
            "segments": segments,
            "full_text": " ".join(s["text"] for s in segments if s["text"]),
            "source": "asr",
        }
    finally:
        for c in chunks:
            try:
                os.remove(c["path"])
            except OSError:
                pass
        if own_work:
            shutil.rmtree(work_dir, ignore_errors=True)
