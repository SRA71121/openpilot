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
STEADY_KW, STEADY_S = 2.0, 1.0   # and has held within this much for this long: the two readings aren't taken at the same instant
CALM_KW = 20.0           # the rest is only worked out while the motor isn't working hard: its own losses would drown it out
NEW_LISTEN_S = 5.0       # a reading after this long a gap starts a new average
LONG_LISTEN_N = 200      # so does a listen that never ends, after this many
AGREE_ON, AGREE_OFF = 3, 2   # averages in a row, about 30 s apart, before the note comes on or goes off (one bad one did, Dec 29)
STALE_S = 180.0          # nothing heard for this long (openpilot has the speed): stop saying the heater is on
HEAT_C, AC_C = 15.5, 21.0          # colder than 60 F it's heat, warmer than 70 F it's A/C, in between there's no telling
NONE, HEAT, AC = 0, 1, 2
ON_OFF = {HEAT: (3.0, 2.5, 8.0), AC: (1.5, 1.0, 3.5)}   # kW besides the motor: note comes on, goes off, full strength.
# Heat was 2.5 on, 1.5 off: on Dec 29 the seat heater alone read about 2.2 (mostly motor losses the estimate misses)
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
    self.aux_sum, self.aux_n = 0.0, 0
    self.t_aux = -1e9
    self.reads = []                        # the last few averages
    self.level_kw, self.t_level = None, 0.0
    self.last_kw = None      # everything the battery gave this step, for the trip's whole-car energy
    self.climate, self.climate_level = NONE, 0.0
    self.kw_read, self.t_read = 0.0, -1e9
    self.shown_mi, self.t_mi = None, -1e9

  def heard(self, now, volts, amps):
    """The car's own battery reading. Amps are negative while the battery is giving power."""
    if 200.0 < volts < 450.0:
      self.kw_read, self.t_read = -volts * amps / 1000.0, now

  def update(self, now, dt, v, drive_kw):
    if self.soc is None or dt <= 0:
      self.last_kw = None
      return
    if self.level_kw is None or abs(drive_kw - self.level_kw) > STEADY_KW:
      self.level_kw, self.t_level = drive_kw, now
    if now - self.t_read <= FRESH_S:
      kw = self.kw_read
      if abs(drive_kw) < CALM_KW and now - self.t_level >= STEADY_S:
        if now - self.t_aux > STALE_S:
          self.reads = []
        if now - self.t_aux > NEW_LISTEN_S or self.aux_n >= LONG_LISTEN_N:
          self.aux_sum, self.aux_n = 0.0, 0
        self.aux_sum += min(max(kw - drive_kw, 0.0), 14.0)
        self.aux_n += 1
        self.t_aux = now
        if self.aux_n >= 8:
          self.aux_kw = self.aux_sum / self.aux_n
          self.reads = (self.reads if self.aux_n == 8 else self.reads[:-1])[-(AGREE_ON - 1):] + [self.aux_kw]
    else:
      kw = drive_kw + self.aux_kw
    self.last_kw = kw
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

  def step_climate(self, now, outside_c):
    """Heater or A/C, and how hard it's working (0-1). The car doesn't say, so it's the power nothing else explains."""
    kind = NONE if outside_c is None else HEAT if outside_c < HEAT_C else AC if outside_c > AC_C else NONE
    if self.soc is None or now - self.t_aux > STALE_S or kind == NONE:
      self.climate = NONE
    else:
      on, off, _ = ON_OFF[kind]
      if self.climate != kind:
        self.climate = NONE
      if self.climate == kind:
        if len(self.reads) >= AGREE_OFF and max(self.reads[-AGREE_OFF:]) < off:
          self.climate = NONE
      elif len(self.reads) >= AGREE_ON and min(self.reads) >= on:
        self.climate = kind
    self.climate_level = 0.0 if self.climate == NONE else min(max((sorted(self.reads)[len(self.reads) // 2] - AUX_KW) / ON_OFF[self.climate][2], 0.05), 1.0)
    return self.climate, self.climate_level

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
