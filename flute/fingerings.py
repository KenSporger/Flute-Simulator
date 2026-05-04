"""
长笛（B 尾，Boehm 系）MIDI 音高 → 按下键位集合。

键名与 `flute.keys.KEY_IDS` 一致。第三八度以上存在多种替代指法，此处采用逻辑较易实现的指法。

音域：B3（MIDI 59，B 尾最低音）— Bb6（MIDI 94）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import FrozenSet, Mapping

FingerKeys = FrozenSet[str]

# Boehm B 尾：B3=59 … Bb6=94（无 B 尾以下的 Bb；高音止于 Bb6）
_TABLE: dict[int, FingerKeys] = {
    # —— 第三八度（低音区，自最低音 B3）——
    59: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_1", "rh_2", "rh_3", "fj_b", "fj_c", "fj_cs"}),  # B3
    60: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_1", "rh_2", "rh_3", "fj_c", "fj_cs"}),  # C4
    61: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_1", "rh_2", "rh_3", "fj_cs"}),  # C#4 / Db4
    62: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_1", "rh_2", "rh_3"}),  # D4
    63: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_1", "rh_2", "rh_3", "fj_ds"}),  # D#4 / Eb4
    64: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_1", "rh_2", "fj_ds"}),  # E4
    65: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_1", "fj_ds"}),  # F4
    66: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_3", "fj_ds"}),  # F#4 / Gb4
    67: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "fj_ds"}),  # G4
    68: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "lh_gs", "fj_ds"}),  # G#4 / Ab4
    69: frozenset({"lh_0", "lh_1", "lh_2", "fj_ds"}),  # A4
    70: frozenset({"lh_0", "lh_1", "rh_1", "fj_ds"}),  # Bb4 / A#4
    71: frozenset({"lh_0", "lh_1", "fj_ds"}),  # B4
    # —— 第四八度 ——
    72: frozenset({"lh_1", "fj_ds"}),  # C5
    73: frozenset({"fj_ds"}),  # C#5 / Db5
    74: frozenset({"lh_0", "lh_2", "lh_3", "rh_1", "rh_2", "rh_3"}),  # D5
    75: frozenset({"lh_0", "lh_2", "lh_3", "rh_1", "rh_2", "rh_3", "fj_ds"}),  # D#5 / Eb5
    76: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_1", "rh_2", "fj_ds"}),  # E5
    77: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_1", "fj_ds"}),  # F5
    78: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "rh_3", "fj_ds"}),  # F#5 / Gb5
    79: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "fj_ds"}),  # G5
    80: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "lh_gs", "fj_ds"}),  # G#5 / Ab5
    81: frozenset({"lh_0", "lh_1", "lh_2", "fj_ds"}),  # A5
    82: frozenset({"lh_0", "lh_1", "rh_1", "fj_ds"}),  # Bb5 / A#5
    83: frozenset({"lh_0", "lh_1", "fj_ds"}),  # B5
    # —— 第五八度（至高音 Bb6）——
    84: frozenset({"lh_1", "fj_ds"}),  # C6
    85: frozenset({"fj_ds"}),  # C#6 / Db6
    86: frozenset({"lh_0", "lh_2", "lh_3", "fj_ds"}),  # D6
    87: frozenset({"lh_0", "lh_1", "lh_2", "lh_3", "lh_gs", "rh_1", "rh_2", "rh_3", "fj_ds"}),  # D#6 / Eb6
    88: frozenset({"lh_0", "lh_1", "lh_2", "rh_1", "rh_2", "fj_ds"}),  # E6
    89: frozenset({"lh_0", "lh_1", "lh_3", "rh_1", "fj_ds"}),  # F6
    90: frozenset({"lh_0", "lh_1", "lh_3", "rh_3", "fj_ds"}),  # F#6 / Gb6
    91: frozenset({"lh_1", "lh_2", "lh_3", "fj_ds"}),  # G6
    92: frozenset({"lh_2", "lh_3", "lh_gs", "fj_ds"}),  # G#6 / Ab6
    93: frozenset({"lh_0", "lh_2", "rh_1", "fj_ds"}),  # A6
    94: frozenset({"lh_0", "rh_1", "trill_1", "fj_ds"}),  # Bb6 / A#6
}

_RANGE_MIN = min(_TABLE)
_RANGE_MAX = max(_TABLE)

# 范围外：占位（非教材）
_FALLBACK_CYCLE: tuple[FingerKeys, ...] = (
    frozenset({"lh_1", "rh_1"}),
    frozenset({"lh_2", "rh_2"}),
    frozenset({"lh_3", "rh_3"}),
    frozenset({"lh_1", "lh_2", "rh_1"}),
    frozenset({"trill_1"}),
    frozenset({"trill_2"}),
    frozenset({"fj_gizmo"}),
)


def _load_override(path: Path) -> dict[int, FingerKeys] | None:
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    out: dict[int, FingerKeys] = {}
    for k, v in data.items():
        note = int(k)
        keys = frozenset(str(x) for x in v)
        out[note] = keys
    return out


def fingering_for_note(
    note: int,
    *,
    override_path: Path | None = None,
) -> FingerKeys:
    if not (0 <= note <= 127):
        return frozenset()
    override = _load_override(override_path) if override_path else None
    if override and note in override:
        return override[note]
    if _RANGE_MIN <= note <= _RANGE_MAX:
        return _TABLE[note]
    return _FALLBACK_CYCLE[note % len(_FALLBACK_CYCLE)]


def fingerings_for_notes(
    notes: Mapping[int, int],
    *,
    override_path: Path | None = None,
) -> FingerKeys:
    """多个同时按下音（力度>0）时，合并指法键集合。"""
    keys: set[str] = set()
    for n, vel in notes.items():
        if vel <= 0:
            continue
        keys |= fingering_for_note(n, override_path=override_path)
    return frozenset(keys)
