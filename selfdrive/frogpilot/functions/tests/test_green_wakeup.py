import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import green_wakeup as gw  # noqa: E402

DT = 0.01


def run(gate, seconds, **kw):
  fired = 0
  for _ in range(int(round(seconds / DT))):
    fired += gate.update(DT, kw.get("green", False), kw.get("standstill", True), kw.get("brake", True), kw.get("v", 0.0))
  return fired


class TestGreenWakeup(unittest.TestCase):
  def test_fires_after_3s_on_brake(self):
    g = gw.GreenWakeGate()
    self.assertFalse(g.update(DT, True, True, True, 0.0))
    self.assertEqual(run(g, 2.9), 0)
    self.assertEqual(run(g, 0.2), 1)
    self.assertEqual(run(g, 10), 0)  # once per light

  def test_not_without_green_alert(self):
    g = gw.GreenWakeGate()
    self.assertEqual(run(g, 10), 0)

  def test_foot_off_brake_cancels(self):
    g = gw.GreenWakeGate()
    g.update(DT, True, True, True, 0.0)
    run(g, 2.0)
    run(g, 0.5, brake=False)
    self.assertEqual(run(g, 2.0), 0)   # timer restarted
    self.assertEqual(run(g, 1.1), 1)

  def test_rearms_after_moving(self):
    g = gw.GreenWakeGate()
    g.update(DT, True, True, True, 0.0)
    self.assertEqual(run(g, 3.1), 1)
    run(g, 1.0, standstill=False, brake=False, v=5.0)
    g.update(DT, True, True, True, 0.0)
    self.assertEqual(run(g, 3.1), 1)

  def test_rotation_no_repeats(self):
    import random
    r = gw.LineRotation(rng=random.Random(1))
    first = [r.next() for _ in range(len(gw.LINES))]
    self.assertEqual(sorted(first), sorted(gw.LINES))


if __name__ == "__main__":
  unittest.main()
