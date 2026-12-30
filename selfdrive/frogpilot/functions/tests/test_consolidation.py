"""Dec 18 2026 consolidation: outside temperature + auto rain mode moved into smart_ecod; maintenanced, battery12vd and
phone_notifyd run together in serviced. These tests stub the device-only modules so the logic can run anywhere."""
import sys
import types
import unittest
from unittest import mock


def _stub(name, **attrs):
  m = types.ModuleType(name)
  for k, v in attrs.items():
    setattr(m, k, v)
  sys.modules.setdefault(name, m)
  return sys.modules[name]


class FakeParams:
  store = {}

  def __init__(self, path=""):
    self.path = path

  def _k(self, k):
    return (self.path, k)

  def get(self, k, encoding=None, block=False):
    return FakeParams.store.get(self._k(k))

  def get_bool(self, k):
    return FakeParams.store.get(self._k(k)) in ("1", b"1", True)

  def get_float(self, k):
    try:
      return float(FakeParams.store.get(self._k(k)))
    except (TypeError, ValueError):
      return 0.0

  def put(self, k, v):
    FakeParams.store[self._k(k)] = v

  def put_bool(self, k, v):
    FakeParams.store[self._k(k)] = "1" if v else "0"

  def remove(self, k):
    FakeParams.store.pop(self._k(k), None)


_stub("cereal", car=types.SimpleNamespace(CarState=None),
      log=types.SimpleNamespace(DeviceState=types.SimpleNamespace(NetworkType=types.SimpleNamespace(wifi=1))))
_stub("cereal.messaging")
_stub("openpilot.common.params", Params=FakeParams)
_stub("openpilot.common.realtime", Ratekeeper=object)
_stub("openpilot.common.swaglog", cloudlog=types.SimpleNamespace(exception=lambda *a, **k: None, info=lambda *a, **k: None,
                                                                 warning=lambda *a, **k: None))
_stub("openpilot.selfdrive.controls.lib.alertmanager", set_offroad_alert=lambda *a, **k: None)

from openpilot.selfdrive.frogpilot.functions import maintenance as mt  # noqa: E402
from openpilot.selfdrive.frogpilot.functions import smart_ecod  # noqa: E402
from openpilot.selfdrive.frogpilot.functions import serviced  # noqa: E402
from openpilot.selfdrive.frogpilot.functions.rain_auto import RainAuto  # noqa: E402


class FakeSM:
  def __init__(self):
    self.updated = {"wideRoadCameraState": False}


def extras(rain_on=True):
  return {"temp": mt.OutsideTemp(None), "temp_save": 0.0, "temp_shown": None, "rain": RainAuto(), "rain_on": rain_on, "rain_mode": False,
          "wiper": False, "wiper_t": -1e9, "light": 100.0, "frame": 0, "mem": FakeParams("/dev/shm/params")}


class TestOutsideTemp(unittest.TestCase):
  def test_bytes(self):
    self.assertAlmostEqual(mt.outside_temp_from_bytes(0x5d, 0x5d, 0x5d, 0x5d), 6.5)
    self.assertIsNone(mt.outside_temp_from_bytes(0x5d, 0x5c, 0x5d, 0x5d))
    self.assertIsNone(mt.outside_temp_from_bytes(0, 0, 0, 0))

  def test_same_smoothing_as_before(self):
    t = mt.OutsideTemp(None)
    t.update(1000.0, 10.0, 1000.0 - 100)          # inside the 5-minute sun-soak window: ignored
    self.assertIsNone(t.c)
    t.update(2000.0, 10.0, 1000.0)                 # first reading taken outright
    self.assertEqual(t.c, 10.0)
    t.update(2001.0, 20.0, 1000.0)                 # then 2% of each new reading
    self.assertAlmostEqual(t.c, 10.2)
    self.assertAlmostEqual(mt.OutsideTemp(t.to_json()).c, 10.2)
    self.assertIsNone(t.current(2001.0 + mt.OUTSIDE_TEMP_MAX_AGE + 1))


class TestSmartEcodExtras(unittest.TestCase):
  def setUp(self):
    FakeParams.store = {}
    self.params = FakeParams()

  def test_temp_saved_for_others(self):
    ex = extras(rain_on=False)
    vl = {smart_ecod.TEMP_MSG: {"OutsideTempB3": 0x5d, "OutsideTempB4": 0x5d, "OutsideTempB6": 0x5d, "OutsideTempB7": 0x5d}}
    with mock.patch.object(smart_ecod.time, "time", return_value=100000.0):
      smart_ecod.update_extras(self.params, ex, 1000.0, 0.0, {smart_ecod.TEMP_ADDR}, vl, FakeSM())
    self.assertEqual(FakeParams.store[("/dev/shm/params", "OutsideTempC")], "6.5")
    self.assertEqual(FakeParams.store[("/dev/shm/params", "OutsideTempNow")], "6.5")   # what the screen shows
    self.assertIn('"c": 6.5', FakeParams.store[("", "OutsideTempLast")])

  def test_rain_mode_turns_on_after_30s_of_wipers_in_daylight(self):
    ex = extras()
    vl = {smart_ecod.WIPER_MSG: {"HeadlightsWanted": 1}}
    now = 0.0
    for _ in range(smart_ecod.RATE_HZ * 32):
      now += 1.0 / smart_ecod.RATE_HZ
      smart_ecod.update_extras(self.params, ex, now, 0.0, {smart_ecod.WIPER_ADDR}, vl, FakeSM())
    self.assertEqual(FakeParams.store.get(("", "RainMode")), "1")
    self.assertEqual(FakeParams.store.get(("/dev/shm/params", "RainModeAuto")), "1")

  def test_rain_mode_left_alone_when_switched_off(self):
    ex = extras(rain_on=False)
    vl = {smart_ecod.WIPER_MSG: {"HeadlightsWanted": 1}}
    for i in range(smart_ecod.RATE_HZ * 40):
      smart_ecod.update_extras(self.params, ex, i / smart_ecod.RATE_HZ, 0.0, {smart_ecod.WIPER_ADDR}, vl, FakeSM())
    self.assertIsNone(FakeParams.store.get(("", "RainMode")))

  def test_errors_never_escape(self):
    smart_ecod.update_extras(self.params, None, 0.0, 0.0, set(), {}, FakeSM())   # must not raise


class TestServiced(unittest.TestCase):
  def test_one_failing_part_does_not_stop_others(self):
    class Bad:
      def step(self):
        raise RuntimeError("boom")
    serviced.safe_step(Bad(), "bad")   # must not raise


if __name__ == "__main__":
  unittest.main()
