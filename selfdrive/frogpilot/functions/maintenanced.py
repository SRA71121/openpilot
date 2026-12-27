#!/usr/bin/env python3
"""
maintenanced - Smart Eco maintenance reminders.

Reads the car's odometer (CarOdometer, from smart_ecod), the comma's distance counter (FrogPilotKilometers) and the Maintenance settings, keeps the
service history in "MaintState", and publishes what's due for the UI:
  MaintReminders (memory): JSON list of cards for the "Before you drive" screen
  MaintStatus    (memory): JSON dict of one-line statuses for the settings panel
The UI sends button presses back through "MaintAction" (memory). Commands nothing on the car.
Runs inside serviced (with the 12V monitor and phone notifications) since Dec 18 2026.
"""
import json
import time

import cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.frogpilot.functions import maintenance as mt
from openpilot.selfdrive.frogpilot.functions.smart_eco_12v import current_install_t

CFG_KEYS = ["MaintEnabled", "MaintTireRotInterval", "MaintTireRotCustom", "MaintCabinCustom", "MaintPressureWeeks", "MaintCabinInterval", "MaintBrakeFluidYears",
            "MaintWipersMonths", "MaintLugTorque", "MaintPressureTarget", "MaintTireMaxPsi", "MaintPlacardPsi", "MaintWindshieldMonths",
            "WindshieldHazy"] + list(mt.ITEM_PARAM.values())


def read_cfg(params):
  cfg = mt.config_from({k: (params.get(k, encoding="utf8") or "") for k in CFG_KEYS})
  cfg["battery_t"] = current_install_t()   # load tests from before this 12V battery don't count
  return cfg


class Maintenance:
  """One step per second. The outside temperature now comes from smart_ecod (OutsideTempLast); this no longer
  reads the car's messages."""
  def __init__(self):
    self.params = Params()
    self.params_storage = Params("/persist/comma/params")
    self.params_memory = Params("/dev/shm/params")
    self.sm = messaging.SubMaster(["deviceState"])
    self.outside = mt.OutsideTemp(self.params.get("OutsideTempLast", encoding="utf8"))
    self.comma_km = float(self.params.get("FrogPilotKilometers", encoding="utf8") or 0.0)
    self.state = mt.load_state(self.params.get("MaintState", encoding="utf8"), time.time(), self.comma_km)
    self.km = self.read_km()[0]
    self.cfg = read_cfg(self.params)
    self.last_pub = None
    self.started_prev = False
    self.dirty = True
    self.tick = 0

  def read_km(self):
    """The distance count (car's odometer when it's there, else the comma's), and whether the service history changed."""
    self.comma_km = float(self.params.get("FrogPilotKilometers", encoding="utf8") or self.comma_km)
    return mt.sync_car(self.state, self.comma_km, mt.parse_car_odometer(self.params.get("CarOdometer", encoding="utf8")))

  def step(self):
    params, params_memory = self.params, self.params_memory
    self.sm.update(0)
    now = time.time()
    started = self.sm["deviceState"].started if self.sm.seen["deviceState"] else False
    if started and not self.started_prev:
      mt.new_drive(self.state)
      self.dirty = True
    self.started_prev = started

    if self.tick % 10 == 0:
      self.km, changed = self.read_km()
      self.dirty = self.dirty or changed
      self.cfg = read_cfg(params)
      self.outside = mt.OutsideTemp(params.get("OutsideTempLast", encoding="utf8"))   # kept by smart_ecod
    self.cfg["outside_c"] = self.outside.current(now)

    action = params_memory.get("MaintAction", encoding="utf8")
    if action:
      params_memory.remove("MaintAction")
      if mt.apply_action(self.state, action, now, self.km, self.cfg.get("outside_c")):
        self.dirty = True
        if action == "done:windshield":
          params.put("WindshieldCleanedDay", time.strftime("%Y-%m-%d"))
          params.put_bool("WindshieldHazy", False)
          self.cfg = read_cfg(params)
          self.cfg["outside_c"] = self.outside.current(now)
        cloudlog.info(f"maintenanced: {action}")

    cards = mt.reminders(self.state, self.cfg, now, self.km)
    status = mt.status(self.state, self.cfg, now, self.km)
    pub = (json.dumps(cards), json.dumps(status))
    if pub != self.last_pub:
      params_memory.put("MaintReminders", pub[0])
      params_memory.put("MaintStatus", pub[1])
      self.last_pub = pub
      self.dirty = True   # pending_level may have changed

    if self.dirty:
      raw = json.dumps(self.state)
      params.put("MaintState", raw)
      self.params_storage.put("MaintState", raw)
      self.dirty = False

    self.tick += 1


def main():
  m = Maintenance()
  rk = Ratekeeper(1.0, print_delay_threshold=None)
  while True:
    m.step()
    rk.keep_time()


if __name__ == "__main__":
  main()
