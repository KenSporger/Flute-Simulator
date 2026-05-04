#!/usr/bin/env python3
"""
Flute Simulator — 长笛 2D 图交互标定：默认保存到 resources/model/flute_calibration.json。

• 圆形：两次左键（圆心 → 圆周）
• 磁性轮廓（Live Wire）：依次左键放置锚点，路径沿图像边缘吸附；Shift+点击先吸附局部最强边缘
  Enter 闭合；空格保存多边形。类似 PS 磁性套索。

滚轮缩放、中键平移、0 复位；[ ] 调节边缘吸附强度。

Tab：圆形 / 磁性   ←/→：换键   右键：撤销上一锚点或取消闭合
s：保存   Esc / Q：退出（未保存连按两次）

命令行（仓库根目录）：python3 calibrate_flute.py
  可选 --width / --height 加大画布；--image / --out 指定图片与输出 JSON。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

from calibration.flute_calibration_io import default_calibration_path, save_calibration
from flute.keys import CALIBRATION_ORDER, KEY_LABEL
from calibration.livewire import (
    closed_ring_from_open_polyline,
    gradient_magnitude_rgb,
    livewire_path,
    simplify_polygon_cv,
    smooth_closed_polygon_light,
    snap_to_edge_max,
)
from display.pygame_compat import (
    compute_image_scale,
    display_viewport_max,
    load_sys_font,
    pil_to_surface,
    pygame,
    require_pygame,
)

try:
    from PIL import Image, ImageDraw
except ImportError as e:
    print("需要 Pillow：python3 -m pip install Pillow --break-system-packages", file=sys.stderr)
    raise SystemExit(1) from e


REPO = Path(__file__).resolve().parent
DEFAULT_IMAGE = REPO / "resources" / "model" / "default.png"
DEFAULT_OUT = default_calibration_path(REPO)

STATUS_H = 132
BG_TOP = (34, 34, 38)
BG_STATUS = (20, 20, 24)


def _is_quit_key(ev: pygame.event.Event) -> bool:
    if ev.type != pygame.KEYDOWN:
        return False
    if ev.key in (pygame.K_ESCAPE, pygame.K_q):
        return True
    u = getattr(ev, "unicode", "") or ""
    return len(u) == 1 and u.lower() == "q"


class CalibratorApp:
    def __init__(
        self,
        image_path: Path,
        out_path: Path,
        *,
        max_viewport: tuple[int, int] | None = None,
    ) -> None:
        require_pygame()
        self.image_path = image_path.resolve()
        self.out_path = out_path.resolve()
        self.pil_orig = Image.open(self.image_path).convert("RGBA")
        self.ow, self.oh = self.pil_orig.size

        rgb = np.asarray(self.pil_orig.convert("RGB"), dtype=np.uint8)
        self._mag_cache: np.ndarray = gradient_magnitude_rgb(rgb)

        self.keys_order = [k for k, _ in CALIBRATION_ORDER]
        self.key_index = 0
        self.data: dict[str, dict] = {}
        self.mode: str = "circle"
        self._pending_center: tuple[float, float] | None = None

        self._scissors_anchors: list[tuple[float, float]] = []
        self._scissors_polyline: list[tuple[float, float]] = []
        self._scissors_final_pts: list[tuple[float, float]] | None = None
        self._livewire_edge_pull = 1.0
        self._scissors_hover_img: tuple[float, float] | None = None
        self._scissors_hover_path: list[tuple[float, float]] | None = None
        self._last_hover_compute = 0.0

        self.view_zoom = 1.0
        self.view_cx = self.ow / 2.0
        self.view_cy = self.oh / 2.0
        self._panning = False
        self._pan_last: tuple[int, int] | None = None

        self._dirty = False
        self._quit_armed = False
        self._toast_until = 0.0
        self._toast_msg = ""

        self.max_w, self.max_h = (
            max_viewport if max_viewport is not None else display_viewport_max()
        )
        self._recompute_display_size()

        pygame.display.set_caption("Flute Simulator — 标定")
        self.screen = pygame.display.set_mode((self.dw, self.dh + STATUS_H))
        self.clock = pygame.time.Clock()
        self.font = load_sys_font(18)
        self.font_small = load_sys_font(15)
        self.font_corner_lg = load_sys_font(30)
        self.font_corner_sm = load_sys_font(16)

        self._load_initial_file()

    def _recompute_display_size(self) -> None:
        self.scale, self.dw, self.dh = compute_image_scale(
            self.ow, self.oh, self.max_w, self.max_h
        )

    def _crop_size_for_zoom(self) -> tuple[float, float]:
        aspect = self.dw / max(1e-6, self.dh)
        z = max(1.0, min(self.view_zoom, 64.0))
        crop_w = self.ow / z
        crop_h = crop_w / aspect
        if crop_h > self.oh:
            crop_h = float(self.oh)
            crop_w = crop_h * aspect
        if crop_w > self.ow:
            crop_w = float(self.ow)
            crop_h = crop_w / aspect
        return crop_w, crop_h

    def _view_crop_rect(self) -> tuple[float, float, float, float]:
        crop_w, crop_h = self._crop_size_for_zoom()
        left = self.view_cx - crop_w / 2.0
        top = self.view_cy - crop_h / 2.0
        left = max(0.0, min(left, self.ow - crop_w))
        top = max(0.0, min(top, self.oh - crop_h))
        return left, top, crop_w, crop_h

    def _clamp_view_center(self) -> None:
        cw, ch = self._crop_size_for_zoom()
        self.view_cx = max(cw / 2.0, min(self.ow - cw / 2.0, self.view_cx))
        self.view_cy = max(ch / 2.0, min(self.oh - ch / 2.0, self.view_cy))

    def _img_to_orig(self, sx: float, sy: float) -> tuple[float, float]:
        left, top, cw, ch = self._view_crop_rect()
        ox = left + (sx / max(1, self.dw)) * cw
        oy = top + (sy / max(1, self.dh)) * ch
        return ox, oy

    def _zoom_at_screen(self, sx: float, sy: float, zoom_in: bool) -> None:
        ox, oy = self._img_to_orig(sx, sy)
        if zoom_in:
            self.view_zoom = min(64.0, self.view_zoom * 1.12)
        else:
            self.view_zoom = max(1.0, self.view_zoom / 1.12)
        cw, ch = self._crop_size_for_zoom()
        self.view_cx = ox + cw / 2.0 - (sx / max(1, self.dw)) * cw
        self.view_cy = oy + ch / 2.0 - (sy / max(1, self.dh)) * ch
        self._clamp_view_center()

    def _pan_screen(self, dx: int, dy: int) -> None:
        cw, ch = self._crop_size_for_zoom()
        self.view_cx -= (dx / max(1, self.dw)) * cw
        self.view_cy -= (dy / max(1, self.dh)) * ch
        self._clamp_view_center()

    def _reset_view(self) -> None:
        self.view_zoom = 1.0
        self.view_cx = self.ow / 2.0
        self.view_cy = self.oh / 2.0
        self._clamp_view_center()

    def _zoom_center_keyboard(self, zoom_in: bool) -> None:
        sx, sy = self.dw / 2.0, self.dh / 2.0
        self._zoom_at_screen(sx, sy, zoom_in)

    def _current_key(self) -> str:
        return self.keys_order[self.key_index]

    def _toast(self, msg: str, sec: float = 2.5) -> None:
        self._toast_msg = msg
        self._toast_until = time.monotonic() + sec

    def _clear_scissors(self) -> None:
        self._scissors_anchors.clear()
        self._scissors_polyline.clear()
        self._scissors_final_pts = None
        self._scissors_hover_img = None
        self._scissors_hover_path = None

    def _clear_pending(self) -> None:
        self._pending_center = None
        self._clear_scissors()

    def _rebuild_scissors_polyline(self) -> None:
        mag = self._mag_cache
        pull = self._livewire_edge_pull
        if len(self._scissors_anchors) == 0:
            self._scissors_polyline = []
            return
        if len(self._scissors_anchors) == 1:
            self._scissors_polyline = [self._scissors_anchors[0]]
            return
        pts: list[tuple[float, float]] = [self._scissors_anchors[0]]
        for i in range(1, len(self._scissors_anchors)):
            seg = livewire_path(
                mag,
                self._scissors_anchors[i - 1],
                self._scissors_anchors[i],
                edge_pull=pull,
            )
            if seg:
                pts.extend(seg[1:])
        self._scissors_polyline = pts

    def _maybe_update_hover_path(self) -> None:
        if self.mode != "scissors":
            self._scissors_hover_path = None
            return
        if self._scissors_hover_img is None or len(self._scissors_anchors) < 1:
            self._scissors_hover_path = None
            return
        now = time.monotonic()
        if now - self._last_hover_compute < 0.072:
            return
        self._last_hover_compute = now
        hx, hy = self._scissors_hover_img
        ax, ay = self._scissors_anchors[-1]
        self._scissors_hover_path = livewire_path(
            self._mag_cache,
            (ax, ay),
            (hx, hy),
            edge_pull=self._livewire_edge_pull,
        )

    def _scissors_close(self) -> None:
        if len(self._scissors_anchors) < 3:
            self._toast("磁性轮廓至少需要 3 个锚点", 2.0)
            return
        self._rebuild_scissors_polyline()
        ring = closed_ring_from_open_polyline(
            self._scissors_polyline,
            mag=self._mag_cache,
            edge_pull=self._livewire_edge_pull,
        )
        simp = simplify_polygon_cv(ring, epsilon_ratio=0.0028)
        if len(simp) < 3:
            simp = simplify_polygon_cv(ring, epsilon_ratio=0.0012)
        if len(simp) < 3:
            self._toast("闭合失败，请多点几个锚点", 2.5)
            return
        self._scissors_final_pts = smooth_closed_polygon_light(simp, blend=0.40, window=5)
        self._scissors_hover_path = None
        self._toast("已闭合，按空格保存该键", 2.5)

    def _compose_preview_pil(self) -> Image.Image:
        base = self.pil_orig.copy()
        draw = ImageDraw.Draw(base, "RGBA")
        kid_cur = self._current_key()
        for k, spec in self.data.items():
            sh = spec.get("shape", "circle")
            fill = (0, 200, 120, 90) if k != kid_cur else (255, 180, 0, 110)
            outline = (255, 255, 255, 160)
            if sh == "circle":
                cx, cy, r = float(spec["cx"]), float(spec["cy"]), float(spec["r"])
                draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill, outline=outline, width=3)
            elif sh == "polygon":
                pts = spec.get("points") or []
                flat = [(float(p[0]), float(p[1])) for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2]
                if len(flat) >= 3:
                    draw.polygon(flat, fill=fill, outline=outline, width=3)

        if self._pending_center:
            cx, cy = self._pending_center
            pr = 8
            draw.ellipse((cx - pr, cy - pr, cx + pr, cy + pr), fill=(255, 50, 50, 220))

        if self.mode == "scissors":
            fin = self._scissors_final_pts
            if fin and len(fin) >= 3:
                fp = [(float(x), float(y)) for x, y in fin]
                draw.polygon(fp, fill=(100, 220, 160, 95), outline=(220, 255, 240, 220), width=3)
            elif self._scissors_polyline and len(self._scissors_polyline) >= 2:
                lp = [(float(x), float(y)) for x, y in self._scissors_polyline]
                draw.line(lp, fill=(255, 230, 80, 230), width=3)
                hp = self._scissors_hover_path
                if hp and len(hp) >= 2:
                    hl = [(float(x), float(y)) for x, y in hp]
                    draw.line(hl, fill=(120, 200, 255, 200), width=2)
            for ax, ay in self._scissors_anchors:
                r = 5
                draw.ellipse((ax - r, ay - r, ax + r, ay + r), fill=(255, 255, 255, 230), outline=(40, 40, 60, 255), width=2)

        return base

    def _blit_zoomed_image(self) -> None:
        comp = self._compose_preview_pil()
        left, top, cw, ch = self._view_crop_rect()
        box = (
            int(left),
            int(top),
            min(self.ow, int(round(left + cw))),
            min(self.oh, int(round(top + ch))),
        )
        cropped = comp.crop(box)
        disp = cropped.resize((self.dw, self.dh), Image.Resampling.LANCZOS)
        self.screen.blit(pil_to_surface(disp), (0, 0))

    def _draw_frame(self) -> None:
        self._maybe_update_hover_path()

        self.screen.fill(BG_TOP)
        self._blit_zoomed_image()
        self._draw_corner_current_key()

        kid = self._current_key()
        label = KEY_LABEL.get(kid, kid)
        pull_s = f"{self._livewire_edge_pull:.2f}"
        mode_zh = "圆形" if self.mode == "circle" else f"磁性轮廓 吸附×{pull_s}"
        line1 = (
            f"键 {self.key_index + 1}/{len(self.keys_order)}：{kid} — {label}  "
            f"{mode_zh}  缩放×{self.view_zoom:.2f}  图{self.ow}×{self.oh}"
        )
        if self.mode == "circle":
            if self._pending_center is None:
                line2 = "左键圆心→圆周；右键撤销。Tab 磁性  ←/→ 滚轮 中键平移 0复位  s保存  Esc/Q退出"
            else:
                cx, cy = self._pending_center
                line2 = f"圆心 ({cx:.1f},{cy:.1f})；再左键定半径"
        else:
            line2 = (
                "左键加锚点（自动沿边缘吸附）；Shift+点击加强吸附；右键撤销锚点；Enter 闭合；空格保存。"
                " [ ] 吸附强度。"
            )

        bar = pygame.Rect(0, self.dh, self.dw, STATUS_H)
        pygame.draw.rect(self.screen, BG_STATUS, bar)
        y = self.dh + 8
        for txt, font in ((line1, self.font), (line2, self.font_small)):
            self.screen.blit(font.render(txt, True, (230, 230, 230)), (10, y))
            y += 28

        if time.monotonic() < self._toast_until and self._toast_msg:
            self.screen.blit(self.font_small.render(self._toast_msg, True, (255, 220, 120)), (10, y))

    def _draw_corner_current_key(self) -> None:
        kid = self._current_key()
        label = KEY_LABEL.get(kid, kid)
        pad = 14
        gap = 5

        surf_lg = self.font_corner_lg.render(label, True, (255, 252, 245))
        surf_sm = self.font_corner_sm.render(kid, True, (170, 195, 230))

        tw = max(surf_lg.get_width(), surf_sm.get_width()) + 22
        th = surf_lg.get_height() + surf_sm.get_height() + gap + 18
        x0 = pad
        y0 = max(0, self.dh - th - pad)

        panel = pygame.Surface((tw, th), pygame.SRCALPHA)
        panel.fill((16, 18, 26, 236))
        pygame.draw.rect(panel, (100, 155, 235, 255), pygame.Rect(0, 0, tw, th), width=2)

        lx = (tw - surf_lg.get_width()) // 2
        sx = (tw - surf_sm.get_width()) // 2
        panel.blit(surf_lg, (lx, 9))
        panel.blit(surf_sm, (sx, 9 + surf_lg.get_height() + gap))

        self.screen.blit(panel, (x0, y0))

    def _on_left_click(self, x: float, y: float, *, shift: bool) -> None:
        if x < 0 or y < 0 or x >= self.dw or y >= self.dh:
            return
        ox, oy = self._img_to_orig(x, y)
        ox = max(0.0, min(self.ow - 1.0, ox))
        oy = max(0.0, min(self.oh - 1.0, oy))
        kid = self._current_key()

        if self.mode == "scissors":
            self._scissors_final_pts = None
            if shift:
                ox, oy = snap_to_edge_max(self._mag_cache, ox, oy, radius=32)
            self._scissors_anchors.append((ox, oy))
            self._rebuild_scissors_polyline()
            self._dirty = True
            self._quit_armed = False
            self._toast(f"锚点 {len(self._scissors_anchors)}", 0.9)
            return

        if self._pending_center is None:
            self._pending_center = (ox, oy)
            self._dirty = True
            self._quit_armed = False
        else:
            cx, cy = self._pending_center
            r = ((ox - cx) ** 2 + (oy - cy) ** 2) ** 0.5
            if r < 2:
                self._toast("半径过小，请点在离圆心更远的位置")
                return
            self.data[kid] = {"shape": "circle", "cx": cx, "cy": cy, "r": r}
            self._clear_pending()
            self._dirty = True
            self._quit_armed = False
            self._advance_key_only(1)

    def _on_right_click(self) -> None:
        if self.mode == "scissors":
            if self._scissors_final_pts:
                self._scissors_final_pts = None
                self._toast("已取消闭合状态", 1.5)
                return
            if self._scissors_anchors:
                self._scissors_anchors.pop()
                self._rebuild_scissors_polyline()
                self._dirty = True
            else:
                self._toast("没有可撤销的锚点", 1.2)
            self._quit_armed = False
            return
        if self._pending_center is not None:
            self._pending_center = None
        else:
            kid = self._current_key()
            if kid in self.data:
                del self.data[kid]
                self._dirty = True
        self._quit_armed = False

    def _advance_key_only(self, delta: int) -> None:
        self.key_index = (self.key_index + delta) % len(self.keys_order)

    def _advance(self, delta: int) -> None:
        self._advance_key_only(delta)
        self._clear_pending()

    def _load_from_disk(self, path: Path) -> bool:
        if not path.is_file():
            return False
        obj = json.loads(path.read_text(encoding="utf-8"))
        keys = obj.get("keys") or {}
        self.data = {str(k): v for k, v in keys.items() if isinstance(v, dict)}
        self._clear_pending()
        self._dirty = False
        self._quit_armed = False
        self._reset_view()
        return True

    def _load_initial_file(self) -> None:
        if self.out_path.is_file():
            self._load_from_disk(self.out_path)
        else:
            self._reset_view()

    def _save(self) -> None:
        try:
            rel_s = str(self.image_path.relative_to(REPO)).replace("\\", "/")
        except ValueError:
            rel_s = str(self.image_path)
        save_calibration(
            self.out_path,
            image_rel=rel_s,
            image_size=(self.ow, self.oh),
            keys=self.data,
        )
        self._dirty = False
        self._quit_armed = False
        print(f"[保存] {self.out_path}", flush=True)
        self._toast(f"已保存 {self.out_path.name}")

    def run(self) -> None:
        running = True
        while running:
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    running = self._request_quit()
                elif ev.type == pygame.MOUSEWHEEL:
                    mx, my = pygame.mouse.get_pos()
                    if 0 <= mx < self.dw and 0 <= my < self.dh:
                        self._zoom_at_screen(float(mx), float(my), ev.y > 0)
                elif ev.type == pygame.MOUSEBUTTONDOWN:
                    if ev.button == 1 and 0 <= ev.pos[0] < self.dw and 0 <= ev.pos[1] < self.dh:
                        shift = bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)
                        self._on_left_click(float(ev.pos[0]), float(ev.pos[1]), shift=shift)
                    elif ev.button == 2:
                        self._panning = True
                        self._pan_last = (ev.pos[0], ev.pos[1])
                    elif ev.button == 3:
                        self._on_right_click()
                elif ev.type == pygame.MOUSEBUTTONUP:
                    if ev.button == 2:
                        self._panning = False
                        self._pan_last = None
                elif ev.type == pygame.MOUSEMOTION:
                    if self._panning and self._pan_last is not None:
                        dx = ev.pos[0] - self._pan_last[0]
                        dy = ev.pos[1] - self._pan_last[1]
                        self._pan_last = (ev.pos[0], ev.pos[1])
                        self._pan_screen(dx, dy)
                    elif self.mode == "scissors":
                        if 0 <= ev.pos[0] < self.dw and 0 <= ev.pos[1] < self.dh:
                            ox, oy = self._img_to_orig(float(ev.pos[0]), float(ev.pos[1]))
                            self._scissors_hover_img = (ox, oy)
                        else:
                            self._scissors_hover_img = None
                            self._scissors_hover_path = None
                elif ev.type == pygame.KEYDOWN:
                    if _is_quit_key(ev):
                        running = self._request_quit()
                    elif ev.key == pygame.K_s:
                        self._save()
                    elif ev.key == pygame.K_0:
                        self._reset_view()
                        self._toast("视口已复位", 1.2)
                    elif ev.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                        self._zoom_center_keyboard(True)
                    elif ev.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                        self._zoom_center_keyboard(False)
                    elif ev.key == pygame.K_LEFT:
                        self._advance(-1)
                        self._quit_armed = False
                    elif ev.key == pygame.K_RIGHT:
                        self._advance(1)
                        self._quit_armed = False
                    elif ev.key == pygame.K_TAB:
                        self.mode = "scissors" if self.mode == "circle" else "circle"
                        self._clear_pending()
                        self._quit_armed = False
                    elif ev.key in (pygame.K_LEFTBRACKET,):
                        if self.mode == "scissors":
                            self._livewire_edge_pull = max(0.45, round(self._livewire_edge_pull - 0.12, 2))
                            self._toast(f"吸附强度 {self._livewire_edge_pull:.2f}", 1.2)
                    elif ev.key in (pygame.K_RIGHTBRACKET,):
                        if self.mode == "scissors":
                            self._livewire_edge_pull = min(3.5, round(self._livewire_edge_pull + 0.12, 2))
                            self._toast(f"吸附强度 {self._livewire_edge_pull:.2f}", 1.2)
                    elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        if self.mode == "scissors":
                            self._scissors_close()
                    elif ev.key == pygame.K_SPACE:
                        if (
                            self.mode == "scissors"
                            and self._scissors_final_pts
                            and len(self._scissors_final_pts) >= 3
                        ):
                            kcur = self._current_key()
                            fp = self._scissors_final_pts
                            self.data[kcur] = {
                                "shape": "polygon",
                                "points": [[float(x), float(y)] for x, y in fp],
                                "method": "livewire_magnetic",
                                "edge_pull": self._livewire_edge_pull,
                            }
                            self._clear_pending()
                            self._dirty = True
                            self._quit_armed = False
                            self._advance_key_only(1)

            self._draw_frame()
            pygame.display.flip()
            self.clock.tick(60)

        pygame.quit()

    def _request_quit(self) -> bool:
        if self._dirty:
            if not self._quit_armed:
                self._quit_armed = True
                self._toast("未保存 — 再按 Esc 或 Q 确认退出", 5.0)
                return False
        return True


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Flute Simulator：长笛 2D 图交互标定（Pygame）")
    ap.add_argument("--image", type=Path, default=DEFAULT_IMAGE, help="长笛 PNG 路径")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="输出 JSON 路径")
    ap.add_argument(
        "--width",
        type=int,
        default=None,
        metavar="W",
        help="画布最大宽度（像素）；默认按屏幕自动取较大值",
    )
    ap.add_argument(
        "--height",
        type=int,
        default=None,
        metavar="H",
        help="画布最大高度（像素）；默认按屏幕自动",
    )
    args = ap.parse_args()
    if not args.image.is_file():
        print(f"找不到图片：{args.image}", file=sys.stderr)
        return 1

    max_vp: tuple[int, int] | None = None
    if args.width is not None or args.height is not None:
        dw, dh = display_viewport_max()
        max_vp = (
            int(args.width) if args.width is not None else dw,
            int(args.height) if args.height is not None else dh,
        )

    CalibratorApp(args.image, args.out, max_viewport=max_vp).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
