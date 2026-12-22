import unittest
from unittest.mock import patch

import bean_film as film
from bean_film import np


class MotionTest(unittest.TestCase):
    def test_wave_mask(self):
        image = np.full((1920, 1440, 3), 120, np.uint8)
        start = film.liquid(image, 0)
        end = film.liquid(image, .25)
        self.assertTrue(np.array_equal(start[1300:], image[1300:]))
        self.assertTrue(np.array_equal(end[:, :510], image[:, :510]))
        self.assertFalse(np.array_equal(start[890:960], end[890:960]))
        self.assertFalse(np.array_equal(start[1205:1250], end[1205:1250]))
        self.assertEqual(image.min(), 120)

    def test_focus_does_not_superimpose_subjects(self):
        dark = np.zeros((64, 64, 3), np.uint8)
        light = np.full_like(dark, 255)
        original = [dark]*4+[light]*4
        blended = list(film.focus_bridge(original[:4], original[4:]))
        self.assertTrue(np.array_equal(blended, original))

    def test_cue_times_survive_transitions(self):
        with patch.object(film, 'shot', return_value=np.zeros((48, 48, 3), np.uint8)):
            for cuts in film.CUTS.values():
                actual = [(i, j) for _, i, j, _ in film.timeline({}, cuts, 48, 48)]
                expected = [(i, j) for i, cut in enumerate(cuts)
                            for j in range(round(cut[0]*film.RATE))]
                self.assertEqual(actual, expected)
