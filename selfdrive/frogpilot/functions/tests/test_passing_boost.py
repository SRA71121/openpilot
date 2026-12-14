import unittest

from openpilot.selfdrive.frogpilot.functions.passing_boost import PassingBoost, BOOST_MPH, MPH, ARM_HOLD_S, MAX_S

DT = 0.05
V = 45 * MPH


def step(pb, n=1, ok=True, v=V, erratic=True, left=False, right=False, brake=False, lc=False, lc_left=False, kw=80.0, bsm=False):
  out = (None, None)
  for _ in range(int(n)):
    out = pb.update(DT, ok, v, erratic, left, right, brake, lc, lc_left, kw, bsm)
  return out


class TestPassingBoost(unittest.TestCase):
  def test_nothing_without_signal(self):
    pb = PassingBoost()
    self.assertEqual(step(pb, 200), (None, None))

  def test_nothing_without_erratic_lead(self):
    pb = PassingBoost()
    self.assertEqual(step(pb, 200, erratic=False, left=True, lc=True, lc_left=True), (None, None))

  def test_boost_starts_once_partly_over(self):
    pb = PassingBoost()
    self.assertEqual(step(pb, 10, left=True), (None, None))                    # signal on, not moving yet
    self.assertEqual(step(pb, 10, left=True, lc=True, lc_left=True), (None, None))  # 0.5 s into the move
    boost, cap = step(pb, 15, left=True, lc=True, lc_left=True)                 # 1.25 s in: partly over
    self.assertAlmostEqual(boost, BOOST_MPH * MPH)
    self.assertAlmostEqual(cap, min(80000 / (1750 * V), 2.0))

  def test_power_slider_changes_cap(self):
    pb = PassingBoost()
    step(pb, 10, left=True)
    _, cap = step(pb, 30, left=True, lc=True, lc_left=True, v=30.0, kw=40.0)
    self.assertAlmostEqual(cap, 40000 / (1750 * 30.0))

  def test_right_signal_mid_move_cancels(self):
    pb = PassingBoost()
    step(pb, 10, left=True)
    step(pb, 30, left=True, lc=True, lc_left=True)
    self.assertEqual(step(pb, 1, right=True, lc=True, lc_left=True), (None, None))

  def test_brake_cancels(self):
    pb = PassingBoost()
    step(pb, 10, left=True)
    step(pb, 30, left=True, lc=True, lc_left=True)
    self.assertEqual(step(pb, 1, brake=True), (None, None))

  def test_full_pass_and_return(self):
    pb = PassingBoost()
    step(pb, 10, left=True)
    step(pb, 40, left=True, lc=True, lc_left=True)        # move over
    boost, _ = step(pb, 60)                               # in the passing lane, signal off: keep boosting
    self.assertIsNotNone(boost)
    boost, _ = step(pb, 20, right=True)                   # signal right to come back
    self.assertIsNotNone(boost)
    boost, _ = step(pb, 40, right=True, lc=True)          # moving back
    self.assertIsNotNone(boost)
    self.assertEqual(step(pb, 1), (None, None))           # back in: normal set speed

  def test_times_out(self):
    pb = PassingBoost()
    step(pb, 10, left=True)
    step(pb, 40, left=True, lc=True, lc_left=True)
    self.assertEqual(step(pb, int(MAX_S / DT) + 5), (None, None))

  def test_gives_up_if_lane_change_never_starts(self):
    pb = PassingBoost()
    self.assertEqual(step(pb, int(9 / DT), left=True), (None, None))
    self.assertEqual(pb.state, "idle")

  def test_erratic_flag_stays_armed_briefly(self):
    pb = PassingBoost()
    step(pb, 10, erratic=True)
    step(pb, int((ARM_HOLD_S - 2) / DT), erratic=False)   # Smooth Follow let go 13 s ago
    step(pb, 1, erratic=False, left=True)
    self.assertEqual(pb.state, "pending")

  def test_cancel_needs_signal_release_before_retry(self):
    pb = PassingBoost()
    step(pb, 10, left=True)
    step(pb, 30, left=True, lc=True, lc_left=True)
    step(pb, 1, brake=True)
    step(pb, 20, left=True)
    self.assertEqual(pb.state, "idle")      # still holding the signal: no restart
    step(pb, 2)                             # signal off
    step(pb, 1, left=True)
    self.assertEqual(pb.state, "pending")   # fresh signal: can start again

  def test_right_blind_spot_mid_pass_goes_full_power(self):
    pb = PassingBoost()
    step(pb, 10, left=True)
    _, cap = step(pb, 30, left=True, lc=True, lc_left=True, v=27.0)
    self.assertLess(cap, 2.0)                           # 80 kW cap at 60 mph
    boost, cap = step(pb, 5, v=27.0, bsm=True)          # they sped up alongside
    self.assertIsNotNone(boost)
    self.assertEqual(cap, 2.0)
    _, cap = step(pb, 5, v=27.0)                        # stays full until the pass is over
    self.assertEqual(cap, 2.0)

  def test_blind_spot_before_moving_over_does_nothing(self):
    pb = PassingBoost()
    self.assertEqual(step(pb, 10, left=True, bsm=True), (None, None))

  def test_brake_still_cancels_full_power(self):
    pb = PassingBoost()
    step(pb, 10, left=True)
    step(pb, 30, left=True, lc=True, lc_left=True)
    step(pb, 5, bsm=True)
    self.assertEqual(step(pb, 1, brake=True), (None, None))

  def test_off_when_openpilot_not_controlling_speed(self):
    pb = PassingBoost()
    self.assertEqual(step(pb, 100, ok=False, left=True, lc=True, lc_left=True), (None, None))


if __name__ == "__main__":
  unittest.main()
