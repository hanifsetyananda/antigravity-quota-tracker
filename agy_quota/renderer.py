"""PyCairo circular progress ring and spinner icon renderer."""

from __future__ import annotations

import math
import os
from pathlib import Path

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

# Color palette (R, G, B) in 0.0..1.0
COLOR_GREEN = (0.133, 0.773, 0.369)   # #22c55e (> 50%)
COLOR_AMBER = (0.961, 0.620, 0.043)   # #f59e0b (20% - 50%)
COLOR_RED = (0.937, 0.267, 0.267)     # #ef4444 (< 20%)
COLOR_CYAN = (0.220, 0.741, 0.973)    # #38bdf8 (loading / switching spinner)
COLOR_MUTED = (0.580, 0.639, 0.722)   # #94a3b8 (logged out / unknown)

HEX_GREEN = "#4ade80"
HEX_AMBER = "#fbbf24"
HEX_RED = "#f87171"
HEX_CYAN = "#38bdf8"
HEX_MUTED = "#94a3b8"


def color_for_percent(percent: int | None) -> tuple[float, float, float]:
    if percent is None:
        return COLOR_MUTED
    if percent > 50:
        return COLOR_GREEN
    if percent >= 20:
        return COLOR_AMBER
    return COLOR_RED


def hex_for_percent(percent: int | None) -> str:
    if percent is None:
        return HEX_MUTED
    if percent > 50:
        return HEX_GREEN
    if percent >= 20:
        return HEX_AMBER
    return HEX_RED


def draw_centered_number_on_context(
    ctx: cairo.Context,
    size: int,
    text: str,
    rgb: tuple[float, float, float] = (0.96, 0.97, 0.99),
) -> None:
    """Draw a crisp optically-centered number (without %) inside the ring using PangoCairo."""
    if not text:
        return
    layout = PangoCairo.create_layout(ctx)
    scale = size / 28.0
    if len(text) >= 3:
        pt = 7.0 * scale
    elif len(text) == 2:
        pt = 8.4 * scale
    else:
        pt = 9.4 * scale

    desc = Pango.FontDescription(f"Sans Bold {pt:.2f}")
    layout.set_font_description(desc)
    layout.set_text(text, -1)

    ink, _logical = layout.get_extents()
    ix = ink.x / Pango.SCALE
    iy = ink.y / Pango.SCALE
    iw = ink.width / Pango.SCALE
    ih = ink.height / Pango.SCALE

    tx = (size - iw) / 2.0 - ix
    ty = (size - ih) / 2.0 - iy

    ctx.set_source_rgba(rgb[0], rgb[1], rgb[2], 0.98)
    ctx.move_to(tx, ty)
    PangoCairo.show_layout(ctx, layout)


def draw_quota_ring_on_context(
    ctx: cairo.Context,
    size: int,
    percent: int | None,
    stroke_width: float | None = None,
    show_number: bool = True,
) -> None:
    """Draw an anti-aliased circular progress ring with the plain number centered inside."""
    cx = size / 2.0
    cy = size / 2.0
    sw = stroke_width if stroke_width is not None else max(2.4, size * 0.095)
    radius = (size / 2.0) - (sw / 2.0) - 0.8

    # 1. Clean hollow circle track
    ctx.set_line_width(sw)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_source_rgba(0.62, 0.68, 0.78, 0.28)
    ctx.arc(cx, cy, radius, 0.0, 2.0 * math.pi)
    ctx.stroke()

    r, g, b = color_for_percent(percent)

    # 2. Foreground progress arc starting at 12 o'clock (-90 deg)
    if percent is not None and percent > 0:
        clamped = max(0, min(100, percent))
        start_angle = -math.pi / 2.0
        sweep = 2.0 * math.pi * (clamped / 100.0)
        ctx.set_source_rgba(r, g, b, 1.0)
        ctx.arc(cx, cy, radius, start_angle, start_angle + sweep)
        ctx.stroke()

    # 3. Plain number centered inside the ring (no % symbol)
    if show_number:
        label = "-" if percent is None else str(max(0, min(100, int(percent))))
        text_rgb = (0.97, 0.98, 0.99) if percent is not None else COLOR_MUTED
        draw_centered_number_on_context(ctx, size=size, text=label, rgb=text_rgb)


def draw_spinner_ring_on_context(
    ctx: cairo.Context,
    size: int,
    frame_idx: int,
    total_frames: int = 12,
    stroke_width: float | None = None,
    center_text: str = "",
) -> None:
    """Draw a rotating arc frame around an optional number inside the single circle."""
    cx = size / 2.0
    cy = size / 2.0
    sw = stroke_width if stroke_width is not None else max(2.4, size * 0.095)
    radius = (size / 2.0) - (sw / 2.0) - 0.8

    # Clean hollow background track
    ctx.set_line_width(sw)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_source_rgba(0.62, 0.68, 0.78, 0.25)
    ctx.arc(cx, cy, radius, 0.0, 2.0 * math.pi)
    ctx.stroke()

    # Rotating 115-degree arc
    r, g, b = COLOR_CYAN
    phase = (frame_idx % total_frames) / float(total_frames)
    start_angle = (-math.pi / 2.0) + (2.0 * math.pi * phase)
    sweep = math.radians(115.0)

    ctx.set_source_rgba(r, g, b, 1.0)
    ctx.arc(cx, cy, radius, start_angle, start_angle + sweep)
    ctx.stroke()

    if center_text:
        draw_centered_number_on_context(ctx, size=size, text=center_text, rgb=(0.88, 0.95, 1.0))


def _write_surface_atomic(surface: cairo.ImageSurface, target_path: Path) -> Path:
    tmp_path = target_path.with_suffix(".tmp.png")
    surface.write_to_png(str(tmp_path))
    os.replace(tmp_path, target_path)
    return target_path


def render_panel_quota_icon(icons_dir: Path, percent: int | None, size: int = 28) -> Path:
    """Render and cache a single-circle PNG badge (ring + number inside, no %) for the XFCE panel."""
    tag = "unknown" if percent is None else str(max(0, min(100, percent)))
    out_path = icons_dir / f"badge_pct_{tag}.png"
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    ctx = cairo.Context(surface)
    draw_quota_ring_on_context(ctx, size=size, percent=percent, show_number=True)
    return _write_surface_atomic(surface, out_path)


def render_panel_spinner_frame(
    icons_dir: Path,
    frame_idx: int,
    total_frames: int = 12,
    center_text: str = "",
    size: int = 28,
) -> Path:
    """Render a single spinning circular frame (optionally keeping current number inside)."""
    safe_txt = center_text if center_text.isdigit() else "none"
    out_path = icons_dir / f"badge_spin_{safe_txt}_{frame_idx:02d}.png"
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    ctx = cairo.Context(surface)
    draw_spinner_ring_on_context(
        ctx,
        size=size,
        frame_idx=frame_idx,
        total_frames=total_frames,
        center_text=center_text,
    )
    return _write_surface_atomic(surface, out_path)


def render_panel_spinner_frames(icons_dir: Path, total_frames: int = 12, size: int = 28) -> list[Path]:
    """Pre-render empty spinner frames for startup fallback."""
    return [
        render_panel_spinner_frame(icons_dir, idx, total_frames=total_frames, center_text="", size=size)
        for idx in range(total_frames)
    ]
