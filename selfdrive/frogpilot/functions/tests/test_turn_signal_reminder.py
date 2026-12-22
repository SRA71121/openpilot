import unittest

from openpilot.selfdrive.frogpilot.functions.turn_signal_reminder import TurnSignalReminder, MPH

DT = 0.01


def run(r, secs, **kw):
  out = False
  for _ in range(int(round(secs / DT))):
    out = r.update(DT, kw.get("blinker", True), kw.get("v", 45 * MPH), kw.get("angle", 0.0), kw.get("lc", False),
                   kw.get("a", 0.0), kw.get("brake", False))
  return out


class TestTurnSignalReminder(unittest.TestCase):
  def test_after_lane_change(self):
    r = TurnSignalReminder()
    run(r, 2, lc=False)
    run(r, 4, lc=True)                       # lane change
    self.assertFalse(run(r, 4.8))            # 4.8 s after: not yet
    self.assertTrue(run(r, 0.3))             # 5 s after: banner
    self.assertFalse(run(r, 0.1, blinker=False))   # signal off: gone

  def test_after_turn(self):
    r = TurnSignalReminder()
    run(r, 3, v=5 * MPH)                     # waiting to turn
    run(r, 3, v=12 * MPH, angle=200)         # turning
    self.assertFalse(run(r, 4.8, v=25 * MPH, angle=2))
    self.assertTrue(run(r, 0.3, v=25 * MPH, angle=2))

  def test_quiet_when_slow_after_turn(self):
    r = TurnSignalReminder()
    run(r, 3, v=10 * MPH, angle=200)
    self.assertFalse(run(r, 10, v=10 * MPH, angle=2))

  def test_cruising_with_signal_left_on(self):
    r = TurnSignalReminder()
    self.assertFalse(run(r, 14.5, v=40 * MPH))   # Dec 21: 15 s (was 10)
    self.assertTrue(run(r, 0.6, v=40 * MPH))

  def test_waiting_at_light_does_not_count(self):
    r = TurnSignalReminder()
    self.assertFalse(run(r, 60, v=0.0))
    self.assertFalse(run(r, 5, v=40 * MPH))  # only 5 s at speed so far

  def test_lane_change_in_progress_never_nags(self):
    r = TurnSignalReminder()
    self.assertFalse(run(r, 30, lc=True))




  def test_turn_lane_while_slowing_is_quiet(self):
    # Dec 21, 9:05 PM: signal into the turn lane (a lane change), then slow down for the turn
    r = TurnSignalReminder()
    run(r, 2, v=45 * MPH)
    run(r, 3, v=45 * MPH, lc=True)
    self.assertFalse(run(r, 8, v=40 * MPH, a=-1.0))      # coasting / braking down for the turn
    self.assertFalse(run(r, 20, v=0.0, brake=True))      # stopped at the light
    self.assertFalse(run(r, 5, v=30 * MPH, a=-0.5, brake=True))

  def test_long_sweeping_turn_lane_coasting_is_quiet(self):
    r = TurnSignalReminder()
    run(r, 3, v=55 * MPH, lc=True)
    self.assertFalse(run(r, 12, v=50 * MPH, a=-0.35))    # coasting in D down the exit lane

  def test_reminds_once_back_up_to_speed(self):
    r = TurnSignalReminder()
    run(r, 3, v=45 * MPH, lc=True)
    run(r, 5, v=20 * MPH, a=-1.0)                        # slowed down
    self.assertFalse(run(r, 4, v=35 * MPH, a=0.5))       # back up to speed: 5 s count starts over
    self.assertTrue(run(r, 2.5, v=35 * MPH))

  def test_steady_driving_after_slowing_still_reminds(self):
    r = TurnSignalReminder()
    run(r, 3, v=45 * MPH, lc=True)
    run(r, 2, v=42 * MPH, a=-0.6, brake=True)            # a quick brake tap, then steady
    self.assertFalse(run(r, 8, v=42 * MPH))              # ~8 s steady clears waiting
    self.assertTrue(run(r, 7, v=42 * MPH))

  def test_off_and_on_between_lane_changes_resets(self):
    r = TurnSignalReminder()
    for _ in range(3):                                   # right lane to far left, a quick off between each
      run(r, 3, v=45 * MPH, lc=True)
      self.assertFalse(run(r, 3, v=45 * MPH))
      run(r, 0.3, v=45 * MPH, blinker=False)


if __name__ == "__main__":
  unittest.main()
