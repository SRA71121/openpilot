#!/usr/bin/env python3
"""python3 selfdrive/frogpilot/functions/tests/test_smooth_follow.py"""
import math, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import smooth_follow as sf  # noqa: E402

MPH = 0.44704
DT = 0.05
T_FOLLOW = 1.45


def yoyo(t):
  """Stephen's lead: 50 51 52 57 52 51 50 53 mph, changing every couple of seconds."""
  seq = [50, 51, 52, 57, 52, 51, 50, 53]
  return seq[int(t / 1.5) % len(seq)] * MPH


def run(s, secs, v_lead_fn, v_ego=55 * MPH, d_rel=40.0, a_lead_fn=lambda t: 0.0, t0=0.0, d_fn=None):
  t = t0
  while t < t0 + secs:
    s.update(True, v_ego, True, d_fn(t) if d_fn else d_rel, v_lead_fn(t), a_lead_fn(t), T_FOLLOW)
    t += DT
  return t


class TestSmoothFollow(unittest.TestCase):
  def test_yoyo_lead_gets_smoothed(self):
    s = sf.SmoothFollow(DT)
    vs = []
    t = 0.0
    while t < 30.0:
      s.update(True, 55 * MPH, True, 40.0, yoyo(t), 0.0, T_FOLLOW)
      if t > 10.0:
        self.assertTrue(s.smoothing, f"not smoothing at {t:.1f}s")
        vs.append(s.v_smooth / MPH)
      t += DT
    self.assertLess(max(vs) - min(vs), 3.5)          # raw swings 7 mph
    self.assertAlmostEqual(s.extra_t_follow, sf.EXTRA_T_FOLLOW)

  def test_steady_lead_never(self):
    s = sf.SmoothFollow(DT)
    run(s, 30.0, lambda t: (55 + 0.4 * math.sin(t)) * MPH)
    self.assertFalse(s.erratic)
    self.assertEqual(s.extra_t_follow, 0.0)

  def test_steady_slowdown_is_not_erratic(self):
    s = sf.SmoothFollow(DT)
    run(s, 12.0, lambda t: max(60 - 1.5 * t, 42) * MPH, d_rel=60.0)   # 60 -> 45 mph over 10 s
    self.assertFalse(s.erratic)

  def test_real_braking_bypasses_at_once(self):
    s = sf.SmoothFollow(DT)
    t = run(s, 15.0, yoyo)
    self.assertTrue(s.smoothing)
    s.update(True, 55 * MPH, True, 40.0, 48 * MPH, -3.0, T_FOLLOW)   # lead brakes hard
    self.assertFalse(s.smoothing)
    self.assertTrue(s.bypass)
    run(s, 2.0, yoyo, t0=t)                                           # still held for 3 s
    self.assertTrue(s.bypass)

  def test_closing_gap_bypasses(self):
    s = sf.SmoothFollow(DT)
    run(s, 15.0, yoyo)
    s.update(True, 55 * MPH, True, 20.0, 40 * MPH, 0.0, T_FOLLOW)     # 15 mph closing at 20 m: TTC 3 s
    self.assertTrue(s.bypass)

  def test_short_gap_bypasses(self):
    s = sf.SmoothFollow(DT)
    run(s, 15.0, yoyo)
    s.update(True, 55 * MPH, True, 15.0, 55 * MPH, 0.0, T_FOLLOW)     # far under the normal ~42 m
    self.assertTrue(s.bypass)

  def test_lead_far_below_average_bypasses(self):
    s = sf.SmoothFollow(DT)
    run(s, 15.0, yoyo)
    s.update(True, 55 * MPH, True, 40.0, 42 * MPH, 0.0, T_FOLLOW)     # ~10 mph under its average
    self.assertTrue(s.bypass)

  def test_new_lead_starts_over(self):
    s = sf.SmoothFollow(DT)
    run(s, 15.0, yoyo)
    self.assertTrue(s.erratic)
    s.update(True, 55 * MPH, True, 70.0, 55 * MPH, 0.0, T_FOLLOW)     # 30 m jump: a different car
    self.assertFalse(s.erratic)

  def test_off_when_not_engaged_or_slow(self):
    s = sf.SmoothFollow(DT)
    run(s, 15.0, yoyo)
    s.update(False, 55 * MPH, True, 40.0, 50 * MPH, 0.0, T_FOLLOW)
    self.assertFalse(s.smoothing)
    s2 = sf.SmoothFollow(DT)
    run(s2, 15.0, lambda t: yoyo(t) * 0.2, v_ego=10 * MPH, d_rel=12.0)
    self.assertFalse(s2.erratic)


if __name__ == "__main__":
  unittest.main()
