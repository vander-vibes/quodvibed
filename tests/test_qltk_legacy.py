# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import warnings
from types import SimpleNamespace

from quodlibet.qltk.legacy import LegacyMainWindowMixin
from tests import TestCase


class _Window(LegacyMainWindowMixin):
    def __init__(self):
        self.queue_panel = object()
        self.playback_panel = object()
        self.status_bar = object()
        self.sidebar_panel = SimpleNamespace(empty=True, hide=lambda: self.hidden())
        self.hid = False

    def hidden(self):
        self.hid = True


class TLegacyMainWindowMixin(TestCase):
    def setUp(self):
        self.window = _Window()

    def test_old_names_give_the_new_widgets(self):
        window = self.window
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            assert window.qexpander is window.queue_panel
            assert window.top_bar is window.playback_panel
            assert window.statusbar is window.status_bar
            assert window.side_book is window.sidebar_panel
            assert window.side_book_empty is True
            window.hide_side_book()
        assert window.hid

    def test_old_names_warn_with_the_replacement(self):
        for old, new in [
            ("qexpander", "queue_panel"),
            ("side_book", "sidebar_panel"),
            ("top_bar", "playback_panel"),
            ("statusbar", "status_bar"),
            ("side_book_empty", "sidebar_panel.empty"),
        ]:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                getattr(self.window, old)
            assert len(caught) == 1, old
            assert caught[0].category is DeprecationWarning
            assert new in str(caught[0].message), old

    def test_the_warning_points_at_the_caller(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            _ = self.window.qexpander
        assert caught[0].filename == __file__

    def test_old_names_are_read_only(self):
        with self.assertRaises(AttributeError):
            self.window.qexpander = object()
