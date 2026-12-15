"""Prepare Nabd visual assets (logo PNG & ICO) and synthesized WAV sound packs."""
from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "nabd" / "assets"
SOUNDS_DIR = ASSETS_DIR / "sounds"
UPLOADED_LOGO = Path(
    r"C:\Users\HusamMaljebzi\.gemini\antigravity\brain\a99785e9-f42a-4532-9919-f9beb792a16b\.user_uploaded\media_1797323191375_0dadb245.jpg"
)


def prepare_logo() -> None:
    """Crop the black outer border of the uploaded squircle logo and make corners transparent."""
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    img = Image.open(UPLOADED_LOGO).convert("RGBA")
    w, h = img.size

    # Find bounding box of non-black pixels (squircle itself is dark violet #1a1528 on pure black #000000)
    px = img.load()
    min_x, min_y, max_x, max_y = w, h, 0, 0
    for y in range(h):
        for x in range(w):
            r, g, b, _ = px[x, y]
            if r > 12 or g > 12 or b > 12:
                if x < min_x:
                    min_x = x
                if y < min_y:
                    min_y = y
                if x > max_x:
                    max_x = x
                if y > max_y:
                    max_y = y

    # Keep a clean square crop around the squircle
    if max_x > min_x and max_y > min_y:
        box_w = max_x - min_x + 1
        box_h = max_y - min_y + 1
        side = max(box_w, box_h)
        cx = (min_x + max_x) // 2
        cy = (min_y + max_y) // 2
        left = max(0, cx - side // 2)
        top = max(0, cy - side // 2)
        right = min(w, left + side)
        bottom = min(h, top + side)
        cropped = img.crop((left, top, right, bottom))
    else:
        cropped = img

    size = 512
    cropped = cropped.resize((size, size), Image.Resampling.LANCZOS)

    # Apply smooth rounded-square alpha mask matching the squircle corners (~22% radius)
    mask = Image.new("L", (size * 2, size * 2), 0)
    draw = ImageDraw.Draw(mask)
    radius = int(size * 2 * 0.225)
    draw.rounded_rectangle((0, 0, size * 2 - 1, size * 2 - 1), radius=radius, fill=255)
    mask = mask.resize((size, size), Image.Resampling.LANCZOS)
    cropped.putalpha(mask)

    png_path = ASSETS_DIR / "logo.png"
    cropped.save(png_path, format="PNG")

    ico_path = ASSETS_DIR / "logo.ico"
    cropped.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Saved {png_path} and {ico_path}")


def _write_wav(path: Path, samples: list[float], sample_rate: int = 44100) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    peak = max((abs(s) for s in samples), default=1.0)
    norm = 0.85 / max(peak, 1e-6)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for s in samples:
            val = max(-32767, min(32767, int(s * norm * 32767)))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


def _synthesize_notes(
    notes: list[tuple[float, float, float, float]],
    timbre: str,
    total_duration: float,
    sample_rate: int = 44100,
) -> list[float]:
    """Synthesize musical tones: notes = [(start_s, dur_s, freq_hz, amp), ...]."""
    total_samples = int(total_duration * sample_rate)
    buf = [0.0] * total_samples
    for start_s, dur_s, freq, amp in notes:
        i0 = int(start_s * sample_rate)
        n = int(dur_s * sample_rate)
        for k in range(n):
            idx = i0 + k
            if idx >= total_samples:
                break
            t = k / sample_rate
            # Smooth attack + exponential decay envelope
            attack = min(1.0, t / 0.015)
            decay = math.exp(-t / (dur_s * 0.36))
            env = attack * decay
            if timbre == "calm":
                sig = (
                    1.0 * math.sin(2 * math.pi * freq * t)
                    + 0.25 * math.sin(2 * math.pi * freq * 2 * t) * math.exp(-t * 4)
                    + 0.08 * math.sin(2 * math.pi * freq * 3 * t) * math.exp(-t * 7)
                )
            elif timbre == "warm":
                sig = (
                    1.0 * math.sin(2 * math.pi * freq * t)
                    + 0.42 * math.sin(2 * math.pi * freq * 2 * t) * math.exp(-t * 2.5)
                    + 0.16 * math.sin(2 * math.pi * freq * 3 * t) * math.exp(-t * 5)
                    + 0.06 * math.sin(2 * math.pi * freq * 4 * t) * math.exp(-t * 8)
                )
            else:  # digital
                sig = (
                    0.85 * math.sin(2 * math.pi * freq * t)
                    + 0.28 * math.sin(2 * math.pi * freq * 2.0 * t)
                    + 0.12 * math.sin(2 * math.pi * freq * 4.0 * t) * math.exp(-t * 6)
                )
            buf[idx] += amp * env * sig
    return buf


def prepare_sounds() -> None:
    """Create 3 distinct sound packs (calm, warm, digital) x 2 distinct cues (focus_done, break_done)."""
    SOUNDS_DIR.mkdir(parents=True, exist_ok=True)

    # Focus complete: warm ascending/resolving triad (feels rewarding and settled)
    # Break complete: shorter, brisk two-note upward cue (signals fresh start)
    packs = {
        "calm": {
            "focus_done": (
                [(0.00, 0.75, 523.25, 0.7), (0.14, 0.85, 659.25, 0.75), (0.28, 1.05, 783.99, 0.85)],
                1.45,
            ),
            "break_done": (
                [(0.00, 0.35, 587.33, 0.75), (0.16, 0.55, 880.00, 0.85)],
                0.80,
            ),
        },
        "warm": {
            "focus_done": (
                [(0.00, 0.70, 440.00, 0.75), (0.15, 0.80, 554.37, 0.75), (0.30, 1.10, 659.25, 0.85)],
                1.50,
            ),
            "break_done": (
                [(0.00, 0.32, 493.88, 0.75), (0.15, 0.55, 739.99, 0.85)],
                0.78,
            ),
        },
        "digital": {
            "focus_done": (
                [(0.00, 0.22, 659.25, 0.7), (0.12, 0.22, 880.00, 0.75), (0.24, 0.60, 1046.50, 0.85)],
                0.95,
            ),
            "break_done": (
                [(0.00, 0.18, 783.99, 0.75), (0.13, 0.32, 1174.66, 0.85)],
                0.55,
            ),
        },
    }

    for pack_name, cues in packs.items():
        for cue_name, (notes, dur) in cues.items():
            samples = _synthesize_notes(notes, pack_name, dur)
            out = SOUNDS_DIR / f"{pack_name}_{cue_name}.wav"
            _write_wav(out, samples)
            print(f"Generated {out.name}")


if __name__ == "__main__":
    prepare_logo()
    prepare_sounds()
