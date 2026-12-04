# /// script
# dependencies = ["yt-dlp"]
# ///
"""
Download a YouTube video as browser-compatible MP4 (H.264/AAC preferred, <=1080p by default)
and optionally download subtitles into `逐字稿.txt` (deduplicated WebVTT) when no transcript exists.

Runs zero-install via `uv run scripts/download_youtube.py --url <URL> ...`.
"""

from __future__ import annotations
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
import yt_dlp


def sanitize_filename(name: str) -> str:
    # Replace Windows-forbidden characters and collapse whitespace
    cleaned = re.sub(r'[\\/:*?"<>|]+', " ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned or "lecture"


def clean_youtube_vtt(vtt_text: str) -> str:
    """
    YouTube auto-generated VTTs often contain rolling 2-line cues with `<c>` inline tags
    and duplicate consecutive lines. Strip inline tags and deduplicate rolling lines
    while preserving WebVTT cue timestamps for `build_standalone.py`.
    """
    text = vtt_text.replace("\r\n", "\n")
    blocks = text.split("\n\n")
    out_blocks = ["WEBVTT"]
    prev_line = ""

    ts_re = re.compile(r"^((?:\d+:)?\d{2}:\d{2}\.\d{3}\s*-->\s*(?:\d+:)?\d{2}:\d{2}\.\d{3})")
    tag_re = re.compile(r"<[^>]+>")

    for blk in blocks:
        lines = [ln.strip() for ln in blk.strip().splitlines() if ln.strip()]
        if not lines:
            continue
        m = ts_re.match(lines[0])
        if not m:
            continue
        ts_header = m.group(1)
        cleaned_lines: list[str] = []
        for raw_ln in lines[1:]:
            plain = tag_re.sub("", raw_ln).strip()
            plain = plain.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
            if not plain or plain == prev_line:
                continue
            if not cleaned_lines or plain != cleaned_lines[-1]:
                cleaned_lines.append(plain)
                prev_line = plain
        if cleaned_lines:
            out_blocks.append(f"{ts_header}\n" + "\n".join(cleaned_lines))

    return "\n\n".join(out_blocks) + "\n"


def pick_best_vtt(sub_files: list[Path], lang_priority: list[str]) -> Path | None:
    if not sub_files:
        return None
    for lang in lang_priority:
        for f in sub_files:
            # Match `<stem>.<lang>.vtt`
            if f.name.endswith(f".{lang}.vtt"):
                return f
    return sub_files[0]


def main() -> None:
    ap = argparse.ArgumentParser(description="Download YouTube video as MP4 (and optional WebVTT transcript).")
    ap.add_argument("--url", required=True, help="YouTube video URL.")
    ap.add_argument(
        "--out-dir",
        default=None,
        help="Target folder. If omitted, creates `<cwd>/<video_title>/`.",
    )
    ap.add_argument(
        "--name",
        default=None,
        help="Base filename without extension (default: sanitized YouTube video title).",
    )
    ap.add_argument(
        "--max-height",
        type=int,
        default=1080,
        help="Maximum video height in pixels (default: 1080 for sharp slides without 4K bloat).",
    )
    ap.add_argument(
        "--subs",
        action="store_true",
        help="Also download YouTube subtitles/auto-captions into `逐字稿.txt` if not already present.",
    )
    ap.add_argument(
        "--transcribe-if-missing",
        action="store_true",
        help="If YouTube has no subtitles (and `逐字稿.txt` does not exist), automatically transcribe the MP4 into `逐字稿.txt` via faster-whisper.",
    )
    ap.add_argument(
        "--whisper-model",
        default="large-v3-turbo",
        help="Whisper model used when `--transcribe-if-missing` triggers (default: large-v3-turbo).",
    )
    ap.add_argument(
        "--whisper-lang",
        default="auto",
        help="Spoken language code passed to Whisper fallback: 'auto' (default), 'en' (English), 'zh' (Chinese), etc.",
    )
    ap.add_argument(
        "--whisper-task",
        choices=["transcribe", "translate"],
        default="transcribe",
        help="Whisper fallback task: 'transcribe' (keep original language, e.g. English->English or Chinese->Traditional Chinese) or 'translate' (translate speech into English).",
    )
    ap.add_argument(
        "--translate-to-en",
        action="store_true",
        help="Prefer English subtitles on YouTube, and if missing, translate MP4 speech directly into English WebVTT via Whisper (`--task translate`).",
    )
    ap.add_argument(
        "--sub-langs",
        default="zh-TW,zh-Hant,zh-HK,zh,zh-Hans,en",
        help="Comma-separated subtitle language priority (default: zh-TW,zh-Hant,zh-HK,zh,zh-Hans,en).",
    )
    ap.add_argument(
        "--cookies-from-browser",
        default=None,
        help="Optional browser name for member/age-gated videos user is signed into (e.g. 'chrome', 'edge').",
    )
    args = ap.parse_args()

    if not shutil.which("ffmpeg"):
        sys.exit("Error: `ffmpeg` is required on PATH to merge YouTube video+audio into MP4.")

    # 1. Fetch metadata first to resolve clean title & output paths
    probe_opts: dict = {"quiet": True, "no_warnings": True, "noplaylist": True}
    if args.cookies_from_browser:
        probe_opts["cookiesfrombrowser"] = (args.cookies_from_browser,)

    print(f"[1/2] Fetching YouTube metadata: {args.url}")
    with yt_dlp.YoutubeDL(probe_opts) as ydl:
        info = ydl.extract_info(args.url, download=False)

    raw_title = info.get("title") or "lecture"
    base_name = sanitize_filename(args.name) if args.name else sanitize_filename(raw_title)
    out_dir = Path(args.out_dir).resolve() if args.out_dir else (Path.cwd() / base_name).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    mp4_path = out_dir / f"{base_name}.mp4"
    transcript_path = out_dir / "逐字稿.txt"

    # Prefer H.264 (avc1) + M4A (mp4a) for universal HTML5 <video> compatibility, fallback to best <= max_height merged as MP4
    h = args.max_height
    fmt_selector = (
        f"bestvideo[height<={h}][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
        f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
        f"bestvideo[height<={h}]+bestaudio/"
        f"best[height<={h}]/best"
    )

    if args.translate_to_en:
        langs = ["en", "en-US", "en-GB"]
    else:
        langs = [x.strip() for x in args.sub_langs.split(",") if x.strip()]
    use_whisper_fallback = args.transcribe_if_missing or args.translate_to_en
    want_subs = (args.subs or use_whisper_fallback) and not transcript_path.exists()

    ydl_opts: dict = {
        "format": fmt_selector,
        "merge_output_format": "mp4",
        "outtmpl": str(out_dir / f"{base_name}.%(ext)s"),
        "noplaylist": True,
        "writesubtitles": want_subs,
        "writeautomaticsub": want_subs,
        "subtitleslangs": langs if want_subs else [],
        "subtitlesformat": "vtt",
    }
    if args.cookies_from_browser:
        ydl_opts["cookiesfrombrowser"] = (args.cookies_from_browser,)

    print(f"[2/2] Downloading MP4 to: {mp4_path}")
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([args.url])

    if not mp4_path.exists():
        sys.exit(f"Expected MP4 was not created: {mp4_path}")

    effective_task = "translate" if args.translate_to_en else args.whisper_task
    sub_status = "skipped"
    if want_subs:
        vtts = list(out_dir.glob(f"{base_name}*.vtt"))
        chosen = pick_best_vtt(vtts, langs)
        if chosen:
            cleaned = clean_youtube_vtt(chosen.read_text(encoding="utf-8-sig"))
            transcript_path.write_text(cleaned, encoding="utf-8")
            sub_status = f"saved_youtube_sub ({chosen.name} -> 逐字稿.txt)"
            for v in vtts:
                v.unlink(missing_ok=True)
        elif use_whisper_fallback:
            print(f"[whisper-fallback] No matching YouTube subtitles found; running faster-whisper (task={effective_task}, lang={args.whisper_lang}) ...")
            transcribe_script = Path(__file__).resolve().parent / "transcribe_mp4.py"
            uv_bin = shutil.which("uv") or "uv"
            cmd = [
                uv_bin, "run", str(transcribe_script),
                "--video", str(mp4_path),
                "--out", str(transcript_path),
                "--model", args.whisper_model,
                "--lang", args.whisper_lang,
                "--task", effective_task,
            ]
            subprocess.run(cmd, check=True)
            sub_status = f"whisper_{effective_task}_from_mp4 (lang={args.whisper_lang}, model={args.whisper_model})"
        else:
            sub_status = "none_available_on_youtube"
    elif transcript_path.exists():
        sub_status = "existing_kept"

    summary = {
        "title": raw_title,
        "duration_s": info.get("duration"),
        "uploader": info.get("uploader"),
        "upload_date": info.get("upload_date"),
        "webpage_url": info.get("webpage_url") or args.url,
        "mp4_path": str(mp4_path),
        "transcript_path": str(transcript_path) if transcript_path.exists() else None,
        "subtitles_status": sub_status,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
