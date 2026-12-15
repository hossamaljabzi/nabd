"""Audio playback service using QSoundEffect with volume-scaled Windows WAV file playback."""
from __future__ import annotations

import hashlib
import os
import struct
import tempfile
import wave
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QUrl

try:
    from PySide6.QtMultimedia import QSoundEffect
except Exception:  # pragma: no cover
    QSoundEffect = None  # type: ignore[assignment]

from nabd.core.models import AppSettings
from nabd.services import asset_path


def _write_scaled_wav(src: Path, volume: float) -> Optional[Path]:
    """Scale 16-bit PCM WAV samples to a cached temp file for non-blocking winsound playback."""
    try:
        vol_pct = max(1, min(100, int(round(volume * 100))))
        if vol_pct >= 99:
            return src
        cache_dir = Path(tempfile.gettempdir()) / "nabd_audio_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        key = hashlib.md5(f"{src.resolve()}:{src.stat().st_mtime_ns}:{vol_pct}".encode("utf-8")).hexdigest()[:12]
        out_path = cache_dir / f"{src.stem}_{vol_pct}_{key}.wav"
        if out_path.is_file() and out_path.stat().st_size > 44:
            return out_path

        with wave.open(str(src), "rb") as rf:
            params = rf.getparams()
            raw = rf.readframes(rf.getnframes())
        if params.sampwidth != 2:
            return src
        count = len(raw) // 2
        samples = struct.unpack(f"<{count}h", raw)
        scaled = [max(-32767, min(32767, int(s * volume))) for s in samples]
        tmp_path = out_path.with_suffix(".tmp")
        with wave.open(str(tmp_path), "wb") as wf:
            wf.setparams(params)
            wf.writeframes(struct.pack(f"<{count}h", *scaled))
        tmp_path.replace(out_path)
        return out_path
    except Exception:
        return src if src.is_file() else None


class AudioService(QObject):
    """Plays short non-blocking focus/break chimes without changing system volume."""

    def __init__(self, settings: AppSettings, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._effects: dict[str, object] = {}

    def resolve_sound_file(self, cue: str) -> Optional[Path]:
        """Resolve cue ('focus_done' or 'break_done') to a valid WAV file path."""
        if cue == "focus_done" and self.settings.focus_sound_custom:
            custom = Path(self.settings.focus_sound_custom)
            if custom.is_file():
                return custom
        if cue == "break_done" and self.settings.break_sound_custom:
            custom = Path(self.settings.break_sound_custom)
            if custom.is_file():
                return custom
        pack = self.settings.sound_pack
        candidate = asset_path("sounds", f"{pack}_{cue}.wav")
        if candidate.is_file():
            return candidate
        fallback = asset_path("sounds", f"calm_{cue}.wav")
        return fallback if fallback.is_file() else None

    def play(self, cue: str, ignore_mute: bool = False) -> bool:
        """Play a sound cue safely. Never raises even if audio hardware is missing."""
        if self.settings.sound_muted and not ignore_mute:
            return False
        path = self.resolve_sound_file(cue)
        if path is None:
            return False
        volume = max(0.0, min(1.0, self.settings.sound_volume / 100.0))
        if volume <= 0.0 and not ignore_mute:
            return False
        effective_vol = volume if volume > 0 else 0.7

        if QSoundEffect is not None:
            try:
                effect = self._effects.get(cue)
                if effect is None:
                    effect = QSoundEffect(self)
                    self._effects[cue] = effect
                src = QUrl.fromLocalFile(str(path))
                if effect.source() != src:
                    effect.setSource(src)
                effect.setVolume(effective_vol)
                effect.play()
                return True
            except Exception:
                pass

        # Native Windows async WAV playback with true in-app volume scaling
        if os.name == "nt":
            try:
                import winsound

                play_path = _write_scaled_wav(path, effective_vol)
                if play_path is not None and play_path.is_file():
                    winsound.PlaySound(
                        str(play_path),
                        winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                    )
                    return True
            except Exception:
                return False
        return False
