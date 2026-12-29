"""
Smart Eco fork: the car's own tire pressures (Dec 28 2026). Pure logic, no openpilot imports; kept in MaintState by maintenanced.

  High   checked cold only (parked 3+ hours): above the top of the driver's safe range. Warm tires reading higher is normal.
  Low    still 2+ psi under the door sticker after 3 miles, so it isn't just the cold.
  Filled noticed by itself: more air than the last reading and the weather can explain. Logged with date, time, miles, temperature.
"""
import json
import time

NAMES = ("left front", "left rear", "right front", "right rear")   # the order the car sends them
SHOW = (0, 2, 1, 3)       # fronts first, left then right
COLD_S = 3 * 3600.0
LOW_UNDER = 2.0
FILL_PSI = 2.5            # sun on one side can add a psi or two
TEMP_WAIT_S = 900.0
ATM = 14.7
LOG_KEPT = 24
FRESH_S = 7 * 86400.0     # readings newer than this replace the old estimates
NOTE_S = 20.0


def parse(raw):
  """The reading smart_ecod left, or None."""
  try:
    d = json.loads(raw) if raw else None
    psi = d["psi"]
    if len(psi) != 4 or not any(isinstance(p, (int, float)) for p in psi):
      return None
    return {"id": d["id"], "kind": d["kind"], "mi": float(d["mi"]), "psi": [float(p) if p is not None else None for p in psi]}
  except (ValueError, TypeError, KeyError):
    return None


def at_temp(psi, then_c, now_c):
  if then_c is None or now_c is None:
    return psi
  return (psi + ATM) * (now_c + 273.15) / (then_c + 273.15) - ATM


def take(s, d, now, odo_mi):
  """Take in one reading. True if it was a new one."""
  w = s.setdefault("tires_now", {"id": None, "psi": None, "kind": None, "cold": None, "parked_t": None, "pend": None, "low": [], "high": [], "log": []})
  if d is None or d["id"] == w["id"]:
    return False
  prev = w["psi"] if w["kind"] == "park" else None     # only a finished drive's reading is as warm as those tires got
  w["id"] = d["id"]
  psi = d["psi"]
  if d["kind"] == "start":
    # cold: parked 3+ hours (unknown right after installing), and not just the last drive's numbers repeated
    cold = d["mi"] < 0.5 and w["parked_t"] is not None and now - w["parked_t"] >= COLD_S and psi != prev
    w["pend"] = {"t": now, "odo_mi": odo_mi, "psi": psi, "cold": cold, "was": w["cold"] if cold else None, "prev": prev}
    if cold:
      w["cold"] = {"psi": psi, "temp_c": None, "t": now}
  w.update({"psi": psi, "t": now, "kind": d["kind"], "mi": d["mi"]})
  return True


def settle(s, now, temp_c, last_call=False):
  """Was air added before this drive? Waits for this drive's own outside temperature, since a warmer day raises pressure by
  itself. True if anything changed."""
  w = s.get("tires_now")
  n = w.get("pend") if w else None
  if not n or (temp_c is None and not last_call and now - n["t"] < TEMP_WAIT_S):
    return False
  w["pend"] = None
  if n["cold"] and w["cold"] and w["cold"]["t"] == n["t"]:
    w["cold"]["temp_c"] = temp_c
  before = n["was"]["psi"] if n["was"] else n["prev"]
  up = [_risen(i, n, temp_c) for i in range(4)]
  if any(up):
    w["log"] = w["log"][-(LOG_KEPT - 1):] + [{"t": n["t"], "odo_mi": n["odo_mi"], "temp_c": temp_c, "before": before, "after": n["psi"], "up": up}]
    if not n["cold"]:
      w["cold"] = None                 # so the next cold start doesn't log the same fill again
    s["items"]["pressure"].update({"t": n["t"], "temp_c": temp_c, "set_psi": None, "auto": True})   # airing up counts as a check
    for item in ("pressure", "tire_low"):
      if item in s["snoozed"]:
        s["snoozed"].remove(item)
  return True


def _risen(i, n, temp_c):
  p = n["psi"][i]
  if p is None:
    return False
  if n["was"]:                         # cold against cold, allowing for the weather; no claim without both temperatures
    ref, then_c = n["was"]["psi"][i], n["was"]["temp_c"]
    if ref is None or then_c is None or temp_c is None:
      return False
    return p - max(ref, at_temp(ref, then_c, temp_c)) >= FILL_PSI
  return bool(n["prev"]) and n["prev"][i] is not None and p - n["prev"][i] >= FILL_PSI


def judge(s, d, temp_c, low_at, high_at):
  """Sets which tires are low or high from this reading. Returns the note for the bottom of the driving screen, if any."""
  w = s["tires_now"]
  psi = w["psi"]
  under = lambda i: psi[i] is not None and psi[i] < low_at                      # noqa: E731
  over = lambda i: bool(high_at) and psi[i] is not None and psi[i] > high_at    # noqa: E731
  note = ""
  if d["kind"] == "warm":
    w["low"] = [i for i in range(4) if under(i)]
    if w["low"]:
      w.update({"low_psi": min(psi[i] for i in w["low"]), "low_mi": d["mi"], "low_c": temp_c})
      note = low_title(w)
  else:                                 # already back up (filled): stop saying it
    w["low"] = [i for i in w["low"] if under(i)]
  if w["cold"] and w["cold"]["t"] == w["t"]:
    w["high"] = [i for i in range(4) if over(i)]
    if w["high"]:
      w["high_psi"] = max(psi[i] for i in w["high"])
  else:
    w["high"] = [i for i in w["high"] if over(i)]
  for item, tires in (("tire_low", w["low"]), ("tire_high", w["high"])):
    if not tires and item in s["snoozed"]:
      s["snoozed"].remove(item)
  return note


def _list(idx):
  names = [NAMES[i] for i in SHOW if i in idx]
  return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _cap(t):
  return t[0].upper() + t[1:]


def _title(idx, tail):
  who = "All four tires" if len(idx) == 4 else _cap(_list(idx))
  return who + (" is " if len(idx) == 1 else " are ") + tail


def low_title(w):
  return _title(w["low"], f"low: {w['low_psi']:.0f} psi after {w['low_mi']:.0f} miles")


def high_title(w):
  return _title(w["high"], f"high: {w['high_psi']:.0f} psi")


def cold_share(w):
  """How much of a low tire is just colder weather since the last fill, psi (0 if unknown)."""
  if not w["log"] or w.get("low_c") is None or w["log"][-1].get("temp_c") is None:
    return 0.0
  after = [p for p in w["log"][-1]["after"] if p is not None]
  p = sum(after) / len(after)
  return max(p - at_temp(p, w["log"][-1]["temp_c"], w["low_c"]), 0.0)


def fresh(s, now):
  w = s.get("tires_now")
  return bool(w and w["psi"] and 0 <= now - w["t"] < FRESH_S)


def _when(t):
  a = time.localtime(t)
  return f"{time.strftime('%b', a)} {a.tm_mday}, {time.strftime('%I:%M %p', a).lstrip('0')}"


def lines(s, low_at, high_at):
  """Now, limits and last fill, for the tire pressure row in Service."""
  w = s.get("tires_now")
  if not w or not w["psi"]:
    return []
  p = lambda i: "--" if w["psi"][i] is None else f"{w['psi'][i]:.0f}"   # noqa: E731
  state = "low" if w["low"] else "high" if w["high"] else "good"
  out = ["Now: " + ", ".join(f"{NAMES[i]} {p(i)}" for i in SHOW) + f" \u00B7 {state} \u00B7 {_when(w['t'])}",
         (f"Limits: warns above {high_at:g} cold, or if still" if high_at else "Limits: warns if still") + f" under {low_at:g} after 3 miles"]
  if w["log"]:
    f = w["log"][-1]
    parts = [_when(f["t"])] + ([f"{f['odo_mi']:,.0f} mi"] if f.get("odo_mi") is not None else []) + \
            ([f"{f['temp_c'] * 9 / 5 + 32:.0f}\u00B0F"] if f.get("temp_c") is not None else [])
    rose = [f"{NAMES[i]} {f['before'][i]:.0f} to {f['after'][i]:.0f}" for i in SHOW if f["up"][i] and f["before"][i] is not None]
    out.append("Last filled: " + ", ".join(parts) + (" \u00B7 " + ", ".join(rose) if rose else ""))
  return out
