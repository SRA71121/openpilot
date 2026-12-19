import unittest

from openpilot.selfdrive.frogpilot.functions import high_beam_reminder as hb

DT = 0.01


def run(r, seconds, **kw):
  args = dict(high_beams=True, dark=False, lead_close=False, v_ego=20, parked=False, auto=False)
  args.update(kw)
  return [r.update(DT, **args) for _ in range(int(round(seconds / DT)))]


class TestHighBeamReminder(unittest.TestCase):
  def test_day_after_3s_shows_5s_once(self):
    r = hb.HighBeamReminder()
    self.assertTrue(all(o is None for o in run(r, 2.9)))
    shown = [o for o in run(r, 5.5) if o]
    self.assertTrue(all(o == hb.DAY for o in shown))
    self.assertAlmostEqual(len(shown) * DT, 5.0, delta=0.15)
    self.assertTrue(all(o is None for o in run(r, 30)))

  def test_flash_to_pass_ignored(self):
    r = hb.HighBeamReminder()
    run(r, 1.0)
    self.assertTrue(all(o is None for o in run(r, 10, high_beams=False)))

  def test_night_manual_vehicle_ahead(self):
    r = hb.HighBeamReminder()
    self.assertTrue(all(o is None for o in run(r, 20, dark=True)))
    self.assertEqual(run(r, 3.2, dark=True, lead_close=True)[-1], hb.LEAD)

  def test_night_manual_nudge_after_60s(self):
    r = hb.HighBeamReminder()
    self.assertTrue(all(o is None for o in run(r, 59.5, dark=True)))
    self.assertEqual(run(r, 1.0, dark=True)[-1], hb.NUDGE)

  def test_vehicle_ahead_can_follow_the_nudge(self):
    r = hb.HighBeamReminder()
    run(r, 70, dark=True)
    self.assertEqual(run(r, 3.2, dark=True, lead_close=True)[-1], hb.LEAD)

  def test_automatic_high_beams_never_remind_at_night(self):
    r = hb.HighBeamReminder()
    self.assertTrue(all(o is None for o in run(r, 120, dark=True, auto=True, lead_close=True)))
    self.assertTrue(all(o is None for o in run(r, 10, dark=True, auto=True, parked=True, v_ego=0)))

  def test_parked_day_and_night(self):
    self.assertEqual(run(hb.HighBeamReminder(), 3.2, parked=True, v_ego=0)[-1], hb.DAY)
    self.assertEqual(run(hb.HighBeamReminder(), 3.2, parked=True, v_ego=0, dark=True)[-1], hb.NUDGE)

  def test_stopped_in_drive_quiet(self):
    self.assertTrue(all(o is None for o in run(hb.HighBeamReminder(), 20, dark=True, lead_close=True, v_ego=0)))

  def test_rearms_after_switch_off(self):
    r = hb.HighBeamReminder()
    run(r, 9)
    run(r, 1, high_beams=False)
    self.assertEqual(run(r, 3.5)[-1], hb.DAY)

  def test_lead_close(self):
    self.assertTrue(hb.lead_close(True, 60))
    self.assertFalse(hb.lead_close(True, 150))
    self.assertFalse(hb.lead_close(False, 30))


if __name__ == "__main__":
  unittest.main()
