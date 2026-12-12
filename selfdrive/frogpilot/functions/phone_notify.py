"""
Smart Eco fork: phone notifications for service reminders.

When a service reminder turns on (a maintenance item comes due, or a 12V battery reminder or result), one push
notification is sent to the owner's phone through ntfy (https://ntfy.sh, a free app; no account needed). The
reminder itself still shows on the comma; the notification only says it's there.

- Each reminder is sent once. It can be sent again only after it has cleared (gone for 10 minutes) and come back.
- If the comma has no internet, the message is retried every minute, up to 30 tries. Then it's dropped and
  not tried again (the reminder is still on the comma's screen).
- A message for a reminder that cleared before it could be sent is dropped.
Pure logic here; phone_notifyd.py does the reading and sending.
"""
import json
import os
import re
from typing import Dict, List, Optional

DATA_PATH = "/data/smart_eco/phone_notify.json"
GONE_S = 10 * 60      # a reminder must be gone this long before it can notify again (alerts blink off at every restart)
RETRY_S = 60
MAX_TRIES = 30   # about 30 minutes of retries, then that message is dropped for good

ON_SCREEN = "Details are on the comma's screen."

# 12V reminders and results (home-screen alerts) -> notification title
BATTERY_ALERTS = {
  "Offroad_Rest12VChargeTonight": "12V battery test due tomorrow: charge the 12V tonight",
  "Offroad_Rest12VDue": "12V battery test due",
  "Offroad_Rest12VRecharge": "12V test done: recharge the 12V with a battery charger",
  "Offroad_Rest12VWatch": "12V battery test result: Watch",
  "Offroad_Rest12VLoadTest": "12V battery: get it load tested",
  "Offroad_SmartEco12VLow": "12V battery is low",
  "Offroad_SmartEco12VCold": "12V battery is low in the cold",
  "Offroad_SmartEco12VDrain": "12V battery dropped while parked",
  "Offroad_SmartEco12VRepeat": "12V battery has been low repeatedly",
}


def maint_key(card: dict) -> str:
  """'Tire rotation due in 1,234 miles' and '...in 1,200 miles' are the same reminder; 'due' and 'overdue' aren't."""
  title = re.sub(r"[\d,.]+", "#", card.get("title", ""))
  return f"maint:{card.get('id', '')}:{title}"


def active_reminders(maint_cards: List[dict], alerts_on: List[str]) -> Dict[str, dict]:
  """Everything that should notify right now: key -> {title, body}."""
  out = {}
  for c in maint_cards:
    if not isinstance(c, dict) or not c.get("title"):
      continue
    out[maint_key(c)] = {"title": c["title"], "body": "Service reminder. " + ON_SCREEN}
  for name in alerts_on:
    if name in BATTERY_ALERTS:
      out["alert:" + name] = {"title": BATTERY_ALERTS[name], "body": "Your car's 12V battery needs your attention. " + ON_SCREEN}
  return out


class Notifier:
  def __init__(self, d: Optional[dict] = None):
    d = d or {}
    self.sent: List[str] = list(d.get("sent", []))
    self.queue: List[dict] = list(d.get("queue", []))
    self.gone_since: Dict[str, float] = {}   # not saved: after a restart everything gets a fresh 10 minutes
    self.next_try = 0.0
    self.gave_up = ""   # title of the last message dropped after 30 tries (for the settings status)

  def update(self, now: float, active: Dict[str, dict]) -> bool:
    """Queue newly active reminders; forget ones that have been gone long enough. Returns True if anything changed."""
    changed = False
    for key, msg in active.items():
      self.gone_since.pop(key, None)
      if key not in self.sent and not any(q["key"] == key for q in self.queue):
        self.queue.append({"key": key, "title": msg["title"], "body": msg["body"], "t": now})
        self.next_try = 0.0
        changed = True
    for key in list(self.sent):
      if key in active:
        continue
      since = self.gone_since.setdefault(key, now)
      if now - since >= GONE_S:
        self.sent.remove(key)
        self.gone_since.pop(key, None)
        changed = True
    keep = [q for q in self.queue if q["key"] in active or q["key"].startswith("test:")]
    if len(keep) != len(self.queue):
      self.queue = keep
      changed = True
    return changed

  def add_test(self, now: float) -> None:
    self.queue.append({"key": f"test:{now:.0f}", "title": "Test from your comma",
                       "body": "Phone notifications are working. Service reminders will show up here.", "t": now})
    self.next_try = 0.0

  def due_to_send(self, now: float) -> Optional[dict]:
    if not self.queue or now < self.next_try:
      return None
    return self.queue[0]

  def result(self, now: float, ok: bool) -> None:
    """Report how sending the first queued message went."""
    if not self.queue:
      return
    if ok:
      q = self.queue.pop(0)
      if not q["key"].startswith("test:"):
        self.sent.append(q["key"])
      self.next_try = 0.0
    else:
      q = self.queue[0]
      q["tries"] = q.get("tries", 0) + 1
      if q["tries"] >= MAX_TRIES:
        self.queue.pop(0)
        if not q["key"].startswith("test:"):
          self.sent.append(q["key"])   # counts as handled: no new tries while this reminder stays on
        self.gave_up = q["title"]
        self.next_try = 0.0
      else:
        self.next_try = now + RETRY_S

  def to_dict(self) -> dict:
    return {"sent": self.sent, "queue": self.queue}

  def save(self, path: str = DATA_PATH) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
      json.dump(self.to_dict(), f)
    os.replace(tmp, path)

  @classmethod
  def load(cls, path: str = DATA_PATH) -> "Notifier":
    try:
      with open(path) as f:
        return cls(json.load(f))
    except (OSError, ValueError, AttributeError, TypeError):
      return cls()


def clean_channel(text: str) -> str:
  """ntfy channel names: letters, numbers, - and _ only, up to 64."""
  return re.sub(r"[^A-Za-z0-9_-]", "", text or "")[:64]
