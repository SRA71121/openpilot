#!/usr/bin/env python3
import unittest

from openpilot.selfdrive.frogpilot.functions.curve_guard import CurveGuard, HALF_WIDTH, TOTAL_MAX_ACC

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
    self.assertLessEqual(max(abs(p) for p in pushes), TOTAL_MAX_ACC + 1e-6)

  def test_comfortable_car_only_gets_the_inside_bias(self):
    _, pushes = simulate(20)                   # tire 20 in from the line: only the gentle inside bias, no line push
    self.assertLess(max(abs(p) for p in pushes), 0.5)

  def test_no_ping_pong(self):
    _, pushes = simulate(0, seconds=30)       # model cuts to the inside line: the bias first leans in, then both push out
    flips = sum(1 for a, b in zip(pushes, pushes[1:]) if a * b < 0)
    self.assertLessEqual(flips, 1)            # one hand-off, never back and forth

  def test_straights_ignored(self):
    _, pushes = simulate(-2, curve=0.0)
    self.assertEqual(max(abs(p) for p in pushes), 0.0)


def curve_run(v=20.0, curve=0.005, pre=3.0, dur=10.0, post=6.0, model_wide=0.0):
  """Straight, then a curve the model can see 3 s ahead, then straight. model_wide: how far (m) the model drifts
  toward the outside while in the curve. Returns [(t, car position in inches toward the inside, push m/s^2)]."""
  cg = CurveGuard()
  y, hd, look, out = 0.0, 0.0, v * 1.5, []
  for i in range(int((pre + dur + post) / DT)):
    t = i * DT
    in_c = pre <= t < pre + dur
    ahead = curve if pre - 3.0 <= t < pre + dur else 0.0
    pref = model_wide if in_c else 0.0      # + = left = outside of a right-hand curve
    l0, r0 = -1.6 + y, 1.6 + y
    k_model_left = 2.0 * (pref - y) / look ** 2 - 2.0 * hd / look
    dk = cg.update(DT, True, v, True, False, False, curve if in_c else 0.0, l0, r0, 0.9, 0.9, ahead)
    hd += v * (k_model_left - dk) * DT
    y += v * hd * DT
    out.append((t, -y / 0.0254, dk * v * v))
  return out


class TestCurveBias(unittest.TestCase):
  def test_starts_before_the_curve(self):
    out = curve_run()
    at_entry = [p for t, p, _ in out if abs(t - 3.0) < 1e-6][0]
    self.assertGreater(at_entry, 3.0)           # already ~4 in toward the inside when the curve starts

  def test_holds_about_six_inches_inside(self):
    out = curve_run()
    mid = [p for t, p, _ in out if 7.0 <= t < 12.0]
    self.assertTrue(all(4.5 < p < 7.5 for p in mid))

  def test_fights_a_model_that_drifts_wide(self):
    out = curve_run(model_wide=0.30)            # model alone would sit 12 in toward the outside
    worst = min(p for t, p, _ in out if 3.0 <= t < 13.0)
    self.assertGreater(worst, -3.0)
    late = [p for t, p, _ in out if 9.0 <= t < 13.0]
    self.assertTrue(all(p > 4.0 for p in late))

  def test_lets_go_after_the_curve(self):
    out = curve_run()
    end = [(p, a) for t, p, a in out if t > 17.5]
    self.assertTrue(all(abs(p) < 1.0 and a == 0.0 for p, a in end))

  def test_no_bias_on_straights(self):
    self.assertEqual(max(abs(a) for _, _, a in curve_run(curve=0.0)), 0.0)

  def test_no_bias_when_steering_is_maxed(self):
    self.assertEqual(max(abs(a) for _, _, a in curve_run(curve=0.012)), 0.0)   # 4.8 m/s^2 at 45 mph

  def test_no_ping_pong(self):
    pushes = [a for _, _, a in curve_run(model_wide=0.30)]
    flips = sum(1 for a, b in zip(pushes, pushes[1:]) if a * b < 0)
    self.assertEqual(flips, 0)


if __name__ == "__main__":
  unittest.main()
