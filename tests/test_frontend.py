"""Check actual widget geometry across changing lesson and frontend states."""
import unittest
import ctypes
from ctypes import wintypes

from PySide6.QtWidgets import QApplication

from dydact.ui.frontend import LOGO, PromptBox

APP = QApplication.instance() or QApplication([])


class FrontendTests(unittest.TestCase):
    def setUp(self):
        self.box = PromptBox(APP.primaryScreen())
        self.addCleanup(self.box.close)
        self.page = self.box.course_page
        self.box.show_mode("course")

    def state(self, text="Choose the highlighted tool."):
        self.page.set_state("Take a tour", "Step 4 of 18", text, (3, 18), True, "Skip")

    def test_narration_has_no_side_card_or_empty_control_strip(self):
        self.state()
        self.page.set_immersive(True)
        self.page.set_next_visible(False)
        self.assertTrue(self.box.card.isHidden())
        self.assertTrue(self.box.course_controls.isHidden())
        self.assertEqual(self.box.size().width(), LOGO)
        self.assertEqual(self.box.size().height(), LOGO)

    def test_lesson_click_requests_focus_after_action_but_query_and_pause_do_not(self):
        requests = []
        self.box.lesson_focus_requested.connect(lambda: requests.append(True))
        self.state()
        self.page.replay_btn.click()
        APP.processEvents()
        self.assertEqual(requests, [True])
        self.page.set_paused(True)
        self.box._request_lesson_focus()
        self.box.show_mode("query")
        self.box._request_lesson_focus()
        self.assertEqual(requests, [True])

    def test_lesson_mouse_activation_keeps_click_without_activating_window(self):
        self.state()
        msg = wintypes.MSG()
        msg.message = 0x0021
        self.assertEqual(self.box.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg)), (True, 3))

    def test_practice_shows_only_content_sized_action_strip(self):
        self.state()
        self.page.next_btn.setText("I did it")
        self.page.set_immersive(True)
        self.assertTrue(self.box.card.isHidden())
        self.assertFalse(self.box.course_controls.isHidden())
        self.assertEqual(self.box.compact_next.text(), "I did it")
        self.assertLess(self.box.height(), 130)
        self.assertGreater(self.box.height(), 95)
        self.assertGreater(self.box.course_controls.height(), 35)
        self.assertLess(self.box.course_controls.width(), 400)

    def test_shorter_text_and_cleared_hints_shrink_card(self):
        self.state("A detailed explanation of the highlighted tool and how to use it. " * 6)
        large = self.box.card.height()
        self.state("Choose Selection.")
        short = self.box.card.height()
        self.assertLess(short, large)
        self.page.set_hint("A longer explanation of why the tool cannot be found. " * 5)
        hinted = self.box.card.height()
        self.assertGreater(hinted, short)
        self.page.set_hint("")
        self.assertEqual(self.box.card.height(), short)

    def test_empty_lesson_content_has_no_card(self):
        self.state("")
        self.assertTrue(self.box.card.isHidden())
        self.assertEqual(self.box.height(), LOGO)

    def test_mode_changes_restore_correct_surface(self):
        self.state()
        self.page.set_immersive(True)
        self.page.set_next_visible(False)
        self.box.show_mode("query")
        self.assertFalse(self.box.card.isHidden())
        self.assertTrue(self.box.course_controls.isHidden())
        self.assertFalse(self.box.input.isHidden())
        self.box.show_mode("settings")
        self.assertFalse(self.box.card.isHidden())
        self.box.minimize()
        self.assertEqual(self.box.size().width(), LOGO)
        self.assertEqual(self.box.size().height(), LOGO)

    def test_narration_controls_remain_accessible_in_d_menu(self):
        self.state()
        self.page.set_immersive(True)
        self.page.set_next_visible(False)
        self.box.toggle_menu()
        self.assertFalse(self.box.menu.isHidden())
        self.assertFalse(self.box.menu_mute.isHidden())
        self.box.menu_mute.click()
        self.assertTrue(self.page.mute_btn.isChecked())
        self.assertTrue(self.box.menu.isHidden())

    def test_pause_remains_available_in_d_menu_during_narration(self):
        self.state()
        self.page.set_immersive(True)
        self.page.set_next_visible(False)
        self.box.toggle_menu()
        self.assertFalse(self.box.menu_pause.isHidden())
        clicks = []
        self.page.pause_clicked.connect(lambda: clicks.append(True))
        self.box.menu_pause.click()
        self.assertEqual(clicks, [True])
        self.page.set_immersive(False)
        self.page.set_paused(True)
        self.box.toggle_menu()
        self.assertEqual(self.box.menu_pause.text(), "Resume lesson")
        self.assertFalse(self.page.replay_btn.isEnabled())

    def test_step_help_expands_and_resets_for_the_next_action(self):
        self.state()
        self.page.set_details("Draw a tile", "One rectangle on the artboard.",
                              "Cancel the size dialog and drag instead of clicking.")
        self.assertFalse(self.page.expected.isHidden())
        self.assertTrue(self.page.help_text.isHidden())
        short = self.box.height()
        self.page.help_btn.click()
        self.assertFalse(self.page.help_text.isHidden())
        self.assertGreater(self.box.height(), short)
        self.state("Choose Selection.")
        self.assertTrue(self.page.help_text.isHidden())
        self.assertTrue(self.page.help_btn.isHidden())
        self.assertFalse(self.page.help_btn.isChecked())

    def test_action_details_do_not_leak_into_centered_concepts(self):
        self.state()
        self.page.set_details("Select", "An outline.", "Press V.")
        self.page.help_btn.click()
        self.page.set_immersive(True)
        for widget in (self.page.step_title, self.page.expected, self.page.help_btn, self.page.help_text):
            self.assertTrue(widget.isHidden())

    def test_automatic_practice_has_no_confirmation_button_and_help_exposes_skip(self):
        self.state()
        self.page.set_details("Draw", "One rectangle", "Drag on the artboard.")
        self.page.set_automatic(True)
        self.assertTrue(self.page.next_btn.isHidden())
        self.assertFalse(self.page.detection_status.isHidden())
        self.page.help_btn.click()
        self.assertFalse(self.page.next_btn.isHidden())
        self.assertEqual(self.page.next_btn.text(), "Skip step")
        self.page.help_btn.click()
        self.assertTrue(self.page.next_btn.isHidden())


if __name__ == "__main__":
    unittest.main()
