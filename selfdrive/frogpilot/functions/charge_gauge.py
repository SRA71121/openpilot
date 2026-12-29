"""
Smart Eco fork: the big battery's charge level and the miles left (Dec 28 2026). Pure logic, no openpilot imports.

The car gives its own charge level, capacity and battery temperature when asked at each start (pack_test.run_start_read). While
driving, nothing may be sent to the car, so the level is counted from there: the battery's own volts x amps while the comma is
listening to the OBD2 port, and in between, the motor's power plus what everything else (heater, electronics) was last seen
drawing. Any drift is gone at the next start, when the car is asked again. No answer at the start = no number, never a guess.

Miles left = energy left x how far the car has really been going per kWh, everything included, over about the last 30 miles.
"""
import json
import math

NOMINAL_V = 350.0        # to turn Ah into kWh
FULL_KWH = 63.0          # if the car gives its charge but not its capacity
MEMORY_MI = 30.0         # how much driving the miles are based on
START_MI_PER_KWH = 3.8   # until there's any driving to go on
AUX_KW = 0.6             # electronics alone, parked (Dec 26 and 28: 0.3 to 0.6)
FRESH_S = 0.6            # a battery reading newer than this is used as is
AUX_TAU_S = 3.0
MILE_STEP_S = 4.0        # the miles move one at a time, no faster than this


def parse(raw):
  try:
    d = json.loads(raw) if raw else {}
    return d if isinstance(d, dict) else {}
  except (ValueError, TypeError):
    return {}


def _num(v, low, high):
  return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and low <= v <= high else None


class ChargeGauge:
  def __init__(self, start, saved, history=None):
    """start: the car's answer this start; saved: what this kept last time; history: (miles, kWh) of recent drives, used once."""
    self.id = start.get("id")
    self.soc = _num(start.get("soc"), 0, 100)
    self.temp_c = _num(start.get("temp_c"), -50, 80)
    ah = _num(start.get("ah"), 100, 220)
    self.full_kwh = ah * NOMINAL_V / 1000.0 if ah else FULL_KWH
    self.drift = None                      # counted minus the car's own number, when this start can check the last drive
    was = _num(saved.get("soc"), 0, 100)
    if self.soc is not None and was is not None:
      if saved.get("id") == self.id:       # restarted mid-drive: carry on from there
        self.soc = was
      elif self.soc <= was + 2:            # not charged since
        self.drift = round(was - self.soc, 1)
    self.start_soc = self.soc
    mi, kwh = _num(saved.get("mi"), 0.1, 1e4), _num(saved.get("kwh"), 0.01, 1e4)
    if mi is None or kwh is None:
      mi, kwh = history if history and history[0] > 5 and history[1] > 0.5 else (MEMORY_MI, MEMORY_MI / START_MI_PER_KWH)
    k = min(MEMORY_MI / mi, 1.0)
    self.mi, self.kwh = mi * k, kwh * k
    self.aux_kw = AUX_KW
    self.aux_known = False
    self.kw_read, self.t_read = 0.0, -1e9
    self.shown_mi, self.t_mi = None, -1e9

  def heard(self, now, volts, amps):
    """The car's own battery reading. Amps are negative while the battery is giving power."""
    if 200.0 < volts < 450.0:
      self.kw_read, self.t_read = -volts * amps / 1000.0, now

  def update(self, now, dt, v, drive_kw):
    if self.soc is None or dt <= 0:
      return
    if now - self.t_read <= FRESH_S:
      kw = self.kw_read
      if abs(drive_kw) < 40.0:
        extra = min(max(kw - drive_kw, 0.0), 12.0)
        self.aux_kw += (extra - self.aux_kw) * (min(dt / AUX_TAU_S, 1.0) if self.aux_known else 1.0)
        self.aux_known = True
    else:
      kw = drive_kw + self.aux_kw
    kwh, mi = kw * dt / 3600.0, max(v, 0.0) * dt / 1609.344
    self.soc = min(max(self.soc - kwh / self.full_kwh * 100.0, 0.0), 100.0)
    fade = math.exp(-mi / MEMORY_MI)
    self.mi, self.kwh = self.mi * fade + mi, self.kwh * fade + kwh

    target = self.miles
    if self.shown_mi is None:
      self.shown_mi = round(target)
    elif abs(target - self.shown_mi) >= 1.0 and now - self.t_mi >= MILE_STEP_S:
      self.shown_mi += 1 if target > self.shown_mi else -1
      self.t_mi = now

  @property
  def mi_per_kwh(self):
    return min(max(self.mi / max(self.kwh, 0.01), 1.0), 9.0)

  @property
  def miles(self):
    return self.soc / 100.0 * self.full_kwh * self.mi_per_kwh

  def to_json(self):
    return json.dumps({"id": self.id, "soc": None if self.soc is None else round(self.soc, 2), "mi": round(self.mi, 3), "kwh": round(self.kwh, 4)})


def history_from(trips, want_mi=100.0):
  """(miles, kWh) of the newest drives in the trip log, electronics included. Trips don't know about the heater."""
  mi = kwh = 0.0
  for t in trips:
    if t["miles"] > 1.0 and t["drive_kwh"] > 0.05:
      mi += t["miles"]
      kwh += t["drive_kwh"] + AUX_KW * t["minutes"] / 60.0
    if mi >= want_mi:
      break
  return mi, kwh
