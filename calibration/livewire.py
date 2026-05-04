"""
Live Wire / 磁性轮廓：在灰度梯度上沿「高边缘响应」走最短代价路径（类似 PS 磁性套索）。

OpenCV 只负责 Sobel 梯度；最短路径用 Dijkstra（8 邻域）在裁剪窗口内计算。
"""

from __future__ import annotations

import heapq
import math
from typing import Sequence

import numpy as np


def gradient_magnitude_rgb(rgb_uint8: np.ndarray) -> np.ndarray:
    """rgb_uint8: HxWx3 uint8 -> float32 magnitude."""
    import cv2

    gray = cv2.cvtColor(rgb_uint8, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.magnitude(gx, gy)


def snap_to_edge_max(
    mag: np.ndarray,
    x: float,
    y: float,
    *,
    radius: int = 28,
) -> tuple[float, float]:
    """在局部窗口内把点移到梯度幅值最大的像素（吸附边缘）。"""
    h, w = mag.shape
    xi, yi = int(round(x)), int(round(y))
    r = max(1, min(radius, 80))
    x0 = max(0, xi - r)
    x1 = min(w, xi + r + 1)
    y0 = max(0, yi - r)
    y1 = min(h, yi + r + 1)
    patch = mag[y0:y1, x0:x1]
    if patch.size == 0:
        return x, y
    flat = int(np.argmax(patch))
    py, px = divmod(flat, patch.shape[1])
    return float(x0 + px), float(y0 + py)


def livewire_path(
    mag: np.ndarray,
    p0: tuple[float, float],
    p1: tuple[float, float],
    *,
    pad: int | None = None,
    edge_pull: float = 1.0,
    flat_penalty: float = 0.22,
) -> list[tuple[float, float]]:
    """
    从 p0 到 p1 的吸附路径。mag 为梯度幅值（越大越像边缘）。

    edge_pull: 越大越「贴边」（等同强化 1/gm 项）。
    flat_penalty: 平坦区域基础代价，避免乱穿大片同质区。
    """
    h, w = mag.shape
    x0, y0 = int(round(p0[0])), int(round(p0[1]))
    x1, y1 = int(round(p1[0])), int(round(p1[1]))
    x0 = max(0, min(w - 1, x0))
    y0 = max(0, min(h - 1, y0))
    x1 = max(0, min(w - 1, x1))
    y1 = max(0, min(h - 1, y1))

    dist_pix = math.hypot(x1 - x0, y1 - y0)
    margin = int(max(90, min(420, dist_pix * 1.8 + 80)))
    if pad is not None:
        margin = pad

    xmin = max(0, min(x0, x1) - margin)
    xmax = min(w, max(x0, x1) + margin + 1)
    ymin = max(0, min(y0, y1) - margin)
    ymax = min(h, max(y0, y1) + margin + 1)

    crop = np.asarray(mag[ymin:ymax, xmin:xmax], dtype=np.float64)
    ch, cw = crop.shape
    sx, sy = x0 - xmin, y0 - ymin
    tx, ty = x1 - xmin, y1 - ymin

    # 归一化梯度到 ~[0.05, 1]，避免金属高光极端值主导
    p99 = float(np.percentile(crop, 99.0)) + 1e-6
    gm = np.clip(crop / p99, 0.05, 1.0)

    INF = 1e30
    dist = np.full((ch, cw), INF, dtype=np.float64)
    prev_x = np.full((ch, cw), -1, dtype=np.int32)
    prev_y = np.full((ch, cw), -1, dtype=np.int32)
    dist[sy, sx] = 0.0
    pq: list[tuple[float, int, int]] = [(0.0, sx, sy)]

    dirs = (
        (1, 0, 1.0),
        (-1, 0, 1.0),
        (0, 1, 1.0),
        (0, -1, 1.0),
        (1, 1, math.sqrt(2)),
        (1, -1, math.sqrt(2)),
        (-1, 1, math.sqrt(2)),
        (-1, -1, math.sqrt(2)),
    )

    ep = max(0.35, float(edge_pull))

    while pq:
        d, x, y = heapq.heappop(pq)
        if x == tx and y == ty:
            break
        if d > dist[y, x] + 1e-9:
            continue
        g_here = float(gm[y, x])
        for dx, dy, dl in dirs:
            nx, ny = x + dx, y + dy
            if nx < 0 or nx >= cw or ny < 0 or ny >= ch:
                continue
            g_there = float(gm[ny, nx])
            gmx = max(g_here, g_there)
            # 高梯度 → 低代价（沿边走）
            step = flat_penalty + ep / (gmx + 0.06)
            step *= dl
            nd = d + step
            if nd < dist[ny, nx]:
                dist[ny, nx] = nd
                prev_x[ny, nx] = x
                prev_y[ny, nx] = y
                heapq.heappush(pq, (nd, nx, ny))

    if dist[ty, tx] >= INF:
        return [(float(x0), float(y0)), (float(x1), float(y1))]

    path_rev: list[tuple[int, int]] = []
    cx, cy = tx, ty
    while True:
        path_rev.append((cx, cy))
        if cx == sx and cy == sy:
            break
        px = int(prev_x[cy, cx])
        py = int(prev_y[cy, cx])
        if px < 0:
            break
        cx, cy = px, py

    path_rev.reverse()
    out = [(float(px + xmin), float(py + ymin)) for px, py in path_rev]
    return _dedupe_short_steps(out)


def _dedupe_short_steps(
    pts: Sequence[tuple[float, float]],
    min_step: float = 0.35,
) -> list[tuple[float, float]]:
    if not pts:
        return []
    out = [pts[0]]
    for p in pts[1:]:
        ox, oy = out[-1]
        if math.hypot(p[0] - ox, p[1] - oy) >= min_step:
            out.append(p)
    if len(out) > 1 and math.hypot(out[-1][0] - out[0][0], out[-1][1] - out[0][1]) < min_step:
        pass
    return out


def simplify_polygon_cv(
    pts: Sequence[tuple[float, float]],
    *,
    epsilon_ratio: float = 0.003,
) -> list[tuple[float, float]]:
    """Douglas-Peucker 简化闭合多边形。"""
    import cv2

    if len(pts) < 3:
        return list(pts)
    arr = np.array([(float(p[0]), float(p[1])) for p in pts], dtype=np.float32).reshape(-1, 1, 2)
    peri = cv2.arcLength(arr, True)
    eps = max(1.2, float(epsilon_ratio) * peri)
    ap = cv2.approxPolyDP(arr, eps, True)
    flat = np.asarray(ap, dtype=np.float32).reshape(-1, 2)
    out = [(float(row[0]), float(row[1])) for row in flat]
    return out if len(out) >= 3 else list(pts)


def smooth_closed_polygon_light(
    pts: Sequence[tuple[float, float]],
    *,
    blend: float = 0.30,
    window: int = 5,
) -> list[tuple[float, float]]:
    """
    对闭合多边形顶点做圆周滑动平均，再与原点按 blend 混合（轻度平滑、位移小）。

    blend：越大越贴近平滑结果，建议 0.22～0.38。
    window：奇数，邻域越大越柔。
    """
    if len(pts) < 3:
        return list(pts)
    n = len(pts)
    w = min(int(window), n)
    if w % 2 == 0:
        w -= 1
    w = max(3, w)
    half = w // 2
    kernel = np.ones(w, dtype=np.float64)
    kernel /= kernel.sum()
    b = max(0.0, min(float(blend), 0.55))

    arr = np.array([(float(p[0]), float(p[1])) for p in pts], dtype=np.float64)
    orig = arr.copy()
    sm = np.zeros_like(arr)
    for i in range(n):
        acc = np.zeros(2, dtype=np.float64)
        for k in range(-half, half + 1):
            acc += kernel[k + half] * arr[(i + k) % n]
        sm[i] = acc
    out = (1.0 - b) * orig + b * sm
    return [(float(x), float(y)) for x, y in out]


def closed_ring_from_open_polyline(
    open_pts: list[tuple[float, float]],
    *,
    mag: np.ndarray,
    edge_pull: float,
) -> list[tuple[float, float]]:
    """开放轮廓折线 + LiveWire 首尾桥接 → 闭合环（未简化）。"""
    if len(open_pts) < 3:
        return list(open_pts)
    an = open_pts[-1]
    a0 = open_pts[0]
    bridge = livewire_path(mag, an, a0, edge_pull=edge_pull)
    ring = list(open_pts)
    if len(bridge) >= 3:
        ring.extend(bridge[1:-1])
    return ring
