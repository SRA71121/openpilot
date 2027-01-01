"""
Smart Eco fork: Lane Hold (Stephen's spec, Dec 18 2026).

For cyclists, pedestrians, parked cars or odd traffic: you steer the car over in (or past) the lane yourself and hold
it there. After you've held that spot for the Hold After time (default 4 s, 3-5 s range), the car takes over and keeps
that spot for the Hold For time (default 8 s), counting down on screen, then eases back to center.

  - Only above 20 mph, only on a straight road (steering under 10 degrees), only while both lane lines are seen.
  - While it counts down to taking over, the car's hands-on-wheel signal can drop out for a moment even though
    you're holding steady (it did at 2:39 on Dec 19); a dropout under half a second doesn't restart the count.
  - Ends right away if you move the wheel again, a curve comes, speed drops under 20 mph, the lines are lost or a
    lane change starts. Easing back is gentle: about 6 in a second (lane_offset.py; was 2, plus a slow let-go).
  - Dec 25: while you steer the car over on purpose, the pull back toward center is eased off (easing), so you aren't
    fighting it. Only while you're pushing away from center; it never helps push you further over.
  - Dec 25: can't start with the turn signal on or coming out of a turn. After either one it waits TURN_WAIT_S and then for
    you to relax the wheel or be back near center (Dec 22, 10:08: it locked in right after a signaled left turn).
  - Dec 25: just steering around something never counts: braking or slowing hard blocks it (and 2 s after), and pushing
    back toward center cancels the count and firms the wheel right up.
  - How far is your call, up to about 3 ft either way from center (past the line is allowed).
  - Jan 1 2027 (Stephen): the wheel was still fighting him and a let-go during the countdown snapped the car back (Dec 31).
    Now the pull back to center goes away completely after half a second of steering over, and once it has, letting go
    means "hold here": it takes over right there. The screen says "let go to hold" after about a second. Still wheel only.

The steering itself is done by lane_offset.py (the same capped, slow nudge the Lane Position Buttons use), so this
file only decides WHEN to hold and WHERE. Model frame: position + = car LEFT of lane center.
"""
from typing import Optional, Tuple

MIN_SPEED = 9.0            # m/s, ~20 mph
STRAIGHT_DEG = 10.0        # steering angle above this = a curve
MIN_OFFSET_M = 0.25        # you must move at least ~10 in off center for it to count
STEADY_M = 0.15            # while arming, staying within ~6 in of the spot counts as holding it
MAX_HOLD_M = 0.9           # ~3 ft either way from center
PRESS_GAP_S = 0.5          # while arming, a hands-on-wheel dropout shorter than this does not reset the countdown
RELEASE_S = 0.5            # once holding, you must let go of the wheel this long before a new touch ends it
DEFAULT_ARM_S = 4.0
DEFAULT_HOLD_S = 8.0
TURN_DEG = 45.0            # steering past this = a real turn
TURN_WAIT_S = 4.0          # after a turn or the signal going off, wait at least this long
EASE_AFTER_S = 0.5         # a steady push this long = you mean it (was 2.0); steering over and back quicker changes nothing
READY_S = 1.0              # held about this long: the screen says let go to hold
BACK_S = 0.2               # pushing back toward center this long = you're done: start over
SLOW_ACCEL = -1.0          # m/s^2: slowing harder than this = getting around something, not a Move Over
SLOW_WAIT_S = 2.0          # and not for this long after
EASE_MIN_M = 0.15          # already ~6 in off center, on the side you're pushing toward: near center the wheel feels as always
EASE_FRACTION = 1.0        # take away all of the pull back to center while you steer over (was 0.7: it still fought him)
ROAD_LOOK_M = (20.0, 40.0)  # where the lane center is measured to tell how much the road itself bends

IDLE, ARMING, HOLDING = "idle", "arming", "holding"


def clip(x, lo, hi):
  return lo if x < lo else hi if x > hi else x


class LaneHold:
  def __init__(self):
    self.state = IDLE
    self.anchor = 0.0
    self.t = 0.0
    self.target = 0.0
    self.remaining = 0.0
    self.released_s = 0.0
    self.released = False
    self.gap_s = 0.0
    self.turn_wait = 0.0    # s left before it may start after a turn or signal
    self.need_rest = False  # after a turn: relax the wheel or get back near center first
    self.rest_s = 0.0
    self.push_s = 0.0
    self.back_s = 0.0
    self.slow_wait = 0.0
    self.easing = False     # the driver is steering over on purpose: ease off the pull to center
    self.arm_left = 0.0     # while arming: seconds until it takes over (for the screen and the log)
    self.ready = False      # while arming: letting go now holds this spot (the screen says so)

  def _take_over(self, hold_s: float) -> Tuple[Optional[float], str, float]:
    self.state = HOLDING
    self.ready = False
    self.target = clip(self.anchor, -MAX_HOLD_M, MAX_HOLD_M)
    self.remaining = hold_s
    self.released = False
    self.released_s = 0.0
    return self.target, ("L" if self.target > 0 else "R"), self.remaining

  def _end(self):
    self.state = IDLE
    self.ready = False
    self.gap_s = 0.0
    self.t = 0.0
    self.remaining = 0.0

  def _after_turn(self, dt: float, blinker: bool, steer_angle_deg: float, steering_pressed: bool, pos: Optional[float]) -> bool:
    if blinker or abs(steer_angle_deg) > TURN_DEG:
      self.turn_wait, self.need_rest, self.rest_s = TURN_WAIT_S, True, 0.0
      return True
    self.turn_wait = max(self.turn_wait - dt, 0.0)
    if self.need_rest:
      self.rest_s = 0.0 if steering_pressed else self.rest_s + dt
      if self.rest_s >= RELEASE_S or (pos is not None and abs(pos) < MIN_OFFSET_M):
        self.need_rest = False
    return self.turn_wait > 0.0 or self.need_rest

  def update(self, dt: float, enabled: bool, v_ego: float, steer_angle_deg: float, steering_pressed: bool,
             lines_ok: bool, pos: Optional[float], lane_changing: bool,
             arm_s: float = DEFAULT_ARM_S, hold_s: float = DEFAULT_HOLD_S, blinker: bool = False,
             torque: float = 0.0, slowing: bool = False) -> Tuple[Optional[float], str, float]:
    """torque: the driver's own push on the wheel, + = left.
    Returns (target position in m or None, side 'L'/'R'/'', seconds left)."""
    blocked = self._after_turn(dt, blinker, steer_angle_deg, steering_pressed, pos)
    self.slow_wait = SLOW_WAIT_S if slowing else max(self.slow_wait - dt, 0.0)
    if self.state != HOLDING and self.slow_wait > 0.0:   # slowing for the cyclist mid-hold doesn't drop the hold
      blocked = True
    back = steering_pressed and pos is not None and pos * torque < 0.0
    self.back_s = self.back_s + dt if back else 0.0
    if self.state != HOLDING and self.back_s >= BACK_S:
      blocked = True
    usable = (enabled and v_ego > MIN_SPEED and abs(steer_angle_deg) < STRAIGHT_DEG and lines_ok and pos is not None
              and not lane_changing and not blocked)

    # steering away from center on purpose (both the push and the car on the same side)
    outward = usable and steering_pressed and abs(pos) >= EASE_MIN_M and pos * torque > 0.0
    self.push_s = self.push_s + dt if outward else 0.0
    self.easing = self.state != HOLDING and (self.push_s >= EASE_AFTER_S or (self.easing and usable and not back and self.state == ARMING))

    if self.state == HOLDING:
      self.remaining -= dt
      if steering_pressed:
        if self.released:
          self._end()   # you moved the wheel: hand it back right away
          return None, "", 0.0
        self.released_s = 0.0
      else:
        self.released_s += dt
        if self.released_s >= RELEASE_S:
          self.released = True
      if not usable or self.remaining <= 0.0:
        self._end()
        return None, "", 0.0
      return self.target, ("L" if self.target > 0 else "R"), max(self.remaining, 0.0)

    # you steered over, the pull back is already gone, and you let go: hold right here (no countdown, no snap back)
    if self.state == ARMING and self.easing and usable and not steering_pressed and abs(pos) >= MIN_OFFSET_M:
      return self._take_over(hold_s)
    if self.state == ARMING and usable and not steering_pressed and abs(pos) >= MIN_OFFSET_M:
      self.gap_s += dt
      if self.gap_s < PRESS_GAP_S:
        self.t += dt   # brief dropout of the hands-on-wheel signal: keep counting
        self.arm_left = max(arm_s - self.t, 0.0)
        return None, "", 0.0
    if not usable or not steering_pressed or abs(pos) < MIN_OFFSET_M:
      self._end()
      return None, "", 0.0

    if self.state == IDLE or abs(pos - self.anchor) > STEADY_M:
      self.state = ARMING
      self.anchor = pos
      self.t = 0.0
    self.gap_s = 0.0
    self.t += dt
    self.anchor += (pos - self.anchor) * min(dt / 1.0, 1.0)   # follow small settling while you hold it
    self.arm_left = max(arm_s - self.t, 0.0)
    self.ready = self.easing and self.t >= READY_S
    if self.t >= arm_s:
      return self._take_over(hold_s)
    return None, "", 0.0


def road_curvature(xs, left_y, right_y) -> float:
  """How much the road itself bends (1/m, + = right), from the lane center at the car, ~20 m and ~40 m ahead. What's left
  of the model's steering after this is its pull toward the center of the lane."""
  near = next((i for i, x in enumerate(xs) if x >= ROAD_LOOK_M[0]), None)
  far = next((i for i, x in enumerate(xs) if x >= ROAD_LOOK_M[1]), None)
  if near is None or far is None or far <= near or near == 0:
    return 0.0
  x0, x1, x2 = xs[0], xs[near], xs[far]
  c0, c1, c2 = ((left_y[i] + right_y[i]) / 2.0 for i in (0, near, far))
  return 2.0 * ((c2 - c1) / (x2 - x1) - (c1 - c0) / (x1 - x0)) / (x2 - x0)
