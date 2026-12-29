"""
Smart Eco fork: scheduled-maintenance reminders (pure logic, no openpilot imports so it can be tested anywhere).

Miles come from the car's own odometer (CarOdometer, since Dec 26 2026), or the comma's distance counter (FrogPilotKilometers) without it. Mileage items remember the
comma's km count when they were last done, so "Rotated" works even before the odometer is synced;
syncing the odometer only matters for showing odometer readings and entering a past rotation.

Reminders are shown on the "Before you drive" card while parked. "Remind me later" hides an item
until the next drive starts. Tire rotation counts down: 500, 250, 100, 50, 25, then due.
"""
import json
import time

try:
  from openpilot.selfdrive.frogpilot.functions.brake_clean import PRESSES_NEEDED
  from openpilot.selfdrive.frogpilot.functions import tire_watch as tw
except ImportError:   # run on its own, outside openpilot
  PRESSES_NEEDED = 10
  import tire_watch as tw

KM_TO_MI = 0.621371
DAY = 86400.0

TIRE_INTERVALS_MI = [2500, 5000, 7500]
PRESSURE_DAYS = [14, 21]
CABIN_INTERVALS_MI = [12000, 22500]
CABIN_MAX_DAYS = 730
BRAKE_FLUID_YEARS = [3, 5]
WIPER_MONTHS = [6, 12]
WINDSHIELD_MONTHS = [1, 3]
MONTHLY_DAYS = 30
KIT_DAYS = 91
BRAKE_CLEAN_MONTHS = [1, 3]
CLEAN_LATER_DAYS = 7.0   # "Remind me later" on the brake clean
CLEANS_KEPT = 24
RECHECK_MI = 50.0
OUTSIDE_TEMP_ADDR = 0x3FC   # outside air temperature on bus 0: byte 3, raw / 2 - 40 = deg C (matches the dash within ~1 C)
OUTSIDE_TEMP_MAX_AGE = 12 * 3600   # an older reading is too stale to compare against
OUTSIDE_TEMP_SETTLE_S = 5 * 60     # ignore it this long after the car starts: parked in the sun it reads ~70 F until air moves
SWING_F = 20.0   # outside temperature drop since the last pressure check that calls for a recheck (~2 psi)
NEAR_MAX_PSI = 1.0   # estimated cold pressure this close to the sidewall max: critical warning
SAFE_TOP_FRAC = 0.90 # top of the safe range: 10% under the sidewall max (50 -> 45)
LOW_PSI = 3.0        # estimated cold pressure this far under what was set: recheck and top off
ATM_PSI = 14.7
COUNTDOWN_MI = [500, 250, 100, 50, 25, 0]

FILTERS_KEPT = 20
TIME_ITEMS = ("pressure", "monthly", "cabin", "brake_fluid", "wipers", "kit", "windshield", "brake_clean")
ALL_ITEMS = ("tire_rotation", "after_rotation") + TIME_ITEMS

# param that turns each item's reminders on/off
ITEM_PARAM = {
  "tire_rotation": "MaintTireRotOn", "after_rotation": "MaintAfterRotOn", "pressure": "MaintPressureOn",
  "monthly": "MaintMonthlyOn", "cabin": "MaintCabinOn", "brake_fluid": "MaintBrakeFluidOn",
  "wipers": "MaintWipersOn", "kit": "MaintKitOn", "windshield": "MaintWindshieldOn",
  "brake_clean": "MaintBrakeCleanOn",
}
OFF_BY_DEFAULT = ("windshield",)   # the scheduled windshield reminder is opt-in


def _idx(cfg, key, options, default):
  try:
    return options[int(cfg.get(key, default))]
  except (ValueError, IndexError, TypeError):
    return options[default]


def _custom(cfg, key, options, default, custom_key):
  """Preset buttons plus a last "Custom" button whose miles live in custom_key."""
  try:
    i = int(cfg.get(key, default))
  except (ValueError, TypeError):
    i = default
  if i == len(options):
    try:
      v = int(float(cfg.get(custom_key)))
      if 500 <= v <= 100000:
        return v
    except (ValueError, TypeError):
      pass
    return options[default]
  return options[i] if 0 <= i < len(options) else options[default]


def config_from(cfg):
  """cfg: dict of raw param strings -> typed settings."""
  def on(k, d=True):
    v = cfg.get(k)
    return d if v in (None, "") else v in ("1", "true", "True", True, 1)

  def num(k, d):
    try:
      return float(cfg.get(k, d))
    except (TypeError, ValueError):
      return float(d)

  return {
    "enabled": on("MaintEnabled"),
    "on": {item: on(p, item not in OFF_BY_DEFAULT) for item, p in ITEM_PARAM.items()},
    "windshield_days": _idx(cfg, "MaintWindshieldMonths", WINDSHIELD_MONTHS, 0) * 30,
    "hazy": on("WindshieldHazy", False),
    "tire_mi": _custom(cfg, "MaintTireRotInterval", TIRE_INTERVALS_MI, 1, "MaintTireRotCustom"),
    "pressure_days": pressure_days(),
    "cabin_mi": _custom(cfg, "MaintCabinInterval", CABIN_INTERVALS_MI, 1, "MaintCabinCustom"),
    "brake_days": _idx(cfg, "MaintBrakeFluidYears", BRAKE_FLUID_YEARS, 1) * 365,
    "clean_days": _idx(cfg, "MaintBrakeCleanMonths", BRAKE_CLEAN_MONTHS, 0) * 30,
    "can_clean": on("SmartEcoCruise"),   # the presses are counted by Smart Eco
    "wiper_days": _idx(cfg, "MaintWipersMonths", WIPER_MONTHS, 0) * 30,
    "torque": num("MaintLugTorque", 100),
    "psi": num("MaintPressureTarget", 38),
    "tire_max": num("MaintTireMaxPsi", 0),   # "Max. Press." from the tire sidewall; 0 = not entered yet
    "placard": num("MaintPlacardPsi", 38),   # door sticker pressure
  }


def outside_temp_c(dat: bytes):
  """0x3FC carries the same value in bytes 3, 4, 6 and 7; only trust it when they agree."""
  if len(dat) < 8 or not (dat[3] == dat[4] == dat[6] == dat[7]) or dat[3] in (0x00, 0xFF):
    return None
  return dat[3] / 2.0 - 40.0


def outside_temp_from_bytes(b3, b4, b6, b7):
  """Same check as outside_temp_c, from the four byte values (as parsed by smart_ecod's CAN parser)."""
  vals = [int(b3), int(b4), int(b6), int(b7)]
  if not (vals[0] == vals[1] == vals[2] == vals[3]) or vals[0] in (0x00, 0xFF):
    return None
  return vals[0] / 2.0 - 40.0


class OutsideTemp:
  """Smoothed outside air temperature (C) from the car, and when it was last read. Moved here from maintenanced
  so the process that already reads the car's messages (smart_ecod) can keep it; the smoothing is unchanged:
  ignore the first OUTSIDE_TEMP_SETTLE_S after the car starts (sun soak), then 2% of each new reading, or take
  it outright when the last reading is over 10 minutes old."""
  def __init__(self, last_json=None):
    self.c, self.t = None, 0.0
    try:
      last = json.loads(last_json or "null")
      if last:
        self.c, self.t = float(last["c"]), float(last["t"])
    except (ValueError, TypeError, KeyError):
      pass

  def update(self, now, temp_c, started_t):
    if temp_c is None or now - started_t <= OUTSIDE_TEMP_SETTLE_S:
      return
    fresh = self.c is None or now - self.t > 600
    self.c = temp_c if fresh else self.c + 0.02 * (temp_c - self.c)
    self.t = now

  def to_json(self):
    return json.dumps({"c": round(self.c, 1), "t": int(self.t)}) if self.c is not None else None

  def current(self, now):
    return self.c if (self.c is not None and now - self.t < OUTSIDE_TEMP_MAX_AGE) else None


def c_to_f(c):
  return c * 9 / 5 + 32


def temp_swing_f(s, cfg):
  """(F at the last pressure check, F now) if it's SWING_F or more colder than then. Warmer alone never asks for a recheck
  (Dec 26: 38 psi and a sunny afternoon isn't a problem); the safe-range and near-max warnings cover real highs."""
  then_c = s["items"]["pressure"].get("temp_c")
  now_c = cfg.get("outside_c")
  if then_c is None or now_c is None:
    return None
  then_f, now_f = c_to_f(then_c), c_to_f(now_c)
  return (then_f, now_f) if then_f - now_f >= SWING_F else None


def est_cold_psi(set_psi, then_c, now_c):
  """Gas law on absolute pressure and temperature: about 1 psi per 10 F at normal tire pressures."""
  return (set_psi + ATM_PSI) * (now_c + 273.15) / (then_c + 273.15) - ATM_PSI


def pressure_estimate(s, cfg):
  """(set psi, F when set, F now, estimated cold psi now), or None without both temperatures and a logged pressure."""
  it = s["items"]["pressure"]
  set_psi, then_c, now_c = it.get("set_psi"), it.get("temp_c"), cfg.get("outside_c")
  if set_psi is None or then_c is None or now_c is None:
    return None
  return set_psi, c_to_f(then_c), c_to_f(now_c), est_cold_psi(set_psi, then_c, now_c)


def _from_entered(est):
  set_psi, then_f, now_f, p = est
  return (f"Estimated from the pressure you entered at your last check: {set_psi:g} psi at {then_f:.0f}\u00B0F. "
          f"At {now_f:.0f}\u00B0F that's about {p:.0f} psi cold. This is an estimate, not a measurement. ")


def safe_top(tire_max, placard=0.0):
  """Top of the safe range, to the half psi: 10% under the sidewall max, but never below the door sticker pressure."""
  return max(round(tire_max * SAFE_TOP_FRAC * 2) / 2, placard)


def pressure_days(month=None) -> int:
  """Tire pressure check: every 2 weeks November through March (cold drops pressure), every 3 weeks April through October.
  Same season split as the Power Ceiling."""
  month = month or time.localtime().tm_mon
  return 14 if month in (11, 12, 1, 2, 3) else 21


# ---- 12V load test (Dec 25 2026, Stephen's idea): the amps a tester measured against the battery's rating ----
# Testers score "health" their own way (one showed 62% for 409 of 520 A). This is the plain percentage: 79%.
LOAD_GOOD_PCT = 80    # 80% or more: good
LOAD_WORN_PCT = 70    # 70-79%: worn, still working. Under 70%: time to replace
LOAD_AMPS = (50, 3000)
LOADTESTS_KEPT = 60


def parse_loadtest(value):
  """"409/520/0" -> (measured, rated, fully charged first), or None if it doesn't make sense."""
  try:
    measured, rated, charged = value.split("/")
    measured, rated = int(measured), int(rated)
  except (ValueError, AttributeError):
    return None
  lo, hi = LOAD_AMPS
  if not (lo <= measured <= hi and lo <= rated <= hi) or charged not in ("0", "1"):
    return None
  return measured, rated, charged == "1"


def loadtest_grade(lt):
  """(percent or None, result text, time to replace?) for one saved test. Only a fully charged battery is told to go."""
  if lt.get("measured") is None:
    return None, "Pass" if lt["result"] == "pass" else "Fail", False
  pct = int(100.0 * lt["measured"] / lt["rated"] + 0.5)
  if pct >= LOAD_GOOD_PCT:
    return pct, "Good", False
  if pct >= LOAD_WORN_PCT:
    return pct, "Worn, still working" + ("" if lt["charged"] else ". Charge and retest"), False
  return (pct, "Time to replace", True) if lt["charged"] else (pct, "Low. Charge and retest", False)


def loadtest_conditions(lt):
  """Time, mileage and outside temperature saved with a test (since Dec 27 2026); empty for older ones."""
  if "odo_mi" not in lt:
    return ""
  return " \u00B7 ".join([time.strftime("%I:%M %p", time.localtime(lt["t"])).lstrip("0")] +
                         ([f"{lt['odo_mi']:,.0f} mi"] if lt.get("odo_mi") is not None else []) +
                         ([f"{c_to_f(lt['temp_c']):.0f}\u00B0F outside"] if lt.get("temp_c") is not None else []))


def cabin_lines(s, km):
  """When this cabin filter went in and what the one before it lasted. Empty until a replacement has been logged."""
  it, out = s["items"]["cabin"], []
  if it.get("dated"):
    at = odometer_at(s, it["km"])
    out.append(f"In since {_day(it['t'])}" + (f" at {at:,.0f} mi" if at is not None else "") +
               f" \u00B7 {max(km - it['km'], 0.0) * KM_TO_MI:,.0f} mi on it")
  if s.get("cabin_history"):
    h = s["cabin_history"][-1]
    out.append(f"The one before lasted {h['mi']:,.0f} mi, {_day(h['in'])} to {_day(h['out'])}")
  return out


def _day(t):
  d = time.localtime(t)
  return f"{time.strftime('%b', d)} {d.tm_mday}, {d.tm_year}"


def loadtest_line(lt):
  day = time.strftime("%b %d, %Y", time.localtime(lt["t"]))
  pct, text, _ = loadtest_grade(lt)
  extra = loadtest_conditions(lt)
  if pct is None:
    return f"{day} \u00B7 {text}" + (f"\n{extra}" if extra else "")
  return (f"{pct}% of rated ({lt['measured']} of {lt['rated']} amps)\n{text} \u00B7 {day} \u00B7 "
          f"{'fully charged first' if lt['charged'] else 'not charged first'}" + (f"\n{extra}" if extra else ""))


def new_state(now, km):
  """First run: start every time-based clock now so nothing fires on day one."""
  return {
    "v": 1,
    "odo": None,                         # {"odo_mi": odometer at sync, "km": comma km at sync}
    "items": {i: {"t": now, "km": km, "acked": None} for i in ("tire_rotation",) + TIME_ITEMS},
    "tire_known": False,                 # becomes True once a rotation is logged or entered
    "after_rot": {"stage": 0, "km": None},
    "loadtests": [],
    "snoozed": [],
  }


def load_state(raw, now, km):
  try:
    s = json.loads(raw) if raw else None
  except (ValueError, TypeError):
    s = None
  if not isinstance(s, dict) or s.get("v") != 1:
    return new_state(now, km)
  base = new_state(now, km)
  for k, v in base.items():
    s.setdefault(k, v)
  for i, v in base["items"].items():
    s["items"].setdefault(i, v)
  return s


class CarOdometer:
  """The car's own odometer (0x120, raw / 64 = km). Two agreeing readings before the first save, then a save whenever it has
  moved, at most every SAVE_S. Found Dec 26, 2026: matched the dash and a 5.2-mile drive."""
  SAVE_S = 30.0
  MAX_KM = 1.6e6

  def __init__(self):
    self.last = None
    self.saved = None
    self.saved_t = -1e9

  def update(self, raw, now):
    """Odometer in km when it's time to save it, else None."""
    km = raw / 64.0
    prev, self.last = self.last, km
    if not 1.0 < km < self.MAX_KM or prev is None or not 0.0 <= km - prev < 1.0:
      return None
    if self.saved is not None and (km == self.saved or now - self.saved_t < self.SAVE_S):
      return None
    self.saved, self.saved_t = km, now
    return km


LOST_KM = 500.0       # the comma has counted this much since the car's odometer was last heard: go back to counting with the comma
                      # (generous: the comma only adds up a drive at the next full stop, so a long nonstop drive lands all at once)
ODO_TRUST_KM = 3000.0  # a typed odometer this far from the car's was a typo, not missed miles


def parse_car_odometer(raw):
  """(car km, comma km at that moment) from the CarOdometer param, or None."""
  try:
    d = json.loads(raw) if raw else None
    return (float(d["km"]), float(d["comma_km"])) if d and float(d["km"]) > 1.0 else None
  except (ValueError, TypeError, KeyError):
    return None


def sync_car(s, comma_km, car):
  """The km count everything here runs on, and whether s changed. With the car's odometer it advances by the car's real miles
  (including ones driven without the comma); without it, by the comma's. The count itself never jumps back, so anything already
  logged stays where it is."""
  c = s.get("car")
  if car is None or comma_km - car[1] > LOST_KM:
    if c and not c.get("lost"):     # stop using it, keep counting from the same place
      s["car"] = {"lost": True, "comma_off": c["off"] + (car[0] - car[1] if car else c["km"] - comma_km)}
      return comma_km + s["car"]["comma_off"], True
    return comma_km + (c["comma_off"] if c else 0.0), False
  car_km = car[0]
  if c and not c.get("lost") and car_km >= c["km"] - 1.0 and (s.get("odo") or {}).get("src") == "car":
    if car_km - c["km"] >= 10.0:    # remembered now and then, only to notice a different car or a lost signal
      c["km"] = car_km
      return car_km + c["off"], True
    return car_km + c["off"], False
  # first time, back after being lost, a typed odometer, or a different car: line the two counts up
  here = comma_km + (c["comma_off"] if c and c.get("lost") else 0.0) if not c or c.get("lost") else c["km"] + c["off"]
  o, mi = s.get("odo"), car_km * KM_TO_MI
  if o:                             # miles the comma missed since then count too, unless that number was a typo
    by_odo = o["km"] + (mi - o["odo_mi"]) / KM_TO_MI
    if here - 80.0 <= by_odo <= here + ODO_TRUST_KM:
      here = by_odo
  s["car"] = {"off": here - car_km, "km": car_km}
  s["odo"] = {"odo_mi": mi, "km": here, "src": "car"}
  return here, True


def odometer_at(s, km):
  """Odometer when the count was at km (a past check or rotation)."""
  o = s.get("odo")
  return o["odo_mi"] + (km - o["km"]) * KM_TO_MI if o else None


def odometer(s, km):
  o = s.get("odo")
  if not o:
    return None
  return o["odo_mi"] + (km - o["km"]) * KM_TO_MI


def tire_miles_left(s, cfg, km):
  if not s.get("tire_known"):
    return None
  done_km = s["items"]["tire_rotation"]["km"]
  return cfg["tire_mi"] - (km - done_km) * KM_TO_MI


def _countdown_level(left):
  levels = [m for m in COUNTDOWN_MI if left <= m]
  return min(levels) if levels else None


def _days_left(s, item, days, now):
  return days - (now - s["items"][item]["t"]) / DAY


def apply_action(s, action, now, km, temp_c=None):
  """action strings come from the UI: done:<item>, ack:<item>, later:<item>, odo:<miles>,
  lastrot:<odometer miles>, loadtest:pass|fail, loadtest:amps:<measured>/<rated>/<charged first 0|1>. Returns True if state changed."""
  if not action or ":" not in action:
    return False
  kind, _, arg = action.partition(":")
  if kind == "clean":
    if arg in ("car", "you"):
      c = s.get("clean")
      s["clean"] = {**c, "mode": arg} if c else {"mode": arg, "n": 0, "t0": now, "mi0": odometer(s, km)}
    elif arg == "cancel" and s.get("clean"):
      s["clean"] = None
    else:
      return False
    return True
  arg, _, value = arg.partition(":")   # done:pressure:<psi set, cold>
  if kind == "nextdrive":
    s["next_drive"] = sorted(set(s.get("next_drive", []) + [arg]))
    return True
  if kind == "later" and arg == "brake_clean":   # comes back in a week
    s["items"]["brake_clean"]["later"] = now
    return True
  if kind == "later":
    if arg not in s["snoozed"]:
      s["snoozed"].append(arg)
    return True
  if kind == "ack" and arg == "tire_rotation":
    lvl = s["items"]["tire_rotation"].get("pending_level")
    if lvl is None:
      return False
    s["items"]["tire_rotation"]["acked"] = lvl
    return True
  if kind == "done":
    if arg == "tire_rotation":
      s["items"]["tire_rotation"].update({"t": now, "km": km, "acked": None, "pending_level": None, "dated": True})
      s["tire_known"] = True
      s["after_rot"] = {"stage": 1, "km": km}
    elif arg == "after_rotation":
      st = s["after_rot"]["stage"]
      s["after_rot"]["stage"] = 2 if st == 1 else 0
    elif arg in s["items"]:
      if arg == "cabin":
        old = s["items"]["cabin"]
        if old.get("dated"):   # the filter coming out was logged when it went in
          s["cabin_history"] = (s.get("cabin_history") or [])[-(FILTERS_KEPT - 1):] + [
            {"in": old["t"], "out": now, "mi": round(max(km - old["km"], 0.0) * KM_TO_MI, 1), "odo_mi": odometer(s, km)}]
        old["dated"] = True
      s["items"][arg].update({"t": now, "km": km})
      if arg == "pressure":
        s["items"]["pressure"].pop("auto", None)
        s["items"]["pressure"]["temp_c"] = round(temp_c, 1) if temp_c is not None else None   # for the temperature-swing recheck
        try:
          s["items"]["pressure"]["set_psi"] = float(value) if value else None
        except ValueError:
          s["items"]["pressure"]["set_psi"] = None
    else:
      return False
    if arg in s["snoozed"]:
      s["snoozed"].remove(arg)
    return True
  if kind == "newtires":
    s["items"]["tire_rotation"].update({"t": now, "km": km, "acked": None, "pending_level": None})
    s["tire_known"] = True
    s["after_rot"] = {"stage": 1, "km": km}   # lug nut check, then the 50-mile re-torque
    s["tires"] = {"t": now, "odo_mi": odometer(s, km), "km": km}
    if "tire_rotation" in s["snoozed"]:
      s["snoozed"].remove("tire_rotation")
    return True
  if kind == "odo":
    try:
      s["odo"] = {"odo_mi": float(arg), "km": km}
      return True
    except ValueError:
      return False
  if kind == "lastrot":
    o = odometer(s, km)
    try:
      at = float(arg)
    except ValueError:
      return False
    if o is None or at > o + 1:
      return False
    back_km = (o - at) / KM_TO_MI
    s["items"]["tire_rotation"].update({"km": km - back_km, "acked": None, "pending_level": None, "dated": False})
    s["tire_known"] = True
    return True
  odo = odometer(s, km)
  conditions = {"odo_mi": round(odo, 1) if odo is not None else None, "temp_c": round(temp_c, 1) if temp_c is not None else None}
  if kind == "loadtest" and arg in ("pass", "fail"):
    s["loadtests"].append({"t": now, "result": arg, **conditions})
    s["loadtests"] = s["loadtests"][-LOADTESTS_KEPT:]
    return True
  if kind == "loadtest" and arg == "amps":
    amps = parse_loadtest(value)
    if amps is None:
      return False
    s["loadtests"].append({"t": now, "result": "amps", "measured": amps[0], "rated": amps[1], "charged": amps[2], **conditions})
    s["loadtests"] = s["loadtests"][-LOADTESTS_KEPT:]
    return True
  return False


# ---- Brake Clean (Dec 27 2026, Stephen's idea; see brake_clean.py) ----
CLEAN_BY = {"car": "by the car", "you": "by you", "own": "from normal driving"}


def clean_text(e):
  """One finished clean: when, the mileage it started and finished at, and who did it."""
  a, b = time.localtime(e["t0"]), time.localtime(e["t"])
  day = lambda d: f"{time.strftime('%b', d)} {d.tm_mday}"   # noqa: E731
  days = day(b) if (a.tm_year, a.tm_yday) == (b.tm_year, b.tm_yday) or e["by"] == "own" else f"{day(a)} to {day(b)}"
  mi = ""
  if e.get("mi") is not None:
    same = e["by"] == "own" or e.get("mi0") is None or round(e["mi0"]) == round(e["mi"])
    mi = f" at {e['mi']:,.0f} mi" if same else f", {e['mi0']:,.0f} to {e['mi']:,.0f} mi"
  return f"{days}{mi} \u00B7 {CLEAN_BY[e['by']]}"


def clean_presses(s, raw, now, km):
  """Take in presses counted by smart_ecod ({"id": drive, "n": presses this drive}). Returns (state changed, clean just finished)."""
  try:
    d = json.loads(raw) if raw else None
    drive, n = d["id"], int(d["n"])
  except (ValueError, TypeError, KeyError):
    return False, False
  pads = s.setdefault("pads", {"id": None, "n": 0, "own": 0, "t0": now})
  new = n - pads["n"] if drive == pads["id"] else n
  if new <= 0:
    if drive != pads["id"]:
      pads.update({"id": drive, "n": n})
      return True, False
    return False, False
  pads.update({"id": drive, "n": n})
  c = s.get("clean")
  if c:
    c["n"] += new
    if c["n"] < PRESSES_NEEDED:
      return True, False
    entry = {"by": c["mode"], "t0": c["t0"], "mi0": c["mi0"]}
  else:                 # not cleaning: normal driving that uses the brakes this much doesn't need a reminder
    pads["own"] += new
    if pads["own"] < PRESSES_NEEDED:
      return True, False
    entry = {"by": "own", "t0": pads["t0"], "mi0": None}
  s["clean"] = None
  s["clean_log"] = (s.get("clean_log") or [])[-(CLEANS_KEPT - 1):] + [{**entry, "t": now, "mi": odometer(s, km)}]
  s["items"]["brake_clean"].update({"t": now, "km": km, "later": None})
  pads.update({"own": 0, "t0": now})
  return True, c is not None


def clean_live(s, cfg):
  """What everything else on the car sees: "" or "car:4" / "you:4"."""
  c = s.get("clean")
  return f"{c['mode']}:{c['n']}" if c and cfg.get("can_clean", True) else ""


# ---- the car's own tire pressures (Dec 28 2026; see tire_watch.py) ----
def tire_limits(cfg):
  """(low, high) in psi: 2 under the door sticker, and the top of the safe range (None until the sidewall max is entered)."""
  tmax = cfg.get("tire_max") or 0
  return cfg["placard"] - tw.LOW_UNDER, safe_top(tmax, cfg["placard"]) if tmax > 0 else None


def tire_reading(s, cfg, raw, now, km, temp_c):
  """A new reading from smart_ecod; temp_c is this drive's outside temperature, None until it's known.
  Returns (state changed, note for the driving screen or "")."""
  settled = tw.settle(s, now, temp_c)
  d = tw.parse(raw)
  if not tw.take(s, d, now, odometer(s, km)):
    return settled, ""
  return True, tw.judge(s, d, temp_c, *tire_limits(cfg)) if cfg["on"].get("pressure", True) and cfg["enabled"] else ""


def drive_ended(s, now):
  if s.get("tires_now"):
    tw.settle(s, now, None, last_call=True)
    s["tires_now"]["parked_t"] = now
    return True
  return False


def new_drive(s):
  """Called when a drive starts. Dec 14: answered reminders no longer come back as a pop-up every drive. Once the driver
  has answered one (Remind me later), it stays listed under Service until it's done, but doesn't pop up again."""
  s["next_drive"] = []


def _fmt_days(d):
  d = int(round(d))
  if d >= 365:
    y, m = divmod(d, 365)
    m = m // 30
    return f"{y} yr {m} mo" if m else f"{y} yr"
  if d >= 60:
    return f"{d // 30} months"
  if d >= 14:
    return f"{d // 7} weeks"
  return f"{d} day" + ("" if d == 1 else "s")


def _ago(now, t):
  return _fmt_days((now - t) / DAY) + " ago" if now - t >= DAY else "today"


WINDSHIELD_WHY = ("The comma looks through this glass, so a clean windshield keeps it driving at its best. "
                  "It affects you too, especially at night with oncoming headlights. "
                  "Clean the inside and outside, including the glass in front of the comma.")


def reminders(s, cfg, now, km):
  """List of cards for the 'Before you drive' screen, most urgent first."""
  out = []
  # haze warning: on for everyone (it only shows when the comma's view has really been getting worse)
  if cfg.get("hazy") and "windshield" not in s["snoozed"]:
    out.append({"id": "windshield", "title": "Your windshield is getting hazy",
                "text": "The comma's view has been getting less sharp for a while. " + WINDSHIELD_WHY,
                "done": "Cleaned", "action": "done:windshield"})
  if not cfg["enabled"]:
    return out

  def add(item, title, text, done_label, done_action):
    if item not in s["snoozed"] and item not in s.get("next_drive", []) and cfg["on"].get(item, True):
      out.append({"id": item, "title": title, "text": text, "done": done_label, "action": done_action})

  left = tire_miles_left(s, cfg, km)
  if left is not None:
    lvl = _countdown_level(left)
    acked = s["items"]["tire_rotation"].get("acked")
    s["items"]["tire_rotation"]["pending_level"] = lvl
    if left <= 0:
      add("tire_rotation", "Tire rotation due" if left > -100 else f"Tire rotation overdue by {-left:,.0f} miles",
          f"Every {cfg['tire_mi']:,} mi. Inspect the brakes while the wheels are off.", "Rotated", "done:tire_rotation")
    elif lvl is not None and (acked is None or acked > lvl):
      nxt = [m for m in COUNTDOWN_MI if m < lvl]
      nxt_txt = f"Next reminder at {nxt[0]} mi." if nxt and nxt[0] > 0 else "Next reminder when it's due."
      add("tire_rotation", f"Tire rotation due in {left:,.0f} miles", f"Every {cfg['tire_mi']:,} mi. {nxt_txt}",
          "Got it", "ack:tire_rotation")

  ar = s["after_rot"]
  if ar["stage"] == 1:
    add("after_rotation", "Check lug nuts and tire pressures",
        f"Torque lug nuts to {cfg['torque']:.0f} ft-lb and set tires to {cfg['psi']:g} psi.",
        "Checked", "done:after_rotation")
  elif ar["stage"] == 2 and ar["km"] is not None and (km - ar["km"]) * KM_TO_MI >= RECHECK_MI:
    add("after_rotation", "Re-check lug nut torque",
        f"{cfg['torque']:.0f} ft-lb. It's been 50 miles since the rotation.", "Checked", "done:after_rotation")

  live = tw.fresh(s, now)            # real readings: no need to guess from the weather
  w = s.get("tires_now")
  if live and cfg["on"].get("pressure", True):
    low_at, high_at = tire_limits(cfg)
    if w["low"]:
      share = tw.cold_share(w)
      add("tire_low", tw.low_title(w), f"{'It' if len(w['low']) == 1 else 'They'} should be at {low_at:g} or more by then, so "
          f"{'it needs' if len(w['low']) == 1 else 'they need'} air." + (f" About {share:.0f} psi of that is just the cold." if share >= 1 else ""),
          "Remind me next drive", "nextdrive:tire_low")
    if w["high"]:
      add("tire_high", tw.high_title(w), f"Your safe range tops out at {high_at:g} psi cold. Let some air out while they're cold, never hot.",
          "Remind me next drive", "nextdrive:tire_high")
  swing = temp_swing_f(s, cfg) if not live else None
  est = pressure_estimate(s, cfg) if not live else None
  tmax = cfg.get("tire_max") or 0
  if est and tmax > 0 and est[3] >= tmax - NEAR_MAX_PSI:
    add("pressure", "Tire pressure may be near the max since your last check",
        _from_entered(est) + f"Your tires' max is {tmax:g} psi. Check them cold with a gauge and let air out to your normal "
        "pressure. Never let air out of hot tires.", "Checked", "done:pressure")
  elif est and tmax > 0 and est[3] > safe_top(tmax, cfg["placard"]):
    add("pressure", "Tire pressure may be above your safe range since your last check",
        _from_entered(est) + f"Your safe range tops out at {safe_top(tmax, cfg['placard']):g} psi (your tires' max is {tmax:g} psi). "
        "Check them cold with a gauge and let air out to your normal pressure. Never let air out of hot tires.",
        "Checked", "done:pressure")
  elif _days_left(s, "pressure", cfg["pressure_days"], now) <= 0:
    add("pressure", "Time to check tire pressures", f"Target {cfg['psi']:g} psi (cold).", "Checked", "done:pressure")
  elif est and est[3] <= est[0] - LOW_PSI:
    add("pressure", "Tire pressure is likely low since your last check",
        _from_entered(est) + f"Check them cold with a gauge and top them off. Target {cfg['psi']:g} psi.", "Checked", "done:pressure")
  elif swing is not None:
    then_f, now_f = swing
    detail = (_from_entered(est) if est else
              f"{then_f:.0f}\u00B0F then, {now_f:.0f}\u00B0F now. Tire pressure changes about 1 psi for every 10\u00B0F. ")
    add("pressure", "Tire pressure may be low since your last check",
        f"It's {then_f - now_f:.0f}\u00B0F colder than at your last pressure check. " + detail +
        f"Check your tires cold with a gauge. Target {cfg['psi']:g} psi.", "Checked", "done:pressure")
  if _days_left(s, "monthly", MONTHLY_DAYS, now) <= 0:
    add("monthly", "Monthly vehicle check",
        "Check fluid levels: coolant, brake fluid, washer fluid. See your owner's manual for proper levels and service intervals.",
        "Checked", "done:monthly")
  cabin_mi_left = cfg["cabin_mi"] - (km - s["items"]["cabin"]["km"]) * KM_TO_MI
  if cabin_mi_left <= 0 or _days_left(s, "cabin", CABIN_MAX_DAYS, now) <= 0:
    add("cabin", "Cabin air filter due", f"Every {cfg['cabin_mi']:,} mi or 2 years. A clogged filter weakens the defroster.",
        "Replaced", "done:cabin")
  # (brake fluid replacement reminder removed: the brake fluid level is part of the monthly vehicle check)
  later = s["items"]["brake_clean"].get("later")
  if cfg.get("can_clean") and not s.get("clean") and _days_left(s, "brake_clean", cfg["clean_days"], now) <= 0 and \
     not (later and 0 <= now - later < CLEAN_LATER_DAYS * DAY):
    add("brake_clean", "Time for a brake clean",
        "You've been driving so efficiently that your brakes have barely been used. A brake clean helps keep the rotors free "
        "of rust and the brakes from seizing.\n\nLet the car do it: use autopilot, and it slows with the real brakes.\n"
        "I'll do it: use the brake pedal a little firmer than usual.", "Let the car do it", "clean:car")
    if out and out[-1]["id"] == "brake_clean":
      out[-1].update({"done2": "I'll do it", "action2": "clean:you", "later": "Remind me later"})
  if _days_left(s, "wipers", cfg["wiper_days"], now) <= 0:
    add("wipers", "Check your wiper blades", "Streaks or chatter mean it's time for new ones.", "Checked", "done:wipers")
  if not cfg.get("hazy") and _days_left(s, "windshield", cfg["windshield_days"], now) <= 0:
    add("windshield", "Time to clean your windshield", WINDSHIELD_WHY, "Cleaned", "done:windshield")
  if _days_left(s, "kit", KIT_DAYS, now) <= 0:
    add("kit", "Emergency kit check",
        "Tire gauge, inflator, flashlight, basic tools, jump pack, sealant kit or spare, gloves, triangle, winter blanket. "
        "Charge your jump pack and cordless inflator: lithium packs lose charge sitting in the car.",
        "Checked", "done:kit")
  return out


def status(s, cfg, now, km):
  """Short text per item for the settings panel (shown next to each row, so keep it brief)."""
  st = {}
  o = odometer(s, km)
  st["odometer_car"] = bool(s.get("car")) and not s["car"].get("lost")
  st["odometer"] = (f"{int(o):,} mi \u00B7 from the car" if st["odometer_car"] else f"{o:,.0f} mi") if o is not None else "Not set"
  left = tire_miles_left(s, cfg, km)
  if left is None:
    st["tire_rotation"] = "No rotation logged"
  elif left <= 0:
    st["tire_rotation"] = "Due now" if left > -100 else f"Overdue {-left:,.0f} mi"
  else:
    st["tire_rotation"] = f"{left:,.0f} mi left"
  if left is not None and o is not None:
    rot = s["items"]["tire_rotation"]
    at = odometer_at(s, rot["km"])
    if left > 0:
      st["tire_rotation"] += f" \u00B7 due at {at + cfg['tire_mi']:,.0f} mi"
    if at > 0:
      when = time.localtime(rot["t"])
      st["tire_rotation"] += "\nLast rotated" + (f" {time.strftime('%b', when)} {when.tm_mday}" if rot.get("dated") else "") + f" at {at:,.0f} mi"
  ar = s["after_rot"]
  st["after_rotation"] = ("" if ar["stage"] == 0 else "Check now" if ar["stage"] == 1 else
                          f"Re-check in {max(0.0, RECHECK_MI - (km - (ar['km'] or km)) * KM_TO_MI):.0f} mi")

  def days(item, n):
    d = _days_left(s, item, n, now)
    return "Due now" if d <= 0 else f"Due in {_fmt_days(d)}"
  st["pressure"] = days("pressure", cfg["pressure_days"])
  it = s["items"]["pressure"]
  last = ""
  if not it.get("auto") and (it.get("set_psi") is not None or it.get("temp_c") is not None):   # a logged check: what it was set to, when, and how cold it was
    when = time.localtime(it["t"])
    last = "Last check: " + ", ".join(([f"{it['set_psi']:g} psi"] if it.get("set_psi") is not None else []) +
                                      [f"{time.strftime('%b', when)} {when.tm_mday}", time.strftime("%I:%M %p", when).lstrip("0"),
                                       f"{c_to_f(it['temp_c']):.0f}\u00B0F outside" if it.get("temp_c") is not None else "temperature not read"] +
                                      ([f"{odometer_at(s, it['km']):,.0f} mi"] if o is not None and it.get("km") is not None else []))
  live = tw.fresh(s, now)
  est = pressure_estimate(s, cfg) if not live else None
  if est:
    st["pressure"] += f" \u00B7 about {est[3]:.0f} psi now (estimate)"
  if not live and temp_swing_f(s, cfg):
    st["pressure"] = ("May be low since last check" +
                      (f": about {est[3]:.0f} psi (estimate)" if est else ": recheck cold"))
  tmax = cfg.get("tire_max") or 0
  if est and tmax > 0 and est[3] > safe_top(tmax, cfg["placard"]):
    st["pressure"] = f"May be above safe range since last check: about {est[3]:.0f} psi (estimate)"
  if est and tmax > 0 and est[3] >= tmax - NEAR_MAX_PSI:
    st["pressure"] = f"May be near max since last check: about {est[3]:.0f} of {tmax:g} psi (estimate)"
  st["pressure"] = "\n".join([st["pressure"]] + tw.lines(s, *tire_limits(cfg)) + ([last] if last else []))
  st["monthly"] = days("monthly", MONTHLY_DAYS)
  cabin_left = cfg["cabin_mi"] - (km - s["items"]["cabin"]["km"]) * KM_TO_MI
  cabin_days = _days_left(s, "cabin", CABIN_MAX_DAYS, now)
  st["cabin"] = "Due now" if cabin_left <= 0 or cabin_days <= 0 else f"{cabin_left:,.0f} mi left"
  st["cabin"] = "\n".join([st["cabin"]] + cabin_lines(s, km))
  st["wipers"] = days("wipers", cfg["wiper_days"])
  st["kit"] = days("kit", KIT_DAYS)
  c = s.get("clean")
  st["clean_running"] = bool(c)
  if not cfg.get("can_clean"):
    st["brake_clean"] = "Needs Smart Eco Cruise turned on"
  elif c:
    st["brake_clean"] = (f"In progress \u00B7 {c['n']} of {PRESSES_NEEDED} \u00B7 " +
                         ("use autopilot, the car does it" if c["mode"] == "car" else "use the brake pedal a little firmer than usual") +
                         (f"\nStarted at {c['mi0']:,.0f} mi" if c.get("mi0") is not None else ""))
  else:
    st["brake_clean"] = days("brake_clean", cfg["clean_days"])
  log = s.get("clean_log") or []
  if log:
    st["brake_clean"] += "\nLast: " + clean_text(log[-1])
    if len(log) > 1:
      st["brake_clean"] += "\nBefore: " + clean_text(log[-2])
  st["windshield"] = "Looks hazy" if cfg.get("hazy") else days("windshield", cfg["windshield_days"])
  tires = s.get("tires")
  if tires:
    mi = (km - tires["km"]) * KM_TO_MI
    st["tire_install"] = f"installed {time.strftime('%b %Y', time.localtime(tires['t']))}, {mi:,.0f} mi ago"
  tests = [lt for lt in s["loadtests"] if lt["t"] >= cfg.get("battery_t", 0.0)]   # the battery in the car now
  st["loadtest"] = loadtest_line(tests[-1]) if tests else "No load test logged for this battery"
  st["loadtest_replace"] = loadtest_grade(tests[-1])[2] if tests else False
  rated = [lt["rated"] for lt in tests if lt.get("rated")]
  st["loadtest_rated"] = str(rated[-1]) if rated else ""   # filled in for you next time
  saved, held = s["snoozed"], s.get("next_drive", [])
  s["snoozed"], s["next_drive"] = [], []
  st["due"] = [r["id"] for r in reminders(s, cfg, now, km)]
  st["due"] = ["pressure" if i in ("tire_low", "tire_high") else i for i in st["due"]]
  s["snoozed"], s["next_drive"] = saved, held
  return st


def last_loadtest_age_text(s, now):
  if not s.get("loadtests"):
    return "No load test on record."
  pct, text, _ = loadtest_grade(s["loadtests"][-1])
  return f"Last load test: {_ago(now, s['loadtests'][-1]['t'])} ({text if pct is None else f'{pct}%'})."
