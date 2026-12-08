# Copyright 2026 Quod Libet fork contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import random
import time
from types import SimpleNamespace
from unittest import mock

from gi.repository import Gtk
from senf import fsnative

from quodlibet import app, browsers, config, qltk
from quodlibet.commands import registry
from quodlibet.ext.events.themeswitcher import ThemeSwitcher
from quodlibet.formats import AudioFile
from quodlibet.library import SongLibrary
from quodlibet.player.nullbe import NullPlayer
from quodlibet.plugins.gui import UserInterfacePluginHandler
from quodlibet.qltk import panels
from quodlibet.qltk.panels.browserpanel import BrowserPanel
from quodlibet.qltk.panels.queuepanel import QueuePanel
from quodlibet.qltk.panels.sidebarpanel import SidebarPanel
from quodlibet.qltk.panels.status import QueueButton, UtilityPanel
from quodlibet.qltk.panels.toolbar import PlaybackPanel
from quodlibet.qltk.panelslot import PanelSlot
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


class TPanelNaming(TestCase):
    def test_canonical_names_have_the_panel_suffix(self):
        for cls in (
            BrowserPanel,
            PlaybackPanel,
            UtilityPanel,
            QueuePanel,
            SidebarPanel,
        ):
            assert cls.__name__.endswith("Panel")

    def test_browser_panel_is_exported_by_the_package(self):
        assert panels.BrowserPanel is BrowserPanel

    def test_legacy_class_names_are_aliases(self):
        assert panels.TopBar is PlaybackPanel
        assert panels.StatusBarBox is UtilityPanel

    def test_legacy_module_imports(self):
        from quodlibet.qltk.panels.status import StatusBarBox
        from quodlibet.qltk.panels.toolbar import TopBar

        assert TopBar is PlaybackPanel
        assert StatusBarBox is UtilityPanel

    def test_legacy_window_module_imports(self):
        from quodlibet.qltk.quodlibetwindow import StatusBarBox, TopBar

        assert TopBar is PlaybackPanel
        assert StatusBarBox is UtilityPanel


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


class TQueueSlot(TestCase):
    def setUp(self):
        config.init()
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.destroy()
        config.quit()

    def _make(self, expanded=True, visible=True):
        config.set("memory", "queue", visible)
        queue = QueuePanel(SongLibrary(), NullPlayer())
        queue.set_expanded(expanded)
        slot = PanelSlot(
            queue,
            "memory",
            "queue_panel_share",
            0.25,
            legacy_option="queue_panel_position",
            legacy_invert=True,
            grip_edge=Gtk.PositionType.TOP,
            both_grips=True,
            takes_share=queue.get_expanded,
            on_expand=lambda: queue.set_expanded(True),
        )
        content = Gtk.Label(label="content")
        box = Gtk.VBox()
        box.pack_start(slot, False, True, 0)
        box.pack_start(content, True, True, 0)
        window = Gtk.Window()
        window.set_default_size(300, 400)
        window.add(box)
        window.show_all()
        self.windows.append(window)
        pump()
        return slot, queue, content, box

    def test_holds_the_panel(self):
        slot, queue, _content, box = self._make()
        assert slot.panel is queue
        assert queue.get_parent().get_parent() is slot
        assert slot.get_parent() is box

    def test_default_fraction(self):
        slot, _queue, _content, _box = self._make()
        assert abs(slot.get_fraction() - 0.25) < 0.03

    def test_fraction_from_the_config(self):
        config.set("memory", "queue_panel_share", 0.5)
        slot, _queue, _content, _box = self._make()
        assert abs(slot.get_fraction() - 0.5) < 0.03

    def test_fraction_from_the_legacy_config(self):
        """The old key stored the content's share, not the queue's"""
        config.set("memory", "queue_panel_position", 0.6)
        slot, _queue, _content, _box = self._make()
        assert abs(slot.get_fraction() - 0.4) < 0.03

    def test_the_new_option_wins_over_the_legacy_one(self):
        config.set("memory", "queue_panel_position", 0.6)
        config.set("memory", "queue_panel_share", 0.3)
        slot, _queue, _content, _box = self._make()
        assert abs(slot.get_fraction() - 0.3) < 0.03

    def test_the_old_option_is_not_used(self):
        """That one was relative to the song list, not to the window"""
        config.set("memory", "queue_position", 0.2)
        slot, _queue, _content, _box = self._make()
        assert abs(slot.get_fraction() - 0.25) < 0.03

    def test_gets_its_share_of_the_window(self):
        slot, _queue, _content, box = self._make()
        share = slot.get_allocation().height / box.get_allocation().height
        assert abs(share - 0.25) < 0.05

    def test_share_follows_a_window_resize(self):
        slot, _queue, _content, box = self._make()
        window = self.windows[-1]
        window.resize(300, 600)
        pump()
        share = slot.get_allocation().height / box.get_allocation().height
        assert abs(share - 0.25) < 0.05

    def test_dragging_to_the_limit_does_not_grow_the_window(self):
        slot, _queue, _content, box = self._make()
        window = self.windows[-1]
        initial_height = window.get_allocated_height()
        press = SimpleNamespace(button=1, y_root=0)
        motion = SimpleNamespace(y_root=-10000)
        assert slot._on_press(slot._grip, press)
        assert slot._on_motion(slot._grip, motion)
        pump()
        assert window.get_allocated_height() <= initial_height
        assert slot.get_allocation().height < box.get_allocation().height

    def test_collapsed_queue_takes_only_its_title(self):
        slot, _queue, _content, box = self._make(expanded=False)
        assert slot.get_allocation().height < box.get_allocation().height * 0.2

    def test_expanded_queue_has_room(self):
        slot, _queue, _content, box = self._make(expanded=True)
        assert slot.get_allocation().height > box.get_allocation().height * 0.15

    def test_fraction_is_saved_while_expanded(self):
        slot, _queue, _content, _box = self._make(expanded=True)
        slot.set_fraction(0.4)
        pump()
        # The new key holds the queue's own share.
        assert abs(config.getfloat("memory", "queue_panel_share") - 0.4) < 0.03
        # The legacy key is not overwritten.
        assert not config.has_option("memory", "queue_panel_position")

    def test_fraction_is_not_saved_while_collapsed(self):
        slot, queue, _content, _box = self._make(expanded=True)
        slot.set_fraction(0.4)
        pump()
        saved = config.get("memory", "queue_panel_share")
        queue.set_expanded(False)
        pump()
        assert config.get("memory", "queue_panel_share") == saved

    def test_expanding_brings_back_the_fraction(self):
        slot, queue, _content, box = self._make(expanded=True)
        slot.set_fraction(0.5)
        pump()
        queue.set_expanded(False)
        pump()
        queue.set_expanded(True)
        pump()
        assert abs(slot.get_fraction() - 0.5) < 0.03
        share = slot.get_allocation().height / box.get_allocation().height
        assert abs(share - 0.5) < 0.05

    def test_dragging_the_handle_pulls_the_queue_out(self):
        slot, queue, _content, _box = self._make(expanded=False)
        event = SimpleNamespace(button=1, y_root=0)
        assert slot._on_press(slot._grip, event)
        assert queue.get_expanded()
        # Pulled out from the bottom, not jumped to the saved share
        assert slot.get_fraction() < 0.15

    def test_dragging_an_expanded_queue_can_shrink_to_its_title(self):
        slot, _queue, _content, _box = self._make(expanded=True)
        press = SimpleNamespace(button=1, y_root=0)
        motion = SimpleNamespace(y_root=200)
        assert slot._on_press(slot._grip, press)
        assert slot._on_motion(slot._grip, motion)
        assert slot.get_fraction() < 0.15

    def test_both_grips_resize_in_their_drag_direction(self):
        slot, _queue, _content, _box = self._make(expanded=True)
        initial = slot.get_fraction()

        top = slot._grips[Gtk.PositionType.TOP]
        assert slot._on_press(top, SimpleNamespace(button=1, y_root=100))
        assert slot._on_motion(top, SimpleNamespace(y_root=80))
        assert slot.get_fraction() > initial
        assert slot._on_release(top, SimpleNamespace(button=1, y_root=80))
        pump()

        bottom = slot._grips[Gtk.PositionType.BOTTOM]
        initial = slot.get_fraction()
        assert slot._on_press(bottom, SimpleNamespace(button=1, y_root=100))
        assert slot._on_motion(bottom, SimpleNamespace(y_root=120))
        assert slot.get_fraction() > initial
        assert slot._on_release(bottom, SimpleNamespace(button=1, y_root=120))

    def test_clicking_the_collapsed_handle_keeps_the_saved_share(self):
        slot, queue, _content, _box = self._make(expanded=True)
        slot.set_fraction(0.4)
        pump()
        saved = config.get("memory", "queue_panel_share")
        queue.set_expanded(False)
        pump()
        event = SimpleNamespace(button=1, y_root=0)
        assert slot._on_press(slot._grip, event)
        assert slot._on_release(slot._grip, event)
        pump()
        assert queue.get_expanded()
        assert abs(slot.get_fraction() - 0.4) < 0.03
        assert config.get("memory", "queue_panel_share") == saved

    def test_clicking_the_handle_with_another_button_does_nothing(self):
        slot, queue, _content, _box = self._make(expanded=False)
        event = SimpleNamespace(button=3, y_root=0)
        assert not slot._on_press(slot._grip, event)
        assert not queue.get_expanded()

    def test_hiding_the_queue_hides_the_slot(self):
        slot, queue, _content, _box = self._make()
        assert slot.get_visible()
        queue.set_visible(False)
        assert not slot.get_visible()
        queue.set_visible(True)
        assert slot.get_visible()

    def test_hidden_queue_cannot_be_resized(self):
        slot, _queue, _content, _box = self._make(visible=False)
        event = SimpleNamespace(button=1, y_root=0)
        assert not slot.get_visible()
        assert not slot._on_press(slot._grip, event)

    def test_hidden_queue_stays_hidden(self):
        slot, queue, _content, _box = self._make(visible=False)
        assert not slot.get_visible()
        _content.get_parent().show_all()
        assert not slot.get_visible()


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


class TSidebarSlot(TestCase):
    def setUp(self):
        config.init()
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.destroy()
        config.quit()

    def _make(self, with_page=True):
        sidebar = SidebarPanel()
        slot = PanelSlot(
            sidebar,
            "memory",
            "sidebar_panel_position",
            0.25,
            legacy_option="sidebar_panel_pos",
            both_grips=True,
        )
        content = Gtk.Label(label="content")
        box = Gtk.VBox()
        box.pack_start(slot, False, True, 0)
        box.pack_start(content, True, True, 0)
        window = Gtk.Window()
        window.set_default_size(300, 400)
        window.add(box)
        window.show_all()
        self.windows.append(window)
        page = None
        if with_page:
            page = sidebar.add_sidebar(Gtk.Label(label="page"), "Page")
        pump()
        return slot, sidebar, content, box, page

    def test_holds_the_panel(self):
        slot, sidebar, _content, box, _page = self._make()
        assert slot.panel is sidebar
        assert sidebar.get_parent().get_parent() is slot
        assert slot.get_parent() is box

    def test_default_fraction(self):
        slot, _sidebar, _content, _box, _page = self._make()
        assert abs(slot.get_fraction() - 0.25) < 0.03

    def test_fraction_from_the_config(self):
        config.set("memory", "sidebar_panel_position", 0.5)
        slot, _sidebar, _content, _box, _page = self._make()
        assert abs(slot.get_fraction() - 0.5) < 0.03

    def test_fraction_from_the_legacy_config(self):
        config.set("memory", "sidebar_panel_pos", 0.5)
        slot, _sidebar, _content, _box, _page = self._make()
        assert abs(slot.get_fraction() - 0.5) < 0.03

    def test_the_new_option_wins_over_the_legacy_one(self):
        config.set("memory", "sidebar_panel_pos", 0.2)
        config.set("memory", "sidebar_panel_position", 0.4)
        slot, _sidebar, _content, _box, _page = self._make()
        assert abs(slot.get_fraction() - 0.4) < 0.03

    def test_the_old_option_is_not_used(self):
        """That one was for a sidebar beside the browsers"""
        config.set("memory", "sidebar_pos", 0.8)
        slot, _sidebar, _content, _box, _page = self._make()
        assert abs(slot.get_fraction() - 0.25) < 0.03

    def test_fraction_is_saved(self):
        slot, _sidebar, _content, _box, _page = self._make()
        slot.set_fraction(0.4)
        pump()
        assert abs(config.getfloat("memory", "sidebar_panel_position") - 0.4) < 0.03
        # The legacy key is not overwritten.
        assert not config.has_option("memory", "sidebar_panel_pos")

    def test_content_has_all_the_room_without_a_page(self):
        slot, _sidebar, content, box, _page = self._make(with_page=False)
        assert not slot.get_visible()
        assert content.get_allocation().height == box.get_allocation().height

    def test_content_shares_the_room_with_a_page(self):
        slot, sidebar, content, box, _page = self._make()
        total = box.get_allocation().height
        assert content.get_allocation().height < total * 0.9
        assert sidebar.get_allocation().height > total * 0.1
        share = slot.get_allocation().height / total
        assert abs(share - 0.25) < 0.05

    def test_both_grips_resize_in_their_drag_direction(self):
        slot, _sidebar, _content, _box, _page = self._make()
        top = slot._grips[Gtk.PositionType.TOP]
        initial = slot.get_fraction()
        assert slot._on_press(top, SimpleNamespace(button=1, y_root=100))
        assert slot._on_motion(top, SimpleNamespace(y_root=80))
        assert slot.get_fraction() > initial
        assert slot._on_release(top, SimpleNamespace(button=1, y_root=80))
        pump()

        bottom = slot._grips[Gtk.PositionType.BOTTOM]
        initial = slot.get_fraction()
        assert slot._on_press(bottom, SimpleNamespace(button=1, y_root=100))
        assert slot._on_motion(bottom, SimpleNamespace(y_root=120))
        assert slot.get_fraction() > initial
        assert slot._on_release(bottom, SimpleNamespace(button=1, y_root=120))

    def test_fraction_survives_the_sidebar_coming_and_going(self):
        slot, sidebar, _content, _box, page = self._make()
        slot.set_fraction(0.4)
        pump()
        saved = config.get("memory", "sidebar_panel_position")
        sidebar.remove_sidebar(page)
        pump()
        assert not slot.get_visible()
        sidebar.add_sidebar(Gtk.Label(label="again"), "Again")
        pump()
        assert config.get("memory", "sidebar_panel_position") == saved
        assert abs(slot.get_fraction() - 0.4) < 0.03


class TQueuePanelInWindow(TestCase):
    """The panel as used by the real main window, and what depends on it"""

    def setUp(self):
        config.init()
        init_fake_app()

    def tearDown(self):
        destroy_fake_app()
        config.quit()

    def test_window_uses_the_panel(self):
        assert isinstance(app.window.queue_panel, QueuePanel)

    def test_browser_is_a_panel(self):
        panel = app.window.browser_panel
        assert isinstance(panel, BrowserPanel)
        assert panel.get_parent().get_parent() is app.window.browser_slot
        assert panel.get_child().get_parent() is panel

    def test_playback_and_utility_panels_have_slots(self):
        window = app.window
        assert isinstance(window.playback_panel, PlaybackPanel)
        assert isinstance(window.utility_panel, UtilityPanel)
        assert window.playback_slot.get_parent() is window.get_child()
        assert window.utility_slot.get_parent() is window.get_child()
        assert window.playback_panel.get_parent().get_parent() is window.playback_slot
        assert window.utility_panel.get_parent().get_parent() is window.utility_slot
        assert window.status_bar.get_parent().get_parent() is window.utility_panel

    def test_resized_direct_panel_share_is_restored(self):
        config.set("memory", "utility_panel_share", "0.3")
        panel = Gtk.Label(label="utility")
        slot = PanelSlot(
            panel,
            "memory",
            "utility_panel_share",
            0.1,
            takes_share=False,
        )
        try:
            assert slot._wants_share()
            assert slot.get_fraction() == 0.3
        finally:
            slot.destroy()
            config.remove_option("memory", "utility_panel_share")

    def test_legacy_window_names_are_aliases(self):
        window = app.window
        assert window.top_bar is window.playback_panel
        assert window.qexpander is window.queue_panel
        assert window.side_book is window.sidebar_panel
        assert window.statusbar is window.status_bar

    def test_header_widgets_are_inserted_below_the_playback_panel(self):
        window = app.window
        strip = Gtk.Label(label="header")
        window.add_header_widget(strip)
        children = window.get_child().get_children()
        assert children.index(strip) == children.index(window.playback_slot) + 1
        assert strip.get_visible()
        window.remove_header_widget(strip)
        assert strip.get_parent() is None
        strip.destroy()

    def test_queue_has_its_own_slot(self):
        slot = app.window.queue_slot
        assert isinstance(slot, PanelSlot)
        assert slot.panel is app.window.queue_panel
        assert app.window.queue_panel.get_parent().get_parent() is slot
        # in the main box of the window, with the other panels
        assert slot.get_parent() is app.window.get_child()

    def test_dragging_queue_at_bottom_does_not_grow_the_window(self):
        window = app.window
        window.set_default_size(600, 480)
        window.queue_panel.set_visible(True)
        window.queue_panel.set_expanded(True)
        window.add_sidebar(Gtk.Label(label="side"), "Side")
        window.show_all()
        pump()

        root = window.get_child()
        for index, panel in enumerate(
            (
                window.browser_slot,
                window.playback_slot,
                window.sidebar_slot,
                window.queue_slot,
                window.utility_slot,
            ),
            start=1,
        ):
            root.reorder_child(panel, index)
        pump()
        initial_height = window.get_allocated_height()

        press = SimpleNamespace(button=1, y_root=0)
        motion = SimpleNamespace(y_root=-10000)
        assert window.queue_slot._on_press(window.queue_slot._grip, press)
        assert window.queue_slot._on_motion(window.queue_slot._grip, motion)
        pump()

        assert window.get_allocated_height() <= initial_height

    def test_queue_grip_resizes_against_the_stretch_panel(self):
        window = app.window
        window.set_default_size(600, 900)
        window.add_sidebar(Gtk.Label(label="side"), "Side")
        window.queue_panel.set_visible(True)
        window.queue_panel.set_expanded(True)
        window.show_all()
        pump()

        root = window.get_child()
        root.set_stretch(window.sidebar_slot)
        pump()
        slot = window.queue_slot
        assert slot._grips[Gtk.PositionType.TOP].get_visible()
        assert not slot._grips[Gtk.PositionType.BOTTOM].get_visible()

        bottom_before = (
            slot.translate_coordinates(window, 0, 0)[1] + slot.get_allocated_height()
        )
        slot_height_before = slot.get_allocated_height()
        sidebar_before = window.sidebar_slot.get_allocated_height()
        assert slot._on_press(slot._grip, SimpleNamespace(button=1, y_root=100))
        assert slot._on_motion(slot._grip, SimpleNamespace(y_root=90))
        pump()
        first_height = slot.get_allocated_height()
        first_donor_total = window.sidebar_slot.get_allocated_height()
        assert first_height - slot_height_before == (
            sidebar_before - first_donor_total
        )
        assert slot._on_motion(slot._grip, SimpleNamespace(y_root=70.5))
        pump()

        final_donor_total = window.sidebar_slot.get_allocated_height()
        assert slot.get_allocated_height() - slot_height_before == (
            sidebar_before - final_donor_total
        )
        bottom_after = (
            slot.translate_coordinates(window, 0, 0)[1] + slot.get_allocated_height()
        )
        assert abs(bottom_after - bottom_before) <= 1
        assert window.sidebar_slot.get_allocated_height() < sidebar_before
        assert slot._on_release(slot._grip, SimpleNamespace(button=1, y_root=70.5))
        pump()
        committed_bottom = (
            slot.translate_coordinates(window, 0, 0)[1] + slot.get_allocated_height()
        )
        assert abs(committed_bottom - bottom_after) <= 1

        root.set_stretch(window.browser_slot)
        pump()
        children = root.get_children()
        root.reorder_child(
            slot, children.index(window.browser_slot)
        )
        pump()
        # Now the queue is above the stretch panel: its handle is on its bottom
        # edge, and the browser has none.
        resize_slot = slot
        assert not window.browser_slot._grips[Gtk.PositionType.TOP].get_visible()
        assert resize_slot._grips[Gtk.PositionType.BOTTOM].get_visible()
        assert not resize_slot._grips[Gtk.PositionType.TOP].get_visible()
        top_before = slot.translate_coordinates(window, 0, 0)[1]
        slot_height_before = slot.get_allocated_height()
        browser_before = window.browser_panel.get_allocated_height()
        top = resize_slot._grips[Gtk.PositionType.BOTTOM]
        assert resize_slot._on_press(top, SimpleNamespace(button=1, y_root=100))
        assert resize_slot._on_motion(top, SimpleNamespace(y_root=90))
        pump()
        first_height = slot.get_allocated_height()
        first_browser_height = window.browser_panel.get_allocated_height()
        assert slot_height_before - first_height == (
            first_browser_height - browser_before
        )
        assert resize_slot._on_motion(top, SimpleNamespace(y_root=70.5))
        pump()

        assert slot_height_before - slot.get_allocated_height() == (
            window.browser_panel.get_allocated_height() - browser_before
        )
        top_after = slot.translate_coordinates(window, 0, 0)[1]
        assert abs(top_after - top_before) <= 1
        assert window.browser_panel.get_allocated_height() > browser_before

        assert resize_slot._on_release(top, SimpleNamespace(button=1, y_root=70.5))
        pump()
        committed_top = slot.translate_coordinates(window, 0, 0)[1]
        assert abs(committed_top - top_after) <= 1

    def test_dragging_collapsed_queue_expands_in_the_managed_stack(self):
        window = app.window
        window.queue_panel.set_visible(True)
        window.queue_panel.set_expanded(False)
        window.show_all()
        pump()
        slot = window.queue_slot
        compact_height = slot.get_allocated_height()

        assert slot._on_press(slot._grip, SimpleNamespace(button=1, y_root=100))
        assert window.queue_panel.get_expanded()
        assert slot._on_motion(slot._grip, SimpleNamespace(y_root=80))
        pump()

        assert slot.get_allocated_height() > compact_height
        assert slot._on_release(slot._grip, SimpleNamespace(button=1, y_root=80))

    def test_utility_resizes_linearly_from_its_own_grip(self):
        window = app.window
        window.set_default_size(700, 900)
        window.add_sidebar(Gtk.Label(label="side"), "Side")
        window.show_all()
        pump()
        stack = window.get_child()
        stack.set_stretch(window.browser_slot)
        pump()

        slot = window.utility_slot
        grip = slot._grips[Gtk.PositionType.TOP]
        assert grip.get_visible()
        slot_height_before = slot.get_allocated_height()
        donor_total_before = sum(
            stack._last_heights[child]
            for child in stack._visible_children()
            if child is not slot
        )
        assert slot._on_press(grip, SimpleNamespace(button=1, y_root=100))
        assert slot._on_motion(grip, SimpleNamespace(y_root=90))
        pump()
        first_slot_height = slot.get_allocated_height()
        first_donor_total = sum(
            stack._last_heights[child]
            for child in stack._visible_children()
            if child is not slot
        )
        assert first_slot_height - slot_height_before == (
            donor_total_before - first_donor_total
        )

        assert slot._on_motion(grip, SimpleNamespace(y_root=70.5))
        pump()
        assert slot.get_allocated_height() - slot_height_before == (
            donor_total_before
            - sum(
                stack._last_heights[child]
                for child in stack._visible_children()
                if child is not slot
            )
        )
        final_height = slot.get_allocated_height()
        assert slot._on_release(grip, SimpleNamespace(button=1, y_root=70.5))
        pump()
        assert abs(slot.get_allocated_height() - final_height) <= 1
        assert config.has_option("memory", "utility_panel_share")

    def test_queue_is_below_the_content(self):
        slot = app.window.queue_slot
        root = app.window.get_child()
        assert slot.get_parent() is root
        assert root.get_children().index(slot) > root.get_children().index(
            app.window.browser_slot
        )

    def test_song_pane_is_only_the_song_list(self):
        songpane = app.window.songpane
        assert songpane is app.window.song_scroller
        assert songpane.get_child() is app.window.songlist
        assert not songpane.is_ancestor(app.window.queue_panel)
        assert not app.window.queue_panel.is_ancestor(songpane)

    def test_queue_spans_the_window_in_every_browser(self):
        """The reason for the panel: it doesn't depend on the browser"""
        app.window.queue_panel.set_visible(True)
        app.window.set_default_size(900, 600)
        app.window.show_all()
        names = [browsers.name(b) for b in browsers.browsers]
        assert len(names) > 5
        widths = {}
        for name in names:
            assert app.window.select_browser(name, app.library, app.player)
            pump()
            queue = app.window.queue_panel
            browser = app.window.browser_panel.get_child()
            browser = browser.get_child()
            assert browser is not None
            assert browser.get_parent() is app.window.browser_panel.get_child()
            window_width = app.window.get_child().get_allocation().width
            assert queue.get_allocation().width == window_width, name
            assert queue.translate_coordinates(app.window, 0, 0)[0] == 0, name
            assert queue.get_parent().get_parent() is app.window.queue_slot, name
            # what the browser got is still there, and in its own place
            assert app.window.songpane.get_parent() is not None, name
            assert not app.window.queue_slot.is_ancestor(app.window.songpane), name
            widths[name] = app.window.songpane.get_allocation().width
        # not every browser has the song list beside it, so it's not
        # trivially true for them all
        assert min(widths.values()) < window_width * 0.9

    def test_playlist_uses_its_model(self):
        assert app.window.playlist.q is app.window.queue_panel.model

    def test_enqueue_ends_up_in_the_queue(self):
        """What the browsers rely on: `qltk.enqueue()`, `window.enqueue()`"""
        a = AudioFile({"~filename": "/dev/null/a", "title": "a"})
        b = AudioFile({"~filename": "/dev/null/b", "title": "b"})
        assert not app.window.queue_panel.model.get()

        qltk.enqueue([a])
        app.window.enqueue([b], limit=10)
        assert app.window.queue_panel.model.get() == [a, b]

    def test_queue_command(self):
        """Unlike `handle_line()`, `run()` doesn't hide an error"""
        panel = app.window.queue_panel
        slot = app.window.queue_slot
        registry.run(app, "queue", fsnative("1"))
        assert panel.get_visible()
        assert slot.get_visible()
        registry.run(app, "queue", fsnative("0"))
        assert not panel.get_visible()
        assert not slot.get_visible()
        registry.run(app, "queue", fsnative("t"))
        assert panel.get_visible()
        assert slot.get_visible()
        registry.run(app, "queue", fsnative("t"))
        assert not panel.get_visible()
        assert not slot.get_visible()
        assert not config.getboolean("memory", "queue")

    def test_status_bar_button_follows_the_queue(self):
        button = find_widget(app.window, QueueButton)
        panel = app.window.queue_panel
        button.set_active(True)
        assert panel.get_visible()
        assert config.getboolean("memory", "queue")
        button.set_active(False)
        assert not panel.get_visible()
        assert not config.getboolean("memory", "queue")

    def test_button_follows_the_queue_the_other_way(self):
        button = find_widget(app.window, QueueButton)
        app.window.queue_panel.set_visible(True)
        assert button.get_active()
        app.window.queue_panel.set_visible(False)
        assert not button.get_active()

    def test_queue_button_uses_panel_visibility_and_respects_stretch(self):
        window = app.window
        stack = window.get_child()
        button = find_widget(window, QueueButton)
        assert button.get_sensitive()

        button.set_active(True)
        assert window.queue_slot.get_visible()
        assert window.queue_panel.get_visible()

        stack.set_stretch(window.queue_slot)
        assert not button.get_sensitive()
        assert "stretch" in button.get_tooltip_text().lower()
        button.set_active(False)
        assert button.get_active()
        assert window.queue_slot.get_visible()
        assert window.queue_panel.get_visible()

        stack.set_stretch(window.browser_slot)
        assert button.get_sensitive()
        button.set_active(False)
        assert not window.queue_slot.get_visible()
        assert not window.queue_panel.get_visible()

    def test_refresh(self):
        """Used by the preferences after the time format has changed"""
        app.window.queue_panel.refresh()


class TPanelStackResizing(TestCase):
    """Handles, dragging and the stretch panel, in the real main window"""

    NAMES = ("playback", "sidebar", "browser", "queue", "utility")

    def setUp(self):
        config.init()
        init_fake_app()
        window = app.window
        window.set_default_size(700, 900)
        window.add_sidebar(Gtk.Label(label="side"), "Side")
        window.queue_panel.set_visible(True)
        window.show_all()
        pump()
        self.window = window
        self.stack = window.get_child()

    def tearDown(self):
        destroy_fake_app()
        config.quit()

    def _slot(self, name):
        return getattr(self.window, name + "_slot")

    def _heights(self):
        return {n: self._slot(n).get_allocated_height() for n in self.NAMES}

    def _slots(self):
        return [c for c in self.stack.get_children() if isinstance(c, PanelSlot)]

    def _drag(self, slot, edge, delta):
        """Drag the handle by `delta` pixels (negative: up) and let go."""
        assert self.stack.begin_resize(slot, edge)
        state = self.stack._resize_state
        sign = 1 if edge == Gtk.PositionType.BOTTOM else -1
        self.stack.resize_slot(slot, edge, state["start"] + sign * delta)
        pump()
        during = dict(self.stack._last_heights)
        slot._dragged = True
        self.stack.commit_resize(slot)
        pump()
        return during

    def _filled(self):
        total = sum(
            c.get_allocated_height()
            for c in self.stack.get_children()
            if c.get_visible()
        )
        return abs(total - self.stack.get_allocated_height()) <= 1

    def test_the_browser_stretches_by_default(self):
        assert self.stack.is_stretch(self.window.browser_slot)
        assert self.stack.is_stretch_active(self.window.browser_slot)

    def test_utility_panel_background_tracks_theme_switcher(self):
        switcher = ThemeSwitcher()
        preferences = None
        switcher.enabled()
        try:
            preferences = switcher.PluginPreferences()

            def find_combo(widget):
                if isinstance(widget, Gtk.ComboBoxText):
                    return widget
                if isinstance(widget, Gtk.Container):
                    for child in widget.get_children():
                        combo = find_combo(child)
                        if combo is not None:
                            return combo
                return None

            combo = find_combo(preferences)
            assert combo is not None
            for index in range(combo.get_model().iter_n_children(None)):
                combo.set_active(index)
                pump()
                context = self.window.utility_panel.get_style_context()
                found, expected = context.lookup_color("theme_bg_color")
                assert found
                actual = context.get_background_color(Gtk.StateFlags.NORMAL)
                assert (actual.red, actual.green, actual.blue, actual.alpha) == (
                    expected.red,
                    expected.green,
                    expected.blue,
                    expected.alpha,
                )
        finally:
            if preferences is not None:
                preferences.destroy()
            switcher.disabled()

    def test_every_panel_but_the_stretch_one_has_the_handle_that_faces_it(self):
        for expanded in (False, True):
            self.window.queue_panel.set_expanded(expanded)
            pump()
            children = self.stack.get_children()
            stretch = children.index(self.window.browser_slot)
            for child in self._slots():
                edges = self.stack.grip_edges(child)
                if child is self.window.browser_slot:
                    assert edges == ()
                elif children.index(child) < stretch:
                    assert edges == (Gtk.PositionType.BOTTOM,), (child, expanded)
                else:
                    assert edges == (Gtk.PositionType.TOP,), (child, expanded)

    def test_the_queue_has_its_own_handle_collapsed_or_not(self):
        for expanded in (False, True):
            self.window.queue_panel.set_expanded(expanded)
            pump()
            assert self.stack.grip_edges(self.window.queue_slot) == (
                Gtk.PositionType.TOP,
            )

    def test_a_drag_changes_only_the_dragged_panel_and_the_stretch_panel(self):
        self.window.queue_panel.set_expanded(True)
        pump()
        menu = self.stack.get_children()[0]
        for name in self.NAMES:
            slot = self._slot(name)
            for edge in self.stack.grip_edges(slot):
                before = dict(self.stack._last_heights)
                menu_before = menu.get_allocated_height()
                sign = 1 if edge == Gtk.PositionType.BOTTOM else -1
                assert self.stack.begin_resize(slot, edge)
                state = self.stack._resize_state
                self.stack.resize_slot(slot, edge, state["start"] + sign * 25)
                during = state["heights"]
                changed = {c for c in during if during[c] != before[c]}
                assert changed <= {slot, self.window.browser_slot}, name
                assert sum(during.values()) == sum(before.values()), name
                pump()
                assert menu.get_allocated_height() == menu_before
                self.stack.cancel_resize(slot)
                pump()

    def test_a_drag_only_saves_the_dragged_panel(self):
        self.window.queue_panel.set_expanded(True)
        pump()
        for option in ("playback_panel_share", "utility_panel_share"):
            assert not config.has_option("memory", option)
        self._drag(self.window.sidebar_slot, Gtk.PositionType.BOTTOM, 40)
        assert config.has_option("memory", "sidebar_panel_position")
        for option in ("playback_panel_share", "utility_panel_share"):
            assert not config.has_option("memory", option), option
        assert not config.has_option("memory", "browser_panel_share")

    def test_a_panel_cannot_take_more_than_the_stretch_panel_can_give(self):
        slot = self.window.queue_slot
        self.window.queue_panel.set_expanded(True)
        pump()
        edge = Gtk.PositionType.TOP
        assert self.stack.begin_resize(slot, edge)
        self.stack.resize_slot(slot, edge, 100000)
        pump()
        browser = self.window.browser_slot
        assert self.stack._resize_state["heights"][browser] == browser._minimum_height()
        self.stack.cancel_resize(slot)

    def test_a_drag_down_to_its_title_is_allowed_for_every_panel(self):
        for name in self.NAMES:
            slot = self._slot(name)
            for edge in self.stack.grip_edges(slot):
                assert self.stack.begin_resize(slot, edge)
                self.stack.resize_slot(slot, edge, -100000)
                heights = self.stack._resize_state["heights"]
                assert heights[slot] == slot._minimum_height()
                self.stack.cancel_resize(slot)

    def test_the_stretch_choice_is_saved_and_moves_the_handles(self):
        self.stack.set_stretch(self.window.sidebar_slot)
        pump()
        assert config.get("memory", "panel_stretch") == "sidebarpanel"
        assert self.stack.is_stretch(self.window.sidebar_slot)
        assert not self.stack.is_stretch(self.window.browser_slot)
        assert self.stack.grip_edges(self.window.sidebar_slot) == ()
        # The browser is below it now, so its handle is on top.
        assert self.stack.grip_edges(self.window.browser_slot) == (
            Gtk.PositionType.TOP,
        )
        assert self.stack.grip_edges(self.window.playback_slot) == (
            Gtk.PositionType.BOTTOM,
        )
        assert self._filled()

    def test_the_selected_stretch_panel_cannot_be_hidden(self):
        self.window.browser_slot.set_visible(False)
        pump()
        assert self.window.browser_slot.get_visible()
        assert self.window.browser_panel.get_visible()
        assert self.stack.is_stretch_active(self.window.browser_slot)
        assert self._filled()

    def test_a_selected_queue_stretch_cannot_be_collapsed(self):
        self.stack.set_stretch(self.window.queue_slot)
        assert self.window.queue_panel.get_expanded()
        self.window.queue_panel.set_expanded(False)
        pump()
        queue = self.window.queue_slot
        assert self.stack.is_stretch(queue)
        assert self.window.queue_panel.get_expanded()
        assert self.stack.is_stretch_active(queue)
        assert self._filled()
        assert self.stack.grip_edges(queue) == ()

    def test_layout_changed_is_emitted_when_what_is_in_effect_changes(self):
        seen = []
        self.stack.connect("layout-changed", lambda *args: seen.append(1))
        self.stack.set_stretch(self.window.sidebar_slot)
        assert seen
        del seen[:]
        self.window.queue_slot.set_visible(False)
        assert seen

    def test_a_slot_does_not_ask_for_its_last_height_as_a_minimum(self):
        # Otherwise that would be the window's minimum height too.
        for child in self._slots():
            if child.get_visible():
                minimum, natural = child.get_preferred_height()
                assert minimum == child._box.get_preferred_height()[0]
                assert natural >= minimum
        minimum, _natural = self.stack.get_preferred_height()
        assert minimum < self.stack.get_allocated_height()

    def test_the_window_can_be_made_smaller_in_one_step(self):
        self.window.resize(700, 900)
        pump()
        self.window.resize(700, 500)
        pump()
        assert self.window.get_allocated_height() <= 520

    def test_the_layout_holds_whatever_is_done_to_the_panels(self):
        rng = random.Random(7)
        slots = self._slots()
        for step in range(60):
            action = rng.choice(
                ["drag", "drag", "stretch", "hide", "show", "queue", "move"]
            )
            shown = [s for s in slots if s.get_visible()]
            if action == "drag" and shown:
                slot = rng.choice(shown)
                edges = self.stack.grip_edges(slot)
                if edges:
                    edge = edges[0]
                    if self.stack.begin_resize(slot, edge):
                        self.stack.resize_slot(slot, edge, rng.randint(-50, 700))
                        pump()
                        slot._dragged = True
                        self.stack.commit_resize(slot)
            elif action == "drag":
                pass
            elif action == "stretch":
                self.stack.set_stretch(rng.choice(slots))
            elif action == "hide":
                rng.choice(slots).set_visible(False)
            elif action == "show":
                rng.choice(slots).set_visible(True)
            elif action == "queue":
                panel = self.window.queue_panel
                panel.set_expanded(not panel.get_expanded())
            else:
                order = self.stack.get_children()
                self.stack.reorder_child(rng.choice(slots), rng.randrange(len(order)))
            pump()
            self._check_invariants(step, action)

    def _check_invariants(self, step, action):
        context = (step, action)
        visible = [c for c in self.stack.get_children() if c.get_visible()]
        slots = [c for c in visible if isinstance(c, PanelSlot)]
        # The selected panel stays visible and expanded if it can collapse.
        selected = self.stack.get_stretch()
        assert selected.get_visible(), context
        assert selected._can_stretch(), context
        assert self._filled(), context
        for slot in slots:
            assert slot.get_allocated_height() >= slot._minimum_height() - 1, context
        # The selected panel alone stretches; all other visible panels have one
        # handle on the edge that faces it.
        stretch = [s for s in slots if self.stack.is_stretch_active(s)]
        assert stretch == [selected], context
        if not stretch:
            return
        for slot in slots:
            edges = self.stack.grip_edges(slot)
            if slot is stretch[0]:
                assert edges == (), context
            elif len(slots) > 1:
                assert len(edges) == 1, context
                above = visible.index(slot) < visible.index(stretch[0])
                assert edges == (
                    (Gtk.PositionType.BOTTOM,) if above else (Gtk.PositionType.TOP,)
                ), context
                # and it can be used
                assert self.stack._resize_donor(slot, edges[0]) is stretch[0], context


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
        assert isinstance(app.window.sidebar_panel, SidebarPanel)

    def test_legacy_sidebar_methods_are_aliases(self):
        """The names that plugins used on the main branch"""
        window = app.window
        page = window.add_sidebar(Gtk.Label(label="x"), "Name")
        assert not window.side_book_empty
        assert window.side_book is window.sidebar_panel
        window.hide_side_book()
        assert not window.side_book.get_visible()
        window.remove_sidebar(page)
        assert window.side_book_empty

    def test_layout(self):
        sidebar_panel = app.window.sidebar_panel
        slot = app.window.sidebar_slot
        assert isinstance(slot, PanelSlot)
        assert slot.panel is sidebar_panel
        assert sidebar_panel.get_parent().get_parent() is slot
        # in the main box, above the content and the queue
        assert slot.get_parent() is app.window.get_child()
        children = slot.get_parent().get_children()
        assert children.index(slot) < children.index(app.window.browser_slot)
        assert children.index(slot) < children.index(app.window.queue_slot)

    def test_hidden_while_there_is_nothing_in_it(self):
        self._show()
        assert app.window.sidebar_empty
        assert not app.window.sidebar_panel.get_visible()
        assert not app.window.sidebar_slot.get_visible()

    def test_window_api(self):
        """What the plugins are given, and what they rely on"""
        window = app.window
        label = Gtk.Label(label="x")
        page = window.add_sidebar(label, "Name")
        assert isinstance(page, Gtk.Widget)
        assert not window.sidebar_empty
        assert window.sidebar_panel.get_visible()
        assert window.sidebar_panel.get_tab_label_text(page) == "Name"

        window.hide_sidebar()
        assert not window.sidebar_panel.get_visible()
        assert not window.sidebar_slot.get_visible()
        window.add_sidebar(Gtk.Label(label="y"), "Other")
        assert window.sidebar_panel.get_visible()
        assert window.sidebar_slot.get_visible()

        window.remove_sidebar(page)
        assert not window.sidebar_empty
        assert window.sidebar_panel.get_visible()

    def test_removing_the_last_page(self):
        window = app.window
        page = window.add_sidebar(Gtk.Label(), "Name")
        window.remove_sidebar(page)
        assert window.sidebar_empty
        assert not window.sidebar_panel.get_visible()

    def test_plugin_handler(self):
        """How a `UserInterfacePlugin` ends up in the window"""
        handler = UserInterfacePluginHandler()
        plugin = FakeSidebarPlugin(Gtk.Label(label="from a plugin"))
        handler.plugin_enable(plugin)
        assert not app.window.sidebar_empty
        assert app.window.sidebar_panel.get_visible()
        assert plugin.widget.get_visible()
        handler.plugin_disable(plugin)
        assert app.window.sidebar_empty
        assert not app.window.sidebar_panel.get_visible()

    def test_plugin_without_a_sidebar(self):
        handler = UserInterfacePluginHandler()
        plugin = FakeSidebarPlugin(None)
        handler.plugin_enable(plugin)
        assert app.window.sidebar_empty
        assert not app.window.sidebar_panel.get_visible()
        handler.plugin_disable(plugin)

    def test_spans_the_window_above_the_content(self):
        self._show()
        app.window.add_sidebar(Gtk.Label(label="x"), "Name")
        pump()
        sidebar_panel = app.window.sidebar_panel
        window_width = app.window.get_child().get_allocation().width
        # a pixel more on each side, as the notebook hides its frame at the edge
        assert window_width <= sidebar_panel.get_allocation().width <= window_width + 2
        assert sidebar_panel.translate_coordinates(app.window, 0, 0)[0] <= 0

        content = app.window.browser_panel
        content_y = content.translate_coordinates(app.window, 0, 0)[1]
        assert sidebar_panel.translate_coordinates(app.window, 0, 0)[1] < content_y

    def test_a_tall_page_stays_in_the_strip(self):
        """It used to be pushed up, behind the top bar and its tabs hidden"""
        self._show()
        tall = Gtk.Label(label="tall")
        tall.set_size_request(-1, 500)
        app.window.add_sidebar(tall, "Tall")
        pump()
        sidebar_panel = app.window.sidebar_panel
        below_playback_panel = (
            app.window.playback_panel.translate_coordinates(app.window, 0, 0)[1]
            + app.window.playback_panel.get_allocation().height
        )
        slot = app.window.sidebar_slot
        assert slot.translate_coordinates(app.window, 0, 0)[1] == below_playback_panel
        assert (
            sidebar_panel.translate_coordinates(app.window, 0, 0)[1]
            == below_playback_panel
        )
        assert sidebar_panel.get_allocation().height <= slot.get_allocation().height

    def test_the_real_plugins_do_not_overflow_it(self):
        """The pages of the plugins, which are tall (like the console)"""
        self._show()
        for height in (219, 300, 450):
            page = Gtk.Label(label="x")
            page.set_size_request(-1, height)
            app.window.add_sidebar(page, f"Page {height}")
        pump()
        sidebar_panel = app.window.sidebar_panel
        top = sidebar_panel.translate_coordinates(app.window, 0, 0)[1]
        assert top >= app.window.playback_panel.get_allocation().height
        assert sidebar_panel.get_tab_label(sidebar_panel.get_nth_page(0)).get_mapped()

    def test_spans_the_window_in_every_browser(self):
        self._show()
        app.window.add_sidebar(Gtk.Label(label="x"), "Name")
        window_width = app.window.get_child().get_allocation().width
        for browser in browsers.browsers:
            name = browsers.name(browser)
            assert app.window.select_browser(name, app.library, app.player)
            pump()
            width = app.window.sidebar_panel.get_allocation().width
            assert window_width <= width <= window_width + 2, name

    def test_queue_still_spans_the_window(self):
        self._show()
        app.window.queue_panel.set_visible(True)
        app.window.add_sidebar(Gtk.Label(label="x"), "Name")
        pump()
        width = app.window.get_child().get_allocation().width
        assert app.window.queue_panel.get_allocation().width == width

    def test_browsers_get_the_space_back_when_it_goes(self):
        self._show()
        content = app.window.browser_panel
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
            assert page.get_parent() is app.window.sidebar_panel
            assert app.window.sidebar_panel.get_visible()
