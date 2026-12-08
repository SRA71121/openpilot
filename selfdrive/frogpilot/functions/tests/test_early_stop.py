#!/usr/bin/env python3
import unittest

from openpilot.selfdrive.frogpilot.functions.early_stop import EarlyStop
from openpilot.selfdrive.frogpilot.functions.regen_curves import regen_limit

DT = 0.05


def run(es, seconds, v, v5, enabled=True, gas=False):
  caps = []
  for _ in range(int(seconds / DT)):
    caps.append(es.update(DT, enabled, v, v5, gas))
  return caps


class TestEarlyStop(unittest.TestCase):
  def test_cruise_no_effect(self):
    self.assertTrue(all(c is None for c in run(EarlyStop(), 10, 15.0, 14.0)))

  def test_stop_ahead_eases_gently(self):
    es = EarlyStop()
    caps = run(es, 0.6, 15.0, 2.0)
    self.assertTrue(all(c is None for c in caps))           # waits for the model to keep saying it
    caps = run(es, 5, 15.0, 2.0)
    vals = [c for c in caps if c is not None]
    self.assertLess(vals[-1], -0.3)                           # slowing by the end
    self.assertGreaterEqual(min(vals), regen_limit(15.0) - 1e-6)  # never past the regen range
    steps = [abs(b - a) for a, b in zip(vals, vals[1:])]
    self.assertLessEqual(max(steps), 0.5 * DT + 1e-9)         # eases in

  def test_lets_go(self):
    es = EarlyStop()
    run(es, 5, 15.0, 2.0)
    caps = run(es, 6, 15.0, 15.0)
    self.assertIsNone(caps[-1])

  def test_no_speed_back_up_below_10mph(self):
    es = EarlyStop()
    run(es, 5, 15.0, 2.0)
    caps = run(es, 3, 3.0, 0.5)   # slowed under 10 mph, model still sees the stop
    self.assertIsNotNone(caps[-1])
    self.assertLessEqual(caps[-1], 0.0)  # holds: no speeding back up
    self.assertGreaterEqual(caps[-1], -0.05)  # but doesn't keep braking toward a stop on its own

  def test_off_cases(self):
    self.assertTrue(all(c is None for c in run(EarlyStop(), 5, 15.0, 2.0, enabled=False)))
    self.assertTrue(all(c is None for c in run(EarlyStop(), 5, 30.0, 3.0)))   # above 55 mph
    self.assertTrue(all(c is None for c in run(EarlyStop(), 5, 15.0, 2.0, gas=True)))


if __name__ == "__main__":
  unittest.main()
