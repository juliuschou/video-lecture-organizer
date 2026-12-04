# /// script
# dependencies = ["opencv-python-headless", "numpy"]
# ///
"""
Extract unique, portrait-free presentation slides from an MP4 lecture/talk video.

Two-stage workflow designed for multimodal AI agents on Windows/macOS/Linux:
  1. `candidate`: Sample video with FFmpeg, cluster static slide segments globally
     (deduplicating slides that reappear later), extract full-res candidate frames,
     and build a numbered contact sheet (`_slide_work/review_candidates.jpg`) +
     metadata (`_slide_work/candidates.json`).
  2. `finalize`: Given selected candidate IDs (`--keep`) and crop settings
     (`--crop-box` for dual-pane/PiP frames, with automatic full-screen slide
     detection), export clean `slides/slide_01.png ...`, generate
     `slides/slides_manifest.json` + `_slide_work/review_final.jpg`, and optionally
     clean temporary files (`--clean`).

Windows Unicode safety: Never uses cv2.imread/cv2.imwrite directly; always uses
np.fromfile + cv2.imdecode / cv2.imencode + tofile.
"""

from __future__ import annotations
import argparse
import glob
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
import cv2
import numpy as np


def imread_u8(path: Path) -> np.ndarray:
    arr = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError(f"Failed to decode image: {path}")
    return img


def imwrite_u8(path: Path, img: np.ndarray, quality: int = 92) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ext = path.suffix.lower()
    params = [cv2.IMWRITE_JPEG_QUALITY, quality] if ext in (".jpg", ".jpeg") else []
    ok, buf = cv2.imencode(ext, img, params)
    if not ok:
        raise RuntimeError(f"Failed to encode image: {path}")
    buf.tofile(str(path))


def make_contact_sheet(
    items: list[tuple[str, Path]],
    out_path: Path,
    thumb_w: int = 480,
    cols: int = 4,
) -> None:
    if not items:
        return
    thumbs: list[np.ndarray] = []
    thumb_h = int(thumb_w * 9 / 16)
    for label, p in items:
        img = imread_u8(p)
        h, w = img.shape[:2]
        scale = min(thumb_w / w, thumb_h / h)
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
        canvas = np.full((thumb_h, thumb_w, 3), 24, dtype=np.uint8)
        y0, x0 = (thumb_h - nh) // 2, (thumb_w - nw) // 2
        canvas[y0 : y0 + nh, x0 : x0 + nw] = resized
        # Draw label badge at top-left
        cv2.rectangle(canvas, (0, 0), (min(thumb_w, 230), 30), (0, 0, 0), -1)
        cv2.putText(
            canvas,
            label,
            (8, 22),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.62,
            (80, 230, 255),
            2,
            cv2.LINE_AA,
        )
        thumbs.append(canvas)

    rows = math.ceil(len(thumbs) / cols)
    blank = np.full((thumb_h, thumb_w, 3), 16, dtype=np.uint8)
    while len(thumbs) < rows * cols:
        thumbs.append(blank)
    grid_rows = [
        np.hstack(thumbs[r * cols : (r + 1) * cols]) for r in range(rows)
    ]
    sheet = np.vstack(grid_rows)
    imwrite_u8(out_path, sheet, quality=85)


def parse_roi(roi_str: str, w: int, h: int) -> tuple[int, int, int, int]:
    vals = [float(x) for x in roi_str.split(",")]
    if len(vals) != 4:
        raise ValueError("ROI must have 4 comma-separated numbers: x0,y0,x1,y1")
    if max(vals) <= 1.0:
        return int(vals[0] * w), int(vals[1] * h), int(vals[2] * w), int(vals[3] * h)
    return int(vals[0]), int(vals[1]), int(vals[2]), int(vals[3])


def parse_id_spec(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def cmd_candidate(args: argparse.Namespace) -> None:
    video = Path(args.video).resolve()
    if not video.exists():
        sys.exit(f"Video not found: {video}")
    work = Path(args.work_dir).resolve() if args.work_dir else video.parent / "_slide_work"
    f_dir = work / "samples"
    raw_dir = work / "raw"
    f_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)

    step = float(args.interval)
    if not list(f_dir.glob("f_*.jpg")) or args.resample:
        for old in f_dir.glob("f_*.jpg"):
            old.unlink()
        cmd = [
            "ffmpeg", "-v", "error", "-y",
            "-i", str(video),
            "-vf", f"fps=1/{step},scale=480:270",
            "-q:v", "3",
            str(f_dir / "f_%05d.jpg"),
        ]
        print(f"[1/3] Sampling video every {step}s ...")
        subprocess.run(cmd, check=True)

    files = sorted(f_dir.glob("f_*.jpg"))
    if not files:
        sys.exit("No frames sampled from video.")

    H, W = 270, 480
    rx0, ry0, rx1, ry1 = parse_roi(args.compare_roi, W, H)

    def feat_and_stability(img: np.ndarray) -> np.ndarray:
        sub = cv2.cvtColor(img[ry0:ry1, rx0:rx1], cv2.COLOR_BGR2GRAY)
        small = cv2.resize(sub, (96, 54), interpolation=cv2.INTER_AREA).astype(np.float32)
        small -= small.mean()
        norm = float(np.linalg.norm(small)) + 1e-6
        return small / norm

    print(f"[2/3] Computing features & static runs across {len(files)} frames ...")
    feats = [feat_and_stability(imread_u8(f)) for f in files]

    # Identify static frames: slide regions remain nearly identical across adjacent samples
    static_indices: list[int] = []
    for i in range(len(files)):
        sim_prev = float((feats[i] * feats[i - 1]).sum()) if i > 0 else 0.0
        sim_next = float((feats[i] * feats[i + 1]).sum()) if i + 1 < len(files) else 0.0
        if max(sim_prev, sim_next) >= args.static_sim:
            static_indices.append(i)

    # Global clustering to deduplicate recurring slides
    clusters: list[dict] = []  # {"feat": arr, "members": [idx, ...]}
    for idx in static_indices:
        fe = feats[idx]
        best_sim, best_k = -1.0, -1
        for k, cl in enumerate(clusters):
            sim = float((cl["feat"] * fe).sum())
            if sim > best_sim:
                best_sim, best_k = sim, k
        if best_sim >= args.cluster_sim:
            clusters[best_k]["members"].append(idx)
        else:
            clusters.append({"feat": fe, "members": [idx]})

    min_samples = max(1, int(math.ceil(args.min_duration / step)))
    kept_clusters = [c for c in clusters if len(c["members"]) >= min_samples]

    print(f"[3/3] Extracting {len(kept_clusters)} candidate full-res frames ...")
    for old in raw_dir.glob("cand_*.jpg"):
        old.unlink()

    manifest: list[dict] = []
    sheet_items: list[tuple[str, Path]] = []
    for cid, cl in enumerate(kept_clusters, 1):
        members = cl["members"]
        # Pick 70% into the first contiguous appearance so transitions/animations have settled
        first_run = [members[0]]
        for m in members[1:]:
            if m - first_run[-1] <= 2:
                first_run.append(m)
            else:
                break
        pick_idx = first_run[int(len(first_run) * 0.7)]
        first_t = round(members[0] * step, 1)
        sample_t = round(pick_idx * step + step * 0.5, 1)
        out_img = raw_dir / f"cand_{cid:03d}.jpg"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-ss", str(sample_t),
                "-i", str(video),
                "-frames:v", "1",
                "-q:v", "2",
                str(out_img),
            ],
            check=True,
        )
        mm, ss = divmod(int(first_t), 60)
        hh, mm = divmod(mm, 60)
        ts_label = f"{hh}:{mm:02d}:{ss:02d}" if hh else f"{mm:02d}:{ss:02d}"
        manifest.append(
            {
                "id": cid,
                "first_t": int(first_t),
                "sample_t": sample_t,
                "timestamp": ts_label,
                "duration_est_s": round(len(members) * step, 1),
                "raw_file": str(out_img),
            }
        )
        sheet_items.append((f"#{cid} @ {ts_label} ({len(members)*int(step)}s)", out_img))

    cand_json = work / "candidates.json"
    cand_json.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    sheet_path = work / "review_candidates.jpg"
    make_contact_sheet(sheet_items, sheet_path, thumb_w=480, cols=4)
    print(f"Done! {len(manifest)} candidates saved.")
    print(f"  Contact sheet: {sheet_path}")
    print(f"  Metadata JSON: {cand_json}")
    print("Next: Inspect review_candidates.jpg via read_file to drop pure-speaker frames & near-duplicates, then run `finalize`.")


def auto_crop_slide(
    img: np.ndarray,
    crop_box: str | None,
) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    H, W = img.shape[:2]
    if not crop_box:
        return img, (0, 0, W, H)

    # Check if this frame is already a full-screen slide (edges/content span right & bottom margins
    # without a split studio background)
    x0, y0, x1, y1 = parse_roi(crop_box, W, H)
    if crop_box.startswith("auto:"):
        _, spec = crop_box.split(":", 1)
        x0, y0, x1, y1 = parse_roi(spec, W, H)

    # Detect whether outer margin outside crop_box shares a uniform/card slide background with inside
    # vs studio wallpaper + PiP. Compare border color continuity along x = x1.
    left_strip = img[int(H * 0.1) : int(H * 0.5), max(0, x1 - 12) : x1].astype(np.float32)
    right_strip = img[int(H * 0.1) : int(H * 0.5), min(W - 1, x1 + 4) : min(W, x1 + 16)].astype(np.float32)
    seam_diff = float(np.abs(left_strip.mean(axis=(0, 1)) - right_strip.mean(axis=(0, 1))).mean())
    if seam_diff < 8.0:
        # Seamless across x1 => full-screen slide! Keep full frame.
        return img, (0, 0, W, H)

    return img[y0:y1, x0:x1], (x0, y0, x1, y1)


def cmd_finalize(args: argparse.Namespace) -> None:
    video = Path(args.video).resolve()
    work = Path(args.work_dir).resolve() if args.work_dir else video.parent / "_slide_work"
    cand_json = work / "candidates.json"
    if not cand_json.exists():
        sys.exit(f"candidates.json not found at {cand_json}. Run `candidate` first.")

    candidates = {c["id"]: c for c in json.loads(cand_json.read_text(encoding="utf-8"))}
    keep_ids = parse_id_spec(args.keep) if args.keep else sorted(candidates.keys())
    full_ids = set(parse_id_spec(args.full_ids)) if args.full_ids else set()

    out_dir = Path(args.out_dir).resolve() if args.out_dir else video.parent / "slides"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("slide_*.png"):
        old.unlink()

    final_manifest: list[dict] = []
    sheet_items: list[tuple[str, Path]] = []

    for slide_no, cid in enumerate(keep_ids, 1):
        if cid not in candidates:
            sys.exit(f"Candidate ID {cid} not in candidates.json")
        c = candidates[cid]
        img = imread_u8(Path(c["raw_file"]))
        H, W = img.shape[:2]
        if cid in full_ids or not args.crop_box:
            cropped, box = img, (0, 0, W, H)
        else:
            cropped, box = auto_crop_slide(img, args.crop_box)

        out_file = out_dir / f"slide_{slide_no:02d}.png"
        imwrite_u8(out_file, cropped)
        entry = {
            "slide": slide_no,
            "file": out_file.name,
            "t": c["first_t"],
            "timestamp": c["timestamp"],
            "crop_box": list(box),
            "source_candidate": cid,
        }
        final_manifest.append(entry)
        sheet_items.append((f"slide_{slide_no:02d} @ {c['timestamp']}", out_file))

    manifest_path = out_dir / "slides_manifest.json"
    manifest_path.write_text(json.dumps(final_manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    review_final = work / "review_final.jpg"
    make_contact_sheet(sheet_items, review_final, thumb_w=480, cols=4)
    print(f"Exported {len(final_manifest)} slides to {out_dir}")
    print(f"Manifest: {manifest_path}")

    if args.clean:
        shutil.rmtree(work, ignore_errors=True)
        print(f"Cleaned temporary directory: {work}")
    else:
        print(f"Final review sheet: {review_final} (re-run with --clean or delete {work} after verifying)")


def main() -> None:
    p = argparse.ArgumentParser(description="Extract deduplicated, portrait-free slides from MP4.")
    sub = p.add_subparsers(dest="mode", required=True)

    p1 = sub.add_parser("candidate", help="Sample MP4, cluster static slides, and build review sheet.")
    p1.add_argument("--video", required=True, help="Path to MP4 file.")
    p1.add_argument("--work-dir", default=None, help="Temp work directory (default: <video_dir>/_slide_work).")
    p1.add_argument("--interval", type=float, default=3.0, help="Sampling interval in seconds (default: 3.0).")
    p1.add_argument(
        "--compare-roi",
        default="0.0,0.0,0.68,0.72",
        help="Normalized ROI x0,y0,x1,y1 used for similarity clustering so bottom-right PiP motion is ignored (default: 0.0,0.0,0.68,0.72).",
    )
    p1.add_argument("--static-sim", type=float, default=0.985, help="Cosine similarity between adjacent samples to count as static slide (default: 0.985).")
    p1.add_argument("--cluster-sim", type=float, default=0.965, help="Cosine similarity threshold to merge into an existing slide cluster (default: 0.965).")
    p1.add_argument("--min-duration", type=float, default=9.0, help="Minimum total duration in seconds to keep a cluster (default: 9.0).")
    p1.add_argument("--resample", action="store_true", help="Force re-running FFmpeg frame sampling.")
    p1.set_defaults(func=cmd_candidate)

    p2 = sub.add_parser("finalize", help="Crop and export final deduplicated slides + manifest.")
    p2.add_argument("--video", required=True, help="Path to MP4 file.")
    p2.add_argument("--work-dir", default=None, help="Temp work directory.")
    p2.add_argument("--out-dir", default=None, help="Output directory (default: <video_dir>/slides).")
    p2.add_argument("--keep", default=None, help="Comma/range list of candidate IDs to keep, e.g. '1,3,5,7-24'.")
    p2.add_argument(
        "--crop-box",
        default=None,
        help="Slide crop box x0,y0,x1,y1 (pixels or 0..1 normalized) to strip speaker PiP; full-screen slides are preserved automatically.",
    )
    p2.add_argument("--full-ids", default=None, help="Candidate IDs that should always keep full 1920x1080 frame.")
    p2.add_argument("--clean", action="store_true", help="Delete _slide_work temp directory after exporting.")
    p2.set_defaults(func=cmd_finalize)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
