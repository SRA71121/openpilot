"""
Smart Eco fork: blind-spot safety nudge (Dec 2026).

Stephen's scenario: four-lane road, a split-second lapse, left blinker on right as someone floors it past in the left
lane. If the blinker is on, that side's mirror light is lit, and the car is drifting toward that line, the comma
steers firmly back into the lane and sounds the loud blind-spot alert. It works even with his hands on the wheel,
but it's capped, so a driver who really means to go can always overpower it (the comma's steering strength is
limited by design).

Model frame: y is positive to the RIGHT; openpilot curvature is positive to the RIGHT too.
"""
HALF_WIDTH = 0.90       # m, center of the car to the tire edge
GUARD = 0.35            # m (~14 in): tire this close to the line on the blinker side = heading over
MIN_SPEED = 9.0         # m/s (~20 mph)
MAX_LAT_ACCEL = 1.0     # m/s^2: firm, not a swerve
PUSH_RATE = 1.5         # m/s^3: builds quickly but not as a jerk
RELEASE_RATE = 0.8      # m/s^3: lets go a little more gently


def clip(x, lo, hi):
  return lo if x < lo else hi if x > hi else x


class BlindSpotGuard:
  def __init__(self):
    self.push = 0.0      # m/s^2, + = push right
    self.active = False  # true while it's steering back (for the alert)

  def update(self, dt: float, enabled: bool, v_ego: float, lat_active: bool, left_blinker: bool, right_blinker: bool,
             left_bsm: bool, right_bsm: bool, l0: float, r0: float, lp: float, rp: float) -> float:
    """Returns curvature to add to the model's desired curvature (1/m, + = right)."""
    want = 0.0
    if enabled and lat_active and v_ego > MIN_SPEED:
      if left_blinker and left_bsm and lp > 0.3:
        gap = -l0 - HALF_WIDTH
        want = MAX_LAT_ACCEL * clip((GUARD - gap) / GUARD, 0.0, 1.0)      # push right
      elif right_blinker and right_bsm and rp > 0.3:
        gap = r0 - HALF_WIDTH
        want = -MAX_LAT_ACCEL * clip((GUARD - gap) / GUARD, 0.0, 1.0)     # push left
    self.active = want != 0.0

    rate = (PUSH_RATE if abs(want) > abs(self.push) else RELEASE_RATE) * dt
    self.push += clip(want - self.push, -rate, rate)
    return self.push / max(v_ego, MIN_SPEED) ** 2
