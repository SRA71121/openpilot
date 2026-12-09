#!/usr/bin/env python3
import unittest

from openpilot.selfdrive.frogpilot.functions.curve_guard import CurveGuard, HALF_WIDTH, MAX_LAT_ACCEL

DT = 0.05


def simulate(cut_to_gap_in, seconds=20.0, v=20.0, enabled=True, curve=0.005):
  """A model that cuts a curve: it wants the right tire `cut_to_gap_in` inches from the right line."""
  cg = CurveGuard()
  pref = -(1.6 - HALF_WIDTH - cut_to_gap_in * 0.0254)   # car position, + = left of center
  y, hd, look = 0.0, 0.0, v * 1.5
  ys, pushes = [], []
  for _ in range(int(seconds / DT)):
    l0, r0 = -1.6 + y, 1.6 + y
    k_model_left = 2.0 * (pref - y) / look ** 2 - 2.0 * hd / look
    dk = cg.update(DT, enabled, v, True, False, False, curve, l0, r0, 0.9, 0.9)
    hd += v * (k_model_left - dk) * DT
    y += v * hd * DT
    ys.append(y)
    pushes.append(dk * v * v)
  gap_r = 1.6 + ys[-1] - HALF_WIDTH
  return gap_r / 0.0254, pushes


class TestCurveGuard(unittest.TestCase):
  def test_keeps_tire_off_the_line(self):
    gap_off, _ = simulate(-2, enabled=False)   # model alone puts the tire 2 in over the line
    gap_on, pushes = simulate(-2)
    self.assertLess(gap_off, 0)
    self.assertGreater(gap_on, 4)              # guard holds the tire clearly inside the lane
    self.assertLessEqual(max(abs(p) for p in pushes), MAX_LAT_ACCEL + 1e-6)

  def test_leaves_comfortable_car_alone(self):
    _, pushes = simulate(20)                   # tire 20 in from the line: nothing to do
    self.assertEqual(max(abs(p) for p in pushes), 0.0)

  def test_no_ping_pong(self):
    _, pushes = simulate(0, seconds=30)
    flips = sum(1 for a, b in zip(pushes, pushes[1:]) if a * b < 0)
    self.assertEqual(flips, 0)

  def test_straights_ignored(self):
    _, pushes = simulate(-2, curve=0.0)
    self.assertEqual(max(abs(p) for p in pushes), 0.0)


if __name__ == "__main__":
  unittest.main()
