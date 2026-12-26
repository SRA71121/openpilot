import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import maintenance as m  # noqa: E402

DAY = 86400.0
MI = 1 / m.KM_TO_MI  # km per mile


def cfg(**kw):
  raw = {"MaintEnabled": "1"}
  raw.update(kw)
  return m.config_from(raw)


def ids(s, c, now, km):
  return [r["id"] for r in m.reminders(s, c, now, km)]


class TestMaintenance(unittest.TestCase):
  def setUp(self):
    self.t0 = 1_800_000_000.0
    self.s = m.new_state(self.t0, 1000.0)
    self.c = cfg()

  def test_windshield_schedule_is_opt_in(self):
    later = self.t0 + 40 * DAY
    self.assertNotIn("windshield", ids(self.s, self.c, later, 1000.0))          # off by default
    on = cfg(MaintWindshieldOn="1")
    self.assertIn("windshield", ids(self.s, on, later, 1000.0))                  # monthly when on
    three = cfg(MaintWindshieldOn="1", MaintWindshieldMonths="1")
    self.assertNotIn("windshield", ids(self.s, three, later, 1000.0))            # 3 months: not yet
    m.apply_action(self.s, "done:windshield", later, 1000.0)
    self.assertNotIn("windshield", ids(self.s, on, later + DAY, 1000.0))

  def test_haze_warning_shows_for_everyone(self):
    hazy = cfg(MaintEnabled="0", WindshieldHazy="1")                             # even with maintenance off
    cards = m.reminders(self.s, hazy, self.t0, 1000.0)
    self.assertEqual(cards[0]["title"], "Your windshield is getting hazy")
    self.assertIn("affects you too", cards[0]["text"])
    self.assertEqual(m.status(self.s, cfg(WindshieldHazy="1"), self.t0, 1000.0)["windshield"], "Looks hazy")

  def test_nothing_on_day_one(self):
    self.assertEqual(ids(self.s, self.c, self.t0, 1000.0), [])

  def test_tire_countdown_milestones_once_each(self):
    m.apply_action(self.s, "done:tire_rotation", self.t0, 1000.0)
    m.apply_action(self.s, "done:after_rotation", self.t0, 1000.0)   # lug check done
    seen = []
    for left in (600, 480, 400, 240, 99, 49, 24, 0, -50):
      km = 1000.0 + (5000 - left) * MI
      m.apply_action(self.s, "done:after_rotation", self.t0, km)     # clear the +50 mi re-check
      cards = [r for r in m.reminders(self.s, self.c, self.t0, km) if r["id"] == "tire_rotation"]
      if cards:
        seen.append((left, cards[0]["done"]))
        if cards[0]["done"] == "Got it":
          m.apply_action(self.s, cards[0]["action"], self.t0, km)
    self.assertEqual([x[0] for x in seen], [480, 240, 99, 49, 24, 0, -50])
    self.assertEqual(seen[-1][1], "Rotated")
    # acknowledging 480 doesn't re-show at 400 (same 500 milestone)
    self.assertNotIn(400, [x[0] for x in seen])

  def test_rotation_triggers_lug_check_then_recheck_at_50(self):
    m.apply_action(self.s, "done:tire_rotation", self.t0, 1000.0)
    c = cfg(MaintLugTorque="80")
    r = m.reminders(self.s, c, self.t0, 1000.0)
    self.assertEqual(r[0]["id"], "after_rotation")
    self.assertIn("80 ft-lb", r[0]["text"])
    self.assertIn("38 psi", r[0]["text"])
    m.apply_action(self.s, "done:after_rotation", self.t0, 1000.0)
    self.assertNotIn("after_rotation", ids(self.s, c, self.t0, 1000.0 + 30 * MI))
    r = m.reminders(self.s, c, self.t0, 1000.0 + 51 * MI)
    self.assertEqual(r[0]["title"], "Re-check lug nut torque")
    m.apply_action(self.s, "done:after_rotation", self.t0, 1000.0 + 51 * MI)
    self.assertNotIn("after_rotation", ids(self.s, c, self.t0, 1000.0 + 60 * MI))

  def test_time_items_and_reset(self):
    later = self.t0 + 22 * DAY
    self.assertIn("pressure", ids(self.s, self.c, later, 1000.0))
    self.assertNotIn("monthly", ids(self.s, self.c, later, 1000.0))
    self.assertIn("monthly", ids(self.s, self.c, self.t0 + 31 * DAY, 1000.0))
    self.assertIn("kit", ids(self.s, self.c, self.t0 + 92 * DAY, 1000.0))
    m.apply_action(self.s, "done:pressure", later, 1000.0)
    self.assertNotIn("pressure", ids(self.s, self.c, later + DAY, 1000.0))
    self.assertIn("pressure", ids(self.s, self.c, later + 21 * DAY, 1000.0))

  def test_two_week_pressure_option(self):
    self.assertIn("pressure", ids(self.s, cfg(MaintPressureWeeks="0"), self.t0 + 15 * DAY, 1000.0))

  def test_answered_reminder_does_not_pop_up_again(self):
    later = self.t0 + 22 * DAY
    m.apply_action(self.s, "later:pressure", later, 1000.0)
    self.assertNotIn("pressure", ids(self.s, self.c, later, 1000.0))
    m.new_drive(self.s)                                    # next drive: still quiet (Dec 14)
    self.assertNotIn("pressure", ids(self.s, self.c, later + DAY, 1000.0))
    m.apply_action(self.s, "done:pressure", later + 2 * DAY, 1000.0)
    self.assertIn("pressure", ids(self.s, self.c, later + 2 * DAY + 22 * DAY, 1000.0))   # next one due pops up again

  def test_switches(self):
    later = self.t0 + 400 * DAY
    self.assertTrue(len(ids(self.s, self.c, later, 1000.0)) >= 3)
    self.assertEqual(ids(self.s, cfg(MaintEnabled="0"), later, 1000.0), [])
    self.assertNotIn("pressure", ids(self.s, cfg(MaintPressureOn="0"), later, 1000.0))

  def test_cabin_by_miles_or_two_years(self):
    self.assertIn("cabin", ids(self.s, self.c, self.t0, 1000.0 + 22600 * MI))
    self.assertIn("cabin", ids(self.s, self.c, self.t0 + 731 * DAY, 1000.0))
    self.assertIn("cabin", ids(self.s, cfg(MaintCabinInterval="0"), self.t0, 1000.0 + 12100 * MI))

  def test_odometer_and_past_rotation(self):
    m.apply_action(self.s, "odo:41236", self.t0, 1000.0)
    self.assertEqual(m.status(self.s, self.c, self.t0, 1000.0)["odometer"], "41,236 mi")
    self.assertEqual(m.status(self.s, self.c, self.t0, 1000.0 + 100 * MI)["odometer"], "41,336 mi")
    m.apply_action(self.s, "lastrot:37000", self.t0, 1000.0)          # rotated 4,236 mi ago
    left = m.tire_miles_left(self.s, self.c, 1000.0)
    self.assertAlmostEqual(left, 764, delta=1)
    self.assertFalse(m.apply_action(self.s, "lastrot:50000", self.t0, 1000.0))  # in the future: rejected

  def test_custom_intervals(self):
    self.assertEqual(cfg(MaintTireRotInterval="3", MaintTireRotCustom="6000")["tire_mi"], 6000)
    self.assertEqual(cfg(MaintTireRotInterval="3", MaintTireRotCustom="junk")["tire_mi"], 5000)
    self.assertEqual(cfg(MaintCabinInterval="2", MaintCabinCustom="15000")["cabin_mi"], 15000)

  def test_due_list_ignores_snooze(self):
    later = self.t0 + 22 * DAY
    m.apply_action(self.s, "later:pressure", later, 1000.0)
    self.assertIn("pressure", m.status(self.s, self.c, later, 1000.0)["due"])
    self.assertNotIn("pressure", ids(self.s, self.c, later, 1000.0))

  def test_loadtest_log(self):
    m.apply_action(self.s, "loadtest:pass", self.t0, 1000.0)
    self.assertIn("Pass", m.status(self.s, self.c, self.t0 + 21 * DAY, 1000.0)["loadtest"])
    self.assertIn("3 weeks ago", m.last_loadtest_age_text(self.s, self.t0 + 21 * DAY))

  def test_loadtest_amps(self):
    def line(action, **c):
      s = m.new_state(self.t0, 1000.0)
      self.assertTrue(m.apply_action(s, action, self.t0, 1000.0))
      return m.status(s, dict(self.c, **c), self.t0, 1000.0)
    st = line("loadtest:amps:409/520/0")   # Dec 25: the tester called this 62% and REPLACE
    self.assertIn("79% of rated (409 of 520 amps)", st["loadtest"])
    self.assertIn("Worn, still working. Charge and retest", st["loadtest"])
    self.assertIn("not charged first", st["loadtest"])
    self.assertEqual(st["loadtest_rated"], "520")
    self.assertFalse(st["loadtest_replace"])
    self.assertNotIn("retest", line("loadtest:amps:409/520/1")["loadtest"])
    for amps, text in ((416, "Good"), (415, "Good"), (413, "Worn"), (364, "Worn"), (358, "Time to replace"), (560, "108%")):
      self.assertIn(text, line(f"loadtest:amps:{amps}/520/1")["loadtest"])
    low = line("loadtest:amps:300/520/0")   # never told to replace a battery that wasn't charged
    self.assertIn("Low. Charge and retest", low["loadtest"])
    self.assertFalse(low["loadtest_replace"])
    self.assertTrue(line("loadtest:amps:300/520/1")["loadtest_replace"])
    new = line("loadtest:amps:409/520/1", battery_t=self.t0 + 1)   # a newer battery starts fresh
    self.assertIn("No load test", new["loadtest"])
    self.assertEqual(new["loadtest_rated"], "")

  def test_loadtest_amps_junk(self):
    for bad in ("", "409", "409/520", "409/0/1", "x/520/1", "409/520/2", "9/520/1", "409/99999/1"):
      self.assertFalse(m.apply_action(self.s, "loadtest:amps:" + bad, self.t0, 1000.0))
    self.assertEqual(self.s["loadtests"], [])

  def test_state_roundtrip_and_garbage(self):
    import json
    m.apply_action(self.s, "done:tire_rotation", self.t0, 1000.0)
    s2 = m.load_state(json.dumps(self.s), self.t0, 2000.0)
    self.assertTrue(s2["tire_known"])
    s3 = m.load_state("not json", self.t0, 2000.0)
    self.assertFalse(s3["tire_known"])
    self.assertEqual(ids(s3, self.c, self.t0, 2000.0), [])


  def test_pressure_check_by_season(self):
    self.assertEqual(m.pressure_days(12), 14)
    self.assertEqual(m.pressure_days(3), 14)
    self.assertEqual(m.pressure_days(4), 21)
    self.assertEqual(m.pressure_days(10), 21)


  def test_outside_temp_from_car(self):
    self.assertAlmostEqual(m.outside_temp_c(bytes.fromhex("0c00005d5d205d5d")), 6.5)
    self.assertIsNone(m.outside_temp_c(bytes.fromhex("0c00005d5c205d5d")))   # bytes disagree
    self.assertIsNone(m.outside_temp_c(bytes.fromhex("0c00")))

  def test_temperature_swing_asks_for_a_recheck(self):
    c = cfg()
    c["outside_c"] = 14.0                                  # 57.2 F when checked
    m.apply_action(self.s, "done:pressure", self.t0, 1000.0, 14.0)
    ids = lambda: [r["id"] for r in m.reminders(self.s, c, self.t0 + 3 * 86400, 1000.0)]
    c["outside_c"] = 6.0                                   # -14 F: not enough
    self.assertNotIn("pressure", ids())
    c["outside_c"] = 2.0                                   # -21.6 F: recheck
    self.assertIn("pressure", ids())
    card = [r for r in m.reminders(self.s, c, self.t0 + 3 * 86400, 1000.0) if r["id"] == "pressure"][0]
    self.assertEqual(card["title"], "Tire pressure may be low since your last check")
    m.apply_action(self.s, "done:pressure", self.t0 + 3 * 86400, 1000.0, 2.0)   # rechecked: clears
    self.assertNotIn("pressure", [r["id"] for r in m.reminders(self.s, c, self.t0 + 3 * 86400, 1000.0)])

  def test_no_temperature_no_swing_reminder(self):
    c = cfg()
    m.apply_action(self.s, "done:pressure", self.t0, 1000.0, None)
    c["outside_c"] = 30.0
    self.assertNotIn("pressure", [r["id"] for r in m.reminders(self.s, c, self.t0 + 86400, 1000.0)])


  def test_swing_colder_says_low(self):
    c = cfg()
    m.apply_action(self.s, "done:pressure:38", self.t0, 1000.0, 10.0)     # 50 F
    c["outside_c"] = -2.0                                                 # 28 F: -22 F, about 36.4 psi
    card = self._pressure_card(c, self.t0 + 86400)
    self.assertEqual(card["title"], "Tire pressure may be low since your last check")
    self.assertIn("22\u00B0F colder", card["text"])

  def test_gas_law_estimate(self):
    self.assertAlmostEqual(m.est_cold_psi(38, 4.44, 26.67), 42.2, places=1)   # 40 F -> 80 F

  def _pressure_card(self, c, when):
    cards = [r for r in m.reminders(self.s, c, when, 1000.0) if r["id"] == "pressure"]
    return cards[0] if cards else None

  def test_near_max_warning(self):
    c = cfg(MaintTireMaxPsi="41")
    m.apply_action(self.s, "done:pressure:38", self.t0, 1000.0, 4.44)      # 38 psi at 40 F
    c["outside_c"] = 10.0                                                 # 50 F: about 39.1 psi, over the 38 safe top
    self.assertIn("above your safe range", self._pressure_card(c, self.t0 + 86400)["title"])   # 41 max: top = sticker 38
    c["outside_c"] = 21.0                                                 # 70 F: about 40.9, within 1 of 41
    card = self._pressure_card(c, self.t0 + 86400)
    self.assertIn("near the max", card["title"])
    self.assertIn("Never let air out of hot tires", card["text"])
    self.assertIn("near max", m.status(self.s, c, self.t0 + 86400, 1000.0)["pressure"])

  def test_low_after_cold_snap(self):
    c = cfg()
    m.apply_action(self.s, "done:pressure:38", self.t0, 1000.0, 10.0)     # 50 F
    c["outside_c"] = -8.0                                                 # 18 F: about 34.8 psi
    card = self._pressure_card(c, self.t0 + 86400)
    self.assertIn("likely low since your last check", card["title"])

  def test_warmer_day_is_quiet_until_past_the_safe_range(self):
    c = cfg()
    c.update(tire_max=50.0, placard=38.0)                                 # safe range tops out at 45
    m.apply_action(self.s, "done:pressure:38", self.t0, 1000.0, -2.2)     # 28 F
    for now_c in (9.4, 15.6, 25.0):                                       # 49, 60 and 77 F: up to about 43 psi
      c["outside_c"] = now_c
      self.assertNotIn("pressure", [r["id"] for r in m.reminders(self.s, c, self.t0 + 86400, 1000.0)])
      self.assertNotIn("high", m.status(self.s, c, self.t0 + 86400, 1000.0)["pressure"])
    c["outside_c"] = 40.0                                                 # 104 F: about 46 psi
    self.assertIn("above your safe range", self._pressure_card(c, self.t0 + 86400)["title"])

  def test_status_shows_the_last_check(self):
    import time
    c = cfg()
    t = time.mktime((2026, 12, 26, 9, 5, 0, 0, 0, -1))
    m.apply_action(self.s, "done:pressure:38", t, 1000.0, -2.2)
    c["outside_c"] = 9.4
    text = m.status(self.s, c, t + 3600, 1000.0)["pressure"]
    self.assertIn("Last check: 38 psi, Dec 26, 9:05 AM, 28\u00B0F outside", text)
    self.assertIn("about 40 psi now (estimate)", text)
    m.apply_action(self.s, "done:pressure:38", t, 1000.0, None)
    self.assertIn("temperature not read", m.status(self.s, c, t + 3600, 1000.0)["pressure"])
    self.assertNotIn("Last check", m.status(m.new_state(t, 0), c, t, 0)["pressure"])

  def test_swing_message_has_numbers(self):
    c = cfg()
    m.apply_action(self.s, "done:pressure:38", self.t0, 1000.0, 16.0)
    c["outside_c"] = 4.44                                                 # -21 F
    card = self._pressure_card(c, self.t0 + 86400)
    self.assertEqual(card["title"], "Tire pressure may be low since your last check")
    self.assertIn("you entered at your last check: 38 psi at 61", card["text"])
    self.assertIn("about 36 psi cold. This is an estimate", card["text"])


  def test_new_tires_restart_rotation_and_lug_check(self):
    c = cfg()
    self.assertTrue(m.apply_action(self.s, "newtires:", self.t0 + 86400, 5000.0))
    self.assertEqual(self.s["after_rot"]["stage"], 1)                     # lug nut check first
    self.assertEqual(m.tire_miles_left(self.s, c, 5000.0), c["tire_mi"])  # rotation count starts over
    self.assertIn("installed", m.status(self.s, c, self.t0 + 2 * 86400, 5000.0 + 160.9)["tire_install"])
    self.assertIn("100 mi ago", m.status(self.s, c, self.t0 + 2 * 86400, 5000.0 + 160.9)["tire_install"])


  def test_safe_range_top(self):
    self.assertEqual(m.safe_top(50), 45)
    self.assertEqual(m.safe_top(51), 46)
    self.assertEqual(m.safe_top(44), 39.5)
    self.assertEqual(m.safe_top(41, 38), 38)     # never below the door sticker

  def test_above_safe_range_warning(self):
    c = cfg(MaintTireMaxPsi="50")
    m.apply_action(self.s, "done:pressure:43.5", self.t0, 1000.0, 4.44)    # 43.5 at 40 F
    c["outside_c"] = 10.0                                                   # 50 F: about 44.6, under 45
    self.assertIsNone(self._pressure_card(c, self.t0 + 86400))
    c["outside_c"] = 13.0                                                   # 55 F: about 45.4
    card = self._pressure_card(c, self.t0 + 86400)
    self.assertIn("above your safe range", card["title"])
    self.assertIn("45 psi", card["text"])


if __name__ == "__main__":
  unittest.main()
