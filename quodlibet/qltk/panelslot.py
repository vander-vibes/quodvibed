# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""A resizable slot for one panel in the main window.

Panels are packed directly into the main window's box, so that each one can be
moved on its own (see the Panel Debugger plugin). A panel that gets a share of
the window height is wrapped in a `PanelSlot`. The slot provides the handle to
change that share, and remembers its size. A `PanelStack` allocates the
children: one of them takes up the height that the others do not, and every
other slot has a handle that resizes it against that one, without relying on a
particular panel type.

The slot is deliberately a plain container and not in
`quodlibet.qltk.panels`: the debugger treats every class in that package as a
panel, so it looks for the panel inside the slot instead.
"""

from gi.repository import Gdk, GLib, GObject, Gtk

from quodlibet import config


def _preferred_share_height(parent_height, fraction, minimum):
    """Keep a panel's requested share, no smaller than its minimum."""

    return max(minimum, int(parent_height * fraction))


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
    """Gives one panel a share of the height of the main window.

    The panel keeps all of its own behaviour; the slot only adds a grip and
    translates between the configured share and the panel's allocation. The
    share is stored in the main window's config section.

    `grip_edge` is the fallback side for a standalone slot. `both_grips`
    provides handles on both sides so a `PanelStack` can select the edge that
    faces the panel that stretches.

    `takes_share` can be a callable that returns whether the panel currently
    wants its configured share. When it returns `False`, the slot takes only
    the natural height of the panel (for example a collapsed queue);
    `on_expand` is called when the grip is pressed in that state, so that a
    drag can pull the panel out again.

    `option` always stores the panel's own share. A key from an older release
    is read only when `option` is missing: pass it as `legacy_option`. Set
    `legacy_invert` if that old key stored the share of the other side, as
    `queue_panel_position` did (0.75 meant the content above the queue, not
    the queue itself). The new key is written when the panel is resized.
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
    ):
        super().__init__()
        self._panel = panel
        self._section = section
        self._option = option
        self._legacy_option = legacy_option
        self._legacy_invert = legacy_invert
        self._share_wanted = takes_share
        self._on_expand = on_expand
        self._saved_share = config.has_option(section, option)
        self._fraction = self._load_fraction(default)
        self._dragging = False
        self._dragged = False
        self._restore_fraction = None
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
        """Show or hide the panel, unless it is the selected stretch panel."""
        visible = bool(visible)
        stack = self.get_parent()
        if (
            not visible
            and isinstance(stack, PanelStack)
            and stack.is_stretch(self)
        ):
            return False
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
        if not self._wants_share() and self._on_expand is not None:
            # Pull the panel out from its natural (for example collapsed)
            # height instead of jumping to the saved share. Remember that
            # share, so a click that doesn't turn into a drag gives it back.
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
            parent.resize_slot(self, edge, height)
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
        if self._restore_fraction is not None and not self._dragged:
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
            if self._dragged:
                self._save_fraction()
        self._restore_fraction = None
        return True


class PanelStack(Gtk.Box):
    """Allocates a movable stack of panels, in which any panel can be resized.

    Nothing here knows what a panel is or where it is: everything is decided
    from the order of the visible children.

    One panel is the *stretch* panel: it takes up the height that the others do
    not, so that the stack always fills the window. Every other panel has a
    handle, on its edge that faces the stretch panel (the bottom edge for a
    panel above it, the top edge for a panel below it), which resizes that
    panel, and the stretch panel gives or takes the difference. So there is
    exactly one handle on each boundary between panels, and a handle always
    resizes the panel it is on. The stretch panel is resized through the
    handles of its neighbours.

    Which panel stretches is a preference (see `set_stretch()`). It is kept
    visible and expanded if it can collapse, so another panel never takes over
    as the absorber.

    What is not a panel (a menu bar, a header widget) is never resized.

    `layout-changed` is emitted when the stretch panel or the handles change.
    """

    CONFIG_SECTION = "memory"
    STRETCH_OPTION = "panel_stretch"

    __gsignals__ = {
        "layout-changed": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._panels = []
        self._default_stretch = None
        self._last_heights = {}
        self._last_bases = {}
        self._resize_state = None
        self._applied_state = None
        self._applied_key = None
        self._grip_source = 0
        self._enforcing_stretch = False
        self.connect("destroy", self._on_destroy)

    def _on_destroy(self, _widget):
        if self._grip_source:
            GLib.source_remove(self._grip_source)
            self._grip_source = 0

    @staticmethod
    def _panel_name(widget):
        panel = widget.panel if isinstance(widget, PanelSlot) else widget
        return type(panel).__name__.lower()

    def register_panel(self, widget, stretch=False):
        """Register a direct child. `stretch` makes it the default stretch panel
        (the first one that does, if several do)."""
        if widget not in self._panels:
            self._panels.append(widget)
        if stretch and self._default_stretch is None:
            self._default_stretch = widget
        widget.connect("notify::visible", self._on_child_changed)
        widget.connect("child-notify::position", self._on_child_changed)
        if isinstance(widget, PanelSlot):
            widget.panel.connect("notify::visible", self._on_panel_changed, widget)
            if widget.panel.find_property("expanded"):
                widget.panel.connect("notify::expanded", self._on_panel_changed, widget)
            self._ensure_stretch_available(widget)
        self._update_grips()
        self.queue_resize()

    # --- the stretch panel

    def get_stretch(self):
        """The panel that is set to stretch: the preference, not what is in effect."""
        name = config.get(self.CONFIG_SECTION, self.STRETCH_OPTION, "")
        for widget in self._panels:
            if name and self._panel_name(widget) == name:
                return widget
        return self._default_stretch

    def is_stretch(self, widget):
        """If the panel is set to stretch (whether or not it can right now)."""
        return widget is not None and widget is self.get_stretch()

    def set_stretch(self, widget):
        """Make the panel the only one that takes up spare height, and save it."""
        if widget not in self._panels:
            raise ValueError("Widget is not registered in this panel stack")
        self._resize_state = None
        config.set(self.CONFIG_SECTION, self.STRETCH_OPTION, self._panel_name(widget))
        self._ensure_stretch_available(widget)
        self._update_grips()
        self.queue_resize()

    def _slots(self):
        return [
            child
            for child in self._visible_children()
            if isinstance(child, PanelSlot)
        ]

    def _effective_stretch(self):
        """The panel that takes up the spare height right now."""
        wanted = self.get_stretch()
        if wanted in self._slots() and wanted._can_stretch():
            return wanted
        return None

    def is_stretch_active(self, widget):
        """If the panel takes up the spare height right now."""
        return widget is not None and widget is self._effective_stretch()

    def reorder_child(self, child, position):
        self._resize_state = None
        super().reorder_child(child, position)
        self._update_grips()
        self.queue_resize()

    def _ensure_stretch_available(self, slot):
        if (
            self._enforcing_stretch
            or not isinstance(slot, PanelSlot)
            or slot is not self.get_stretch()
        ):
            return

        self._enforcing_stretch = True
        try:
            panel = slot.panel
            if not panel.get_visible():
                panel.set_visible(True)
            if not slot.get_visible():
                slot.set_visible(True)
            if not slot._can_stretch():
                if slot._on_expand is not None:
                    slot._on_expand()
                elif panel.find_property("expanded") is not None:
                    panel.set_expanded(True)
        finally:
            self._enforcing_stretch = False

    def _on_panel_changed(self, _panel, pspec, slot):
        self._on_child_changed(slot, pspec)

    def _on_child_changed(self, widget, _pspec):
        self._ensure_stretch_available(widget)
        self._resize_state = None
        self._update_grips()
        self.queue_resize()

    # --- handles

    def _visible_children(self):
        return [child for child in self.get_children() if child.get_visible()]

    def _grip_layout(self):
        """Which edges of which slots have a handle: {slot: (top, bottom)}."""
        children = self._visible_children()
        stretch = self._effective_stretch()
        layout = {}
        for index, child in enumerate(children):
            if not isinstance(child, PanelSlot):
                continue
            edges = (False, False)
            if stretch is not None and child is not stretch:
                above = index < children.index(stretch)
                edge = Gtk.PositionType.BOTTOM if above else Gtk.PositionType.TOP
                if child.has_grip(edge):
                    edges = (False, True) if above else (True, False)
            layout[child] = edges
        return layout

    def _state_key(self):
        """What `_state()` depends on, much cheaper than working it out."""
        return (
            self.get_stretch(),
            tuple(
                (
                    child,
                    child.get_visible(),
                    child._can_stretch() if isinstance(child, PanelSlot) else None,
                )
                for child in self.get_children()
            ),
        )

    def _state(self):
        return self._grip_layout(), self.get_stretch(), self._effective_stretch()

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

    def _base_heights(self, children, parent_height, stretch):
        bases = {}
        minimums = {}
        for child in children:
            minimum = self._minimum_height(child)
            minimums[child] = minimum
            if child is stretch:
                bases[child] = minimum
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

    def _layout_heights(self, children, available, parent_height, stretch):
        bases, minimums = self._base_heights(children, parent_height, stretch)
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
        if stretch in heights:
            heights[stretch] += max(0, available - sum(heights.values()))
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
        stretch = self._effective_stretch()

        state = self._resize_state
        if state is not None and state["parent_height"] == parent_height:
            heights = state["heights"]
            bases, _minimums = self._base_heights(children, parent_height, stretch)
        else:
            if state is not None:
                self._resize_state = None
            heights, bases, _minimums = self._layout_heights(
                children, available, parent_height, stretch
            )
        self._last_heights = heights
        self._last_bases = bases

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

    def _resize_donor(self, slot, edge):
        """The panel that gives or takes the height when `slot`'s `edge` moves."""
        children = self._visible_children()
        stretch = self._effective_stretch()
        if slot not in children or stretch is None or stretch is slot:
            return None
        index = children.index(slot)
        side = (
            children[:index] if edge == Gtk.PositionType.TOP else children[index + 1 :]
        )
        return stretch if stretch in side else None

    def begin_resize(self, slot, edge):
        stretch = self._resize_donor(slot, edge)
        heights = dict(self._last_heights)
        if stretch is None or slot not in heights or stretch not in heights:
            return False
        self._resize_state = {
            "slot": slot,
            "edge": edge,
            "stretch": stretch,
            "parent_height": max(1, self.get_allocated_height()),
            "start_heights": heights,
            "heights": dict(heights),
            "start": heights[slot],
            "minimum": slot._minimum_height(),
            "room": max(0, heights[stretch] - self._minimum_height(stretch)),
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
        start_heights = state["start_heights"]
        heights = dict(start_heights)
        heights[slot] = height
        heights[state["stretch"]] = start_heights[state["stretch"]] - (
            height - state["start"]
        )
        state["heights"] = heights
        state["edge"] = edge
        # Not `set_fraction()`: that asks for the size of the whole window to
        # be worked out again, for every move of the pointer, and the stack
        # does not use what the slot asks for while it is being dragged.
        slot._fraction = min(1.0, max(0.0, height / state["parent_height"]))
        self.queue_allocate()

    def commit_resize(self, slot):
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return
        # Only what was dragged is a setting. The stretch panel has what is left.
        if state["heights"][slot] != state["start"]:
            slot._fraction = state["heights"][slot] / state["parent_height"]
            slot._save_fraction()
        self._resize_state = None
        self.queue_resize()

    def cancel_resize(self, slot):
        if self._resize_state is not None and self._resize_state["slot"] is slot:
            self._resize_state = None
            self.queue_resize()
