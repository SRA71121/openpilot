"""
Smart Eco - 6-Hour 12V Test (pure logic + storage, no openpilot imports).

Replaces the old daily 2-hour parked test. The driver starts it from Settings; the next time the
car is shut off, the comma stays awake for 6 hours (instead of its normal shutdown timer) and
records the 12V battery at fixed points:

  On      average of the last minute with the car on (DC-DC running). Recorded, not graded:
          the DC-DC holds the 12V at its own set point, so this mostly shows the converter.
  30 min  car asleep, the first true resting reading
  2 h
  4 h
  6 h     taken just before 6 hours; then the comma shuts off

Each point is a 20-second average. Temperature at each point is the comma's coolest sensor minus
its own idle warmth (rough).

Graded on the 4-hour reading and the 30 min -> 4 h decay against this battery's own normal (its
first BASELINE_TESTS good results), plus the driver's low-warning voltage. The 6-hour point is
recorded for the curve. Monthly by default; after a "Watch" result, the next test at 32 F or warmer
(decided automatically from the car's outside temperature at shutoff) is the confirm test that
tells cold from weak.

Thrown out: plugged in / charged during the test, or the car started (or the comma shut off)
before the 4-hour point.

This is a monitoring aid built from comma and car readings, not a battery test.

Storage: /data/smart_eco/12v_rest.json
"""
import json
import os
from collections import deque
from typing import Dict, List, Optional

try:
  from openpilot.selfdrive.frogpilot.functions import battery_type as bt
except ImportError:
  import battery_type as bt   # run directly by the tests

DATA_PATH = "/data/smart_eco/12v_rest.json"

# 1 min and 15 min are for the curve only: GM keeps charging the 12V for at least 10 minutes after shutoff
# ("pre-sleep"), so the drop after that is the knee. Graded on 30 min -> 4 h.
POINTS = [("1m", 60.0), ("15m", 15 * 60.0), ("30m", 30 * 60.0), ("2h", 2 * 3600.0), ("4h", 4 * 3600.0),
          ("6h", 6 * 3600.0 - 5 * 60.0)]
GRADE_POINT, FIRST_POINT = "4h", "30m"
HOLD_S = 6 * 3600.0                 # comma stays awake this long after shutoff during a test
AVG_S = 20.0                        # each point is the average of this many seconds
ON_AVG_S = 60.0                     # "car on" point: last minute before shutoff
SETTLE_S = 20 * 60.0                # pre-sleep charging (10+ min) and its wind-down: charge detection starts after this
CHARGING_V = 13.8                   # charging, whatever the battery was resting at
# Dec 25: a climb of 0.05 V over the lowest single reading used to count as charging, so a one-second dip (a computer waking
# up) ended a test on a healthy battery. Now it goes by 20-second averages and needs a real charging voltage.
REAL_CHARGE_S = 60.0                # at a charging voltage (battery_type.py) for this long
CLIMB_V = 0.15                      # or a weak, slow charge: this far above where it was resting 20 min after shutoff
CLIMB_S = 5 * 60.0                  # ... for this long (coming back from a load only gets it back to where it was)
CHARGE_END_S = 60.0                 # back down this long = the charging stopped
PLUGGED_S = 60 * 60.0               # charging still going after this long = plugged in, not the car's own top-off
SELF_HEAT_C = 8.0                   # idle comma runs about this much warmer than the cabin
WARM_C = 0.0                        # warm-day confirm test needs 32 F or warmer
BASELINE_TESTS = 3
WATCH_V = 0.15                      # 4-hour reading this far under normal -> watch
WATCH_DECAY_V = 0.08                # 30 min -> 4 h decay this far over normal -> watch
MONTH_S = 30 * 86400.0
TWICE_MONTH_S = 15 * 86400.0       # after something looked low
WEEK_S = 7 * 86400.0                # after a reading low enough to put starting the car at risk
ARM_PARKED_S = 30 * 60.0            # started within this long of parking: count from the shutoff
SAME_TEMP_C = 3.0                   # "about the same temperature" (~5 F) for the cold-to-cold check
WATCH_WAIT_S = 7 * 86400.0          # no warm-day test within a week of a Watch -> load test
MAX_RESULTS = 200

IDLE, ARMED, RUNNING = "idle", "armed", "running"
MONTHLY, WARM = "monthly", "warm"
BASELINE, HEALTHY, WATCH, COLD_NOT_WEAK, LOAD_TEST, THROWN_OUT, CHECK_TYPE = \
  "baseline", "healthy", "watch", "cold_not_weak", "load_test", "thrown_out", "check_type"
VALID = (BASELINE, HEALTHY, WATCH, COLD_NOT_WEAK, LOAD_TEST)
GOOD = (BASELINE, HEALTHY, COLD_NOT_WEAK)


def c_to_f(c: float) -> float:
  return c * 9.0 / 5.0 + 32.0


class RestTest:
  def __init__(self, d: Optional[dict] = None):
    d = d or {}
    self.state: str = d.get("state", IDLE)
    self.mode: str = d.get("mode", MONTHLY)
    self.park_t: Optional[float] = d.get("park_t")
    self.on_v: Optional[float] = d.get("on_v")
    self.points: Dict[str, dict] = d.get("points") or {}
    self.confirm_needed: bool = bool(d.get("confirm_needed", False))
    self.watch_t: Optional[float] = d.get("watch_t")
    self.results: List[dict] = d.get("results") or []
    self.odo_mi: Optional[float] = d.get("odo_mi")   # odometer when the test started (set by the daemon)
    self.start_outside_c: Optional[float] = d.get("start_outside_c")   # the car's outside temperature at shutoff
    self.installed_t: float = 0.0
    self.kind: Optional[int] = d.get("battery_type")   # battery_type.LEAD / LITHIUM; None until first set
    self.type_t: float = d.get("type_t") or 0.0        # results before the type was changed don't count
    self.corr_t: float = 0.0                           # results before the 12V Correction changed don't count (set by the daemon)
    self._undo: Optional[tuple] = None                 # what to put back if the type is switched right back
    # runtime only
    self._started: Optional[bool] = None
    self._on = deque()
    self._last_shutoff_t: Optional[float] = None   # this comma session only
    self._last_on_v: Optional[float] = None
    self._last_outside_c: Optional[float] = None   # the car only reports it while it's on
    self._explicit_warm = False
    self._last_t: Optional[float] = None
    self._win = deque()
    self._rest_ref: Optional[float] = None     # where it was resting when charge detection started
    self._high_since: Optional[float] = None
    self._climb_since: Optional[float] = None
    self._charge_since: Optional[float] = None
    self._charge_peak = 0.0
    self._down_since: Optional[float] = None

  @property
  def spec(self):
    return bt.SPECS[self.kind if self.kind is not None else bt.LEAD]

  def set_type(self, t: float, kind: int, warn_v: float) -> Optional[float]:
    """Battery Type switch. Returns the low-warning voltage to use from now on, or None if nothing changed."""
    if self.kind is None:          # first run with the switch: nothing really changed
      self.kind = kind
      return self.spec.warn if kind != bt.LEAD else None
    if kind == self.kind:
      return None
    old = (self.kind, self.type_t, warn_v, self.confirm_needed, self.watch_t, t)
    if self._undo and self._undo[0] == kind and t - self._undo[5] <= bt.UNDO_S:
      self.kind, self.type_t, warn, self.confirm_needed, self.watch_t, _ = self._undo
      self._undo = None
      return warn
    if self.state != IDLE:
      self.cancel()                # a test can't be judged half by one battery's numbers
    self.kind, self.type_t = kind, t
    self.confirm_needed, self.watch_t = False, None
    self._undo = old
    return self.spec.warn

  @property
  def counts_from(self) -> float:
    """Readings from before the battery was installed, its type was changed or the 12V Correction was changed don't count."""
    return max(self.installed_t, self.type_t, self.corr_t)

  def corrected(self, t: float, change_v: float) -> None:
    """The 12V Correction changed: old and new readings don't compare, so start learning over."""
    if self.state != IDLE:
      self.cancel()
    self.corr_t = t
    self.confirm_needed, self.watch_t, self._undo = False, None, None
    self._on.clear()
    if self._last_on_v is not None:
      self._last_on_v = round(self._last_on_v + change_v, 3)

  # --- driver actions ------------------------------------------------------------
  def arm(self, mode: str) -> None:
    """Start a test. Already parked (shut off since the comma woke up): it starts from that shutoff.
    Otherwise it waits for the next time the car is shut off."""
    self._explicit_warm = mode == WARM
    self.mode = WARM if self._explicit_warm else MONTHLY
    self._reset_run()
    if (self._started is False and self._last_shutoff_t is not None and self._last_t is not None
        and self._last_t - self._last_shutoff_t <= ARM_PARKED_S):
      self.state = RUNNING
      self.park_t, self.on_v = self._last_shutoff_t, self._last_on_v
      self._begin()
    else:
      self.state = ARMED

  def _begin(self) -> None:
    """The test just started (car shut off). The car's outside temperature right then decides warm or cold: below 32 F
    it's a cold test; 32 F or warmer it's a warm test, which after a Watch result doubles as the warm-day check."""
    self.start_outside_c = self._last_outside_c
    if not self._explicit_warm:
      warm = self.start_outside_c is not None and self.start_outside_c >= WARM_C
      self.mode = WARM if (warm and self.confirm_needed) else MONTHLY

  def cancel(self) -> None:
    self.state = IDLE
    self._reset_run()

  def _reset_run(self) -> None:
    self.park_t, self.on_v, self.points, self.odo_mi = None, None, {}, None
    self.start_outside_c = None
    self._win.clear()
    self._rest_ref = self._high_since = self._climb_since = None
    self._charge_since, self._charge_peak, self._down_since = None, 0.0, None

  def hold_wanted(self, t: float) -> bool:
    """Keep the comma awake past its normal shutdown timer?"""
    return self.state == RUNNING and self.park_t is not None and t - self.park_t < HOLD_S + 60.0

  # --- feed ----------------------------------------------------------------------
  def update(self, t: float, volts: float, started: bool, temp_c: Optional[float], warn_v: float,
             outside_c: Optional[float] = None) -> Optional[dict]:
    """Feed every reading (about once a second). outside_c: the car's outside temperature (only while it's on).
    Returns a result dict when a test ends."""
    result = None
    if started and outside_c is not None:
      self._last_outside_c = outside_c
    if volts < 9.0 or volts > 20.0:
      return None                   # under 9 V = not on a car battery (e.g. the comma on a USB charger indoors)

    self._last_t = t
    if started:
      self._on.append((t, volts))
      while self._on and t - self._on[0][0] > ON_AVG_S:
        self._on.popleft()
    elif self._started:
      # just shut off: remember it, so a test started from Settings while parked counts from here
      self._last_shutoff_t = t
      self._last_on_v = round(sum(v for _, v in self._on) / len(self._on), 3) if self._on else None
      self._on.clear()

    if self.state == ARMED:
      if not started and self._started:
        self.on_v = self._last_on_v
        self.park_t = t
        self.state = RUNNING
        self.points = {}
        self._win.clear()
        self._begin()
    elif self.state == RUNNING:
      if self.park_t is None:
        self.park_t = t                     # shouldn't happen; start counting now
      if started:
        result = self._stop_early(t, "The car was started", warn_v)
      else:
        result = self._running(t, volts, temp_c, warn_v)

    self._started = started
    return result

  def _running(self, t: float, volts: float, temp_c: Optional[float], warn_v: float) -> Optional[dict]:
    rest = t - self.park_t
    self._win.append((t, volts, temp_c))
    while self._win and t - self._win[0][0] > AVG_S:
      self._win.popleft()
    if self._charge_since is not None:
      return self._charging(t, volts, warn_v)
    if rest > SETTLE_S:
      avg = self._avg()
      if avg is not None:
        if self._rest_ref is None:
          self._rest_ref = avg
        self._high_since = self._since(self._high_since, avg >= CHARGING_V or (avg >= self.spec.charge_v and avg > self._rest_ref + CLIMB_V), t)
        self._climb_since = self._since(self._climb_since, avg > self._rest_ref + CLIMB_V, t)
        if self._high_since is not None and t - self._high_since >= REAL_CHARGE_S:
          return self._start_charge(self._high_since, avg)
        if self._climb_since is not None and t - self._climb_since >= CLIMB_S:
          return self._start_charge(self._climb_since, avg)
    for name, at in POINTS:
      if name not in self.points and rest >= at:
        vs = [v for _, v, _ in self._win]
        temps = [c for _, _, c in self._win if c is not None]
        self.points[name] = {"v": round(sum(vs) / len(vs), 3), "after_s": round(rest),
                             "temp_c": round(min(temps) - SELF_HEAT_C, 1) if temps else None}
    if POINTS[-1][0] in self.points:
      return self._finish(t, warn_v)
    return None

  # --- the 12V got charged mid-test --------------------------------------------------
  # Plugged in: the charger keeps the DC-DC running for hours. The car's own top-off (GM's Enhanced Battery
  # Support Mode, when it decides the 12V is low) runs a while and stops, which shows as a quick step down.
  @staticmethod
  def _since(since: Optional[float], on: bool, t: float) -> Optional[float]:
    return None if not on else (t if since is None else since)

  def _avg(self) -> Optional[float]:
    """20-second average, once there's most of 20 seconds to go on."""
    if len(self._win) < 3 or self._win[-1][0] - self._win[0][0] < AVG_S - 5.0:
      return None
    return sum(v for _, v, _ in self._win) / len(self._win)

  def _start_charge(self, since: float, avg: float) -> None:
    self._charge_since, self._charge_peak, self._down_since = since, avg, None
    return None

  def _charge_text(self) -> str:
    return (f"The voltage went from {self._rest_ref:.2f} to {self._charge_peak:.2f} V, starting "
            f"{(self._charge_since - self.park_t) / 60.0:.0f} minutes after shutoff.")

  def _charging(self, t: float, volts: float, warn_v: float) -> Optional[dict]:
    avg = self._avg()
    if avg is not None:
      self._charge_peak = max(self._charge_peak, avg)
      # over when it falls more than halfway back to where it was resting (or out of charging voltage, on lead-acid)
      half = self._rest_ref + max((self._charge_peak - self._rest_ref) / 2.0, CLIMB_V / 2.0)
      floor = min(half, max(self.spec.charge_v, self._rest_ref + CLIMB_V / 2.0))
      self._down_since = self._since(self._down_since, avg < floor, t)
      if self._down_since is not None and t - self._down_since >= CHARGE_END_S:
        return self._self_topoff(t, (self._down_since - self._charge_since) / 60.0)
    if t - self._charge_since >= PLUGGED_S:
      return self._throw_out(t, f"The battery was being charged for over an hour, so the car was likely plugged in. {self._charge_text()} "
                                "Start the test again.")
    return None

  def _self_topoff(self, t: float, mins: float) -> dict:
    # readings taken once the charging had started aren't resting readings: drop them
    cut = (self._charge_since - self.park_t) - AVG_S
    self.points = {k: v for k, v in self.points.items() if v["after_s"] < cut}
    note = (f"The car recharged the 12V on its own during the test (about {mins:.0f} minutes, unplugged). {self._charge_text()} "
            "It does that when it decides the 12V is low. If you plugged in, ignore this and start the test again.")
    if self.mode == WARM:
      verdict, self.confirm_needed = LOAD_TEST, False
    else:
      verdict, self.confirm_needed, self.watch_t = WATCH, True, t
    return self._record(self._row(t, verdict, note))

  def resume_after_restart(self, t: float, warn_v: float) -> Optional[dict]:
    """The comma restarted while a test was running (powered off early, or the car started)."""
    if self.state != RUNNING:
      return None
    hours = (t - self.park_t) / 3600.0 if self.park_t else 0.0
    if self.points.get(GRADE_POINT):
      return self._finish(t, warn_v, note=f"Ended early (about {min(hours, 6.0):.1f} hours); graded on the 4-hour reading.")
    last = max((p["after_s"] for p in self.points.values()), default=0) / 3600.0
    when = f"about {last:.1f} hours in" if last else "in the first 30 minutes"
    return self._throw_out(t, f"The comma shut off {when}, before the 4-hour reading. That can happen when the 12V gets "
                              "low enough for the comma to protect it. Start the test again.")

  def _stop_early(self, t: float, why: str, warn_v: float) -> dict:
    if self.points.get(GRADE_POINT):
      return self._finish(t, warn_v, note=f"{why} before 6 hours; graded on the 4-hour reading.")
    return self._throw_out(t, f"{why} before the 4-hour reading. Start the test again.")

  # --- results -------------------------------------------------------------------
  def _row(self, t: float, verdict: str, note: str) -> dict:
    temps = [p["temp_c"] for p in self.points.values() if p.get("temp_c") is not None]
    return {"t": round(t, 1), "start_t": round(self.park_t, 1) if self.park_t else None,
            "odo_mi": round(self.odo_mi) if self.odo_mi is not None else None, "mode": self.mode, "on_v": self.on_v,
            "points": {k: v["v"] for k, v in self.points.items()},
            "temp_c": min(temps) if temps else None, "outside_c": self.start_outside_c,
            "kind": self._kind(), "verdict": verdict, "note": note}

  def grade_temp(self, comma_temp_c: Optional[float]) -> Optional[float]:
    """Temperature used for grading: the car's outside temperature at shutoff, else the comma's own (rough)."""
    return self.start_outside_c if self.start_outside_c is not None else comma_temp_c

  def _kind(self) -> Optional[str]:
    temps = [p["temp_c"] for p in self.points.values() if p.get("temp_c") is not None]
    t = self.grade_temp(min(temps) if temps else None)
    return None if t is None else ("warm" if t >= WARM_C else "cold")

  def _record(self, r: dict) -> dict:
    self.results.append(r)
    if len(self.results) > MAX_RESULTS:
      self.results = self.results[-MAX_RESULTS:]
    self.state = IDLE
    self._reset_run()
    return r

  def _throw_out(self, t: float, note: str) -> dict:
    return self._record(self._row(t, THROWN_OUT, note))

  def _finish(self, t: float, warn_v: float, note: str = "") -> dict:
    p = {k: v["v"] for k, v in self.points.items()}
    temp = self.grade_temp(self._row(t, "", "")["temp_c"])
    if self.mode == WARM and temp is not None and temp < WARM_C:
      return self._throw_out(t, "Too cold for a warm test. It will run as a regular test on a day at 32 F or warmer.")
    v4 = p[GRADE_POINT]
    known = any(r["verdict"] in GOOD for r in self._valid())   # it has read right for this type before: believe a low reading
    if not known and not bt.fits(self.kind if self.kind is not None else bt.LEAD, v4):
      return self._record(self._row(t, CHECK_TYPE, bt.mismatch_text(self.kind if self.kind is not None else bt.LEAD, v4)))
    decay = p[FIRST_POINT] - v4 if FIRST_POINT in p else 0.0
    low = self._is_low(v4, decay, warn_v)
    if self.mode == WARM:
      verdict = LOAD_TEST if low else COLD_NOT_WEAK
      self.confirm_needed = False
    elif low and temp is not None and temp >= WARM_C:
      verdict = LOAD_TEST
      self.confirm_needed = False
      note = (note + " " if note else "") + "Low at 32 F or warmer, so the cold doesn't explain it."
    elif low and self._healthy_at_same_temp(temp):
      verdict = LOAD_TEST
      self.confirm_needed = False
      note = (note + " " if note else "") + "Earlier tests at about this temperature were fine, so cold alone doesn't explain it."
    elif low:
      verdict, self.confirm_needed, self.watch_t = WATCH, True, t
    elif len(self._valid()) < BASELINE_TESTS:
      verdict = BASELINE
    else:
      verdict = HEALTHY
    return self._record(self._row(t, verdict, note))

  def _healthy_at_same_temp(self, temp: Optional[float]) -> bool:
    if temp is None:
      return False
    return any(r["verdict"] in (HEALTHY, BASELINE) and r.get("temp_c") is not None and abs(r["temp_c"] - temp) <= SAME_TEMP_C
               for r in self._valid())

  def check_watch_wait(self, now: float) -> Optional[dict]:
    """A week after a Watch with no warm-day test: stop waiting and recommend a load test."""
    if self.confirm_needed and self.state == IDLE and self.watch_t and now - self.watch_t >= WATCH_WAIT_S:
      self.confirm_needed = False
      self.mode = MONTHLY
      return self._record({"t": round(now, 1), "mode": "watch_wait", "on_v": None, "points": {}, "temp_c": None,
                           "verdict": LOAD_TEST, "note": "No test at 32 F or warmer within a week of the Watch result."})
    return None

  def _valid(self) -> List[dict]:
    return [r for r in self.results if r.get("verdict") in VALID and r["t"] >= self.counts_from]

  def normal(self) -> Optional[tuple]:
    """(4-hour volts, 30 min -> 4 h decay) normal for the current battery."""
    good = [r for r in self._valid() if r["verdict"] in GOOD and GRADE_POINT in r.get("points", {})][-6:]
    if len(good) < BASELINE_TESTS:
      return None
    v4 = sorted(r["points"][GRADE_POINT] for r in good)
    dec = sorted(r["points"].get(FIRST_POINT, r["points"][GRADE_POINT]) - r["points"][GRADE_POINT] for r in good)
    return v4[len(v4) // 2], dec[len(dec) // 2]

  def _is_low(self, v4: float, decay: float, warn_v: float) -> bool:
    if v4 < warn_v:
      return True
    n = self.normal()
    return n is not None and (v4 < n[0] - WATCH_V or decay > n[1] + WATCH_DECAY_V)

  # --- reminders -----------------------------------------------------------------
  def test_gap_s(self, warn_v: float, lowest_park_v: Optional[float] = None) -> float:
    """How often to test. Same rules all year:
      monthly           normally
      every 2 weeks     after a test reading or a parked reading (last 30 days) under the low-warning voltage,
                        or a Watch / load-test result
      weekly            if the next test is still low, or after a reading 0.3 V or more under the low-warning
                        voltage (starting the car at risk)
    Back to monthly after two normal tests in a row (and no low parked readings)."""
    valid = [r for r in self._valid() if r.get("points")]
    lows = [min(r["points"].values()) for r in valid[-2:]]
    if lowest_park_v is not None:
      lows.append(lowest_park_v)
    def normal(r):
      return r["verdict"] in GOOD and min(r["points"].values()) >= warn_v
    if len(valid) >= 2 and normal(valid[-1]) and normal(valid[-2]) and (lowest_park_v is None or lowest_park_v >= warn_v):
      return MONTH_S
    if lows and min(lows) < warn_v - self.spec.critical_below:
      return WEEK_S
    def low(r):
      return r["verdict"] in (WATCH, LOAD_TEST) or min(r["points"].values()) < warn_v
    if len(valid) >= 2 and low(valid[-1]) and low(valid[-2]):
      return WEEK_S                 # still low on the next test after going to every 2 weeks
    if (lows and min(lows) < warn_v) or any(r["verdict"] in (WATCH, LOAD_TEST) for r in valid[-2:]):
      return TWICE_MONTH_S
    return MONTH_S

  def monthly_due(self, now: float, warn_v: float = 0.0, lowest_park_v: Optional[float] = None) -> bool:
    """Is the next scheduled test due? (monthly, every 2 weeks or weekly; see test_gap_s)"""
    if self.state != IDLE or self.confirm_needed:
      return False
    monthly = [r for r in self._valid() if r.get("mode") != WARM]
    return not monthly or now - monthly[-1]["t"] >= self.test_gap_s(warn_v, lowest_park_v)

  def warm_recheck_due(self) -> bool:
    """After a Watch: it's 32 F or warmer right now (car on), so the next test counts as the warm-day check."""
    return (self.confirm_needed and self.state == IDLE and self._last_outside_c is not None
            and self._last_outside_c >= WARM_C)

  def last_valid_verdict(self) -> Optional[str]:
    v = self._valid()
    return v[-1]["verdict"] if v else None

  # --- storage -------------------------------------------------------------------
  def to_dict(self) -> dict:
    return {"state": self.state, "mode": self.mode, "park_t": self.park_t, "on_v": self.on_v, "points": self.points,
            "confirm_needed": self.confirm_needed, "watch_t": self.watch_t, "odo_mi": self.odo_mi,
            "start_outside_c": self.start_outside_c, "battery_type": self.kind, "type_t": self.type_t, "results": self.results}

  def save(self, path: str = DATA_PATH) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
      json.dump(self.to_dict(), f)
    os.replace(tmp, path)

  @classmethod
  def load(cls, path: str = DATA_PATH) -> "RestTest":
    try:
      with open(path) as f:
        return cls(json.load(f))
    except (OSError, ValueError, AttributeError, TypeError):
      return cls()


VERDICT_TEXT = {
  BASELINE: "Learning normal",
  HEALTHY: "Healthy",
  WATCH: "Watch",
  COLD_NOT_WEAK: "Cold, not weak",
  LOAD_TEST: "Get it load tested",
  THROWN_OUT: "Thrown out",
  CHECK_TYPE: "Check Battery Type",
}


CHARGE_FIRST = ("Check the terminals: no corrosion between the battery posts and the clamps, and the clamps tight. Then charge "
                "it fully with a battery charger; plugging in the car DOES NOT fully charge the 12V. Follow the 12V Charging Notes "
                "(Settings, Service, Monthly vehicle check). Then run the test again. If it's still low after a full charge, the battery itself is the problem. ")

LOAD_TEST_PREP = "If it's still low, follow the 12V Load Test Notes (Settings, Service, Monthly vehicle check)."

RECHARGE_WINDOW_S = 2 * 86400   # how long the "recharge after the test" note stays up


VERDICT_MEANING = {
  BASELINE: "Recording what normal looks like for this battery. No grade yet.",
  HEALTHY: "The 4-hour reading and the drop are in line with this battery's normal. Nothing to do.",
  WATCH: "It read lower or dropped faster than its normal. Cold weather or an aging battery can both do this. " + CHARGE_FIRST +
         "The next test on a day at 32\u00B0F or warmer tells which; the comma reminds you when it's warm enough. "
         "If there's no day at 32\u00B0F or warmer within a week, this will change to \"Get it load tested.\"",
  COLD_NOT_WEAK: "A test at 32\u00B0F or warmer came back normal, so the earlier low reading was the cold. In very cold weather, a battery "
                 "warmer or heating pad made for car batteries can help keep a lead-acid battery strong.",
  LOAD_TEST: ("Have the battery load tested before replacing it. First check the terminals: no corrosion between the battery "
              "posts and the clamps, and the clamps tight. Then charge it fully with a battery charger; plugging in the car DOES NOT "
              "fully charge the 12V. Follow the 12V Charging Notes (Settings, Service, Monthly vehicle check), then run the test again. " + LOAD_TEST_PREP),
}


# green = healthy, blue = cold (not weak), yellow = keep an eye on it, orange = act; no red on purpose. Gray = no grade.
VERDICT_COLOR = {
  BASELINE: "#9A9A9A",
  HEALTHY: "#34C759",
  COLD_NOT_WEAK: "#4DA3FF",
  WATCH: "#FFD000",
  LOAD_TEST: "#FF8C1A",
  THROWN_OUT: "#9A9A9A",
  CHECK_TYPE: "#FFD000",
}


def recharge_due(test: RestTest, now: float) -> bool:
  """A test finished in the last 2 days: remind to recharge the 12V with a battery charger."""
  if test.state != IDLE:
    return False
  for r in reversed(test.results):
    if r.get("mode") == "watch_wait":
      continue
    return r.get("verdict") in VALID and bool(r.get("points")) and 0 <= now - r.get("t", 0) < RECHARGE_WINDOW_S
  return False


def verdict_color(test: RestTest) -> str:
  """Color for the status line: the last result's color, gray while armed/running or with no results."""
  if test.state != IDLE or not test.results:
    return VERDICT_COLOR[BASELINE]
  return VERDICT_COLOR.get(test.results[-1]["verdict"], VERDICT_COLOR[BASELINE])


def meaning_line(test: RestTest) -> str:
  """What the last result means (empty while a test is armed or running, or if it was thrown out)."""
  if test.state != IDLE or not test.results:
    return ""
  r = test.results[-1]
  note = r.get("note") or ""
  return (VERDICT_MEANING.get(r["verdict"], "") + (" " + note if note else "")).strip()


def status_line(test: RestTest) -> str:
  """One line for Settings: what the test is doing now, or the last result."""
  if test.state == ARMED:
    return "6-hour test armed: starts when you shut the car off. Don't charge the car until it's done."
  # (a test started while parked goes straight to running)
  if test.state == RUNNING:
    done = ", ".join(f"{k} {v['v']:.2f} V" for k, v in test.points.items())
    return "Test running: don't charge the car until it's done" + (f" ({done})" if done else "")
  r = test.results[-1] if test.results else None
  if not r:
    return "No tests yet"
  if r["verdict"] in VALID and GRADE_POINT not in (r.get("points") or {}):
    return f"Last: {VERDICT_TEXT[r['verdict']]}"   # ended early: the note says why
  if r["verdict"] in VALID:
    pts = r["points"]
    tc = r.get("outside_c") if r.get("outside_c") is not None else r.get("temp_c")
    temp = f", {c_to_f(tc):.0f} F" if tc is not None else ""
    temp += f", {r['kind']} test" if r.get("kind") else ""
    temp += ", before 12V Correction" if r["t"] < test.corr_t else ""
    order = [name for name, _ in POINTS if name in pts]
    first, end = pts.get(FIRST_POINT, pts[order[0]]), pts[order[-1]]   # 1 and 15 min are curve-only
    return f"Last: {VERDICT_TEXT[r['verdict']]} ({first:.2f} to {end:.2f} V{temp})"
  return f"Last: {VERDICT_TEXT.get(r['verdict'], r['verdict'])}"
