"""
Smart Eco fork: Auto-Tune for the Power Ceiling (Stephen's idea, Dec 27 2026). Pure logic, no openpilot imports.

The driver holds a few steady speeds, any order, and the comma measures the motor power this car needs for each one. From
those it works out each band's numbers: Min = the power that holds the band's top speed, Max = Min plus the same room to
speed up the driver already had. Nothing changes until they tap Use These, and the old numbers can be put back.

  Recorder       (smart_ecod)   measures while driving, says what to do next
  handle, status (maintenanced) start, stop, results, use, put back
"""
import json
import math

MPH = 0.44704
G = 9.80665
SPEEDS = (10, 20, 30, 40, 50, 60, 70, 80)
ASKED = (10, 20, 30, 40, 50, 60, 70)      # 80 is only asked for on a road where the limit is known to be 80
ENOUGH, LOW, HIGH = 4, 30, 50              # results need 4 speeds, one at or under 30 and one at or over 50
WHERE = {10: "neighborhood", 20: "neighborhood", 30: "bigger neighborhood street", 40: "city street", 50: "county road",
         60: "county road or highway", 70: "highway only", 80: "highway only"}

HOLD_S = 15.0              # steady driving needed at each speed
NEAR_MPH = 2.5
STEADY_ACCEL = 0.15        # m/s^2
MAX_GRADE = 0.03
SHOW_GOT_S = 6.0
SHOW_DONE_S = 20.0
SETTLE_S = 1.5
RESTART_S = 1.0

BAND_TOP_MPH = (20, 40, 55, 70, 80)
STEP_KW = 0.5
MAX_KW = 60.0
SANE = (0.4, 2.0)          # results this far from the built-in numbers mean something went wrong
BIAS_MIN_M = 2000.0


def _loads(raw):
  try:
    d = json.loads(raw) if raw else {}
    return d if isinstance(d, dict) else {}
  except (ValueError, TypeError):
    return {}


class PitchBias:
  """The comma's idea of level is a little off, and half a degree looks like kilowatts. Over a few miles the climb it feels
  has to match the climb GPS sees; what's left over is the error."""
  def __init__(self):
    self.dist = self.climb = 0.0
    self.alt0 = self.alt = None

  def update(self, dt, v, pitch, alt):
    if pitch is None or alt is None:
      return
    if self.alt0 is None:
      self.alt0 = self.alt = alt
      return
    self.alt += 0.05 * (alt - self.alt)
    self.dist += v * dt
    self.climb += math.sin(pitch) * v * dt

  def value(self):
    if self.dist < BIAS_MIN_M:
      return None
    b = (self.climb - (self.alt - self.alt0)) / self.dist
    return max(-0.02, min(0.02, b))


class Recorder:
  """One per drive. data: {"id": run id, "speeds": {"50": {"n": force in newtons, "v": m/s, "g": grade felt, "d": drive}},
  "bias": {drive: grade error}}"""
  def __init__(self, drive):
    self.drive = str(int(drive))
    self.run = None
    self.data = {}
    self.bias = PitchBias()
    self.saved_bias = None
    self._clear()
    self.got, self.got_t = None, -1e9

  def _clear(self):
    self.at, self.s, self.off_s, self.n, self.v, self.g = None, 0.0, 0.0, 0.0, 0.0, 0.0

  def load(self, run, data):
    """run: AutoTuneRun, data: AutoTuneData (both raw). Called every few seconds."""
    run = _loads(run)
    if not run.get("active"):
      self.run = None
      return
    if self.run is None or self.run != run.get("id"):
      self.run = run.get("id")
      d = _loads(data)
      self.data = d if d.get("id") == self.run else {"id": self.run, "speeds": {}, "bias": {}}
      self.saved_bias = None
      self._clear()

  @property
  def active(self):
    return self.run is not None

  def left(self, limit_mph=0.0):
    done = self.data.get("speeds", {})
    speeds = SPEEDS if limit_mph >= 79.5 else ASKED
    return [s for s in speeds if str(s) not in done and (limit_mph <= 0 or s <= limit_mph + 0.5)]

  def update(self, now, dt, v, shown_v, a, pitch, alt, wheel_kw, braking, mass_kg, limit):
    """v: m/s; shown_v: what the dash shows; limit: posted limit (m/s), 0 if unknown. Returns True when there's something to save."""
    if not self.active:
      return False
    self.bias.update(dt, v, pitch, alt)
    save = False
    b = self.bias.value()
    if b is not None and self.data["speeds"] and any(e["d"] == self.drive for e in self.data["speeds"].values()) and \
       (self.saved_bias is None or abs(b - self.saved_bias) > 0.0005):
      self.data["bias"][self.drive] = self.saved_bias = round(b, 5)
      save = True
    mph = shown_v / MPH
    limit_mph = limit / MPH
    near = [s for s in self.left(limit_mph) if abs(mph - s) <= NEAR_MPH]
    ok = bool(near) and wheel_kw is not None and pitch is not None and not braking and abs(a) < STEADY_ACCEL and abs(pitch) < MAX_GRADE
    if not near or (self.at is not None and self.at != near[0]):
      self._clear()
      return save
    if not ok:                     # a brief wobble doesn't start it over
      self.off_s += dt
      if self.off_s > RESTART_S:
        self._clear()
      return save
    self.at, self.off_s = near[0], 0.0
    self.s += dt
    if self.s <= SETTLE_S:
      return save
    force = wheel_kw * 1000.0 / max(v, 1.0) - mass_kg * a
    self.n += force * dt
    self.v += v * dt
    self.g += math.sin(pitch) * dt
    if self.s < HOLD_S + SETTLE_S:
      return save
    t = self.s - SETTLE_S
    self.data["speeds"][str(self.at)] = {"n": round(self.n / t, 1), "v": round(self.v / t, 3), "g": round(self.g / t, 5),
                                         "d": self.drive, "m": round(mass_kg)}
    if b is not None:
      self.data["bias"][self.drive] = self.saved_bias = round(b, 5)
    self.got, self.got_t = self.at, now
    self._clear()
    return True

  def message(self, now, shown_v, limit):
    """One short line for the bottom of the driving screen."""
    if not self.active:
      return ""
    if not self.left():
      return "Auto-Tune done. The results are in Power Ceiling when you're parked" if now - self.got_t < SHOW_DONE_S else ""
    if self.at is not None and self.s > SETTLE_S:
      return f"Auto-Tune: hold {self.at} mph, {max(1, math.ceil(HOLD_S + SETTLE_S - self.s))} seconds to go"
    got = f"Got {self.got} mph. " if now - self.got_t < SHOW_GOT_S else ""
    left = self.left(limit / MPH)
    if not left:                   # nothing fits this road
      return got.strip()
    s = min(left, key=lambda x: abs(x - shown_v / MPH))
    return f"{got}Still need {s} mph, {WHERE[s]}"


def flat_points(data):
  """[(m/s, newtons to hold it on level road)] with the hills and the comma's tilt taken out."""
  known = [b for b in data.get("bias", {}).values()]
  spare = sum(known) / len(known) if known else 0.0
  return [(e["v"], e["n"] - e["m"] * G * (e["g"] - data.get("bias", {}).get(e["d"], spare))) for e in data.get("speeds", {}).values()]


def enough(data):
  s = [int(k) for k in data.get("speeds", {})]
  return len(s) >= ENOUGH and min(s) <= LOW and max(s) >= HIGH


def fit(points):
  """Force = rolling + air x speed^2 through the points, or None if they don't make sense."""
  n = len(points)
  xs, ys = [v * v for v, _ in points], [f for _, f in points]
  mx, my = sum(xs) / n, sum(ys) / n
  sxx = sum((x - mx) ** 2 for x in xs)
  if sxx <= 0:
    return None
  air = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
  roll = my - air * mx
  return (roll, air) if roll > 0 and air > 0 else None


def new_bands(data, old, builtin, efficiency=0.88, aux_kw=0.4):
  """[(min, max)] for the five bands, or None when the measurements don't look right."""
  if not enough(data):
    return None
  f = fit(flat_points(data))
  if f is None:
    return None
  out = []
  for top, (lo, hi), (blo, _) in zip(BAND_TOP_MPH, old, builtin):
    v = top * MPH
    kw = (f[0] + f[1] * v * v) * v / 1000.0 / efficiency + aux_kw
    if not SANE[0] * blo <= kw <= SANE[1] * blo:
      return None
    new_lo = math.ceil(kw / STEP_KW - 1e-6) * STEP_KW
    out.append((new_lo, min(new_lo + max(hi - lo, STEP_KW), MAX_KW)))
  return out


# ---- the settings side, once a second ----
def handle(action, run, data, now, old, season, temp_f, odo_mi):
  """action: start | stop | use | restore. Returns (new run dict, bands to write or None, season to write them to)."""
  if action == "start":
    return {**{k: run[k] for k in ("backup", "last") if k in run}, "id": int(now), "active": True}, None, season
  if action == "stop":
    return {**run, "active": False}, None, season
  if action == "use":
    bands = run.get("result")
    if not bands:
      return run, None, season
    done = {"t": int(now), "season": run["season"], "temp_f": run.get("temp_f"), "odo_mi": run.get("odo_mi")}
    return {"backup": {"season": run["season"], "bands": [list(b) for b in old]}, "last": done}, bands, run["season"]
  if action == "restore" and run.get("backup"):
    b = run["backup"]
    return {k: v for k, v in run.items() if k != "backup"}, b["bands"], b["season"]
  return run, None, season


def finish(run, data, now, old, builtin, season, temp_f, odo_mi):
  """Results as soon as there's enough. Recomputed as more speeds come in; the run stays open until used or stopped."""
  if not run.get("id") or data.get("id") != run["id"] or not enough(data):
    return run
  bands = new_bands(data, old, builtin)
  key = [len(data["speeds"]), data.get("bias"), [list(b) for b in old]]
  if run.get("key") == key:
    return run
  return {**run, "key": key, "result": bands, "bad": bands is None, "season": season,
          "temp_f": round(temp_f) if temp_f is not None else run.get("temp_f"),
          "odo_mi": round(odo_mi) if odo_mi is not None else run.get("odo_mi")}


def status(run, data, old):
  """What the Power Ceiling page shows."""
  speeds = sorted(int(k) for k in data.get("speeds", {})) if data.get("id") == run.get("id") else []
  active = bool(run.get("active"))
  out = {"active": active, "done": speeds, "restore": bool(run.get("backup")), "result": run.get("result"),
         "old": [list(b) for b in old], "season": run.get("season", ""), "temp_f": run.get("temp_f"), "last": run.get("last")}
  if active:
    text = "Running. " + (f"Got {', '.join(map(str, speeds))} mph" if speeds else "No speeds yet")
    left = [s for s in ASKED if s not in speeds]
    text += f". Still need {', '.join(map(str, left))}" if speeds and left else ""
    if run.get("result"):
      text += ". There's enough for results now, or keep going"
    elif run.get("bad"):
      text += ". The numbers don't add up yet, maybe wind or hills. Run it again on a calmer day if this stays"
  elif run.get("result"):
    text = "Results are ready"
  else:
    text = "Not running"
  out["text"] = text
  return out
