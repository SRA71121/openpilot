import os
import sys
import types
import unittest

# minimal stand-in for openpilot.common.numpy_fast so this runs without the full tree
np_fast = types.ModuleType("openpilot.common.numpy_fast")
def interp(x, xp, fp):
  if x <= xp[0]:
    return fp[0]
  if x >= xp[-1]:
    return fp[-1]
  for i in range(len(xp) - 1):
    if xp[i] <= x <= xp[i + 1]:
      t = (x - xp[i]) / (xp[i + 1] - xp[i])
      return fp[i] + t * (fp[i + 1] - fp[i])
np_fast.interp = interp
for name in ("openpilot", "openpilot.common"):
  sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["openpilot.common.numpy_fast"] = np_fast
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import regen_curves as rc  # noqa: E402

MPH = 0.44704


class TestRegenCurves(unittest.TestCase):
  def test_stays_inside_regen_at_highway_speed(self):
    a = rc.curve_min_accel(55 * MPH, 45 * MPH, -1.2)   # 10 mph over: typical curve
    self.assertGreater(a, -1.2)
    self.assertGreater(a, rc.interp(55 * MPH, rc.EV_THRESHOLD_BP, rc.EV_THRESHOLD_V))  # inside the friction threshold

  def test_regen_range_shrinks_at_low_speed(self):
    self.assertGreater(rc.regen_limit(25 * MPH), rc.regen_limit(55 * MPH))
    self.assertEqual(rc.regen_limit(3 * MPH), rc.FLOOR)  # never asks for zero slowdown

  def test_firm_limit_returns_when_far_over_target(self):
    self.assertEqual(rc.curve_min_accel(55 * MPH, 35 * MPH, -1.2), -1.2)  # 20 mph over

  def test_never_firmer_than_base(self):
    self.assertEqual(rc.curve_min_accel(55 * MPH, 50 * MPH, -0.5), -0.5)


if __name__ == "__main__":
  unittest.main()
