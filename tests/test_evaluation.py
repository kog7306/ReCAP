"""Checks on the paper's event timing, service threshold and intervention draws."""

import unittest

from recap.study.controls import admit, configure
from recap.study.metrics import Availability, restricted


class RestrictedTimeTests(unittest.TestCase):
    def test_same_tick_and_last_tick(self):
        self.assertEqual(restricted([(499, True), (499, True)], 2), (499, 1))
        self.assertEqual(restricted([(499, True)], 2), (499, 0))

    def test_ambiguous_return(self):
        self.assertEqual(restricted([(3, None), (4, True)], 1), (None, None))
        self.assertEqual(restricted([(3, None), (3, True)], 1), (3, 1))
        self.assertEqual(restricted([(3, None), (4, False)], 2), (499, 0))


class AvailabilityTests(unittest.TestCase):
    def test_phase_and_access_boundaries(self):
        a = Availability()
        self.assertIsNone(a.step(0, False, 4, 4))
        self.assertIs(a.step(0, False, 16, 15), True)
        self.assertIs(a.step(0, False, 1, 0), False)
        self.assertIsNone(a.step(1, False, 0, 0))
        self.assertIs(a.step(1, True, 0, None), False)

    def test_empty_ticks_and_incomplete_record(self):
        a = Availability()
        self.assertTrue(a.step(1, False, 5, 5))
        for _ in range(10):
            self.assertTrue(a.step(1, False, 0, 0))
        self.assertIsNone(a.step(1, False, 0, None))
        self.assertIsNone(a.step(1, False, 1, 1))
        self.assertIsNone(a.step(1, None, 6, 6))


class InterventionTests(unittest.TestCase):
    def test_draw_is_shared_across_intermediate_arms(self):
        for epoch in range(1, 33):
            flags = [
                admit("TEST001", 1, "blue_agent_0", "host", epoch, a) for a in ("A25", "A50", "A75")
            ]
            self.assertEqual(flags, sorted(flags))

    def test_invalid_repeat_is_rejected(self):
        with self.assertRaises(ValueError):
            configure(None, "TEST001", "O1", 1)
        with self.assertRaises(ValueError):
            configure(None, "TEST001", "A25", 0)
