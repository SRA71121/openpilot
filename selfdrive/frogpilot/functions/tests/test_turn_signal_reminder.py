import unittest

from openpilot.selfdrive.frogpilot.functions.turn_signal_reminder import TurnSignalReminder, MPH

DT = 0.01


def run(r, secs, **kw):
  out = False
  for _ in range(int(round(secs / DT))):
    out = r.update(DT, kw.get("blinker", True), kw.get("v", 45 * MPH), kw.get("angle", 0.0), kw.get("lc", False))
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
    self.assertFalse(run(r, 19.5, v=40 * MPH))
    self.assertTrue(run(r, 0.6, v=40 * MPH))

  def test_waiting_at_light_does_not_count(self):
    r = TurnSignalReminder()
    self.assertFalse(run(r, 60, v=0.0))
    self.assertFalse(run(r, 5, v=40 * MPH))  # only 5 s at speed so far

  def test_lane_change_in_progress_never_nags(self):
    r = TurnSignalReminder()
    self.assertFalse(run(r, 30, lc=True))


if __name__ == "__main__":
  unittest.main()
