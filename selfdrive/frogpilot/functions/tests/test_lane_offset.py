#!/usr/bin/env python3
import unittest

from openpilot.selfdrive.frogpilot.functions.lane_offset import LaneOffset, offset_label, IN_TO_M, MAX_LAT_ACCEL, EXTRA_PER_IN

DT = 0.05  # model rate


def simulate(setting_in, seconds=180.0, v=25.0, model_pref_left=-0.066, enabled=True, lines=True):
  """Car + a model that steers toward its own preferred spot (2.6 in right of center, like Stephen's logs)."""
  lo = LaneOffset()
  y_left, heading = 0.0, 0.0      # car position left of lane center (m), heading left (rad)
  look = v * 1.5
  for _ in range(int(seconds / DT)):
    l0, r0 = -1.6 + y_left, 1.6 + y_left   # lane lines as the model sees them (y right-positive)
    k_model_left = 2.0 * (model_pref_left - y_left) / look ** 2 - 2.0 * heading / look
    dk = lo.update(DT, enabled, setting_in, v, True, False, False, l0, r0, 0.9 if lines else 0.1, 0.9)
    k_left = k_model_left - dk                # curvature + = right
    heading += v * k_left * DT
    y_left += v * heading * DT
  return y_left, lo


class TestLaneOffset(unittest.TestCase):
  def test_labels(self):
    self.assertEqual(offset_label(0), "Centered")
    self.assertEqual(offset_label(3), "3 in L")
    self.assertEqual(offset_label(-4), "4 in R")

  def test_reaches_setting(self):
    for setting in (0, 3, -5, 10, -10):
      y, _ = simulate(setting)
      self.assertAlmostEqual(y / IN_TO_M, setting, delta=1.5, msg=f"setting {setting}")  # gentle: gets within the 2 in zone and drifts in slowly

  def test_off_is_stock(self):
    y, lo = simulate(0, enabled=False)
    self.assertAlmostEqual(y, -0.066, delta=0.01)
    self.assertEqual(lo.update(DT, False, 0, 25.0, True, False, False, -1.6, 1.6, 0.9, 0.9), 0.0)

  def test_no_lines_no_push(self):
    y, lo = simulate(8, lines=False)
    self.assertAlmostEqual(y, -0.066, delta=0.01)

  def test_push_is_small(self):
    lo = LaneOffset()
    worst = 0.0
    for _ in range(int(20 / DT)):
      # car way off to the right, setting full left: output must stay under the cap
      worst = max(worst, abs(lo.update(DT, True, 10, 25.0, True, False, False, -0.5, 2.7, 0.9, 0.9)))
    self.assertLessEqual(worst * 25.0 ** 2, MAX_LAT_ACCEL + EXTRA_PER_IN * 10 + 1e-6)

  def test_calmer_than_first_version(self):
    # flickery lane lines must not make the push flip back and forth quickly
    lo = LaneOffset()
    flips, last = 0, 0.0
    for k in range(int(60 / DT)):
      jitter = 0.08 if (k // 4) % 2 else -0.08   # lines jumping 3 in back and forth
      dk = lo.update(DT, True, 0, 25.0, True, False, False, -1.6 + jitter, 1.6 + jitter, 0.9, 0.9)
      if dk * last < 0:
        flips += 1
      last = dk if dk != 0 else last
    self.assertLessEqual(flips, 2)

  def test_sign_left_is_negative(self):
    lo = LaneOffset()
    for _ in range(200):
      dk = lo.update(DT, True, 5, 25.0, True, False, False, -1.6, 1.6, 0.9, 0.9)
    self.assertLess(dk, 0.0)  # wants to go left -> negative (left) curvature


def simulate_hold(strong, seconds=4.0, v=25.0, start_left=0.6, seed=False):
  """Dec 21: Lane Keep took over at 0.6 m left, the driver let go, the model pulls back toward its own spot."""
  lo = LaneOffset()
  y_left, heading = start_left, 0.0
  look = v * 1.5
  for _ in range(int(seconds / DT)):
    l0, r0 = -1.6 + y_left, 1.6 + y_left
    k_model_left = 2.0 * (-0.066 - y_left) / look ** 2 - 2.0 * heading / look
    dk = lo.update(DT, False, 0, v, True, False, False, l0, r0, 0.9, 0.9, override_m=start_left, strong=strong,
                   seed_dk=k_model_left if seed else None)   # model curvature (+ right) = -k_model_left; seed = minus that
    heading += v * (k_model_left - dk) * DT
    y_left += v * heading * DT
  return y_left


class TestLaneKeepHold(unittest.TestCase):
  def test_holds_the_spot_after_letting_go(self):
    self.assertLess(simulate_hold(False), 0.3)                 # the old gentle push: back near center within 4 s
    for secs in (1, 2, 4, 8, 15):                              # firm push that starts at the model's pull: stays put
      self.assertAlmostEqual(simulate_hold(True, seconds=secs, seed=True), 0.6, delta=0.12)


if __name__ == "__main__":
  unittest.main()
