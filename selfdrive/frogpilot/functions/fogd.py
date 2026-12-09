#!/usr/bin/env python3
"""fogd - Smart Eco fork: watches the road camera thumbnail for a fogged/obstructed windshield (see windshield_fog.py)."""
import io
import time

import cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.frogpilot.functions.windshield_fog import FogCheck, view_score, mean_brightness
from openpilot.selfdrive.frogpilot.functions.haze_trend import HazeTrend

SAVE_EVERY_S = 300.0


def main():
  try:
    from PIL import Image
  except ImportError:
    cloudlog.error("fogd: PIL not available, windshield check off")
    return

  params = Params()
  params_memory = Params("/dev/shm/params")
  params_memory.put_bool("WindshieldFogged", False)
  sm = messaging.SubMaster(["thumbnail"])
  check = FogCheck()
  shown = False
  haze = HazeTrend.load()
  last_save = time.monotonic()
  last_check = 0.0

  while True:
    sm.update(1000)
    if not sm.updated["thumbnail"]:
      continue
    try:
      img = Image.open(io.BytesIO(sm["thumbnail"].thumbnail))
      edge, floor = view_score(img)
      bright = mean_brightness(img)
    except Exception:
      cloudlog.exception("fogd: bad thumbnail")
      continue
    fogged = check.update(edge, floor)
    if fogged != shown:
      shown = fogged
      params_memory.put_bool("WindshieldFogged", fogged)
      cloudlog.warning(f"fogd: windshield {'obstructed' if fogged else 'clear'} (edge {edge:.2f}, floor {floor})")

    # slow haze trend (one score per day, daytime frames only)
    try:
      haze.add(time.strftime("%Y-%m-%d"), edge, bright, fogged)
      now = time.monotonic()
      if now - last_check > 60.0:
        last_check = now
        cleaned = params.get("WindshieldCleanedDay", encoding="utf8")
        if cleaned and cleaned != haze.cleaned:
          haze.mark_cleaned(cleaned)
        hazy = haze.evaluate()
        if hazy != params.get_bool("WindshieldHazy"):
          params.put_bool("WindshieldHazy", hazy)
          cloudlog.warning(f"fogd: windshield {'hazy' if hazy else 'haze cleared'}")
      if now - last_save > SAVE_EVERY_S:
        last_save = now
        haze.save()
    except Exception:
      cloudlog.exception("fogd: haze trend failed")


if __name__ == "__main__":
  main()
