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
from openpilot.selfdrive.frogpilot.functions import auto_tune as at
from openpilot.selfdrive.frogpilot.functions import maintenance as mt
from openpilot.selfdrive.frogpilot.functions.smart_eco import read_season_bands, season_for_month, season_param_prefix, seasonal_bands
from openpilot.selfdrive.frogpilot.functions.smart_eco_12v import current_install_t
from openpilot.selfdrive.frogpilot.functions.tire_watch import NOTE_S

CFG_KEYS = ["MaintEnabled", "MaintTireRotInterval", "MaintTireRotCustom", "MaintCabinCustom", "MaintPressureWeeks", "MaintCabinInterval", "MaintBrakeFluidYears",
            "MaintWipersMonths", "MaintLugTorque", "MaintPressureTarget", "MaintTireMaxPsi", "MaintPlacardPsi", "MaintWindshieldMonths",
            "WindshieldHazy", "MaintBrakeCleanMonths", "SmartEcoCruise"] + list(mt.ITEM_PARAM.values())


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
    self.last_clean = None
    self.note_until = 0.0
    self.drive_t = time.time()
    self.tune_pub = None
    self.toggles_flag = False
    self.started_prev = False
    self.dirty = True
    self.tick = 0

  def read_km(self):
    """The distance count (car's odometer when it's there, else the comma's), and whether the service history changed."""
    self.comma_km = float(self.params.get("FrogPilotKilometers", encoding="utf8") or self.comma_km)
    return mt.sync_car(self.state, self.comma_km, mt.parse_car_odometer(self.params.get("CarOdometer", encoding="utf8")))

  def step_auto_tune(self, action, now):
    """Auto-Tune's settings side: start, stop, results, use and put back. The measuring is in smart_ecod."""
    params, params_memory = self.params, self.params_memory
    if self.toggles_flag:            # one second is enough for the planner to have re-read the settings
      params_memory.put_bool("FrogPilotTogglesUpdated", False)
      self.toggles_flag = False
    if not action and self.tick % 5:
      return
    raw = params.get("AutoTuneRun", encoding="utf8")
    run, data = at._loads(raw), at._loads(params.get("AutoTuneData", encoding="utf8"))
    month = time.localtime(now).tm_mon
    season = season_for_month(month)
    old = read_season_bands(params.get_float, month)
    temp_c, odo = self.cfg.get("outside_c"), mt.odometer(self.state, self.km)
    temp_f = mt.c_to_f(temp_c) if temp_c is not None else None
    if action:
      new, bands, to = at.handle(action, run, data, now, old, season, temp_f, odo)
      if bands:
        prefix = season_param_prefix(to)
        for i, (lo, hi) in enumerate(bands, start=1):
          params.put(f"{prefix}{i}Min", f"{lo:g}")
          params.put(f"{prefix}{i}Max", f"{hi:g}")
        params_memory.put_bool("FrogPilotTogglesUpdated", True)
        self.toggles_flag = True
        old = read_season_bands(params.get_float, month)
      if action == "start":
        params.remove("AutoTuneData")
        data = {}
    else:
      new = at.finish(run, data, now, old, seasonal_bands(season), season, temp_f, odo)
    if new != run:
      params.put("AutoTuneRun", json.dumps(new))
    params_memory.put_bool("AutoTuneActive", bool(new.get("active")))
    pub = json.dumps(at.status(new, data, old))
    if pub != self.tune_pub:
      params_memory.put("AutoTuneStatus", pub)
      self.tune_pub = pub

  def step(self):
    params, params_memory = self.params, self.params_memory
    self.sm.update(0)
    now = time.time()
    started = self.sm["deviceState"].started if self.sm.seen["deviceState"] else False
    if started and not self.started_prev:
      mt.new_drive(self.state)
      self.drive_t = now
      self.dirty = True
    elif self.started_prev and not started:
      self.dirty = mt.drive_ended(self.state, now) or self.dirty
    self.started_prev = started

    if self.tick % 10 == 0:
      self.km, changed = self.read_km()
      self.dirty = self.dirty or changed
      self.cfg = read_cfg(params)
      self.outside = mt.OutsideTemp(params.get("OutsideTempLast", encoding="utf8"))   # kept by smart_ecod
    self.cfg["outside_c"] = self.outside.current(now)

    action = params_memory.get("MaintAction", encoding="utf8")
    tune = ""
    if action:
      params_memory.remove("MaintAction")
      if action.startswith("tune:"):
        tune, action = action[5:], ""
    if action:
      if mt.apply_action(self.state, action, now, self.km, self.cfg.get("outside_c")):
        self.dirty = True
        if action == "done:windshield":
          params.put("WindshieldCleanedDay", time.strftime("%Y-%m-%d"))
          params.put_bool("WindshieldHazy", False)
          self.cfg = read_cfg(params)
          self.cfg["outside_c"] = self.outside.current(now)
        cloudlog.info(f"maintenanced: {action}")

    try:
      self.step_auto_tune(tune, now)
    except Exception:
      cloudlog.exception("maintenanced: auto-tune failed")

    changed, finished = mt.clean_presses(self.state, params_memory.get("BrakePresses", encoding="utf8"), now, self.km)
    self.dirty = self.dirty or changed
    if finished:
      params_memory.put_bool("BrakeCleanDone", True)          # the alert on the driving screen (controlsd)
      params_memory.put("PhoneNotifyNote", "Monthly brake clean complete|" + mt.clean_text(self.state["clean_log"][-1]) + "\nReady to move forward.")
      cloudlog.info("maintenanced: brake clean complete")
    changed, note = mt.tire_reading(self.state, self.cfg, params_memory.get("CarTires", encoding="utf8"), now, self.km,
                                    self.outside.c if self.outside.t > self.drive_t else None)
    self.dirty = self.dirty or changed
    if note:                           # one line at the bottom of the driving screen; the card waits for Park
      params_memory.put("TireNote", note)
      self.note_until = now + NOTE_S
    elif self.note_until and now > self.note_until:
      params_memory.put("TireNote", "")
      self.note_until = 0.0

    live = mt.clean_live(self.state, self.cfg)
    if live != self.last_clean:
      params_memory.put("BrakeClean", live)
      self.last_clean = live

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
