# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""A resizable slot for one panel in the main window.

Panels are packed directly into the main window's box, so that each one can be
moved on its own (see the Panel Debugger plugin). Each panel is wrapped in a
`PanelSlot`, which remembers its sizing mode and optionally provides a grip.
A `PanelStack` allocates the children: Locked and Fixed panels retain their
size, while Proportional panels share the remaining space.

The slot is deliberately a plain container and not in
`quodlibet.qltk.panels`: the debugger treats every class in that package as a
panel, so it looks for the panel inside the slot instead.
"""

import math
import re

from gi.repository import Gdk, GLib, GObject, Gtk, Pango

from quodlibet import config

LOCKED = "locked"
FIXED = "fixed"
PROPORTIONAL = "proportional"
SIZING_MODES = (LOCKED, FIXED, PROPORTIONAL)

_SIZE_RE = re.compile(
    r"^\s*(?P<value>(?:\d+(?:\.\d*)?|\.\d+))\s*(?P<unit>[a-zA-Z]*)\s*$"
)


def parse_size_spec(value, widget=None):
    """Convert a panel size to logical pixels; bare numbers mean pixels."""
    match = _SIZE_RE.fullmatch(str(value))
    if match is None:
        raise ValueError("Enter a non-negative size such as 180, 12pt, or 10em")

    amount = float(match.group("value"))
    if not math.isfinite(amount):
        raise ValueError("Panel size must be a finite number")
    unit = match.group("unit").lower() or "px"
    factors = {
        "px": 1.0,
        "pt": 96.0 / 72.0,
        "pc": 16.0,
        "in": 96.0,
        "cm": 96.0 / 2.54,
        "mm": 96.0 / 25.4,
    }
    if unit in factors:
        pixels = amount * factors[unit]
    elif unit in {"em", "rem", "ex", "ch"}:
        font = (
            widget.get_style_context().get_font(Gtk.StateFlags.NORMAL)
            if widget is not None
            else Pango.FontDescription()
        )
        font_size = font.get_size() / Pango.SCALE or 12
        if not font.get_size_is_absolute():
            font_size *= 96.0 / 72.0
        if unit in {"ex", "ch"}:
            font_size *= 0.5
        pixels = amount * font_size
    else:
        raise ValueError(f"Unsupported size unit: {unit}")
    if not math.isfinite(pixels):
        raise ValueError("Panel size must be a finite number")
    return pixels


class _Grip(Gtk.EventBox):
    """The thin handle that resizes the panel when dragged"""

    HEIGHT = 6

    def __init__(self):
        super().__init__()
        # A visible window of its own: that is the one the resize cursor can
        # be set on. Without it the cursor would end up on the whole window.
        self.set_size_request(-1, self.HEIGHT)
        self.add(Gtk.Separator())
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
        )
        self.connect("realize", self._on_realize)

    def _on_realize(self, widget):
        window = self.get_window()
        if window is not None:
            window.set_cursor(Gdk.Cursor.new(Gdk.CursorType.SB_V_DOUBLE_ARROW))


class PanelSlot(Gtk.Bin):
    """Controls one panel's height and resize grip in the main window.

    The panel keeps all of its own behaviour; the slot only adds a grip and
    translates between the configured size and the panel's allocation. Size
    and mode are stored in the main window's config section.

    `grip_edge` is the preferred side for a slot. The slot has a handle on
    both edges; a `PanelStack` shows the preferred one for Fixed panels.

    `takes_share` can be a callable that returns whether the panel currently
    wants its configured size. When it returns `False`, the slot takes only
    the natural height of the panel (for example a collapsed queue);
    `on_expand` is called when the grip is pressed in that state, so that a
    drag can pull the panel out again.

    A slot only works inside a `PanelStack`, which does the layout.
    """

    def __init__(
        self,
        panel,
        section,
        *,
        grip_edge=Gtk.PositionType.BOTTOM,
        takes_share=None,
        on_expand=None,
        mode_option=None,
        default_mode=FIXED,
        size_option=None,
        weight_option=None,
        default_weight=100,
    ):
        super().__init__()
        self._panel = panel
        self._section = section
        self._share_wanted = takes_share
        self._on_expand = on_expand
        self._mode_option = mode_option
        self._size_option = size_option
        self._weight_option = weight_option
        self._mode = self._load_mode(default_mode)
        self._size_spec = (
            config.get(section, size_option, None) if size_option is not None else None
        )
        self._weight = (
            config.getfloat(section, weight_option, default_weight)
            if weight_option is not None
            else default_weight
        )
        if not 0 <= self._weight <= 100:
            raise ValueError(f"Invalid panel weight: {self._weight}")
        if self._size_spec is not None:
            parse_size_spec(self._size_spec, panel)
        self._dragging = False
        self._dragged = False
        self._restore_size_spec = None
        self._restore_size_spec_set = False

        # Do not inherit expansion from the panel's contents. The parent
        # stack decides which child takes up the unused height.
        self.set_vexpand(False)
        self._box = Gtk.Overlay()
        self._grip_edge = grip_edge
        other_edge = (
            Gtk.PositionType.BOTTOM
            if grip_edge == Gtk.PositionType.TOP
            else Gtk.PositionType.TOP
        )
        self._grips = {edge: _Grip() for edge in (grip_edge, other_edge)}
        self._grip = self._grips[grip_edge]

        self._box.add(panel)
        for edge, grip in self._grips.items():
            grip.set_halign(Gtk.Align.FILL)
            grip.set_valign(
                Gtk.Align.START if edge == Gtk.PositionType.TOP else Gtk.Align.END
            )
            self._box.add_overlay(grip)
        self.add(self._box)

        # The slot follows the panel: hidden panels take no room, and a
        # `show_all()` further up must not reveal an empty sidebar or a queue
        # that is turned off.
        self.set_no_show_all(True)
        self._box.show()
        for grip in self._grips.values():
            grip.show_all()
        self._sync_visible()
        panel.connect("notify::visible", self._on_panel_visible)
        if panel.find_property("expanded") is not None:
            panel.connect("notify::expanded", self._on_panel_expanded)

        for edge, grip in self._grips.items():
            grip.connect("button-press-event", self._on_press, edge)
            grip.connect("motion-notify-event", self._on_motion, edge)
            grip.connect("button-release-event", self._on_release, edge)

    @property
    def panel(self):
        """The panel this slot gives room to."""

        return self._panel

    # --- size

    def _load_mode(self, default):
        if default not in SIZING_MODES:
            raise ValueError(f"Invalid default panel sizing mode: {default}")
        if self._mode_option is None or not config.has_option(
            self._section, self._mode_option
        ):
            return default
        mode = config.get(self._section, self._mode_option)
        if mode not in SIZING_MODES:
            raise ValueError(f"Invalid panel sizing mode: {mode}")
        return mode

    def get_mode(self):
        return self._mode

    def set_mode(self, mode):
        if mode not in SIZING_MODES:
            raise ValueError(f"Invalid panel sizing mode: {mode}")
        if mode == self._mode:
            return
        self._mode = mode
        if self._mode_option is not None:
            config.set(self._section, self._mode_option, mode)
        self.queue_resize()
        parent = self.get_parent()
        if isinstance(parent, PanelStack):
            parent._on_child_changed(self, None)

    def get_size_spec(self):
        return self._size_spec

    def get_size_px(self):
        if self._size_spec is None:
            return float(self._natural_height())
        return parse_size_spec(self._size_spec, self.panel)

    def set_size_spec(self, value, *, persist=True):
        spec = str(value).strip()
        size = parse_size_spec(spec, self.panel)
        if spec == self._size_spec:
            return size
        self._size_spec = spec
        if persist and self._size_option is not None:
            config.set(self._section, self._size_option, spec)
        self.queue_resize()
        parent = self.get_parent()
        if isinstance(parent, PanelStack):
            if self._dragging:
                # During an active drag, keep resize state (window-fit drag uses it)
                # but refresh grip/layout when needed.
                if parent._state_key() != parent._applied_key:
                    parent._schedule_grip_update()
            else:
                parent._on_child_changed(self, None)
        return size

    def get_weight(self):
        return self._weight

    def set_weight(self, weight):
        weight = float(weight)
        if not math.isfinite(weight) or not 0 <= weight <= 100:
            raise ValueError("Proportional weight must be between 0 and 100")
        if weight == self._weight:
            return
        self._weight = weight
        if self._weight_option is not None:
            config.set(self._section, self._weight_option, str(weight))
        self.queue_resize()
        parent = self.get_parent()
        if isinstance(parent, PanelStack):
            parent._on_child_changed(self, None)

    def set_panel_visible(self, visible):
        """Show or hide the panel and keep the slot in sync."""
        visible = bool(visible)
        if self.panel.get_visible() == visible and self.get_visible() == visible:
            return True
        if visible:
            self.panel.show()
            self.show()
        else:
            self.panel.hide()
            self.hide()
        return True

    def _parent_height(self):
        parent = self.get_parent()
        if parent is None:
            return 0
        return parent.get_allocated_height()

    def _can_stretch(self):
        """If the panel can take up the spare height of the stack.

        A panel that can collapse (see `takes_share`) cannot while it is."""

        return not callable(self._share_wanted) or bool(self._share_wanted())

    def _compact_height(self):
        if isinstance(self._panel, Gtk.Expander) and not self._panel.get_expanded():
            return self._expander_header_height()
        return None

    def _expander_header_height(self):
        if isinstance(self._panel, Gtk.Expander):
            label = self._panel.get_label_widget()
            if label is not None:
                _label_minimum, label_natural = label.get_preferred_height()
                return label_natural
        return None

    def has_grip(self, edge):
        """If this slot has a handle on `edge` at all (not if it is shown)."""

        return edge in self._grips

    def get_grip_edges(self):
        """The edges whose handle is currently shown (the stack decides)."""

        return tuple(edge for edge, grip in self._grips.items() if grip.get_visible())

    def _set_available_grips(self, top, bottom):
        for edge, grip in self._grips.items():
            available = top if edge == Gtk.PositionType.TOP else bottom
            if grip.get_visible() != available:
                grip.set_visible(available)

    def _minimum_height(self):
        header_height = self._expander_header_height()
        if header_height is not None:
            return header_height
        minimum, _natural = self._box.get_preferred_height()
        return minimum

    def _natural_height(self):
        _minimum, natural = self._box.get_preferred_height()
        return natural

    def _adjust(self, minimum, natural):
        if not self._can_stretch():
            compact = self._compact_height()
            return minimum, max(minimum, compact or natural)
        if self._mode == PROPORTIONAL:
            return minimum, minimum
        size = math.ceil(max(minimum, self.get_size_px()))
        return size, size

    def do_get_preferred_height(self):
        minimum, natural = self._box.get_preferred_height()
        return self._adjust(minimum, natural)

    def do_get_preferred_height_for_width(self, width):
        minimum, natural = self._box.get_preferred_height_for_width(width)
        return self._adjust(minimum, natural)

    # --- visibility

    def _sync_visible(self):
        self.set_visible(self._panel.get_visible())

    def _on_panel_visible(self, panel, _pspec):
        self._sync_visible()

    def _on_panel_expanded(self, panel, _pspec):
        # A collapsed queue only needs its title bar; an expanded one asks
        # for its saved share again.
        self.queue_resize()

    # --- dragging

    def _edge_for_grip(self, grip):
        return next(
            (edge for edge, candidate in self._grips.items() if candidate is grip),
            self._grip_edge,
        )

    def _on_press(self, grip, event, edge=None):
        parent = self.get_parent()
        parent_height = self._parent_height()
        if (
            event.button != 1
            or not isinstance(parent, PanelStack)
            or not self.get_visible()
            or not self._panel.get_visible()
            or parent_height <= 0
        ):
            return False

        edge = self._edge_for_grip(grip) if edge is None else edge
        self._dragged = False
        self._restore_size_spec = None
        if not self._can_stretch() and self._on_expand is not None:
            # Pull the panel out from its natural (for example collapsed)
            # height instead of jumping to the saved size. Remember that
            # size, so a click that doesn't turn into a drag gives it back.
            self._restore_size_spec = self._size_spec
            self._restore_size_spec_set = True
            self._size_spec = f"{self.get_allocated_height()}px"
            self._on_expand()
            self.queue_resize()

        if not parent.begin_resize(self, edge):
            if self._restore_size_spec_set:
                self._size_spec = self._restore_size_spec
                self._restore_size_spec = None
                self._restore_size_spec_set = False
                self.queue_resize()
            return False

        self._dragging = True
        self._drag_height = self.get_allocated_height()
        self._drag_y = event.y_root
        self._drag_edge = edge
        return True

    def _on_motion(self, grip, event, edge=None):
        parent = self.get_parent()
        if not self._dragging:
            return False
        if (
            not isinstance(parent, PanelStack)
            or not self.get_visible()
            or not self._panel.get_visible()
        ):
            self._dragging = False
            return False

        delta = event.y_root - self._drag_y
        edge = self._drag_edge if edge is None else edge
        direction = -1 if edge == Gtk.PositionType.TOP else 1
        self._dragged |= abs(delta) >= 3
        parent.resize_slot(self, edge, int(self._drag_height + direction * delta))
        return True

    def _on_release(self, grip, event, edge=None):
        if event.button != 1 or not self._dragging:
            return False
        self._dragging = False
        parent = self.get_parent()
        if self._restore_size_spec_set and not self._dragged:
            # A click, not a drag: the panel goes back to the size it had
            # before it was pulled out, and the setting stays untouched.
            self._size_spec = self._restore_size_spec
            self.queue_resize()
            parent.cancel_resize(self)
        elif self._dragged:
            parent.commit_resize(self)
        else:
            parent.cancel_resize(self)
        self._restore_size_spec = None
        self._restore_size_spec_set = False
        return True


class PanelStack(Gtk.Box):
    """Allocates a movable stack with explicit per-panel sizing modes.

    Nothing here knows what a panel is or where it is: everything is decided
    from the order of the visible children.

    Locked and Fixed panels keep their configured size. Fixed panels can be
    resized with their configured grip; Locked panels cannot. Proportional
    panels divide the space left over after the other panels, by their
    relative weights. With no visible Proportional panels the window fits the
    content instead, or the stack is centered when the window cannot be resized.

    What is not a panel (a menu bar, a header widget) is never resized.

    `layout-changed` is emitted when panel modes, visibility, or handles change.
    """

    CONFIG_SECTION = "memory"
    STRETCH_OPTION = "panel_stretch"

    __gsignals__ = {
        "layout-changed": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._panels = []
        self._last_heights = {}
        self._last_bases = {}
        self._last_available = 0
        self._resize_state = None
        self._applied_state = None
        self._applied_key = None
        self._grip_source = 0
        self._fit_source = 0
        self._fit_release_source = 0
        self._fit_settle_source = 0
        self._last_toplevel_height = 0
        self._external_resize_pending = False
        self._expected_toplevel_height = None
        self.connect("destroy", self._on_destroy)

    def _on_destroy(self, _widget):
        if self._grip_source:
            GLib.source_remove(self._grip_source)
            self._grip_source = 0
        if self._fit_source:
            GLib.source_remove(self._fit_source)
            self._fit_source = 0
        if self._fit_release_source:
            GLib.source_remove(self._fit_release_source)
            self._fit_release_source = 0
        if self._fit_settle_source:
            GLib.source_remove(self._fit_settle_source)
            self._fit_settle_source = 0

    @staticmethod
    def _panel_name(widget):
        panel = widget.panel if isinstance(widget, PanelSlot) else widget
        return type(panel).__name__.lower()

    def register_panel(self, widget):
        """Register a direct child."""
        if widget not in self._panels:
            self._panels.append(widget)
        widget.connect("notify::visible", self._on_child_changed)
        widget.connect("child-notify::position", self._on_child_changed)
        if isinstance(widget, PanelSlot):
            widget.panel.connect("notify::visible", self._on_panel_changed, widget)
            if widget.panel.find_property("expanded"):
                widget.panel.connect("notify::expanded", self._on_panel_changed, widget)
        self._update_grips()
        self.queue_resize()

    # --- sizing modes

    def proportional_slots(self):
        """The visible Proportional panels that share the spare height."""
        return [
            child
            for child in self._visible_children()
            if isinstance(child, PanelSlot)
            and child.get_mode() == PROPORTIONAL
            and child._can_stretch()
        ]

    def _slots(self):
        return [
            child for child in self._visible_children() if isinstance(child, PanelSlot)
        ]

    def reorder_child(self, child, position):
        self._resize_state = None
        super().reorder_child(child, position)
        self._update_grips()
        self.queue_resize()

    def _on_panel_changed(self, _panel, pspec, slot):
        self._on_child_changed(slot, pspec)

    def _on_child_changed(self, widget, _pspec):
        self._resize_state = None
        self._update_grips()
        self._schedule_fit()
        self.queue_resize()

    # --- handles

    def _visible_children(self):
        return [child for child in self.get_children() if child.get_visible()]

    def _grip_layout(self):
        """Which edges of fixed panels have a handle."""
        layout = {}
        for child in self._visible_children():
            if isinstance(child, PanelSlot):
                if child.get_mode() == FIXED:
                    layout[child] = (
                        (True, False)
                        if child._grip_edge == Gtk.PositionType.TOP
                        else (False, True)
                    )
                else:
                    layout[child] = (False, False)
        return layout

    def _state_key(self):
        """What `_state()` depends on, much cheaper than working it out."""
        return (
            tuple(
                (
                    child,
                    child.get_visible(),
                    child.get_mode() if isinstance(child, PanelSlot) else None,
                    child.get_size_spec() if isinstance(child, PanelSlot) else None,
                    child.get_weight() if isinstance(child, PanelSlot) else None,
                )
                for child in self.get_children()
            ),
        )

    def _state(self):
        modes = tuple(
            (child, child.get_mode(), child.get_size_spec(), child.get_weight())
            for child in self.get_children()
            if isinstance(child, PanelSlot)
        )
        return self._grip_layout(), modes

    def _update_grips(self):
        if self._grip_source:
            GLib.source_remove(self._grip_source)
            self._grip_source = 0
        state = self._state()
        layout = state[0]
        for child in self.get_children():
            if isinstance(child, PanelSlot):
                top, bottom = layout.get(child, (False, False))
                child._set_available_grips(top, bottom)
        self._applied_key = self._state_key()
        if state != self._applied_state:
            self._applied_state = state
            self.emit("layout-changed")

    def _schedule_grip_update(self):
        # Showing or hiding a handle queues a resize, which is not something
        # to do from inside `size_allocate()`.
        if not self._grip_source:
            self._grip_source = GLib.idle_add(self._on_grip_idle)

    def _on_grip_idle(self):
        self._grip_source = 0
        self._update_grips()
        return GLib.SOURCE_REMOVE

    def _schedule_fit(self):
        # Don't fight a user-driven window-manager resize.
        if self._pointer_button_active():
            self._external_resize_pending = True
            self._schedule_fit_after_release()
            return
        if self._external_resize_pending:
            # During some WM resizes button state may be unavailable to GTK.
            # Wait until the window size stops changing, then snap back.
            self._schedule_fit_settle(800)
            return
        if not self._fit_source:
            self._fit_source = GLib.idle_add(self._on_fit_idle)

    def _pointer_button_active(self):
        try:
            display = Gdk.Display.get_default()
            if display is None:
                return False
            seat = display.get_default_seat()
            if seat is None:
                return False
            pointer = seat.get_pointer()
            if pointer is None:
                return False
            _screen, _x, _y, state = pointer.get_position()
        except Exception:
            return False
        buttons = (
            Gdk.ModifierType.BUTTON1_MASK
            | Gdk.ModifierType.BUTTON2_MASK
            | Gdk.ModifierType.BUTTON3_MASK
        )
        return bool(state & buttons)

    def _schedule_fit_after_release(self):
        if self._fit_settle_source:
            GLib.source_remove(self._fit_settle_source)
            self._fit_settle_source = 0
        if not self._fit_release_source:
            self._fit_release_source = GLib.timeout_add(50, self._on_fit_release_poll)

    def _on_fit_release_poll(self):
        if self._pointer_button_active():
            return GLib.SOURCE_CONTINUE
        self._fit_release_source = 0
        # Button released; wait briefly for the WM resize to settle.
        self._schedule_fit_settle(150)
        return GLib.SOURCE_REMOVE

    def _schedule_fit_settle(self, delay):
        if self._fit_settle_source:
            GLib.source_remove(self._fit_settle_source)
        self._fit_settle_source = GLib.timeout_add(delay, self._on_fit_settle)

    def _on_fit_settle(self):
        self._fit_settle_source = 0
        if self._pointer_button_active():
            self._schedule_fit_after_release()
            return GLib.SOURCE_REMOVE
        toplevel = self.get_toplevel()
        if isinstance(toplevel, Gtk.Window):
            height = toplevel.get_allocated_height()
            if height != self._last_toplevel_height:
                # Window size is still changing (or changed during the wait);
                # keep waiting until it stays stable.
                self._last_toplevel_height = height
                self._schedule_fit_settle(delay=350)
                return GLib.SOURCE_REMOVE
        self._external_resize_pending = False
        if not self._fit_source:
            self._fit_source = GLib.idle_add(self._on_fit_idle)
        return GLib.SOURCE_REMOVE

    def _on_fit_idle(self):
        self._fit_source = 0
        self._maybe_fit_window()
        return GLib.SOURCE_REMOVE

    def _window_can_fit(self, window):
        if not window.get_resizable():
            return False
        gdk_window = window.get_window()
        if gdk_window is None:
            # Not realized yet; safest is to avoid forcing a resize.
            return False
        state = gdk_window.get_state()
        fullscreen = bool(state & Gdk.WindowState.FULLSCREEN)
        maximized = bool(state & Gdk.WindowState.MAXIMIZED)
        return not (fullscreen or maximized)

    def _required_height_from_bases(self, children, bases):
        border = self.get_border_width()
        spacing = self.get_spacing()
        margins = sum(
            child.get_margin_top() + child.get_margin_bottom() for child in children
        )
        return (
            2 * border
            + sum(bases.get(child, 0) for child in children)
            + margins
            + spacing * max(0, len(children) - 1)
        )

    def _required_height(self, children):
        bases, _minimums = self._base_heights(children)
        return self._required_height_from_bases(children, bases)

    def _maybe_fit_window(self):
        if self.proportional_slots():
            self._external_resize_pending = False
            return
        toplevel = self.get_toplevel()
        if not isinstance(toplevel, Gtk.Window) or not toplevel.get_realized():
            return
        if not self._window_can_fit(toplevel):
            return

        children = self._visible_children()
        if not children:
            return

        required = self._required_height(children)
        width = max(1, toplevel.get_allocated_width())
        # Measure how much height the window currently gives the stack, then
        # adjust the window by the difference so the stack gets exactly what it needs.
        stack_alloc = self.get_allocated_height()
        if stack_alloc <= 0:
            return
        delta = required - stack_alloc
        if abs(delta) < 2:
            self._external_resize_pending = False
            return
        window_height = max(1, toplevel.get_allocated_height())
        target = max(1, window_height + delta)
        self._expected_toplevel_height = target
        self._external_resize_pending = False
        toplevel.resize(width, target)

    def grip_edges(self, widget):
        """The edges of `widget` that have a handle now, as `Gtk.PositionType`."""
        if not isinstance(widget, PanelSlot) or not widget.get_visible():
            return ()
        edges = self._grip_layout().get(widget, (False, False))
        return tuple(
            edge
            for edge, shown in zip(
                (Gtk.PositionType.TOP, Gtk.PositionType.BOTTOM), edges, strict=True
            )
            if shown
        )

    # --- allocation

    @staticmethod
    def _minimum_height(child):
        if isinstance(child, PanelSlot):
            return child._minimum_height()
        minimum, _natural = child.get_preferred_height()
        return minimum

    def _base_heights(self, children, size_overrides=None):
        bases = {}
        minimums = {}
        size_overrides = size_overrides or {}
        for child in children:
            minimum = self._minimum_height(child)
            minimums[child] = minimum
            if not isinstance(child, PanelSlot):
                bases[child] = child.get_preferred_height()[1]
            elif child in size_overrides:
                bases[child] = max(minimum, size_overrides[child])
            elif not child._can_stretch():
                bases[child] = max(
                    minimum, child._compact_height() or child._natural_height()
                )
            elif child.get_mode() == PROPORTIONAL:
                bases[child] = minimum
            else:
                bases[child] = math.ceil(max(minimum, child.get_size_px()))
        return bases, minimums

    @staticmethod
    def _distribute(amount, items, weights):
        amount = int(amount)
        total_weight = sum(weights[item] for item in items)
        if amount <= 0 or total_weight <= 0:
            return dict.fromkeys(items, 0)
        raw = {item: amount * weights[item] / total_weight for item in items}
        shares = {item: int(value) for item, value in raw.items()}
        remainder = int(amount - sum(shares.values()))
        ranked = sorted(items, key=lambda item: raw[item] - shares[item], reverse=True)
        for item in ranked[:remainder]:
            shares[item] += 1
        return shares

    def _layout_heights(self, children, available, size_overrides=None):
        bases, minimums = self._base_heights(children, size_overrides)
        heights = dict(bases)
        overflow = max(0, sum(heights.values()) - available)
        shrinkable = [child for child in children if heights[child] > minimums[child]]
        while overflow and shrinkable:
            capacity = {child: heights[child] - minimums[child] for child in shrinkable}
            reduction = min(overflow, sum(capacity.values()))
            shares = self._distribute(reduction, shrinkable, capacity)
            for child, share in shares.items():
                heights[child] -= share
            overflow -= reduction
            shrinkable = [
                child for child in shrinkable if heights[child] > minimums[child]
            ]
        proportional = [
            child
            for child in children
            if isinstance(child, PanelSlot) and child in self.proportional_slots()
        ]
        weights = {child: child.get_weight() for child in proportional}
        extra = max(0, available - sum(heights.values()))
        for child, share in self._distribute(extra, proportional, weights).items():
            heights[child] += share
        return heights, bases, minimums

    def do_size_allocate(self, allocation):
        if self._state_key() != self._applied_key:
            self._schedule_grip_update()
        # Not `Gtk.Box.do_size_allocate()`: it would lay every child out by what
        # it asks for, only for the stack to do it again with the heights it
        # has worked out, which is double work for each panel's content on
        # every change of size. The children are allocated once, below.
        self.set_allocation(allocation)
        self.set_clip(allocation)
        children = self._visible_children()
        if not children:
            return

        # Detect external (WM/user) window resizes in the no-proportional case.
        # Only snap back to fit-to-contents after that interaction settles.
        toplevel = self.get_toplevel()
        window = toplevel if isinstance(toplevel, Gtk.Window) else None
        if window is not None:
            window_height = window.get_allocated_height()
            expected = self._expected_toplevel_height
            if (
                window_height > 0
                and self._last_toplevel_height
                and window_height != self._last_toplevel_height
                and not self.proportional_slots()
                and (expected is None or abs(window_height - expected) > 2)
            ):
                self._external_resize_pending = True
                if self._pointer_button_active():
                    self._schedule_fit_after_release()
                else:
                    self._schedule_fit_settle(800)
            self._last_toplevel_height = window_height

        border = self.get_border_width()
        spacing = self.get_spacing()
        margins = {
            child: child.get_margin_top() + child.get_margin_bottom()
            for child in children
        }
        available = max(
            0,
            allocation.height
            - 2 * border
            - sum(margins.values())
            - spacing * max(0, len(children) - 1),
        )

        state = self._resize_state
        if state is not None and state.get("fit_window"):
            # Window is being resized to fit during drag; keep drag state across
            # the resulting allocations and sync to the actual available space.
            state["available"] = available
            bases, _minimums = self._base_heights(children, state["size_overrides"])
            heights = dict(bases)
        elif state is not None and state.get("parent_height") == max(1, allocation.height):
            heights = state["heights"]
            bases, _minimums = self._base_heights(children, state["size_overrides"])
        else:
            if state is not None:
                self._resize_state = None
            heights, bases, _minimums = self._layout_heights(children, available)
        self._last_heights = heights
        self._last_bases = bases
        self._last_available = available

        extra = max(0, available - sum(heights.values()))
        top_offset = 0
        if extra and not self.proportional_slots():
            # No proportional panel to absorb spare height: fit the window when
            # possible, otherwise center the stack in the remaining space.
            can_fit = window is not None and self._window_can_fit(window)
            if can_fit:
                if self._resize_state is None and not self._external_resize_pending:
                    self._schedule_fit()
            else:
                self._external_resize_pending = False
                top_offset = extra // 2
        elif self.proportional_slots():
            self._external_resize_pending = False

        cursor = allocation.y + border + top_offset
        for child in children:
            cursor += child.get_margin_top()
            child_allocation = Gdk.Rectangle()
            child_allocation.x = allocation.x + border + child.get_margin_start()
            child_allocation.y = cursor
            child_allocation.width = max(
                1,
                allocation.width
                - 2 * border
                - child.get_margin_start()
                - child.get_margin_end(),
            )
            child_allocation.height = heights[child]
            child.size_allocate(child_allocation)
            cursor += heights[child] + child.get_margin_bottom() + spacing

    def do_draw(self, cairo_context):
        # The box's own CSS node is never allocated (see `do_size_allocate()`),
        # and has nothing to draw: this is what is left of `Gtk.Box.do_draw()`.
        for child in self.get_children():
            self.propagate_draw(child, cairo_context)
        return False

    # --- resizing

    def begin_resize(self, slot, edge):
        heights = dict(self._last_heights)
        if (
            slot not in heights
            or not isinstance(slot, PanelSlot)
            or slot.get_mode() != FIXED
            or edge not in self.grip_edges(slot)
        ):
            return False
        proportional = self.proportional_slots()
        blank = max(0, self._last_available - sum(heights.values()))
        room = blank + sum(
            max(0, heights[item] - item._minimum_height()) for item in proportional
        )

        toplevel = self.get_toplevel()
        window = toplevel if isinstance(toplevel, Gtk.Window) else None
        fit_window = not proportional and window is not None and self._window_can_fit(window)
        if fit_window:
            # No proportional panels to absorb/give space: allow the dragged fixed
            # panel to grow by resizing the window.
            room = max(room, 100000)

        self._resize_state = {
            "slot": slot,
            "edge": edge,
            "parent_height": max(1, self.get_allocated_height()),
            "available": self._last_available,
            "heights": dict(heights),
            "size_overrides": {slot: heights[slot]},
            "start": heights[slot],
            "minimum": slot._minimum_height(),
            "room": room,
            "fit_window": fit_window,
            "window": window,
        }
        return True

    def resize_limit(self, slot):
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return slot._minimum_height()
        return state["start"] + state["room"]

    def resize_slot(self, slot, edge, requested_height):
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return
        height = min(
            self.resize_limit(slot), max(state["minimum"], int(requested_height))
        )
        state["size_overrides"][slot] = height
        # Update the slot's requested size live so the window can also shrink
        # (GTK won't shrink below the widget's own size request). Persist on commit.
        slot.set_size_spec(f"{height}px", persist=False)

        if state.get("fit_window"):
            # With no proportional panels, grow/shrink the window to match the
            # requested fixed-panel size instead of clamping to current space.
            children = self._visible_children()
            bases, _minimums = self._base_heights(children, state["size_overrides"])
            required = self._required_height_from_bases(children, bases)
            window = state.get("window")
            if window is not None and self._window_can_fit(window):
                window_height = max(1, window.get_allocated_height())
                delta = required - state["available"]
                if abs(delta) >= 1:
                    width = max(1, window.get_allocated_width())
                    target = max(1, window_height + delta)
                    self._expected_toplevel_height = target
                    self._external_resize_pending = False
                    window.resize(width, target)
            heights = dict(bases)
        else:
            heights, _bases, _minimums = self._layout_heights(
                self._visible_children(),
                state["available"],
                state["size_overrides"],
            )
        state["heights"] = heights
        state["edge"] = edge
        self.queue_allocate()

    def commit_resize(self, slot):
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return
        if state["heights"][slot] != state["start"]:
            slot.set_size_spec(f"{state['heights'][slot]}px")
        self._resize_state = None
        self.queue_resize()

    def cancel_resize(self, slot):
        if self._resize_state is not None and self._resize_state["slot"] is slot:
            self._resize_state = None
            self.queue_resize()
