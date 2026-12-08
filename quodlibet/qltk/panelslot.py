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


def _preferred_share_height(parent_height, fraction, minimum):
    """Keep a panel's requested share, no smaller than its minimum."""

    return max(minimum, int(parent_height * fraction))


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


def _panel_layout(parent, parent_height):
    children = [child for child in parent.get_children() if child.get_visible()]
    slots = [
        child
        for child in children
        if isinstance(child, PanelSlot) and child.get_visible()
    ]
    minimums = {slot: slot._minimum_height() for slot in slots}
    fixed_height = sum(
        child.get_preferred_height()[0]
        for child in children
        if child not in minimums
    )
    spacing = parent.get_spacing() * max(0, len(children) - 1)
    available = max(0, parent_height - fixed_height - sum(minimums.values()) - spacing)

    extras = {
        slot: max(
            0,
            _preferred_share_height(parent_height, slot._fraction, minimums[slot])
            - minimums[slot],
        )
        if slot._wants_share()
        else 0
        for slot in slots
    }
    requested = sum(extras.values())
    scale = min(1.0, available / requested) if requested else 1.0
    allocations = {
        slot: minimums[slot] + int(extras[slot] * scale) for slot in slots
    }
    return allocations, available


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

    `grip_edge` is the preferred side for a slot. `both_grips` provides a
    handle on the opposite side too; a `PanelStack` shows the preferred handle
    for Fixed panels.

    `takes_share` can be a callable that returns whether the panel currently
    wants its configured share. When it returns `False`, the slot takes only
    the natural height of the panel (for example a collapsed queue);
    `on_expand` is called when the grip is pressed in that state, so that a
    drag can pull the panel out again.

    For standalone slots without `mode_option`, `option` stores the panel's
    own share. A key from an older release is read only when `option` is
    missing: pass it as `legacy_option`. Set `legacy_invert` if that old key
    stored the share of the other side, as `queue_panel_position` did (0.75
    meant the content above the queue, not the queue itself).
    """

    def __init__(
        self,
        panel,
        section,
        option,
        default,
        *,
        legacy_option=None,
        legacy_invert=False,
        grip_edge=Gtk.PositionType.BOTTOM,
        both_grips=True,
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
        self._option = option
        self._legacy_option = legacy_option
        self._legacy_invert = legacy_invert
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
        self._saved_share = config.has_option(section, option)
        self._fraction = self._load_fraction(default)
        self._dragging = False
        self._dragged = False
        self._restore_fraction = None
        self._restore_size_spec = None
        self._restore_size_spec_set = False
        self._last_parent_height = -1
        self._resize_source = 0
        self._watched_parent = None
        self._parent_source = 0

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
        edges = (grip_edge, other_edge) if both_grips else (grip_edge,)
        self._grips = {edge: _Grip() for edge in edges}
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
        self.connect("parent-set", self._on_parent_set)
        self.connect("destroy", self._on_destroy)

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

    def set_size_spec(self, value):
        spec = str(value).strip()
        size = parse_size_spec(spec, self.panel)
        if spec == self._size_spec:
            return size
        self._size_spec = spec
        if self._size_option is not None:
            config.set(self._section, self._size_option, spec)
        self.queue_resize()
        parent = self.get_parent()
        if isinstance(parent, PanelStack):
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

    def _load_fraction(self, default):
        if config.has_option(self._section, self._option):
            return self._panel_fraction(config.getfloat(self._section, self._option))
        if self._legacy_option is not None and config.has_option(
            self._section, self._legacy_option
        ):
            value = config.getfloat(self._section, self._legacy_option)
            if self._legacy_invert:
                value = 1.0 - value
            return self._panel_fraction(value)
        return default

    def _panel_fraction(self, value):
        return min(1.0, max(0.0, value))

    def get_fraction(self):
        """The share of the parent's height that the panel asks for."""

        return self._fraction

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

    def set_fraction(self, fraction, save=True):
        """Set the panel's share of the parent's height, [0..1]."""
        fraction = min(1.0, max(0.0, fraction))
        self._fraction = fraction
        if save:
            self._save_fraction()
        self.queue_resize()

    def _save_fraction(self):
        config.set(self._section, self._option, str(self._fraction))
        self._saved_share = True

    def _parent_height(self):
        parent = self.get_parent()
        if parent is None:
            return 0
        return parent.get_allocated_height()

    def _wants_share(self):
        if callable(self._share_wanted):
            return self._share_wanted()
        if self._share_wanted is False:
            return self._saved_share
        return True

    def _desired_height(self):
        """The preferred height, or `None` before the parent is allocated."""

        if not self._panel.get_visible():
            return None
        if not self._wants_share():
            return self._minimum_height()

        parent = self.get_parent()
        parent_height = self._parent_height()
        if not isinstance(parent, Gtk.Box) or parent_height <= 0:
            return None
        if isinstance(parent, PanelStack):
            return parent._last_heights.get(self, self._minimum_height())
        allocations, _available = _panel_layout(parent, parent_height)
        return allocations.get(self, self._minimum_height())

    def _maximum_height(self, parent_height):
        parent = self.get_parent()
        if isinstance(parent, PanelStack):
            return parent.resize_limit(self)
        if not isinstance(parent, Gtk.Box):
            return max(self._minimum_height(), int(parent_height * 0.9))
        _allocations, available = _panel_layout(parent, parent_height)
        return min(
            int(parent_height * 0.9),
            self._minimum_height() + available,
        )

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

        return tuple(
            edge for edge, grip in self._grips.items() if grip.get_visible()
        )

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
        if isinstance(self.get_parent(), PanelStack) and self._mode_option is not None:
            if callable(self._share_wanted) and not self._share_wanted():
                compact = self._compact_height()
                return minimum, max(minimum, compact or natural)
            if self._mode == PROPORTIONAL:
                return minimum, minimum
            size = math.ceil(max(minimum, self.get_size_px()))
            return size, size

        height = self._desired_height()
        if height is None:
            height = self._compact_height()
            if height is None:
                height = natural

        # The share is only the natural size. It must never be the minimum: it
        # follows the last allocation, so as a minimum it would become the
        # window's minimum height, and the window would resist being made
        # smaller by however much it was last allocated.
        #
        # The minimum is what the content needs (which, for an expanded queue,
        # is more than its title: `_minimum_height()` is what the stack lets a
        # drag get it down to). Asking for less would have GTK allocate it too
        # little for its content, and complain about it.
        return minimum, max(minimum, height)

    def do_get_preferred_height(self):
        minimum, natural = self._box.get_preferred_height()
        return self._adjust(minimum, natural)

    def do_get_preferred_height_for_width(self, width):
        minimum, natural = self._box.get_preferred_height_for_width(width)
        return self._adjust(minimum, natural)

    # GTK caches a widget's size request, so a share of the parent's height has
    # to be asked for again when that height changes. It can't be done from
    # inside `size_allocate()` (GTK drops such a request), and the slot's own
    # allocation need not change for the share to be wrong, so watch the parent.
    def _on_parent_set(self, widget, old_parent):
        self._unwatch_parent()
        parent = self.get_parent()
        if parent is not None:
            self._watched_parent = parent
            self._last_parent_height = -1
            self._parent_source = parent.connect(
                "size-allocate", self._on_parent_allocated
            )

    def _unwatch_parent(self):
        if self._watched_parent is not None and self._parent_source:
            self._watched_parent.disconnect(self._parent_source)
        self._watched_parent = None
        self._parent_source = 0

    def _on_parent_allocated(self, parent, allocation):
        if allocation.height == self._last_parent_height:
            return
        self._last_parent_height = allocation.height
        if isinstance(parent, PanelStack):
            # The stack allocates from its own height and never from what
            # the slots ask for, so there is nothing to ask again. Doing it
            # anyway makes every change of height a second layout and
            # repaint of the whole window, which shows when resizing.
            return
        if self.get_visible():
            self._schedule_resize()

    def _schedule_resize(self):
        if self._resize_source:
            return
        self._resize_source = GLib.idle_add(self._on_resize_idle)

    def _on_resize_idle(self):
        self._resize_source = 0
        self.queue_resize()
        return GLib.SOURCE_REMOVE

    def _on_destroy(self, _widget):
        self._unwatch_parent()
        if self._resize_source:
            GLib.source_remove(self._resize_source)
            self._resize_source = 0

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
        if (
            event.button != 1
            or not self.get_visible()
            or not self._panel.get_visible()
        ):
            return False
        parent_height = self._parent_height()
        if parent_height <= 0:
            return False

        edge = self._edge_for_grip(grip) if edge is None else edge
        parent = self.get_parent()
        self._dragged = False
        self._restore_fraction = None
        self._restore_size_spec = None
        if not self._wants_share() and self._on_expand is not None:
            # Pull the panel out from its natural (for example collapsed)
            # height instead of jumping to the saved share. Remember that
            # share, so a click that doesn't turn into a drag gives it back.
            if isinstance(parent, PanelStack) and self._mode_option is not None:
                self._restore_size_spec = self._size_spec
                self._restore_size_spec_set = True
                self._size_spec = f"{self.get_allocated_height()}px"
            else:
                self._restore_fraction = self._fraction
                self._fraction = min(
                    1.0, max(0.0, self.get_allocated_height() / parent_height)
                )
            self._on_expand()
            self.queue_resize()

        if isinstance(parent, PanelStack) and not parent.begin_resize(self, edge):
            if self._restore_fraction is not None:
                self._fraction = self._restore_fraction
                self._restore_fraction = None
                self.queue_resize()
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
        if not self._dragging:
            return False
        if not self.get_visible() or not self._panel.get_visible():
            self._dragging = False
            return False
        parent_height = self._parent_height()
        if parent_height <= 0:
            return False

        delta = event.y_root - self._drag_y
        edge = self._drag_edge if edge is None else edge
        direction = -1 if edge == Gtk.PositionType.TOP else 1
        height = int(self._drag_height + direction * delta)
        parent = self.get_parent()
        if isinstance(parent, PanelStack):
            self._dragged |= abs(delta) >= 3
            parent.queue_resize_slot(self, edge, height)
            return True
        minimum = self._minimum_height()
        maximum = max(minimum, self._maximum_height(parent_height))
        height = min(maximum, max(minimum, height))
        self.set_fraction(height / parent_height, save=False)
        if abs(delta) >= 3:
            self._dragged = True
        return True

    def _on_release(self, grip, event, edge=None):
        if event.button != 1 or not self._dragging:
            return False
        self._dragging = False
        if self._restore_size_spec_set and not self._dragged:
            self._size_spec = self._restore_size_spec
            self.queue_resize()
            parent = self.get_parent()
            if isinstance(parent, PanelStack):
                parent.cancel_resize(self)
        elif self._restore_fraction is not None and not self._dragged:
            # A click, not a drag: the panel goes back to the share it had
            # before it was pulled out, and the setting stays untouched.
            self._fraction = self._restore_fraction
            self.queue_resize()
            parent = self.get_parent()
            if isinstance(parent, PanelStack):
                parent.cancel_resize(self)
        else:
            parent = self.get_parent()
            if isinstance(parent, PanelStack):
                if self._dragged:
                    parent.commit_resize(self)
                else:
                    parent.cancel_resize(self)
            elif self._dragged:
                self._save_fraction()
        self._restore_fraction = None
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
    relative weights. With no visible Proportional panels the leftover space
    stays blank.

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
        self._resize_tick = 0
        self._applied_state = None
        self._applied_key = None
        self._grip_source = 0
        self.connect("destroy", self._on_destroy)

    def _on_destroy(self, _widget):
        if self._grip_source:
            GLib.source_remove(self._grip_source)
            self._grip_source = 0
        self._remove_resize_tick()

    def _remove_resize_tick(self):
        if self._resize_tick:
            self.remove_tick_callback(self._resize_tick)
            self._resize_tick = 0

    def _clear_resize_state(self):
        self._remove_resize_tick()
        self._resize_state = None

    @staticmethod
    def _panel_name(widget):
        panel = widget.panel if isinstance(widget, PanelSlot) else widget
        return type(panel).__name__.lower()

    def register_panel(self, widget, stretch=False):
        """Register a direct child. `stretch` is a deprecated mode alias."""
        if widget not in self._panels:
            self._panels.append(widget)
        if stretch and isinstance(widget, PanelSlot):
            widget.set_mode(PROPORTIONAL)
        widget.connect("notify::visible", self._on_child_changed)
        widget.connect("child-notify::position", self._on_child_changed)
        if isinstance(widget, PanelSlot):
            widget.panel.connect("notify::visible", self._on_panel_changed, widget)
            if widget.panel.find_property("expanded"):
                widget.panel.connect("notify::expanded", self._on_panel_changed, widget)
        self._update_grips()
        self.queue_resize()

    # --- sizing modes

    def get_stretch(self):
        """Deprecated: the first visible Proportional panel."""
        for widget in self._visible_children():
            if isinstance(widget, PanelSlot) and widget.get_mode() == PROPORTIONAL:
                return widget
        return None

    def is_stretch(self, widget):
        """Deprecated alias for testing Proportional mode."""
        return isinstance(widget, PanelSlot) and widget.get_mode() == PROPORTIONAL

    def set_stretch(self, widget):
        """Deprecated alias for setting Proportional mode."""
        if widget not in self._panels:
            raise ValueError("Widget is not registered in this panel stack")
        if not isinstance(widget, PanelSlot):
            raise TypeError("Proportional mode requires a PanelSlot")
        widget.set_mode(PROPORTIONAL)

    def _proportional_slots(self):
        return [
            child
            for child in self._visible_children()
            if isinstance(child, PanelSlot)
            and child.get_mode() == PROPORTIONAL
            and child._can_stretch()
        ]

    def _slots(self):
        return [
            child
            for child in self._visible_children()
            if isinstance(child, PanelSlot)
        ]

    def _effective_stretch(self):
        """Deprecated: all visible Proportional panels share spare height."""
        return self._proportional_slots()

    def is_stretch_active(self, widget):
        """Deprecated alias for testing active Proportional panels."""
        return widget in self._proportional_slots()

    def reorder_child(self, child, position):
        self._clear_resize_state()
        super().reorder_child(child, position)
        self._update_grips()
        self.queue_resize()

    def _on_panel_changed(self, _panel, pspec, slot):
        self._on_child_changed(slot, pspec)

    def _on_child_changed(self, widget, _pspec):
        self._clear_resize_state()
        self._update_grips()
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
            self.get_stretch(),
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

    def _base_heights(self, children, parent_height, size_overrides=None):
        bases = {}
        minimums = {}
        size_overrides = size_overrides or {}
        for child in children:
            minimum = self._minimum_height(child)
            minimums[child] = minimum
            if isinstance(child, PanelSlot) and child._mode_option is not None:
                if child in size_overrides:
                    bases[child] = max(minimum, size_overrides[child])
                elif child.get_mode() == PROPORTIONAL:
                    if child._can_stretch():
                        bases[child] = minimum
                    else:
                        bases[child] = max(
                            minimum, child._compact_height() or child._natural_height()
                        )
                elif callable(child._share_wanted) and not child._share_wanted():
                    bases[child] = max(
                        minimum, child._compact_height() or child._natural_height()
                    )
                else:
                    bases[child] = math.ceil(max(minimum, child.get_size_px()))
            elif isinstance(child, PanelSlot):
                bases[child] = (
                    _preferred_share_height(parent_height, child._fraction, minimum)
                    if child._wants_share()
                    else child._natural_height()
                )
            else:
                bases[child] = child.get_preferred_height()[1]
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

    def _layout_heights(
        self, children, available, parent_height, size_overrides=None
    ):
        bases, minimums = self._base_heights(children, parent_height, size_overrides)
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
            if isinstance(child, PanelSlot) and child in self._proportional_slots()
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
        parent_height = max(1, allocation.height)

        state = self._resize_state
        if state is not None and state["parent_height"] == parent_height:
            heights = state["heights"]
            bases, _minimums = self._base_heights(
                children, parent_height, state["size_overrides"]
            )
        else:
            if state is not None:
                self._clear_resize_state()
            heights, bases, _minimums = self._layout_heights(
                children, available, parent_height
            )
        self._last_heights = heights
        self._last_bases = bases
        self._last_available = available

        cursor = allocation.y + border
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
        proportional = self._proportional_slots()
        blank = max(0, self._last_available - sum(heights.values()))
        room = blank + sum(
            max(0, heights[item] - item._minimum_height()) for item in proportional
        )
        self._resize_state = {
            "slot": slot,
            "edge": edge,
            "parent_height": max(1, self.get_allocated_height()),
            "available": self._last_available,
            "start_heights": heights,
            "heights": dict(heights),
            "size_overrides": {slot: heights[slot]},
            "start": heights[slot],
            "minimum": slot._minimum_height(),
            "room": room,
        }
        return True

    def resize_limit(self, slot):
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return slot._minimum_height()
        return state["start"] + state["room"]

    def queue_resize_slot(self, slot, edge, requested_height):
        """Apply only the latest grip position once per frame."""
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return
        state["pending_resize"] = (edge, requested_height)
        if not self._resize_tick:
            self._resize_tick = self.add_tick_callback(self._on_resize_tick)

    def _on_resize_tick(self, _widget, _frame_clock, _user_data=None):
        self._resize_tick = 0
        self._apply_pending_resize()
        return False

    def _apply_pending_resize(self):
        state = self._resize_state
        if state is None:
            return
        pending = state.pop("pending_resize", None)
        if pending is not None:
            edge, requested_height = pending
            self.resize_slot(state["slot"], edge, requested_height)

    def resize_slot(self, slot, edge, requested_height):
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return
        self._remove_resize_tick()
        state.pop("pending_resize", None)
        height = min(
            self.resize_limit(slot), max(state["minimum"], int(requested_height))
        )
        state["size_overrides"][slot] = height
        heights, _bases, _minimums = self._layout_heights(
            self._visible_children(),
            state["available"],
            state["parent_height"],
            state["size_overrides"],
        )
        state["heights"] = heights
        state["edge"] = edge
        self.queue_allocate()

    def commit_resize(self, slot):
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return
        self._apply_pending_resize()
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return
        if state["heights"][slot] != state["start"]:
            slot.set_size_spec(f"{state['heights'][slot]}px")
        self._resize_state = None
        self.queue_resize()

    def cancel_resize(self, slot):
        if self._resize_state is not None and self._resize_state["slot"] is slot:
            self._clear_resize_state()
            self.queue_resize()
