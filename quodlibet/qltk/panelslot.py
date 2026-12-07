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
children and lets each slot resize against flexible panels on the appropriate
side, without relying on a particular panel type.

The slot is deliberately a plain container and not in
`quodlibet.qltk.panels`: the debugger treats every class in that package as a
panel, so it looks for the panel inside the slot instead.
"""

from gi.repository import Gdk, GLib, Gtk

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
    provides handles on both sides so a `PanelStack` can select an edge based
    on its flexible neighbours.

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
        # stack decides how flexible children share unused height.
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

    def _set_available_grips(self, flexible_above, flexible_below):
        for edge, grip in self._grips.items():
            available = (
                flexible_above
                if edge == Gtk.PositionType.TOP
                else flexible_below
            )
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

        # A panel's own minimum can be much larger than its intended share
        # (for example, a queue's scrollable list). The slot is responsible
        # for constraining it; returning the panel's minimum here defeats that.
        height = max(self._minimum_height(), height)
        return height, height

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
    """Allocates a movable stack and shares spare height among flexible panels.

    A flexible slot resizes against any sibling on the side of its grip. Other
    slots resize against flexible siblings on that side. Multiple flexible
    siblings share a transfer according to their current flex weights.
    """

    CONFIG_SECTION = "memory"

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._flexible = {}
        self._weights = {}
        self._last_heights = {}
        self._last_bases = {}
        self._resize_state = None

    @staticmethod
    def _panel_name(widget):
        panel = widget.panel if isinstance(widget, PanelSlot) else widget
        return type(panel).__name__.lower()

    @classmethod
    def _flex_option(cls, widget):
        return f"panel_flexible_{cls._panel_name(widget)}"

    @classmethod
    def _weight_option(cls, widget):
        return f"panel_flex_weight_{cls._panel_name(widget)}"

    def register_panel(self, widget, flexible=False):
        """Register a direct child with its default flex preference."""
        option = self._flex_option(widget)
        if config.has_option(self.CONFIG_SECTION, option):
            flexible = config.getboolean(self.CONFIG_SECTION, option)
        self._flexible[widget] = bool(flexible)
        weight_option = self._weight_option(widget)
        self._weights[widget] = max(
            0.001,
            config.getfloat(self.CONFIG_SECTION, weight_option, 1.0),
        )
        widget.connect("notify::visible", self._on_child_changed)
        widget.connect("child-notify::position", self._on_child_changed)
        if isinstance(widget, PanelSlot) and widget.panel.find_property("expanded"):
            widget.panel.connect("notify::expanded", self._on_child_changed)
        self._update_grips()
        self.queue_resize()

    def is_flexible(self, widget):
        return self._flexible.get(widget, False)

    def _is_flex_active(self, widget):
        return self.is_flexible(widget) and (
            not isinstance(widget, PanelSlot)
            or not callable(widget._share_wanted)
            or widget._wants_share()
        )

    def set_flexible(self, widget, flexible):
        """Change and persist whether a panel absorbs spare stack height."""
        if widget not in self._flexible:
            raise ValueError("Widget is not registered in this panel stack")
        self._resize_state = None
        flexible = bool(flexible)
        self._flexible[widget] = flexible
        config.set(self.CONFIG_SECTION, self._flex_option(widget), str(flexible))
        if flexible and self._weights.get(widget, 0) <= 0:
            self._weights[widget] = 1.0
        self._update_grips()
        self.queue_resize()

    def reorder_child(self, child, position):
        self._resize_state = None
        super().reorder_child(child, position)
        self._update_grips()
        self.queue_resize()

    def _on_child_changed(self, _widget, _pspec):
        self._resize_state = None
        self._update_grips()
        self.queue_resize()

    def _update_grips(self):
        children = self.get_children()
        visible = [item for item in children if item.get_visible()]
        for child in children:
            if not isinstance(child, PanelSlot):
                continue
            if child not in visible:
                child._set_available_grips(False, False)
                continue
            position = visible.index(child)
            flexible_above = any(
                self._is_flex_active(item) for item in visible[:position]
            )
            flexible_below = any(
                self._is_flex_active(item) for item in visible[position + 1 :]
            )
            if self._is_flex_active(child):
                flexible_above = position > 0
                flexible_below = position + 1 < len(visible)
            if position > 0 and self._is_flex_active(visible[position - 1]):
                if not self._is_flex_active(child):
                    flexible_above = False
            if position + 1 < len(visible) and self._is_flex_active(
                visible[position + 1]
            ):
                flexible_below = False
            child._set_available_grips(flexible_above, flexible_below)

    def _visible_children(self):
        return [child for child in self.get_children() if child.get_visible()]

    @staticmethod
    def _minimum_height(child):
        if isinstance(child, PanelSlot):
            return child._minimum_height()
        minimum, _natural = child.get_preferred_height()
        return minimum

    def _base_heights(self, children, parent_height):
        bases = {}
        minimums = {}
        for child in children:
            minimum = self._minimum_height(child)
            minimums[child] = minimum
            if isinstance(child, PanelSlot):
                if child._wants_share():
                    bases[child] = _preferred_share_height(
                        parent_height, child._fraction, minimum
                    )
                elif self._is_flex_active(child):
                    bases[child] = minimum
                else:
                    bases[child] = child._natural_height()
            else:
                minimum_height, natural_height = child.get_preferred_height()
                bases[child] = (
                    minimum_height
                    if self.is_flexible(child)
                    else natural_height
                )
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
        ranked = sorted(
            items, key=lambda item: raw[item] - shares[item], reverse=True
        )
        for item in ranked[:remainder]:
            shares[item] += 1
        return shares

    def _layout_heights(self, children, available, parent_height):
        bases, minimums = self._base_heights(children, parent_height)
        heights = dict(bases)
        overflow = max(0, sum(heights.values()) - available)
        shrinkable = [
            child for child in children if heights[child] > minimums[child]
        ]
        while overflow and shrinkable:
            capacity = {child: heights[child] - minimums[child] for child in shrinkable}
            total_capacity = sum(capacity.values())
            reduction = min(overflow, total_capacity)
            shares = self._distribute(reduction, shrinkable, capacity)
            for child, share in shares.items():
                heights[child] -= share
            overflow -= reduction
            shrinkable = [
                child for child in shrinkable if heights[child] > minimums[child]
            ]

        spare = max(0, available - sum(heights.values()))
        flexible = [child for child in children if self._is_flex_active(child)]
        if spare and flexible:
            weights = {
                child: self._weights.get(child, 1.0) for child in flexible
            }
            shares = self._distribute(spare, flexible, weights)
            for child, share in shares.items():
                heights[child] += share
        return heights, bases, minimums

    def do_size_allocate(self, allocation):
        self._update_grips()
        Gtk.Box.do_size_allocate(self, allocation)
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
            heights = dict(state["heights"])
            bases, _minimums = self._base_heights(children, parent_height)
        else:
            if state is not None:
                self._resize_state = None
            heights, bases, _minimums = self._layout_heights(
                children, available, parent_height
            )
        self._last_heights = heights
        self._last_bases = bases

        cursor = allocation.y + border
        for child in children:
            cursor += child.get_margin_top()
            allocated = child.get_allocation()
            child_allocation = Gdk.Rectangle()
            child_allocation.x = allocated.x
            child_allocation.y = cursor
            child_allocation.width = allocated.width
            child_allocation.height = heights[child]
            child.size_allocate(child_allocation)
            cursor += heights[child] + child.get_margin_bottom() + spacing

    def _resize_donors(self, slot, edge):
        children = self._visible_children()
        if slot not in children:
            return []
        index = children.index(slot)
        candidates = (
            children[:index]
            if edge == Gtk.PositionType.TOP
            else children[index + 1 :]
        )
        if self._is_flex_active(slot):
            return candidates
        return [child for child in candidates if self._is_flex_active(child)]

    def begin_resize(self, slot, edge):
        donors = self._resize_donors(slot, edge)
        if not donors:
            return False
        heights = dict(self._last_heights)
        if slot not in heights:
            return False
        allocation = self.get_allocation()
        self._resize_state = {
            "slot": slot,
            "edge": edge,
            "parent_height": max(1, allocation.height),
            "start_heights": heights,
            "heights": dict(heights),
            "start": heights[slot],
            "donors": donors,
            "minimums": {
                child: self._minimum_height(child) for child in [slot, *donors]
            },
        }
        return True

    def resize_limit(self, slot):
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return slot._minimum_height()
        capacity = sum(
            state["start_heights"][child] - state["minimums"][child]
            for child in state["donors"]
        )
        return state["start"] + max(0, capacity)

    def resize_slot(self, slot, edge, requested_height):
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return
        requested_height = int(requested_height)
        minimum = state["minimums"][slot]
        maximum = self.resize_limit(slot)
        height = min(maximum, max(minimum, requested_height))
        delta = height - state["start"]
        start_heights = state["start_heights"]
        resized = dict(start_heights)
        resized[slot] = height
        donors = state["donors"]
        if delta > 0:
            capacity = {
                child: start_heights[child] - state["minimums"][child]
                for child in donors
            }
            shares = self._distribute(delta, donors, capacity)
            for child, share in shares.items():
                resized[child] -= share
        elif delta < 0:
            weights = {
                child: self._weights.get(child, 1.0) for child in donors
            }
            shares = self._distribute(-delta, donors, weights)
            for child, share in shares.items():
                resized[child] += share

        state["heights"] = resized
        state["edge"] = edge
        slot.set_fraction(height / state["parent_height"], save=False)
        self.queue_allocate()

    def commit_resize(self, slot):
        state = self._resize_state
        if state is None or state["slot"] is not slot:
            return
        children = self._visible_children()
        parent_height = state["parent_height"]
        bases, _minimums = self._base_heights(children, parent_height)
        for child in children:
            if (
                isinstance(child, PanelSlot)
                and state["heights"][child] != state["start_heights"][child]
            ):
                child._fraction = state["heights"][child] / parent_height
                child._save_fraction()
        for child in children:
            if self._is_flex_active(child):
                if (
                    isinstance(child, PanelSlot)
                    and child._wants_share()
                    and state["heights"][child] < bases[child]
                ):
                    child._fraction = (
                        state["heights"][child] / parent_height
                    )
                    child._save_fraction()
                    bases[child] = state["heights"][child]
                self._weights[child] = max(
                    0.001, state["heights"].get(child, bases[child]) - bases[child]
                )
                config.set(
                    self.CONFIG_SECTION,
                    self._weight_option(child),
                    str(self._weights[child]),
                )
        self._resize_state = None
        self.queue_resize()

    def cancel_resize(self, slot):
        if self._resize_state is not None and self._resize_state["slot"] is slot:
            self._resize_state = None
            self.queue_resize()

