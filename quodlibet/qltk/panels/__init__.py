# Copyright 2004-2005 Joe Wreschnig, Michael Urman, Iñigo Serna
#           2012 Christoph Reiter
#           2012-2023 Nick Boultbee
#           2017 Uriel Zajaczkovski
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""The panels of the main window.

A panel is a top-level part of the window that the Panel Debugger can find,
hide, draw a border around, and move. Panels live in this package and are
named ``*Panel`` after their role, not after where they happen to be shown:
the playback panel is still called that when the debugger moves it to the
bottom, and the utility panel is not tied to displaying a status.

Layout wrappers (``PanelSlot``) deliberately live outside this package. The
debugger treats every class defined in here as a panel.
"""

from quodlibet.qltk.panels.browserpanel import BrowserPanel
from quodlibet.qltk.panels.queuepanel import QueuePanel
from quodlibet.qltk.panels.sidebarpanel import SidebarPanel
from quodlibet.qltk.panels.status import UtilityPanel
from quodlibet.qltk.panels.toolbar import PlaybackPanel

__all__ = [
    "BrowserPanel",
    "PlaybackPanel",
    "QueuePanel",
    "SidebarPanel",
    "UtilityPanel",
]
