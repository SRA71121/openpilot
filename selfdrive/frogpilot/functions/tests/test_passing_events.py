import json
import unittest

from openpilot.selfdrive.frogpilot.functions.passing_events import PassingEventLog, save, MAX_EVENTS, MPH


class FakeParams:
  def __init__(self):
    self.d = {}

  def get(self, k, encoding=None):
    return self.d.get(k)

  def put(self, k, v):
    self.d[k] = v


class TestPassingEvents(unittest.TestCase):
  def test_full_note(self):
    log = PassingEventLog()
    log.signaled(43, 45)
    log.start(1765730000, 47 * MPH, 40.39, -105.07)
    for i in range(120):                      # 6 s at 20 Hz, speeding up 47 -> 63 mph, alongside the whole time
      log.sample(0.05, (47 + 16 * i / 119) * MPH, True, i >= 23)
    note = log.finish()
    self.assertIn("car ahead at 43 mph, your set speed 45 mph", note)
    self.assertIn("right blind spot for 6 s", note)
    self.assertIn("from 47 to 63 mph", note)
    self.assertIn("pressed the accelerator 1.2 s after", note)
    self.assertIn("40.39000, -105.07000", note)
    self.assertIn("bookmarked", note)

  def test_no_gps_no_lead_speed(self):
    log = PassingEventLog()
    log.signaled(None, 45)
    log.start(1765730000, 50 * MPH, None, None)
    log.sample(0.05, 50 * MPH, True, False)
    note = log.finish()
    self.assertIn("speed not measured", note)
    self.assertNotIn("near", note)
    self.assertNotIn("pressed the accelerator", note)

  def test_finish_without_event(self):
    self.assertIsNone(PassingEventLog().finish())

  def test_save_keeps_newest_twenty(self):
    p = FakeParams()
    for i in range(25):
      save(p, f"note {i}")
    events = json.loads(p.d["PassingEvents"])
    self.assertEqual(len(events), MAX_EVENTS)
    self.assertEqual(events[0], "note 24")


if __name__ == "__main__":
  unittest.main()
