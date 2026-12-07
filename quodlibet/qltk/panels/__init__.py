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

from importlib import import_module

# Canonical names. Every panel uses the ``*Panel`` suffix.
_EXPORTS = {
    "BrowserPanel": "quodlibet.qltk.panels.browserpanel",
    "PlaybackPanel": "quodlibet.qltk.panels.toolbar",
    "UtilityPanel": "quodlibet.qltk.panels.status",
    "QueuePanel": "quodlibet.qltk.panels.queuepanel",
    "SidebarPanel": "quodlibet.qltk.panels.sidebarpanel",
}

# DEPRECATED (backwards compatibility): the names used before the panels were
# named after their role. They resolve to the same classes, so isinstance()
# checks and imports keep working.
_ALIASES = {
    "TopBar": "PlaybackPanel",
    "StatusBarBox": "UtilityPanel",
}

__all__ = list(_EXPORTS) + list(_ALIASES)


def __getattr__(name):
    canonical = _ALIASES.get(name, name)
    try:
        module = import_module(_EXPORTS[canonical])
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    return getattr(module, canonical)
