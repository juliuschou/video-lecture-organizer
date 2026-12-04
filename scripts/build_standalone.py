# /// script
# dependencies = ["opencv-python-headless", "numpy"]
# ///
"""
Assemble a pure HTML + Vanilla JS standalone lecture webpage from:
  - Structured content JSON (`--content`)
  - Slide images directory (`--slides-dir`)
  - Transcript file (`--transcript`, supports WebVTT, SRT, [MM:SS] lines, or plain text)
  - Relative MP4 filename (`--video-name`)

Outputs a single downloadable `.html` file with Base64-compressed slide images,
embedded searchable transcript, interactive chapter timeline, floating video dock,
lightbox, epistemic tags, and dark/light theme support. Automatically validates
slide references and JavaScript syntax (`node --check` when available).
"""

from __future__ import annotations
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import cv2
import numpy as np


def imread_u8(path: Path) -> np.ndarray:
    arr = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError(f"Failed to decode slide image: {path}")
    return img


def encode_slides(slides_dir: Path, max_w: int = 1400, quality: int = 88) -> dict[str, str]:
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    files = [p for p in slides_dir.iterdir() if p.is_file() and p.suffix.lower() in exts]
    if not files:
        sys.exit(f"No slide images found in {slides_dir}")

    def sort_key(p: Path) -> tuple[int, str]:
        nums = re.findall(r"\d+", p.stem)
        return (int(nums[-1]) if nums else 999999, p.name)

    files.sort(key=sort_key)
    imgs: dict[str, str] = {}
    for idx, p in enumerate(files, 1):
        nums = re.findall(r"\d+", p.stem)
        key = str(int(nums[-1])) if nums else str(idx)
        if key in imgs:
            key = str(idx)
        im = imread_u8(p)
        h, w = im.shape[:2]
        if w > max_w:
            im = cv2.resize(im, (max_w, int(h * max_w / w)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            raise RuntimeError(f"Failed to JPEG-encode {p}")
        imgs[key] = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")
    return imgs


def parse_ts(h: str | None, m: str, s: str) -> int:
    return (int(h) * 3600 if h else 0) + int(m) * 60 + int(s)


def parse_transcript(path: Path) -> list[list]:
    raw = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")

    # Case 1: WebVTT or SRT blocks (`00:01:02.340 --> ...` or `00:01:02,340 --> ...`)
    block_re = re.compile(
        r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,]\d+\s*-->\s*[^\n]+\n([\s\S]+?)(?=\n\n|\Z)"
    )
    matches = list(block_re.finditer(raw))
    cues: list[tuple[int, str]] = []
    if matches:
        for m in matches:
            t = parse_ts(m.group(1), m.group(2), m.group(3))
            lines = [
                ln.strip()
                for ln in m.group(4).splitlines()
                if ln.strip() and not ln.strip().isdigit()
            ]
            txt = " ".join(lines).strip()
            if txt:
                cues.append((t, txt))
    else:
        # Case 2: Line-level timestamps `[01:23:45] text` or `12:34 text`
        line_re = re.compile(r"^\s*\[?(?:(\d+):)?(\d{1,2}):(\d{2})\]?\s+(.+)$")
        for ln in raw.splitlines():
            m = line_re.match(ln)
            if m:
                cues.append((parse_ts(m.group(1), m.group(2), m.group(3)), m.group(4).strip()))
        # Case 3: Plain paragraphs without timestamps
        if not cues:
            paras = [p.strip().replace("\n", " ") for p in raw.split("\n\n") if p.strip()]
            return [[0, p] for p in paras]

    # Merge short subtitle cues into readable ~90-160 char paragraphs
    rows: list[list] = []
    cur: list | None = None
    for t, txt in cues:
        if cur is None:
            cur = [t, txt]
        else:
            sep = " " if (cur[1][-1:].isascii() and txt[:1].isascii()) else ""
            cur[1] += sep + txt
        if (len(cur[1]) >= 90 and re.search(r"[。？！?!，,.;]$", cur[1])) or len(cur[1]) >= 160:
            rows.append(cur)
            cur = None
    if cur:
        rows.append(cur)
    return rows


def safe_json(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def validate_content(data: dict, imgs: dict[str, str]) -> None:
    required_top = ["title", "subtitle", "duration", "chapters", "slides"]
    for k in required_top:
        if k not in data:
            sys.exit(f"content.json missing required top-level key: '{k}'")

    slides_meta = {str(k): v for k, v in data["slides"].items()}
    missing_imgs = [k for k in slides_meta if k not in imgs]
    if missing_imgs:
        sys.exit(f"content.json 'slides' references IDs not found in slides-dir: {missing_imgs} (available: {list(imgs.keys())})")

    for ch in data["chapters"]:
        for s in ch.get("slides", []):
            sk = str(s)
            if sk not in slides_meta:
                sys.exit(f"Chapter '{ch.get('id')}' references slide {sk} not defined in content.json 'slides'")

    if "dag" in data and data["dag"]:
        node_ids = {n["id"] for n in data["dag"].get("nodes", [])}
        for edge in data["dag"].get("edges", []):
            if len(edge) < 2 or edge[0] not in node_ids or edge[1] not in node_ids:
                sys.exit(f"Invalid DAG edge {edge}: endpoints must exist in dag.nodes {sorted(node_ids)}")
            if edge[0] == edge[1]:
                sys.exit(f"Self-loop detected in Knowledge DAG: {edge}")


def check_js_syntax(html: str) -> None:
    node = shutil.which("node")
    if not node:
        print("[warn] 'node' not found on PATH; skipping JS syntax check.")
        return
    m = re.search(r"<script>([\s\S]*)</script>", html)
    if not m:
        sys.exit("Template missing <script>...</script> block.")
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
        tf.write(m.group(1))
        tmp_js = tf.name
    try:
        res = subprocess.run([node, "--check", tmp_js], capture_output=True, text=True)
        if res.returncode != 0:
            sys.exit(f"JS syntax check failed:\n{res.stderr}")
        print("[ok] JS syntax verified via `node --check`.")
    finally:
        if os.path.exists(tmp_js):
            os.remove(tmp_js)


def main() -> None:
    ap = argparse.ArgumentParser(description="Build standalone lecture HTML page.")
    ap.add_argument("--content", required=True, help="Path to structured content.json.")
    ap.add_argument("--slides-dir", required=True, help="Directory containing slide images.")
    ap.add_argument("--transcript", required=True, help="Path to transcript file (.txt / .vtt / .srt).")
    ap.add_argument("--video-name", required=True, help="Relative MP4 filename in same folder (e.g. 'talk.mp4').")
    ap.add_argument("--out", required=True, help="Output standalone HTML path.")
    ap.add_argument("--template", default=None, help="Optional custom HTML template path.")
    ap.add_argument("--max-width", type=int, default=1400, help="Max width in px for embedded slides (default: 1400).")
    ap.add_argument("--jpeg-quality", type=int, default=88, help="JPEG quality 1-100 (default: 88).")
    args = ap.parse_args()

    skill_root = Path(__file__).resolve().parent.parent
    tpl_path = Path(args.template).resolve() if args.template else skill_root / "assets" / "template.html"
    if not tpl_path.exists():
        sys.exit(f"Template not found: {tpl_path}")

    data = json.loads(Path(args.content).read_text(encoding="utf-8-sig"))
    data["video_file"] = args.video_name

    imgs = encode_slides(Path(args.slides_dir).resolve(), max_w=args.max_width, quality=args.jpeg_quality)
    validate_content(data, imgs)
    transcript = parse_transcript(Path(args.transcript).resolve())

    tpl = tpl_path.read_text(encoding="utf-8")
    html = (
        tpl.replace("__PAGE_TITLE__", data["title"])
        .replace("/*__PAGE_DATA__*/", f"const PAGE_DATA = {safe_json(data)};")
        .replace("/*__IMGS__*/", f"const IMGS = {safe_json(imgs)};")
        .replace("/*__TRANSCRIPT__*/", f"const TRANSCRIPT = {safe_json(transcript)};")
    )

    for ph in ("/*__PAGE_DATA__*/", "/*__IMGS__*/", "/*__TRANSCRIPT__*/", "__PAGE_TITLE__"):
        if ph in html:
            sys.exit(f"Unreplaced placeholder left in output: {ph}")

    check_js_syntax(html)

    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"[ok] Built standalone HTML: {out_path} ({size_mb:.2f} MB)")
    print(f"     Chapters: {len(data['chapters'])} | Slides: {len(imgs)} | Transcript blocks: {len(transcript)}")


if __name__ == "__main__":
    main()
