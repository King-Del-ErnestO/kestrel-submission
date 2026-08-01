"""Sample frames from uploaded video (or accept a still image as a 1-frame clip)."""

from __future__ import annotations

from pathlib import Path

import cv2

from app.config import settings


IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def extract_frames(media_path: str | Path, zone: str, out_dir: str | Path | None = None) -> list[str]:
    path = Path(media_path)
    if not path.exists():
        raise FileNotFoundError(f"Media not found: {path}")

    dest = Path(out_dir) if out_dir else settings.upload_path / "frames" / path.stem
    dest.mkdir(parents=True, exist_ok=True)

    if path.suffix.lower() in IMAGE_SUFFIXES:
        out = dest / f"{zone}_frame_000.jpg"
        img = cv2.imread(str(path))
        if img is None:
            raise ValueError(f"Could not read image: {path}")
        cv2.imwrite(str(out), img)
        return [str(out)]

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"Could not open video: {path}")

    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    n = max(1, settings.frames_per_clip)
    saved: list[str] = []

    if frame_count <= 0:
        # Some codecs report 0 — grab sequentially
        idx = 0
        while len(saved) < n:
            ok, frame = cap.read()
            if not ok:
                break
            if idx % max(1, 15) == 0:
                out = dest / f"{zone}_frame_{len(saved):03d}.jpg"
                cv2.imwrite(str(out), frame)
                saved.append(str(out))
            idx += 1
    else:
        indices = _sample_indices(frame_count, n)
        for i, frame_idx in enumerate(indices):
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok:
                continue
            out = dest / f"{zone}_frame_{i:03d}.jpg"
            cv2.imwrite(str(out), frame)
            saved.append(str(out))

    cap.release()
    if not saved:
        raise ValueError(f"No frames extracted from {path}")
    return saved


def _sample_indices(total: int, n: int) -> list[int]:
    if total <= n:
        return list(range(total))
    # Bias toward middle of clip (often the steadiest part of a phone pan)
    step = (total - 1) / (n - 1) if n > 1 else 0
    return [min(total - 1, int(round(i * step))) for i in range(n)]