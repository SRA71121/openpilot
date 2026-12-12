#!/usr/bin/env python3
"""python3 selfdrive/frogpilot/functions/tests/test_phone_notify.py"""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import phone_notify as pn  # noqa: E402

TIRE = {"id": "tire_rotation", "title": "Tire rotation due in 1,234 miles"}


class TestPhoneNotify(unittest.TestCase):
  def test_sends_once_per_reminder(self):
    n = pn.Notifier()
    n.update(0, pn.active_reminders([TIRE], []))
    m = n.due_to_send(0)
    self.assertEqual(m["title"], TIRE["title"])
    n.result(0, True)
    self.assertIsNone(n.due_to_send(1))
    n.update(5, pn.active_reminders([{"id": "tire_rotation", "title": "Tire rotation due in 1,100 miles"}], []))
    self.assertIsNone(n.due_to_send(5))   # same reminder, just a new mileage

  def test_due_and_overdue_are_different(self):
    n = pn.Notifier()
    n.update(0, pn.active_reminders([TIRE], [])); n.result(0, True)
    n.update(10, pn.active_reminders([{"id": "tire_rotation", "title": "Tire rotation due"}], []))
    self.assertIsNotNone(n.due_to_send(10))

  def test_retry_after_failure(self):
    n = pn.Notifier()
    n.update(0, pn.active_reminders([], ["Offroad_Rest12VDue"]))
    n.result(0, False)
    self.assertIsNone(n.due_to_send(30))
    self.assertIsNotNone(n.due_to_send(61))

  def test_restart_blink_does_not_resend(self):
    n = pn.Notifier()
    act = pn.active_reminders([], ["Offroad_Rest12VDue"])
    n.update(0, act); n.result(0, True)
    n.update(100, {})            # alerts cleared for a moment at restart
    n.update(130, act)           # back
    self.assertIsNone(n.due_to_send(130))

  def test_sends_again_after_clearing(self):
    n = pn.Notifier()
    act = pn.active_reminders([], ["Offroad_Rest12VDue"])
    n.update(0, act); n.result(0, True)
    n.update(100, {})
    n.update(100 + pn.GONE_S, {})
    n.update(100 + pn.GONE_S + 1, act)
    self.assertIsNotNone(n.due_to_send(100 + pn.GONE_S + 1))

  def test_cleared_before_sending_is_dropped(self):
    n = pn.Notifier()
    n.update(0, pn.active_reminders([TIRE], [])); n.result(0, False)
    n.update(10, {})
    self.assertIsNone(n.due_to_send(100))

  def test_test_message_and_save_load(self):
    n = pn.Notifier()
    n.add_test(0)
    self.assertEqual(n.due_to_send(0)["title"], "Test from your comma")
    n.update(1, {})              # a test isn't tied to a reminder
    self.assertIsNotNone(n.due_to_send(1))
    with tempfile.TemporaryDirectory() as d:
      p = os.path.join(d, "x.json")
      n.save(p)
      self.assertEqual(len(pn.Notifier.load(p).queue), 1)

  def test_gives_up_after_30_tries(self):
    n = pn.Notifier()
    act = pn.active_reminders([TIRE], [])
    n.update(0, act)
    t = 0
    for _ in range(pn.MAX_TRIES):
      self.assertIsNotNone(n.due_to_send(t))
      n.result(t, False)
      t += pn.RETRY_S
    self.assertIsNone(n.due_to_send(t))
    n.update(t, act)                 # still on: not queued again
    self.assertIsNone(n.due_to_send(t + 100))
    self.assertEqual(n.gave_up, TIRE["title"])

  def test_guide_rides_along(self):
    act = pn.active_reminders([], ["Offroad_Rest12VChargeTonight", "Offroad_Rest12VLoadTest", "Offroad_SmartEco12VDrain"],
                              {pn.CHARGING: "CHARGE STEPS", pn.LOAD_TEST: "LOAD STEPS"})
    self.assertIn("CHARGE STEPS", act["alert:Offroad_Rest12VChargeTonight"]["body"])
    self.assertIn("LOAD STEPS", act["alert:Offroad_Rest12VLoadTest"]["body"])
    self.assertIn("comma's screen", act["alert:Offroad_SmartEco12VDrain"]["body"])

  def test_send_guide_from_settings(self):
    n = pn.Notifier()
    n.add_guide(0, pn.LOAD_TEST, "LOAD STEPS")
    n.update(1, {})
    m = n.due_to_send(1)
    self.assertEqual((m["title"], m["body"]), ("Battery Load Test Guide", "LOAD STEPS"))
    n.result(1, True)
    self.assertEqual(n.sent, [])

  def test_split_long_body(self):
    body = "\n\n".join(["x" * 1000] * 6)
    parts = pn.split_body(body)
    self.assertGreater(len(parts), 1)
    self.assertTrue(all(len(p.encode()) <= pn.MAX_BYTES for p in parts))
    self.assertEqual("\n\n".join(parts), body)

  def test_clean_channel(self):
    self.assertEqual(pn.clean_channel("bolt k7/f2!"), "boltk7f2")


if __name__ == "__main__":
  unittest.main()
