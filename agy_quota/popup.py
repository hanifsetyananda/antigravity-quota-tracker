"""GTK3 Native Popup Window showing strictly Gemini quota details and multi-account switcher."""

from __future__ import annotations

from datetime import datetime, timezone
import time
from typing import Any, Callable

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from .parser import estimate_cached_quota, format_reset_countdown, get_five_hour_percent  # noqa: E402
from .renderer import (  # noqa: E402
    draw_quota_ring_on_context,
    draw_spinner_ring_on_context,
    hex_for_percent,
)

POPUP_CSS = b"""
window.agy-popup-window {
    background-color: transparent;
}

.agy-card-root {
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 14px;
    padding: 16px;
    color: #f8fafc;
    font-family: "Cantarell", "Inter", sans-serif;
}

.agy-title {
    font-size: 14px;
    font-weight: 700;
    color: #f8fafc;
}

.agy-subtitle {
    font-size: 11.5px;
    color: #94a3b8;
}

.agy-account-pill {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 11.5px;
    color: #e2e8f0;
}

.agy-btn-icon {
    background-image: none;
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 8px;
    color: #e2e8f0;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}

.agy-btn-icon:hover {
    background-color: #334155;
    border-color: #475569;
}

.agy-btn-icon:disabled {
    opacity: 0.5;
}

.agy-section-header {
    font-size: 11px;
    font-weight: 700;
    color: #94a3b8;
    letter-spacing: 0.5px;
}

.agy-bucket-card {
    background-color: #1e293b;
    border: 1px solid #293548;
    border-radius: 10px;
    padding: 10px 12px;
}

.agy-bucket-title {
    font-size: 12.5px;
    font-weight: 700;
    color: #f1f5f9;
}

.agy-bucket-reset {
    font-size: 11px;
    color: #94a3b8;
}

.agy-banner-switch {
    background-color: #0c4a6e;
    border: 1px solid #0284c7;
    border-radius: 10px;
    padding: 10px 12px;
    color: #e0f2fe;
}

.agy-banner-error {
    background-color: #450a0a;
    border: 1px solid #dc2626;
    border-radius: 10px;
    padding: 8px 12px;
    color: #fecaca;
    font-size: 11.5px;
}

.agy-account-row {
    background-color: #172033;
    border: 1px solid #26334d;
    border-radius: 10px;
    padding: 8px 10px;
}

.agy-account-row-active {
    background-color: #132a24;
    border: 1px solid #16a34a;
    border-radius: 10px;
    padding: 8px 10px;
}

.agy-account-email {
    font-size: 12px;
    font-weight: 600;
    color: #f1f5f9;
}

.agy-account-meta {
    font-size: 10.5px;
    color: #94a3b8;
}

.agy-badge-active {
    background-color: rgba(34, 197, 94, 0.18);
    border: 1px solid #22c55e;
    color: #4ade80;
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 700;
}

.agy-btn-switch {
    background-image: none;
    background-color: #2563eb;
    border: 1px solid #3b82f6;
    border-radius: 7px;
    color: #ffffff;
    padding: 4px 11px;
    font-size: 11.5px;
    font-weight: 600;
}

.agy-btn-switch:hover {
    background-color: #1d4ed8;
}

.agy-btn-switch:disabled {
    background-color: #334155;
    border-color: #475569;
    color: #94a3b8;
}

.agy-btn-cancel {
    background-image: none;
    background-color: #7f1d1d;
    border: 1px solid #ef4444;
    border-radius: 7px;
    color: #fecaca;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}

.agy-btn-cancel:hover {
    background-color: #991b1b;
}

.agy-footer {
    font-size: 10.5px;
    color: #64748b;
}
"""


class CircularGaugeWidget(Gtk.DrawingArea):
    """Custom Cairo circular progress bar with centered percentage text."""

    def __init__(self, size: int = 54, percent: int | None = None, spinning: bool = False) -> None:
        super().__init__()
        self._size = size
        self._percent = percent
        self._spinning = spinning
        self._frame = 0
        self.set_size_request(size, size)
        self.connect("draw", self._on_draw)

    def set_state(self, percent: int | None, spinning: bool = False, frame: int = 0) -> None:
        self._percent = percent
        self._spinning = spinning
        self._frame = frame
        self.queue_draw()

    def _on_draw(self, _widget: Gtk.Widget, ctx: cairo.Context) -> bool:
        if self._spinning:
            draw_spinner_ring_on_context(
                ctx,
                size=self._size,
                frame_idx=self._frame,
                stroke_width=4.6,
            )
            return False

        draw_quota_ring_on_context(
            ctx,
            size=self._size,
            percent=self._percent,
            stroke_width=4.6,
            show_number=True,
        )
        return False


class QuotaPopupWindow(Gtk.Window):
    """Frameless native GTK3 popup card anchored near the XFCE navbar widget."""

    WIDTH = 368

    def __init__(
        self,
        on_refresh: Callable[[], None],
        on_switch_account: Callable[[str], None],
        on_cancel_switch: Callable[[], None],
    ) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self._on_refresh = on_refresh
        self._on_switch_account = on_switch_account
        self._on_cancel_switch = on_cancel_switch
        self.last_focus_hide_monotonic: float = 0.0

        self._install_css()
        self._configure_window()
        self._build_layout()

    def _install_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(POPUP_CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    def _configure_window(self) -> None:
        self.set_title("Antigravity Gemini Quota")
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        self.set_app_paintable(True)
        self.get_style_context().add_class("agy-popup-window")
        self.set_default_size(self.WIDTH, -1)

        screen = self.get_screen()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                self.set_visual(visual)

        self.connect("draw", self._on_transparent_window_draw)
        self.connect("focus-out-event", self._on_focus_out)
        self.connect("key-press-event", self._on_key_press)
        self.connect("delete-event", self._on_delete_event)

    @staticmethod
    def _on_transparent_window_draw(_widget: Gtk.Widget, ctx: cairo.Context) -> bool:
        ctx.set_source_rgba(0.0, 0.0, 0.0, 0.0)
        ctx.set_operator(cairo.OPERATOR_SOURCE)
        ctx.paint()
        ctx.set_operator(cairo.OPERATOR_OVER)
        return False

    def _build_layout(self) -> None:
        self._root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self._root_box.set_size_request(self.WIDTH, -1)
        self._root_box.get_style_context().add_class("agy-card-root")
        self.add(self._root_box)

        # 1. Header row
        header_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)

        title_lbl = Gtk.Label(label="Antigravity Quota • Gemini", xalign=0.0)
        title_lbl.get_style_context().add_class("agy-title")
        title_col.pack_start(title_lbl, False, False, 0)

        self._active_email_lbl = Gtk.Label(label="Memuat akun...", xalign=0.0)
        self._active_email_lbl.get_style_context().add_class("agy-subtitle")
        self._active_email_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        title_col.pack_start(self._active_email_lbl, False, False, 0)

        header_box.pack_start(title_col, True, True, 0)

        self._refresh_btn = Gtk.Button(label="↻ Refresh")
        self._refresh_btn.get_style_context().add_class("agy-btn-icon")
        self._refresh_btn.connect("clicked", lambda _b: self._on_refresh())
        header_box.pack_end(self._refresh_btn, False, False, 0)
        self._root_box.pack_start(header_box, False, False, 0)

        # 2. Dynamic banner container (switch in progress / error)
        self._banner_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._root_box.pack_start(self._banner_box, False, False, 0)

        # 3. Gemini buckets section
        gemini_hdr = Gtk.Label(label="RINCIAN KUOTA GEMINI", xalign=0.0)
        gemini_hdr.get_style_context().add_class("agy-section-header")
        self._root_box.pack_start(gemini_hdr, False, False, 0)

        self._buckets_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._root_box.pack_start(self._buckets_box, False, False, 0)

        # 4. Account switcher section
        acc_hdr = Gtk.Label(label="SWITCH AKUN (FIREFOX OAUTH)", xalign=0.0)
        acc_hdr.get_style_context().add_class("agy-section-header")
        self._root_box.pack_start(acc_hdr, False, False, 0)

        self._accounts_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._root_box.pack_start(self._accounts_box, False, False, 0)

        # 5. Footer status line
        self._footer_lbl = Gtk.Label(label="", xalign=0.0)
        self._footer_lbl.get_style_context().add_class("agy-footer")
        self._root_box.pack_start(self._footer_lbl, False, False, 0)

    def update_view(self, state: dict[str, Any]) -> None:
        """Rebuild dynamic widgets from daemon state dictionary."""
        active_email = state.get("active_email")
        logged_in = bool(state.get("logged_in"))
        refreshing = bool(state.get("refreshing"))
        switching_to = state.get("switching_to")
        error_msg = state.get("error")
        quota = state.get("quota")
        accounts: list[str] = state.get("accounts") or []
        accounts_cache: dict[str, Any] = state.get("accounts_cache") or {}

        if switching_to:
            self._active_email_lbl.set_markup(
                f'<span foreground="#38bdf8">● Sedang beralih ke {GLib.markup_escape_text(switching_to)}...</span>'
            )
        elif logged_in and active_email:
            self._active_email_lbl.set_markup(
                f'<span foreground="#4ade80">●</span> {GLib.markup_escape_text(active_email)}'
            )
        else:
            self._active_email_lbl.set_markup(
                '<span foreground="#f87171">● Belum login ke Antigravity</span>'
            )

        self._refresh_btn.set_sensitive(not refreshing and not switching_to)
        self._refresh_btn.set_label("⟳ Memuat..." if refreshing else "↻ Refresh")

        # Rebuild banners
        for child in self._banner_box.get_children():
            self._banner_box.remove(child)

        if switching_to:
            banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            banner.get_style_context().add_class("agy-banner-switch")
            msg = Gtk.Label(
                label=f"Selesaikan login {switching_to} pada tab Firefox yang terbuka.",
                xalign=0.0,
            )
            msg.set_line_wrap(True)
            msg.set_max_width_chars(34)
            banner.pack_start(msg, True, True, 0)

            cancel_btn = Gtk.Button(label="Batal")
            cancel_btn.get_style_context().add_class("agy-btn-cancel")
            cancel_btn.set_valign(Gtk.Align.CENTER)
            cancel_btn.connect("clicked", lambda _b: self._on_cancel_switch())
            banner.pack_end(cancel_btn, False, False, 0)
            self._banner_box.pack_start(banner, False, False, 0)

        if error_msg:
            err_lbl = Gtk.Label(label=str(error_msg), xalign=0.0)
            err_lbl.set_line_wrap(True)
            err_lbl.set_max_width_chars(44)
            err_lbl.get_style_context().add_class("agy-banner-error")
            self._banner_box.pack_start(err_lbl, False, False, 0)

        # Rebuild Gemini quota cards (strictly Gemini buckets only)
        for child in self._buckets_box.get_children():
            self._buckets_box.remove(child)

        now_utc = datetime.now(timezone.utc)
        buckets = (quota or {}).get("buckets") or []

        if buckets:
            for bucket in buckets:
                pct = int(bucket.get("percent", 0))
                card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                card.get_style_context().add_class("agy-bucket-card")

                gauge = CircularGaugeWidget(size=52, percent=pct)
                card.pack_start(gauge, False, False, 0)

                info_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                info_col.set_valign(Gtk.Align.CENTER)

                top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                lbl_title = Gtk.Label(label=str(bucket.get("label") or "Gemini"), xalign=0.0)
                lbl_title.get_style_context().add_class("agy-bucket-title")
                top_row.pack_start(lbl_title, True, True, 0)

                color_hex = hex_for_percent(pct)
                pct_badge = Gtk.Label(xalign=1.0)
                pct_badge.set_markup(
                    f'<span weight="bold" foreground="{color_hex}">Sisa {pct}%</span>'
                )
                top_row.pack_end(pct_badge, False, False, 0)
                info_col.pack_start(top_row, False, False, 0)

                reset_str = format_reset_countdown(bucket.get("reset_time"), now_utc=now_utc)
                lbl_reset = Gtk.Label(label=reset_str, xalign=0.0)
                lbl_reset.get_style_context().add_class("agy-bucket-reset")
                info_col.pack_start(lbl_reset, False, False, 0)

                card.pack_start(info_col, True, True, 0)
                self._buckets_box.pack_start(card, False, False, 0)
        else:
            empty_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            empty_card.get_style_context().add_class("agy-bucket-card")
            placeholder_txt = (
                "Sedang mengambil kuota Gemini..."
                if (refreshing or switching_to)
                else "Data kuota belum tersedia. Silakan login atau klik Refresh."
            )
            lbl_empty = Gtk.Label(label=placeholder_txt, xalign=0.0)
            lbl_empty.set_line_wrap(True)
            lbl_empty.get_style_context().add_class("agy-subtitle")
            empty_card.pack_start(lbl_empty, True, True, 0)
            self._buckets_box.pack_start(empty_card, False, False, 0)

        # Rebuild 3-account switcher rows
        all_accounts = list(accounts)
        if active_email and active_email not in all_accounts:
            all_accounts.insert(0, active_email)

        for child in self._accounts_box.get_children():
            self._accounts_box.remove(child)

        if not all_accounts:
            empty_acc = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            empty_acc.get_style_context().add_class("agy-account-row")
            hint_lbl = Gtk.Label(
                label="Belum ada akun terdaftar. Tambahkan dengan:\nagy-quota-ctl add-account nama@gmail.com",
                xalign=0.0,
            )
            hint_lbl.set_line_wrap(True)
            hint_lbl.get_style_context().add_class("agy-account-meta")
            empty_acc.pack_start(hint_lbl, True, True, 0)
            self._accounts_box.pack_start(empty_acc, False, False, 0)

        for email in all_accounts:
            is_current = logged_in and (email.lower() == (active_email or "").lower())
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.get_style_context().add_class(
                "agy-account-row-active" if is_current else "agy-account-row"
            )

            left_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            lbl_mail = Gtk.Label(label=email, xalign=0.0)
            lbl_mail.get_style_context().add_class("agy-account-email")
            lbl_mail.set_ellipsize(Pango.EllipsizeMode.END)
            left_col.pack_start(lbl_mail, False, False, 0)

            if is_current and quota:
                fh_pct = get_five_hour_percent(quota)
                parts = [
                    f"{b.get('short_label', 'Gemini')}: {b.get('percent', 0)}%"
                    for b in (quota.get("buckets") or [])
                ]
                meta_text = (
                    f"Kuota saat ini: {' • '.join(parts)}"
                    if parts
                    else f"Kuota 5 Jam saat ini: {fh_pct}%"
                )
            else:
                est = estimate_cached_quota(accounts_cache.get(email), now_utc=now_utc)
                meta_text = f"Riwayat Gemini: {est['summary']}"

            lbl_meta = Gtk.Label(label=meta_text, xalign=0.0)
            lbl_meta.get_style_context().add_class("agy-account-meta")
            lbl_meta.set_ellipsize(Pango.EllipsizeMode.END)
            left_col.pack_start(lbl_meta, False, False, 0)
            row.pack_start(left_col, True, True, 0)

            if is_current:
                badge = Gtk.Label(label="Aktif")
                badge.get_style_context().add_class("agy-badge-active")
                badge.set_valign(Gtk.Align.CENTER)
                row.pack_end(badge, False, False, 0)
            else:
                btn_label = "Menunggu..." if (switching_to == email) else "Switch"
                sw_btn = Gtk.Button(label=btn_label)
                sw_btn.get_style_context().add_class("agy-btn-switch")
                sw_btn.set_valign(Gtk.Align.CENTER)
                sw_btn.set_sensitive(switching_to is None and not refreshing)
                sw_btn.connect("clicked", lambda _b, target=email: self._on_switch_account(target))
                row.pack_end(sw_btn, False, False, 0)

            self._accounts_box.pack_start(row, False, False, 0)

        # Footer note
        fh_pct = get_five_hour_percent(quota)
        updated_local = state.get("last_updated_local") or "-"
        if fh_pct is not None:
            self._footer_lbl.set_text(
                f"Navbar: {fh_pct}% (Kuota 5 Jam Gemini) • Diperbarui {updated_local}"
            )
        else:
            self._footer_lbl.set_text(f"Navbar menampilkan kuota 5 Jam Gemini • Diperbarui {updated_local}")

        self._root_box.show_all()
        self.resize(self.WIDTH, 1)

    def toggle_near_pointer(self) -> None:
        if self.get_visible():
            self.hide()
            return
        # Debounce if focus-out from clicking the panel widget just hid the popup
        if (time.monotonic() - self.last_focus_hide_monotonic) < 0.32:
            return
        self.show_near_pointer()

    def show_near_pointer(self) -> None:
        self._root_box.show_all()
        self.realize()

        # Measure natural size before positioning
        _min_h, nat_h = self._root_box.get_preferred_height()
        popup_h = max(240, nat_h + 8)
        popup_w = self.WIDTH

        display = Gdk.Display.get_default()
        pos_x, pos_y = 100, 38
        if display is not None:
            seat = display.get_default_seat()
            pointer = seat.get_pointer() if seat is not None else None
            if pointer is not None:
                _screen, px, py = pointer.get_position()
                monitor = display.get_monitor_at_point(px, py)
                if monitor is not None:
                    geom = monitor.get_geometry()
                    work = monitor.get_workarea()

                    pos_x = px - (popup_w // 2)
                    min_x = work.x + 8
                    max_x = work.x + work.width - popup_w - 8
                    pos_x = max(min_x, min(max_x, pos_x))

                    # Place below top navbar or above bottom navbar
                    if py < (geom.y + geom.height // 2):
                        pos_y = max(work.y + 4, geom.y + 38)
                    else:
                        pos_y = work.y + work.height - popup_h - 6

        self.move(pos_x, pos_y)
        self.show_all()
        self.present()

    def _on_focus_out(self, _widget: Gtk.Widget, _event: Gdk.EventFocus) -> bool:
        if self.get_visible():
            self.last_focus_hide_monotonic = time.monotonic()
            self.hide()
        return False

    def _on_key_press(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def _on_delete_event(self, _widget: Gtk.Widget, _event: Gdk.Event) -> bool:
        self.hide()
        return True
