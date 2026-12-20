"""
Smart Eco fork: Lane Hold (Stephen's spec, Dec 18 2026).

For cyclists, pedestrians, parked cars or odd traffic: you steer the car over in (or past) the lane yourself and hold
it there. After you've held that spot for the Hold After time (default 4 s, 3-5 s range), the car takes over and keeps
that spot for the Hold For time (default 15 s), counting down on screen, then eases back to center.

  - Only above 20 mph, only on a straight road (steering under 10 degrees), only while both lane lines are seen.
  - While it counts down to taking over, the car's hands-on-wheel signal can drop out for a moment even though
    you're holding steady (it did at 2:39 on Dec 19); a dropout under half a second doesn't restart the count.
  - Ends right away if you move the wheel again, a curve comes, speed drops under 20 mph, the lines are lost or a
    lane change starts. Easing back is gentle (the lane position controller ramps its target at 2 in a second).
  - How far is your call, up to about 3 ft either way from center (past the line is allowed).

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
DEFAULT_HOLD_S = 15.0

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
    self.arm_left = 0.0     # while arming: seconds until it takes over (for the screen and the log)

  def _end(self):
    self.state = IDLE
    self.gap_s = 0.0
    self.t = 0.0
    self.remaining = 0.0

  def update(self, dt: float, enabled: bool, v_ego: float, steer_angle_deg: float, steering_pressed: bool,
             lines_ok: bool, pos: Optional[float], lane_changing: bool,
             arm_s: float = DEFAULT_ARM_S, hold_s: float = DEFAULT_HOLD_S) -> Tuple[Optional[float], str, float]:
    """Returns (target position in m or None, side 'L'/'R'/'', seconds left)."""
    usable = (enabled and v_ego > MIN_SPEED and abs(steer_angle_deg) < STRAIGHT_DEG and lines_ok and pos is not None
              and not lane_changing)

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
    if self.t >= arm_s:
      self.state = HOLDING
      self.target = clip(self.anchor, -MAX_HOLD_M, MAX_HOLD_M)
      self.remaining = hold_s
      self.released = False
      self.released_s = 0.0
      return self.target, ("L" if self.target > 0 else "R"), self.remaining
    return None, "", 0.0
