#!/usr/bin/env python3
import unittest

from openpilot.selfdrive.frogpilot.functions.smart_eco import season_for_month, seasonal_bands, parse_config, read_season_bands


class TestSeasonalBands(unittest.TestCase):
  def test_months(self):
    self.assertEqual([season_for_month(m) for m in range(1, 13)],
                     ["winter"] * 3 + ["summer"] * 7 + ["winter"] * 2)

  def test_winter_higher_and_sane(self):
    s, w = seasonal_bands("summer"), seasonal_bands("winter")
    for (smin, smax), (wmin, wmax) in zip(s, w):
      self.assertLess(smin, smax)
      self.assertLess(wmin, wmax)
      self.assertGreater(wmax, smax)

  def test_feeds_config(self):
    cfg = parse_config(None, None, seasonal_bands("winter"))
    self.assertEqual([p.target_kw for p in cfg.profiles], [5.0, 11.0, 17.0, 27.0, 36.0])

  def test_reads_active_set(self):
    vals = {"SmartEcoW4Max": 30.0, "SmartEcoS4Max": 22.0}
    get = lambda k: vals.get(k, 0.0)
    self.assertEqual(read_season_bands(get, 12)[3], (22.5, 30.0))   # winter set, edited value
    self.assertEqual(read_season_bands(get, 7)[3], (19.0, 22.0))    # summer set, edited value
    self.assertEqual(read_season_bands(get, 7)[0], (2.5, 4.0))      # untouched -> default


if __name__ == "__main__":
  unittest.main()
