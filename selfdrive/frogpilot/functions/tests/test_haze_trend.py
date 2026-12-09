#!/usr/bin/env python3
import os, random, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import haze_trend as hz  # noqa: E402


def day_name(i):
  return f"2027-{1 + i // 28:02d}-{1 + i % 28:02d}"


def drive_day(t, i, edge, frames=300, night=False, noise=0.15, seed=0):
  rnd = random.Random(seed * 1000 + i)
  for _ in range(frames):
    t.add(day_name(i), edge + rnd.uniform(-noise, noise), 30 if night else 120, False)


class TestHaze(unittest.TestCase):
  def test_clean_glass_stays_quiet(self):
    # day-to-day swings like Stephen's real drives (about 5.5 to 11): never flagged
    t = hz.HazeTrend()
    real = [9.3, 7.9, 11.1, 5.5, 8.1]
    for i in range(80):
      drive_day(t, i, real[i % 5] * random.Random(i).uniform(0.9, 1.1))
      self.assertFalse(t.evaluate())

  def test_slow_haze_build_up_is_flagged_then_cleared_by_cleaning(self):
    t = hz.HazeTrend()
    for i in range(20):
      drive_day(t, i, 3.0)
    for i in range(20, 60):                       # haze slowly takes ~45% off over 6 weeks
      drive_day(t, i, 3.0 * (1 - 0.45 * (i - 20) / 40))
      t.evaluate()
    self.assertTrue(t.hazy)
    t.mark_cleaned(day_name(59))
    self.assertFalse(t.evaluate())                # no recent days since cleaning yet: stays quiet
    for i in range(60, 67):
      drive_day(t, i, 3.0)
    self.assertFalse(t.evaluate())

  def test_night_and_fogged_frames_are_ignored(self):
    t = hz.HazeTrend()
    for i in range(20):
      drive_day(t, i, 3.0)
    for i in range(20, 30):
      drive_day(t, i, 1.0, night=True)            # dark frames: not counted
      t.add(day_name(i), 0.5, 150, True)          # fogged frames: not counted
    self.assertFalse(t.evaluate())

  def test_needs_a_week_of_history(self):
    t = hz.HazeTrend()
    for i in range(5):
      drive_day(t, i, 3.0 if i < 2 else 1.5)
    self.assertFalse(t.evaluate())

  def test_one_dull_day_is_not_enough(self):
    t = hz.HazeTrend()
    for i in range(20):
      drive_day(t, i, 3.0)
    drive_day(t, 20, 1.5)                         # two overcast or wet days in a week
    drive_day(t, 21, 1.5)
    for i in range(22, 27):
      drive_day(t, i, 3.0)
    self.assertFalse(t.evaluate())

  def test_save_load(self):
    t = hz.HazeTrend()
    drive_day(t, 0, 3.0)
    t.mark_cleaned("2027-01-01")
    with tempfile.TemporaryDirectory() as d:
      p = os.path.join(d, "h.json")
      t.save(p)
      u = hz.HazeTrend.load(p)
    self.assertEqual(u.cleaned, "2027-01-01")
    self.assertIn("2027-01-01", u.days)


if __name__ == "__main__":
  unittest.main()
