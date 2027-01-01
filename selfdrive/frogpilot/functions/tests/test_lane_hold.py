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
    out = run(h, 5.0, steering_pressed=False)
    self.assertAlmostEqual(out[2], 3.0, delta=0.2)
    self.assertIsNone(run(h, 3.2, steering_pressed=False)[0])   # time's up: back to center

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

  def test_let_go_after_the_pull_is_gone_holds_right_there(self):
    # Jan 1 2027: steer over, the pull goes away after half a second, let go: it holds that spot (no countdown, no snap)
    h = lh.LaneHold()
    self.assertIsNone(run(h, 0.7, pos=0.5, torque=2.0)[0])
    self.assertTrue(h.easing)
    self.assertFalse(h.ready)                                    # the screen says let go to hold after about a second
    run(h, 0.4, pos=0.5, torque=2.0)
    self.assertTrue(h.ready)
    target, side, left = run(h, DT, pos=0.5, steering_pressed=False)
    self.assertAlmostEqual(target, 0.5, places=2)
    self.assertEqual(side, "L")
    self.assertEqual(h.state, lh.HOLDING)
    self.assertFalse(h.ready)

  def test_let_go_before_the_pull_is_gone_does_not_hold(self):
    h = lh.LaneHold()
    run(h, 0.3, pos=0.5, torque=2.0)
    self.assertFalse(h.easing)
    run(h, 0.6, pos=0.5, steering_pressed=False)
    self.assertEqual(h.state, lh.IDLE)

  def test_let_go_after_steering_back_does_not_hold(self):
    h = lh.LaneHold()
    run(h, 1.2, pos=0.5, torque=2.0)
    run(h, 0.3, pos=0.4, torque=-2.0)                            # steering back toward center: done
    self.assertIsNone(run(h, 0.3, pos=0.3, steering_pressed=False)[0])
    self.assertNotEqual(h.state, lh.HOLDING)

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

  def test_not_with_signal_or_right_after_a_turn(self):
    # Dec 22, 10:08: signaled left turn, still steering and off center on the way out -> it locked in
    h = lh.LaneHold()
    run(h, 3.0, blinker=True, steer_angle_deg=120.0)
    self.assertIsNone(run(h, 12.0)[0])                           # never let go of the wheel since the turn: stays off
    self.assertEqual(h.state, lh.IDLE)
    run(h, 0.6, steering_pressed=False)                          # relaxed the wheel
    self.assertIsNotNone(run(h, 4.2)[0])                         # now it works as normal
    self.assertIsNone(run(lh.LaneHold(), 8.0, blinker=True)[0])  # signal on: never

  def test_unsignaled_turn_blocks_too_and_waits(self):
    h = lh.LaneHold()
    run(h, 1.0, steer_angle_deg=-90.0)
    run(h, 0.6, steering_pressed=False)
    self.assertIsNone(run(h, 3.0)[0])
    self.assertEqual(h.state, lh.IDLE)                           # still inside the 4 s wait

  def test_easing_only_when_pushing_away_from_center(self):
    h = lh.LaneHold()
    run(h, 0.4, pos=0.3, torque=2.0)
    self.assertFalse(h.easing)                                   # under half a second: wheel stays as firm as always
    run(h, 0.2, pos=0.3, torque=2.0)
    self.assertTrue(h.easing)
    run(h, 0.05, pos=0.3, torque=-2.0)
    self.assertFalse(h.easing)                                   # steering back: firm again right away
    for kw in (dict(pos=0.3, torque=-2.0), dict(pos=0.12, torque=2.0), dict(torque=2.0, blinker=True),
               dict(torque=2.0, steer_angle_deg=20.0), dict(torque=2.0, steering_pressed=False), dict(torque=2.0, enabled=False)):
      h = lh.LaneHold()
      run(h, 3.0, **kw)
      self.assertFalse(h.easing, kw)

  def test_steering_around_something_never_engages(self):
    for arm in (2.0, 3.0, 5.0):
      h = lh.LaneHold()
      for k in range(int(6 / DT)):                               # over for 1.8 s, straight back, relaxed
        t = k * DT
        pos = min(t / 0.8, 1.0) * 0.6 if t < 1.8 else max(0.6 - (t - 1.8) * 0.6, 0.0)
        tq = 2.5 if t < 1.8 else (-2.5 if t < 2.6 else 0.0)
        out = h.update(DT, True, 40 * MPH, 2.0, abs(tq) > 1.0, True, pos, False, arm, 8.0, False, tq)
        self.assertIsNone(out[0])
        if t >= 1.9:
          self.assertFalse(h.easing)   # Jan 1 2027: the pull may ease while pushing over, but steering back firms it right up

  def test_slowing_down_blocks_it_but_does_not_drop_a_hold(self):
    h = lh.LaneHold()
    self.assertIsNone(run(h, 8.0, torque=2.0, slowing=True)[0])
    self.assertFalse(h.easing)
    self.assertIsNone(run(h, 5.9, torque=2.0)[0])                # 2 s wait, then the full 4 s
    self.assertIsNotNone(run(h, 0.3, torque=2.0)[0])
    self.assertIsNotNone(run(h, 1.0, steering_pressed=False, slowing=True)[0])

  def test_steering_back_restarts_the_count(self):
    h = lh.LaneHold()
    run(h, 3.5, torque=2.0)
    run(h, 0.3, torque=-2.0)
    self.assertIsNone(run(h, 3.5, torque=2.0)[0])

  def test_road_curvature(self):
    xs = [192.0 * (i / 32) ** 2 for i in range(33)]
    for k in (0.0, 0.002, -0.002):
      left = [-1.75 + 0.03 * x + 0.5 * k * x * x for x in xs]
      right = [y + 3.5 for y in left]
      self.assertAlmostEqual(lh.road_curvature(xs, left, right), k, places=6)


def drive(start, v, hold_s=4.0, after_s=25.0, model_t=1.5, road_k=0.0, lines_after=True):
  """Car + model that pulls back to center; Move Over holds `start`, then lets go. Returns positions after the hold."""
  lo, y, head, look, out = LaneOffset(), start, 0.0, v * model_t, []
  for n in range(int((hold_s + after_s) / DT)):
    on = n * DT < hold_s
    pull = 2.0 * (-0.066 - y) / look ** 2 - 2.0 * head / look
    p = 0.9 if on or lines_after else 0.0
    dk = lo.update(DT, False, 0, v, True, False, False, -1.75 + y, 1.75 + y, p, p, override_m=start if on else None,
                   strong=on, seed_dk=pull if on else None)
    head += v * (pull - dk) * DT
    y += v * head * DT
    if not on:
      out.append(y)
  return out, lo


class TestReturn(unittest.TestCase):
  def test_starts_back_right_away_and_smoothly(self):
    for v in (13.4, 20.0, 25.0, 31.0):
      for start in (0.3, 0.5, 0.9, -0.9):
        for model_t in (1.5, 2.5):
          for lines in (True, False):
            out, lo = drive(start, v, model_t=model_t, lines_after=lines)
            s = 1.0 if start > 0 else -1.0
            pos = [p * s for p in out]
            first = next(i * DT for i, p in enumerate(pos) if p < abs(start) - 0.1)
            back = next(i * DT for i, p in enumerate(pos) if p < 0.12)
            self.assertLess(first, 3.6)
            self.assertLess(back, abs(start) / 0.1524 + 5.0)
            self.assertGreater(min(pos), -0.25)                 # doesn't swing past center
            vel = [(b - a) / DT for a, b in zip(out, out[1:])]
            acc = [abs(b - a) / DT for a, b in zip(vel, vel[1:])]
            self.assertLess(max(abs(x) for x in vel), 0.35)
            self.assertLess(max(acc), 0.5)                      # gentle
            self.assertEqual(lo.dk, 0.0)                        # and nothing left over

  def test_steering_over_cancels_the_pull_then_lets_go(self):
    lo = LaneOffset()
    v, want = 20.0, -0.4 / 20.0 ** 2
    for _ in range(20):
      dk = lo.update(DT, False, 0, v, True, True, False, -1.4, 2.1, 0.9, 0.9, ease_dk=want)
    self.assertAlmostEqual(dk, want)
    prev = dk
    for _ in range(25):
      dk = lo.update(DT, False, 0, v, True, False, False, -1.4, 2.1, 0.9, 0.9)
      self.assertLessEqual(abs(dk), abs(prev) + 1e-12)
      prev = dk
    self.assertEqual(dk, 0.0)
    big = [lo.update(DT, False, 0, v, True, True, False, -1.4, 2.1, 0.9, 0.9, ease_dk=-1.0) for _ in range(60)][-1]
    self.assertLessEqual(abs(big) * v ** 2, 0.6 + 1e-9)          # capped

  def test_easing_into_the_hold_has_no_jump(self):
    lo, v, k = LaneOffset(), 20.0, -0.4 / 20.0 ** 2
    for _ in range(40):
      a = lo.update(DT, False, 0, v, True, True, False, -1.25, 2.25, 0.9, 0.9, ease_dk=k)
    b = lo.update(DT, False, 0, v, True, True, False, -1.25, 2.25, 0.9, 0.9, override_m=0.5, strong=True, seed_dk=k)
    self.assertLess(abs(b - a) * v ** 2, 0.05)
    lo = LaneOffset()                                            # as in the car: eased by 70%, then the hold takes the rest
    for _ in range(40):
      a = lo.update(DT, False, 0, v, True, True, False, -1.25, 2.25, 0.9, 0.9, ease_dk=lh.EASE_FRACTION * k)
    for _ in range(10):
      b = lo.update(DT, False, 0, v, True, True, False, -1.25, 2.25, 0.9, 0.9, override_m=0.5, strong=True, seed_dk=k)
      self.assertLess(abs(b - a) * v ** 2, 0.03)
      a = b
    self.assertAlmostEqual(b, k, delta=0.02 / v ** 2)

  def test_ghost_lane_release_is_unchanged(self):
    lo = LaneOffset()
    for _ in range(40):
      lo.update(DT, False, 0, 20.0, True, False, False, -1.4, 2.1, 0.9, 0.9, override_m=0.5, strong=True)
    lo.update(DT, False, 0, 20.0, True, False, False, -1.4, 2.1, 0.9, 0.9)
    self.assertIsNone(lo.ret)


if __name__ == "__main__":
  unittest.main()
