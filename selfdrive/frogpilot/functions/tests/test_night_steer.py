import ast
import math
import pathlib
import types
import unittest

from openpilot.selfdrive.frogpilot.functions.night_steer import (EASE_S, MAX_ENTRY, MAX_FRICTION, MIN_ENTRY, STRAIGHT_S, NightSteer,
                                                                 is_straight, night_value)

DT = 0.01
T_IDXS = [10.0 * (i / 32) ** 2 for i in range(33)]
CONTROLSD = pathlib.Path(__file__).parents[3] / "controls" / "controlsd.py"


def run(n, s, want, steering=True, straight=True):
  return [n.update(DT, want, steering, straight) for _ in range(round(s / DT))]


class TestNightSteer(unittest.TestCase):
  def test_eases_on_a_straight(self):
    n = NightSteer()
    b = run(n, STRAIGHT_S + EASE_S + 0.1, True)
    self.assertEqual(b[round(STRAIGHT_S / DT) - 5], 0.0)
    self.assertEqual(b[-1], 1.0)
    self.assertLess(max(y - x for x, y in zip(b, b[1:])), DT / EASE_S + 1e-9)
    self.assertAlmostEqual(n.mix(0.13, 0.15), 0.15)

  def test_never_moves_in_a_curve(self):
    n = NightSteer()
    self.assertEqual(set(run(n, 60, True, straight=False)), {0.0})
    run(n, STRAIGHT_S + 2, True)
    part = n.blend
    self.assertTrue(0.2 < part < 0.6)
    self.assertEqual(set(run(n, 30, True, straight=False)), {part})    # holds right there
    self.assertEqual(set(run(n, 30, False, straight=False)), {part})   # even if it gets light, or it's switched off
    run(n, 10, True)
    self.assertEqual(n.blend, 1.0)

  def test_back_to_day(self):
    n = NightSteer()
    run(n, 10, True)
    run(n, 10, False)
    self.assertEqual(n.blend, 0.0)
    self.assertEqual(n.mix(0.13, 0.15), 0.13)     # exactly the day number

  def test_not_steering_can_ease_any_time(self):
    n = NightSteer()
    run(n, EASE_S + 0.1, True, steering=False, straight=False)
    self.assertEqual(n.blend, 1.0)

  def test_straight(self):
    flat = [0.0] * 33
    self.assertTrue(is_straight(0.1, -0.1, flat, T_IDXS))
    self.assertFalse(is_straight(0.5, 0.0, flat, T_IDXS))
    self.assertFalse(is_straight(0.0, 0.5, flat, T_IDXS))
    self.assertFalse(is_straight(math.nan, 0.0, flat, T_IDXS))
    self.assertFalse(is_straight(0.0, 0.0, [], T_IDXS))
    self.assertFalse(is_straight(0.0, 0.0, [0.0 if t < 3 else 1.0 for t in T_IDXS], T_IDXS))   # curve 3 s ahead
    self.assertTrue(is_straight(0.0, 0.0, [0.0 if t < 6 else 1.0 for t in T_IDXS], T_IDXS))    # far off: time to finish later
    self.assertFalse(is_straight(0.0, 0.0, [math.nan] * 33, T_IDXS))

  def test_values(self):
    self.assertEqual(night_value(None, 0.13, 0.0, 0.2), 0.13)
    self.assertEqual(night_value(b"", 0.13, 0.0, 0.2), 0.13)
    self.assertEqual(night_value(b"0", 0.13, 0.0, 0.2), 0.13)
    self.assertEqual(night_value(b"nan", 0.13, 0.0, 0.2), 0.13)
    self.assertEqual(night_value(b"0.15", 0.13, 0.0, 0.2), 0.15)
    self.assertEqual(night_value(b"9", 0.13, 0.0, 0.2), 0.2)


class LaC:
  def __init__(self):
    self.floor, self.entry = [], []

  def set_friction_floor(self, v):
    self.floor.append(v)

  def set_curve_entry(self, v):
    self.entry.append(v)


class TestWiring(unittest.TestCase):
  """The real controlsd methods, on a pretend car."""
  def setUp(self):
    tree = ast.parse(CONTROLSD.read_text())
    cls = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == "Controls")
    names = ("apply_night_steer", "update_night_steer")
    mod = ast.Module([x for x in cls.body if isinstance(x, ast.FunctionDef) and x.name in names], [])
    ns = {"night_value": night_value, "is_straight": is_straight, "MAX_FRICTION": MAX_FRICTION, "MIN_ENTRY": MIN_ENTRY, "MAX_ENTRY": MAX_ENTRY,
          "math": math, "DT_CTRL": DT, "ModelConstants": types.SimpleNamespace(T_IDXS=T_IDXS), "LaneChangeState": types.SimpleNamespace(off=0)}
    exec(compile(mod, "controlsd", "exec"), ns)
    S = type("S", (), {k: ns[k] for k in names})
    s = self.s = S()
    s.LaC, s.night_steer, s.night_entry_set = LaC(), NightSteer(), False
    s.day_curve_entry, s.steering_friction, s.night_friction_raw, s.night_curve_entry_raw = 2.0, 0.13, b"0.15", b"2.2"
    s.night_steer_on, s.hb_dark, s.desired_curvature = True, True, 0.0
    s.VM = types.SimpleNamespace(calc_curvature=lambda a, v, r: a / 45)
    s.sm = {"liveParameters": types.SimpleNamespace(angleOffsetDeg=0.0, roll=0.0)}
    self.CS = types.SimpleNamespace(leftBlinker=False, rightBlinker=False, vEgo=18.0, steeringAngleDeg=0.0)
    self.CC = types.SimpleNamespace(latActive=True)
    self.model = types.SimpleNamespace(meta=types.SimpleNamespace(laneChangeState=0), acceleration=types.SimpleNamespace(y=[0.0] * 33))

  def drive(self, sec):
    for _ in range(round(sec / DT)):
      self.s.update_night_steer(self.CS, self.CC, self.model)

  def test_night_and_back(self):
    self.drive(8)
    self.assertAlmostEqual(self.s.LaC.floor[-1], 0.15)
    self.assertAlmostEqual(self.s.LaC.entry[-1], 2.2)
    n = len(self.s.LaC.floor)
    self.drive(60)
    self.assertEqual(len(self.s.LaC.floor), n)      # done: no more work
    self.s.hb_dark = False
    self.drive(8)
    self.assertEqual((self.s.LaC.floor[-1], self.s.LaC.entry[-1]), (0.13, 2.0))

  def test_curve_signal_and_lane_change_wait(self):
    for change in (lambda: setattr(self.s, "desired_curvature", 0.004), lambda: setattr(self.CS, "steeringAngleDeg", 12.0),
                   lambda: setattr(self.CS, "leftBlinker", True), lambda: setattr(self.model.meta, "laneChangeState", 2),
                   lambda: setattr(self.model.acceleration, "y", [1.0] * 33)):
      self.setUp()
      change()
      self.drive(20)
      self.assertEqual(self.s.LaC.floor, [])

  def test_off_is_untouched(self):
    self.s.night_steer_on = False
    self.drive(20)
    self.s.apply_night_steer()    # a setting changed
    self.assertEqual((self.s.LaC.floor, self.s.LaC.entry), ([0.13], []))

  def test_settings_change_keeps_night(self):
    self.drive(8)
    self.s.apply_night_steer()    # any setting changed at night: must not drop back to the day number
    self.assertAlmostEqual(self.s.LaC.floor[-1], 0.15)

  def test_never_set_is_day(self):
    self.s.night_friction_raw = self.s.night_curve_entry_raw = None
    self.drive(8)
    self.assertAlmostEqual(self.s.LaC.floor[-1], 0.13)
    self.assertAlmostEqual(self.s.LaC.entry[-1], 2.0)


if __name__ == "__main__":
  unittest.main()
