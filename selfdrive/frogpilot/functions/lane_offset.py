"""
Smart Eco fork: lane position (Dec 2026).

Stephen sets where the car sits in the lane with the on-screen arrows: 0 = right between the lines,
each tap 1 inch, up to 10 inches left or right. The driving model picks its own spot (his logs show it
sitting ~2-3 in right of center on straights), so this gently nudges the steering until the car sits where
he set it, measured from the model's own lane lines.

It only acts when both lane lines are clearly seen, above ~20 mph, with no lane change, and while he's not
steering himself. Otherwise it fades out and the model drives as normal. The nudge is capped at a very small
amount of sideways force, so it can't do anything sudden.

Model frame: y is positive to the RIGHT, and openpilot curvature is positive to the RIGHT too.
"""
IN_TO_M = 0.0254
MAX_IN = 10

MIN_SPEED = 9.0         # m/s (~20 mph)
MIN_PROB = 0.6          # both lane lines at least this sure
LANE_W = (2.6, 4.6)     # sane lane width, m
LOOK_T = 2.5            # s: aim to close the gap over roughly this much road
LOOK_MIN = 15.0         # m
KI = 8e-4             # 1/(m*m*s): slowly learns how hard the model pushes back
MAX_LAT_ACCEL = 0.4    # m/s^2: the most sideways push this is allowed to add
TARGET_RATE = 0.05      # m/s: a tap moves the target gradually (1 inch takes about half a second)
FADE_RATE = 1.0         # 1/s: fade in/out over about a second
I_DECAY = 0.2           # 1/s: forget the learned push slowly while it can't see the lines


def clip(x, lo, hi):
  return lo if x < lo else hi if x > hi else x


def offset_label(inches: int) -> str:
  if inches == 0:
    return "Centered"
  return f"{abs(inches)} in {'L' if inches > 0 else 'R'}"


class LaneOffset:
  def __init__(self):
    self.target = 0.0   # m, + = left of center (ramps toward the setting)
    self.i = 0.0        # learned curvature, 1/m
    self.w = 0.0        # fade weight 0..1
    self.dk = 0.0       # last output, 1/m (+ = right)

  def update(self, dt: float, enabled: bool, setting_in: int, v_ego: float, lat_active: bool, steering_pressed: bool,
             lane_changing: bool, l0: float, r0: float, lp: float, rp: float) -> float:
    """Returns the curvature to add to the model's desired curvature (1/m, + = right)."""
    goal = clip(setting_in, -MAX_IN, MAX_IN) * IN_TO_M if enabled else 0.0
    step = TARGET_RATE * dt
    self.target += clip(goal - self.target, -step, step)

    width = r0 - l0
    ok = (enabled and lat_active and not lane_changing and v_ego > MIN_SPEED and
          lp > MIN_PROB and rp > MIN_PROB and LANE_W[0] < width < LANE_W[1])

    self.w = clip(self.w + (FADE_RATE if ok else -FADE_RATE) * dt, 0.0, 1.0)
    dk_max = MAX_LAT_ACCEL / max(v_ego, MIN_SPEED) ** 2

    if ok:
      pos_left = (l0 + r0) / 2.0        # lane center to the right of the car -> car is left of center
      err_left = self.target - pos_left  # > 0: need to move left
      look = max(v_ego * LOOK_T, LOOK_MIN)
      p = -2.0 * err_left / look ** 2    # left = negative curvature
      if not steering_pressed:
        i_new = self.i - KI * err_left * dt
        if abs(p + i_new) < dk_max or abs(i_new) < abs(self.i):  # don't wind up against the cap
          self.i = clip(i_new, -dk_max, dk_max)
      self.dk = clip(p + self.i, -dk_max, dk_max)
    else:
      self.i *= max(0.0, 1.0 - I_DECAY * dt)
      self.dk = clip(self.dk, -dk_max, dk_max)

    return self.dk * self.w
