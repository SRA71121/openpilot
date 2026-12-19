import unittest

from openpilot.selfdrive.frogpilot.functions import lane_widen as lw

DT = 0.05


def step(w, l0, r0, la=None, ra=None, night=False, v=20.0, steer=0.0, pressed=False, blinker=False, lp=0.9, rp=0.9, on=True):
  return w.update(DT, on, night, v, steer, pressed, blinker, False, l0, r0, l0 if la is None else la,
                  r0 if ra is None else ra, lp, rp)


def normal(w, s=3.0, l0=-1.8, r0=1.8):
  for _ in range(int(s / DT)):
    step(w, l0, r0)


class TestLaneWiden(unittest.TestCase):
  def test_normal_lane_does_nothing(self):
    w = lw.LaneWiden()
    normal(w)
    self.assertIsNone(step(w, -1.8, 1.8)[0])

  def test_right_turn_lane_holds_left_line(self):
    w = lw.LaneWiden()
    normal(w)
    out = [step(w, -1.8, 3.0, rp=0.4) for _ in range(12)]   # right line jumps out (faint), 0.6 s
    self.assertIsNone(out[0][0])                            # not instantly
    lines, pos0, side = out[-1]
    self.assertEqual(side, "R")
    self.assertAlmostEqual(lines[0], -1.8, places=2)        # stand-in lane = left line + the normal 3.6 m
    self.assertAlmostEqual(lines[1] - lines[0], 3.6, places=1)
    self.assertAlmostEqual(pos0, 0.0, places=1)             # keep the spot it had

  def test_left_turn_lane_holds_right_line(self):
    w = lw.LaneWiden()
    normal(w)
    out = [step(w, -3.2, 1.8, lp=0.4) for _ in range(12)]
    self.assertEqual(out[-1][2], "L")

  def test_night_is_quicker(self):
    day, night = lw.LaneWiden(), lw.LaneWiden()
    normal(day), normal(night)
    d = [step(day, -1.8, 3.0)[0] is not None for _ in range(12)]
    n = [step(night, -1.8, 3.0, night=True)[0] is not None for _ in range(12)]
    self.assertLess(n.index(True), d.index(True))

  def test_seen_ahead_before_the_car_gets_there(self):
    w = lw.LaneWiden()
    normal(w)
    out = [step(w, -1.8, 1.8, la=-1.8, ra=3.0) for _ in range(12)]
    self.assertEqual(out[-1][2], "R")

  def test_car_already_sliding_still_right_side(self):
    w = lw.LaneWiden()
    normal(w)
    out = [step(w, -2.1, 2.7) for _ in range(12)]   # lane 4.8 wide, car slid 0.3 m right already
    self.assertEqual(out[-1][2], "R")

  def test_lets_go_on_signal_steer_and_lane_back_to_normal(self):
    for kw in ({"blinker": True}, {"pressed": True}):
      w = lw.LaneWiden()
      normal(w)
      [step(w, -1.8, 3.0) for _ in range(12)]
      self.assertIsNone(step(w, -1.8, 3.0, **kw)[0], kw)
    w = lw.LaneWiden()
    normal(w)
    [step(w, -1.8, 3.0) for _ in range(12)]
    [step(w, -1.8, 3.0) for _ in range(30)]
    self.assertIsNone(step(w, -1.8, 1.8)[0])

  def test_wheel_angle_while_holding_doesnt_end_it(self):
    w = lw.LaneWiden()
    normal(w)
    [step(w, -1.8, 3.0) for _ in range(12)]
    self.assertIsNotNone(step(w, -1.8, 3.0, steer=12.0)[0])   # openpilot steering into the drift
    self.assertIsNone(step(w, -1.8, 3.0, la=-1.0, ra=3.8)[0])  # the road itself bends: let go

  def test_wont_start_mid_turn(self):
    w = lw.LaneWiden()
    normal(w)
    self.assertTrue(all(step(w, -1.8, 3.0, steer=20.0)[0] is None for _ in range(20)))

  def test_gives_up_after_15_s(self):
    w = lw.LaneWiden()
    normal(w)
    out = [step(w, -1.8, 3.0) for _ in range(int(16.5 / DT))]
    self.assertIsNone(out[-1][0])

  def test_symmetric_widening_ignored(self):
    w = lw.LaneWiden()
    normal(w)
    self.assertTrue(all(step(w, -2.3, 2.3)[0] is None for _ in range(20)))

  def test_slow_and_off(self):
    for kw in ({"v": 5.0}, {"on": False}):
      w = lw.LaneWiden()
      normal(w)
      self.assertTrue(all(step(w, -1.8, 3.0, **kw)[0] is None for _ in range(20)), kw)


if __name__ == "__main__":
  unittest.main()
