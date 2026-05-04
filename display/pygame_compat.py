"""Pygame 辅助：PIL → Surface、跨平台选文件（无 Tk）。"""

from __future__ import annotations

import os

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import platform
import shutil
import subprocess
from pathlib import Path

try:
    import pygame
except ImportError as e:
    raise ImportError(
        "缺少 pygame，请执行：python3 -m pip install pygame --break-system-packages"
    ) from e

from PIL import Image


def _font_from_file(path: Path, size: int) -> pygame.font.Font | None:
    """从字体文件加载；兼容 .ttc 多实例（需 font_index 时重试）。"""
    s = str(path)
    try:
        return pygame.font.Font(s, size)
    except Exception:
        pass
    try:
        return pygame.font.Font(s, size, font_index=0)
    except Exception:
        return None


def _collect_cjk_font_files() -> list[Path]:
    """按优先级收集可能支持中文的字体文件路径。"""
    seen: set[Path] = set()
    ordered: list[Path] = []

    def add(p: Path) -> None:
        try:
            rp = p.resolve()
        except OSError:
            rp = p
        if not rp.is_file() or rp in seen:
            return
        seen.add(rp)
        ordered.append(rp)

    sysname = platform.system()
    if sysname == "Darwin":
        dirs = [
            Path("/System/Library/Fonts"),
            Path("/System/Library/Fonts/Supplemental"),
            Path("/Library/Fonts"),
            Path.home() / "Library/Fonts",
        ]
        globs = (
            "PingFang*.ttc",
            "PingFang*.otf",
            "Hiragino*GB*.ttc",
            "*Heiti*.ttc",
            "Songti*.ttc",
            "NotoSansCJK*.ttc",
            "Arial Unicode.ttf",
        )
        for d in dirs:
            if not d.is_dir():
                continue
            for pattern in globs:
                for p in sorted(d.glob(pattern)):
                    add(p)
    elif sysname == "Windows":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        for rel in (
            r"Fonts\msyh.ttc",
            r"Fonts\msyhbd.ttc",
            r"Fonts\simhei.ttf",
            r"Fonts\simsun.ttc",
            r"Fonts\msjh.ttc",
        ):
            add(windir / rel)
    else:
        roots = [
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
            Path.home() / ".local/share/fonts",
        ]
        globs = (
            "**/NotoSansCJK*.ttc",
            "**/NotoSansSC*.ttf",
            "**/wqy-microhei*.ttc",
            "**/wqy-zenhei*.ttc",
            "**/SourceHanSans*.otf",
            "**/DroidSansFallback*.ttf",
        )
        for root in roots:
            if not root.is_dir():
                continue
            for pattern in globs:
                for p in sorted(root.glob(pattern)):
                    add(p)

    return ordered


def pil_to_surface(pil_im: Image.Image) -> pygame.Surface:
    im = pil_im.convert("RGBA")
    surf = pygame.image.frombuffer(im.tobytes(), im.size, "RGBA")
    return surf.convert_alpha().copy()


def pick_png_dialog(start_dir: Path) -> Path | None:
    """打开「选择 PNG」对话框；Darwin 用 osascript，Linux 可用 zenity。"""
    start_dir = start_dir.resolve()
    sys = platform.system()
    if sys == "Darwin":
        esc = str(start_dir).replace("\\", "\\\\").replace('"', '\\"')
        script = f'''
try
    set defaultFolder to POSIX file "{esc}"
    set theFile to choose file with prompt "Flute Simulator — 选择长笛 PNG" default location defaultFolder
    return POSIX path of theFile
on error number -128
    return ""
end try
'''
        r = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=120,
        )
        out = (r.stdout or "").strip()
        return Path(out) if out else None

    zen = shutil.which("zenity")
    if zen:
        r = subprocess.run(
            [zen, "--file-selection", "--title=Flute Simulator — 选择长笛 PNG", f"--filename={start_dir}/"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        out = (r.stdout or "").strip()
        return Path(out) if out else None

    return None


def load_sys_font(size: int) -> pygame.font.Font:
    """
    加载可显示中文的字体。

    pygame.font.SysFont 在部分环境（如 Homebrew Python + macOS）拿到的字体不含 CJK，
    中文会变成方框；因此优先从系统字体 **文件路径** 加载 PingFang / 冬青黑 / Noto 等。
    """
    pygame.font.init()
    for path in _collect_cjk_font_files():
        f = _font_from_file(path, size)
        if f is not None:
            return f
    for name in ("PingFang SC", "Heiti SC", "Songti SC", "Noto Sans CJK SC", "Arial Unicode MS"):
        try:
            return pygame.font.SysFont(name, size)
        except Exception:
            continue
    try:
        return pygame.font.SysFont(None, size)
    except Exception:
        return pygame.font.Font(None, size)


def require_pygame() -> None:
    pygame.init()
    pygame.display.init()


def display_viewport_max(cap_w: int = 5200, cap_h: int = 1400) -> tuple[int, int]:
    """
    缩放飞笛图时使用的最大视口（宽×高），不超过 cap，并尽量贴合当前屏幕以免窗口超大。
    长笛图极宽，提高 cap 才能让画布高度足够便于标点。
    """
    pygame.display.init()
    try:
        inf = pygame.display.Info()
        sw, sh = inf.current_w, inf.current_h
        if sw and sh:
            mw = min(cap_w, max(1600, int(sw * 0.97)))
            mh = min(cap_h, max(620, int(sh * 0.90)))
            return mw, mh
    except Exception:
        pass
    # display.Info() 在少数环境下尚无有效分辨率，取中等上限以免过小或离谱超大
    return min(cap_w, 3400), min(cap_h, 1100)


def compute_image_scale(ow: int, oh: int, max_w: int, max_h: int) -> tuple[float, int, int]:
    """按视口上限缩放，允许放大到原图尺寸（不再强制 scale≤1）。"""
    if ow < 1 or oh < 1:
        return 1.0, max(1, ow), max(1, oh)
    scale = min(max_w / ow, max_h / oh)
    dw = max(1, int(round(ow * scale)))
    dh = max(1, int(round(oh * scale)))
    return scale, dw, dh
