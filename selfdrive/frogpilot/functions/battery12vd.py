#!/usr/bin/env python3
"""
battery12vd - Smart Eco 12V battery health.

Runs whenever the comma is on and Smart Eco is enabled. While parked it keeps the latest
12V reading as the parking session's candidate (saved every few minutes so it survives the
comma shutting itself off); when the next drive starts, that last reading is recorded.
Your Device Shutdown Timer therefore sets how long the battery has rested.
Reads only peripheralState and deviceState. Commands nothing.
Runs inside serviced (with maintenance reminders and phone notifications) since Dec 18 2026.
Shows an offroad alert when the latest trusted reading is below "SmartEco12VWarn".
Also runs the 6-Hour 12V Test (rest_12v.py), which replaced the old daily 2-hour parked test.
"""
import json
import signal
import time

import cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.controls.lib.alertmanager import set_offroad_alert
from openpilot.selfdrive.frogpilot.functions.smart_eco_12v import Battery12VLog, STATUS_LOW, STATUS_REPEAT, STATUS_COLD, \
                                                                 add_install, current_install_t
from openpilot.selfdrive.frogpilot.functions import battery_type
from openpilot.selfdrive.frogpilot.functions import maintenance as mt
from openpilot.selfdrive.frogpilot.functions.correction_12v import Correction12V
from openpilot.selfdrive.frogpilot.functions.rest_12v import RestTest, WATCH, LOAD_TEST, IDLE, status_line, meaning_line, verdict_color, recharge_due

ALERT = "Offroad_SmartEco12VLow"
ALERT_REPEAT = "Offroad_SmartEco12VRepeat"
ALERT_COLD = "Offroad_SmartEco12VCold"
STATUS_PARAM = "SmartEco12VStatus"   # read by controlsd for the banner at car start
BANNER_PARAM = "SmartEco12VBanner"   # which low reading that banner is about; controlsd shows each one once
ALERT_DUE = "Offroad_Rest12VDue"
ALERT_WATCH = "Offroad_Rest12VWatch"
ALERT_LOAD = "Offroad_Rest12VLoadTest"
ALERT_RECHARGE = "Offroad_Rest12VRecharge"
ALERT_CHARGE_TONIGHT = "Offroad_Rest12VChargeTonight"
CORR_PARAM = "Battery12VCorrection"   # {"v": volts added to every reading, "t": when it changed}
METER_PARAM = "Battery12VMeter"       # memory, from Settings: the meter reading typed in, or "reset"
LIVE_PARAM = "Battery12VLive"         # memory, to Settings: {"text", "problem", "answer"}
TYPE_PARAM = "Battery12VType"         # Settings: 0 lead-acid, 1 LiFePO4
ARM_PARAM = "Rest12VArm"              # written by Settings: "monthly", "warm" or "cancel"
REST_STATUS = "Rest12VStatus"
REST_MEANING = "Rest12VMeaning"
REST_COLOR = "Rest12VColor"
CONFIRM_PARAM = "Rest12VConfirm"      # warm-day test available (after a Watch)
FRESH_BOOT_S = 180.0                  # comma uptime under this at start = it just booted


KM_TO_MI = 0.621371


def odometer_mi(params):
  """The car's own odometer, or the one typed in Service plus the comma's distance since; None if neither. Reads a copy of the
  service history and never saves it."""
  try:
    state = json.loads(params.get("MaintState", encoding="utf8") or "{}") or {}
    comma_km = float(params.get("FrogPilotKilometers", encoding="utf8") or 0.0)
    km, _ = mt.sync_car(state, comma_km, mt.parse_car_odometer(params.get("CarOdometer", encoding="utf8")))
    return mt.odometer(state, km)
  except Exception:
    return None


def uptime_s():
  try:
    with open("/proc/uptime") as f:
      return float(f.read().split()[0])
  except Exception:
    return 1e9


def device_temp_c(ds):
  """Coolest of the comma's internal sensors (closest to the cabin), None if nothing usable."""
  vals = []
  try:
    vals += [float(ds.memoryTempC)]
    vals += [float(x) for x in ds.pmicTempC]
    vals += [float(x) for x in ds.cpuTempC]
  except Exception:
    pass
  vals = [v for v in vals if -40.0 < v < 120.0 and v != 0.0]
  return min(vals) if vals else None
SAVE_EVERY_S = 300.0


class Battery12V:
  """One step per second (see the module notes). close() saves the logs, as the old process did on shutdown."""
  def __init__(self):
    self.params = Params()
    self.log12 = Battery12VLog.load()
    self.sm = messaging.SubMaster(["peripheralState", "deviceState"])
    self.last_save = time.monotonic()
    self.status = self.banner = None
    self.log12.installed_t = current_install_t()
    self.params_memory = Params("/dev/shm/params")
    self.hold = False
    self.params_memory.put_bool("SmartEco12VHold", False)
    self.rest = RestTest.load()
    self.rest.installed_t = self.log12.installed_t
    self.corr = Correction12V(self.params.get(CORR_PARAM, encoding="utf8"))
    self.rest.corr_t = self.corr.t
    self.answer, self.answer_until, self.live = "", 0.0, None
    self.log12.installed_t = self.rest.counts_from
    self.check_restart = uptime_s() < FRESH_BOOT_S   # a test that was running when the comma powered off ends here
    self.rest_shown = None

  def close(self):
    try:
      self.log12.save()
      self.rest.save()
    except Exception:
      pass
    try:
      self.params_memory.put_bool("SmartEco12VHold", False)
    except Exception:
      pass

  def correct(self, wall, now, raw, driving):
    """12V Correction: take a new meter reading from Settings, tell Settings what the comma reads, return the corrected volts."""
    corr, rest = self.corr, self.rest
    corr.feed(now, raw, driving)
    meter = self.params_memory.get(METER_PARAM, encoding="utf8")
    if meter:
      self.params_memory.remove(METER_PARAM)
      before, testing = corr.v, rest.state != IDLE
      changed, self.answer = corr.enter(wall, meter, rest.spec.charge_v)
      self.answer_until = now + 60.0
      if changed:
        self.params.put(CORR_PARAM, corr.to_param())
        rest.corrected(corr.t, corr.v - before)
        self.log12.corrected()
        self.log12.installed_t = rest.counts_from
        self.status = self.rest_shown = None
        self.last_save = 0.0
        if testing:
          self.answer += " The 6-Hour 12V Test was canceled."
    if now > self.answer_until:
      self.answer = ""
    live = json.dumps({"text": corr.text(), "problem": corr.problem(rest.spec.charge_v), "answer": self.answer})
    if live != self.live:
      self.live = live
      self.params_memory.put(LIVE_PARAM, live)
    return corr.apply(raw)

  def step(self):
    params, params_memory, sm, log12, rest = self.params, self.params_memory, self.sm, self.log12, self.rest
    sm.update(0)
    now = time.monotonic()
    # New battery recorded from the comma's settings
    req = params.get("SmartEco12VInstallRequest", encoding="utf8")
    if req:
      params.remove("SmartEco12VInstallRequest")
      try:
        parts = req.split("|")
        add_install(float(parts[0]), parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else "")
        rest.installed_t = current_install_t()
        log12.installed_t = rest.counts_from
        kind = battery_type.from_label(parts[1] if len(parts) > 1 else "")
        if kind is not None and rest.installed_t <= float(parts[0]):   # the battery in the car now, not an old one filled in later
          params.put(TYPE_PARAM, str(kind))
        self.status = None   # re-evaluate warnings for the new battery
        self.rest_shown = None
      except Exception:
        cloudlog.exception("battery12vd: install record failed")

    # Battery Type switch: sets the low warning and starts learning over
    wall = time.time()
    new_warn = rest.set_type(wall, battery_type.parse(params.get(TYPE_PARAM, encoding="utf8")), params.get_float("SmartEco12VWarn") or 12.2)
    if new_warn is not None:
      params.put_float("SmartEco12VWarn", new_warn)
      log12.installed_t = rest.counts_from
      self.status = self.rest_shown = None
      self.last_save = 0.0

    if sm.seen["peripheralState"]:
      driving = bool(sm["deviceState"].started) if sm.seen["deviceState"] else False
      volts = self.correct(wall, now, sm["peripheralState"].voltage / 1000.0, driving)
      temp_c = device_temp_c(sm["deviceState"]) if sm.seen["deviceState"] else None
      n_before = len(log12.readings)
      log12.add(wall, volts, driving, temp_c)
      if len(log12.readings) != n_before:
        self.last_save = 0.0   # a parking session was just recorded: save now

      warn = params.get_float("SmartEco12VWarn") or 12.2
      low_status = log12.status(warn)
      banner = log12.banner_key(warn)
      if banner != self.banner:
        self.banner = banner
        params.put(BANNER_PARAM, banner)
      if low_status != self.status:
        self.status = low_status
        try:
          params.put(STATUS_PARAM, str(low_status))
          set_offroad_alert(ALERT, low_status == STATUS_LOW)
          set_offroad_alert(ALERT_REPEAT, low_status == STATUS_REPEAT)
          set_offroad_alert(ALERT_COLD, low_status == STATUS_COLD)
        except Exception:
          cloudlog.exception("battery12vd: alert failed")

      # 6-Hour 12V Test
      if self.check_restart:
        self.check_restart = False
        if rest.resume_after_restart(wall, warn):
          self.last_save = 0.0
      arm = params.get(ARM_PARAM, encoding="utf8")
      if arm:
        params.remove(ARM_PARAM)
        if arm == "cancel":
          rest.cancel()
        elif arm in ("monthly", "warm") and odometer_mi(params) is not None:   # Settings also checks this
          rest.arm(arm)
        self.last_save = 0.0
      if rest.check_watch_wait(wall):
        self.last_save = 0.0
      prev = (rest.state, len(rest.points))
      try:
        outside_c = float(params_memory.get("OutsideTempC", encoding="utf8") or "nan")   # from smart_ecod, car on only
        outside_c = None if outside_c != outside_c else outside_c
      except ValueError:
        outside_c = None
      if rest.update(wall, volts, driving, temp_c, warn, outside_c) or (rest.state, len(rest.points)) != prev:
        self.last_save = 0.0   # save right away: the comma may power off before the next periodic save
      if rest.state == "running" and rest.odo_mi is None:
        rest.odo_mi = odometer_mi(params)
      new_hold = rest.hold_wanted(wall)
      if new_hold != self.hold:
        self.hold = new_hold
        try:
          params_memory.put_bool("SmartEco12VHold", self.hold)
        except Exception:
          cloudlog.exception("battery12vd: hold flag failed")
      last_verdict = rest.last_valid_verdict()
      recent = [r[1] for r in log12.trusted() if r[0] >= wall - 30 * 86400 and r[0] >= log12.installed_t]
      due = rest.monthly_due(wall, warn, min(recent) if recent else None)
      due_soon = rest.monthly_due(wall + 86400, warn, min(recent) if recent else None)   # due by this time tomorrow
      warm_recheck = rest.warm_recheck_due()
      shown = (status_line(rest), due, rest.confirm_needed, last_verdict, rest.state, due_soon, recharge_due(rest, wall),
               warm_recheck)
      if shown != self.rest_shown:
        self.rest_shown = shown
        try:
          params.put(REST_STATUS, shown[0])
          params.put(REST_MEANING, meaning_line(rest))
          params.put(REST_COLOR, verdict_color(rest))
          params.put_bool(CONFIRM_PARAM, rest.confirm_needed)
          set_offroad_alert(ALERT_DUE, shown[1])
          params.put_bool("Rest12VDue", shown[1])   # the shutoff popup reads this
          params.put_bool("Rest12VDueSoon", shown[5])   # the evening "charge it tonight" reminder reads this
          params.put_bool("Rest12VWarmRecheck", shown[7])   # after a Watch, 32 F+ today: the start/park pop-up offers the recheck
          set_offroad_alert(ALERT_RECHARGE, shown[6])
          set_offroad_alert(ALERT_CHARGE_TONIGHT, shown[5] and not shown[1])   # due tomorrow (the due alert covers today)
          set_offroad_alert(ALERT_WATCH, rest.confirm_needed and last_verdict == WATCH and rest.state == IDLE)
          set_offroad_alert(ALERT_LOAD, last_verdict == LOAD_TEST)
        except Exception:
          cloudlog.exception("battery12vd: rest test status failed")

    if now - self.last_save > SAVE_EVERY_S:
      self.last_save = now
      try:
        log12.save()
        rest.save()
      except Exception:
        cloudlog.exception("battery12vd: save failed")


def main():
  b = Battery12V()

  def _stop(*_):
    raise SystemExit
  signal.signal(signal.SIGTERM, _stop)

  rk = Ratekeeper(1.0, print_delay_threshold=None)
  try:
    while True:
      b.step()
      rk.keep_time()
  finally:
    b.close()


if __name__ == "__main__":
  main()
