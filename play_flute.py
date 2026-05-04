#!/usr/bin/env python3
"""
Flute Simulator — 读取 MIDI，按时间轴更新「按下」的键位集合，在标定图上叠加半透明高亮（圆或多边形）。

使用 Pygame 显示（不依赖 Tk）。默认使用仓库内 `resources/soundfont/default.sf2`（FluidSynth + SoundFont）；可用 `--no-soundfont` 静音。

用法（请在仓库根目录执行，以便正确找到 resources/）：
  python3 play_flute.py
  python3 play_flute.py --midi path/to/your.mid
  python3 play_flute.py --speed 1.2
  python3 play_flute.py --soundfont path/to/other.sf2
  python3 play_flute.py --no-soundfont
"""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING
import json
import sys
import time
from pathlib import Path

import mido
from PIL import Image, ImageDraw

from calibration.flute_calibration_io import KeyCircle, KeyPolygon, default_calibration_path, load_regions
from display.pygame_compat import (
    compute_image_scale,
    display_viewport_max,
    load_sys_font,
    pil_to_surface,
    pygame,
    require_pygame,
)
from flute.fingerings import fingerings_for_notes
from midi_util.midi_print_msg import midi_note_to_name
from midi_util.midi_timeline import ticks_to_seconds

if TYPE_CHECKING:
    from audio.fluid_score_audio import FluidScoreAudio

REPO = Path(__file__).resolve().parent
DEFAULT_SOUNDFONT = REPO / "resources" / "soundfont" / "default.sf2"
APP_TITLE = "Flute Simulator"
STATUS_H = 80
BG_TOP = (17, 17, 20)
BG_STATUS = (12, 12, 16)


def active_notes_after_event(active: dict[int, int], m: mido.Message) -> dict[int, int]:
    out = dict(active)
    if m.type == "note_on":
        if m.velocity > 0:
            out[m.note] = m.velocity
        else:
            out.pop(m.note, None)
    elif m.type == "note_off":
        out.pop(m.note, None)
    return out


def json_image_field(calibration_path: Path) -> str:
    obj = json.loads(calibration_path.read_text(encoding="utf-8"))
    return str(obj.get("image") or "resources/model/default.png")


class FluteMidiVisualizer:
    def __init__(
        self,
        midi_path: Path,
        calibration_path: Path,
        *,
        speed: float = 1.0,
        max_display: tuple[int, int] | None = None,
        fingerings_override: Path | None = None,
        soundfont: Path | None = None,
        midi_program: int = 73,
        synth_gain: float = 0.35,
    ) -> None:
        require_pygame()
        self.midi_path = midi_path
        self.speed = max(0.05, float(speed))
        self.fingerings_override = fingerings_override
        self._audio: FluidScoreAudio | None = None
        if soundfont is not None:
            from audio.fluid_score_audio import FluidScoreAudio

            self._audio = FluidScoreAudio(
                soundfont,
                program=int(midi_program),
                gain=float(synth_gain),
            )
        self.mid = mido.MidiFile(str(midi_path))
        self.regions = load_regions(calibration_path)

        img_field = json_image_field(calibration_path)
        img_path = Path(img_field) if Path(img_field).is_absolute() else REPO / img_field
        self.pil_orig = Image.open(img_path).convert("RGBA")
        self.ow, self.oh = self.pil_orig.size

        self.schedule: list[tuple[float, dict[int, int]]] = [(0.0, {})]
        active: dict[int, int] = {}
        for tm in ticks_to_seconds(self.mid):
            m = tm.message
            if m.is_meta:
                continue
            if m.type not in ("note_on", "note_off"):
                continue
            active = active_notes_after_event(active, m)
            self.schedule.append((tm.time_sec, dict(active)))
        self.idx = 0
        self.t0_perf: float | None = None

        self.max_w, self.max_h = (
            max_display if max_display is not None else display_viewport_max()
        )
        self.scale, self.dw, self.dh = compute_image_scale(
            self.ow, self.oh, self.max_w, self.max_h
        )

        pygame.display.set_caption(f"{APP_TITLE} — {midi_path.name}")
        self.screen = pygame.display.set_mode((self.dw, self.dh + STATUS_H))
        self.clock = pygame.time.Clock()
        self.font = load_sys_font(17)

    def _overlay_pil(self, keys: frozenset[str]) -> Image.Image:
        overlay = Image.new("RGBA", (self.ow, self.oh), (0, 0, 0, 0))
        dr = ImageDraw.Draw(overlay, "RGBA")
        for kid in keys:
            reg = self.regions.get(kid)
            if reg is None:
                continue
            if isinstance(reg, KeyCircle):
                cx, cy, r = reg.cx, reg.cy, reg.r
                dr.ellipse(
                    (cx - r, cy - r, cx + r, cy + r),
                    fill=(255, 60, 60, 130),
                    outline=(255, 220, 220, 220),
                    width=4,
                )
            elif isinstance(reg, KeyPolygon):
                flat = list(reg.points)
                if len(flat) >= 3:
                    dr.polygon(
                        flat,
                        fill=(255, 60, 60, 130),
                        outline=(255, 220, 220, 220),
                        width=4,
                    )
        return Image.alpha_composite(self.pil_orig, overlay)

    def _draw(self, status: str) -> None:
        keys = getattr(self, "_last_keys", frozenset())
        comp = self._overlay_pil(keys).resize((self.dw, self.dh), Image.Resampling.LANCZOS)
        surf = pil_to_surface(comp)
        self.screen.fill(BG_TOP)
        self.screen.blit(surf, (0, 0))
        bar = pygame.Rect(0, self.dh, self.dw, STATUS_H)
        pygame.draw.rect(self.screen, BG_STATUS, bar)
        self.screen.blit(self.font.render(status, True, (230, 230, 230)), (10, self.dh + 12))

    def run(self) -> None:
        if self._audio is not None:
            self._audio.start()
        running = True
        try:
            while running:
                for ev in pygame.event.get():
                    if ev.type == pygame.QUIT:
                        running = False
                    elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_q:
                        running = False

                if self.t0_perf is None:
                    self.t0_perf = time.perf_counter()

                wall = (time.perf_counter() - self.t0_perf) * self.speed

                active: dict[int, int] = {}
                if len(self.schedule) <= 1:
                    self._last_keys = frozenset()
                    self._draw("MIDI 中没有 note_on/note_off。按 Q 或关闭窗口退出。")
                else:
                    while self.idx + 1 < len(self.schedule) and self.schedule[self.idx + 1][0] <= wall:
                        self.idx += 1
                    _, active = self.schedule[self.idx]
                    keys = fingerings_for_notes(active, override_path=self.fingerings_override)
                    self._last_keys = keys
                    names = [
                        midi_note_to_name(n, prefer_flats=True)
                        for n, v in sorted(active.items())
                        if v > 0
                    ]
                    end_t = self.schedule[-1][0]
                    tail = ""
                    if wall > end_t + 2.0 and self.idx >= len(self.schedule) - 1:
                        tail = "   [已结束]"
                    audio_tag = "  [SF2]" if self._audio is not None else ""
                    status = f"音: {', '.join(names) or '—'}  Q 退出{tail}{audio_tag}"
                    self._draw(status)

                if self._audio is not None:
                    self._audio.sync_notes(active if len(self.schedule) > 1 else {})

                pygame.display.flip()
                self.clock.tick(60)
        finally:
            if self._audio is not None:
                self._audio.stop()
            pygame.quit()


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Flute Simulator：在标定图上按 MIDI 时间轴显示按键高亮（Pygame）；默认使用 resources/soundfont/default.sf2 发声"
    )
    ap.add_argument("--midi", type=Path, default=REPO / "resources" / "score" / "chromatic scale test.mid")
    ap.add_argument("--calibration", type=Path, default=default_calibration_path(REPO))
    ap.add_argument("--speed", type=float, default=1.0, help="相对 MIDI 时间的播放倍速")
    ap.add_argument("--width", type=int, default=None, metavar="W", help="画布最大宽度（默认按屏幕）")
    ap.add_argument("--height", type=int, default=None, metavar="H", help="画布最大高度（默认按屏幕）")
    ap.add_argument(
        "--fingerings",
        type=Path,
        default=None,
        help='可选 JSON 覆盖指法：{"75":["lh_1","lh_2",...], ...}',
    )
    ap.add_argument(
        "--soundfont",
        type=Path,
        default=None,
        metavar="PATH",
        help=f"SoundFont（.sf2）；默认：{DEFAULT_SOUNDFONT.relative_to(REPO)}（与画面同步；需 FluidSynth、pyfluidsynth、sounddevice）",
    )
    ap.add_argument(
        "--no-soundfont",
        action="store_true",
        help="不加载 SoundFont，静音运行",
    )
    ap.add_argument(
        "--midi-program",
        type=int,
        default=73,
        metavar="N",
        help="SoundFont 乐器号（GM 长笛默认为 73）",
    )
    ap.add_argument(
        "--synth-gain",
        type=float,
        default=0.35,
        metavar="G",
        help="FluidSynth synth.gain（约 0.2–0.5，越大越响）",
    )
    args = ap.parse_args()

    if not args.midi.is_file():
        print(f"找不到 MIDI：{args.midi}", file=sys.stderr)
        return 1
    if not args.calibration.is_file():
        print(f"找不到标定文件：{args.calibration}", file=sys.stderr)
        return 1
    if args.fingerings is not None and not args.fingerings.is_file():
        print(f"找不到指法覆盖文件：{args.fingerings}", file=sys.stderr)
        return 1

    soundfont_path: Path | None = None
    if not args.no_soundfont:
        candidate = args.soundfont if args.soundfont is not None else DEFAULT_SOUNDFONT
        if not candidate.is_file():
            if args.soundfont is not None:
                print(f"找不到 SoundFont：{candidate}", file=sys.stderr)
                return 1
            print(
                f"未找到默认 SoundFont：{candidate}\n"
                "  将静音运行。放入该文件或使用 --soundfont PATH；若不需要音频请加 --no-soundfont。",
                file=sys.stderr,
            )
        else:
            soundfont_path = candidate

    if soundfont_path is not None:
        from audio.fluid_score_audio import audio_backend_import_error

        dep_err = audio_backend_import_error()
        if dep_err:
            native_hint = ""
            if "Couldn't find the FluidSynth library" in dep_err:
                native_hint = (
                    "\n说明：`pip install pyfluidsynth` 只装 Python 绑定；还需要本机 **FluidSynth 动态库**（与 pip 无关）。\n"
                    "  macOS：brew install fluid-synth\n"
                    "  安装后若仍失败，可手动指定：export HOMEBREW_PREFIX=/opt/homebrew（Apple Silicon）或 /usr/local（Intel）\n"
                )
            print(
                "已启用 SoundFont，但音频依赖未就绪：\n"
                f"  {dep_err}\n"
                f"{native_hint}"
                "若缺少 Python 包：python3 -m pip install pyfluidsynth sounddevice\n"
                "若暂时不需要发声：python3 play_flute.py --no-soundfont",
                file=sys.stderr,
            )
            return 1

    max_disp: tuple[int, int] | None = None
    if args.width is not None or args.height is not None:
        dw, dh = display_viewport_max()
        max_disp = (
            int(args.width) if args.width is not None else dw,
            int(args.height) if args.height is not None else dh,
        )

    FluteMidiVisualizer(
        args.midi,
        args.calibration,
        speed=args.speed,
        max_display=max_disp,
        fingerings_override=args.fingerings,
        soundfont=soundfont_path,
        midi_program=args.midi_program,
        synth_gain=args.synth_gain,
    ).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
