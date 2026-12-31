"""
Smart Eco fork: what each drive records for the Trip Report (Dec 31 2026, step 1 of 4: recording only, nothing on screen).
Pure logic, no openpilot imports. smart_ecod feeds it; it's saved inside each trip's file as "detail".

Every number keeps where it came from, so the report can say "measured" or "estimated" next to it:
  gps_mi        the comma's own GPS, nothing from the car. Only good fixes count; gaps are skipped, not filled in
  hills         GPS height, climbs and dips added up with a 3 m dead band so GPS jitter isn't counted as hills.
                Steepest grade is over at least 150 m of road. Tilt from the comma's own sensors is kept beside it as a check,
                only while the speed is steady (speeding up or braking tips the car and looks like a hill)
  energy        motor     the car's motor torque signal (the "Bolt" side)
                physics   the comma's own math from weight, speed and hills (the "comma" side, motor only)
                whole     the battery's volts x amps when heard, and in between the motor plus what the heater and
                          electronics were last seen drawing (same as the Battery Gauge). None when the car didn't answer
  regen         slowdowns: how many, and how many used the brake pads (the car's brake pressure above zero)
  who drove     miles with your hands and feet, steering only, and openpilot on the pedals too
  steering      above 45 mph while the comma steers: how far from lane center, and how often you corrected it
  track         one point about every 0.1 mile for the graphs: mile, mph, motor kW, feet, who drove
"""
import math
from typing import List, Optional, Tuple

MI_PER_M = 1 / 1609.344
FT_PER_M = 3.28084
MPH = 2.23694

GPS_ACC_M = 15.0          # horizontal accuracy needed for a fix to count, when the GPS reports one (the comma 3X's doesn't:
                          # it says 0, and marks a good fix with flags = 1 instead. Seen in the Dec 30 logs)
GPS_VACC_M = 10.0         # vertical accuracy needed for its height to count (on the 3X this is VDOP, about 1 when good)
GPS_GAP_S = 5.0           # longer than this between good fixes: don't draw a straight line across it
GPS_MOVE_MPS = 1.0        # standing still, GPS wanders; only count distance while moving
HILL_BAND_M = 3.0         # climbs and dips smaller than this are GPS jitter
GRADE_MIN_M = 150.0       # steepest grade is measured over at least this much road
GRADE_MAX_M = 400.0
STEADY_A = 0.3            # m/s^2: steadier than this, the tilt is the road and not the car pitching
TRACK_STEP_MI = 0.1
TRACK_MAX = 3000          # about 300 miles; past that, points are merged two into one
SLOW_A = -0.5             # m/s^2 for at least SLOW_HOLD_S, from above SLOW_MIN_MPH, counts as a slowdown
SLOW_HOLD_S = 1.0
SLOW_MIN_MPH = 10.0
PADS_BAR = 1.0            # car's brake pressure above this means the pads are working (0 on regen alone)
STEER_MIN_MPH = 45.0
LANE_PROB = 0.5           # both lane lines at least this sure, or the offset isn't counted

YOU, STEER, FULL = 0, 1, 2


def _haversine_m(a: Tuple[float, float], b: Tuple[float, float]) -> float:
  lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
  h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
  return 2 * 6371000.0 * math.asin(math.sqrt(min(h, 1.0)))


def _r(x, n=4):
  return None if x is None else round(x, n)


class TripDetail:
  def __init__(self):
    self.dist_m = 0.0                       # by the car's speed, for placing points along the drive
    # GPS
    self.gps_m = 0.0
    self.gps_s = 0.0                        # time covered by good fixes
    self._fix: Optional[Tuple[float, float, float]] = None   # (t, lat, lon) of the last good fix
    # Hills
    self.alt_start: Optional[float] = None
    self.alt_end: Optional[float] = None
    self.alt_min: Optional[float] = None
    self.alt_max: Optional[float] = None
    self.climb_m = 0.0
    self.drop_m = 0.0
    self._alt_ref: Optional[float] = None
    self._alts: List[Tuple[float, float]] = []   # (dist_m, alt) for the grade window
    self.grade_up: Optional[float] = None       # percent, and the mile it was at
    self.grade_up_mi: Optional[float] = None
    self.grade_down: Optional[float] = None
    self.grade_down_mi: Optional[float] = None
    self.tilt_up: Optional[float] = None        # steepest from the comma's own tilt, steady speed only
    self.tilt_down: Optional[float] = None
    # Energy
    self.motor_kwh = 0.0
    self.physics_kwh = 0.0
    self.whole_kwh = 0.0
    self.whole_s = 0.0
    self.regen_kwh = 0.0
    self.peak_kw: Optional[float] = None
    self.peak_regen_kw: Optional[float] = None
    # Regen and brakes
    self.slowdowns = 0
    self.slowdowns_pads = 0
    self.paddle_pulls = 0
    self.pad_presses = 0
    self._slow_s = 0.0
    self._slow_pads = False
    self._in_slow = False
    self._paddle = False
    self._pads = False
    # Who drove (miles)
    self.mode_mi = [0.0, 0.0, 0.0]
    # Steering above 45 mph
    self.lane_n = 0
    self.lane_sum = 0.0
    self.lane_max: Optional[float] = None
    self.lane_max_mi: Optional[float] = None
    self.corrections = 0
    self._pressed = False
    # Conditions
    self.temp_min: Optional[float] = None
    self.temp_max: Optional[float] = None
    self.dark_s = 0.0
    self.wiper_s = 0.0
    self.heater_s = 0.0
    self.time_s = 0.0
    # Tires and battery
    self.tires_start: Optional[List] = None
    self.tires_end: Optional[List] = None
    self.soc_end_car: Optional[float] = None   # the car's own number at the next start, if nothing was charged between
    # Track for the graphs
    self.track: List[list] = []
    self._seg = None
    self._step_mi = TRACK_STEP_MI

  # --- every loop (20 times a second) ------------------------------------------
  def update(self, dt: float, v: float, a: float, motor_kw: float, physics_kw: float, whole_kw: Optional[float],
             lat_active: bool, long_active: bool, steer_pressed: bool, brake_bar: float, paddle: bool,
             outside_c: Optional[float] = None, dark: bool = False, wipers: bool = False, heater: bool = False):
    if dt <= 0:
      return
    self.time_s += dt
    d = max(v, 0.0) * dt
    self.dist_m += d
    mi = d * MI_PER_M

    self.motor_kwh += motor_kw * dt / 3600.0
    self.physics_kwh += physics_kw * dt / 3600.0
    if motor_kw < 0:
      self.regen_kwh += -motor_kw * dt / 3600.0
    if whole_kw is not None:
      self.whole_kwh += whole_kw * dt / 3600.0
      self.whole_s += dt
    if v > 0.5:
      self.peak_kw = motor_kw if self.peak_kw is None else max(self.peak_kw, motor_kw)
      self.peak_regen_kw = motor_kw if self.peak_regen_kw is None else min(self.peak_regen_kw, motor_kw)

    mode = FULL if long_active else STEER if lat_active else YOU
    self.mode_mi[mode] += mi

    # Slowdowns, and whether the pads joined in
    pads = brake_bar > PADS_BAR
    if a < SLOW_A and v * MPH > SLOW_MIN_MPH:
      self._slow_s += dt
      self._slow_pads = self._slow_pads or pads
      if not self._in_slow and self._slow_s >= SLOW_HOLD_S:
        self._in_slow = True
    elif a >= SLOW_A * 0.5 or v * MPH <= 2.0:
      if self._in_slow:
        self.slowdowns += 1
        self.slowdowns_pads += int(self._slow_pads)
      self._in_slow, self._slow_s, self._slow_pads = False, 0.0, False
    if self._in_slow:
      self._slow_pads = self._slow_pads or pads
    if paddle and not self._paddle:
      self.paddle_pulls += 1
    if pads and not self._pads:
      self.pad_presses += 1
    self._paddle, self._pads = paddle, pads

    # Corrections: you took the wheel while the comma was steering, above 45 mph
    fast = v * MPH >= STEER_MIN_MPH
    if steer_pressed and not self._pressed and lat_active and fast:
      self.corrections += 1
    self._pressed = steer_pressed

    if outside_c is not None:
      self.temp_min = outside_c if self.temp_min is None else min(self.temp_min, outside_c)
      self.temp_max = outside_c if self.temp_max is None else max(self.temp_max, outside_c)
    if dark:
      self.dark_s += dt
    elif wipers:                       # the wiper bit only means rain in daylight
      self.wiper_s += dt
    if heater:
      self.heater_s += dt

    self._track(dt, v, motor_kw, mode)

  def tilt(self, pitch_rad: Optional[float], a: float, v: float):
    """The comma's own tilt, for checking the GPS hills. Only at a steady speed."""
    if pitch_rad is None or abs(a) > STEADY_A or v < 5.0:
      return
    g = math.tan(pitch_rad) * 100.0    # nose-up positive, the same pitch the power estimate uses
    if abs(g) > 25.0:
      return
    self.tilt_up = g if self.tilt_up is None else max(self.tilt_up, g)
    self.tilt_down = g if self.tilt_down is None else min(self.tilt_down, g)

  # --- once a second, from the GPS ----------------------------------------------
  def gps(self, t: float, lat: float, lon: float, alt: float, acc: float, vacc: float, speed: float, flags: int = 1):
    if not flags & 1 or not (-90 < lat < 90 and -180 < lon < 180) or (lat == 0.0 and lon == 0.0) or acc > GPS_ACC_M:
      return
    if self._fix is not None:
      gap = t - self._fix[0]
      if 0 < gap <= GPS_GAP_S:
        self.gps_s += gap
        if speed >= GPS_MOVE_MPS:
          self.gps_m += _haversine_m((self._fix[1], self._fix[2]), (lat, lon))
    self._fix = (t, lat, lon)

    if 0 < vacc <= GPS_VACC_M and -500 < alt < 9000:
      self._height(alt)

  def _height(self, alt: float):
    if self.alt_start is None:
      self.alt_start = alt
    self.alt_end = alt
    self.alt_min = alt if self.alt_min is None else min(self.alt_min, alt)
    self.alt_max = alt if self.alt_max is None else max(self.alt_max, alt)
    if self._alt_ref is None:
      self._alt_ref = alt
    elif alt - self._alt_ref >= HILL_BAND_M:
      self.climb_m += alt - self._alt_ref
      self._alt_ref = alt
    elif self._alt_ref - alt >= HILL_BAND_M:
      self.drop_m += self._alt_ref - alt
      self._alt_ref = alt

    self._alts.append((self.dist_m, alt))
    while len(self._alts) > 2 and self.dist_m - self._alts[1][0] >= GRADE_MIN_M:
      self._alts.pop(0)
    d0, a0 = self._alts[0]
    run = self.dist_m - d0
    if GRADE_MIN_M <= run <= GRADE_MAX_M:
      g = (alt - a0) / run * 100.0
      mile = round(self.dist_m * MI_PER_M, 1)
      if g > 0 and (self.grade_up is None or g > self.grade_up):
        self.grade_up, self.grade_up_mi = g, mile
      if g < 0 and (self.grade_down is None or g < self.grade_down):
        self.grade_down, self.grade_down_mi = g, mile
    if self._seg is not None:
      self._seg["alt"] = alt

  # --- twice a second, from the driving model -------------------------------------
  def lane(self, offset_m: Optional[float], prob_left: float, prob_right: float, lat_active: bool, v: float):
    if offset_m is None or not lat_active or v * MPH < STEER_MIN_MPH or min(prob_left, prob_right) < LANE_PROB:
      return
    off = abs(offset_m)
    self.lane_n += 1
    self.lane_sum += off
    if self.lane_max is None or off > self.lane_max:
      self.lane_max, self.lane_max_mi = off, round(self.dist_m * MI_PER_M, 1)

  # --- track points -----------------------------------------------------------
  def _track(self, dt, v, motor_kw, mode):
    s = self._seg
    if s is None:
      s = self._seg = {"t": 0.0, "d": 0.0, "kwh": 0.0, "modes": [0.0, 0.0, 0.0], "alt": None}
    s["t"] += dt
    s["d"] += max(v, 0.0) * dt
    s["kwh"] += motor_kw * dt / 3600.0
    s["modes"][mode] += dt
    if s["d"] * MI_PER_M >= self._step_mi:
      self._close_seg()

  def _close_seg(self):
    s, self._seg = self._seg, None
    if s is None or s["t"] <= 0:
      return
    mph = s["d"] / s["t"] * MPH
    kw = s["kwh"] * 3600.0 / s["t"]
    mode = max(range(3), key=lambda i: s["modes"][i])
    ft = None if s["alt"] is None else round(s["alt"] * FT_PER_M)
    self.track.append([round(self.dist_m * MI_PER_M, 2), round(mph, 1), round(kw, 1), ft, mode])
    if len(self.track) > TRACK_MAX:
      self.track = [self._merge(self.track[i], self.track[i + 1]) for i in range(0, len(self.track) - 1, 2)]
      self._step_mi *= 2

  @staticmethod
  def _merge(p, q):
    ft = q[3] if q[3] is not None else p[3]
    return [q[0], round((p[1] + q[1]) / 2, 1), round((p[2] + q[2]) / 2, 1), ft, q[4]]

  def finish(self):
    if self._seg is not None and self._seg["d"] > 0:
      self._close_seg()
    if self._in_slow:
      self.slowdowns += 1
      self.slowdowns_pads += int(self._slow_pads)
      self._in_slow = False

  # --- saving -----------------------------------------------------------------
  _FIELDS = ("dist_m", "gps_m", "gps_s", "alt_start", "alt_end", "alt_min", "alt_max", "climb_m", "drop_m",
             "grade_up", "grade_up_mi", "grade_down", "grade_down_mi", "tilt_up", "tilt_down",
             "motor_kwh", "physics_kwh", "whole_kwh", "whole_s", "regen_kwh", "peak_kw", "peak_regen_kw",
             "slowdowns", "slowdowns_pads", "paddle_pulls", "pad_presses", "mode_mi",
             "lane_n", "lane_sum", "lane_max", "lane_max_mi", "corrections",
             "temp_min", "temp_max", "dark_s", "wiper_s", "heater_s", "time_s",
             "tires_start", "tires_end", "soc_end_car", "track", "_step_mi")

  def to_dict(self) -> dict:
    return {k: getattr(self, k) for k in self._FIELDS}

  @classmethod
  def from_dict(cls, d: Optional[dict]) -> "TripDetail":
    t = cls()
    if isinstance(d, dict):
      for k in cls._FIELDS:
        if k in d and d[k] is not None:
          setattr(t, k, d[k])
    if not isinstance(t.mode_mi, list) or len(t.mode_mi) != 3:
      t.mode_mi = [0.0, 0.0, 0.0]
    if not isinstance(t.track, list):
      t.track = []
    return t

  def summary(self) -> dict:
    """The numbers the report shows. Everything None that wasn't actually recorded."""
    mi = self.dist_m * MI_PER_M
    whole_ok = self.time_s > 0 and self.whole_s >= 0.9 * self.time_s
    return {
      "gps_miles": _r(self.gps_m * MI_PER_M, 2) if self.gps_s > 0 else None,
      "gps_coverage": _r(self.gps_s / self.time_s, 2) if self.time_s > 0 else 0.0,
      "climb_ft": round(self.climb_m * FT_PER_M) if self.alt_start is not None else None,
      "drop_ft": round(self.drop_m * FT_PER_M) if self.alt_start is not None else None,
      "net_ft": round((self.alt_end - self.alt_start) * FT_PER_M) if self.alt_start is not None else None,
      "grade_up_pct": _r(self.grade_up, 1), "grade_up_mi": self.grade_up_mi,
      "grade_down_pct": _r(self.grade_down, 1), "grade_down_mi": self.grade_down_mi,
      "tilt_up_pct": _r(self.tilt_up, 1), "tilt_down_pct": _r(self.tilt_down, 1),
      "motor_kwh": _r(self.motor_kwh), "physics_kwh": _r(self.physics_kwh),
      "whole_kwh": _r(self.whole_kwh) if whole_ok else None,
      "aux_kwh": _r(self.whole_kwh - self.motor_kwh) if whole_ok else None,
      "motor_mi_per_kwh": _r(mi / self.motor_kwh, 2) if self.motor_kwh > 0.05 else None,
      "whole_mi_per_kwh": _r(mi / self.whole_kwh, 2) if whole_ok and self.whole_kwh > 0.05 else None,
      "regen_kwh": _r(self.regen_kwh), "peak_kw": _r(self.peak_kw, 1), "peak_regen_kw": _r(self.peak_regen_kw, 1),
      "slowdowns": self.slowdowns, "slowdowns_regen_only": self.slowdowns - self.slowdowns_pads,
      "paddle_pulls": self.paddle_pulls, "pad_presses": self.pad_presses,
      "miles_you": _r(self.mode_mi[YOU], 2), "miles_steering": _r(self.mode_mi[STEER], 2), "miles_full": _r(self.mode_mi[FULL], 2),
      "lane_avg_in": _r(self.lane_sum / self.lane_n * 39.37, 1) if self.lane_n else None,
      "lane_max_in": _r(self.lane_max * 39.37, 1) if self.lane_max is not None else None, "lane_max_mi": self.lane_max_mi,
      "corrections": self.corrections,
      "temp_min_c": self.temp_min, "temp_max_c": self.temp_max,
      "dark_min": _r(self.dark_s / 60.0, 1), "wiper_min": _r(self.wiper_s / 60.0, 1), "heater_min": _r(self.heater_s / 60.0, 1),
      "tires_start": self.tires_start, "tires_end": self.tires_end, "soc_end_car": self.soc_end_car,
    }
