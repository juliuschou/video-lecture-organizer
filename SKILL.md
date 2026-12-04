---
name: video-lecture-organizer
description: Download YouTube lecture/talk videos as MP4 (with subtitles or automatic Whisper Chinese/English ASR & translation fallback), transcribe local MP4 videos into WebVTT transcripts (逐字稿.txt), extract deduplicated portrait-free presentation slides from MP4 videos, and synthesize transcripts, slide images, and MP4 video into a dependency-aware, adaptive, interactive standalone pure HTML + Vanilla JS webpage. Always use this skill whenever the user provides a YouTube URL to download or organize, needs to transcribe/translate an MP4 into 逐字稿.txt, wants to capture/deduplicate slides from an MP4 while excluding speaker portraits or Picture-in-Picture (PiP) insets, or wants to turn any talk, podcast, commentary, tutorial, or lecture into a standalone HTML study page.
---

# Video Lecture Organizer (with Adaptive Knowledge Orchestration)

Turn YouTube URLs or local lecture/commentary MP4 videos into clean WebVTT transcripts, portrait-free slide decks, and dependency-aware, downloadable single-file standalone HTML + Vanilla JS study pages.

## Core Orchestration Loop

Do not force every lecture into a shallow chronological summary or rigid template. Operate as a closed-loop **Adaptive Knowledge Orchestrator**:

```text
Classify Request & Lecture Genre -> Build Knowledge DAG -> Generate Adaptive Workflow
              ^                                                       |
              |                                                       v
Validate & Score <- Route Failures Backward <- Execute (Media + Traceable Synthesis)
                                                       |
                                      [Selective Human Checkpoint only if high-impact]
```

## Bundled Resources

```text
video-lecture-organizer/
├── SKILL.md
├── scripts/
│   ├── download_youtube.py   # Zero-install yt-dlp YouTube -> H.264 MP4 (+ subtitles or Whisper fallback)
│   ├── transcribe_mp4.py     # faster-whisper MP4 -> WebVTT 逐字稿.txt (CUDA/CPU auto, zh/en/translate)
│   ├── extract_slides.py     # Two-pass FFmpeg + OpenCV slide extractor, deduplicator & PiP cropper
│   └── build_standalone.py   # Base64 slide encoder + DAG/reference validator + standalone HTML builder
└── assets/
    └── template.html         # Adaptive pure HTML + CSS + Vanilla JS template (zero CDN deps)
```

Always run bundled Python scripts via `uv run <script_path>` (PEP 723 inline dependencies handle `yt-dlp`, `faster-whisper`, `opencc-python-reimplemented`, `opencv-python-headless`, and `numpy` automatically).

---

## Phase 1: Classify the Request & Route Stages

### 1.1 Extract the Internal Request Contract

Before running heavy media commands or drafting content, identify:
- **Goal & deliverable**: MP4 only, `逐字稿.txt` only, deduplicated `slides/` only, or full Standalone HTML.
- **Inputs available**: YouTube URL vs. local `.mp4`, existing `逐字稿.txt` / `.vtt` / `.srt`, existing `slides/` or `images/`.
- **Audience & language**: Target language (`繁體中文` vs. `English`) and reader depth (practitioner, investor, engineer, student).
- **Hard constraints**: No duplicate slides, larger visual kept / zero human portraits in dual-pane frames, pure JS + HTML standalone output, source fidelity.
- **Critical unknowns**: Missing decisions that would cause major rework (see **Selective Human Checkpoints** below).

### 1.2 Route Media Acquisition Stages

| User Request & Existing Files | Media Stages to Execute |
|---|---|
| Only download YouTube URL as `.mp4` (with optional subtitles / ASR) | **Stage A** only |
| Only transcribe/translate local `.mp4` into `逐字稿.txt` | **Stage B** only |
| Only extract deduplicated, portrait-free slides from `.mp4` | **Stage C** only |
| YouTube URL → full Standalone HTML | **Stage A → Stage C → Phase 2–5** |
| Local `.mp4` (no transcript, no slides) → full Standalone HTML | **Stage B → Stage C → Phase 2–5** |
| Local `.mp4` + transcript (no slides) → full Standalone HTML | **Stage C → Phase 2–5** |
| Existing `slides/` (or `images/`) + transcript + `.mp4` → Standalone HTML | **Phase 2–5** directly |

*(For single-purpose media requests like Stage A/B/C only, use a lightweight workflow and skip HTML synthesis ceremony.)*

### 1.3 Classify the Lecture Genre (When Building Standalone HTML)

Once you inspect the transcript and slides, classify the lecture into a **primary class** (plus secondary class if mixed) so the page structure adapts to the actual material:

| Lecture Class | Typical Talks | Main Synthesis Emphasis & Dynamic Output Form |
|---|---|---|
| **Analytical / Evaluative** | Financial, macro, geopolitical, market commentary | Separate data vs. speaker inference vs. forecast; surface counterarguments & trade-offs → use **Criteria / Comparison Matrix** & **Key Metrics Table** |
| **Procedural / Technical** | Coding, AI agents, engineering workflows, tool tutorials | Prerequisite concepts before steps; interfaces & failure modes → use **Step-by-Step Execution Ladder** (`custom_sections: type="ladder"`) |
| **Educational / Conceptual** | Academic lectures, paper writing, foundational theory | Order by prerequisite ladder (`Definition → Mechanism → Example`); cognitive progression → use **Concept Ladder** & **Verification Checks** |
| **Strategic / Decision** | Business mergers, negotiation, product roadmaps | Goals, options, sequencing, reversibility, decision gates → use **Decision / Option Matrix** (`custom_sections: type="matrix"`) |
| **Factual / Briefing** | News roundups, product release briefings, policy updates | Claim-to-slide traceability, strict separation of established facts vs. unknowns → use **Structured Reference Table** |

### 1.4 Selective Human Checkpoints

Pause to ask the user **only** when all three conditions hold:
1. Multiple materially different valid paths exist,
2. The choice depends on user intent/preference or unavailable facts, AND
3. Guessing wrong would cause heavy rework (e.g., a long foreign-language video with no subtitles where it is unclear whether the user wants an original-language transcript vs. translated notes, or multiple `.mp4` files in one folder).

When asking, present a structured decision (`Decision`, `Why it matters`, `Options`, `Recommended default`). Otherwise, adopt a sensible default, state it briefly at delivery, and proceed.

---

## Media Stages (A, B, C): Deterministic Acquisition

### Stage A: Download YouTube Video as MP4 (`download_youtube.py`)

```powershell
uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\download_youtube.py" `
  --url "<youtube_url>" `
  --out-dir "<workspace>\<主題資料夾>" `
  --name "<主題檔名>" `
  --transcribe-if-missing
```

- Selects `<=1080p` H.264 (`avc1`) + AAC (`mp4a`) and merges to `.mp4` via `ffmpeg` for universal HTML5 `<video>` playback.
- Subtitle & ASR flags:
  - `--subs`: Downloads YouTube subtitles (`zh-TW,zh-Hant,zh,en`) and strips rolling duplicate lines into WebVTT `逐字稿.txt`.
  - `--transcribe-if-missing`: Tries YouTube subtitles first; if missing, invokes `transcribe_mp4.py` (`--whisper-lang auto|en|zh`).
  - `--translate-to-en`: Prefers English YouTube subtitles; if missing, translates speech directly into English WebVTT (`--task translate`).

### Stage B: Transcribe or Translate Local MP4 (`transcribe_mp4.py`)

```powershell
# Auto-detect spoken language (English -> English WebVTT; Chinese -> Traditional Chinese WebVTT)
uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\transcribe_mp4.py" `
  --video "<lecture_dir>\<video>.mp4" `
  --out "<lecture_dir>\逐字稿.txt"

# Explicit English transcription OR non-English speech -> English translation:
#   add `--lang en`  OR  `--translate-to-en`
```

- Auto-loads Windows NVIDIA cuBLAS/cuDNN DLLs for CUDA `float16` acceleration (falls back to CPU `int8` if no GPU).
- Detects spoken language before setting `initial_prompt`; applies OpenCC `s2twp` for Chinese output; automatically switches from `large-v3-turbo` to `large-v3` when `--translate-to-en` (`task="translate"`) is used.

### Stage C: Extract Deduplicated, Portrait-Free Slides (`extract_slides.py`)

1. **Why two-pass uniform clustering beats `gt(scene,0.15)`**: Scene filters miss smooth transitions and false-trigger on animated speaker PiP windows. `extract_slides.py` samples uniformly (every 3s), clusters static slide regions globally across the entire video to eliminate recurring duplicates, and handles Windows Unicode paths safely (`np.fromfile` + `cv2.imdecode`).
2. **Pass 1 — Generate candidates & contact sheet**:
   ```powershell
   uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\extract_slides.py" candidate `
     --video "<lecture_dir>\<video>.mp4" `
     --compare-roi "0.0,0.0,0.68,0.72"
   ```
3. **Mandatory Multimodal Check (`read_file` on `_slide_work\review_candidates.jpg`)**:
   - **Drop**: pure talking-head / studio frames, channel bumpers, and duplicate slides (if a slide appears both as a PiP split-screen and full-screen, keep **only the larger full-screen version**; drop zoomed chart crops if the full slide is already clear).
   - **Measure PiP crop box (`x0,y0,x1,y1`)**: When a frame contains two visuals (slide + speaker portrait), keep **only the larger-proportion slide** and crop out human portraits and studio borders.
4. **Pass 2 — Finalize clean crops, manifest & cleanup**:
   ```powershell
   uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\extract_slides.py" finalize `
     --video "<lecture_dir>\<video>.mp4" `
     --out-dir "<lecture_dir>\slides" `
     --keep "1,3,5,7-24" `
     --crop-box "6,79,1354,847"
   ```
   Verify `_slide_work\review_final.jpg` via `read_file` (zero portraits, zero duplicates, unclipped slide text), then delete `_slide_work` (or re-run with `--clean`). Keep `slides/slides_manifest.json` for exact slide timestamps `t`.

---

## Phase 2: Build the Lecture Knowledge DAG & Reconcile Evidence

Read the full transcript (`逐字稿.txt`) AND inspect key slides in `slides/` via `read_file`:

1. **Reconcile Transcript vs. Visual Slide Evidence**:
   - Spoken ASR transcripts frequently garble proper nouns, English acronyms, and numbers (e.g., `Starlink` → `新興沙利`, `宇樹科技` → `羽術科技`). Use the slide text as ground truth to correct ASR homophones in your chapter notes.
   - Where a spoken term or figure remains ambiguous and does not appear on any slide, mark it `"unk"` (`待核`) — never invent facts.
2. **Construct the Minimum Viable Knowledge DAG**:
   - Identify the 4–8 core nodes of the lecture (`前提/定義`, `證據/數據`, `關鍵瓶頸/決策`, `推論/結果`) and directed dependency edges `A -> B` (`B` relies on `A` being understood or established first).
   - **Detect & repair structural defects** common in spoken talks:
     - *Scattered / repeated arguments*: Speakers often tease conclusions in the opening and prove them 25 minutes later — make the prerequisite relation explicit in the DAG and chapter summaries while keeping accurate video timestamps (`start`, `end`).
     - *Orphan / off-topic tail segments*: Isolate live-stream SuperChat / donate Q&A or unrelated tangents into a final Appendix chapter (`附錄：觀眾提問`) so they do not pollute the core Knowledge DAG.
     - *Unsupported leaps*: Clearly separate the speaker's cited evidence from their personal extrapolations.

---

## Phase 3: Execute with Epistemic Traceability (`content.json` → Standalone HTML)

### 3.1 Five Epistemic Certainty Tags

Tag substantive chapter points according to their actual epistemic status:
- `"fact"` / `"established"` (`講者引述`) — Directly supported by slide charts, financial filings, papers, or cited news.
- `"op"` / `"inferred"` (`講者推論`) — Speaker's logical deduction, causal interpretation, or evaluative judgment.
- `"as"` / `"assumed"` (`前提假設`) — Underlying condition or assumption required for an argument to hold.
- `"fc"` / `"proposed"` (`預測／建議`) — Forward-looking forecast, timeline estimate, or actionable recommendation.
- `"unk"` / `"unknown"` (`待核`) — Unverified ASR transcription or unresolved ambiguity.

### 3.2 Choose Adaptive Sections Dynamically (Avoid Template Bloat)

Include only visual/tabular structures that genuinely improve comprehension for this lecture's class:
- Use `dag` (`nodes` + `edges`) in `overview` when concepts/claims have real causal or prerequisite dependencies.
- Use `custom_sections` (`type: "matrix"` for multi-option trade-offs/comparisons; `type: "ladder"` for ordered engineering/learning steps with completion checks) and/or `key_table` (for data-heavy talks). Omit `key_table` or `custom_sections` when a talk does not need them.

### 3.3 `content.json` Schema

Write `content.json` into your scratch directory:

```json
{
  "short_brand": "🚀 太空算力整理",
  "task_class": "Analytical / Strategic（財經與科技戰略分析）",
  "title": "演講主標題",
  "subtitle": "一至兩句話概括講者、背景與核心問題意識。",
  "duration": 4780,
  "meta": ["🎙 講者姓名", "⏱ 約 79 分鐘"],
  "thesis": [
    ["① 核心命題一", "一句話濃縮結論與關鍵證據"]
  ],
  "overview_html": "講者主軸的<b>依賴關係總結</b>：指出前提、證據、關鍵變數與最終結論。",
  "dag": {
    "nodes": [
      { "id": "n1", "type": "前提與技術", "title": "軌道許可＋太空晶片", "desc": "FCC 100 萬顆衛星與抗輻射設計" },
      { "id": "n2", "type": "成本瓶頸", "title": "星艦完全回收重飛", "desc": "決定每公斤入軌成本能否降至 100–200 美元" },
      { "id": "n3", "type": "商業閉環", "title": "算力出租與帝國整併", "desc": "支撐高資本支出並串聯儲能與機器人" }
    ],
    "edges": [
      ["n1", "n3", "技術前提"],
      ["n2", "n3", "成本可行性"]
    ]
  },
  "slides": {
    "1": { "t": 552, "cap": "簡報 #1 的清楚圖說與重點數據" }
  },
  "chapters": [
    {
      "id": "c1",
      "short": "短導覽名",
      "title": "章節完整標題",
      "start": 552,
      "end": 881,
      "summary": "本章核心結論與其在整體知識圖譜中的角色。",
      "points": [
        { "tag": "established", "html": "支援 <b>粗體</b> 的具體數據或簡報引述。" },
        { "tag": "inferred", "html": "講者的因果推論與評價。" },
        { "tag": "assumed", "html": "此推論成立所依賴的前提條件。" },
        { "tag": "proposed", "html": "講者對未來的預測或行動建議。" },
        { "tag": "unknown", "html": "語音辨識同音待核項目。" }
      ],
      "table": {
        "headers": ["比較維度", "方案 A", "方案 B"],
        "rows": [["成本結構", "高固定成本", "低邊際成本"]]
      },
      "callout": "<b>關鍵權衡／限制：</b>選填的重點提示框。",
      "slides": [1]
    }
  ],
  "custom_sections": [
    {
      "id": "decision_matrix",
      "type": "matrix",
      "title": "⚖️ 關鍵戰略權衡矩陣",
      "summary": "依分析維度整理各路徑的條件與風險（僅在內容適合時選用）。",
      "headers": ["決策面向", "關鍵證據", "主要風險", "對應章節"],
      "rows": [["太空資料中心", "太陽能與輻射散熱", "星艦隔熱罩壽命", "c1"]]
    }
  ],
  "key_table_title": "🔢 關鍵數據速查",
  "key_table_headers": ["項目", "數值／內容", "章節"],
  "key_table": [
    ["指標名稱", "對應數值", "c1"]
  ]
}
```

*(Note: `custom_sections` also supports `"type": "ladder"` with `"steps": [{"title": "...", "body": "...", "check": "..."}]` for Procedural / Educational lectures.)*

### 3.4 Compile Standalone HTML (`build_standalone.py`)

- **Base64 slides + embedded transcript, relative MP4**: Slides are resized (`<=1400px`) and Base64-encoded inside the `.html`; never Base64-embed multi-hundred-MB `.mp4` files (linked via relative filename).

```powershell
uv run "C:\Users\samchou\.gemini\config\skills\video-lecture-organizer\scripts\build_standalone.py" `
  --content "<scratch_dir>\content.json" `
  --slides-dir "<lecture_dir>\slides" `
  --transcript "<lecture_dir>\逐字稿.txt" `
  --video-name "<video>.mp4" `
  --out "<lecture_dir>\<主題>_Standalone.html"
```

---

## Phase 4: Task-Specific Validation & Backward Failure Routing

Score the output against both **Universal Checks** and **Class-Specific Checks** before delivery:

1. **Automated Technical & DAG Checks** (enforced by `build_standalone.py`):
   - Every slide in `slides` and `chapters[].slides` maps to a valid Base64 image in `IMGS`.
   - Every `dag.edges` endpoint exists in `dag.nodes` with zero self-loops.
   - Zero unreplaced placeholders; inline `<script>` passes `node --check` (`exit 0`).
2. **Substantive Knowledge & Visual Checks**:
   - **Portrait & duplicate check**: Zero human portraits or PiP windows in `slides/`; zero duplicate slides.
   - **Dependency integrity**: Prerequisites and definitions appear before dependent conclusions; off-topic Q&A isolated to Appendix.
   - **Epistemic honesty**: Facts, speaker inferences, assumptions, forecasts, and ASR `待核` items are explicitly distinguished.
   - **Optional browser verification**: If previewing with the browser subagent, serve via localhost HTTP (`uv run --no-project python -m http.server 8765 --bind 127.0.0.1`), verify rendering/lightbox/video-dock/search, then stop the server task immediately.
3. **Route Failures Backward**:
   - Wrong framing or mismatched output form → return to **Phase 1: Classification**
   - Unmapped slide, missing prerequisite, or tangled chapter logic → return to **Phase 2: Knowledge DAG**
   - Portrait leaked into crop or duplicate slide kept → return to **Stage C (`extract_slides.py finalize`)**
   - JS/reference error or missing epistemic tag → repair `content.json` in **Phase 3** and re-run `build_standalone.py`.

---

## Phase 5: Concise Delivery

Deliver the result cleanly with:
1. Clickable `[filename.html](file:///...)` (and `[slides](file:///...)` if newly extracted).
2. **Key Decisions & Structure**: Briefly note the lecture classification, Knowledge DAG logic, and how slides/chapters were organized.
3. **Validation & Limitations**: Confirm technical/visual checks passed, remind the user to keep `<video>.mp4` alongside the `.html` for timestamp playback, and explicitly list any `待核` ASR homophones or unverified figures.
