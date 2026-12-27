import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pack_test as pt
from test_car_codes import FakeParams


def car(answers, bus_ok=1, sent=None):
  """A stand-in car: {pid: bytes} answered on one connection only."""
  class Q:
    def __init__(self, sendcan, logcan, bus, addrs, request, response, **kw):
      self.bus, self.addrs, self.request, self.response = bus, addrs, request[0], response[0]
      if sent is not None:
        sent.append((bus, addrs[0], self.request))

    def get_data(self, timeout, total_timeout):
      pid = int.from_bytes(self.request[1:3], "big")
      return {(self.addrs[0], None): answers[pid]} if self.bus == bus_ok and pid in answers else {}
  return Q


GOOD = {pt.CHARGE: bytes([201]), pt.CAPACITY: (18640).to_bytes(2, "big"), pt.VOLTS: (720).to_bytes(2, "big"), pt.TEMP: bytes([56])}


class TestPackTest(unittest.TestCase):
  def run_it(self, q, mux=lambda *a: None):
    p = FakeParams({"PackTestRequest": True})
    pt.run_requested_test(p, None, None, mux, q)
    self.assertNotIn("PackTestRequest", p.d)          # one tap, one try, even if it fails
    return p.d["PackTestReport"]

  def test_good_answers(self):
    text = self.run_it(car(GOOD))
    for want in ("Charge level: 79%", "186.4 Ah, about 65.2 kWh when full", "In the battery now: about 51.7 kWh", "374 V", "61\u00B0F",
                 "OBD2 port", "8334=c9"):
      self.assertIn(want, text)

  def test_camera_connector_and_old_capacity(self):
    text = self.run_it(car({pt.CAPACITY_OLD: (1600).to_bytes(2, "big")}, bus_ok=0))
    self.assertIn("160.0 Ah", text)
    self.assertIn("camera connector", text)
    self.assertIn("Charge level: no answer", text)
    self.assertNotIn("In the battery now", text)

  def test_no_answer_and_nonsense(self):
    self.assertIn("didn't answer", self.run_it(car({})))
    text = self.run_it(car({pt.CHARGE: b"", pt.CAPACITY: b"\x00\x00"}))
    self.assertEqual(text.count("answer didn't make sense"), 2)

  def test_errors_are_reported_not_raised(self):
    def boom(*a):
      raise RuntimeError("no panda")
    self.assertIn("no panda", self.run_it(car(GOOD), boom))

  def test_only_reads_the_battery_module(self):
    sent = []
    self.run_it(car({}, sent=sent))
    self.assertTrue(all(addr == 0x7E4 and req[0] == 0x22 and len(req) == 3 for _, addr, req in sent))

  def test_quiet_without_a_request(self):
    p, called = FakeParams(), []
    pt.run_requested_test(p, None, None, lambda *a: called.append(a), car(GOOD))
    self.assertEqual((called, p.d), ([], {}))


if __name__ == "__main__":
  unittest.main()
