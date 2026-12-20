import unittest

from openpilot.selfdrive.frogpilot.functions import lane_hold as lh
from openpilot.selfdrive.frogpilot.functions.lane_offset import LaneOffset

DT = 0.05
MPH = 0.44704


def run(h, seconds, **kw):
  args = dict(enabled=True, v_ego=45 * MPH, steer_angle_deg=1.0, steering_pressed=True, lines_ok=True, pos=0.5,
              lane_changing=False)
  args.update(kw)
  out = None
  for _ in range(int(round(seconds / DT))):
    out = h.update(DT, **args)
  return out


class TestLaneHold(unittest.TestCase):
  def test_holds_after_arm_time_then_counts_down_and_ends(self):
    h = lh.LaneHold()
    self.assertIsNone(run(h, 3.9)[0])
    target, side, left = run(h, 0.2)
    self.assertAlmostEqual(target, 0.5, places=2)
    self.assertEqual(side, "L")
    out = run(h, 10.0, steering_pressed=False)
    self.assertAlmostEqual(out[2], 5.0, delta=0.2)
    self.assertIsNone(run(h, 5.2, steering_pressed=False)[0])   # time's up: back to center

  def test_short_hands_on_dropouts_keep_counting(self):
    # Dec 19 2:39: holding steady, the hands-on-wheel signal dropped out for 0.1-0.4 s every second or two
    h = lh.LaneHold()
    out = None
    for _ in range(4):                       # 3.6 s: on 0.6 s, off 0.3 s, repeated
      run(h, 0.6)
      out = run(h, 0.3, steering_pressed=False)
      self.assertIsNone(out[0])
    self.assertEqual(h.state, lh.ARMING)     # the dropouts didn't restart it
    self.assertAlmostEqual(h.arm_left, 0.4, delta=0.1)
    self.assertIsNotNone(run(h, 0.5)[0])     # past 4 s of steady holding: it takes over

  def test_a_real_let_go_while_arming_cancels(self):
    h = lh.LaneHold()
    run(h, 3.0)
    self.assertAlmostEqual(h.arm_left, 1.0, delta=0.1)
    run(h, 0.6, steering_pressed=False)     # half a second or more off the wheel
    self.assertEqual(h.state, lh.IDLE)
    self.assertIsNone(run(h, 3.0)[0])        # starts over from zero
    self.assertIsNotNone(run(h, 1.1)[0])

  def test_right_side(self):
    h = lh.LaneHold()
    self.assertEqual(run(h, 4.2, pos=-0.4)[1], "R")

  def test_touching_wheel_again_ends_it(self):
    h = lh.LaneHold()
    run(h, 4.2)
    run(h, 1.0, steering_pressed=False)
    self.assertIsNone(run(h, 0.1, steering_pressed=True)[0])

  def test_still_holding_the_wheel_right_after_takeover_does_not_end_it(self):
    h = lh.LaneHold()
    run(h, 4.2)
    self.assertIsNotNone(run(h, 0.3, steering_pressed=True)[0])

  def test_not_in_curves_or_below_20mph(self):
    self.assertIsNone(run(lh.LaneHold(), 6, steer_angle_deg=15.0)[0])
    self.assertIsNone(run(lh.LaneHold(), 6, v_ego=15 * MPH)[0])
    h = lh.LaneHold()
    run(h, 4.2)
    self.assertIsNone(run(h, 0.1, steering_pressed=False, steer_angle_deg=20.0)[0])   # curve during the hold

  def test_needs_a_real_move_and_a_steady_hold(self):
    self.assertIsNone(run(lh.LaneHold(), 6, pos=0.1)[0])          # barely off center
    h = lh.LaneHold()
    run(h, 3.0, pos=0.5)
    self.assertIsNone(run(h, 2.0, pos=0.9)[0])                    # moved again: the clock restarts

  def test_capped_at_three_feet(self):
    self.assertAlmostEqual(run(lh.LaneHold(), 4.2, pos=1.4)[0], lh.MAX_HOLD_M)

  def test_switched_off(self):
    self.assertIsNone(run(lh.LaneHold(), 6, enabled=False)[0])

  def test_lane_offset_snaps_to_held_spot_then_eases_back(self):
    lo = LaneOffset()
    lo.update(DT, True, 0, 20.0, True, False, False, -1.75, 1.75, 0.9, 0.9, override_m=0.5)
    self.assertAlmostEqual(lo.target, 0.5)                        # no pull toward center at takeover
    lo.update(DT, True, 0, 20.0, True, False, False, -1.75, 1.75, 0.9, 0.9)
    self.assertLess(lo.target, 0.5)                               # then eases back gently
    self.assertGreater(lo.target, 0.49)
    for _ in range(400):                                          # 20 s later it's back to center and done
      lo.update(DT, False, 0, 20.0, True, False, False, -1.75, 1.75, 0.9, 0.9)
    self.assertLess(abs(lo.target), 0.03)
    self.assertLess(lo.w, 0.01)


if __name__ == "__main__":
  unittest.main()
