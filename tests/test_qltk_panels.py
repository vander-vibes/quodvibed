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
from quodlibet.qltk import panels
from quodlibet.qltk.panels.queuepaned import QueuePaned
from quodlibet.qltk.panels.queuepanel import QueuePanel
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
        # the sidebar and the browser
        assert isinstance(paned.get_child1(), Gtk.Paned)
        # in the main box of the window, not in the browser
        assert paned.get_parent() is app.window.get_child()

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
