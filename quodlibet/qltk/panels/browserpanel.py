# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from gi.repository import Gtk

from quodlibet.qltk.resizehold import WidthHold
from quodlibet.qltk.x import Align


class BrowserPanel(Gtk.Frame):
    """The active browser and song list, packed by the selected browser."""

    def __init__(self):
        super().__init__()
        self.set_shadow_type(Gtk.ShadowType.NONE)
        self._contents = Align(top=3, bottom=3)
        Gtk.Frame.add(self, self._contents)
        self._width_hold = WidthHold(self)

    def do_size_allocate(self, allocation):
        Gtk.Frame.do_size_allocate(self, self._width_hold.allocation_for(allocation))

    def add(self, widget):
        self._contents.add(widget)
