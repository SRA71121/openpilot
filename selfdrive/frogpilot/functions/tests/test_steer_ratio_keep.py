import unittest

from openpilot.selfdrive.frogpilot.functions.steer_ratio_keep import keep_custom_steer_ratio


class TestSteerRatioKeep(unittest.TestCase):
  def test_after_factory_reset_keeps_custom(self):
    self.assertTrue(keep_custom_steer_ratio(0.0, 17.8, 16.8))

  def test_missing_custom_value_falls_back_to_stock(self):
    self.assertFalse(keep_custom_steer_ratio(0.0, 0.0, 16.8))

  def test_out_of_range_value_not_kept(self):
    self.assertFalse(keep_custom_steer_ratio(0.0, 40.0, 16.8))

  def test_different_car_still_resets(self):
    self.assertFalse(keep_custom_steer_ratio(15.7, 17.8, 16.8))


if __name__ == "__main__":
  unittest.main()
