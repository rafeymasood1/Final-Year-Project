"""Check actual widget geometry across changing lesson and frontend states."""
import unittest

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


if __name__ == "__main__":
    unittest.main()
