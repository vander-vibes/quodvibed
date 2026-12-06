# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import time
from types import SimpleNamespace
from unittest import mock

from gi.repository import Gtk
from senf import fsnative

from quodlibet import app, browsers, config, qltk
from quodlibet.commands import registry
from quodlibet.formats import AudioFile
from quodlibet.library import SongLibrary
from quodlibet.player.nullbe import NullPlayer
from quodlibet.plugins.gui import UserInterfacePluginHandler
from quodlibet.qltk import panels
from quodlibet.qltk.panels.queuepaned import QueuePaned
from quodlibet.qltk.panels.queuepanel import QueuePanel
from quodlibet.qltk.panels.sidebarpaned import SidebarPaned
from quodlibet.qltk.panels.sidebarpanel import SidebarPanel
from quodlibet.qltk.panels.status import QueueButton
from quodlibet.qltk.queue import QueueExpander
from tests import TestCase, destroy_fake_app, init_fake_app, run_gtk_loop


def pump():
    """Lets GTK do its layout, which takes a few frames"""
    for _i in range(25):
        run_gtk_loop()
        time.sleep(0.01)


def find_widget(widget, cls):
    """The first widget of type `cls` in `widget` or below it"""
    if isinstance(widget, cls):
        return widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            found = find_widget(child, cls)
            if found is not None:
                return found
    return None


class TQueuePanel(TestCase):
    def setUp(self):
        config.init()
        self.panels = []

    def tearDown(self):
        for panel in self.panels:
            panel.destroy()
        config.quit()

    def _make(self, visible):
        config.set("memory", "queue", visible)
        panel = QueuePanel(SongLibrary(), NullPlayer())
        self.panels.append(panel)
        return panel

    def test_is_a_queue_expander(self):
        assert isinstance(self._make(True), QueueExpander)

    def test_exported_by_the_package(self):
        assert panels.QueuePanel is QueuePanel

    def test_visible_as_configured(self):
        assert self._make(True).get_visible()
        assert not self._make(False).get_visible()

    def test_show_all_does_not_reveal_it(self):
        panel = self._make(False)
        box = Gtk.VBox()
        box.add(panel)
        box.show_all()
        assert not panel.get_visible()
        box.destroy()

    def test_show_all_keeps_it_visible(self):
        panel = self._make(True)
        box = Gtk.VBox()
        box.add(panel)
        box.show_all()
        assert panel.get_visible()
        box.destroy()

    def test_visibility_is_saved(self):
        panel = self._make(True)
        panel.set_visible(False)
        assert not config.getboolean("memory", "queue")
        panel.set_visible(True)
        assert config.getboolean("memory", "queue")

    def test_initial_state_is_not_saved(self):
        config.set("memory", "queue", True)
        with mock.patch.object(config, "set") as set_:
            panel = QueuePanel(SongLibrary(), NullPlayer())
            self.panels.append(panel)
        assert not [c for c in set_.call_args_list if c.args[:2] == ("memory", "queue")]


class TQueuePaned(TestCase):
    def setUp(self):
        config.init()
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.destroy()
        config.quit()

    def _make(self, expanded=True):
        config.set("memory", "queue", True)
        queue = QueuePanel(SongLibrary(), NullPlayer())
        queue.set_expanded(expanded)
        paned = QueuePaned(Gtk.Label(label="content"), queue)
        window = Gtk.Window()
        window.set_default_size(300, 400)
        window.add(paned)
        window.show_all()
        self.windows.append(window)
        pump()
        return paned, queue

    def test_children(self):
        paned, queue = self._make()
        assert paned.get_orientation() == Gtk.Orientation.VERTICAL
        assert isinstance(paned.get_child1(), Gtk.Label)
        assert paned.get_child2() is queue

    def test_exported_by_the_package(self):
        assert panels.QueuePaned is QueuePaned

    def test_default_position(self):
        paned, _queue = self._make()
        assert abs(paned.get_relative() - 0.75) < 0.03

    def test_position_from_the_config(self):
        config.set("memory", "queue_panel_position", 0.5)
        paned, _queue = self._make()
        assert abs(paned.get_relative() - 0.5) < 0.03

    def test_the_old_option_is_not_used(self):
        """That one was relative to the song list, not to the window"""
        config.set("memory", "queue_position", 0.2)
        paned, _queue = self._make()
        assert abs(paned.get_relative() - 0.75) < 0.03

    def test_collapsed_queue_is_at_the_bottom(self):
        paned, _queue = self._make(expanded=False)
        assert paned.get_property("position") == paned.get_property("max-position")

    def test_expanded_queue_has_room(self):
        paned, _queue = self._make(expanded=True)
        assert paned.get_property("position") < paned.get_property("max-position")

    def test_position_is_saved_while_expanded(self):
        paned, _queue = self._make(expanded=True)
        paned.set_relative(0.4)
        pump()
        assert abs(config.getfloat("memory", "queue_panel_position") - 0.4) < 0.03

    def test_position_is_not_saved_while_collapsed(self):
        paned, queue = self._make(expanded=True)
        paned.set_relative(0.6)
        pump()
        saved = config.get("memory", "queue_panel_position")
        queue.set_expanded(False)
        pump()
        assert config.get("memory", "queue_panel_position") == saved

    def test_expanding_brings_back_the_position(self):
        paned, queue = self._make(expanded=True)
        paned.set_relative(0.5)
        pump()
        queue.set_expanded(False)
        pump()
        queue.set_expanded(True)
        pump()
        assert abs(paned.get_relative() - 0.5) < 0.03

    def test_dragging_the_handle_pulls_the_queue_out(self):
        paned, queue = self._make(expanded=False)
        event = SimpleNamespace(window=paned.get_handle_window())
        assert paned._on_button_press(paned, event) is False
        assert queue.get_expanded()
        assert paned.get_relative() > 0.95

    def test_clicking_elsewhere_does_nothing(self):
        paned, queue = self._make(expanded=False)
        paned._on_button_press(paned, SimpleNamespace(window=object()))
        assert not queue.get_expanded()


class TSidebarPanel(TestCase):
    def setUp(self):
        self.panels = []

    def tearDown(self):
        for panel in self.panels:
            panel.destroy()

    def _make(self):
        panel = SidebarPanel()
        self.panels.append(panel)
        return panel

    def test_exported_by_the_package(self):
        assert panels.SidebarPanel is SidebarPanel

    def test_hidden_to_begin_with(self):
        panel = self._make()
        assert panel.empty
        assert not panel.get_visible()
        assert panel.get_no_show_all()

    def test_show_all_does_not_reveal_it_while_empty(self):
        panel = self._make()
        box = Gtk.VBox()
        box.add(panel)
        box.show_all()
        assert not panel.get_visible()
        box.destroy()

    def test_a_page_shows_it(self):
        panel = self._make()
        label = Gtk.Label(label="content")
        page = panel.add_sidebar(label, "Name")
        assert not panel.empty
        assert panel.get_visible()
        assert panel.get_n_pages() == 1
        assert isinstance(page, Gtk.ScrolledWindow)
        assert label.is_ancestor(page)
        assert page.get_visible()
        assert label.get_visible()
        assert panel.get_tab_label_text(page) == "Name"
        assert not panel.get_tab_detachable(page)
        # and the tab, which is easy to forget with `no_show_all`
        assert panel.get_tab_label(page).get_visible()

    def test_a_tall_page_does_not_make_it_tall(self):
        """It scrolls instead: the panel's parent decides how high it is"""
        panel = self._make()
        tall = Gtk.Label(label="tall")
        tall.set_size_request(-1, 600)
        panel.add_sidebar(tall, "Tall")
        minimum, _natural = panel.get_preferred_height()
        assert minimum < 100

    def test_a_wide_page_does_not_make_it_wide(self):
        panel = self._make()
        wide = Gtk.Label(label="wide")
        wide.set_size_request(1200, -1)
        panel.add_sidebar(wide, "Wide")
        minimum, _natural = panel.get_preferred_width()
        assert minimum < 300

    def test_the_last_page_hides_it(self):
        panel = self._make()
        a = panel.add_sidebar(Gtk.Label(), "a")
        b = panel.add_sidebar(Gtk.Label(), "b")
        panel.remove_sidebar(a)
        assert panel.get_visible()
        assert not panel.empty
        panel.remove_sidebar(b)
        assert not panel.get_visible()
        assert panel.empty

    def test_a_page_after_hiding_shows_it_again(self):
        panel = self._make()
        panel.add_sidebar(Gtk.Label(), "a")
        panel.hide()
        panel.add_sidebar(Gtk.Label(), "b")
        assert panel.get_visible()

    def test_stays_hidden_for_show_all_after_the_pages_are_gone(self):
        panel = self._make()
        page = panel.add_sidebar(Gtk.Label(), "a")
        panel.remove_sidebar(page)
        box = Gtk.VBox()
        box.add(panel)
        box.show_all()
        assert not panel.get_visible()
        box.destroy()


class TSidebarPaned(TestCase):
    def setUp(self):
        config.init()
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.destroy()
        config.quit()

    def _make(self, with_page=True):
        sidebar = SidebarPanel()
        content = Gtk.Label(label="content")
        paned = SidebarPaned(sidebar, content)
        window = Gtk.Window()
        window.set_default_size(300, 400)
        window.add(paned)
        window.show_all()
        self.windows.append(window)
        page = None
        if with_page:
            page = sidebar.add_sidebar(Gtk.Label(label="page"), "Page")
        pump()
        return paned, sidebar, content, page

    def test_exported_by_the_package(self):
        assert panels.SidebarPaned is SidebarPaned

    def test_children(self):
        paned, sidebar, content, _page = self._make()
        assert paned.get_orientation() == Gtk.Orientation.VERTICAL
        assert paned.get_child1() is sidebar
        assert paned.get_child2() is content

    def test_default_position(self):
        paned, _sidebar, _content, _page = self._make()
        assert abs(paned.get_relative() - 0.25) < 0.03

    def test_position_from_the_config(self):
        config.set("memory", "sidebar_panel_pos", 0.5)
        paned, _sidebar, _content, _page = self._make()
        assert abs(paned.get_relative() - 0.5) < 0.03

    def test_the_old_option_is_not_used(self):
        """That one was for a sidebar beside the browsers"""
        config.set("memory", "sidebar_pos", 0.8)
        paned, _sidebar, _content, _page = self._make()
        assert abs(paned.get_relative() - 0.25) < 0.03

    def test_position_is_saved(self):
        paned, _sidebar, _content, _page = self._make()
        paned.set_relative(0.4)
        pump()
        assert abs(config.getfloat("memory", "sidebar_panel_pos") - 0.4) < 0.03

    def test_content_has_all_the_room_without_a_page(self):
        paned, _sidebar, content, _page = self._make(with_page=False)
        assert content.get_allocation().height == paned.get_allocation().height

    def test_content_shares_the_room_with_a_page(self):
        paned, sidebar, content, _page = self._make()
        total = paned.get_allocation().height
        assert content.get_allocation().height < total * 0.9
        assert sidebar.get_allocation().height > total * 0.1

    def test_position_survives_the_sidebar_coming_and_going(self):
        paned, sidebar, _content, page = self._make()
        paned.set_relative(0.4)
        pump()
        saved = config.get("memory", "sidebar_panel_pos")
        sidebar.remove_sidebar(page)
        pump()
        sidebar.add_sidebar(Gtk.Label(label="again"), "Again")
        pump()
        assert config.get("memory", "sidebar_panel_pos") == saved
        assert abs(paned.get_relative() - 0.4) < 0.03


class TQueuePanelInWindow(TestCase):
    """The panel as used by the real main window, and what depends on it"""

    def setUp(self):
        config.init()
        init_fake_app()

    def tearDown(self):
        destroy_fake_app()
        config.quit()

    def test_window_uses_the_panel(self):
        assert isinstance(app.window.qexpander, QueuePanel)

    def test_queue_is_below_the_content(self):
        paned = app.window.qexpander.get_parent()
        assert isinstance(paned, QueuePaned)
        assert paned.get_child2() is app.window.qexpander
        # the browsers, not a paned with a sidebar beside them
        assert not isinstance(paned.get_child1(), Gtk.Paned)
        # under the sidebar's paned, which is in the main box of the window
        assert paned.get_parent().get_parent() is app.window.get_child()

    def test_song_pane_is_only_the_song_list(self):
        songpane = app.window.songpane
        assert songpane is app.window.song_scroller
        assert songpane.get_child() is app.window.songlist
        assert not songpane.is_ancestor(app.window.qexpander)
        assert not app.window.qexpander.is_ancestor(songpane)

    def test_queue_spans_the_window_in_every_browser(self):
        """The reason for the panel: it doesn't depend on the browser"""
        app.window.qexpander.set_visible(True)
        app.window.set_default_size(900, 600)
        app.window.show_all()
        names = [browsers.name(b) for b in browsers.browsers]
        assert len(names) > 5
        widths = {}
        for name in names:
            assert app.window.select_browser(name, app.library, app.player)
            pump()
            queue = app.window.qexpander
            window_width = app.window.get_child().get_allocation().width
            assert queue.get_allocation().width == window_width, name
            assert queue.translate_coordinates(app.window, 0, 0)[0] == 0, name
            assert isinstance(queue.get_parent(), QueuePaned), name
            # what the browser got is still there, and in its own place
            assert app.window.songpane.get_parent() is not None, name
            assert not isinstance(app.window.songpane.get_parent(), QueuePaned), name
            widths[name] = app.window.songpane.get_allocation().width
        # not every browser has the song list beside it, so it's not
        # trivially true for them all
        assert min(widths.values()) < window_width * 0.9

    def test_playlist_uses_its_model(self):
        assert app.window.playlist.q is app.window.qexpander.model

    def test_enqueue_ends_up_in_the_queue(self):
        """What the browsers rely on: `qltk.enqueue()`, `window.enqueue()`"""
        a = AudioFile({"~filename": "/dev/null/a", "title": "a"})
        b = AudioFile({"~filename": "/dev/null/b", "title": "b"})
        assert not app.window.qexpander.model.get()

        qltk.enqueue([a])
        app.window.enqueue([b], limit=10)
        assert app.window.qexpander.model.get() == [a, b]

    def test_queue_command(self):
        """Unlike `handle_line()`, `run()` doesn't hide an error"""
        panel = app.window.qexpander
        registry.run(app, "queue", fsnative("1"))
        assert panel.get_visible()
        registry.run(app, "queue", fsnative("0"))
        assert not panel.get_visible()
        registry.run(app, "queue", fsnative("t"))
        assert panel.get_visible()
        registry.run(app, "queue", fsnative("t"))
        assert not panel.get_visible()
        assert not config.getboolean("memory", "queue")

    def test_status_bar_button_follows_the_queue(self):
        button = find_widget(app.window, QueueButton)
        panel = app.window.qexpander
        button.set_active(True)
        assert panel.get_visible()
        assert config.getboolean("memory", "queue")
        button.set_active(False)
        assert not panel.get_visible()
        assert not config.getboolean("memory", "queue")

    def test_button_follows_the_queue_the_other_way(self):
        button = find_widget(app.window, QueueButton)
        app.window.qexpander.set_visible(True)
        assert button.get_active()
        app.window.qexpander.set_visible(False)
        assert not button.get_active()

    def test_refresh(self):
        """Used by the preferences after the time format has changed"""
        app.window.qexpander.refresh()


class FakeSidebarPlugin:
    """What `UserInterfacePluginHandler` is given, with what it uses of it"""

    def __init__(self, widget):
        self.widget = widget
        self.name = "Fake"
        self.cls = type(self)

    def get_instance(self):
        return self

    def create_sidebar(self):
        return self.widget


class TSidebarPanelInWindow(TestCase):
    def setUp(self):
        config.init()
        init_fake_app()

    def tearDown(self):
        destroy_fake_app()
        config.quit()

    def _show(self):
        app.window.set_default_size(900, 600)
        app.window.show_all()
        pump()

    def test_window_uses_the_panel(self):
        assert isinstance(app.window.side_book, SidebarPanel)

    def test_layout(self):
        side_book = app.window.side_book
        paned = side_book.get_parent()
        assert isinstance(paned, SidebarPaned)
        assert paned.get_child1() is side_book
        # the queue, and with it the browsers, are below
        assert paned.get_child2() is app.window.qexpander.get_parent()
        assert paned.get_parent() is app.window.get_child()

    def test_hidden_while_there_is_nothing_in_it(self):
        self._show()
        assert app.window.side_book_empty
        assert not app.window.side_book.get_visible()

    def test_window_api(self):
        """What the plugins are given, and what they rely on"""
        window = app.window
        label = Gtk.Label(label="x")
        page = window.add_sidebar(label, "Name")
        assert isinstance(page, Gtk.Widget)
        assert not window.side_book_empty
        assert window.side_book.get_visible()
        assert window.side_book.get_tab_label_text(page) == "Name"

        window.hide_side_book()
        assert not window.side_book.get_visible()
        window.add_sidebar(Gtk.Label(label="y"), "Other")
        assert window.side_book.get_visible()

        window.remove_sidebar(page)
        assert not window.side_book_empty
        assert window.side_book.get_visible()

    def test_removing_the_last_page(self):
        window = app.window
        page = window.add_sidebar(Gtk.Label(), "Name")
        window.remove_sidebar(page)
        assert window.side_book_empty
        assert not window.side_book.get_visible()

    def test_plugin_handler(self):
        """How a `UserInterfacePlugin` ends up in the window"""
        handler = UserInterfacePluginHandler()
        plugin = FakeSidebarPlugin(Gtk.Label(label="from a plugin"))
        handler.plugin_enable(plugin)
        assert not app.window.side_book_empty
        assert app.window.side_book.get_visible()
        assert plugin.widget.get_visible()
        handler.plugin_disable(plugin)
        assert app.window.side_book_empty
        assert not app.window.side_book.get_visible()

    def test_plugin_without_a_sidebar(self):
        handler = UserInterfacePluginHandler()
        plugin = FakeSidebarPlugin(None)
        handler.plugin_enable(plugin)
        assert app.window.side_book_empty
        assert not app.window.side_book.get_visible()
        handler.plugin_disable(plugin)

    def test_spans_the_window_above_the_content(self):
        self._show()
        app.window.add_sidebar(Gtk.Label(label="x"), "Name")
        pump()
        side_book = app.window.side_book
        window_width = app.window.get_child().get_allocation().width
        # a pixel more on each side, as the notebook hides its frame at the edge
        assert window_width <= side_book.get_allocation().width <= window_width + 2
        assert side_book.translate_coordinates(app.window, 0, 0)[0] <= 0

        content = app.window.qexpander.get_parent().get_child1()
        content_y = content.translate_coordinates(app.window, 0, 0)[1]
        assert side_book.translate_coordinates(app.window, 0, 0)[1] < content_y

    def test_a_tall_page_stays_in_the_strip(self):
        """It used to be pushed up, behind the top bar and its tabs hidden"""
        self._show()
        tall = Gtk.Label(label="tall")
        tall.set_size_request(-1, 500)
        app.window.add_sidebar(tall, "Tall")
        pump()
        side_book = app.window.side_book
        below_top_bar = (
            app.window.top_bar.translate_coordinates(app.window, 0, 0)[1]
            + app.window.top_bar.get_allocation().height
        )
        assert side_book.translate_coordinates(app.window, 0, 0)[1] == below_top_bar
        paned = side_book.get_parent()
        assert side_book.get_allocation().height <= paned.get_position() + 2

    def test_the_real_plugins_do_not_overflow_it(self):
        """The pages of the plugins, which are tall (like the console)"""
        self._show()
        for height in (219, 300, 450):
            page = Gtk.Label(label="x")
            page.set_size_request(-1, height)
            app.window.add_sidebar(page, f"Page {height}")
        pump()
        side_book = app.window.side_book
        top = side_book.translate_coordinates(app.window, 0, 0)[1]
        assert top >= app.window.top_bar.get_allocation().height
        assert side_book.get_tab_label(side_book.get_nth_page(0)).get_mapped()

    def test_spans_the_window_in_every_browser(self):
        self._show()
        app.window.add_sidebar(Gtk.Label(label="x"), "Name")
        window_width = app.window.get_child().get_allocation().width
        for browser in browsers.browsers:
            name = browsers.name(browser)
            assert app.window.select_browser(name, app.library, app.player)
            pump()
            width = app.window.side_book.get_allocation().width
            assert window_width <= width <= window_width + 2, name

    def test_queue_still_spans_the_window(self):
        self._show()
        app.window.qexpander.set_visible(True)
        app.window.add_sidebar(Gtk.Label(label="x"), "Name")
        pump()
        width = app.window.get_child().get_allocation().width
        assert app.window.qexpander.get_allocation().width == width

    def test_browsers_get_the_space_back_when_it_goes(self):
        self._show()
        content = app.window.qexpander.get_parent().get_child1()
        before = content.get_allocation().height
        page = app.window.add_sidebar(Gtk.Label(label="x"), "Name")
        pump()
        assert content.get_allocation().height < before
        app.window.remove_sidebar(page)
        pump()
        assert content.get_allocation().height == before

    def test_switching_browsers_keeps_the_page(self):
        page = app.window.add_sidebar(Gtk.Label(label="x"), "Name")
        for name in ("AlbumList", "Playlists", "SearchBar"):
            assert app.window.select_browser(name, app.library, app.player)
            assert page.get_parent() is app.window.side_book
            assert app.window.side_book.get_visible()
