import unittest

from openpilot.selfdrive.frogpilot.functions.steer_correction import steer_correction_ki, STOCK


class TestSteerCorrection(unittest.TestCase):
  def test_values(self):
    self.assertEqual(steer_correction_ki(0.2), 0.2)
    self.assertEqual(steer_correction_ki("0.35"), 0.35)

  def test_clamped(self):
    self.assertEqual(steer_correction_ki(5.0), 0.5)
    self.assertEqual(steer_correction_ki(0.0), 0.1)

  def test_bad_or_missing_is_stock(self):
    for v in (None, "", "abc", float("nan")):
      self.assertEqual(steer_correction_ki(v), STOCK)


if __name__ == "__main__":
  unittest.main()
