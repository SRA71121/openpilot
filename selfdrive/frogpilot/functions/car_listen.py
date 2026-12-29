"""
Smart Eco fork: short listens to the car's OBD2 port for tire pressures and the big battery's voltage (Dec 28 2026).
Pure logic, no openpilot imports. smart_ecod runs it; boardd does the switching (ObdListen) and always switches back.

The Listening Test (Dec 28) heard the port 60 of 60 seconds in Park. It isn't left on: a few seconds at a time is all this
needs, and it keeps the comma's load down.
  start  after the car turns on, before leaving: cold tires, rested battery voltage
  warm   after 3 miles (again at 4, 6 and 10 if nothing came through): tires that should have warmed up by now
  power  every 30 seconds, about 1 s: what the heater, A/C and electronics are drawing, for the charge level and the
         "Heater on" note. Only once an earlier listen heard the battery, and it stops for good after two quiet tries
  park   each time the car is put in Park after a drive: battery voltage on arrival
Only the third CAN connection moves; steering and the camera are on the other two. Still, it never starts while openpilot is
controlling speed.
"""
START_S = 12.0           # after smart_ecod starts, so the car's own startup is over
WINDOW_S = 25.0          # longest listen
PARK_S = 8.0
POWER_S = 3.0
POWER_EVERY_S = 30.0
POWER_ENOUGH = 30        # it comes 40 times a second (Dec 28, 35 mph)
POWER_N = 20             # battery readings that count as heard
TIRE_SETTLE = 2          # tire messages wanted before a window can end
VOLT_N = 40              # battery readings wanted (about 2 s of them)
WARM_MI = (3.0, 4.0, 6.0, 10.0)
MIN_TRIP_MI = 0.2
REST_AMPS = 20.0         # the heater alone can pull this and moves the voltage a volt or two; more isn't resting


class CarListen:
  def __init__(self, start_t):
    self.start_t = start_t
    self.kind = None          # window open now
    self.t0 = 0.0
    self.start_done = False
    self.warm_i = 0
    self.t_power = None      # next power listen; None until the battery has been heard
    self.quiet = 0
    self.moved_mi = 0.0       # at the last Park listen
    self.was_parked = True
    self._clear()

  def _clear(self):
    self.tires, self.tire_n, self.volts, self.hv_n = None, 0, [], 0

  def heard_tires(self, psi4):
    if any(p is not None for p in psi4):
      self.tires, self.tire_n = psi4, self.tire_n + 1

  def heard_battery(self, volts, amps, standstill):
    self.hv_n += 1
    if standstill and abs(amps) <= REST_AMPS and 200.0 < volts < 450.0:
      self.volts = (self.volts + [volts])[-200:]

  def update(self, now, miles, parked, standstill, busy):
    """busy: openpilot has the speed, or the Listening Test is running. Returns (listen now, result or None).
    result: {"kind", "psi": [LF, LR, RF, RR] or None, "volts" or None, "mi"}"""
    if self.kind is None:
      if not self.start_done:
        # The port is often heard by itself for the first seconds of a start; those readings already counted
        if self.tire_n >= TIRE_SETTLE and len(self.volts) >= VOLT_N:
          self.start_done, self.t_power = True, now + POWER_EVERY_S
          return False, self._result("start", miles)
        if busy or now - self.start_t < START_S:
          return False, None
        return self._open("start", now)
      if busy:
        return False, None
      if self.warm_i < len(WARM_MI) and miles >= WARM_MI[self.warm_i]:
        while self.warm_i < len(WARM_MI) and miles >= WARM_MI[self.warm_i]:
          self.warm_i += 1
        return self._open("warm", now)
      just_parked = parked and not self.was_parked
      self.was_parked = parked
      if just_parked and miles - self.moved_mi >= MIN_TRIP_MI:
        self.moved_mi = miles
        return self._open("park", now)
      if self.t_power is not None and now >= self.t_power:
        return self._open("power", now)
      return False, None

    if self.kind == "power":
      done = now - self.t0 >= POWER_S or self.hv_n >= POWER_ENOUGH
    elif self.kind == "park":
      done = now - self.t0 >= PARK_S or not parked
    else:
      enough = self.tire_n >= TIRE_SETTLE and (self.hv_n >= POWER_N if self.kind == "warm" else len(self.volts) >= VOLT_N or not standstill)
      done = enough or now - self.t0 >= WINDOW_S
    if not done and not busy:
      return True, None
    kind, self.kind = self.kind, None
    if kind == "start":
      self.start_done = True
    heard = self.hv_n >= POWER_N
    res = self._result(kind, miles)
    if kind in ("start", "warm") and heard and self.t_power is None:
      self.t_power = now + POWER_EVERY_S
    elif kind == "power":
      if not busy:             # cut short because openpilot took the speed says nothing about the port
        self.quiet = 0 if heard else self.quiet + 1
      self.t_power = now + POWER_EVERY_S if self.quiet < 2 else None
      return False, None
    if kind == "warm" and res["psi"] is not None:
      self.warm_i = len(WARM_MI)
    return False, res

  def flush(self, miles):
    """The car was turned off before the Park listen finished: whatever was heard."""
    if self.kind != "park":
      return None
    self.kind = None
    return self._result("park", miles)

  def _open(self, kind, now):
    if kind != "start":       # the start window keeps what was heard before it
      self._clear()
    self.kind, self.t0 = kind, now
    return True, None

  def _result(self, kind, miles):
    v = sorted(self.volts)
    res = {"kind": kind, "psi": [None if p is None else round(p, 1) for p in self.tires] if self.tires else None,
           "volts": round(v[len(v) // 2], 1) if len(v) >= 5 else None, "mi": round(miles, 1)}
    self._clear()
    return res


class TripOdometer:
  """The car's odometer at the start and end of a drive, miles. Two agreeing readings before it's believed."""
  def __init__(self):
    self.last = self.first_mi = self.now_mi = None

  def update(self, raw):
    km = raw / 64.0
    prev, self.last = self.last, km
    if not 1.0 < km < 1.6e6 or prev is None or not 0.0 <= km - prev < 1.0:
      return
    self.now_mi = km * 0.621371
    if self.first_mi is None:
      self.first_mi = self.now_mi
