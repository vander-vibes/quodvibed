# Copyright 2004-2005 Joe Wreschnig, Michael Urman, Iñigo Serna
#           2012 Christoph Reiter
#           2012-2023 Nick Boultbee
#           2017 Uriel Zajaczkovski
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from quodlibet.qltk.paned import ConfigRVPaned


class SidebarPaned(ConfigRVPaned):
    """Puts the sidebar (`SidebarPanel`) above the rest of the main window.

    The `sidebar` and the `content` below it are separated by a handle, and
    its position is saved. While the sidebar is hidden, the content gets all
    of the room.
    """

    POSITION_OPTION = "sidebar_panel_pos"
    """In the `memory` config section. Not `sidebar_pos`: that one was the
    position of a handle between the browsers and a sidebar beside them"""

    def __init__(self, sidebar, content):
        super().__init__("memory", self.POSITION_OPTION, 0.25)

        # May be smaller than what the sidebar needs, as the pages are
        # arranged for a column and might be tall
        self.pack1(sidebar, resize=True, shrink=True)
        self.pack2(content, resize=True, shrink=False)
