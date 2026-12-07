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
from quodlibet.qltk.queue import QueueExpander


class QueuePanel(QueueExpander):
    """The play queue, as it is shown in the main window.

    This is a `QueueExpander` that also looks after what the main window used
    to do for it: whether it is shown is saved in the config (`memory`,
    `queue`), and it stays hidden when `show_all()` is called on a parent.

    Where the panel is placed, and how much room it gets, is up to the main
    window: it packs the panel in a `PanelSlot`.
    """

    def __init__(self, library, player):
        super().__init__(library, player)

        # Not revealed by a `show_all()` further up; the setting decides
        self.set_no_show_all(True)
        self.set_visible(config.getboolean("memory", "queue"))

        # Connected only now, so that setting the initial state isn't saved
        self.connect("notify::visible", self._on_visible_changed)

    def _on_visible_changed(self, panel, param):
        config.set("memory", "queue", str(self.get_visible()))
