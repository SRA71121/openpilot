"""Listening Test: one parked minute on the OBD2 port. Bytes are from the Dec 26, 2026, 7:46 PM start."""
import sys
import types
import unittest

from test_consolidation import FakeParams, smart_ecod
from openpilot.selfdrive.frogpilot.functions.listen_test import ListenTest, tire_psi

TIRES = bytes.fromhex("24243f403f3f")
PACK = bytes.fromhex("033ff6c49000")


class FakeParser:
  """Decodes like the dbc says, from (address, bytes) pairs."""
  def __init__(self, dbc, messages, bus):
    assert (dbc, bus) == ("smart_eco_gm", 1)
    self.vl = {name: {} for name, _ in messages}

  def update_strings(self, msgs):
    for a, d in msgs:
      if a == smart_ecod.TIRE_ADDR:
        self.vl[smart_ecod.TIRE_MSG] = dict(zip(("TireLF", "TireLR", "TireRF", "TireRR"), d[2:6]))
      if a == smart_ecod.HV_ADDR:
        i = (d[1] & 31) << 8 | d[2]
        self.vl[smart_ecod.HV_MSG] = {"HVBatteryVoltage": (d[3] << 4 | d[4] >> 4) * 0.125,
                                      "HVBatteryCurrent": (i - 8192 if i & 4096 else i) * 0.15}
    return {a for a, _ in msgs}


class TestListenTest(unittest.TestCase):
  def setUp(self):
    FakeParams.store = {}
    self.params, self.mem = FakeParams(), FakeParams("/dev/shm/params")
    self.ex = {"mem": self.mem, "listen": ListenTest(0.0), "obd_parser": None}
    self.before = {k: sys.modules.get(k) for k in ("opendbc", "opendbc.can", "opendbc.can.parser")}
    sys.modules.update({"opendbc": types.ModuleType("opendbc"), "opendbc.can": types.ModuleType("opendbc.can"),
                        "opendbc.can.parser": types.SimpleNamespace(CANParser=FakeParser)})

  def tearDown(self):
    for k, v in self.before.items():
      sys.modules.pop(k, None)
      if v is not None:
        sys.modules[k] = v

  def drive(self, t0, t1, heard=lambda t: [], parked=lambda t: True):
    on = []
    for i in range(int(t0 * 20), int(t1 * 20)):
      t = i / 20
      msgs = heard(t) if self.mem.get_bool("ObdListen") else []
      smart_ecod.step_listen_test(self.params, self.ex, t, i % 100 == 0, msgs, parked(t))
      if self.mem.get_bool("ObdListen"):
        on.append(t)
    return on

  @staticmethod
  def car(t):
    return ([(smart_ecod.HV_ADDR, PACK)] if round(t * 20) % 2 == 0 else []) + ([(smart_ecod.TIRE_ADDR, TIRES)] if round(t * 20) % 40 == 0 else [])

  def test_quiet_until_asked(self):
    self.assertEqual(self.drive(0, 200, self.car), [])
    self.assertIsNone(self.params.get("ListenTestReport"))

  def test_one_minute_then_off(self):
    self.mem.put_bool("ListenTestRequest", True)
    on = self.drive(0, 200, self.car)
    self.assertGreater(on[0], 20.0)                                    # not during startup
    self.assertAlmostEqual(on[-1] - on[0], 60.0, delta=0.2)
    self.assertFalse(self.mem.get_bool("ListenTestRequest"))
    text = self.params.get("ListenTestReport")
    for want in ("Heard the car in 60 of 60 seconds", "Left front: 37", "Left rear: 37", "Right rear: 37", "Battery: 393 V, using 0.6 kW"):
      self.assertIn(want, text)

  def test_heard_only_at_first(self):
    self.mem.put_bool("ListenTestRequest", True)
    self.drive(0, 200, lambda t: self.car(t) if t < 35 else [])
    self.assertRegex(self.params.get("ListenTestReport"), r"Heard the car in 1\d of 60 seconds")

  def test_nothing_heard(self):
    self.mem.put_bool("ListenTestRequest", True)
    self.drive(0, 200)
    self.assertIn("Nothing came through", self.params.get("ListenTestReport"))

  def test_stops_when_the_car_leaves_park(self):
    self.mem.put_bool("ListenTestRequest", True)
    on = self.drive(0, 200, self.car, lambda t: t < 40)
    self.assertLess(on[-1], 40.1)
    self.assertIn("left Park", self.params.get("ListenTestReport"))

  def test_never_starts_while_driving(self):
    self.mem.put_bool("ListenTestRequest", True)
    self.assertEqual(self.drive(0, 200, self.car, lambda t: False), [])

  def test_a_failure_switches_it_back(self):
    self.mem.put_bool("ListenTestRequest", True)
    self.drive(0, 30, self.car)
    self.ex["obd_parser"] = None                                       # the parser dies halfway through
    self.drive(30, 32, self.car)
    self.assertFalse(self.mem.get_bool("ObdListen"))
    self.assertFalse(self.ex["listen"].active)

  def test_tire_decoding(self):
    self.assertEqual([round(tire_psi(r)) for r in (63, 64, 65)], [37, 37, 38])
    self.assertIsNone(tire_psi(0))
    self.assertIsNone(tire_psi(255))


if __name__ == "__main__":
  unittest.main()
