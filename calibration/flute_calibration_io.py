"""读写长笛 2D 标定 JSON（原图像素坐标）。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Union


@dataclass(frozen=True)
class KeyCircle:
    cx: float
    cy: float
    r: float


@dataclass(frozen=True)
class KeyPolygon:
    """由原图多边形顶点构成（顺时针/逆时针均可）。"""

    points: tuple[tuple[float, float], ...]


KeyRegion = Union[KeyCircle, KeyPolygon]


def default_calibration_path(repo_root: Path | None = None) -> Path:
    if repo_root is not None:
        return repo_root / "resources" / "model" / "flute_calibration.json"
    # 模块位于 <仓库根>/calibration/
    return Path(__file__).resolve().parent.parent / "resources" / "model" / "flute_calibration.json"


def load_regions(path: Path) -> dict[str, KeyRegion]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    keys = raw.get("keys") or {}
    out: dict[str, KeyRegion] = {}
    for kid, spec in keys.items():
        if not isinstance(spec, dict):
            continue
        shape = spec.get("shape", "circle")
        kid_s = str(kid)
        try:
            if shape == "circle":
                out[kid_s] = KeyCircle(
                    float(spec["cx"]),
                    float(spec["cy"]),
                    float(spec["r"]),
                )
            elif shape == "polygon":
                raw_pts = spec.get("points") or []
                pts: list[tuple[float, float]] = []
                for p in raw_pts:
                    if isinstance(p, (list, tuple)) and len(p) >= 2:
                        pts.append((float(p[0]), float(p[1])))
                if len(pts) >= 3:
                    out[kid_s] = KeyPolygon(tuple(pts))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def load_circles(path: Path) -> dict[str, KeyCircle]:
    """仅加载圆形键（兼容旧代码）。"""
    out: dict[str, KeyCircle] = {}
    for k, reg in load_regions(path).items():
        if isinstance(reg, KeyCircle):
            out[k] = reg
    return out


def save_calibration(
    path: Path,
    *,
    image_rel: str,
    image_size: tuple[int, int],
    keys: dict[str, dict[str, Any]],
    version: int = 1,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": version,
        "image": image_rel,
        "image_size": [int(image_size[0]), int(image_size[1])],
        "keys": keys,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
