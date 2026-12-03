import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import rain_auto as ra  # noqa: E402

DT = 0.5


def run(r, seconds, bit, light, rain):
  out = None
  for _ in range(int(seconds / DT)):
    change, _ = r.update(DT, bit, light, rain)
    if change is not None:
      rain = change
      out = change
  return rain, out


class TestRainAuto(unittest.TestCase):
  def test_daylight_wipers_turn_it_on_then_off(self):
    r = ra.RainAuto()
    rain, _ = run(r, 29, True, 96, False)
    self.assertFalse(rain)           # a car wash / quick wipe doesn't count
    rain, _ = run(r, 2, True, 96, rain)
    self.assertTrue(rain)
    rain, _ = run(r, 20, False, 96, rain)
    self.assertTrue(rain)            # waits 30 s
    rain, _ = run(r, 15, False, 96, rain)
    self.assertFalse(rain)

  def test_night_does_nothing(self):
    r = ra.RainAuto()
    rain, _ = run(r, 60, True, 0, False)
    self.assertFalse(rain)

  def test_manual_on_is_left_alone(self):
    r = ra.RainAuto()
    rain, _ = run(r, 60, False, 100, True)   # driver tapped it on, dry
    self.assertTrue(rain)

  def test_driver_override_respected_until_wipers_stop(self):
    r = ra.RainAuto()
    rain, _ = run(r, 32, True, 96, False)
    self.assertTrue(rain)
    rain = False                              # driver taps it off
    rain, _ = run(r, 60, True, 96, rain)
    self.assertFalse(rain)
    rain, _ = run(r, 5, False, 96, rain)      # wipers stop
    rain, _ = run(r, 32, True, 96, rain)      # next rain shower
    self.assertTrue(rain)

  def test_short_wipe_never_triggers(self):
    r = ra.RainAuto()
    rain = False
    for _ in range(5):                         # several 20 s wipes with breaks, like a car wash
      rain, _ = run(r, 20, True, 96, rain)
      rain, _ = run(r, 10, False, 96, rain)
    self.assertFalse(rain)

  def test_bit_parse(self):
    self.assertTrue(ra.wiper_bit(bytes([0, 0, 0, 0, 0, 0, 0x10])))
    self.assertFalse(ra.wiper_bit(bytes([0, 0, 0, 0, 0, 0, 0x00])))


if __name__ == "__main__":
  unittest.main()
