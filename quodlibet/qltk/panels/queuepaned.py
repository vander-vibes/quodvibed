# Copyright 2004-2005 Joe Wreschnig, Michael Urman, Iñigo Serna
#           2012 Christoph Reiter
#           2012-2023 Nick Boultbee
#           2017 Uriel Zajaczkovski
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from quodlibet import config
from quodlibet.qltk.x import RVPaned


class QueuePaned(RVPaned):
    """Puts the queue (`QueuePanel`) below the rest of the main window.

    The `content` above it and the queue are separated by a handle. Dragging
    that handle pulls the queue out when it is collapsed, and the position of
    the handle is saved while the queue is expanded.
    """

    POSITION_OPTION = "queue_panel_position"
    """In the `memory` config section. Not `queue_position`: that one is
    relative to the song list, which used to be all the space above the queue"""

    def __init__(self, content, queue):
        super().__init__()

        self.pack1(content, resize=True, shrink=False)
        self.pack2(queue, resize=True, shrink=False)

        self.set_relative(config.getfloat("memory", self.POSITION_OPTION, 0.75))
        self.connect("notify::position", self._changed, "memory", self.POSITION_OPTION)

        self._handle_position = self.get_relative()
        queue.connect("notify::visible", self._expand_or)
        queue.connect("notify::expanded", self._expand_or)
        queue.connect("draw", self._check_minimize)

        self.connect("button-press-event", self._on_button_press)
        self.connect("notify", self._moved_pane_handle)

    @property
    def _queue(self):
        return self.get_child2()

    def _on_button_press(self, pane, event):
        # If we start to drag the pane handle while the
        # queue is unexpanded, expand it and move the handle
        # to the bottom, so we can 'drag' the queue out

        if event.window != pane.get_handle_window():
            return False

        if not self._queue.get_expanded():
            self._queue.set_expanded(True)
            pane.set_relative(1.0)
        return False

    def _expand_or(self, widget, prop):
        if self._queue.get_property("expanded"):
            self.set_relative(self._handle_position)

    def _moved_pane_handle(self, widget, prop):
        if self._queue.get_property("expanded"):
            self._handle_position = self.get_relative()

    def _check_minimize(self, *args):
        if not self._queue.get_property("expanded"):
            p_max = self.get_property("max-position")
            p_cur = self.get_property("position")
            if p_max != p_cur:
                self.set_property("position", p_max)

    def _changed(self, widget, event, section, option):
        if self._queue.get_expanded() and self.get_property("position-set"):
            config.set(section, option, str(self.get_relative()))
