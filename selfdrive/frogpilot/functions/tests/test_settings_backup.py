import unittest

from openpilot.selfdrive.frogpilot.functions.settings_backup import SettingsBackup


class FakeParams:
  def __init__(self, d=None):
    self.d = dict(d or {})
    self.writes = 0

  def get(self, k):
    return self.d.get(k)

  def put(self, k, v):
    self.d[k] = v
    self.writes += 1


class TestSettingsBackup(unittest.TestCase):
  def test_change_is_saved(self):
    p = FakeParams({"SteerRatio": b"17.8", "SteeringFriction": b"0.12"})
    s = FakeParams({"SteerRatio": b"17.8", "SteeringFriction": b"0.12"})
    b = SettingsBackup(p, s)
    b.step()
    self.assertEqual(s.writes, 0)          # already matched: nothing written
    p.d["SteeringFriction"] = b"0.13"
    b.step()
    self.assertEqual(s.d["SteeringFriction"], b"0.13")
    b.step()
    self.assertEqual(s.writes, 1)          # no repeat writes

  def test_missing_values_ignored(self):
    s = FakeParams()
    SettingsBackup(FakeParams(), s).step()
    self.assertEqual(s.writes, 0)


if __name__ == "__main__":
  unittest.main()
