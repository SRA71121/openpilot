#!/usr/bin/env python3
"""
maintenanced - Smart Eco maintenance reminders.

Reads the comma's distance counter (FrogPilotKilometers) and the Maintenance settings, keeps the
service history in "MaintState", and publishes what's due for the UI:
  MaintReminders (memory): JSON list of cards for the "Before you drive" screen
  MaintStatus    (memory): JSON dict of one-line statuses for the settings panel
The UI sends button presses back through "MaintAction" (memory). Commands nothing on the car.
"""
import json
import time

import cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.frogpilot.functions import maintenance as mt

CFG_KEYS = ["MaintEnabled", "MaintTireRotInterval", "MaintTireRotCustom", "MaintCabinCustom", "MaintPressureWeeks", "MaintCabinInterval", "MaintBrakeFluidYears",
            "MaintWipersMonths", "MaintLugTorque", "MaintPressureTarget", "MaintWindshieldMonths",
            "WindshieldHazy"] + list(mt.ITEM_PARAM.values())


def read_cfg(params):
  return mt.config_from({k: (params.get(k, encoding="utf8") or "") for k in CFG_KEYS})


def main():
  params = Params()
  params_storage = Params("/persist/comma/params")
  params_memory = Params("/dev/shm/params")
  sm = messaging.SubMaster(["deviceState"])

  km = float(params.get("FrogPilotKilometers", encoding="utf8") or 0.0)
  state = mt.load_state(params.get("MaintState", encoding="utf8"), time.time(), km)
  cfg = read_cfg(params)
  last_pub = None
  started_prev = False
  dirty = True
  tick = 0
  rk = Ratekeeper(1.0, print_delay_threshold=None)

  while True:
    sm.update(0)
    now = time.time()
    started = sm["deviceState"].started if sm.seen["deviceState"] else False
    if started and not started_prev:
      mt.new_drive(state)
      dirty = True
    started_prev = started

    if tick % 10 == 0:
      km = float(params.get("FrogPilotKilometers", encoding="utf8") or km)
      cfg = read_cfg(params)

    action = params_memory.get("MaintAction", encoding="utf8")
    if action:
      params_memory.remove("MaintAction")
      if mt.apply_action(state, action, now, km):
        dirty = True
        if action == "done:windshield":
          params.put("WindshieldCleanedDay", time.strftime("%Y-%m-%d"))
          params.put_bool("WindshieldHazy", False)
          cfg = read_cfg(params)
        cloudlog.info(f"maintenanced: {action}")

    cards = mt.reminders(state, cfg, now, km)
    status = mt.status(state, cfg, now, km)
    pub = (json.dumps(cards), json.dumps(status))
    if pub != last_pub:
      params_memory.put("MaintReminders", pub[0])
      params_memory.put("MaintStatus", pub[1])
      last_pub = pub
      dirty = True   # pending_level may have changed

    if dirty:
      raw = json.dumps(state)
      params.put("MaintState", raw)
      params_storage.put("MaintState", raw)
      dirty = False

    tick += 1
    rk.keep_time()


if __name__ == "__main__":
  main()
