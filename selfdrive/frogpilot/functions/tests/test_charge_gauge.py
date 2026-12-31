import json
import unittest

from openpilot.selfdrive.frogpilot.functions.tests import test_consolidation as tc  # noqa: F401  stubs the device-only modules
from openpilot.selfdrive.frogpilot.functions import charge_gauge as cg
from openpilot.selfdrive.frogpilot.functions import pack_test as pt
from openpilot.selfdrive.frogpilot.functions import smart_ecod
from openpilot.selfdrive.frogpilot.functions import smart_eco_trips as trips
from openpilot.selfdrive.frogpilot.functions.car_listen import CarListen
from openpilot.selfdrive.frogpilot.functions.smart_eco import RegenLimit

START = {"id": "a", "soc": 98.5, "ah": 182.61, "temp_c": 8}     # Dec 28, 2026


def drive(g, t, miles, kw, mph=50, heater=0.0, listen_every=None, listen_s=3.0):
  v = mph / 2.23694
  n = int(miles / mph * 3600 * 20)
  seen = []
  for i in range(n):
    t += 0.05
    if listen_every and (i * 0.05) % listen_every < listen_s:
      g.heard(t, 380.0, -(kw + heater) * 1000 / 380.0)
    g.update(t, 0.05, v, kw)
    seen.append(g.shown_mi)
  return t, seen


class Gauge(unittest.TestCase):
  def test_dec_28(self):
    g = cg.ChargeGauge(START, {})
    self.assertAlmostEqual(g.full_kwh, 63.9, delta=0.1)
    g.update(1, 0.05, 0, 0)
    self.assertAlmostEqual(g.shown_mi, 0.985 * 63.9 * 3.8, delta=1)

  def test_commute_counts_down(self):
    g = cg.ChargeGauge(START, {})
    drive(g, 0, 30, 10.0)                                          # 0.6 h at 10 + 0.6 kW = 6.4 kWh
    self.assertAlmostEqual(g.soc, 98.5 - 6.36 / 63.9 * 100, delta=0.1)
    self.assertAlmostEqual(g.drift or 0, 0)

  def test_heater_is_learned_and_counted(self):
    real = 98.5 - 0.6 * 14.5 / 63.9 * 100                          # 4.5 kW of heat the motor numbers can't see
    blind, listening = cg.ChargeGauge(START, {}), cg.ChargeGauge(START, {})
    drive(blind, 0, 30, 10.0, heater=4.5)
    drive(listening, 0, 30, 10.0, heater=4.5, listen_every=120)
    self.assertAlmostEqual(listening.soc, real, delta=0.1)
    self.assertGreater(blind.soc, real + 3)
    self.assertLess(listening.miles, blind.miles)

  def test_regen_puts_charge_back(self):
    g = cg.ChargeGauge({**START, "soc": 60}, {})
    drive(g, 0, 5, -8.0, mph=40)
    self.assertGreater(g.soc, 61)

  def test_miles_move_one_at_a_time(self):
    g = cg.ChargeGauge({**START, "soc": 70}, {})
    t, seen = drive(g, 0, 40, 22.0, mph=65)
    steps = [b - a for a, b in zip(seen, seen[1:], strict=False)]
    self.assertTrue(set(steps) <= {-1, 0, 1})
    self.assertLess(seen[-1], seen[0])
    before = seen[-1]
    _, seen = drive(g, t, 0.1, -50, mph=40)                        # one strong stop
    self.assertLessEqual(max(seen) - before, 1)

  def test_gentle_driving_makes_them_climb(self):
    g = cg.ChargeGauge({**START, "soc": 70}, {"mi": 30, "kwh": 30 / 3.0, "soc": 90, "id": "old"})
    _, seen = drive(g, 0, 12, 4.0, mph=35)
    self.assertGreater(seen[-1], seen[0])

  def test_restart_mid_drive_and_new_start(self):
    g = cg.ChargeGauge(START, {})
    drive(g, 0, 20, 12.0)
    saved = json.loads(g.to_json())
    self.assertAlmostEqual(cg.ChargeGauge(START, saved).soc, saved["soc"])       # same start: carries on
    nxt = cg.ChargeGauge({**START, "id": "b", "soc": 89.0}, saved)                # next start: the car's number wins
    self.assertEqual(nxt.soc, 89.0)
    self.assertAlmostEqual(nxt.drift, saved["soc"] - 89.0, delta=0.06)
    self.assertIsNone(cg.ChargeGauge({**START, "id": "c", "soc": 100}, saved).drift)   # charged

  def test_never_guesses(self):
    for start in ({}, {"id": "a", "soc": None}, {"id": "a", "soc": 300}, {"id": "a", "soc": "x"}, {"soc": True}):
      g = cg.ChargeGauge(start, {"soc": 50, "id": "z"})
      self.assertIsNone(g.soc)
      g.update(1, 0.05, 20, 10)
      json.loads(g.to_json())
    for raw in (None, "", "{", "[1]", "3"):
      self.assertEqual(cg.parse(raw), {})

  def test_history(self):
    mi, kwh = cg.history_from([{"miles": 30, "drive_kwh": 7.0, "minutes": 40}, {"miles": 0.4, "drive_kwh": 1, "minutes": 5}])
    self.assertAlmostEqual(cg.ChargeGauge(START, {}, (mi, kwh)).mi_per_kwh, 30 / 7.4, delta=0.01)

  def test_empty(self):
    g = cg.ChargeGauge({**START, "soc": 1.0}, {})
    drive(g, 0, 20, 30.0)
    self.assertEqual((g.soc, g.miles), (0.0, 0.0))


class StartRead(unittest.TestCase):
  def ask(self, answers, on=True):
    sent, params, mem = [], tc.FakeParams("/cg"), tc.FakeParams("/cgm")
    params.put_bool("SmartEcoCruise", on)
    mem.put("PackStart", "old")

    class Q:
      def __init__(self, sendcan, logcan, bus, addrs, request, response, **kw):
        self.pid = int.from_bytes(request[0][1:3], "big")
        sent.append((bus, addrs[0], request[0][0]))

      def get_data(self, timeout, total_timeout):
        return {(0x7E4, None): bytes.fromhex(answers[self.pid])} if self.pid in answers else {}
    pt.run_start_read(params, mem, None, None, lambda *a: None, Q)
    return cg.parse(mem.get("PackStart")), sent, mem.get("PackStart")

  def test_real_answers(self):
    d, sent, _ = self.ask({0x8334: "fa", 0x45F9: "4755", 0x434F: "30"})
    self.assertEqual((d["soc"], d["ah"], d["temp_c"]), (98.5, 182.61, 8))
    self.assertEqual(set(sent), {(1, 0x7E4, 0x22)})                # read only, battery module only
    self.assertEqual(len(sent), 3)

  def test_silent_car_asks_once_and_clears_the_old_number(self):
    _, sent, raw = self.ask({})
    self.assertEqual((len(sent), raw), (1, None))
    self.assertEqual(self.ask({0x8334: "fa"}, on=False)[1:], ([], None))

  def test_charge_without_the_rest(self):
    d, _, _ = self.ask({0x8334: "80"})
    self.assertAlmostEqual(cg.ChargeGauge(d, {}).full_kwh, cg.FULL_KWH)


class Wiring(unittest.TestCase):
  def test_step(self):
    params, mem = tc.FakeParams("/cgw"), tc.FakeParams("/cgwm")
    mem.put("PackStart", json.dumps(START))
    ex = {"gauge": smart_ecod.make_gauge(params, mem), "gauge_save": 0.0}
    trip = trips.TripLog(1.0)
    for i in range(1300):
      pct, mi, mode, _ = smart_ecod.step_gauge(params, ex, i * 0.05, 0.05, 20.0, 12.0, trip, -5.0)
    self.assertTrue(97 < pct < 98.5 and mi > 200)
    self.assertEqual(mode, cg.NONE)                                # never heard the battery: no claim about the heater
    self.assertEqual(trip.soc_start, 98.5)
    self.assertEqual(json.loads(params.get("BatteryGauge"))["id"], "a")
    ex["gauge"] = None                                            # broken gauge: no number, no crash
    self.assertEqual(smart_ecod.step_gauge(params, ex, 0, 0.05, 0, 0, trip), (-1.0, -1.0, 0, 0.0))

  def test_cold_and_full_use_the_battery(self):
    k = RegenLimit().kind
    self.assertEqual(k(True, 10, 5000, 98.0, 8), RegenLimit.FULL)
    self.assertEqual(k(True, 10, 5000, 60.0, 8), RegenLimit.COLD)
    self.assertEqual(k(True, -20, 60, 60.0, 25), RegenLimit.NONE)
    self.assertEqual(k(False, -20, 60, 60.0, 0), RegenLimit.NONE)
    self.assertEqual(k(True, -5, 60), RegenLimit.COLD)             # no answer from the car: as before


class PowerListens(unittest.TestCase):
  def go(self, hear_after_warm=True, hear_moving=True, busy=False):
    c, t, opened, kinds, last = CarListen(0.0), 0.0, 0.0, [], None
    for i in range(20 * 60 * 40):
      t += 0.05
      mi = t / 60 * 0.8
      if c.kind and (c.kind == "start" or (hear_moving and (c.kind == "warm" or hear_after_warm))):
        c.heard_battery(380, -20, False)
        if i % 20 == 0:
          c.heard_tires([38.0] * 4)
      on, _ = c.update(t, mi, False, False, busy and t > 400)
      opened += 0.05 * on
      if c.kind != last:
        last = c.kind
        kinds += [last] if last else []
    return kinds, opened

  def test_light_and_regular(self):
    kinds, opened = self.go()
    self.assertGreater(kinds.count("power"), 65)                  # about every 30 s for 40 minutes
    self.assertLess(opened, 130)                                  # 5% of the time

  def test_stops_when_the_port_goes_quiet(self):
    self.assertEqual(self.go(hear_moving=False)[0].count("power"), 2)

  def test_not_while_openpilot_has_speed(self):
    self.assertLess(self.go(busy=True)[0].count("power"), 14)


class Climate(unittest.TestCase):
  def listen(self, g, t, motor_kw, battery_kw, outside_c, n=30):
    for _ in range(n):
      t += 0.05
      g.heard(t, 391.5, -battery_kw * 1000 / 391.5)
      g.update(t, 0.05, 16.0, motor_kw)
      out = g.step_climate(t, outside_c)
    return t, out

  def listens(self, g, t, motor_kw, battery_kw, outside_c, times=3):
    for _ in range(times):                                        # one about every 30 s
      t, out = self.listen(g, t + 30, motor_kw, battery_kw, outside_c, n=40)
    return t, out

  def test_dec_28_heater_run(self):                               # 10:09:45 PM, 35 mph: 6.0 kW at the wheels, 15.6 from the battery
    g = cg.ChargeGauge(START, {})
    t, (mode, _) = self.listens(g, 0, 6.0 / 0.88, 15.6, -4, 2)
    self.assertEqual(mode, cg.NONE)                               # two aren't enough
    t, (mode, level) = self.listens(g, t, 6.0 / 0.88, 15.6, -4, 1)
    self.assertEqual(mode, cg.HEAT)
    self.assertGreater(level, 0.9)
    t, (mode, _) = self.listens(g, t, 6.8, 7.4, -4, 1)            # heater off again
    self.assertEqual(mode, cg.HEAT)
    t, (mode, level) = self.listens(g, t, 6.8, 7.4, -4, 1)
    self.assertEqual((mode, level), (cg.NONE, 0.0))
    self.assertAlmostEqual(g.aux_kw, 0.6, delta=0.05)

  def test_dec_29_one_bad_reading(self):                          # 10:29 AM: "Heater on" for half a minute with the heater off
    g = cg.ChargeGauge(START, {})
    t, _ = self.listens(g, 0, 10, 10.6, -4)
    t, (mode, _) = self.listens(g, t, 10, 18, -4, 1)
    self.assertEqual(mode, cg.NONE)
    t, (mode, _) = self.listens(g, t, 10, 10.6, -4, 1)
    t, (mode, _) = self.listens(g, t, 10, 18, -4, 2)
    self.assertEqual(mode, cg.NONE)

  def test_changing_power_is_not_a_reading(self):
    g, t = cg.ChargeGauge(START, {}), 0.0
    for k in range(20):                                           # every listen lands on a push of the pedal
      t += 30
      for i in range(40):
        t += 0.05
        g.heard(t, 391.5, -(5 + i * 0.4 + 6) * 1000 / 391.5)      # the battery's number runs ahead of the motor's
        g.update(t, 0.05, 16.0, 5 + i * 0.4)
        self.assertEqual(g.step_climate(t, -4)[0], cg.NONE)
    self.assertEqual(g.reads, [])
    self.assertEqual(g.aux_kw, cg.AUX_KW)

  def test_hysteresis_and_low_heat(self):                         # comes on at 3 kW besides the motor, goes off under 2.5
    g = cg.ChargeGauge(START, {})
    t, (mode, _) = self.listens(g, 0, 6, 8.0, -4)
    self.assertEqual(mode, cg.NONE)                               # 2 kW: not enough to say
    t, (mode, _) = self.listens(g, t, 6, 8.9, -4)
    self.assertEqual(mode, cg.NONE)                               # 2.9: still not enough
    t, (mode, _) = self.listens(g, t, 6, 9.2, -4)
    self.assertEqual(mode, cg.HEAT)
    t, (mode, low) = self.listens(g, t, 6, 8.6, -4)
    self.assertEqual(mode, cg.HEAT)                               # 2.6: doesn't flicker around the line
    self.assertLess(low, 0.3)
    t, (mode, _) = self.listens(g, t, 6, 8.2, -4)
    self.assertEqual(mode, cg.NONE)                               # 2.2: off

  def test_dec_29_seat_heater_only(self):                         # 10:26-10:31 AM: about 2.2 kW besides the motor, cabin heat off
    g = cg.ChargeGauge(START, {})
    t, (mode, _) = self.listens(g, 0, 18.9, 21.1, 4.5, 5)
    self.assertEqual(mode, cg.NONE)

  def test_summer_and_in_between(self):
    for c, want in ((32, cg.AC), (18, cg.NONE), (None, cg.NONE), (5, cg.HEAT)):
      g = cg.ChargeGauge(START, {})
      self.assertEqual(self.listens(g, 0, 6, 9.5, c)[1][0], want)

  def test_hard_driving_says_nothing(self):
    g = cg.ChargeGauge(START, {})
    self.assertEqual(self.listens(g, 0, 60, 66, -4)[1][0], cg.NONE)

  def test_a_listen_that_never_ends(self):
    g = cg.ChargeGauge(START, {})
    self.assertEqual(self.listen(g, 0, 6, 15, -4, n=900)[1][0], cg.HEAT)

  def test_goes_away_when_it_can_no_longer_tell(self):
    g = cg.ChargeGauge(START, {})
    t, _ = self.listens(g, 0, 6, 15, -4)
    self.assertEqual(g.step_climate(t + 100, -4)[0], cg.HEAT)
    self.assertEqual(g.step_climate(t + 200, -4)[0], cg.NONE)
    t, (mode, _) = self.listens(g, t + 300, 6, 15, -4, 1)         # starts over after a long quiet
    self.assertEqual(mode, cg.NONE)
    self.assertEqual(cg.ChargeGauge({}, {}).step_climate(0, -4), (cg.NONE, 0.0))


if __name__ == "__main__":
  unittest.main()
