#!/usr/bin/env python3
"""Unit tests for Smart Eco Cruise core logic. Runs without the openpilot build:
  python3 selfdrive/frogpilot/functions/tests/test_smart_eco.py
"""
import json
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from smart_eco import (MPH_TO_MS, DEFAULT_PROFILES, EcoInputs, MeasuredPower, PowerModel, RegenLimit,  # noqa: E402
                       ProfileSelector, SmartEcoMonitor, parse_config)

BOLT_MASS = 1669.0


def mph(x):
  return x * MPH_TO_MS


class TestConfig(unittest.TestCase):
  def test_defaults(self):
    cfg = parse_config()
    self.assertEqual([p.name for p in cfg.profiles], ["Residential", "Local", "County", "Highway", "High-speed"])
    self.assertEqual(cfg.profiles[3].min_kw, 18.0)
    self.assertEqual(cfg.profiles[3].target_kw, 25.0)

  def test_bad_json_falls_back(self):
    for raw in [b"not json", b"[]", b'{"profiles": "x"}', b'{"profiles": []}', None, b""]:
      cfg = parse_config(raw, raw)
      self.assertEqual(len(cfg.profiles), len(DEFAULT_PROFILES["profiles"]))

  def test_custom_profiles_sorted_and_zeroed(self):
    raw = json.dumps({"profiles": [{"name": "B", "min_mph": 30, "max_kw": 15},
                                   {"name": "A", "min_mph": 5, "max_kw": 7}]})
    cfg = parse_config(raw)
    self.assertEqual([p.name for p in cfg.profiles], ["A", "B"])
    self.assertEqual(cfg.profiles[0].min_ms, 0.0)
    self.assertEqual(cfg.profiles[0].min_kw, 7)  # min defaults to max when omitted


class TestHysteresis(unittest.TestCase):
  def setUp(self):
    cfg = parse_config()
    self.sel = ProfileSelector(cfg.profiles, cfg.hysteresis_ms)  # 2 mph

  def test_initial_band(self):
    self.assertEqual(self.sel.update(mph(45)), 2)

  def test_no_chatter_at_threshold(self):
    self.sel.update(mph(35))
    seq = [self.sel.update(mph(v)) for v in (39.5, 40.5, 41.0, 39.0, 40.9, 38.5)]
    self.assertTrue(all(i == 1 for i in seq), seq)

  def test_switch_up_and_down(self):
    self.sel.update(mph(35))
    self.assertEqual(self.sel.update(mph(42.1)), 2)
    self.assertEqual(self.sel.update(mph(38.5)), 2)  # inside hysteresis, hold
    self.assertEqual(self.sel.update(mph(37.9)), 1)

  def test_big_jump(self):
    self.sel.update(mph(10))
    self.assertEqual(self.sel.update(mph(75)), 4)
    self.assertEqual(self.sel.update(mph(5)), 0)


class TestPowerModel(unittest.TestCase):
  def setUp(self):
    self.m = PowerModel(parse_config().model, BOLT_MASS)

  def test_cruise_power_plausible(self):
    # Steady 65 mph on flat ground for a Bolt should be in the mid-teens of kW
    p = self.m.battery_power_kw(mph(65), 0.0)
    self.assertTrue(12 < p < 20, p)
    # Steady 20 mph is small
    self.assertLess(self.m.battery_power_kw(mph(20), 0.0), 4)

  def test_regen_negative(self):
    self.assertLess(self.m.battery_power_kw(mph(40), -1.5), 0)

  def test_grade_adds_power(self):
    flat = self.m.battery_power_kw(mph(50), 0.0)
    up = self.m.battery_power_kw(mph(50), 0.0, math.atan(0.05))
    self.assertGreater(up - flat, 15)  # 5% grade at 50 mph is a big load

  def test_never_beyond_car_limits(self):
    # Hard on-ramp launch uphill: physics says more than the Bolt can make; estimate stops at its rating
    aux = self.m.aux_kw
    self.assertAlmostEqual(self.m.battery_power_kw(mph(50), 3.4, math.atan(0.03)) - aux, 150.0, places=3)
    self.assertAlmostEqual(self.m.battery_power_kw(mph(70), -4.0) - aux, -70.0, places=3)
    # Normal cruising is untouched by the caps
    self.assertLess(self.m.battery_power_kw(mph(55), 0.0), 20)

  def test_accel_for_power_roundtrip(self):
    v = mph(45)
    a = self.m.accel_for_power(16.0, v)
    self.assertAlmostEqual(self.m.battery_power_kw(v, a), 16.0, places=3)


class TestMeasuredPower(unittest.TestCase):
  def test_timeout_and_sign_learning(self):
    mp = MeasuredPower()
    self.assertFalse(mp.available(0.0))
    # Car reports negative current while motoring (sign = -1)
    for i in range(250):
      t = i * 0.05
      mp.update(t, 350.0, -40.0)
      self.assertTrue(mp.available(t))
      mp.learn(14.0)
    self.assertEqual(mp.sign, -1)
    self.assertAlmostEqual(mp.kw(), 14.0)
    self.assertFalse(mp.available(250 * 0.05 + 2.0))

  def test_unknown_sign_until_evidence(self):
    mp = MeasuredPower()
    mp.update(0.0, 350.0, 10.0)
    mp.learn(2.0)  # below evidence threshold
    self.assertIsNone(mp.kw())


class TestMonitor(unittest.TestCase):
  def run_seq(self, mon, speeds_accels, dt=0.05, gas=False):
    t, out = 0.0, None
    for v, a in speeds_accels:
      out = mon.update(EcoInputs(t=t, v_ego=v, a_ego=a, gas_pressed=gas))
      t += dt
    return out

  def test_target_smoothing(self):
    mon = SmartEcoMonitor(parse_config(), BOLT_MASS)
    self.run_seq(mon, [(mph(50), 0.0)] * 5)
    self.assertEqual(mon.out.target_kw, 16.0)
    out = self.run_seq(mon, [(mph(58), 0.0)])  # jumps to Highway (25 kW)
    self.assertEqual(out.profile_name, "Highway")
    self.assertLess(out.target_kw, 16.5)  # rate-limited, not stepped
    out = self.run_seq(mon, [(mph(58), 0.0)] * 200)  # 10 s at 2 kW/s
    self.assertAlmostEqual(out.target_kw, 25.0)

  def test_override_and_excess(self):
    mon = SmartEcoMonitor(parse_config(), BOLT_MASS)
    out = self.run_seq(mon, [(mph(45), 0.0)] * 20)
    self.assertFalse(out.over_target)
    out = self.run_seq(mon, [(mph(45), 2.0)] * 20, gas=True)  # hard acceleration
    self.assertTrue(out.over_target)
    self.assertTrue(out.driver_override)
    self.assertGreater(out.trip_excess_kwh, 0)
    self.assertGreater(out.trip_over_target_s, 0)

  def test_measured_preferred_when_available(self):
    mp = MeasuredPower(fixed_sign=1)
    mon = SmartEcoMonitor(parse_config(), BOLT_MASS, mp)
    mp.update(0.0, 360.0, 50.0)  # 18 kW
    out = mon.update(EcoInputs(t=0.0, v_ego=mph(60), a_ego=0.0))
    self.assertAlmostEqual(out.power_kw, 18.0)
    out = mon.update(EcoInputs(t=5.0, v_ego=mph(60), a_ego=0.0))  # stale -> estimate
    self.assertIsNone(out.measured_kw)
    self.assertAlmostEqual(out.power_kw, out.estimated_kw)



# ---- speed-control helpers (limiter / glide) and live score ----------------
from smart_eco import EcoLongControl, EcoScore, instant_score  # noqa: E402


def sim_drive(ctrl, grades, v_set, dt=0.1, use_ctrl=True):
  """Crude longitudinal sim: a P-controller toward the target, clipped by the cap (if any)
  and by normal cruise limits. Returns (battery kWh, min v, max v)."""
  model = PowerModel(parse_config().model, BOLT_MASS)
  v, kwh, vmin, vmax = v_set, 0.0, v_set, v_set
  for g in grades:
    pitch = math.atan(g)
    cap, tgt = ctrl.update(v, v_set, v_set, pitch) if use_ctrl else (None, None)
    target = tgt if tgt else v_set
    a = min(max(0.6 * (target - v), -1.5), 1.2)
    if cap is not None:
      a = min(a, cap)
    natural = -model.road_load_w(v, pitch) / (model.m * v)
    kwh += model.battery_power_kw(v, a, pitch) * dt / 3600.0 if True else 0
    v += a * dt
    vmin, vmax = min(vmin, v), max(vmax, v)
    _ = natural
  return kwh, vmin, vmax


class TestEcoLong(unittest.TestCase):
  def ctrl(self, **kw):
    return EcoLongControl(parse_config(), BOLT_MASS, **kw)

  def test_off_and_gas_override(self):
    c = self.ctrl(limiter=True, glide=True)
    self.assertEqual(c.update(mph(60), mph(60), mph(60), gas_pressed=True), (None, None))
    self.assertEqual(self.ctrl().update(mph(60), mph(60), mph(60)), (None, None))

  def test_limiter_caps_but_never_brakes_hard(self):
    c = self.ctrl(limiter=True)
    cap, tgt = c.update(mph(45), mph(55), mph(55))
    self.assertIsNone(tgt)
    self.assertAlmostEqual(c.model.battery_power_kw(mph(45), cap), 16.0, places=2)
    cap, _ = c.update(mph(60), mph(60), mph(60), pitch=math.atan(0.08))   # steep climb
    self.assertGreaterEqual(cap, EcoLongControl.CAP_FLOOR)
    cap, _ = c.update(mph(56), mph(60), mph(60), pitch=math.atan(0.08))   # sagged past the band
    self.assertGreaterEqual(cap, 0.0)

  def test_limiter_off_in_curves(self):
    c = self.ctrl(limiter=True)
    self.assertEqual(c.update(mph(50), mph(60), mph(40)), (None, None))

  def test_glide_only_when_safe(self):
    c = self.ctrl(glide=True, glide_band_mph=3)
    down = math.atan(-0.03)
    cap, tgt = c.update(mph(60), mph(60), mph(60), pitch=down)
    self.assertAlmostEqual(tgt, mph(63), places=3)
    self.assertGreater(cap, 0)   # gravity does the work, motor at ~zero
    self.assertEqual(c.update(mph(60), mph(60), mph(60), pitch=down, lead_status=True, lead_d=40, lead_v=mph(60)), (None, None))
    self.assertEqual(c.update(mph(30), mph(30), mph(30), pitch=down), (None, None))   # too slow
    self.assertEqual(c.update(mph(60), mph(60), mph(60), pitch=0.0), (None, None))    # flat at set speed: normal cruise

  def test_glide_saves_energy_and_stays_in_band(self):
    grades = [0.0] * 300 + [-0.03] * 400 + [0.0] * 600 + [0.02] * 400 + [0.0] * 300
    base, _, _ = sim_drive(self.ctrl(), grades, mph(60), use_ctrl=False)
    glide, vmin, vmax = sim_drive(self.ctrl(glide=True, limiter=True), grades, mph(60))
    self.assertLess(glide, base)
    self.assertLessEqual(vmax, mph(63) + 0.3)
    self.assertGreaterEqual(vmin, mph(57) - 0.5)


class TestScore(unittest.TestCase):
  def test_instant(self):
    self.assertEqual(instant_score(5, 16), 10.0)
    self.assertAlmostEqual(instant_score(16, 16), 8.0)
    self.assertAlmostEqual(instant_score(24, 16), 5.0)
    self.assertEqual(instant_score(60, 16), 1.0)
    self.assertEqual(instant_score(-5, 16), 9.5)
    self.assertLess(instant_score(-40, 16), 8.0)

  def test_smoothing_and_pace(self):
    s = EcoScore(65.0)
    for _ in range(600):                 # 60 s gentle cruise
      s.update(0.1, mph(55), 11.0, 25.0)
    self.assertGreater(s.score, 9.5)
    s.update(0.1, mph(55), 80.0, 25.0)   # one floored instant barely moves it
    self.assertGreater(s.score, 9.0)
    for _ in range(200):                 # 20 s floored
      s.update(0.1, mph(55), 80.0, 25.0)
    self.assertLess(s.score, 2.0)
    self.assertIsNotNone(s.trip_score)
    self.assertIsNotNone(s.pace_range_mi)



class TestRegenLimit(unittest.TestCase):
  """From Stephen's logs: Dec 12 full battery, paddle at 60 mph held ~25 kW; Dec 10 normal, 32 kW in 0.5 s, ~45 kW peak."""
  def run_press(self, kw_after_ramp, mph=60.0, paddle=True, brake_p=0.0, secs=4.0):
    d, shown, t = RegenLimit(), [], 0.0
    while t < secs:
      kw = -min(kw_after_ramp, 90.0 * t)        # ramps up within half a second
      shown.append(d.update(t, mph * MPH_TO_MS, kw, paddle, brake_p))
      t += 0.05
    return shown

  def test_full_battery_paddle(self):
    shown = self.run_press(25.0)
    self.assertFalse(any(shown[:25]))           # not before 1.5 s
    self.assertTrue(shown[-1])

  def test_normal_regen_never(self):
    self.assertFalse(any(self.run_press(45.0)))

  def test_friction_brakes_doing_the_work(self):
    self.assertTrue(self.run_press(20.0, paddle=False, brake_p=40.0)[-1])

  def test_light_brake_on_regen_alone_never(self):
    self.assertFalse(any(self.run_press(20.0, paddle=False, brake_p=0.0)))

  def test_low_speed_never_starts(self):
    self.assertFalse(any(self.run_press(20.0, mph=25.0)))

  def test_clears_after_release(self):
    d = RegenLimit()
    t = 0.0
    while t < 3.0:
      d.update(t, 27.0, -25.0, True, 0.0)
      t += 0.05
    self.assertTrue(d.update(t, 27.0, -25.0, True, 0.0))
    self.assertTrue(d.update(t + 1.0, 25.0, 0.0, False, 0.0))   # short hold
    self.assertFalse(d.update(t + 2.5, 25.0, 0.0, False, 0.0))

  def test_full_or_cold(self):
    d = RegenLimit()
    self.assertEqual(d.kind(True, 4.0, 60.0), RegenLimit.FULL)    # 39 F
    self.assertEqual(d.kind(True, -5.0, 300.0), RegenLimit.COLD)  # 23 F, 5 min in
    self.assertEqual(d.kind(True, -5.0, 1800.0), RegenLimit.FULL) # warmed up by now
    self.assertEqual(d.kind(False, -5.0, 60.0), RegenLimit.NONE)

if __name__ == "__main__":
  unittest.main()
