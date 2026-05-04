"""
Drive FluidSynth from a live MIDI note map (same timeline as play_flute).

Requires: system libfluidsynth, PyPI `pyfluidsynth` and `sounddevice`.
Do not call Synth.start(); pull audio with get_samples() from the PortAudio callback.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np


def _prime_homebrew_fluidsynth() -> None:
    """Help pyfluidsynth find libfluidsynth.dylib when ctypes.util.find_library fails (common on macOS)."""
    if sys.platform != "darwin":
        return
    if os.environ.get("HOMEBREW_PREFIX"):
        return
    for prefix in ("/opt/homebrew", "/usr/local"):
        lib = os.path.join(prefix, "lib", "libfluidsynth.dylib")
        if os.path.isfile(lib):
            os.environ["HOMEBREW_PREFIX"] = prefix
            return
    try:
        proc = subprocess.run(
            ["brew", "--prefix", "fluid-synth"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0:
            opt = proc.stdout.strip()
            lib = os.path.join(opt, "lib", "libfluidsynth.dylib")
            if os.path.isfile(lib):
                os.environ["HOMEBREW_PREFIX"] = opt
    except (OSError, subprocess.SubprocessError):
        pass


_prime_homebrew_fluidsynth()

_missing: str | None = None
try:
    import fluidsynth
except ImportError as e:
    fluidsynth = None  # type: ignore[assignment]
    _missing = f"pyfluidsynth: {e}"
try:
    import numpy as np
except ImportError as e:
    np = None  # type: ignore[assignment]
    _missing = (_missing or "") + f"; numpy: {e}"
try:
    import sounddevice as sd
except ImportError as e:
    sd = None  # type: ignore[assignment]
    _missing = (_missing or "") + f"; sounddevice: {e}"


def audio_backend_import_error() -> str | None:
    if fluidsynth is None or np is None or sd is None:
        return _missing or "unknown import error"
    return None


class FluidScoreAudio:
    """GM program on one MIDI channel; polyphonic noteon; samples via sounddevice."""

    def __init__(
        self,
        soundfont: Path,
        *,
        midi_channel: int = 0,
        bank: int = 0,
        program: int = 73,
        gain: float = 0.35,
        samplerate: int = 44100,
        blocksize: int = 1024,
    ) -> None:
        err = audio_backend_import_error()
        if err:
            raise ImportError(err)

        self._samplerate = int(samplerate)
        self._blocksize = int(blocksize)
        self._chan = int(midi_channel) % 16
        self._bank = int(bank)
        self._program = int(program)
        self._lock = threading.Lock()
        self._synth = fluidsynth.Synth(gain=float(gain), samplerate=float(samplerate))
        sfid = self._synth.sfload(str(soundfont))
        if sfid < 0:
            self._synth.delete()
            raise RuntimeError(f"FluidSynth 无法加载 SoundFont：{soundfont}")
        self._sfid = sfid
        req_bank, req_prog = self._bank, self._program
        if self._synth.program_select(self._chan, sfid, req_bank, req_prog) != 0:
            if req_bank == 0 and req_prog == 73:
                if self._synth.program_select(self._chan, sfid, 0, 0) == 0:
                    self._bank = 0
                    self._program = 0
                    print(
                        "SoundFont 无 bank=0、program=73 预设，已回退为 program=0。",
                        file=sys.stderr,
                    )
                else:
                    self._synth.delete()
                    raise RuntimeError(
                        "FluidSynth 无法选择音色：bank=0 program=73，且回退 program=0 亦失败。"
                    )
            else:
                self._synth.delete()
                raise RuntimeError(
                    f"FluidSynth 无法选择音色：bank={req_bank} program={req_prog}"
                )
        self._last_active: dict[int, int] = {}
        self._stream: sd.OutputStream | None = None
        self._running = False
        self._closed = False

    def _apply_diff(self, active: dict[int, int]) -> None:
        prev = self._last_active
        for note in prev:
            if note not in active:
                self._synth.noteoff(self._chan, int(note))
        for note, vel in active.items():
            if vel <= 0:
                self._synth.noteoff(self._chan, int(note))
            elif note not in prev:
                self._synth.noteon(self._chan, int(note), min(127, int(vel)))
            elif prev.get(note, 0) != vel:
                self._synth.noteoff(self._chan, int(note))
                self._synth.noteon(self._chan, int(note), min(127, int(vel)))
        self._last_active = dict(active)

    def sync_notes(self, active: dict[int, int]) -> None:
        if self._closed:
            return
        with self._lock:
            self._apply_diff(active)

    def _callback(self, outdata: "np.ndarray", frames: int, _time, status) -> None:
        if self._closed:
            outdata.fill(0)
            return
        if status:
            pass
        with self._lock:
            raw = self._synth.get_samples(frames)
        inter = np.asarray(raw, dtype=np.int16).reshape(frames, 2)
        outdata[:] = inter

    def start(self) -> None:
        if self._running or self._closed:
            return
        self._running = True
        self._stream = sd.OutputStream(
            samplerate=self._samplerate,
            channels=2,
            dtype="int16",
            blocksize=self._blocksize,
            callback=self._callback,
        )
        self._stream.start()

    def stop(self) -> None:
        self._running = False
        if self._stream is not None:
            try:
                self._stream.stop()
            finally:
                self._stream.close()
            self._stream = None
        with self._lock:
            if not self._closed:
                self._synth.system_reset()
                self._synth.delete()
                self._closed = True
        self._last_active = {}
