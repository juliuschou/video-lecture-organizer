---
name: video-lecture-organizer
description: Download YouTube lecture/talk videos as MP4 (with subtitles or automatic Whisper ASR fallback), transcribe local MP4 videos into WebVTT transcripts (逐字稿.txt), extract deduplicated portrait-free presentation slides from MP4 videos, and/or synthesize transcripts, slide images, and MP4 video into a rich, interactive, standalone pure HTML + Vanilla JS webpage. Always use this skill whenever the user provides a YouTube URL to download or organize, needs to transcribe an MP4 without subtitles into 逐字稿.txt, wants to capture/deduplicate slides from an MP4 while excluding speaker portraits or Picture-in-Picture (PiP) insets, or wants to turn a lecture folder into a standalone HTML webpage.
---

# Video Lecture Organizer

Turn YouTube URLs or local lecture/commentary MP4 videos into clean WebVTT transcripts, portrait-free slide decks, and downloadable single-file standalone HTML + Vanilla JS study pages.

## Bundled Resources

```text
video-lecture-organizer/
├── SKILL.md
├── scripts/
│   ├── download_youtube.py   # Zero-install yt-dlp YouTube -> H.264 MP4 (+ subtitles or Whisper fallback)
│   ├── transcribe_mp4.py     # faster-whisper MP4 -> WebVTT 逐字稿.txt (CUDA/CPU auto + OpenCC 繁體轉換)
│   ├── extract_slides.py     # Two-pass FFmpeg + OpenCV slide extractor, deduplicator & PiP cropper
│   └── build_standalone.py   # Base64 slide encoder + transcript parser + standalone HTML builder
└── assets/
    └── template.html         # Pure HTML + CSS + Vanilla JS interactive template (zero CDN deps)
```

Always run bundled Python scripts via `uv run <script_path>` (they carry PEP 723 inline dependencies for `yt-dlp`, `faster-whisper`, `opencc-python-reimplemented`, `opencv-python-headless`, and `numpy`, so no global Python environment setup is required).

---

## Step 0: Route by Available Inputs & Goal

Inspect the user's request and target directory first, then enter at the right stage:

| User Request & Existing Files | Stages to Run |
|---|---|
| Only wants to download a YouTube URL as `.mp4` (with optional subtitles / ASR fallback) | **Stage 0** only |
| Only wants to transcribe a local `.mp4` into `逐字稿.txt` | **Stage 0.5** only |
| Gives a YouTube URL and wants a standalone HTML study page | **Stage 0 (`--transcribe-if-missing`) → Stage 1 → Stage 2 → Stage 3 → Stage 4** |
| Local `.mp4` exists without `逐字稿.txt`, wants standalone HTML | **Stage 0.5 → Stage 1 → Stage 2 → Stage 3 → Stage 4** |
| Local `.mp4` exists; only wants deduplicated, portrait-free slides | **Stage 1** only |
| Already has `slides/` (or `images/`) + transcript + `.mp4`, wants standalone HTML | **Stage 2 → Stage 3 → Stage 4** |
| Local `.mp4` + transcript exist (no slides yet), wants standalone HTML | **Stage 1 → Stage 2 → Stage 3 → Stage 4** |

---

## Stage 0: Download YouTube Video as MP4 (Optional Entry Point)

When the user provides a YouTube URL (`youtube.com/watch?v=...`, `youtu.be/...`, `youtube.com/live/...`):

```powershell
uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\download_youtube.py" `
  --url "<youtube_url>" `
  --out-dir "<workspace>\<主題資料夾>" `
  --name "<主題檔名>" `
  --transcribe-if-missing
```

- **Browser-ready MP4**: Selects `<=1080p` H.264 (`avc1`) + AAC (`mp4a`) streams first and merges into `.mp4` via `ffmpeg`, ensuring smooth playback in HTML5 `<video>` without 4K file-size bloat (override height with `--max-height`). If `--out-dir` / `--name` are omitted, it automatically creates `<cwd>/<sanitized_video_title>/<sanitized_video_title>.mp4`.
- **Subtitles with automatic Whisper fallback (Chinese & English)**:
  - `--subs`: Downloads YouTube manual or auto-generated subtitles (`zh-TW,zh-Hant,zh,en` priority) and cleans rolling duplicate lines into WebVTT `逐字稿.txt`.
  - `--transcribe-if-missing`: Tries YouTube subtitles first, and if the video has **no subtitles on YouTube**, automatically invokes `transcribe_mp4.py` (`faster-whisper`) to transcribe the MP4 in its spoken language (`--whisper-lang auto` by default: English audio → English WebVTT; Chinese audio → Traditional Chinese WebVTT; or force English ASR via `--whisper-lang en`).
  - `--translate-to-en`: Prioritizes English subtitles on YouTube, and if missing, translates non-English MP4 speech directly into an **English** WebVTT `逐字稿.txt` (`--task translate`).

## Stage 0.5: Transcribe or Translate Local MP4 When Transcript Is Missing

When a local `.mp4` has no `逐字稿.txt` (or the user asks to transcribe/translate an MP4 into Chinese or English):

```powershell
# Auto-detect spoken language (English -> English WebVTT; Chinese -> Traditional Chinese WebVTT)
uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\transcribe_mp4.py" `
  --video "<lecture_dir>\<video>.mp4" `
  --out "<lecture_dir>\逐字稿.txt"

# Explicit English lecture transcription
uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\transcribe_mp4.py" `
  --video "<lecture_dir>\<video>.mp4" `
  --lang en

# Translate non-English speech (e.g. Chinese/Japanese) directly into English WebVTT
uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\transcribe_mp4.py" `
  --video "<lecture_dir>\<video>.mp4" `
  --translate-to-en
```

- **Language-aware prompting & conversion**: Detects spoken language first when `--lang auto` so English talks get English punctuation/capitalization prompts while Chinese talks get Traditional Chinese (`s2twp`) conversion via OpenCC (`--no-s2twp` to disable).
- **Speech-to-English translation (`--translate-to-en` / `--task translate`)**: Automatically switches from `large-v3-turbo` (which OpenAI trained for `transcribe` only) to `large-v3` so speech translation outputs fluent English.
- **CUDA / CPU auto-detection**: Automatically registers pip-installed NVIDIA cuBLAS/cuDNN DLLs on Windows and runs on GPU (`float16`) when available, falling back seamlessly to CPU (`int8`) if CUDA is absent.

---

## Stage 1: Extract Deduplicated, Portrait-Free Slides from MP4

### Why This Pipeline Works (and Common Pitfalls to Avoid)

1. **Do not rely on FFmpeg `select='gt(scene,0.15)'` alone**: Gradual transitions miss slides, while animated speaker PiP windows trigger false positives. Instead, sample uniformly (every 3 seconds) and cluster static slide regions globally across the whole video so recurring slides are deduplicated even if they reappear 20 minutes later.
2. **Dual-image / PiP rule**: Talk and news shows frequently place a large slide on one side (e.g., top-left ~70% width) and a smaller speaker inset in the corner (e.g., bottom-right). When a frame contains two visuals:
   - **Keep only the larger-proportion visual (the slide)** and **crop out human portraits / studio borders**.
   - **Drop pure talking-head frames** and **drop zoomed-in sub-crops** if the full slide is already captured.
   - **Preserve full-screen slides** at full `1920x1080` without cropping.
3. **Platform gotchas**:
   - **Windows Unicode paths**: `cv2.imread` and `cv2.imwrite` return `None` / fail on Chinese file paths on Windows. Always use `np.fromfile` + `cv2.imdecode` / `cv2.imencode` + `.tofile` (already handled in `scripts/extract_slides.py`).
   - **Modern FFmpeg**: `-vsync vfr` and `-pattern_type glob` fail on newer/Windows FFmpeg builds; use `-fps_mode` and sequential numbering or `extract_slides.py`'s OpenCV contact-sheet builder.

### 1.1 Generate Candidates & Contact Sheet

Run pass 1 to sample the video, cluster static slide segments, and create a numbered contact sheet:

```powershell
uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\extract_slides.py" candidate `
  --video "<lecture_dir>\<video>.mp4" `
  --compare-roi "0.0,0.0,0.68,0.72"
```

- Adjust `--compare-roi` if the speaker PiP is on the left (e.g., `"0.32,0.0,1.0,0.75"`).
- Probe video info if needed:
  `ffprobe -v error -show_entries format=duration:stream=width,height -of default=nw=1 "<video>.mp4"`

### 1.2 Visually Inspect the Contact Sheet (Mandatory Multimodal Check)

View `<lecture_dir>\_slide_work\review_candidates.jpg` using `read_file`. Inspect every numbered tile `#1 .. #N` to determine:
1. **Which candidate IDs to drop**:
   - Pure speaker / host frames or channel intro/outro bumpers.
   - Duplicate versions of the same slide (if a slide appears both in split-screen PiP and full-screen, keep **only the larger full-screen version**; if a slide zooms into one chart already readable on the full slide, drop the zoom).
2. **Exact slide bounding box (`x0,y0,x1,y1`)** for split-screen / PiP frames so speaker portraits and studio wallpaper are cleanly excluded (e.g. `6,79,1354,847` on a `1920x1080` frame, or normalized `0.003,0.073,0.705,0.784`). If you need pixel-exact coordinates, inspect one raw candidate `_slide_work/raw/cand_001.jpg` or measure border transitions with a 5-line snippet.

### 1.3 Finalize Clean Crops, Manifest & Cleanup

Run pass 2 with your selected `--keep` IDs and `--crop-box` (`extract_slides.py` automatically detects seamless full-screen slides and keeps them uncropped, or you can force full-frame IDs with `--full-ids`):

```powershell
uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\extract_slides.py" finalize `
  --video "<lecture_dir>\<video>.mp4" `
  --out-dir "<lecture_dir>\slides" `
  --keep "1,3,5,7-24" `
  --crop-box "6,79,1354,847"
```

Inspect `_slide_work\review_final.jpg` with `read_file` to verify zero portraits, crisp borders, and zero duplicates. Once verified, remove `_slide_work` (re-run with `--clean` or delete `_slide_work`). Keep `slides/slides_manifest.json`—it records the exact first-appearance timestamp `t` (in seconds) for every `slide_NN.png`!

---

## Stage 2: Synthesize Transcript & Slides (Dependency-Aware Structure)

Before building HTML, read the entire transcript (`逐字稿.txt`) and cross-reference the slide images (`slides/`):

1. **Cross-check ASR errors against slides**: Speech-to-text transcripts frequently misspell proper nouns, tickers, and English terms (e.g., `Starlink` → `新興沙利`, `宇樹科技` → `羽術科技`). Read key slides via `read_file` to recover exact titles, numbers, and names. When a spoken term cannot be verified from slides or context, mark it with `tag: "unk"` (`待核`) rather than guessing.
2. **Organize by logical dependency & topic chapters**:
   - Break the talk into 6–12 coherent chapters with start/end timestamps (`start`, `end` in seconds).
   - Separate off-topic tail segments (such as live-stream SuperChat / donate Q&A or unrelated banter) into a clearly labeled final Appendix chapter (`附錄：觀眾提問`) so they do not dilute the core thesis.
   - Map every slide `1..N` to the chapter where it belongs, using timestamps from `slides_manifest.json` (or matching slide occurrence against transcript timestamps).
3. **Separate Epistemic Levels** on chapter bullet points:
   - `"fact"` (`講者引述`) — figures, financial reports, news citations, or slide data stated by the speaker.
   - `"op"` (`講者觀點`) — the speaker's own analysis, causal inference, or value judgment.
   - `"fc"` (`預測`) — forward-looking estimates, timelines, or market predictions.
   - `"unk"` (`待核`) — ambiguous ASR transcriptions requiring listener verification.

---

## Stage 3: Author `content.json` & Build Standalone HTML

Write a structured `content.json` into your scratch directory (not polluting the user's lecture folder) following this exact schema:

```json
{
  "short_brand": "🚀 太空算力整理",
  "title": "演講主標題",
  "subtitle": "一至兩句話概括講者、節目背景與核心討論範疇。",
  "duration": 4780,
  "meta": ["🎙 講者姓名", "⏱ 約 79 分鐘", "📅 錄製時間或背景"],
  "thesis": [
    ["① 核心命題一", "一句話濃縮結論與關鍵證據"],
    ["② 核心命題二", "一句話濃縮結論與關鍵證據"]
  ],
  "overview_html": "講者主軸的<b>一段式總結</b>，點出各主題之間的因果與依賴關係。",
  "flow": [
    ["前提節點", "簡短說明"],
    ["關鍵瓶頸", "簡短說明"],
    ["最終推論", "簡短說明"]
  ],
  "slides": {
    "1": { "t": 552, "cap": "簡報 #1 的清楚圖說與重點摘要" },
    "2": { "t": 603, "cap": "簡報 #2 的清楚圖說與重點摘要" }
  },
  "chapters": [
    {
      "id": "c1",
      "short": "短導覽名",
      "title": "章節完整標題",
      "start": 553,
      "end": 881,
      "summary": "本章核心結論（2–3 句話，先講結論再看細節）。",
      "points": [
        { "tag": "fact", "html": "支援 <b>粗體</b> 的具體數據或引述內容。" },
        { "tag": "op", "html": "講者的推論與評價。" },
        "純文字小標題（如：<b>三個關鍵檢驗點：</b>）可直接放字串"
      ],
      "callout": "<b>章節提醒／一句話收斂：</b>選填的重點提示框。",
      "slides": [1, 2]
    }
  ],
  "key_table_title": "🔢 關鍵數據與要點速查",
  "key_table_headers": ["項目", "數值／重點（講者與簡報所述）", "章節"],
  "key_table": [
    ["指標或概念名稱", "對應數值與說明", "c1"]
  ]
}
```

### Architectural Rules for Standalone Output

- **Embed slides as resized Base64 JPEGs** (`<=1400px` wide, quality `88`) and **embed full searchable transcript JSON** directly inside the single `.html` file so the page works 100% offline with zero external CSS/JS/CDN requests.
- **Never Base64-embed the MP4 video**: Lecture MP4s are typically 200 MB–1 GB and will crash the browser if inlined. Always reference the relative MP4 filename (`--video-name "<video>.mp4"`); the template gracefully displays a hint if the HTML is opened outside the MP4's folder.

Run `build_standalone.py` to compile and validate the standalone HTML:

```powershell
uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\build_standalone.py" `
  --content "<scratch_dir>\content.json" `
  --slides-dir "<lecture_dir>\slides" `
  --transcript "<lecture_dir>\逐字稿.txt" `
  --video-name "<video>.mp4" `
  --out "<lecture_dir>\<主題>_Standalone.html"
```

---

## Stage 4: Quality Validation

1. **Automated checks** (run automatically by `build_standalone.py`):
   - Every slide key in `slides` and `chapters[].slides` resolves to an actual Base64 image in `IMGS`.
   - Zero unreplaced template placeholders remain.
   - Inline `<script>` passes `node --check` with exit code `0`.
2. **Optional live browser verification**:
   - Because sandboxed webviews disallow `file://` URLs (`ERR_DISALLOWED_URL`), if you verify visually with the browser subagent, serve the lecture directory temporarily over localhost (`uv run --no-project python -m http.server 8765 --bind 127.0.0.1` as a daemon), verify image rendering, lightbox, timestamp video seek, and transcript search, then **immediately stop the HTTP server task** once verified.
3. **Delivery checklist**:
   - Provide a clickable `[filename.html](file:///...)` link to the generated standalone file.
   - Remind the user to keep `<video>.mp4` in the same folder when playing video timestamps locally.
   - Explicitly list any `待核` ASR homophones or unverified figures you spotted rather than silently altering facts.
