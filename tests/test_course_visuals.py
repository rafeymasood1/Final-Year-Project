"""Narrated visuals preserve whole sentences and fit them without truncation."""
import unittest

from PySide6.QtWidgets import QApplication

from dydact.course.hero import LessonHero, text_phrases

APP = QApplication.instance() or QApplication([])


class SentenceVisualTests(unittest.TestCase):
    def test_long_sentence_is_not_cut_at_nine_words(self):
        sentence = "Selecting tells Illustrator which object to change before you move it or choose a new fill color."
        self.assertEqual(text_phrases(sentence), (sentence,))

    def test_colons_and_semicolons_stay_with_their_sentence(self):
        first = "Fill has two parts: choose a color; then close the picker."
        self.assertEqual(text_phrases(first + " Your tile is ready!"), (first, "Your tile is ready!"))

    def test_quotes_abbreviations_and_decimal_values_do_not_create_fragments(self):
        self.assertEqual(text_phrases('Choose a value, e.g. 1.5 pixels. Then click "OK."'),
                         ('Choose a value, e.g. 1.5 pixels.', 'Then click "OK."'))

    def test_empty_text_has_no_empty_displays(self):
        self.assertEqual(text_phrases("  \n "), ())

    def test_legacy_fragment_list_cannot_override_whole_sentence_displays(self):
        hero = LessonHero()
        self.addCleanup(hero.close)
        text = "This sentence stays together even when older metadata divides its words. Here is the next sentence."
        hero.present("Concept", text, ("This sentence stays", "together even when", "older metadata divides its words."))
        hero._transition.stop()
        self.assertEqual(hero._phrases, text_phrases(text))
        hero.position(1, 1000)
        self.assertEqual(hero._index, 0)
        hero.position(999, 1000)
        self.assertEqual(hero._index, 0)
        hero.sentence(1)
        self.assertEqual(hero._index, 1)

    def test_long_sentence_layout_wraps_and_fits_without_removing_words(self):
        hero = LessonHero()
        self.addCleanup(hero.close)
        text = ("Look for an outline and small handles around your rectangle, because those handles resize "
                "the shape while dragging between them moves the entire object to a different position.")
        layout, height = hero._sentence_layout(text, 800, 110, 48)
        self.assertEqual(layout.text(), text)
        self.assertLessEqual(height, 110)
        self.assertGreater(layout.lineCount(), 1)


if __name__ == "__main__":
    unittest.main()
