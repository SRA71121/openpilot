import random
import unittest

from openpilot.selfdrive.frogpilot.functions.ghost_lane import FADE_S, LIMIT, MAX_S, GhostLane, plan_offset

DT = 0.05
V = 10.0  # m/s, ~22 mph


def step(g, lp=0.95, rp=0.95, k=0.0, ahead=0.0, plan=0.0, v=V, steer=0.0, pressed=False, blinker=False, lc=False, on=True, yaw=0.0, l0=-1.8, r0=1.8):
  return g.update(DT, on, v, steer, pressed, blinker, lc, l0, r0, lp, rp, k, ahead, plan, yaw)


def run(g, s, **kw):
  for _ in range(round(s / DT)):
    step(g, **kw)
  return g


def vanished(k=0.0, **kw):
  g = run(GhostLane(), 3.0, k=k, **kw)
  step(g, lp=0.7, rp=0.7, k=k, **kw)   # they fade first
  step(g, lp=0.05, rp=0.05, k=k, **kw)
  return g


class TestGhostLane(unittest.TestCase):
  def test_clear_lines_change_nothing(self):
    g = run(GhostLane(), 5.0)
    self.assertFalse(g.active)
    self.assertEqual(g.limit(0.05), 0.05)

  def test_lines_vanish_on_a_straight(self):
    g = vanished()
    self.assertTrue(g.active)
    self.assertAlmostEqual(g.limit(0.05) * V ** 2, LIMIT)
    self.assertAlmostEqual(g.limit(-0.05) * V ** 2, -LIMIT)
    self.assertEqual(g.limit(0.0005), 0.0005)   # small corrections go through: it never adds steering

  def test_swinging_plan_is_held_dec29(self):
    # the plan flipping between straight on and a left turn, as at 8:29:49 PM
    random.seed(1)
    g = vanished()
    for i in range(60):
      wild = -0.03 if (i // 5) % 2 else random.uniform(-0.002, 0.002)
      step(g, lp=0.1, rp=0.1, k=wild, plan=wild * 80)
      self.assertTrue(g.active, i)
      self.assertLessEqual(abs(g.limit(wild)) * V ** 2, LIMIT + 1e-9)

  def test_real_turn_lets_go(self):
    for sgn in (1, -1):
      g = vanished()
      run(g, 0.6, lp=0.1, rp=0.1, k=sgn * 0.03, plan=sgn * 2.0)
      self.assertFalse(g.active)
      self.assertEqual(g.why, "turn")
      self.assertEqual(g.limit(sgn * 0.03), sgn * 0.03)

  def test_never_starts_in_or_before_a_curve(self):
    self.assertFalse(vanished(k=0.006).active)                    # 0.6 m/s^2 of curve
    self.assertFalse(vanished(ahead=0.9).active)                  # curve coming
    self.assertFalse(vanished(steer=15.0).active)
    self.assertFalse(vanished(plan=1.0).active)                   # already planning a steady turn

  def test_never_starts_without_a_known_road(self):
    g = run(GhostLane(), 1.0)
    self.assertFalse(step(g, lp=0.05, rp=0.05))                   # not clear long enough
    g = run(GhostLane(), 3.0)
    run(g, 5.0, lp=0.7, rp=0.7)
    self.assertFalse(step(g, lp=0.05, rp=0.05))                   # too long ago
    g = run(GhostLane(), 3.0)
    self.assertFalse(run(g, 2.0, lp=0.05, rp=0.9).active)         # one good line is enough for the camera

  def test_driver_always_wins(self):
    for kw in ({"pressed": True}, {"blinker": True}, {"lc": True}, {"v": 5.0}, {"on": False}):
      g = vanished()
      self.assertFalse(step(g, lp=0.05, rp=0.05, **kw), kw)
      self.assertEqual(g.limit(0.05), 0.05)
      self.assertFalse(run(g, 1.0, lp=0.05, rp=0.05).active)      # and it doesn't grab it back
      self.assertFalse(vanished(**kw).active, kw)

  def test_paint_back(self):
    g = vanished()
    run(g, 1.0, lp=0.05, rp=0.05)
    run(g, 0.2)
    self.assertTrue(g.active)
    run(g, 0.15)
    self.assertFalse(g.active)
    self.assertEqual(g.why, "paint")

  def test_time_limit_opens_gradually(self):
    g = vanished()
    run(g, MAX_S, lp=0.05, rp=0.05)
    self.assertLess(g.limit(1.0) * V ** 2, LIMIT + 0.15)
    last = g.limit(1.0)
    for _ in range(round((FADE_S - 0.1) / DT)):
      step(g, lp=0.05, rp=0.05)
      now = g.limit(1.0)
      self.assertGreaterEqual(now, last)
      self.assertLess((now - last) * V ** 2, 0.12)                # no step
      last = now
    run(g, 0.2, lp=0.05, rp=0.05)
    self.assertFalse(g.active)
    self.assertEqual(g.why, "time")

  def test_ghost_lines_follow_the_car(self):
    g = vanished()
    self.assertAlmostEqual(g.width, 3.6)
    run(g, 1.0, lp=0.05, rp=0.05, yaw=0.02)                       # car edging right: the lines slide left
    self.assertLess(g.lines[0], -1.8)

  def test_bad_data(self):
    g = vanished()
    self.assertFalse(step(g, k=float("nan")))
    self.assertEqual(plan_offset([]), 0.0)
    self.assertEqual(plan_offset([0.0] * 16 + [1.5]), 1.5)


if __name__ == "__main__":
  unittest.main()
