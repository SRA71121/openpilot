import tempfile
import types
import unittest
from unittest import mock

from openpilot.selfdrive.frogpilot.functions.tests import test_consolidation as tc  # noqa: F401  stubs the device-only modules
from openpilot.selfdrive.frogpilot.functions import maintenance as mt
from openpilot.selfdrive.frogpilot.functions import smart_eco_trips as trips
from openpilot.selfdrive.frogpilot.functions import smart_ecod
from openpilot.selfdrive.frogpilot.functions import tire_watch as tw
from openpilot.selfdrive.frogpilot.functions.car_listen import CarListen, TripOdometer

H = 3600.0
T0 = 1_798_000_000.0


def f(x):
  return (x - 32) * 5 / 9


def cfg(**kw):
  c = mt.config_from({"MaintEnabled": "1", "MaintTireMaxPsi": "50", "MaintPlacardPsi": "38", "MaintPressureTarget": "38"})
  c.update(enabled=True, tire_max=50.0, placard=38.0, outside_c=f(25), **kw)
  return c


class Tires(unittest.TestCase):
  def setUp(self):
    self.s, self.c, self.n = mt.new_state(T0, 0.0), cfg(), 0

  def read(self, kind, psi, t, temp_f=25, mi=None):
    self.n += 1
    raw = __import__("json").dumps({"id": f"x-{self.n}", "kind": kind, "psi": psi, "mi": mi if mi is not None else {"start": 0, "warm": 3, "park": 20}[kind]})
    temp = None if temp_f is None else f(temp_f)
    out = mt.tire_reading(self.s, self.c, raw, t, 0.0, temp)
    mt.tire_reading(self.s, self.c, raw, t + 200, 0.0, temp)      # the same reading again settles, never counts twice
    return out[1]

  def ids(self, t):
    return [r["id"] for r in mt.reminders(self.s, self.c, t, 0.0)]

  def drive(self, t, start, warm, park, temp_f=25):
    self.read("start", start, t, temp_f)
    note = self.read("warm", warm, t + 400, temp_f)
    self.read("park", park, t + 2000, temp_f)
    mt.drive_ended(self.s, t + 2010)
    return note

  def log(self):
    return self.s["tires_now"]["log"]

  def test_normal_days_say_nothing(self):
    temps = [25, 60, 10, 45, 70, 5]
    for k, tf in enumerate(temps):
      p = tw.at_temp(38.0, f(45), f(tf))
      self.assertEqual(self.drive(T0 + k * 12 * H, [p] * 4, [max(p + 2, 36.5)] * 4, [p + 4] * 4, tf), "")
      self.assertFalse({"tire_low", "tire_high"} & set(self.ids(T0 + k * 12 * H + 3000)))
    self.assertEqual(self.log(), [])

  def test_low_after_three_miles(self):
    note = self.drive(T0, [35, 33, 35, 35], [37, 34.2, 37, 37], [38, 35.5, 38, 38])
    self.assertEqual(note, "Left rear is low: 34 psi after 3 miles")
    self.assertIn("tire_low", self.ids(T0 + 3000))
    self.assertIn("pressure", mt.status(self.s, self.c, T0 + 3000, 0.0)["due"])
    self.read("start", [35, 38, 35, 35], T0 + 20 * H)             # filled: gone
    self.assertNotIn("tire_low", self.ids(T0 + 20 * H))

  def test_cold_start_low_is_not_a_warning(self):
    self.read("start", [34] * 4, T0)
    self.assertNotIn("tire_low", self.ids(T0 + 10))

  def test_next_drive_button(self):
    self.drive(T0, [33] * 4, [34] * 4, [34.5] * 4)
    mt.apply_action(self.s, "nextdrive:tire_low", T0 + 3000, 0.0)
    self.assertNotIn("tire_low", self.ids(T0 + 3000))
    mt.new_drive(self.s)
    self.assertIn("tire_low", self.ids(T0 + 3000))
    mt.apply_action(self.s, "later:tire_low", T0 + 3000, 0.0)
    mt.new_drive(self.s)
    self.assertNotIn("tire_low", self.ids(T0 + 3000))

  def test_high_only_when_cold(self):
    self.drive(T0, [41] * 4, [44] * 4, [47] * 4)
    self.assertNotIn("tire_high", self.ids(T0 + 3000))            # warm: normal
    self.read("start", [46.5] * 4, T0 + 1 * H)                    # an hour later: still warm
    self.assertNotIn("tire_high", self.ids(T0 + 1 * H))
    mt.drive_ended(self.s, T0 + 1 * H + 500)
    self.read("start", [47, 41, 41, 41], T0 + 12 * H)
    self.assertIn("tire_high", self.ids(T0 + 12 * H))
    self.assertEqual(tw.high_title(self.s["tires_now"]), "Left front is high: 47 psi")

  def test_last_drives_numbers_repeated_are_not_cold(self):
    self.drive(T0, [42] * 4, [45] * 4, [47] * 4)
    self.read("start", [47] * 4, T0 + 12 * H)
    self.assertNotIn("tire_high", self.ids(T0 + 12 * H))

  def test_fill_logged(self):
    self.drive(T0, [35, 33, 35, 35], [37, 35, 37, 37], [39, 37, 39, 39])
    self.drive(T0 + 12 * H, [35, 33, 35, 35.5], [37, 35, 37, 37], [39, 37, 39, 39])
    self.assertEqual(self.log(), [])
    self.read("start", [38] * 4, T0 + 24 * H)
    self.assertEqual(len(self.log()), 1)
    self.assertEqual(self.s["items"]["pressure"]["t"], T0 + 24 * H)
    text = mt.status(self.s, self.c, T0 + 24 * H + 300, 0.0)["pressure"]
    self.assertIn("Last filled", text)
    self.assertIn("left rear 33 to 38", text)

  def test_fill_mid_day_logged_once(self):
    self.drive(T0, [35] * 4, [37] * 4, [38] * 4)
    self.drive(T0 + 1 * H, [41] * 4, [42] * 4, [42] * 4)          # aired up warm at a stop
    self.drive(T0 + 14 * H, [38] * 4, [40] * 4, [42] * 4)
    self.assertEqual(len(self.log()), 1)

  def test_missed_park_reading_is_not_a_fill(self):
    self.read("start", [35] * 4, T0)
    self.read("warm", [37] * 4, T0 + 400)
    mt.drive_ended(self.s, T0 + 3000)
    self.read("start", [41] * 4, T0 + 3300)                       # hot restart
    self.assertEqual(self.log(), [])

  def test_no_claim_without_temperature(self):
    self.drive(T0, [35] * 4, [37] * 4, [39] * 4, 10)
    self.read("start", [40] * 4, T0 + 24 * H, None)
    mt.drive_ended(self.s, T0 + 25 * H)
    self.assertEqual(self.log(), [])

  def test_bad_input(self):
    for raw in (None, "", "{", "[]", "{}", '{"id":1,"kind":"start","mi":0,"psi":[1,2]}', '{"id":1,"kind":"warm","mi":3,"psi":[null,null,null,null]}'):
      self.assertEqual(mt.tire_reading(self.s, self.c, raw, T0, 0.0, None), (False, ""))
    self.read("warm", [None, 38, 38, 38], T0)
    mt.status(self.s, self.c, T0, 0.0)


class Listen(unittest.TestCase):
  def go(self, c, t, secs, miles=0.0, parked=False, still=False, busy=False, hear=True):
    out, on_s = [], 0.0
    for i in range(int(secs * 20)):
      t += 0.05
      if hear and c.kind:
        c.heard_battery(376.0, 5.0, still)
        if i % 20 == 0:
          c.heard_tires([38.0] * 4)
      on, r = c.update(t, miles, parked, still, busy)
      on_s += 0.05 * on
      if r:
        out.append(r)
    return t, out, on_s

  def test_whole_drive(self):
    c = CarListen(0.0)
    t, out, on = self.go(c, 0.0, 60, parked=True, still=True)
    self.assertEqual([(r["kind"], r["volts"], r["psi"]) for r in out], [("start", 376.0, [38.0] * 4)])
    self.assertLess(on, 5)
    t, out, _ = self.go(c, t, 60, miles=2.0)
    self.assertEqual(out, [])
    t, out, _ = self.go(c, t, 60, miles=3.1)
    self.assertEqual([r["kind"] for r in out], ["warm"])
    t, out, _ = self.go(c, t, 600, miles=30.0)
    self.assertEqual(out, [])
    t, out, on = self.go(c, t, 60, miles=30.0, parked=True, still=True)
    self.assertEqual([(r["kind"], r["volts"]) for r in out], [("park", 376.0)])
    self.assertLess(on, 14)   # the Park listen, and a couple of short power checks

  def test_never_while_openpilot_has_speed(self):
    c = CarListen(0.0)
    t, out, on = self.go(c, 0.0, 200, miles=5.0, busy=True)
    self.assertEqual((out, on), ([], 0.0))

  def test_engaging_ends_it_at_once(self):
    c = CarListen(0.0)
    t, _, on = self.go(c, 0.0, 14, hear=False)
    self.assertGreater(on, 1)
    self.assertFalse(c.update(t + 0.05, 0.1, False, False, True)[0])

  def test_silent_port_gives_up(self):
    c, t, total = CarListen(0.0), 0.0, 0.0
    for m in range(0, 60):
      t, _, on = self.go(c, t, 60, miles=float(m), hear=False)
      total += on
    self.assertLess(total, 5 * 26)

  def test_turned_off_right_after_park(self):
    c = CarListen(0.0)
    t, _, _ = self.go(c, 0.0, 60, parked=True, still=True)
    t, _, _ = self.go(c, t, 60, miles=3.5)
    t, out, _ = self.go(c, t, 2, miles=9.0, parked=True, still=True)
    self.assertEqual(out, [])
    self.assertEqual(c.flush(9.0)["volts"], 376.0)
    self.assertIsNone(c.flush(9.0))

  def test_odometer(self):
    o = TripOdometer()
    o.update(0)
    o.update(int(93000 * 64))
    self.assertIsNone(o.first_mi)
    o.update(int(93000.2 * 64))
    o.update(int(93001 * 64))
    self.assertAlmostEqual(o.now_mi - o.first_mi, 0.5, delta=0.05)


class Wiring(unittest.TestCase):
  def test_step_and_save(self):
    vl = {smart_ecod.TIRE_MSG: dict.fromkeys(("TireLF", "TireLR", "TireRF", "TireRR"), 65.0),
          smart_ecod.HV_MSG: {"HVBatteryVoltage": 376.0, "HVBatteryCurrent": 1.0}}
    parser = types.SimpleNamespace(update_strings=lambda s: {smart_ecod.TIRE_ADDR, smart_ecod.HV_ADDR}, vl=vl)
    mem = tc.FakeParams("/listen")
    ex = {"mem": mem, "car": CarListen(0.0), "car_parser": parser, "car_on": False, "trip_odo": TripOdometer(), "tire_n": 0, "drive_id": 7,
          "listen": types.SimpleNamespace(active=False)}
    trip, seen = trips.TripLog(T0), set()
    with mock.patch.object(smart_ecod.trips, "note_rested") as rested:
      for i in range(1200):
        smart_ecod.step_car_listen(ex, i * 0.05, [b"x"] if ex["car_on"] else [], trip, True, True, False)
        seen.add(mem.get_bool("ObdListen"))
    self.assertEqual(seen, {True, False})
    self.assertFalse(mem.get_bool("ObdListen"))
    self.assertEqual(trip.v_start, 376.0)
    rested.assert_called_once()
    self.assertEqual(tw.parse(mem.get("CarTires"))["kind"], "start")

  def test_errors_stay_inside(self):
    mem = tc.FakeParams("/listen2")
    smart_ecod.step_car_listen({"mem": mem, "car_on": True}, 0, [], None, True, True, False)
    self.assertFalse(mem.get_bool("ObdListen"))

  def test_rested_goes_to_the_last_trip(self):
    d = tempfile.mkdtemp()
    t = trips.TripLog(T0)
    t.dist_m, t.time_s, t.end_epoch, t.v_start, t.v_end, t.odo_start, t.odo_end = 90000.0, 3600.0, T0 + 3600, 395.0, 371.0, 57782.0, 57837.0
    trips.finalize(t, d)
    self.assertFalse(trips.note_rested(373.0, T0 + 3700, d))      # only just parked
    self.assertTrue(trips.note_rested(373.0, T0 + 3600 + 9 * H, d))
    self.assertFalse(trips.note_rested(380.0, T0 + 40 * H, d))    # once
    s = trips.load_trips(d)[0]
    self.assertEqual((s["v_start"], s["v_end"], s["v_rest"], s["rest_h"], s["odo_end"]), (395.0, 371.0, 373.0, 9.0, 57837.0))


if __name__ == "__main__":
  unittest.main()
