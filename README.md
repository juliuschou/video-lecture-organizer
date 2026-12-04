# video-lecture-organizer

Agent skill for extracting deduplicated, portrait-free presentation slides from lecture/commentary MP4 videos and synthesizing transcripts + slides + MP4 into a standalone pure HTML + Vanilla JS interactive study page.

## Structure

- `SKILL.md` — Workflow instructions, multimodal review checklist, epistemic tagging rules (`講者引述` / `講者觀點` / `預測` / `待核`), and `content.json` schema.
- `scripts/extract_slides.py` — Two-stage (`candidate` / `finalize`) FFmpeg + OpenCV slide extractor, deduplicator, and PiP speaker-inset cropper (compatible with `uv run` and Windows Unicode paths).
- `scripts/build_standalone.py` — Resizes & Base64-encodes slides, parses WebVTT/SRT/plain-text transcripts, injects structured content into `assets/template.html`, and validates references + JS syntax (`node --check`).
- `assets/template.html` — Zero-dependency pure HTML + CSS + Vanilla JS interactive template (timeline bar, floating video dock, lightbox, font scaling, dark/light theme, live transcript search).
