#!/usr/bin/env python3
"""PYTHONPATH=. python3 selfdrive/frogpilot/functions/tests/test_trip_detail.py"""
import json, math, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import trip_detail as td  # noqa: E402
import smart_eco_trips as st  # noqa: E402

MPH = 2.23694
DEG_PER_M = 1 / 111320.0   # latitude


def roll(d, seconds, mph=50.0, kw=12.0, whole=None, lat=True, lon_=False, pressed=False, bar=0.0, paddle=False, a=0.0,
         temp=None, dark=False, wipers=False, heater=False):
  v = mph / MPH
  for _ in range(int(seconds / 0.05)):
    d.update(0.05, v, a, kw, kw * 0.95, whole, lat, lon_, pressed, bar, paddle, temp, dark, wipers, heater)


class TestGps(unittest.TestCase):
  def test_miles_from_gps_only(self):
    d = td.TripDetail()
    lat = 40.0
    for i in range(61):                   # 60 s at 25 m/s north
      d.gps(float(i), lat + i * 25.0 * DEG_PER_M, -105.0, 1500.0, 3.0, 4.0, 25.0)
    self.assertAlmostEqual(d.gps_m, 1500.0, delta=5.0)
    self.assertAlmostEqual(d.gps_s, 60.0, delta=0.01)

  def test_bad_fixes_and_gaps_are_skipped(self):
    d = td.TripDetail()
    d.gps(0.0, 40.0, -105.0, 1500.0, 3.0, 4.0, 25.0)
    d.gps(1.0, 40.001, -105.0, 1500.0, 50.0, 4.0, 25.0)     # poor accuracy: ignored
    d.gps(20.0, 40.01, -105.0, 1500.0, 3.0, 4.0, 25.0)      # 20 s gap: no straight line across it
    self.assertEqual(d.gps_m, 0.0)
    d.gps(21.0, 40.01, -105.0, 1500.0, 3.0, 4.0, 0.2)       # standing still: GPS wander doesn't count
    self.assertEqual(d.gps_m, 0.0)
    d.gps(22.0, 0.0, 0.0, 0.0, 3.0, 4.0, 25.0)              # no fix
    d.gps(23.0, 40.02, -105.0, 1500.0, 0.0, 1.0, 25.0, 0)   # the GPS itself says the fix isn't good
    self.assertEqual(d.gps_s, 1.0)

  def test_comma_3x_reports_no_accuracy(self):
    # Dec 30 logs: accuracy 0, flags 1, verticalAccuracy is VDOP about 1
    d = td.TripDetail()
    for i in range(11):
      d.gps(float(i), 40.0 + i * 20.0 * DEG_PER_M, -105.0, 1500.0, 0.0, 1.1, 20.0, 1)
    self.assertAlmostEqual(d.gps_m, 200.0, delta=2.0)
    self.assertEqual(d.alt_start, 1500.0)


class TestHills(unittest.TestCase):
  def _drive_heights(self, heights, step_m=25.0):
    d = td.TripDetail()
    for i, h in enumerate(heights):
      d.dist_m = i * step_m
      d.gps(float(i), 40.0 + i * step_m * DEG_PER_M, -105.0, h, 3.0, 4.0, 25.0)
    return d

  def test_jitter_is_not_a_hill(self):
    d = self._drive_heights([1500.0 + (1.2 if i % 2 else -1.2) for i in range(200)])
    self.assertEqual(d.climb_m, 0.0)
    self.assertEqual(d.drop_m, 0.0)

  def test_rolling_hills_add_up(self):
    # three 10 m hills: up 10, down 10, three times, ending where it started
    h = []
    for _ in range(3):
      h += [1500.0 + k for k in range(0, 10)] + [1510.0 - k for k in range(0, 10)]
    h.append(1500.0)
    d = self._drive_heights(h)
    s = d.summary()
    self.assertAlmostEqual(d.climb_m, 27.0, delta=4.0)
    self.assertAlmostEqual(d.drop_m, 27.0, delta=4.0)
    self.assertEqual(s["net_ft"], 0)

  def test_steepest_grade(self):
    # flat, then 2% for 1 km, then flat
    h = [1500.0] * 20 + [1500.0 + 0.02 * 25.0 * k for k in range(1, 41)]
    h += [h[-1]] * 20
    d = self._drive_heights(h)
    self.assertAlmostEqual(d.grade_up, 2.0, delta=0.2)
    self.assertIsNone(d.grade_down)

  def test_tilt_only_at_steady_speed(self):
    d = td.TripDetail()
    d.tilt(math.atan(0.03), 0.0, 20.0)
    d.tilt(math.atan(0.10), 1.5, 20.0)     # speeding up tips the car: ignored
    self.assertAlmostEqual(d.tilt_up, 3.0, places=1)


class TestEnergyAndRegen(unittest.TestCase):
  def test_motor_physics_and_whole(self):
    d = td.TripDetail()
    roll(d, 600, mph=50, kw=12.0, whole=13.5)
    s = d.summary()
    self.assertAlmostEqual(s["motor_kwh"], 2.0, delta=0.01)
    self.assertAlmostEqual(s["physics_kwh"], 1.9, delta=0.01)
    self.assertAlmostEqual(s["whole_kwh"], 2.25, delta=0.01)
    self.assertAlmostEqual(s["aux_kwh"], 0.25, delta=0.01)
    self.assertGreater(s["whole_kwh"], s["motor_kwh"])        # the whole car is always the bigger number
    self.assertLess(s["whole_mi_per_kwh"], s["motor_mi_per_kwh"])

  def test_whole_is_none_when_the_car_did_not_answer(self):
    d = td.TripDetail()
    roll(d, 300, whole=None)
    roll(d, 30, whole=14.0)
    self.assertIsNone(d.summary()["whole_kwh"])

  def test_slowdowns_regen_only_vs_pads(self):
    d = td.TripDetail()
    roll(d, 5)
    roll(d, 3, mph=40, kw=-20.0, a=-1.0)             # regen only
    roll(d, 3, mph=40, kw=5.0)
    roll(d, 3, mph=40, kw=-30.0, a=-2.0, bar=8.0)    # pads joined in
    roll(d, 3, mph=40, kw=5.0)
    roll(d, 0.5, mph=40, kw=-10.0, a=-1.0)           # too short to count
    roll(d, 3, mph=40, kw=5.0)
    d.finish()
    s = d.summary()
    self.assertEqual(s["slowdowns"], 2)
    self.assertEqual(s["slowdowns_regen_only"], 1)
    self.assertEqual(s["pad_presses"], 1)
    self.assertGreater(s["regen_kwh"], 0.0)
    self.assertEqual(s["peak_regen_kw"], -30.0)

  def test_paddle_pulls(self):
    d = td.TripDetail()
    for _ in range(3):
      roll(d, 1, paddle=True)
      roll(d, 1, paddle=False)
    self.assertEqual(d.paddle_pulls, 3)


class TestWhoDroveAndSteering(unittest.TestCase):
  def test_miles_by_mode(self):
    d = td.TripDetail()
    roll(d, 72, mph=50, lat=False)                 # 1 mile you
    roll(d, 144, mph=50, lat=True)                 # 2 miles steering only
    roll(d, 72, mph=50, lat=True, lon_=True)       # 1 mile full
    s = d.summary()
    self.assertAlmostEqual(s["miles_you"], 1.0, delta=0.01)
    self.assertAlmostEqual(s["miles_steering"], 2.0, delta=0.01)
    self.assertAlmostEqual(s["miles_full"], 1.0, delta=0.01)

  def test_corrections_only_while_steering_above_45(self):
    d = td.TripDetail()
    roll(d, 1, mph=50, pressed=True)
    roll(d, 1, mph=50, pressed=False)
    roll(d, 1, mph=30, pressed=True)               # too slow
    roll(d, 1, mph=30, pressed=False)
    roll(d, 1, mph=50, lat=False, pressed=True)    # you were already driving
    self.assertEqual(d.corrections, 1)

  def test_lane_offset(self):
    d = td.TripDetail()
    v = 50 / MPH
    d.lane(0.05, 0.99, 0.98, True, v)
    d.lane(-0.15, 0.99, 0.98, True, v)
    d.lane(1.0, 0.2, 0.1, True, v)                 # lines not seen: not counted
    d.lane(0.9, 0.99, 0.99, False, v)              # comma not steering: not counted
    s = d.summary()
    self.assertAlmostEqual(s["lane_avg_in"], 0.10 * 39.37, delta=0.1)
    self.assertAlmostEqual(s["lane_max_in"], 0.15 * 39.37, delta=0.1)


class TestTrackAndConditions(unittest.TestCase):
  def test_track_points_every_tenth_mile(self):
    d = td.TripDetail()
    roll(d, 360, mph=50, kw=10.0)                  # 5 miles
    d.finish()
    self.assertAlmostEqual(len(d.track), 50, delta=1)
    mi, mph, kw, ft, mode = d.track[10]
    self.assertAlmostEqual(mph, 50.0, delta=0.2)
    self.assertAlmostEqual(kw, 10.0, delta=0.1)
    self.assertEqual(mode, td.STEER)

  def test_track_stays_small_on_long_drives(self):
    d = td.TripDetail()
    d._step_mi = 0.001
    roll(d, 600, mph=60)
    self.assertLessEqual(len(d.track), td.TRACK_MAX)

  def test_conditions(self):
    d = td.TripDetail()
    roll(d, 60, temp=-2.0, heater=True)
    roll(d, 60, temp=1.0, wipers=True)
    roll(d, 60, temp=0.5, dark=True, wipers=True)  # at night the wiper bit is always on: not rain
    s = d.summary()
    self.assertEqual((s["temp_min_c"], s["temp_max_c"]), (-2.0, 1.0))
    self.assertAlmostEqual(s["heater_min"], 1.0, delta=0.01)
    self.assertAlmostEqual(s["wiper_min"], 1.0, delta=0.01)
    self.assertAlmostEqual(s["dark_min"], 1.0, delta=0.01)


class TestSaving(unittest.TestCase):
  def setUp(self):
    self.dir = tempfile.mkdtemp()

  def test_round_trip_through_the_trip_file(self):
    t = st.TripLog(1000.0)
    for _ in range(2000):
      t.update(0.05, 22.0, 0.0, 12.0, 15.0, None, (40.0, -105.0))
      t.detail.update(0.05, 22.0, 0.0, 12.0, 11.0, 13.0, True, False, False, 0.0, False)
    t.detail.tires_start = [36.0, 36.5, 36.0, 36.0]
    t.detail.tires_end = [38.0, 38.5, 38.0, 38.0]
    t.finish()
    back = st.TripLog.from_dict(json.loads(json.dumps(t.to_dict())))
    self.assertEqual(back.detail.summary(), t.detail.summary())
    self.assertEqual(back.detail.track, t.detail.track)
    self.assertEqual(back.summary()["detail"]["tires_end"], [38.0, 38.5, 38.0, 38.0])

  def test_old_trip_files_still_load(self):
    t = st.TripLog.from_dict({"start_epoch": 5.0, "dist_m": 100.0})
    s = t.summary()["detail"]
    self.assertIsNone(s["gps_miles"])
    self.assertIsNone(s["whole_kwh"])

  def _last_trip(self, odo_end=1000.0, soc_end=70.0):
    t = st.TripLog(1000.0)
    t.update(1.0, 20.0, 0.0, 10.0, 12.0, None, (40.0, -105.0))
    t.odo_end, t.soc_end = odo_end, soc_end
    st._write_json(os.path.join(self.dir, "trips", "1000.json"), t.to_dict())

  def _soc_end_car(self):
    return st._read_json(os.path.join(self.dir, "trips", "1000.json"), {})["detail"]["soc_end_car"]

  def test_next_start_gives_the_real_ending_charge(self):
    self._last_trip()
    self.assertTrue(st.note_next_start(69.0, 1000.1, self.dir))
    self.assertEqual(self._soc_end_car(), 69.0)
    self.assertFalse(st.note_next_start(68.0, 1000.1, self.dir))   # only once

  def test_charged_or_moved_in_between_is_ignored(self):
    self._last_trip()
    self.assertFalse(st.note_next_start(95.0, 1000.0, self.dir))   # plugged in overnight
    self.assertFalse(st.note_next_start(69.0, 1012.0, self.dir))   # driven without the comma
    self.assertIsNone(self._soc_end_car())


if __name__ == "__main__":
  unittest.main()
