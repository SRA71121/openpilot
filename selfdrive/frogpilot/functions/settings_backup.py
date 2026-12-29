"""
Smart Eco fork: save steering tune changes to the reset-proof backup right away (Dec 19 2026).

The backup in /persist/comma/params was only written at a normal boot, so a Steer Ratio or Steering Friction change
made after the last boot was lost if the comma was factory reset before rebooting. Runs in serviced every 10 s;
writes only when a value actually changed.
"""
from typing import Dict, Optional

KEYS = ("SteerRatio", "SteerRatioStock", "SteeringFriction", "NightSteeringFriction", "NightCurveEntry", "Battery12VCorrection")


class SettingsBackup:
  def __init__(self, params=None, storage=None):
    if params is None:
      from openpilot.common.params import Params
      params, storage = Params(), Params("/persist/comma/params")
    self.params = params
    self.storage = storage
    self.saved: Dict[str, Optional[bytes]] = {}

  def step(self):
    for k in KEYS:
      v = self.params.get(k)
      if v is None or v == self.saved.get(k):
        continue
      if self.storage.get(k) != v:
        self.storage.put(k, v)
      self.saved[k] = v
