import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import rain_follow as rf  # noqa: E402

MPH = 0.44704
NORMAL = 1.75


def gap_m(mph):
  v = mph * MPH
  return rf.rain_t_follow(v, NORMAL) * v


class TestRainFollow(unittest.TestCase):
  def test_no_change_below_40(self):
    self.assertEqual(rf.rain_t_follow(20 * MPH, NORMAL), NORMAL)
    self.assertEqual(rf.rain_t_follow(39 * MPH, NORMAL), NORMAL)

  def test_100m_at_75_and_holds(self):
    self.assertAlmostEqual(gap_m(75), 100.0, places=3)
    self.assertAlmostEqual(gap_m(85), 100.0, places=3)

  def test_grows_without_drops(self):
    prev = 0
    for mph in range(40, 76):
      g = gap_m(mph)
      self.assertGreaterEqual(g, prev - 1e-9)
      prev = g
    # starts at the normal gap at 40 mph: no jump
    self.assertAlmostEqual(gap_m(40), NORMAL * 40 * MPH, places=3)


if __name__ == "__main__":
  unittest.main()
