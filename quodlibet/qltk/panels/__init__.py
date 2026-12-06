# Copyright 2004-2005 Joe Wreschnig, Michael Urman, Iñigo Serna
#           2012 Christoph Reiter
#           2012-2023 Nick Boultbee
#           2017 Uriel Zajaczkovski
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from importlib import import_module

_EXPORTS = {
    "TopBar": "quodlibet.qltk.panels.toolbar",
    "StatusBarBox": "quodlibet.qltk.panels.status",
    "QueuePaned": "quodlibet.qltk.panels.queuepaned",
    "QueuePanel": "quodlibet.qltk.panels.queuepanel",
    "SidebarPaned": "quodlibet.qltk.panels.sidebarpaned",
    "SidebarPanel": "quodlibet.qltk.panels.sidebarpanel",
}
__all__ = list(_EXPORTS)


def __getattr__(name):
    try:
        module = import_module(_EXPORTS[name])
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    return getattr(module, name)
