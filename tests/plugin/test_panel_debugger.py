# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import time

from gi.repository import Gtk

from quodlibet import app, config, player
from quodlibet.library import SongFileLibrary, SongLibrarian
from quodlibet.qltk.notif import TaskController
from quodlibet.qltk.quodlibetwindow import QuodLibetWindow
from tests import destroy_fake_app, init_fake_app, run_gtk_loop
from tests.plugin import PluginTestCase


class TPanelDebugger(PluginTestCase):
    def setUp(self):
        self.mod = self.modules["PanelDebugger"]
        config.init()
        init_fake_app()
        TaskController.default_instance = TaskController()

        self.library = SongFileLibrary()
        self.library.librarian = SongLibrarian()
        self.player = player.init_player("nullbe", self.library.librarian)
        self.window = QuodLibetWindow(self.library, self.player, headless=True)
        app.window = self.window

        self.plugin = self.plugins["PanelDebugger"].cls()
        self.plugin.enabled()

    def tearDown(self):
        self.plugin.disabled()
        self.window.destroy()
        if SongFileLibrary.librarian:
            SongFileLibrary.librarian.destroy()
            SongFileLibrary.librarian = None
        QuodLibetWindow.windows.clear()
        destroy_fake_app()
        config.quit()

    def _entries(self):
        return self.mod.find_entries(self.window)

    def _titles(self):
        return [e.title for e in self._entries()]

    def _ys(self):
        """Where the entries are in the window, from the top"""
        # Time is needed for the layout to be updated after a change
        for _i in range(25):
            run_gtk_loop()
            time.sleep(0.01)
        return [
            e.container.translate_coordinates(self.window, 0, 0)[1]
            for e in self._entries()
        ]

    def _entry(self, title):
        return [e for e in self._entries() if e.title == title][0]

    def _queue_paned(self):
        return self.window.qexpander.get_parent()

    def _show_queue(self):
        self.window.qexpander.set_visible(True)
        self.window.show_all()
        run_gtk_loop()

    def _sidebar_paned(self):
        return self.window.side_book.get_parent()

    def _show_panels(self):
        """Everything shown, to be able to look at where things are"""
        self.window.add_sidebar(Gtk.Label(label="a page"), "Page")
        self._show_queue()

    # --- what is found

    def test_order_follows_the_ui(self):
        titles = self._titles()
        assert titles[0] == "TopBar"
        assert titles[1] == "SidebarPanel"
        assert titles[2].startswith("Main content")
        assert titles[3:] == ["QueuePanel", "StatusBarBox"]

    def test_entries_are_in_screen_order(self):
        self._show_panels()
        ys = self._ys()
        assert ys == sorted(ys)
        assert len(set(ys)) == len(ys)

    def test_content_block_is_a_placeholder(self):
        entries = self._entries()
        placeholder = entries[2]
        assert not placeholder.is_panel
        assert placeholder.widget is self._queue_paned().get_child1()
        assert [e.is_panel for e in entries] == [True, True, False, True, True]

    def test_looks_inside_the_paneds(self):
        sidebar_paned = self._sidebar_paned()
        queue_paned = self._queue_paned()
        assert queue_paned is sidebar_paned.get_child2()
        for title in ("QueuePaned", "SidebarPaned"):
            assert title not in self._titles()
        _top, sidebar, content, queue, _status = self._entries()
        assert sidebar.container is sidebar_paned.get_child1()
        assert sidebar.widget is self.window.side_book
        assert content.container is queue_paned.get_child1()
        assert queue.container is queue_paned.get_child2()
        assert queue.widget is self.window.qexpander

    def test_places(self):
        top, sidebar, content, queue, status = self._entries()
        assert sidebar.slot is content.slot is queue.slot is self._sidebar_paned()
        assert top.slot is top.container
        # wrapped in an Align, which is what is hidden and moved
        assert status.slot is status.container
        assert status.widget is not status.container
        entries = (top, sidebar, content, queue, status)
        assert [e.movable for e in entries] == [True, False, False, False, True]

    # --- hiding

    def test_hide_and_show(self):
        top = self._entries()[0]
        assert top.container.get_visible()
        self.mod.set_shown(top, False)
        assert not top.container.get_visible()
        # A `show_all()` further up must not bring it back
        self.window.get_child().show_all()
        assert not top.container.get_visible()
        self.mod.set_shown(top, True)
        assert top.container.get_visible()
        assert not top.container.get_no_show_all()

    def test_hide_status_bar_hides_its_wrapper(self):
        status = self._entries()[-1]
        assert status.container is not status.widget  # wrapped in an Align
        self.mod.set_shown(status, False)
        assert not status.container.get_visible()

    def test_hiding_twice_does_nothing(self):
        top = self._entries()[0]
        self.mod.set_shown(top, False)
        self.mod.set_shown(top, False)
        self.mod.set_shown(top, True)
        assert top.container.get_visible()
        assert not self.mod.has_marks(top)

    def test_hide_the_queue(self):
        self._show_queue()
        queue = self._entry("QueuePanel")
        self.mod.set_shown(queue, False)
        assert not self.window.qexpander.get_visible()
        self.mod.set_shown(queue, True)
        assert self.window.qexpander.get_visible()
        # It had this on from the start, and must keep it: a `show_all()`
        # would reveal the queue when it has been turned off otherwise
        assert queue.container.get_no_show_all()
        assert not self.mod.has_marks(queue)

    def test_hiding_the_queue_is_its_own_setting(self):
        """The one thing that is saved, as it is the queue's own switch"""
        self._show_queue()
        queue = self._entry("QueuePanel")
        self.mod.set_shown(queue, False)
        assert not config.getboolean("memory", "queue")

    def test_disable_brings_back_a_hidden_queue(self):
        self._show_queue()
        self.mod.set_shown(self._entry("QueuePanel"), False)
        self.plugin.disabled()
        assert self.window.qexpander.get_visible()
        assert config.getboolean("memory", "queue")
        assert self.window.qexpander.get_no_show_all()
        self.plugin.enabled()

    def test_disable_hides_a_queue_it_showed(self):
        """The queue is off to begin with: it must be off in the end, too"""
        self.window.qexpander.set_visible(False)
        queue = self._entry("QueuePanel")
        self.mod.set_shown(queue, True)
        assert self.window.qexpander.get_visible()
        self.plugin.disabled()
        assert not self.window.qexpander.get_visible()
        assert not config.getboolean("memory", "queue")
        self.plugin.enabled()

    def test_showing_the_queue_again_forgets_it(self):
        self.window.qexpander.set_visible(False)
        queue = self._entry("QueuePanel")
        self.mod.set_shown(queue, True)
        self.mod.set_shown(queue, False)
        assert not self.window.qexpander.get_visible()
        assert not self.mod.has_marks(queue)

    def test_the_sidebar_is_hidden_to_begin_with(self):
        sidebar = self._entry("SidebarPanel")
        assert not sidebar.container.get_visible()
        assert sidebar.container.get_no_show_all()

    def test_show_the_empty_sidebar_and_undo(self):
        sidebar = self._entry("SidebarPanel")
        self.mod.set_shown(sidebar, True)
        assert self.window.side_book.get_visible()
        self.plugin.disabled()
        assert not self.window.side_book.get_visible()
        assert self.window.side_book.get_no_show_all()
        assert not self.mod.has_marks(sidebar)
        self.plugin.enabled()

    def test_hide_the_sidebar_with_a_page(self):
        page = self.window.add_sidebar(Gtk.Label(label="a page"), "Page")
        sidebar = self._entry("SidebarPanel")
        assert self.window.side_book.get_visible()
        self.mod.set_shown(sidebar, False)
        assert not self.window.side_book.get_visible()
        # Another page must not be hidden too, nor must it stay hidden
        self.mod.set_shown(sidebar, True)
        assert self.window.side_book.get_visible()
        assert self.window.side_book.get_no_show_all()
        assert not self.mod.has_marks(sidebar)
        self.window.remove_sidebar(page)
        assert not self.window.side_book.get_visible()

    # --- borders

    def test_border(self):
        top = self._entries()[0]
        assert not self.mod.has_border(top)
        self.mod.set_border(top, True)
        assert self.mod.has_border(top)
        self.mod.set_border(top, False)
        assert not self.mod.has_border(top)

    def test_border_around_the_queue(self):
        queue = self._entry("QueuePanel")
        self.mod.set_border(queue, True)
        assert self.mod.has_border(queue)
        assert self.mod._has_class(self.window.qexpander, self.mod.BORDER_CLASS)

    def test_disable_undoes_everything(self):
        top, _sidebar, _content, queue, status = self._entries()
        self.mod.set_border(top, True)
        self.mod.set_border(queue, True)
        self.mod.set_border(status, True)
        self.mod.set_shown(status, False)

        self.plugin.disabled()

        for entry in (top, queue, status):
            assert not self.mod.has_border(entry)
        assert status.container.get_visible()
        assert not status.container.get_no_show_all()
        # and is harmless to repeat
        self.plugin.disabled()
        self.plugin.enabled()

    # --- moving

    def test_move_down(self):
        self._show_panels()
        top = self._entries()[0]
        assert self.mod.move(self.window, top, 1)
        # past the sidebar, the content and the queue, as they come together
        titles = self._titles()
        assert titles[0] == "SidebarPanel"
        assert titles[1].startswith("Main content")
        assert titles[2:] == ["QueuePanel", "TopBar", "StatusBarBox"]
        ys = self._ys()
        assert ys == sorted(ys)

    def test_move_top_bar_under_status_bar(self):
        self._show_panels()
        top = self._entries()[0]
        assert self.mod.move(self.window, top, 1)
        assert self.mod.move(self.window, top, 1)
        assert not self.mod.move(self.window, top, 1)  # the end
        assert self._titles()[3:] == ["StatusBarBox", "TopBar"]
        ys = self._ys()
        assert ys == sorted(ys)

    def test_swap_top_bar_and_status_bar(self):
        self._show_panels()
        top, *_middle, status = self._entries()
        self.mod.move(self.window, top, 1)
        self.mod.move(self.window, top, 1)
        self.mod.move(self.window, status, -1)
        titles = self._titles()
        assert titles[0] == "StatusBarBox"
        assert titles[1] == "SidebarPanel"
        assert titles[2].startswith("Main content")
        assert titles[3:] == ["QueuePanel", "TopBar"]
        ys = self._ys()
        assert ys == sorted(ys)

    def test_move_up(self):
        self._show_panels()
        status = self._entries()[-1]
        assert self.mod.move(self.window, status, -1)
        titles = self._titles()
        assert titles[:3] == ["TopBar", "StatusBarBox", "SidebarPanel"]
        assert titles[3].startswith("Main content")
        assert titles[4] == "QueuePanel"
        ys = self._ys()
        assert ys == sorted(ys)

    def test_cant_move_past_the_ends(self):
        top, *_middle, status = self._entries()
        assert not self.mod.can_move(self.window, top, -1)
        assert not self.mod.move(self.window, top, -1)
        assert not self.mod.can_move(self.window, status, 1)
        assert not self.mod.move(self.window, status, 1)
        assert self.mod.can_move(self.window, top, 1)
        assert not self.mod.has_moved()

    def test_what_shares_a_place_cant_be_moved(self):
        _top, sidebar, content, queue, _status = self._entries()
        before = self.window.get_child().get_children()
        for entry in (sidebar, content, queue):
            for offset in (-1, 1):
                assert not self.mod.can_move(self.window, entry, offset)
                assert not self.mod.move(self.window, entry, offset)
        assert not self.mod.has_moved()
        assert self.window.get_child().get_children() == before

    def test_moving_keeps_the_panels_together(self):
        sidebar_paned = self._sidebar_paned()
        queue_paned = self._queue_paned()
        content = self._entry("Main content (browsers)").widget
        self.mod.move(self.window, self._entries()[0], 1)
        assert self._sidebar_paned() is sidebar_paned
        assert self._queue_paned() is queue_paned
        assert sidebar_paned.get_child1() is self.window.side_book
        assert sidebar_paned.get_child2() is queue_paned
        assert queue_paned.get_child1() is content
        assert queue_paned.get_child2() is self.window.qexpander

    def test_menu_bar_stays_on_top(self):
        root = self.window.get_child()
        menubar = root.get_children()[0]
        top = self._entries()[0]
        assert not self.mod.move(self.window, top, -1)
        self.mod.move(self.window, top, 1)
        assert root.get_children()[0] is menubar

    def test_moving_keeps_hidden_and_border_state(self):
        top = self._entries()[0]
        self.mod.set_border(top, True)
        self.mod.set_shown(top, False)
        self.mod.move(self.window, top, 1)
        top = self._entry("TopBar")
        assert self.mod.has_border(top)
        assert not top.container.get_visible()

    def test_restore_order(self):
        before = self.window.get_child().get_children()
        top = self._entries()[0]
        self.mod.move(self.window, top, 1)
        self.mod.move(self.window, top, 1)
        assert self.mod.has_moved()
        self.mod.restore_order(self.window)
        assert not self.mod.has_moved()
        assert self.window.get_child().get_children() == before

    def test_disable_restores_order(self):
        before = self.window.get_child().get_children()
        self.mod.move(self.window, self._entries()[0], 1)
        self.plugin.disabled()
        assert self.window.get_child().get_children() == before
        assert not self.mod.has_moved()

    def test_disable_after_window_is_gone(self):
        self.mod.move(self.window, self._entries()[0], 1)
        app.window = None
        self.plugin.disabled()  # nothing to restore, and no error
        assert not self.mod.has_moved()
        app.window = self.window

    # --- the preferences

    def _cells(self, grid, row):
        return [
            c
            for c in grid.get_children()
            if grid.child_get_property(c, "top-attach") == row
        ]

    def _move_buttons(self, grid, row):
        for cell in self._cells(grid, row):
            if grid.child_get_property(cell, "left-attach") == 4:
                return cell.get_children()
        return []

    def _row_titles(self, grid):
        return {
            grid.child_get_property(c, "top-attach"): c.get_text()
            for c in grid.get_children()
            if isinstance(c, Gtk.Label)
            and grid.child_get_property(c, "left-attach") == 1
            and grid.child_get_property(c, "top-attach") > 0
        }

    def test_preferences(self):
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table
        assert isinstance(grid, Gtk.Grid)
        # header + five rows
        rows = {grid.child_get_property(c, "top-attach") for c in grid.get_children()}
        assert rows == {0, 1, 2, 3, 4, 5}
        titles = self._row_titles(grid)
        assert titles[1] == "TopBar"
        assert titles[2] == "SidebarPanel"
        assert titles[3].startswith("Main content")
        assert [titles[4], titles[5]] == ["QueuePanel", "StatusBarBox"]
        # the placeholder (row 3) has no check buttons, nor buttons at all
        cells = self._cells(grid, 3)
        assert not any(isinstance(c, (Gtk.CheckButton, Gtk.Button)) for c in cells)
        # but the panels have two check buttons each
        for row in (1, 2, 4, 5):
            checks = [
                c for c in self._cells(grid, row) if isinstance(c, Gtk.CheckButton)
            ]
            assert len(checks) == 2
        prefs.destroy()

    def test_preferences_toggles_work(self):
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table
        top = self._entries()[0]

        def checks(row):
            cells = [
                c for c in self._cells(grid, row) if isinstance(c, Gtk.CheckButton)
            ]
            return sorted(
                cells, key=lambda c: grid.child_get_property(c, "left-attach")
            )

        visible, border = checks(1)
        assert visible.get_active()
        assert not border.get_active()
        border.set_active(True)
        assert self.mod.has_border(top)
        visible.set_active(False)
        assert not top.container.get_visible()

        # the sidebar (row 2) and the queue (row 4) are hidden to begin with
        for row, panel in [(2, self.window.side_book), (4, self.window.qexpander)]:
            panel_visible, panel_border = checks(row)
            assert not panel_visible.get_active()
            panel_visible.set_active(True)
            assert panel.get_visible()
            panel_border.set_active(True)
            assert self._has_border(panel)
        prefs.destroy()

    def _has_border(self, widget):
        return self.mod._has_class(widget, self.mod.BORDER_CLASS)

    def test_preferences_move_buttons(self):
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table

        # the placeholder gets none, the panels get "up" and "down"
        assert self._move_buttons(grid, 3) == []
        up, down = self._move_buttons(grid, 1)
        assert not up.get_sensitive()  # first
        assert down.get_sensitive()
        up, down = self._move_buttons(grid, 5)
        assert up.get_sensitive()
        assert not down.get_sensitive()  # last
        # the sidebar and the queue share their place with the content: can't
        # be moved, and say why
        for row in (2, 4):
            up, down = self._move_buttons(grid, row)
            assert not up.get_sensitive()
            assert not down.get_sensitive()
            assert "shares its place" in up.get_tooltip_text()
        prefs.destroy()

    def test_preferences_move_rebuilds_list(self):
        prefs = self.plugin.PluginPreferences(None)
        assert not prefs._restore.get_sensitive()
        _up, down = self._move_buttons(prefs._table, 1)
        down.clicked()

        assert self._titles()[3:] == ["TopBar", "StatusBarBox"]
        grid = prefs._table  # a new one
        titles = self._row_titles(grid)
        assert titles[1] == "SidebarPanel"
        assert titles[2].startswith("Main content")
        assert [titles[3], titles[4], titles[5]] == [
            "QueuePanel",
            "TopBar",
            "StatusBarBox",
        ]
        # TopBar is in the middle of the places now: it can go both ways
        up, down = self._move_buttons(grid, 4)
        assert up.get_sensitive()
        assert down.get_sensitive()
        prefs.destroy()

    def test_preferences_restore_button(self):
        prefs = self.plugin.PluginPreferences(None)
        before = self.window.get_child().get_children()
        _up, down = self._move_buttons(prefs._table, 1)
        down.clicked()
        assert prefs._restore.get_sensitive()
        prefs._restore.clicked()
        assert self.window.get_child().get_children() == before
        assert not prefs._restore.get_sensitive()
        prefs.destroy()

    def test_preferences_follow_enabled_state(self):
        prefs = self.plugin.PluginPreferences(None)
        assert prefs._body.get_sensitive()
        self.plugin.disabled()
        assert not prefs._body.get_sensitive()
        assert prefs._hint.get_visible()
        self.plugin.enabled()
        assert prefs._body.get_sensitive()
        assert not prefs._hint.get_visible()
        prefs.destroy()

    def test_preferences_without_window(self):
        app.window = None
        prefs = self.plugin.PluginPreferences(None)
        assert isinstance(prefs._table, Gtk.Label)
        prefs.destroy()
        app.window = self.window


class TPanelDebuggerHelpers(PluginTestCase):
    def setUp(self):
        self.mod = self.modules["PanelDebugger"]

    def test_box_children_are_in_screen_order(self):
        """`find_entries()` relies on this, also with a mix of pack_*()"""
        win = Gtk.Window()
        box = Gtk.VBox()
        win.add(box)
        labels = [Gtk.Label(label=x) for x in "abcd"]
        box.pack_start(labels[0], False, True, 0)
        box.pack_end(labels[1], False, True, 0)
        box.pack_start(labels[2], False, True, 0)
        box.pack_end(labels[3], False, True, 0)
        win.show_all()
        run_gtk_loop()
        ys = [w.get_allocation().y for w in box.get_children()]
        assert ys == sorted(ys)
        win.destroy()

    def test_is_panel(self):
        assert not self.mod.is_panel(Gtk.Label())
