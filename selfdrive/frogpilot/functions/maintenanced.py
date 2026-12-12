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
            "MaintWipersMonths", "MaintLugTorque", "MaintPressureTarget", "MaintTireMaxPsi", "MaintPlacardPsi", "MaintWindshieldMonths",
            "WindshieldHazy"] + list(mt.ITEM_PARAM.values())


def read_cfg(params):
  return mt.config_from({k: (params.get(k, encoding="utf8") or "") for k in CFG_KEYS})


def main():
  params = Params()
  can_sock = messaging.sub_sock("can", conflate=False)
  outside_c, outside_t = None, 0.0   # smoothed outside temperature (C) and when it was last read from the car
  try:
    last = json.loads(params.get("OutsideTempLast", encoding="utf8") or "null")
    if last:
      outside_c, outside_t = float(last["c"]), float(last["t"])
  except (ValueError, TypeError, KeyError):
    pass
  last_temp_save = 0.0
  started_t = 0.0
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
      started_t = now
    started_prev = started

    # Outside air temperature from the car (only while it's on); smoothed so a heat-soaked first reading doesn't count much
    for msg in messaging.drain_sock(can_sock):
      for c in msg.can:
        if c.src == 0 and c.address == mt.OUTSIDE_TEMP_ADDR and started and now - started_t > mt.OUTSIDE_TEMP_SETTLE_S:
          t = mt.outside_temp_c(bytes(c.dat))
          if t is not None:
            fresh = outside_c is None or now - outside_t > 600
            outside_c = t if fresh else outside_c + 0.02 * (t - outside_c)
            outside_t = now
    if started and outside_c is not None and now - last_temp_save > 60:
      last_temp_save = now
      params.put("OutsideTempLast", json.dumps({"c": round(outside_c, 1), "t": int(outside_t)}))
      params_memory.put("OutsideTempC", f"{outside_c:.1f}")

    if tick % 10 == 0:
      km = float(params.get("FrogPilotKilometers", encoding="utf8") or km)
      cfg = read_cfg(params)
    cfg["outside_c"] = outside_c if (outside_c is not None and now - outside_t < mt.OUTSIDE_TEMP_MAX_AGE) else None

    action = params_memory.get("MaintAction", encoding="utf8")
    if action:
      params_memory.remove("MaintAction")
      if mt.apply_action(state, action, now, km, cfg.get("outside_c")):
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
