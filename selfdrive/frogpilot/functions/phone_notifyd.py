#!/usr/bin/env python3
"""
phone_notifyd - Smart Eco phone notifications (see phone_notify.py).

Reads the maintenance reminders (MaintReminders) and the 12V home-screen alerts, and sends one ntfy push
notification per new reminder to the channel set in Settings, Service, Phone notifications.
"""
import json
import time
import urllib.request

from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.frogpilot.functions import phone_notify as pn

SERVER = "https://ntfy.sh"
TIMEOUT_S = 15


def send(channel: str, title: str, body: str) -> bool:
  parts = pn.split_body(body)
  for i, part in enumerate(parts):
    t = title if len(parts) == 1 else f"{title} ({i + 1} of {len(parts)})"
    if not send_one(channel, t, part):
      return False
  return True


def send_one(channel: str, title: str, body: str) -> bool:
  data = json.dumps({"topic": channel, "title": title, "message": body, "tags": ["car"]}).encode()
  req = urllib.request.Request(SERVER, data=data, method="POST", headers={"Content-Type": "application/json"})
  try:
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
      return 200 <= r.status < 300
  except Exception:
    return False


def main():
  params = Params()
  params_memory = Params("/dev/shm/params")
  notifier = pn.Notifier.load()
  rk = Ratekeeper(0.2, print_delay_threshold=None)   # every 5 s
  last_status = None
  last_sent = ""

  while True:
    now = time.time()
    enabled = params.getBool("PhoneNotify")
    channel = pn.clean_channel(params.get("PhoneNotifyChannel", encoding="utf8") or "")

    try:
      cards = json.loads(params_memory.get("MaintReminders", encoding="utf8") or "[]")
    except ValueError:
      cards = []
    alerts_on = [name for name in pn.BATTERY_ALERTS if params.get(name)]
    guides = {pn.CHARGING: params_memory.get("BatteryGuideChargingText", encoding="utf8") or "",
              pn.LOAD_TEST: params_memory.get("BatteryGuideLoadTestText", encoding="utf8") or ""}
    changed = notifier.update(now, pn.active_reminders(cards, alerts_on, guides))

    kind = params_memory.get("PhoneNotifySendGuide", encoding="utf8")
    if kind:
      params_memory.remove("PhoneNotifySendGuide")
      notifier.add_guide(now, kind, guides.get(kind, ""))
      changed = True

    if params_memory.get_bool("PhoneNotifyTest"):
      params_memory.put_bool("PhoneNotifyTest", False)
      notifier.add_test(now)
      changed = True

    msg = notifier.due_to_send(now) if (enabled and channel) else None
    if msg is not None:
      ok = send(channel, msg["title"], msg["body"])
      notifier.result(now, ok)
      if ok:
        notifier.gave_up = ""
        last_sent = f"Last sent {time.strftime('%b %-d, %-I:%M %p')}: {msg['title']}"
        cloudlog.info(f"phone_notifyd: sent {msg['key']}")
      changed = True

    if not enabled:
      status = "Off"
    elif not channel:
      status = "Tap Set Up to choose a channel"
    elif notifier.gave_up and not notifier.queue:
      status = f"Channel {channel} \u00B7 couldn't send after 30 tries: {notifier.gave_up}"
    elif notifier.queue:
      status = f"Channel {channel} · waiting for internet ({len(notifier.queue)} to send)"
    else:
      status = f"Channel {channel}" + (f" · {last_sent}" if last_sent else "")
    if status != last_status:
      params_memory.put("PhoneNotifyStatus", status)
      last_status = status

    if changed:
      try:
        notifier.save()
      except Exception:
        cloudlog.exception("phone_notifyd: save failed")
    rk.keep_time()


if __name__ == "__main__":
  main()
