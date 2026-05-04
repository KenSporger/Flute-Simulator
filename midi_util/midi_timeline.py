"""将 mido.MidiFile 合并为按时间排序的消息流，并换算为秒。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, List, Tuple

import mido


@dataclass(frozen=True)
class TimedMessage:
    time_sec: float
    track_index: int
    message: mido.Message | mido.MetaMessage


def merge_tracks_absolute_ticks(mid: mido.MidiFile) -> List[Tuple[int, int, mido.Message | mido.MetaMessage]]:
    """返回 (abs_tick, track_index, msg)，按 abs_tick 稳定排序。"""
    items: list[tuple[int, int, int, mido.Message | mido.MetaMessage]] = []
    for ti, track in enumerate(mid.tracks):
        t = 0
        for mi, msg in enumerate(track):
            t += msg.time
            items.append((t, ti, mi, msg))
    items.sort(key=lambda x: (x[0], x[1], x[2]))
    return [(t, ti, m) for t, ti, _, m in items]


def ticks_to_seconds(mid: mido.MidiFile) -> list[TimedMessage]:
    tpb = mid.ticks_per_beat
    tempo = 500_000  # 默认 120 BPM
    prev_tick = 0
    sec = 0.0
    out: list[TimedMessage] = []
    for abs_tick, ti, msg in merge_tracks_absolute_ticks(mid):
        dt = abs_tick - prev_tick
        if dt:
            sec += mido.tick2second(dt, tpb, tempo)
        prev_tick = abs_tick
        if msg.is_meta and msg.type == "set_tempo":
            tempo = int(msg.tempo)
        out.append(TimedMessage(sec, ti, msg))
    return out


def iter_playback_note_events(mid: mido.MidiFile) -> Iterator[TimedMessage]:
    """只产出 note_on / note_off（含 velocity=0 的 note_on）。"""
    for tm in ticks_to_seconds(mid):
        m = tm.message
        if m.is_meta:
            continue
        if m.type not in ("note_on", "note_off"):
            continue
        yield tm
