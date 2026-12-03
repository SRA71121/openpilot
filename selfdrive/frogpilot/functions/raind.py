#!/usr/bin/env python3
"""raind - Smart Eco fork: turns rain mode on/off automatically from the wipers in daylight (see rain_auto.py)."""
import time

import cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.selfdrive.frogpilot.functions.rain_auto import RainAuto, WIPER_BIT, wiper_bit

STALE_S = 60.0  # treat the signal as off if it hasn't been seen in this long


def main():
  params = Params()
  params_memory = Params("/dev/shm/params")
  can_sock = messaging.sub_sock("can", conflate=False)
  sm = messaging.SubMaster(["wideRoadCameraState"])
  auto = RainAuto()
  addr = WIPER_BIT[0]

  bit_on = False
  last_seen = 0.0
  light = 100.0
  frame = 0
  rain_mode = params.get_bool("RainMode")
  rk = Ratekeeper(5.0, print_delay_threshold=None)

  while True:
    for msg in messaging.drain_sock(can_sock):
      for c in msg.can:
        if c.address == addr and c.src == 0:
          bit_on = wiper_bit(c.dat)
          last_seen = time.monotonic()
    if time.monotonic() - last_seen > STALE_S:
      bit_on = False

    sm.update(0)
    if sm.updated["wideRoadCameraState"]:
      cs = sm["wideRoadCameraState"]
      scale = 6.0 if str(cs.sensor) == "ar0231" else 1.0
      light = max(100.0 - scale * cs.exposureValPercent, 0.0)

    frame += 1
    if frame % 5 == 0:
      rain_mode = params.get_bool("RainMode")  # the button may have changed it

    change, auto_on = auto.update(0.2, bit_on, light, rain_mode)
    if change is not None:
      rain_mode = change
      params.put_bool("RainMode", change)
    params_memory.put_bool("RainModeAuto", auto_on)

    rk.keep_time()


if __name__ == "__main__":
  main()
