# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""Names the main window had before its panels were split up.

Everything that only exists for old code (plugins written for the previous
main window) lives in this module and nowhere else, so that it is easy to tell
apart from the current code. Nothing in Quod Libet itself may use these names.
Delete this module, and `LegacyMainWindowMixin` from the bases of
`QuodLibetWindow`, once they are no longer wanted.

Each old name warns with a `DeprecationWarning` and names its replacement.
Old names that have no replacement (`add_sidebar_to_layout()`: the layout is
done by the panel slots now) are not provided.
"""

import warnings


def _renamed(old: str, new: str) -> property:
    """A read-only attribute `old` that gives `self.<new>`"""

    def getter(self):
        _warn(old, new)
        return getattr(self, new)

    getter.__doc__ = f"Deprecated: use `{new}`."
    return property(getter)


def _warn(old: str, new: str):
    warnings.warn(
        f"`{old}` is deprecated, use `{new}`", DeprecationWarning, stacklevel=3
    )


class LegacyMainWindowMixin:
    """Deprecated aliases for the attributes of the main window."""

    qexpander = _renamed("qexpander", "queue_panel")
    side_book = _renamed("side_book", "sidebar_panel")
    top_bar = _renamed("top_bar", "playback_panel")
    statusbar = _renamed("statusbar", "status_bar")

    @property
    def side_book_empty(self) -> bool:
        """Deprecated: use `sidebar_panel.empty`."""
        _warn("side_book_empty", "sidebar_panel.empty")
        return self.sidebar_panel.empty

    def hide_side_book(self):
        """Deprecated: use `sidebar_panel.hide()`."""
        _warn("hide_side_book()", "sidebar_panel.hide()")
        self.sidebar_panel.hide()
