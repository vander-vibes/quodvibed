# Copyright 2004-2005 Joe Wreschnig, Michael Urman, Iñigo Serna
#           2012 Christoph Reiter
#           2012-2023 Nick Boultbee
#           2017 Uriel Zajaczkovski
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from gi.repository import Gio, Gtk, GObject

from quodlibet import _, qltk
from quodlibet.qltk.notif import StatusBar, TaskController
from quodlibet.qltk.panelslot import PanelStack
from quodlibet.qltk.x import HighlightToggleButton
from quodlibet.util import connect_destroy


class QueueButton(HighlightToggleButton):
    def __init__(self, queue, queue_slot=None):
        # XXX: view-list isn't part of the fdo spec, so fall back t justify..
        gicon = Gio.ThemedIcon.new_from_names(
            [
                "view-list-symbolic",
                "format-justify-fill-symbolic",
                "view-list",
                "format-justify",
            ]
        )
        image = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.SMALL_TOOLBAR)

        super().__init__(image=image)

        self.set_name("ql-queue-button")
        qltk.add_css(
            self,
            """
            #ql-queue-button {
                padding: 0px;
            }
        """,
        )
        self.set_size_request(26, 26)

        self._queue = queue
        self._queue_slot = queue_slot
        self._queue_binding = queue.bind_property(
            "visible", self, "active", GObject.BindingFlags.SYNC_CREATE
        )
        self.connect("toggled", self._on_toggled)

        self._stack = (
            queue_slot.get_parent()
            if queue_slot is not None
            and isinstance(queue_slot.get_parent(), PanelStack)
            else None
        )
        if self._stack is not None:
            connect_destroy(
                self._stack, "layout-changed", self._on_layout_changed
            )
        self._update_interaction()

    def _on_toggled(self, button):
        visible = button.get_active()
        if self._queue_slot is None:
            self._queue.set_visible(visible)
        elif not self._queue_slot.set_panel_visible(visible):
            button.set_active(self._queue.get_visible())

    def _on_layout_changed(self, _stack):
        self._update_interaction()

    def _update_interaction(self):
        stretch = (
            self._stack is not None
            and self._stack.is_stretch(self._queue_slot)
        )
        self.set_sensitive(not stretch)
        self.set_tooltip_text(
            _("The queue cannot be hidden while it is the stretch panel")
            if stretch
            else _("Toggle queue visibility")
        )


class UtilityPanel(Gtk.HBox):
    """A strip of auxiliary controls and status information.

    It is deliberately not called a status bar: the debugger can move it, and
    what it contains may change. It holds the play-order controls, the status
    and task display, and the queue toggle.

    The widgets sit in an inner row with margins. That keeps the padding
    inside the panel, so the Panel Debugger can draw a border around the whole
    panel instead of around an inset child.
    """

    def __init__(self, play_order, queue, queue_slot=None):
        super().__init__()
        self.set_name("ql-utility-panel")
        self.get_style_context().add_class("primary-toolbar")
        qltk.add_css(
            self,
            "#ql-utility-panel { background-color: @theme_bg_color; }",
        )
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row.set_margin_top(1)
        row.set_margin_bottom(4)
        row.set_margin_start(6)
        row.set_margin_end(6)
        self.pack_start(row, True, True, 0)

        row.pack_start(play_order, False, True, 0)
        self.status_bar = StatusBar(TaskController.default_instance)
        row.pack_start(self.status_bar, True, True, 0)
        queue_button = QueueButton(queue, queue_slot)

        row.pack_start(queue_button, False, True, 0)

    # DEPRECATED (backwards compatibility): the old attribute name, kept for
    # code that used ``StatusBarBox.statusbar`` on the main branch.
    @property
    def statusbar(self):
        return self.status_bar


# DEPRECATED (backwards compatibility): the old name, kept so that imports
# such as ``from quodlibet.qltk.panels.status import StatusBarBox`` keep
# working.
StatusBarBox = UtilityPanel
