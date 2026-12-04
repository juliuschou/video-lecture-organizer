# /// script
# dependencies = [
#   "faster-whisper>=1.1.0",
#   "numpy",
#   "opencc-python-reimplemented",
#   "nvidia-cublas-cu12; (platform_system == 'Windows' or platform_system == 'Linux') and (platform_machine == 'AMD64' or platform_machine == 'x86_64')",
#   "nvidia-cudnn-cu12; (platform_system == 'Windows' or platform_system == 'Linux') and (platform_machine == 'AMD64' or platform_machine == 'x86_64')",
# ]
# ///
"""
Transcribe an MP4/audio file into a WebVTT transcript (`逐字稿.txt`) using faster-whisper.

Features:
  - Auto-configures NVIDIA cuBLAS/cuDNN DLL paths on Windows when an NVIDIA GPU is present,
    with seamless fallback to CPU (`int8`) if CUDA is unavailable.
  - Extracts 16 kHz mono WAV via FFmpeg into a temp file to avoid Windows Unicode path issues.
  - Uses Silero VAD (`vad_filter=True`) to skip silence and prevent Whisper hallucinations.
  - Converts Simplified Chinese output to Traditional Chinese (`s2twp`) by default when language is `zh`.
"""

from __future__ import annotations
import argparse
import os
import shutil
import site
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
import numpy as np


def register_nvidia_dlls() -> None:
    """Register pip-installed nvidia cuBLAS/cuDNN DLL folders on Windows before loading ctranslate2."""
    if os.name != "nt":
        return
    candidates: list[Path] = []
    for sp in site.getsitepackages() + [site.getusersitepackages()]:
        nv = Path(sp) / "nvidia"
        if nv.is_dir():
            candidates.extend(nv.glob("*/bin"))
    existing_path = os.environ.get("PATH", "")
    added: list[str] = []
    for d in candidates:
        if d.is_dir():
            s = str(d.resolve())
            added.append(s)
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(s)
                except OSError:
                    pass
    if added:
        os.environ["PATH"] = os.pathsep.join(added + [existing_path])


register_nvidia_dlls()

import ctranslate2  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402
from opencc import OpenCC  # noqa: E402


def fmt_vtt_ts(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hh, rem = divmod(ms_total, 3_600_000)
    mm, rem = divmod(rem, 60_000)
    ss, ms = divmod(rem, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d}.{ms:03d}"


def load_whisper_model(model_name: str, device: str) -> tuple[WhisperModel, str]:
    if device == "auto":
        has_cuda = False
        try:
            has_cuda = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            has_cuda = False
        if has_cuda:
            try:
                print(f"[whisper] Loading '{model_name}' on CUDA (float16) ...")
                return WhisperModel(model_name, device="cuda", compute_type="float16"), "cuda"
            except Exception as exc:
                print(f"[whisper] CUDA initialization failed ({exc}); falling back to CPU (int8) ...")
        print(f"[whisper] Loading '{model_name}' on CPU (int8) ...")
        return WhisperModel(model_name, device="cpu", compute_type="int8"), "cpu"

    ctype = "float16" if device == "cuda" else "int8"
    print(f"[whisper] Loading '{model_name}' on {device} ({ctype}) ...")
    return WhisperModel(model_name, device=device, compute_type=ctype), device


def detect_spoken_language(model: WhisperModel, audio_np: np.ndarray) -> str:
    """Detect spoken language on up to the first 90s without biasing initial_prompt."""
    sample = audio_np[: 16000 * 90] if len(audio_np) > 16000 * 90 else audio_np
    _, info = model.transcribe(sample, beam_size=1, vad_filter=True)
    print(f"[whisper] Auto-detected language: '{info.language}' (prob={info.language_probability:.2f})")
    return info.language


def transcribe_file(
    video_path: Path,
    out_path: Path,
    model_name: str = "large-v3-turbo",
    language: str | None = None,
    task: str = "transcribe",
    device: str = "auto",
    to_traditional: bool = True,
    beam_size: int = 5,
) -> None:
    if not shutil.which("ffmpeg"):
        sys.exit("Error: `ffmpeg` is required on PATH to extract audio from MP4.")
    if not video_path.exists():
        sys.exit(f"Input file not found: {video_path}")

    # Note: OpenAI's turbo model was trained only on `transcribe`, not `translate` (-> English).
    if task == "translate" and "turbo" in model_name:
        print(f"[whisper] '{model_name}' does not support task='translate' (-> English); switching to 'large-v3'.")
        model_name = "large-v3"

    if language and language.lower() == "auto":
        language = None

    tmp_dir = Path(tempfile.mkdtemp(prefix="lecture_asr_"))
    wav_path = tmp_dir / "audio_16k.wav"
    try:
        print(f"[1/3] Extracting 16 kHz mono audio from: {video_path.name}")
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-i", str(video_path),
                "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                str(wav_path),
            ],
            check=True,
        )
        with wave.open(str(wav_path), "rb") as wf:
            pcm = wf.readframes(wf.getnframes())
        audio_np = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0

        model, active_dev = load_whisper_model(model_name, device)

        def build_prompt(lang_code: str | None) -> str | None:
            if task == "translate" or lang_code == "en":
                return "The following is a clear lecture or interview transcript with proper English punctuation and capitalization."
            if lang_code == "zh":
                return "以下是繁體中文的演講與訪談內容，請使用正確標點符號。"
            return None

        def run_pass(m: WhisperModel):
            resolved_lang = language or detect_spoken_language(m, audio_np)
            prompt = build_prompt(resolved_lang)
            segs_iter, info_obj = m.transcribe(
                audio_np,
                language=resolved_lang,
                task=task,
                beam_size=beam_size,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 300, "max_speech_duration_s": 12},
                initial_prompt=prompt,
                condition_on_previous_text=False,
            )
            collected = []
            for seg in segs_iter:
                collected.append((seg.start, seg.end, seg.text.strip()))
                if len(collected) % 50 == 0:
                    print(f"      ... processed {fmt_vtt_ts(seg.end)}")
            return collected, info_obj, resolved_lang

        action_label = "Translating speech to English" if task == "translate" else "Transcribing speech segments"
        print(f"[2/3] {action_label} ...")
        t0 = time.time()
        try:
            raw_segments, info, detected_lang = run_pass(model)
        except Exception as exc:
            if active_dev == "cuda":
                print(f"[whisper] CUDA runtime error ({exc}); retrying on CPU (int8) ...")
                model, active_dev = load_whisper_model(model_name, "cpu")
                raw_segments, info, detected_lang = run_pass(model)
            else:
                raise

        out_lang = "en" if task == "translate" else detected_lang
        cc = OpenCC("s2twp") if (to_traditional and out_lang == "zh") else None

        vtt_blocks = ["WEBVTT"]
        for start, end, txt in raw_segments:
            if not txt:
                continue
            if cc:
                txt = cc.convert(txt)
            vtt_blocks.append(f"{fmt_vtt_ts(start)} --> {fmt_vtt_ts(end)}\n{txt}")

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("\n\n".join(vtt_blocks) + "\n", encoding="utf-8")
        elapsed = time.time() - t0
        print(
            f"[3/3] Saved {len(vtt_blocks) - 1} cues to {out_path} "
            f"(src_lang={detected_lang}, out_lang={out_lang}, task={task}, device={active_dev}, elapsed={elapsed:.1f}s)"
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Transcribe or translate MP4 into WebVTT `逐字稿.txt` via faster-whisper.")
    ap.add_argument("--video", required=True, help="Path to input MP4 or audio file.")
    ap.add_argument(
        "--out",
        default=None,
        help="Output WebVTT path (default: `<video_dir>/逐字稿.txt`).",
    )
    ap.add_argument(
        "--model",
        default="large-v3-turbo",
        help="Whisper model size/name (default: large-v3-turbo; auto-switches to large-v3 when --task translate is used).",
    )
    ap.add_argument(
        "--lang",
        default="auto",
        help="Spoken audio language code: 'auto' (default), 'en' (English), 'zh' (Chinese), 'ja', etc.",
    )
    ap.add_argument(
        "--task",
        choices=["transcribe", "translate"],
        default="transcribe",
        help="'transcribe' keeps original spoken language (e.g. English->English, Chinese->Traditional Chinese); 'translate' translates non-English speech into English.",
    )
    ap.add_argument(
        "--translate-to-en",
        action="store_true",
        help="Shorthand for `--task translate` (translate non-English MP4 speech directly into English WebVTT).",
    )
    ap.add_argument(
        "--device",
        choices=["auto", "cuda", "cpu"],
        default="auto",
        help="Compute device (default: auto — uses CUDA float16 if available, else CPU int8).",
    )
    ap.add_argument(
        "--no-s2twp",
        action="store_true",
        help="Disable OpenCC Simplified-to-Traditional (Taiwan) conversion for Chinese output.",
    )
    ap.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite output transcript if it already exists.",
    )
    args = ap.parse_args()

    video_path = Path(args.video).resolve()
    out_path = Path(args.out).resolve() if args.out else video_path.parent / "逐字稿.txt"
    if out_path.exists() and not args.overwrite:
        print(f"Transcript already exists (use --overwrite to replace): {out_path}")
        return

    effective_task = "translate" if args.translate_to_en else args.task
    transcribe_file(
        video_path=video_path,
        out_path=out_path,
        model_name=args.model,
        language=args.lang,
        task=effective_task,
        device=args.device,
        to_traditional=not args.no_s2twp,
    )


if __name__ == "__main__":
    main()
