"""Create deliberately messy multi-zone stills for offline / CI demos.

These are not pretty shelf photos — they exist so the pipeline has real files.
With OPENAI_API_KEY set, swap in your own phone footage under fixtures/messy/.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "messy"


def _noise(h: int, w: int) -> np.ndarray:
    return np.random.randint(0, 40, (h, w, 3), dtype=np.uint8)


def write_zone(name: str, label: str, glare: bool = False, blur: bool = False) -> Path:
    ROOT.mkdir(parents=True, exist_ok=True)
    img = np.full((720, 1280, 3), 40, dtype=np.uint8)
    img = cv2.add(img, _noise(720, 1280))

    # Fake shelf rows / packs
    colors = [(40, 90, 200), (60, 160, 60), (20, 20, 180), (180, 120, 40)]
    for r, y in enumerate(range(120, 620, 110)):
        for c, x in enumerate(range(80, 1100, 160)):
            color = colors[(r + c) % len(colors)]
            cv2.rectangle(img, (x, y), (x + 130, y + 90), color, -1)
            cv2.putText(
                img,
                f"PB{r}{c}",
                (x + 20, y + 50),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (240, 240, 240),
                2,
            )

    cv2.putText(img, label, (40, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2)

    if glare:
        overlay = img.copy()
        cv2.circle(overlay, (900, 280), 220, (255, 255, 255), -1)
        img = cv2.addWeighted(overlay, 0.55, img, 0.45, 0)
        # wash out lower labels
        img[400:650, 200:1100] = cv2.GaussianBlur(img[400:650, 200:1100], (31, 31), 0)

    if blur:
        img = cv2.GaussianBlur(img, (21, 21), 0)

    # Thumb occlusion
    cv2.ellipse(img, (80, 700), (160, 120), 0, 0, 360, (20, 20, 20), -1)

    out = ROOT / f"{name}.jpg"
    cv2.imwrite(str(out), img)
    return out


def main() -> None:
    paths = [
        write_zone("aisle", "AISLE — angled", blur=False),
        write_zone("endcap", "ENDCAP — cutoff", blur=True),
        write_zone("cooler", "COOLER — glare", glare=True, blur=True),
        write_zone("back_stock", "BACK STOCK — dim"),
    ]
    print("Wrote:")
    for p in paths:
        print(" ", p)


if __name__ == "__main__":
    main()