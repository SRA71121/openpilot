#!/usr/bin/env python3
import unittest

from openpilot.selfdrive.frogpilot.functions.blindspot_guard import BlindSpotGuard, MAX_LAT_ACCEL

DT = 0.05


def run(seconds, **kw):
  g = BlindSpotGuard()
  args = dict(enabled=True, v_ego=25.0, lat_active=True, left_blinker=False, right_blinker=False,
              left_bsm=False, right_bsm=False, l0=-1.6, r0=1.6, lp=0.9, rp=0.9)
  args.update(kw)
  out = []
  for _ in range(int(seconds / DT)):
    out.append(g.update(DT, **args) * 25.0 ** 2)
  return out, g


class TestBlindSpotGuard(unittest.TestCase):
  def test_steers_back_from_left(self):
    out, g = run(2, left_blinker=True, left_bsm=True, l0=-1.0, r0=2.2)   # left tire 4 in from the line
    self.assertGreater(out[-1], 0.5)          # firm push right
    self.assertLessEqual(max(out), MAX_LAT_ACCEL + 1e-6)
    self.assertTrue(g.active)

  def test_steers_back_from_right(self):
    out, _ = run(2, right_blinker=True, right_bsm=True, l0=-2.2, r0=1.0)
    self.assertLess(out[-1], -0.5)

  def test_needs_all_three(self):
    for kw in (dict(left_blinker=True, l0=-1.0, r0=2.2),                 # no car in the mirror
               dict(left_bsm=True, l0=-1.0, r0=2.2),                     # no blinker
               dict(left_blinker=True, left_bsm=True)):                  # not drifting over
      out, _ = run(2, **kw)
      self.assertEqual(max(abs(x) for x in out), 0.0)

  def test_off_when_disabled_or_slow(self):
    for kw in (dict(enabled=False), dict(v_ego=5.0), dict(lat_active=False)):
      out, _ = run(2, left_blinker=True, left_bsm=True, l0=-1.0, r0=2.2, **kw)
      self.assertEqual(max(abs(x) for x in out), 0.0)


if __name__ == "__main__":
  unittest.main()
