import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from correction_12v import Correction12V
from rest_12v import RestTest, IDLE
from smart_eco_12v import Battery12VLog

LEAD_CHARGE, LI_CHARGE = 13.2, 13.8


def parked(volts=12.2, secs=30, c=None, t0=1000.0):
  c = c or Correction12V()
  for i in range(secs):
    c.feed(t0 + i, volts, False)
  return c


class TestCorrection(unittest.TestCase):
  def test_matches_meter(self):
    c = parked(12.2)
    changed, msg = c.enter(1030.0, "12.70", LEAD_CHARGE)
    self.assertTrue(changed, msg)
    self.assertAlmostEqual(c.v, 0.5)
    self.assertAlmostEqual(c.feed(1031.0, 12.2, False), 12.7)
    self.assertIn("Comma reads 12.20 V now \u00B7 corrected 12.70 V\n+0.50 V", c.text())
    again = Correction12V(c.to_param())
    self.assertEqual((again.v, again.t), (c.v, 1030.0))

  def test_second_entry_replaces_instead_of_adding(self):
    c = parked(12.2)
    c.enter(1030.0, "12.70", LEAD_CHARGE)
    parked(12.2, c=c, t0=1031.0)
    self.assertTrue(c.enter(1070.0, "12.60", LEAD_CHARGE)[0])
    self.assertAlmostEqual(c.v, 0.4)
    self.assertFalse(c.enter(1071.0, "12.60", LEAD_CHARGE)[0])   # same again: learning isn't started over for nothing

  def test_reads_high_and_reset(self):
    c = parked(12.9)
    self.assertTrue(c.enter(1030.0, "12.70", LEAD_CHARGE)[0])
    self.assertAlmostEqual(c.v, -0.2)
    self.assertIn("-0.20 V", c.text())
    self.assertTrue(c.enter(1040.0, "reset", LEAD_CHARGE)[0])
    self.assertEqual(c.v, 0.0)
    self.assertEqual(c.apply(12.9), 12.9)
    self.assertFalse(c.enter(1041.0, "reset", LEAD_CHARGE)[0])

  def test_refused(self):
    for text in ("", "abc", "127", "1.27", "nan", "inf", "-12.7"):
      self.assertFalse(parked().enter(1030.0, text, LEAD_CHARGE)[0], text)
    self.assertFalse(parked(11.5).enter(1030.0, "12.70", LEAD_CHARGE)[0])          # over 1 V apart
    self.assertFalse(parked(13.5).enter(1030.0, "12.70", LEAD_CHARGE)[0])          # charging
    self.assertFalse(parked(12.9).enter(1030.0, "13.60", LEAD_CHARGE)[0])          # the meter says charging
    self.assertTrue(parked(12.9).enter(1030.0, "13.30", LI_CHARGE)[0])             # LiFePO4 rests there
    self.assertFalse(parked(12.2, secs=8).enter(1030.0, "12.70", LEAD_CHARGE)[0])  # no 20 s average yet
    self.assertFalse(parked(5.0).enter(1030.0, "9.50", LEAD_CHARGE)[0])            # USB power
    c = parked(12.2)
    c.feed(1030.0, 12.2, True)
    self.assertIn("Turn the car off", c.enter(1031.0, "12.70", LEAD_CHARGE)[1])
    c = parked(12.2, secs=20)
    c.feed(1020.0, 12.5, False)
    self.assertIn("moving", c.enter(1021.0, "12.70", LEAD_CHARGE)[1])

  def test_usb_power_never_corrected(self):
    c = Correction12V('{"v": 0.5, "t": 1}')
    self.assertEqual(c.apply(8.8), 8.8)

  def test_junk_param(self):
    for raw in (None, "", "junk", "[]", '{"v": 5, "t": 1}', '{"v": NaN, "t": 1}', '{"v": 0.5}'):
      c = Correction12V(raw)
      self.assertEqual((c.v, c.t), (0.0, 0.0), raw)

  def test_learning_starts_over_and_test_is_cancelled(self):
    r = RestTest({"results": [{"t": 10.0, "verdict": "healthy", "points": {"4h": 12.2}}], "confirm_needed": True, "watch_t": 10.0})
    r.arm("monthly")
    self.assertEqual(r.last_valid_verdict(), "healthy")
    r.corrected(20.0, 0.5)
    self.assertEqual((r.state, r.confirm_needed, r.last_valid_verdict()), (IDLE, False, None))
    self.assertEqual(len(r.results), 1)   # still in the history

  def test_parked_candidate_retaken_with_rest_kept(self):
    log = Battery12VLog()
    log.add(0.0, 14.0, True)
    log.add(10.0, 12.2, False)
    log.add(4000.0, 12.2, False)
    log.corrected()
    self.assertIsNone(log.pending)
    log.add(4001.0, 12.7, False)
    self.assertEqual((log.pending["v"], log.pending["park_t"]), (12.7, 10.0))


if __name__ == "__main__":
  unittest.main()
