"""Passing event record (Smart Eco fork, Dec 14 2026).

When the Passing Boost blind-spot emergency happens (the car being passed speeds up into the right blind spot), this
writes a plain, factual note for the driver to review later on the comma: when and where, how fast the other car and
the driver's set speed were before the signal, how long the other car stayed alongside while the Bolt sped up, and
when the driver pressed the accelerator. The UI bookmarks the drive at the same moment so the footage is kept.

Notes stay on the comma (Settings: Passing Events, and a home-screen alert after the drive). Nothing is sent anywhere.
"""
import json
import time

MPH = 0.44704
PARAM = "PassingEvents"
ALERT = "Offroad_PassingEvent"
MAX_EVENTS = 20


def _mph(v):
  return int(round(v / MPH))


class PassingEventLog:
  def __init__(self):
    self.before = None    # (lead mph or None, set speed mph) when the driver signaled
    self.ev = None        # the emergency being recorded

  def signaled(self, lead_mph, set_mph):
    self.before = (lead_mph, set_mph)

  def start(self, now, v_ego, lat, lon):
    self.ev = {"t": now, "lat": lat, "lon": lon, "v0": _mph(v_ego), "v1": _mph(v_ego), "along": 0.0, "gas_after": None,
               "elapsed": 0.0, "before": self.before}

  def sample(self, dt, v_ego, alongside, gas):
    if self.ev is None:
      return
    e = self.ev
    e["elapsed"] += dt
    e["v1"] = max(e["v1"], _mph(v_ego))
    if alongside:
      e["along"] += dt
    if gas and e["gas_after"] is None:
      e["gas_after"] = e["elapsed"]

  def finish(self):
    """Returns the note text (and forgets the event), or None if nothing was being recorded."""
    e, self.ev, self.before = self.ev, None, None
    if e is None:
      return None
    stamp = time.strftime("%b %-d, %Y %-I:%M %p", time.localtime(e["t"]))
    lines = [stamp + (f", near {e['lat']:.5f}, {e['lon']:.5f}" if e["lat"] is not None else "")]
    if e["before"] is not None:
      lead_mph, set_mph = e["before"]
      lead_txt = f"car ahead at {lead_mph} mph" if lead_mph is not None else "car ahead (speed not measured)"
      lines.append(f"Before you signaled: {lead_txt}, your set speed {set_mph} mph.")
    lines.append(f"During the pass: the car stayed in your right blind spot for {e['along']:.0f} s "
                 f"while you went from {e['v0']} to {e['v1']} mph.")
    if e["gas_after"] is not None:
      lines.append(f"You pressed the accelerator {e['gas_after']:.1f} s after the alert.")
    lines.append("Drive bookmarked: the footage is kept.")
    return "\n".join(lines)


def save(params, note):
  """Adds the note to the saved list (newest first, last 20)."""
  try:
    events = json.loads(params.get(PARAM, encoding="utf8") or "[]")
  except Exception:
    events = []
  events = ([note] + events)[:MAX_EVENTS]
  params.put(PARAM, json.dumps(events))
