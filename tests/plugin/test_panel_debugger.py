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
from quodlibet.qltk.panels.status import QueueButton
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

    def _queue_slot(self):
        return self.window.queue_slot

    def _show_queue(self):
        self.window.queue_panel.set_visible(True)
        self.window.show_all()
        run_gtk_loop()

    def _sidebar_slot(self):
        return self.window.sidebar_slot

    def _show_panels(self):
        """Everything shown, to be able to look at where things are"""
        self.window.add_sidebar(Gtk.Label(label="a page"), "Page")
        self._show_queue()

    # --- what is found

    def test_order_follows_the_ui(self):
        titles = self._titles()
        assert titles[0] == "PlaybackPanel"
        assert titles[1] == "SidebarPanel"
        assert titles[2] == "BrowserPanel"
        assert titles[3:] == ["QueuePanel", "UtilityPanel"]

    def test_entries_are_in_screen_order(self):
        self._show_panels()
        ys = self._ys()
        assert ys == sorted(ys)
        assert len(set(ys)) == len(ys)

    def test_browser_is_a_panel(self):
        entries = self._entries()
        browser = entries[2]
        assert browser.widget is self.window.browser_panel
        assert all(self.mod.is_panel(entry.widget) for entry in entries)

    def test_header_widgets_are_not_listed(self):
        self.window.add_header_widget(Gtk.Label(label="header"))
        entries = self._entries()
        # Header widgets do not add rows to the panel list.
        assert len(entries) == 5
        assert [e.title for e in entries].count("BrowserPanel") == 1
        assert not any(e.title == "GtkLabel" for e in entries)

    def test_looks_inside_the_wrappers(self):
        _top, sidebar, browser, queue, _status = self._entries()
        assert sidebar.container is self._sidebar_slot()
        assert sidebar.widget is self.window.sidebar_panel
        assert browser.container is self.window.browser_slot
        assert browser.widget is self.window.browser_panel
        assert queue.container is self._queue_slot()
        assert queue.widget is self.window.queue_panel
        # the wrapper is not a panel itself
        assert "PanelSlot" not in self._titles()

    def test_places(self):
        top, sidebar, browser, queue, status = self._entries()
        assert sidebar.slot is self._sidebar_slot()
        assert queue.slot is self._queue_slot()
        assert browser.slot is browser.container is self.window.browser_slot
        assert top.slot is top.container is self.window.playback_slot
        assert status.slot is status.container is self.window.utility_slot
        assert status.widget is self.window.utility_panel
        entries = (top, sidebar, browser, queue, status)
        assert all(e.movable for e in entries)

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
        assert top.container.get_no_show_all()

    def test_hide_status_bar(self):
        status = self._entries()[-1]
        assert status.container is self.window.utility_slot
        assert status.widget is self.window.utility_panel
        self.mod.set_shown(status, False)
        assert not status.container.get_visible()

    def test_hide_browser_panel(self):
        browser = self._entry("BrowserPanel")
        self.mod.set_stretch(self._entry("PlaybackPanel"))
        self.mod.set_shown(browser, False)
        assert not browser.container.get_visible()
        self.window.get_child().show_all()
        assert not browser.container.get_visible()
        self.mod.set_shown(browser, True)
        assert browser.container.get_visible()

    def test_border_colors_are_panel_specific(self):
        entries = self._entries()
        colors = []
        for entry in entries:
            name = type(entry.widget).__name__
            self.mod.set_border(entry, True)
            color_class = self.mod._border_color_class(name)
            assert self.mod._has_class(entry.widget, color_class)
            colors.append(self.mod.BORDER_COLORS[name])
        assert len(set(colors)) == len(entries)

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
        slot = self._queue_slot()
        self.mod.set_shown(queue, False)
        assert not self.window.queue_panel.get_visible()
        assert not slot.get_visible()
        self.mod.set_shown(queue, True)
        assert self.window.queue_panel.get_visible()
        assert slot.get_visible()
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
        assert self.window.queue_panel.get_visible()
        assert config.getboolean("memory", "queue")
        assert self.window.queue_panel.get_no_show_all()
        self.plugin.enabled()

    def test_disable_hides_a_queue_it_showed(self):
        """The queue is off to begin with: it must be off in the end, too"""
        self.window.queue_panel.set_visible(False)
        queue = self._entry("QueuePanel")
        self.mod.set_shown(queue, True)
        assert self.window.queue_panel.get_visible()
        self.plugin.disabled()
        assert not self.window.queue_panel.get_visible()
        assert not config.getboolean("memory", "queue")
        self.plugin.enabled()

    def test_showing_the_queue_again_forgets_it(self):
        self.window.queue_panel.set_visible(False)
        queue = self._entry("QueuePanel")
        self.mod.set_shown(queue, True)
        self.mod.set_shown(queue, False)
        assert not self.window.queue_panel.get_visible()
        assert not self.mod.has_marks(queue)

    def test_the_sidebar_is_hidden_to_begin_with(self):
        sidebar = self._entry("SidebarPanel")
        slot = self._sidebar_slot()
        assert not sidebar.container.get_visible()
        assert not slot.get_visible()
        assert sidebar.container.get_no_show_all()

    def test_show_the_empty_sidebar_and_undo(self):
        sidebar = self._entry("SidebarPanel")
        slot = self._sidebar_slot()
        self.mod.set_shown(sidebar, True)
        assert self.window.sidebar_panel.get_visible()
        assert slot.get_visible()
        self.plugin.disabled()
        assert not self.window.sidebar_panel.get_visible()
        assert not slot.get_visible()
        assert self.window.sidebar_panel.get_no_show_all()
        assert not self.mod.has_marks(sidebar)
        self.plugin.enabled()

    def test_hide_the_sidebar_with_a_page(self):
        page = self.window.add_sidebar(Gtk.Label(label="a page"), "Page")
        sidebar = self._entry("SidebarPanel")
        slot = self._sidebar_slot()
        assert self.window.sidebar_panel.get_visible()
        self.mod.set_shown(sidebar, False)
        assert not self.window.sidebar_panel.get_visible()
        assert not slot.get_visible()
        # Another page must not be hidden too, nor must it stay hidden
        self.mod.set_shown(sidebar, True)
        assert self.window.sidebar_panel.get_visible()
        assert slot.get_visible()
        assert self.window.sidebar_panel.get_no_show_all()
        assert not self.mod.has_marks(sidebar)
        self.window.remove_sidebar(page)
        assert not self.window.sidebar_panel.get_visible()
        assert not slot.get_visible()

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
        assert self.mod._has_class(self.window.queue_panel, self.mod.BORDER_CLASS)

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
        assert status.container.get_no_show_all()
        # and is harmless to repeat
        self.plugin.disabled()
        self.plugin.enabled()

    # --- moving

    def test_move_down(self):
        self._show_panels()
        top = self._entries()[0]
        assert self.mod.move(self.window, top, 1)
        # Every panel has its own place, so this is one step
        titles = self._titles()
        assert titles[0] == "SidebarPanel"
        assert titles[1] == "PlaybackPanel"
        assert titles[2] == "BrowserPanel"
        assert titles[3:] == ["QueuePanel", "UtilityPanel"]
        ys = self._ys()
        assert ys == sorted(ys)

    def test_move_top_bar_under_status_bar(self):
        self._show_panels()
        top = self._entries()[0]
        for _i in range(4):
            assert self.mod.move(self.window, top, 1)
        assert not self.mod.move(self.window, top, 1)  # the end
        assert self._titles() == [
            "SidebarPanel",
            "BrowserPanel",
            "QueuePanel",
            "UtilityPanel",
            "PlaybackPanel",
        ]
        ys = self._ys()
        assert ys == sorted(ys)

    def test_swap_top_bar_and_status_bar(self):
        self._show_panels()
        top, *_middle, status = self._entries()
        for _i in range(4):
            self.mod.move(self.window, top, 1)
        # Now the status bar is right above the top bar; swap them back
        assert self.mod.move(self.window, status, 1)
        titles = self._titles()
        assert titles == [
            "SidebarPanel",
            "BrowserPanel",
            "QueuePanel",
            "PlaybackPanel",
            "UtilityPanel",
        ]
        ys = self._ys()
        assert ys == sorted(ys)

    def test_move_up(self):
        self._show_panels()
        status = self._entries()[-1]
        assert self.mod.move(self.window, status, -1)
        titles = self._titles()
        assert titles[:2] == ["PlaybackPanel", "SidebarPanel"]
        assert titles[2] == "BrowserPanel"
        assert titles[3:] == ["UtilityPanel", "QueuePanel"]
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

    def test_every_panel_can_move(self):
        _top, sidebar, browser, queue, status = self._entries()
        assert sidebar.movable
        assert browser.movable
        assert queue.movable
        assert status.movable

    def test_browser_panel_can_be_moved(self):
        browser = self._entry("BrowserPanel")
        before = self.window.get_child().get_children()
        assert self.mod.can_move(self.window, browser, 1)
        assert self.mod.move(self.window, browser, 1)
        assert self.window.get_child().get_children() != before
        assert self._titles()[2] == "QueuePanel"

    def test_move_the_queue_on_its_own(self):
        """Unlike before, the queue does not drag the content with it"""
        self._show_panels()
        queue = self._entry("QueuePanel")
        assert self.mod.move(self.window, queue, -1)
        assert self._titles() == [
            "PlaybackPanel",
            "SidebarPanel",
            "QueuePanel",
            "BrowserPanel",
            "UtilityPanel",
        ]
        ys = self._ys()
        assert ys == sorted(ys)

    def test_moving_keeps_panels_in_their_slots(self):
        sidebar_slot = self._sidebar_slot()
        queue_slot = self._queue_slot()
        self.mod.move(self.window, self._entries()[0], 1)
        assert self._sidebar_slot() is sidebar_slot
        assert self._queue_slot() is queue_slot
        assert sidebar_slot.panel is self.window.sidebar_panel
        assert queue_slot.panel is self.window.queue_panel
        assert self.window.sidebar_panel.get_parent().get_parent() is sidebar_slot
        assert self.window.queue_panel.get_parent().get_parent() is queue_slot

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
        top = self._entry("PlaybackPanel")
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
            if grid.child_get_property(cell, "left-attach") == 5:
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
        assert titles[1] == "PlaybackPanel"
        assert titles[2] == "SidebarPanel"
        assert titles[3] == "BrowserPanel"
        assert [titles[4], titles[5]] == ["QueuePanel", "UtilityPanel"]
        # Every panel has visibility, stretch and border controls.
        for row in range(1, 6):
            checks = [
                c for c in self._cells(grid, row) if isinstance(c, Gtk.CheckButton)
            ]
            assert len(checks) == 3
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

        visible, stretch, border = checks(1)
        assert visible.get_active()
        assert not stretch.get_active()
        assert not border.get_active()
        border.set_active(True)
        assert self.mod.has_border(top)
        stretch.set_active(True)
        assert self.mod.is_stretch(top)
        assert not visible.get_sensitive()
        assert not self.mod.set_shown(top, False)
        assert top.container.get_visible()
        checks(3)[1].set_active(True)
        assert not self.mod.is_stretch(top)
        assert self.mod.is_stretch(self._entry("BrowserPanel"))
        assert visible.get_sensitive()
        visible.set_active(False)
        assert not top.container.get_visible()

        # The sidebar and queue are hidden to begin with; the browser is not.
        for row, panel in [
            (2, self.window.sidebar_panel),
            (3, self.window.browser_panel),
            (4, self.window.queue_panel),
        ]:
            panel_visible, _panel_stretch, panel_border = checks(row)
            assert panel_visible.get_active() == (row == 3)
            panel_visible.set_active(True)
            assert panel.get_visible()
            panel_border.set_active(True)
            assert self._has_border(panel)
        prefs.destroy()

    def _cell(self, grid, row, column):
        return next(
            cell
            for cell in self._cells(grid, row)
            if grid.child_get_property(cell, "left-attach") == column
        )

    def _row_of(self, title):
        return next(
            row
            for row, entry in enumerate(self._entries(), start=1)
            if entry.title == title
        )

    def test_stretch_choices_are_bound_to_their_panel_rows(self):
        self._show_panels()
        self.window.queue_panel.set_expanded(True)
        run_gtk_loop()
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table
        stack = self.window.get_child()
        entries = self._entries()
        radios = {e.title: self._cell(grid, self._row_of(e.title), 3) for e in entries}
        assert all(isinstance(r, Gtk.RadioButton) for r in radios.values())
        assert [t for t, r in radios.items() if r.get_active()] == ["BrowserPanel"]

        for entry in entries:
            radios[entry.title].set_active(True)
            assert [e.title for e in entries if stack.is_stretch(e.slot)] == [
                entry.title
            ]
            assert config.get("memory", stack.STRETCH_OPTION) == (
                type(entry.slot.panel).__name__.lower()
            )
            assert [t for t, r in radios.items() if r.get_active()] == [entry.title]
        prefs.destroy()

    def test_changing_what_stretches_does_not_change_other_panels_height(self):
        self._show_panels()
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table
        stack = self.window.get_child()
        self._ys()

        sidebar_height = self.window.sidebar_panel.get_allocated_height()
        self._cell(grid, self._row_of("UtilityPanel"), 3).set_active(True)
        self._ys()

        assert self.window.sidebar_panel.get_allocated_height() == sidebar_height
        assert stack.is_stretch(self.window.utility_slot)
        prefs.destroy()

    def test_every_panel_but_the_one_that_stretches_has_a_handle(self):
        self._show_panels()
        self.window.queue_panel.set_expanded(True)
        run_gtk_loop()
        stack = self.window.get_child()
        top, bottom = Gtk.PositionType.TOP, Gtk.PositionType.BOTTOM
        assert stack.grip_edges(self.window.browser_slot) == ()
        assert stack.grip_edges(self._sidebar_slot()) == (bottom,)
        assert stack.grip_edges(self._queue_slot()) == (top,)

        # The handle is on the edge that faces what stretches, wherever that is.
        browser = self._entry("BrowserPanel")
        self.mod.move(self.window, browser, -1)
        assert stack.grip_edges(self.window.browser_slot) == ()
        assert stack.grip_edges(self._sidebar_slot()) == (top,)
        assert stack.grip_edges(self._queue_slot()) == (top,)
        assert stack.grip_edges(self.window.playback_slot) == (bottom,)

    def test_stretch_choice_updates_available_resize_edges(self):
        self._show_panels()
        self.window.queue_panel.set_expanded(True)
        run_gtk_loop()
        stack = self.window.get_child()
        top, bottom = Gtk.PositionType.TOP, Gtk.PositionType.BOTTOM
        sidebar_slot = self._sidebar_slot()
        queue_slot = self._queue_slot()
        assert stack.grip_edges(sidebar_slot) == (bottom,)

        stack.set_stretch(sidebar_slot)
        assert stack.grip_edges(sidebar_slot) == ()
        assert stack.grip_edges(self.window.browser_slot) == (top,)
        assert stack.grip_edges(queue_slot) == (top,)

        stack.set_stretch(self.window.browser_slot)
        assert stack.grip_edges(sidebar_slot) == (bottom,)

    def test_selected_stretch_cannot_be_hidden_or_collapsed(self):
        self._show_panels()
        stack = self.window.get_child()
        self.window.queue_panel.set_expanded(False)
        run_gtk_loop()
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table
        row = self._row_of("QueuePanel")
        radio = self._cell(grid, row, 3)
        visible = self._cell(grid, row, 2)
        assert visible.get_sensitive()
        radio.set_active(True)
        assert stack.is_stretch(self.window.queue_slot)
        assert self.window.queue_panel.get_expanded()
        assert stack.is_stretch_active(self.window.queue_slot)
        assert radio.get_active()
        assert not radio.get_inconsistent()
        assert not visible.get_sensitive()
        assert not self.mod.set_shown(self._entry("QueuePanel"), False)
        self.window.queue_slot.set_visible(False)
        self.window.queue_panel.set_visible(False)
        self.window.queue_panel.set_expanded(False)
        run_gtk_loop()
        assert self.window.queue_slot.get_visible()
        assert self.window.queue_panel.get_visible()
        assert self.window.queue_panel.get_expanded()
        assert stack.is_stretch_active(self.window.queue_slot)

        # Other panels have the handle facing the selected queue.
        browser_row = self._row_of("BrowserPanel")
        assert self._cell(grid, browser_row, 6).get_text() == "▼"
        prefs.destroy()

    def test_queue_button_and_visibility_checkbox_share_state(self):
        self._show_queue()
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table
        visible = self._cell(grid, self._row_of("QueuePanel"), 2)
        button = next(
            child
            for child in self.window.utility_panel.get_children()[0].get_children()
            if isinstance(child, QueueButton)
        )

        button.set_active(False)
        assert not self.window.queue_panel.get_visible()
        assert not visible.get_active()

        visible.set_active(True)
        assert self.window.queue_panel.get_visible()
        assert button.get_active()

        self.window.get_child().set_stretch(self.window.queue_slot)
        assert not button.get_sensitive()
        assert not visible.get_sensitive()
        assert "stretch" in button.get_tooltip_text().lower()
        prefs.destroy()

    def test_handles_column_follows_the_layout(self):
        self._show_panels()
        self.window.queue_panel.set_expanded(True)
        run_gtk_loop()
        stack = self.window.get_child()
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table

        def shown(title):
            return self._cell(grid, self._row_of(title), 6).get_text()

        assert shown("BrowserPanel") == "–"
        assert shown("SidebarPanel") == "▼"
        assert shown("QueuePanel") == "▲"

        stack.set_stretch(self._sidebar_slot())
        run_gtk_loop()
        assert shown("SidebarPanel") == "–"
        assert shown("BrowserPanel") == "▲"
        prefs.destroy()

    def _has_border(self, widget):
        return self.mod._has_class(widget, self.mod.BORDER_CLASS)

    def test_preferences_move_buttons(self):
        prefs = self.plugin.PluginPreferences(None)
        grid = prefs._table

        # Every panel gets "up" and "down".
        up, down = self._move_buttons(grid, 1)
        assert not up.get_sensitive()  # first
        assert down.get_sensitive()
        up, down = self._move_buttons(grid, 5)
        assert up.get_sensitive()
        assert not down.get_sensitive()  # last
        for row in (2, 3, 4):
            up, down = self._move_buttons(grid, row)
            assert up.get_sensitive()
            assert down.get_sensitive()
        prefs.destroy()

    def test_preferences_move_rebuilds_list(self):
        prefs = self.plugin.PluginPreferences(None)
        assert not prefs._restore.get_sensitive()
        _up, down = self._move_buttons(prefs._table, 1)
        down.clicked()

        assert self._titles()[1:] == [
            "PlaybackPanel",
            "BrowserPanel",
            "QueuePanel",
            "UtilityPanel",
        ]
        grid = prefs._table  # a new one
        titles = self._row_titles(grid)
        assert titles[1] == "SidebarPanel"
        assert titles[2] == "PlaybackPanel"
        assert titles[3] == "BrowserPanel"
        assert [titles[4], titles[5]] == ["QueuePanel", "UtilityPanel"]
        # PlaybackPanel is in the middle of the places now: it can go both ways
        up, down = self._move_buttons(grid, 2)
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
