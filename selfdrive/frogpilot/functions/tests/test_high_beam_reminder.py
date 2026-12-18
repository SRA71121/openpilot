import unittest

from openpilot.selfdrive.frogpilot.functions import high_beam_reminder as hb

DT = 0.01


def run(r, seconds, **kw):
  out = []
  for _ in range(int(round(seconds / DT))):
    out.append(r.update(DT, **kw))
  return out


class TestHighBeamReminder(unittest.TestCase):
  def test_day_after_3s_shows_5s_once(self):
    r = hb.HighBeamReminder()
    self.assertTrue(all(o is None for o in run(r, 2.9, high_beams=True, dark=False, lead_close=False, v_ego=20)))
    out = run(r, 5.5, high_beams=True, dark=False, lead_close=False, v_ego=20)
    shown = [o for o in out if o]
    self.assertTrue(all(o == hb.DAY for o in shown))
    self.assertAlmostEqual(len(shown) * DT, 5.0, delta=0.15)
    self.assertTrue(all(o is None for o in run(r, 30, high_beams=True, dark=False, lead_close=False, v_ego=20)))

  def test_flash_to_pass_ignored(self):
    r = hb.HighBeamReminder()
    run(r, 1.0, high_beams=True, dark=False, lead_close=False, v_ego=20)
    self.assertTrue(all(o is None for o in run(r, 10, high_beams=False, dark=False, lead_close=False, v_ego=20)))

  def test_night_needs_close_car(self):
    r = hb.HighBeamReminder()
    self.assertTrue(all(o is None for o in run(r, 60, high_beams=True, dark=True, lead_close=False, v_ego=20)))
    out = run(r, 4.2, high_beams=True, dark=True, lead_close=True, v_ego=20)
    self.assertEqual(out[-1], hb.NIGHT)

  def test_night_car_briefly_close_no_reminder(self):
    r = hb.HighBeamReminder()
    run(r, 3.0, high_beams=True, dark=True, lead_close=True, v_ego=20)
    run(r, 0.5, high_beams=True, dark=True, lead_close=False, v_ego=20)   # automatic dimmed / car gone - resets
    self.assertTrue(all(o is None for o in run(r, 3.0, high_beams=True, dark=True, lead_close=True, v_ego=20)))

  def test_rearms_after_switch_off(self):
    r = hb.HighBeamReminder()
    run(r, 9, high_beams=True, dark=False, lead_close=False, v_ego=20)
    run(r, 1, high_beams=False, dark=False, lead_close=False, v_ego=20)
    out = run(r, 3.5, high_beams=True, dark=False, lead_close=False, v_ego=20)
    self.assertEqual(out[-1], hb.DAY)

  def test_not_while_stopped(self):
    r = hb.HighBeamReminder()
    self.assertTrue(all(o is None for o in run(r, 20, high_beams=True, dark=False, lead_close=False, v_ego=1)))

  def test_parked_day_and_night(self):
    r = hb.HighBeamReminder()
    out = run(r, 3.2, high_beams=True, dark=False, lead_close=False, v_ego=0, parked=True)
    self.assertEqual(out[-1], hb.DAY)
    r = hb.HighBeamReminder()
    out = run(r, 3.2, high_beams=True, dark=True, lead_close=False, v_ego=0, parked=True)
    self.assertEqual(out[-1], hb.NIGHT)

  def test_stopped_in_drive_still_quiet(self):
    r = hb.HighBeamReminder()
    self.assertTrue(all(o is None for o in run(r, 20, high_beams=True, dark=True, lead_close=True, v_ego=0, parked=False)))

  def test_lead_close(self):
    self.assertTrue(hb.lead_close(True, 60))
    self.assertFalse(hb.lead_close(True, 150))
    self.assertFalse(hb.lead_close(False, 30))


if __name__ == "__main__":
  unittest.main()
