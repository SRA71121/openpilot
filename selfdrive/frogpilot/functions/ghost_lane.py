"""
Smart Eco fork: Ghost Lane (Stephen's idea; rebuilt Dec 29 2026) - when the lane lines vanish, keep going the way the road was going.

Dec 29, 8:29:49 PM, 23 mph: crossing an intersection the paint ended and the road rose past the stop line. With nothing to
follow, the camera's plan jumped between straight on and a left turn many times a second, and the wheel swung about 30
degrees left in under a second.

The first version (lane_widen.py, Dec 19-21) steered the car toward where it thought the lane was, and grabbed the wheel
when nothing was wrong (Dec 22). This one never steers: it only limits how far the comma may turn away from what the road was doing
while the lines were last clear. The driver, a signal or real paint ends it at once.

  - Starts only after both lines were clear for a while on a straight road, with no curve in the plan, and then both are gone.
  - Lets go: paint back, wheel touched, signal, lane change, under ~15 mph, or after MAX_S (the limit opens up over FADE_S).
  - A real turn builds steadily to one side; confusion jumps back and forth. A plan that stays to one side for STEADY_S is
    a real turn, and it lets go.

The turn lane part (hold off the center line when a lane opens on the right) is its own step, still to come.
"""
import math
from collections import deque

MIN_SPEED = 6.7         # m/s, ~15 mph
CLEAR_PROB = 0.8        # both lines at least this sure...
CLEAR_S = 2.0           # ...for this long = the road is known
LOST_PROB = 0.5         # both lines under this = gone
FRESH_S = 3.0           # from clear to gone within this (they fade over 1-2 s)
STRAIGHT_NOW = 0.3      # m/s^2 of cornering while the lines were clear
STRAIGHT_AHEAD = 0.5    # m/s^2 planned over the next ~3 s while the lines were clear
STRAIGHT_DEG = 10.0     # steering angle to start
LIMIT = 0.2             # m/s^2 either side of what the road was doing: enough to stay settled, not enough to swing
MAX_S = 6.0
FADE_S = 1.5
OPEN = 3.0              # m/s^2 at the end of the fade: no limit in practice
BACK_PROB, BACK_S = 0.6, 0.3
STEADY_M = 0.4          # the plan this far to one side ~2.5 s ahead...
STEADY_S = 0.5          # ...without a break = a real turn


class GhostLane:
  def __init__(self):
    self.active = False
    self.why = ""            # what ended the last one, for the log and the tests
    self.held = 0.0
    self.k0 = 0.0            # the road's own bend while the lines were clear, 1/m, + = right
    self.lo = self.hi = 0.0
    self.lines = (0.0, 0.0)  # the ghost lines at the car, m, + = right
    self.width = 0.0
    self.pos0 = 0.0          # where the car sat in the lane, + = left of center
    self._forget()

  def _forget(self):
    self.clear_s = 0.0
    self.since = 1e9
    self.ks = deque(maxlen=40)
    self.near = None
    self.ahead = 0.0
    self.side, self.side_s = 0, 0.0
    self.back_s = 0.0
    self.heading = self.drift = 0.0

  def _end(self, why):
    self.active, self.why, self.held = False, why, 0.0
    self._forget()

  def update(self, dt: float, on: bool, v_ego: float, steer_deg: float, steering_pressed: bool, blinker: bool, lane_changing: bool,
             l0: float, r0: float, lp: float, rp: float, k: float, ahead_accel: float, plan_y: float, yaw_rate: float = 0.0) -> bool:
    """k: the curvature the camera's plan wants now. ahead_accel: the most cornering it plans over the next ~3 s (m/s^2).
    plan_y: where the plan has the car ~2.5 s from now (m, + = right). Returns True while the limit is on."""
    if not all(math.isfinite(x) for x in (v_ego, l0, r0, lp, rp, k, ahead_accel, plan_y, yaw_rate)):
      self._end("bad data")
      return False
    stop = not on or v_ego < MIN_SPEED or steering_pressed or blinker or lane_changing

    side = 1 if plan_y > STEADY_M else -1 if plan_y < -STEADY_M else 0
    self.side_s = self.side_s + dt if side != 0 and side == self.side else 0.0
    self.side = side

    if self.active:
      self.held += dt
      self.back_s = self.back_s + dt if lp > BACK_PROB and rp > BACK_PROB else 0.0
      if stop:
        self._end("driver")
      elif self.back_s >= BACK_S:
        self._end("paint")
      elif self.side_s >= STEADY_S:
        self._end("turn")
      elif self.held >= MAX_S + FADE_S:
        self._end("time")
      if not self.active:
        return False
      self.heading += yaw_rate * dt
      self.drift += v_ego * math.sin(self.heading) * dt
      self.lines = (self.near[0] - self.drift, self.near[1] - self.drift)
      self._set_limit(v_ego)
      return True

    if stop:
      self._forget()
      return False
    if lp > CLEAR_PROB and rp > CLEAR_PROB:
      self.clear_s += dt
      self.ks.append(k)
      self.near = (l0, r0)
      self.ahead = ahead_accel
      if self.clear_s >= CLEAR_S:
        self.since = 0.0
      return False
    self.clear_s = 0.0
    self.since += dt
    if lp >= LOST_PROB or rp >= LOST_PROB or self.since > FRESH_S or not self.ks or abs(steer_deg) > STRAIGHT_DEG:
      return False
    k0 = sum(self.ks) / len(self.ks)
    if abs(k0) * v_ego ** 2 > STRAIGHT_NOW or abs(self.ahead) > STRAIGHT_AHEAD or self.side_s >= STEADY_S:
      return False
    self.active, self.why, self.held, self.k0 = True, "", 0.0, k0
    self.back_s = self.heading = self.drift = 0.0
    self.lines, self.width = self.near, self.near[1] - self.near[0]
    self.pos0 = (self.near[0] + self.near[1]) / 2.0
    self._set_limit(v_ego)
    return True

  def _set_limit(self, v_ego):
    a = LIMIT + (OPEN - LIMIT) * min(max((self.held - MAX_S) / FADE_S, 0.0), 1.0)
    self.lo, self.hi = self.k0 - a / v_ego ** 2, self.k0 + a / v_ego ** 2

  def limit(self, k: float) -> float:
    """The camera's curvature, kept near what the road was doing. Never adds steering of its own."""
    return min(max(k, self.lo), self.hi) if self.active else k

  @property
  def left(self) -> float:
    return max(MAX_S - self.held, 0.0) if self.active else 0.0


def plan_offset(ys, idx: int = 16) -> float:
  """Where the plan has the car ~2.5 s from now (T_IDXS[16]), 0 if there's no plan."""
  return float(ys[idx]) if len(ys) > idx else 0.0
