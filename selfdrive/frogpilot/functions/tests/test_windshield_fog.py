#!/usr/bin/env python3
import unittest

from openpilot.selfdrive.frogpilot.functions.windshield_fog import FogCheck, looks_fogged


class TestWindshieldFog(unittest.TestCase):
  def test_rules(self):
    self.assertTrue(looks_fogged(1.4, 32))    # Dec 7 fogged glass
    self.assertFalse(looks_fogged(0.9, 24))   # parked in the dark
    self.assertFalse(looks_fogged(3.5, 30))   # clear night road
    self.assertFalse(looks_fogged(5.0, 60))   # daytime

  def test_needs_three_in_a_row(self):
    fc = FogCheck()
    fc.update(0.5, 26)  # startup black frame ignored
    self.assertFalse(fc.update(1.4, 32))
    self.assertFalse(fc.update(1.4, 32))
    self.assertFalse(fc.update(3.0, 30))      # one clear frame resets the count
    for _ in range(2):
      self.assertFalse(fc.update(1.4, 32))
    self.assertTrue(fc.update(1.4, 32))

  def test_clears_after_two(self):
    fc = FogCheck()
    for _ in range(4):
      fc.update(1.4, 32)
    self.assertTrue(fc.update(3.0, 30))       # one clear frame isn't enough
    self.assertFalse(fc.update(3.0, 30))


if __name__ == "__main__":
  unittest.main()
