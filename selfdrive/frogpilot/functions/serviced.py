#!/usr/bin/env python3
"""
serviced - Smart Eco fork: one process for the service side (Dec 18 2026), replacing three.

  Maintenance reminders (maintenanced.Maintenance)   every second, always
  12V battery monitor  (battery12vd.Battery12V)      every second, while "12V Battery Monitor" is on
  Phone notifications  (phone_notifyd.PhoneNotify)   every 5 seconds, in its own thread so a slow send
                                                     never holds up the other two
  Settings backup      (settings_backup)             every 10 seconds: Steer Ratio / Friction changes saved
                                                     to /persist right away so a factory reset keeps them

Each part does exactly what its old process did. If one part hits an error it's logged and that part carries on
next time; the others aren't affected. Commands nothing on the car.
"""
import signal
import threading
import time

from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.frogpilot.functions.battery12vd import Battery12V
from openpilot.selfdrive.frogpilot.functions.maintenanced import Maintenance
from openpilot.selfdrive.frogpilot.functions.phone_notifyd import PhoneNotify
from openpilot.selfdrive.frogpilot.functions.settings_backup import SettingsBackup

PHONE_PERIOD_S = 5.0
MONITOR_CHECK_S = 10.0


def safe_step(part, name):
  try:
    part.step()
  except Exception:
    cloudlog.exception(f"serviced: {name} step failed")


def phone_thread(stop: threading.Event):
  phone = None
  while not stop.is_set():
    try:
      if phone is None:
        phone = PhoneNotify()
      phone.step()
    except Exception:
      cloudlog.exception("serviced: phone notifications step failed")
    stop.wait(PHONE_PERIOD_S)


def main():
  params = Params()
  stop = threading.Event()

  def _stop(*_):
    raise SystemExit
  signal.signal(signal.SIGTERM, _stop)

  threading.Thread(target=phone_thread, args=(stop,), daemon=True, name="phone_notify").start()

  maint = Maintenance()
  backup = SettingsBackup()
  battery = None
  monitor_on = None
  last_check = -1e9
  rk = Ratekeeper(1.0, print_delay_threshold=None)
  try:
    while True:
      now = time.monotonic()
      if now - last_check >= MONITOR_CHECK_S:
        last_check = now
        monitor_on = params.get_bool("Battery12VMonitor")
        safe_step(backup, "settings backup")   # Steer Ratio / Friction changes saved to the reset-proof backup
        if monitor_on and battery is None:
          try:
            battery = Battery12V()
          except Exception:
            cloudlog.exception("serviced: 12V monitor start failed")
        elif not monitor_on and battery is not None:
          battery.close()   # saves, as the old process did when it was stopped
          battery = None

      safe_step(maint, "maintenance")
      if battery is not None:
        safe_step(battery, "12V monitor")
      rk.keep_time()
  finally:
    stop.set()
    if battery is not None:
      battery.close()


if __name__ == "__main__":
  main()
