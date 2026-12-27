"""The car's own odometer (0x120). Real numbers from Dec 26, 2026: 57,776.97 mi parked, 57,782.20 mi after the drive home."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import maintenance as m

KM = 1 / 0.621371
RAW_PARKED = 0x005acdc1
T0 = 1_798_000_000.0


def cfg():
  return m.config_from({"MaintEnabled": "1", "MaintTireRotInterval": "1"})


def car(mi, comma_km):
  return (mi * KM, comma_km)


class TestReader(unittest.TestCase):
  def test_real_reading_matches_the_dash(self):
    o = m.CarOdometer()
    self.assertIsNone(o.update(RAW_PARKED, 0.0))                       # one reading alone isn't trusted
    self.assertEqual(int(o.update(RAW_PARKED, 1.0) * m.KM_TO_MI), 57776)
    self.assertIsNone(o.update(RAW_PARKED, 100.0))                     # parked: nothing new to save

  def test_saves_at_most_every_30_s(self):
    o = m.CarOdometer()
    saves = [t for t in range(600) if o.update(RAW_PARKED + t, float(t)) is not None]
    self.assertLessEqual(len(saves), 21)

  def test_garbage_is_ignored(self):
    o = m.CarOdometer()
    for raw in (0, 0, 0xFFFFFFFF, 0xFFFFFFFF, RAW_PARKED, 0xFFFFFFFF, RAW_PARKED):
      self.assertIsNone(o.update(raw, 0.0))

  def test_param_parsing(self):
    self.assertIsNone(m.parse_car_odometer(None))
    self.assertIsNone(m.parse_car_odometer("junk"))
    self.assertIsNone(m.parse_car_odometer('{"km": 5}'))
    self.assertEqual(m.parse_car_odometer('{"km": 92983.0, "comma_km": 40.0}'), (92983.0, 40.0))


class TestSync(unittest.TestCase):
  def setUp(self):
    self.s = m.new_state(T0, 1000.0)

  def sync(self, mi, comma_km):
    km, _ = m.sync_car(self.s, comma_km, car(mi, comma_km))
    return km

  def test_nothing_changes_without_the_car(self):
    before = json.dumps(self.s)
    self.assertEqual(m.sync_car(self.s, 1234.0, None), (1234.0, False))
    self.assertEqual(json.dumps(self.s), before)

  def test_fills_itself_in(self):
    st = m.status(self.s, cfg(), T0, self.sync(57782.2, 1000.0))
    self.assertEqual(st["odometer"], "57,782 mi \u00B7 from the car")
    self.assertTrue(st["odometer_car"])

  def test_logged_rotation_survives_the_switch(self):
    m.apply_action(self.s, "odo:57000", T0, 1000.0)
    m.apply_action(self.s, "lastrot:55000", T0, 1000.0)
    km = self.sync(57100.0, 1000.0 + 90 * KM)                          # the comma missed 10 of those miles
    self.assertAlmostEqual(m.odometer_at(self.s, self.s["items"]["tire_rotation"]["km"]), 55000, places=3)
    self.assertAlmostEqual(m.tire_miles_left(self.s, cfg(), km), 2900, places=3)

  def test_rotation_without_an_odometer_keeps_its_count(self):
    m.apply_action(self.s, "done:tire_rotation", T0, 1000.0)
    km = self.sync(57000.0, 1000.0 + 100 * KM)
    self.assertAlmostEqual(m.tire_miles_left(self.s, cfg(), km), 4900, places=3)

  def test_miles_without_the_comma_count(self):
    km = self.sync(57000.0, 1000.0)
    m.apply_action(self.s, "done:tire_rotation", T0, km)
    km = self.sync(57300.0, 1000.0)                                    # comma stayed on the desk for 300 miles
    self.assertAlmostEqual(m.tire_miles_left(self.s, cfg(), km), 4700, places=3)
    st = m.status(self.s, cfg(), T0, km)["tire_rotation"]
    self.assertIn("4,700 mi left \u00B7 due at 62,000 mi\nLast rotated ", st)
    self.assertTrue(st.endswith(" at 57,000 mi"))

  def test_typo_in_the_typed_odometer_does_not_shift_anything(self):
    m.apply_action(self.s, "done:tire_rotation", T0, 1000.0)
    for typed in ("5700", "75000", "57900"):
      s = json.loads(json.dumps(self.s))
      m.apply_action(s, f"odo:{typed}", T0, 1000.0)
      km, _ = m.sync_car(s, 1000.0, car(57000.0, 1000.0))
      self.assertAlmostEqual(m.odometer(s, km), 57000.0, places=3)
      self.assertAlmostEqual(m.tire_miles_left(s, cfg(), km), 5000, delta=0.01)

  def test_long_nonstop_drive_is_not_a_lost_signal(self):
    self.sync(57000.0, 1000.0)
    km, _ = m.sync_car(self.s, 1000.0 + 250 * KM, car(57250.0, 1000.0))   # the comma adds the whole drive at the end
    self.assertAlmostEqual(m.odometer(self.s, km), 57250.0, places=3)

  def test_lost_signal_falls_back_and_comes_back(self):
    km = self.sync(57000.0, 1000.0)
    m.apply_action(self.s, "done:tire_rotation", T0, km)
    last = car(57000.0, 1000.0)
    km, changed = m.sync_car(self.s, 1000.0 + 600.0, last)
    self.assertTrue(changed)
    self.assertAlmostEqual(m.odometer(self.s, km), 57000 + 600 * m.KM_TO_MI, places=2)
    st = m.status(self.s, cfg(), T0, km)
    self.assertFalse(st["odometer_car"])                               # Set odometer button comes back
    self.assertNotIn("from the car", st["odometer"])
    self.assertEqual(m.sync_car(self.s, 1600.0, last), (km, False))
    km = self.sync(57400.0, 1650.0)
    self.assertAlmostEqual(m.odometer(self.s, km), 57400.0, places=3)
    self.assertAlmostEqual(m.tire_miles_left(self.s, cfg(), km), 4600, delta=0.01)

  def test_different_car_keeps_the_count(self):
    km = self.sync(57000.0, 1000.0)
    m.apply_action(self.s, "done:tire_rotation", T0, km)
    km = self.sync(20000.0, 1000.0)
    self.assertAlmostEqual(m.odometer(self.s, km), 20000.0, places=3)
    self.assertAlmostEqual(m.tire_miles_left(self.s, cfg(), km), 5000, delta=0.01)

  def test_restart_picks_up_where_it_left_off(self):
    km = self.sync(57000.0, 1000.0)
    s2 = m.load_state(json.dumps(self.s), T0, 1000.0)
    self.assertEqual(m.sync_car(s2, 1000.0, car(57000.0, 1000.0)), (km, False))

  def test_filter_history(self):
    km = self.sync(57000.0, 1000.0)
    self.assertNotIn("In since", m.status(self.s, cfg(), T0, km)["cabin"])          # nothing made up before the first one is logged
    m.apply_action(self.s, "done:cabin", T0, km)
    self.assertNotIn("before", m.status(self.s, cfg(), T0, km)["cabin"])
    km = self.sync(71200.0, 1500.0)
    m.apply_action(self.s, "done:cabin", T0 + 300 * 86400, km)
    km = self.sync(72200.0, 1500.0)
    lines = m.status(m.load_state(json.dumps(self.s), T0, 0), cfg(), T0 + 330 * 86400, km)["cabin"].split("\n")
    self.assertTrue(lines[0].endswith("mi left"))
    self.assertRegex(lines[1], r"^In since \w+ \d+, 2027 at 71,200 mi \u00B7 1,000 mi on it$")
    self.assertRegex(lines[2], r"^The one before lasted 14,200 mi, \w+ \d+, 2026 to \w+ \d+, 2027$")
    for i in range(30):
      m.apply_action(self.s, "done:cabin", T0 + (331 + i) * 86400, km)
    self.assertEqual(len(self.s["cabin_history"]), m.FILTERS_KEPT)

  def test_load_test_saves_the_conditions(self):
    km = self.sync(57782.2, 1000.0)
    m.apply_action(self.s, "loadtest:amps:409/520/0", T0, km, 9.4)
    text = m.status(self.s, cfg(), T0, km)["loadtest"]
    self.assertIn("79% of rated (409 of 520 amps)", text)
    self.assertRegex(text, r"\n\d+:\d\d [AP]M \u00B7 57,782 mi \u00B7 49\u00B0F outside$")
    m.apply_action(self.s, "loadtest:pass", T0, km, None)
    self.assertTrue(m.status(self.s, cfg(), T0, km)["loadtest"].endswith("57,782 mi"))
    self.s["loadtests"] = [{"t": T0, "result": "amps", "measured": 409, "rated": 520, "charged": False}]   # saved before this
    self.assertTrue(m.status(self.s, cfg(), T0, km)["loadtest"].endswith("not charged first"))

  def test_tire_check_shows_its_mileage(self):
    km = self.sync(57740.0, 1000.0)
    m.apply_action(self.s, "done:pressure:38", T0, km, -2.2)
    st = m.status(self.s, cfg(), T0, self.sync(57782.0, 1060.0))
    self.assertTrue(st["pressure"].endswith("28\u00B0F outside, 57,740 mi"))


if __name__ == "__main__":
  unittest.main()
