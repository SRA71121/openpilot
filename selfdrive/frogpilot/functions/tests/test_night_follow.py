import unittest

from openpilot.selfdrive.frogpilot.functions import night_follow as nf

MPH = 0.44704


class TestNightFollow(unittest.TestCase):
  def test_day_unchanged(self):
    self.assertEqual(nf.t_follow(1.25, False, 3.0, 30.0), 1.25)

  def test_night_uses_night_gap(self):
    self.assertAlmostEqual(nf.t_follow(1.25, True, 3.0, 45 * MPH), 3.0)

  def test_capped_at_camera_range(self):
    t = nf.t_follow(1.25, True, 3.0, 80 * MPH)
    self.assertAlmostEqual(t * 80 * MPH, 100.0, places=3)

  def test_never_below_relaxed_or_existing(self):
    self.assertEqual(nf.t_follow(1.25, True, 1.0, 20.0), 1.75)
    self.assertEqual(nf.t_follow(3.5, True, 3.0, 10.0), 3.5)


if __name__ == "__main__":
  unittest.main()
