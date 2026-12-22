import unittest

from openpilot.selfdrive.frogpilot.functions import lane_widen as lw

DT = 0.05


def step(w, l0, r0, la=None, ra=None, night=False, v=20.0, steer=0.0, pressed=False, blinker=False, lp=0.9, rp=0.9, on=True,
         yaw=0.0):
  return w.update(DT, on, night, v, steer, pressed, blinker, False, l0, r0, l0 if la is None else la,
                  r0 if ra is None else ra, lp, rp, yaw)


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
    out = [step(w, -1.8, 3.0, rp=0.8) for _ in range(12)]   # right line pulls away (clear paint), 0.6 s
    self.assertIsNone(out[0][0])                            # not instantly
    lines, pos0, side = out[-1]
    self.assertEqual(side, "R")
    self.assertAlmostEqual(lines[0], -1.8, places=2)        # stand-in lane = left line + the normal 3.6 m
    self.assertAlmostEqual(lines[1] - lines[0], 3.6, places=1)
    self.assertAlmostEqual(pos0, 0.0, places=1)             # keep the spot it had

  def test_left_turn_lane_holds_right_line(self):
    w = lw.LaneWiden()
    normal(w)
    out = [step(w, -3.2, 1.8, lp=0.8) for _ in range(12)]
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





class TestLineGapHold(unittest.TestCase):
  # Dec 21 night drive, 8:33-8:36 PM: paint gaps, the car hunted toward whatever lane it guessed

  def test_one_line_drops_out_holds_off_the_other(self):
    w = lw.LaneWiden()
    normal(w, l0=-1.6, r0=2.0)                                  # car 0.2 m left of center
    out = [step(w, -1.6, 2.3, rp=0.2) for _ in range(8)]       # right paint gone, model guesses
    self.assertIsNone(out[0][0])                               # not on one dark frame
    lines, pos0, side = out[-1]
    self.assertEqual(side, "G")
    self.assertAlmostEqual(lines[0], -1.6, places=2)
    self.assertAlmostEqual(lines[1], 2.0, places=1)            # stand-in right line = left + normal width
    self.assertAlmostEqual(pos0, 0.2, places=1)                # keeps the spot it had

  def test_both_lines_gone_carries_lane_straight(self):
    w = lw.LaneWiden()
    normal(w)
    out = [step(w, 0.5, 4.0, lp=0.1, rp=0.1) for _ in range(10)]   # garbage lines, both faint
    self.assertEqual(out[-1][2], "G")
    self.assertAlmostEqual(out[-1][0][0], -1.8, places=1)
    self.assertAlmostEqual(out[-1][0][1], 1.8, places=1)

  def test_stand_in_follows_the_car_moving_sideways(self):
    w = lw.LaneWiden()
    normal(w)
    for _ in range(6):
      step(w, 0.0, 0.0, lp=0.1, rp=0.1)
    out = None
    for _ in range(20):                                        # 1 s turning right a little
      out = step(w, 0.0, 0.0, lp=0.1, rp=0.1, yaw=0.02)
    self.assertEqual(out[2], "G")
    self.assertLess(out[0][0], -1.8)                           # car moved right -> lines are further left of it

  def test_grabbed_line_in_next_lane_counts_as_missing(self):
    w = lw.LaneWiden()
    normal(w)
    out = [step(w, 1.8, 1.9) for _ in range(8)]                # left line jumped onto the right paint, both "sure"
    self.assertEqual(out[-1][2], "G")
    self.assertAlmostEqual(out[-1][0][1], 1.9, places=1)       # follows the line that stayed put
    self.assertAlmostEqual(out[-1][0][0], 1.9 - 3.6, places=1)

  def test_ends_after_10_s(self):
    w = lw.LaneWiden()
    normal(w)
    out = [step(w, 0.0, 0.0, lp=0.1, rp=0.1) for _ in range(int(11.0 / DT))]
    held = [o[2] == "G" for o in out]
    self.assertTrue(any(held))
    self.assertFalse(held[-1])
    self.assertLessEqual(sum(held) * DT, lw.GAP_MAX_S + 0.1)

  def test_paint_back_lets_go(self):
    w = lw.LaneWiden()
    normal(w)
    for _ in range(10):
      step(w, 0.0, 0.0, lp=0.1, rp=0.1)
    out = [step(w, -1.8, 1.8) for _ in range(10)]
    self.assertIsNone(out[-1][0])

  def test_lets_go_on_steer_signal_curve(self):
    for kw in ({"pressed": True}, {"blinker": True}, {"steer": 15.0}):
      w = lw.LaneWiden()
      normal(w)
      for _ in range(10):
        step(w, 0.0, 0.0, lp=0.1, rp=0.1)
      self.assertIsNone(step(w, 0.0, 0.0, lp=0.1, rp=0.1, **kw)[0], kw)

  def test_no_paint_for_a_long_time_does_not_start(self):
    w = lw.LaneWiden()
    out = [step(w, 0.0, 0.0, lp=0.1, rp=0.1) for _ in range(100)]   # never saw a trusted lane
    self.assertTrue(all(o[0] is None for o in out))

  def test_faint_far_paint_at_intersection_is_a_gap_not_a_turn_lane(self):
    # Dec 21, 8:34-8:37: all 9 "turn lane" holds were intersections, the line pulling away at 0.2-0.6
    w = lw.LaneWiden()
    normal(w)
    out = [step(w, -1.8, 3.4, rp=0.45, night=True) for _ in range(10)]
    lines, pos0, side = out[-1]
    self.assertEqual(side, "G")
    self.assertAlmostEqual(lines[0], -1.8, places=1)            # still holds off the line that stayed put
    self.assertAlmostEqual(lines[1] - lines[0], 3.6, places=1)

  def test_holds_the_spot_from_before_the_drift(self):
    # Dec 21, 8:34:14-16: the lane read wider over ~2 s while the car slid; the hold kept the slid spot
    w = lw.LaneWiden()
    normal(w)                                                  # car centered: pos 0
    for i in range(30):                                        # 1.5 s: right line pulls away and the car slides right
      g = i / 30.0
      step(w, -1.8 - 0.3 * g, 1.8 + 0.6 * g, rp=0.9)
    out = [step(w, -2.1, 3.2, rp=0.9) for _ in range(12)]
    self.assertEqual(out[-1][2], "R")
    self.assertAlmostEqual(out[-1][1], 0.0, delta=0.1)        # spot from before the drift, not the slid one


if __name__ == "__main__":
  unittest.main()
