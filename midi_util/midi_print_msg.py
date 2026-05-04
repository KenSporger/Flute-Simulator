#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

from mido import MidiFile

REPO = Path(__file__).resolve().parent.parent


def midi_note_to_name(n, prefer_flats=False):
    sharps = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
    flats  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']
    names = flats if prefer_flats else sharps
    octave = n // 12 - 1
    return f"{names[n % 12]}{octave}"


def main() -> int:
    ap = argparse.ArgumentParser(description="打印 MIDI 轨道与消息")
    ap.add_argument("--midi", type=Path, default=REPO / "resources" / "midi" / "chromatic scale test.mid")
    args = ap.parse_args()

    if not args.midi.is_file():
        print(f"找不到 MIDI：{args.midi}", file=sys.stderr)
        return 1

    mid = MidiFile(str(args.midi))
    print(f"MIDI 文件的 division/PPQN = {mid.ticks_per_beat}")
    for i, track in enumerate(mid.tracks):
        print('Track {}: {}'.format(i, track.name))
        for msg in track:
            if msg.type in ('note_on', 'note_off'):
                name = midi_note_to_name(msg.note, prefer_flats=True)
                print(
                    f"{msg.type} channel={msg.channel} note={name} "
                    f"velocity={msg.velocity} time={msg.time}"
                )
            else:
                print(msg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
