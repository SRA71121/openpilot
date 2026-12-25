#!/usr/bin/env python3
"""python3 selfdrive/frogpilot/functions/tests/test_rest_12v.py"""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import rest_12v as r12  # noqa: E402

H = 3600.0
WARN = 12.2


def run(test, t0, seconds, volts, started, temp=10.0, step=1.0):
  t, out = t0, []
  while t < t0 + seconds:
    r = test.update(t, volts(t - t0) if callable(volts) else volts, started, temp, WARN)
    if r:
      out.append(r)
    t += step
  return t, out


def curve(rest_v=12.60, decay_4h=0.06):
  """Surface charge falls off in the first ~30 min, then a slow linear decay."""
  def v(s):
    h = s / H
    surface = 0.35 * max(0.0, 1 - s / 1500.0)
    return rest_v + surface - decay_4h * max(0.0, h - 0.5) / 3.5
  return v


def test_run(test, t0=0.0, rest_v=12.60, decay_4h=0.06, temp=10.0, park_s=6 * H + 60, plug_at=None):
  t, _ = run(test, t0, 120, 13.1, True)
  v = curve(rest_v, decay_4h)
  if plug_at is not None:
    v0 = v
    v = lambda s: 14.2 if s >= plug_at else v0(s)  # noqa: E731
  _, out = run(test, t, park_s, v, False, temp, step=5.0)
  return out


def test_run_outside(test, t0, outside_c, rest_v=12.60, temp=10.0):
  """Like test_run, but the car reports an outside temperature while it's on (before shutoff)."""
  t = t0
  for _ in range(120):
    test.update(t, 13.1, True, temp, WARN, outside_c)
    t += 1
  _, out = run(test, t, 6 * H + 60, curve(rest_v), False, temp, step=5.0)
  return out


def watch_first():
  t = r12.RestTest()
  for i in range(3):
    t.arm(r12.MONTHLY)
    test_run(t, t0=i * 40 * 86400.0, temp=20.0)
  t.arm(r12.MONTHLY)
  test_run(t, t0=130 * 86400.0, rest_v=12.35, temp=0.0)
  assert t.confirm_needed
  return t


class TestRest(unittest.TestCase):
  def test_usb_power_indoors_is_ignored(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    run(t, 0, 600, 5.1, False)                         # comma on a phone charger: ~5 V, no car
    self.assertEqual(t.state, r12.ARMED)
    self.assertEqual(t.results, [])

  def test_idle_does_nothing(self):
    t = r12.RestTest()
    self.assertEqual(test_run(t), [])
    self.assertFalse(t.hold_wanted(100.0))

  def test_points_and_hold(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    tt, _ = run(t, 0, 120, 13.1, True)
    run(t, tt, 10, 12.9, False)
    self.assertEqual(t.state, r12.RUNNING)
    self.assertAlmostEqual(t.on_v, 13.1, places=2)
    self.assertTrue(t.hold_wanted(tt + 3 * H))
    out = test_run(r12.RestTest()) or None
    self.assertIsNone(out)
    t2 = r12.RestTest()
    t2.arm(r12.MONTHLY)
    res = test_run(t2)[-1]
    self.assertEqual(set(res["points"]), {"1m", "15m", "30m", "2h", "4h", "6h"})
    self.assertAlmostEqual(res["points"]["4h"], 12.54, delta=0.01)
    self.assertGreater(res["points"]["30m"], res["points"]["6h"])
    self.assertEqual(res["verdict"], r12.BASELINE)
    self.assertFalse(t2.hold_wanted(7 * H))      # comma may shut off once the test is done

  def test_arm_after_parking_starts_from_shutoff(self):
    t = r12.RestTest()
    tt, _ = run(t, 0, 120, 13.1, True)               # drive in, no test armed
    tt, _ = run(t, tt, 10 * 60, curve(), False, step=5.0)   # parked 10 min, walking toward the door
    t.arm(r12.MONTHLY)
    self.assertEqual(t.state, r12.RUNNING)
    self.assertAlmostEqual(t.park_t, 120, delta=2)    # counts from the shutoff, not from the tap
    self.assertAlmostEqual(t.on_v, 13.1, places=2)
    _, out = run(t, tt, 6 * H, lambda s: curve()(s + 600), False, step=5.0)
    self.assertEqual(out[-1]["verdict"], r12.BASELINE)
    self.assertEqual(set(out[-1]["points"]), {"1m", "15m", "30m", "2h", "4h", "6h"})

  def test_test_frequency_all_year(self):
    D = 86400.0
    t = r12.RestTest()
    for i in range(3):
      t.arm(r12.MONTHLY)
      test_run(t, t0=i * 40 * D, temp=0.0)
    self.assertEqual(t.test_gap_s(WARN), r12.MONTH_S)                          # all normal
    self.assertEqual(t.test_gap_s(WARN, lowest_park_v=12.10), r12.TWICE_MONTH_S)  # a low parked reading
    self.assertEqual(t.test_gap_s(WARN, lowest_park_v=11.85), r12.WEEK_S)       # starting the car at risk
    self.assertTrue(t.monthly_due(80 * D + 8 * D, WARN, lowest_park_v=11.85))
    self.assertFalse(t.monthly_due(80 * D + 8 * D, WARN, lowest_park_v=12.50))
    t.arm(r12.MONTHLY)
    test_run(t, t0=120 * D, rest_v=12.15, temp=-10.0)                          # cold and low: watch, 2 weeks
    self.assertEqual(t.test_gap_s(WARN), r12.TWICE_MONTH_S)
    t.confirm_needed = False
    for i in range(2):                                                          # two normal -> monthly again
      t.arm(r12.MONTHLY)
      test_run(t, t0=(140 + 15 * i) * D, temp=0.0)
    self.assertEqual(t.test_gap_s(WARN), r12.MONTH_S)

  def test_still_low_on_the_next_test_goes_weekly(self):
    D = 86400.0
    t = r12.RestTest()
    for i in range(3):
      t.arm(r12.MONTHLY)
      test_run(t, t0=i * 40 * D, temp=20.0)
    t.arm(r12.MONTHLY)
    test_run(t, t0=120 * D, rest_v=12.15, temp=-10.0)           # low -> every 2 weeks
    self.assertEqual(t.test_gap_s(WARN), r12.TWICE_MONTH_S)
    t.confirm_needed = False
    t.arm(r12.MONTHLY)
    test_run(t, t0=135 * D, rest_v=12.15, temp=-10.0)           # still low -> weekly
    self.assertEqual(t.test_gap_s(WARN), r12.WEEK_S)

  def test_low_on_a_warm_day_goes_straight_to_load_test(self):
    t = r12.RestTest()
    for i in range(3):
      t.arm(r12.MONTHLY)
      test_run(t, t0=i * 40 * 86400.0, temp=0.0)
    t.arm(r12.MONTHLY)
    res = test_run(t, t0=130 * 86400.0, rest_v=12.35, temp=30.0)[-1]           # summer
    self.assertEqual(res["verdict"], r12.LOAD_TEST)
    self.assertIn("doesn't explain it", res["note"])

  def test_load_test_text_mentions_charging_a_new_battery(self):
    self.assertIn("charge it fully", r12.VERDICT_MEANING[r12.LOAD_TEST])

  def test_result_keeps_start_time_and_mileage(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    tt, _ = run(t, 0, 120, 13.1, True)
    run(t, tt, 5, 12.9, False)
    t.odo_mi = 61234.4                                   # the daemon stamps this when the test starts
    with tempfile.TemporaryDirectory() as d:          # survives a save/load
      p = os.path.join(d, "x.json")
      t.save(p)
      t2 = r12.RestTest.load(p)
    self.assertAlmostEqual(t2.odo_mi, 61234.4)
    _, out = run(t, tt + 5, 6 * H, curve(), False, step=5.0)
    self.assertEqual(out[-1]["odo_mi"], 61234)
    self.assertAlmostEqual(out[-1]["start_t"], 120, delta=2)
    self.assertIsNone(t.odo_mi)                          # cleared for the next test

  def test_arm_long_after_parking_waits_for_next_shutoff(self):
    t = r12.RestTest()
    tt, _ = run(t, 0, 120, 13.1, True)
    tt, _ = run(t, tt, 45 * 60, curve(), False, step=5.0)
    t.arm(r12.MONTHLY)
    self.assertEqual(t.state, r12.ARMED)

  def test_arm_after_comma_boot_while_parked_waits(self):
    t = r12.RestTest()
    run(t, 0, 30, 12.6, False)                        # comma woke parked; no shutoff seen
    t.arm(r12.MONTHLY)
    self.assertEqual(t.state, r12.ARMED)

  def test_baseline_then_healthy_then_watch(self):
    t = r12.RestTest()
    for i in range(3):
      t.arm(r12.MONTHLY)
      self.assertEqual(test_run(t, t0=i * 40 * 86400.0)[-1]["verdict"], r12.BASELINE)
    t.arm(r12.MONTHLY)
    self.assertEqual(test_run(t, t0=130 * 86400.0)[-1]["verdict"], r12.HEALTHY)
    t.arm(r12.MONTHLY)
    self.assertEqual(test_run(t, t0=170 * 86400.0, decay_4h=0.20, temp=0.0)[-1]["verdict"], r12.WATCH)   # colder, decays faster
    self.assertTrue(t.confirm_needed)
    self.assertFalse(t.monthly_due(400 * 86400.0))

  def test_lower_resting_voltage_is_watch(self):
    t = r12.RestTest()
    for i in range(3):
      t.arm(r12.MONTHLY)
      test_run(t, t0=i * 40 * 86400.0)
    t.arm(r12.MONTHLY)
    self.assertEqual(test_run(t, t0=130 * 86400.0, rest_v=12.38, temp=0.0)[-1]["verdict"], r12.WATCH)

  def test_warm_confirm(self):
    for warm_v, expect in ((12.60, r12.COLD_NOT_WEAK), (12.35, r12.LOAD_TEST)):
      t = r12.RestTest()
      for i in range(3):
        t.arm(r12.MONTHLY)
        test_run(t, t0=i * 40 * 86400.0)
      t.arm(r12.MONTHLY)
      test_run(t, t0=130 * 86400.0, rest_v=12.35, temp=0.0)
      t.arm(r12.WARM)
      self.assertEqual(test_run(t, t0=140 * 86400.0, rest_v=warm_v, temp=20.0)[-1]["verdict"], expect)
      self.assertFalse(t.confirm_needed)

  def test_cold_to_cold_goes_straight_to_load_test(self):
    t = r12.RestTest()
    for i in range(3):
      t.arm(r12.MONTHLY)
      test_run(t, t0=i * 40 * 86400.0, temp=0.0)      # healthy at about -8 C
    t.arm(r12.MONTHLY)
    res = test_run(t, t0=130 * 86400.0, rest_v=12.35, temp=1.0)[-1]
    self.assertEqual(res["verdict"], r12.LOAD_TEST)
    self.assertIn("same temperature", res["note"].replace("about this temperature", "same temperature"))
    self.assertFalse(t.confirm_needed)

  def test_colder_than_before_is_watch_then_load_test_after_a_week(self):
    t = r12.RestTest()
    for i in range(3):
      t.arm(r12.MONTHLY)
      test_run(t, t0=i * 40 * 86400.0, temp=20.0)     # healthy in mild weather
    t.arm(r12.MONTHLY)
    t0 = 130 * 86400.0
    self.assertEqual(test_run(t, t0=t0, rest_v=12.35, temp=0.0)[-1]["verdict"], r12.WATCH)
    self.assertIsNone(t.check_watch_wait(t0 + 6 * 86400.0))
    res = t.check_watch_wait(t0 + 8 * 86400.0)
    self.assertEqual(res["verdict"], r12.LOAD_TEST)
    self.assertFalse(t.confirm_needed)
    self.assertEqual(r12.status_line(t), "Last: Get it load tested")
    self.assertIn("12V Load Test Notes", r12.meaning_line(t))
    self.assertIsNotNone(t.normal())                   # rows without readings don't break the baseline

  def test_warm_test_too_cold(self):
    t = r12.RestTest()
    t.confirm_needed = True
    t.arm(r12.WARM)
    res = test_run(t, temp=2.0)[-1]       # comma 2 C - 8 C self-heat = -6 C outside
    self.assertEqual(res["verdict"], r12.THROWN_OUT)
    self.assertTrue(t.confirm_needed)

  def test_under_low_warning_is_watch_while_learning(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    self.assertEqual(test_run(t, rest_v=12.15, temp=0.0)[-1]["verdict"], r12.WATCH)       # cold: could be the cold
    t.confirm_needed = False
    t.arm(r12.MONTHLY)
    self.assertEqual(test_run(t, t0=40 * 86400.0, rest_v=12.15, temp=25.0)[-1]["verdict"], r12.LOAD_TEST)  # warm

  def test_plugged_in_thrown_out(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    res = test_run(t, plug_at=2.5 * H)[-1]
    self.assertEqual(res["verdict"], r12.THROWN_OUT)
    self.assertIn("plugged in", res["note"])
    self.assertAlmostEqual(res["t"], 120 + 3.5 * H, delta=60)
    self.assertFalse(t.hold_wanted(4 * H))

  def test_car_tops_off_on_its_own_is_watch(self):
    for mode, expect in ((r12.MONTHLY, r12.WATCH), (r12.WARM, r12.LOAD_TEST)):
      t = r12.RestTest()
      t.arm(mode)
      tt, _ = run(t, 0, 120, 13.1, True)
      base = curve()
      v = lambda s: 13.55 if 2 * H <= s < 2 * H + 20 * 60 else (base(s) + (0.2 if s >= 2 * H + 20 * 60 else 0))  # noqa: E731
      _, out = run(t, tt, 6 * H + 60, v, False, temp=25.0, step=5.0)
      self.assertEqual(out[-1]["verdict"], expect)
      self.assertIn("on its own", out[-1]["note"])
      self.assertIn("about 20 minutes", out[-1]["note"])
      self.assertTrue(r12.status_line(t).startswith("Last: "))
      self.assertNotIn("2h", out[-1]["points"])          # taken as the charging started: dropped
      self.assertIn("on its own", r12.meaning_line(t))
      if mode == r12.MONTHLY:
        self.assertTrue(t.confirm_needed)

  def test_small_slow_topoff_detected_by_rise(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    tt, _ = run(t, 0, 120, 13.1, True)
    base = curve()
    v = lambda s: 12.95 if 3 * H <= s < 3 * H + 15 * 60 else base(s)  # noqa: E731
    _, out = run(t, tt, 6 * H + 60, v, False, step=5.0)
    self.assertEqual(out[-1]["verdict"], r12.WATCH)

  def test_dips_and_loads_do_not_look_like_charging(self):
    # Dec 21-22: tests ended between 30 min and 2 h. One low reading set the floor, and coming back from it "was charging"
    base = curve()
    def dips(s):
      return base(s) - (0.2 if s % 1800 < 3 else 0.0)            # a 3 s wake-up every half hour
    def loads(s):
      return base(s) - (0.35 if 2400 <= s < 3300 or 9000 <= s < 9600 else 0.0)   # 10-15 min of something drawing power
    def noisy(s):
      return base(s) + (0.06 if int(s) % 7 < 3 else -0.06)
    def load_at_settle(s):
      return base(s) - (0.1 if 1100 <= s < 1300 else 0.0)
    for v in (dips, loads, noisy, load_at_settle):
      t = r12.RestTest()
      t.arm(r12.MONTHLY)
      tt, _ = run(t, 0, 120, 13.1, True)
      _, out = run(t, tt, 6 * H + 60, v, False)
      self.assertEqual(out[-1]["verdict"], r12.BASELINE, v.__name__)
      self.assertIn("6h", out[-1]["points"])

  def test_charging_note_says_what_it_saw(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    tt, _ = run(t, 0, 120, 13.1, True)
    base = curve()
    _, out = run(t, tt, 6 * H + 60, lambda s: 13.6 if 40 * 60 <= s < 80 * 60 else base(s), False)
    self.assertEqual(out[-1]["verdict"], r12.WATCH)
    self.assertIn("to 13.60 V, starting 40 minutes after shutoff", out[-1]["note"])

  def test_lithium_top_off_still_found(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    tt, _ = run(t, 0, 120, 13.6, True)
    _, out = run(t, tt, 6 * H + 60, lambda s: 14.0 if H <= s < 1.5 * H else 13.3, False)
    self.assertEqual(out[-1]["verdict"], r12.WATCH)
    self.assertIn("about 30 minutes", out[-1]["note"])

  def test_dc_dc_winding_down_is_not_charging(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    tt, _ = run(t, 0, 120, 13.1, True)
    # GM pre-sleep: the car keeps charging the 12V for 10+ minutes after shutoff
    _, out = run(t, tt, 6 * H + 60, lambda s: 13.9 if s < 12 * 60 else curve()(s), False, step=5.0)
    self.assertEqual(out[-1]["verdict"], r12.BASELINE)
    self.assertGreater(out[-1]["points"]["1m"], 13.5)      # the curve keeps the pre-sleep high point
    self.assertLess(out[-1]["points"]["15m"], 13.2)

  def test_started_before_4h_thrown_out_after_4h_graded(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    test_run(t, park_s=3 * H)
    _, out = run(t, 4 * H, 10, 13.0, True)
    self.assertEqual(out[-1]["verdict"], r12.THROWN_OUT)
    t.arm(r12.MONTHLY)
    test_run(t, t0=10 * 86400.0, park_s=5 * H)
    _, out = run(t, 10 * 86400.0 + 6 * H, 10, 13.0, True)
    self.assertEqual(out[-1]["verdict"], r12.BASELINE)
    self.assertNotIn("6h", out[-1]["points"])

  def test_comma_shut_off_early(self):
    t = r12.RestTest()
    t.arm(r12.MONTHLY)
    test_run(t, park_s=2.5 * H)
    with tempfile.TemporaryDirectory() as d:
      p = os.path.join(d, "x.json")
      t.save(p)
      u = r12.RestTest.load(p)
    res = u.resume_after_restart(12 * H, WARN)
    self.assertEqual(res["verdict"], r12.THROWN_OUT)
    self.assertIn("2.0 hours", res["note"])

  def test_new_battery_starts_fresh(self):
    t = r12.RestTest()
    for i in range(3):
      t.arm(r12.MONTHLY)
      test_run(t, t0=i * 40 * 86400.0)
    t.installed_t = 150 * 86400.0
    t.arm(r12.MONTHLY)
    t.set_type(155 * 86400.0, r12.bt.LITHIUM, WARN)
    self.assertEqual(test_run(t, t0=160 * 86400.0, rest_v=13.30)[-1]["verdict"], r12.BASELINE)

  def test_monthly_due_and_status(self):
    t = r12.RestTest()
    self.assertTrue(t.monthly_due(0.0))
    self.assertEqual(r12.status_line(t), "No tests yet")
    t.arm(r12.MONTHLY)
    self.assertIn("Don't charge the car", r12.status_line(t))
    test_run(t, temp=0.0)
    self.assertFalse(t.monthly_due(10 * 86400.0))
    self.assertTrue(t.monthly_due(40 * 86400.0))
    self.assertIn("Learning normal", r12.status_line(t))
    self.assertIn("18 F", r12.status_line(t))
    self.assertIn("No grade yet", r12.meaning_line(t))
    t.arm(r12.MONTHLY)
    self.assertEqual(r12.meaning_line(t), "")
    for v in r12.VALID:
      self.assertIn(v, r12.VERDICT_MEANING)
      self.assertIn(v, r12.VERDICT_COLOR)
    self.assertNotIn("#FF0000", r12.VERDICT_COLOR.values())   # no red
    self.assertEqual(r12.verdict_color(t), r12.VERDICT_COLOR[r12.BASELINE])


  def test_recharge_due_after_a_test(self):
    t = r12.RestTest()
    self.assertFalse(r12.recharge_due(t, 1000.0))
    t.results = [{"t": 1000.0, "mode": "monthly", "verdict": r12.HEALTHY, "points": {"4h": 12.5}}]
    self.assertTrue(r12.recharge_due(t, 1000.0 + 3600))
    self.assertFalse(r12.recharge_due(t, 1000.0 + 3 * 86400))   # gone after 2 days
    t.results.append({"t": 2000.0, "mode": "watch_wait", "verdict": r12.LOAD_TEST, "points": {}})
    self.assertTrue(r12.recharge_due(t, 2000.0))   # the watch-wait record isn't a test
    t.results.append({"t": 3000.0, "mode": "monthly", "verdict": r12.THROWN_OUT, "points": {}})
    self.assertFalse(r12.recharge_due(t, 3000.0))   # canceled test: nothing to recharge after


  def test_auto_warm_check_after_watch(self):
    t = watch_first()
    t.arm(r12.MONTHLY)                                     # no choosing: the outside temperature decides
    res = test_run_outside(t, 134 * 86400.0, outside_c=5.0, rest_v=12.60, temp=-5.0)[-1]
    self.assertEqual(res["mode"], r12.WARM)
    self.assertEqual(res["kind"], "warm")
    self.assertEqual(res["verdict"], r12.COLD_NOT_WEAK)
    self.assertFalse(t.confirm_needed)

  def test_auto_cold_test_below_freezing(self):
    t = watch_first()
    t.arm(r12.MONTHLY)
    res = test_run_outside(t, 134 * 86400.0, outside_c=-6.0, rest_v=12.60, temp=10.0)[-1]
    self.assertEqual(res["mode"], r12.MONTHLY)
    self.assertEqual(res["kind"], "cold")
    self.assertIn("cold test", r12.status_line(t))

  def test_outside_temp_beats_comma_temp_for_grading(self):
    t = r12.RestTest()
    for i in range(3):
      t.arm(r12.MONTHLY)
      test_run(t, t0=i * 40 * 86400.0, temp=20.0)
    t.arm(r12.MONTHLY)
    res = test_run_outside(t, 130 * 86400.0, outside_c=8.0, rest_v=12.35, temp=-10.0)[-1]   # comma cold, outside 46 F
    self.assertEqual(res["verdict"], r12.LOAD_TEST)       # low at 32 F or warmer: cold doesn't explain it

  def test_warm_recheck_reminder(self):
    t = watch_first()
    self.assertFalse(t.warm_recheck_due())
    t.update(200 * 86400.0, 13.1, True, 10.0, WARN, -3.0)
    self.assertFalse(t.warm_recheck_due())                 # below freezing
    t.update(200 * 86400.0 + 1, 13.1, True, 10.0, WARN, 2.0)
    self.assertTrue(t.warm_recheck_due())


class TestBatteryType(unittest.TestCase):
  bt = r12.bt

  def setup(self, kind):
    t = r12.RestTest()
    t.set_type(0.0, kind, WARN)
    return t

  def one(self, t, t0, rest_v, warn, decay=0.02):
    t.arm(r12.MONTHLY)
    tt, _ = run(t, t0, 120, 14.0, True)
    out, v, x = [], curve(rest_v, decay), tt
    while x < tt + 6 * H + 60:
      r = t.update(x, v(x - tt), False, 20.0, warn)
      if r:
        out.append(r)
      x += 5
    return out[-1]

  def test_numbers_follow_the_switch(self):
    t = r12.RestTest()
    self.assertIsNone(t.set_type(0.0, self.bt.LEAD, 12.2))            # update installed: lead-acid, nothing changes
    self.assertEqual(t.set_type(1000.0, self.bt.LITHIUM, 12.2), 13.0)
    self.assertEqual(t.type_t, 1000.0)
    self.assertIsNone(t.set_type(1001.0, self.bt.LITHIUM, 13.0))
    self.assertEqual(t.set_type(9000.0, self.bt.LEAD, 13.0), 12.2)

  def test_update_keeps_old_results_and_a_custom_warning(self):
    t = r12.RestTest({"results": [{"t": 5.0, "verdict": r12.HEALTHY, "points": {"30m": 12.6, "4h": 12.55}}]})
    self.assertIsNone(t.set_type(1000.0, self.bt.LEAD, 12.4))
    self.assertEqual(len(t._valid()), 1)

  def test_slip_of_the_finger_puts_everything_back(self):
    t = watch_first()
    t.kind = self.bt.LEAD
    n, base = len(t._valid()), t.normal()
    self.assertEqual(t.set_type(200 * 86400.0, self.bt.LITHIUM, 12.3), 13.0)
    self.assertEqual(t._valid(), [])
    self.assertFalse(t.confirm_needed)
    self.assertEqual(t.set_type(200 * 86400.0 + 30, self.bt.LEAD, 13.0), 12.3)
    self.assertEqual((len(t._valid()), t.normal(), t.confirm_needed), (n, base, True))

  def test_change_cancels_a_running_test(self):
    t = self.setup(self.bt.LEAD)
    t.arm(r12.MONTHLY)
    tt, _ = run(t, 0, 120, 14.0, True)
    run(t, tt, 600, 12.6, False)
    self.assertEqual(t.state, r12.RUNNING)
    t.set_type(tt + 600, self.bt.LITHIUM, 12.2)
    self.assertEqual(t.state, r12.IDLE)

  def test_each_type_is_graded_by_its_own_numbers(self):
    self.assertEqual(self.one(self.setup(self.bt.LEAD), 0, 12.6, 12.2)["verdict"], r12.BASELINE)
    self.assertEqual(self.one(self.setup(self.bt.LEAD), 0, 12.1, 12.2)["verdict"], r12.LOAD_TEST)
    self.assertEqual(self.one(self.setup(self.bt.LITHIUM), 0, 13.3, 13.0)["verdict"], r12.BASELINE)

  def test_wrong_type_asks_instead_of_grading(self):
    for kind, rest_v, warn in ((self.bt.LITHIUM, 12.6, 13.0), (self.bt.LEAD, 13.3, 12.2)):
      t = self.setup(kind)
      r = self.one(t, 0, rest_v, warn)
      self.assertEqual(r["verdict"], r12.CHECK_TYPE)
      self.assertIn("Battery Type is set to", r["note"])
      self.assertFalse(t.confirm_needed)
      self.assertEqual(t._valid(), [])                             # not counted, and the test stays due
      self.assertIn("Check Battery Type", r12.status_line(t))
      self.assertIn("Battery Type", r12.meaning_line(t))

  def test_lithium_that_read_right_before_and_is_now_low_is_low(self):
    t = self.setup(self.bt.LITHIUM)
    self.one(t, 0, 13.3, 13.0)
    self.assertNotEqual(self.one(t, 40 * 86400.0, 12.7, 13.0)["verdict"], r12.CHECK_TYPE)
    self.assertEqual(t.test_gap_s(13.0), r12.WEEK_S)               # 12.7 is past the 12.8 urgent point

  def test_lead_acid_urgent_point_is_unchanged(self):
    t = self.setup(self.bt.LEAD)
    self.one(t, 0, 11.85, 12.2)
    self.assertEqual(t.test_gap_s(12.2), r12.WEEK_S)

  def test_survives_a_restart(self):
    t = self.setup(self.bt.LEAD)
    t.set_type(500.0, self.bt.LITHIUM, 12.2)
    u = r12.RestTest(t.to_dict())
    self.assertEqual((u.kind, u.type_t), (self.bt.LITHIUM, 500.0))
    self.assertIsNone(u.set_type(600.0, self.bt.LITHIUM, 13.0))

  def test_labels(self):
    for label, kind in (("Lead-acid (flooded)", 0), ("AGM", 0), ("LiFePO4", 1), ("Other", None), ("", None)):
      self.assertEqual(self.bt.from_label(label), kind)
    self.assertEqual([self.bt.parse(x) for x in (None, "", "0", "1", "7")], [0, 0, 0, 1, 0])


if __name__ == "__main__":
  unittest.main()
