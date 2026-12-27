"""Brake Clean and Auto-Tune end to end: smart_ecod counts and measures, maintenanced keeps score and writes the numbers."""
import json
import math
import types
import unittest
from unittest import mock

from openpilot.selfdrive.frogpilot.functions.tests import test_consolidation as tc  # noqa: F401  (stubs the device-only modules)
from openpilot.selfdrive.frogpilot.functions import auto_tune as at
from openpilot.selfdrive.frogpilot.functions import maintenanced as md
from openpilot.selfdrive.frogpilot.functions import smart_ecod
from openpilot.selfdrive.frogpilot.functions.auto_tune import Recorder
from openpilot.selfdrive.frogpilot.functions.brake_clean import PadCounter

MEM = "/dev/shm/params"
P = tc.FakeParams


class SM:
  def __init__(self, *a):
    self.seen = {"deviceState": False}

  def update(self, t):
    pass


def state(v, **kw):
  return types.SimpleNamespace(**{"vEgo": v, "vEgoCluster": v, "aEgo": 0.0, "brakePressed": False, "regenBraking": False, **kw})


class TestWiring(unittest.TestCase):
  def setUp(self):
    P.store = {("", "SmartEcoCruise"): "1", ("", "MaintEnabled"): "1", ("", "FrogPilotKilometers"): "100"}
    for p in (mock.patch.object(md, "Params", P), mock.patch.object(md.messaging, "SubMaster", SM, create=True),
              mock.patch.object(md, "current_install_t", lambda: 0.0)):
      p.start()
      self.addCleanup(p.stop)
    self.m = md.Maintenance()
    self.ex = {"mem": P(MEM), "tune": Recorder(5), "pads": PadCounter(), "presses": 0, "drive_id": 5, "tune_msg": "", "tune_t": 0.0, "limit": 0.0}
    self.now = 0.0

  def mem(self, k):
    return P.store.get((MEM, k))

  def drive(self, secs, v, kw, user=0.0, cmd=0.0, long_active=False):
    cc = types.SimpleNamespace(longActive=long_active, actuatorsOutput=types.SimpleNamespace(brake=cmd))
    for i in range(int(secs * 20)):
      self.now += 0.05
      smart_ecod.step_clean_and_tune(P(), self.ex, self.now, 0.05, i % 100 == 0, state(v), cc, 0.0, 1500.0, kw, user, 1740.0)

  def act(self, a):
    P.store[(MEM, "MaintAction")] = a
    self.m.step()

  def test_clean_by_the_car(self):
    self.act("clean:car")
    self.assertEqual(self.mem("BrakeClean"), "car:0")
    for i in range(10):
      self.assertNotEqual(self.mem("BrakeCleanDone"), "1")
      self.drive(3, 15.0, -1.0, cmd=90, long_active=True)
      self.drive(2, 15.0, 5.0, long_active=True)
      self.m.step()
    self.assertEqual(self.mem("BrakeClean"), "")
    self.assertEqual(self.mem("BrakeCleanDone"), "1")
    self.assertIn("Monthly brake clean complete|", self.mem("PhoneNotifyNote"))
    self.assertIn('"clean_log"', P.store[("", "MaintState")])

  def test_auto_tune_from_start_to_put_back(self):
    self.act("tune:start")
    self.assertEqual(self.mem("AutoTuneActive"), "1")
    for mph in at.ASKED:
      v = mph * at.MPH
      self.drive(20, v, (200 + 0.38 * v * v) * v / 1000.0)
    self.assertIn("Auto-Tune done", self.mem("AutoTuneMsg"))
    for _ in range(6):
      self.m.step()
    st = json.loads(self.mem("AutoTuneStatus"))
    self.assertEqual(len(st["result"]), 5)
    before = md.read_season_bands(P().get_float, md.time.localtime().tm_mon)
    self.act("tune:use")
    self.assertEqual(self.mem("FrogPilotTogglesUpdated"), "1")
    after = md.read_season_bands(P().get_float, md.time.localtime().tm_mon)
    self.assertEqual([list(b) for b in after], st["result"])
    self.assertEqual(self.mem("AutoTuneActive"), "0")
    self.m.step()
    self.assertEqual(self.mem("FrogPilotTogglesUpdated"), "0")
    self.drive(6, 20.0, 5.0)
    self.assertEqual(self.mem("AutoTuneMsg"), "")
    self.act("tune:restore")
    self.assertEqual(md.read_season_bands(P().get_float, md.time.localtime().tm_mon), before)

  def test_errors_never_escape(self):
    smart_ecod.step_clean_and_tune(None, {}, 0, 0, False, None, None, None, None, None, 0, 0)
    self.assertFalse(math.isnan(self.now))


if __name__ == "__main__":
  unittest.main()
