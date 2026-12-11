# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from gi.repository import Gtk

from quodlibet.qltk.resizehold import WidthHold
from tests import TestCase


class _Widget(Gtk.Box):
    mapped = True

    def get_mapped(self):
        return self.mapped


class TWidthHold(TestCase):
    def setUp(self):
        self.widget = _Widget()
        self.hold = WidthHold(self.widget, settle_ms=60000)

    def tearDown(self):
        self.widget.destroy()

    def test_first_change_applies_at_once(self):
        assert self.hold.width_for(500) == 500
        assert not self.hold.holding

    def test_following_changes_are_held(self):
        self.hold.width_for(500)
        assert self.hold.width_for(510) == 500
        assert self.hold.width_for(490) == 500
        assert self.hold.holding

    def test_applies_once_settled(self):
        self.hold.width_for(500)
        self.hold.width_for(510)
        self.hold._cancel()
        self.hold._on_settled()
        assert self.hold.width_for(510) == 510
        assert not self.hold.holding

    def test_not_held_while_unmapped(self):
        self.widget.mapped = False
        assert self.hold.width_for(500) == 500
        assert self.hold.width_for(600) == 600
