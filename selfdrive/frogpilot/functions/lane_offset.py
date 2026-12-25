"""
Smart Eco fork: lane position (Dec 2026).

Stephen sets where the car sits in the lane with the on-screen arrows: 0 = right between the lines,
each tap 1 inch, up to 10 inches left or right. The driving model picks its own spot (his logs show it
sitting ~2-3 in right of center on straights), so this gently nudges the steering until the car sits where
he set it, measured from the model's own lane lines.

It only acts when both lane lines are clearly seen, above ~20 mph, with no lane change, and while he's not
steering himself. Otherwise it fades out and the model drives as normal. The nudge is capped at a very small
amount of sideways force, so it can't do anything sudden.

Dec 8 retune after the first drive: it ping-ponged on straights (steering sway up 50-100%). Now it ignores
anything within 2 in of the setting, smooths the measured position, pushes about a third as hard and
changes that push slowly.

Model frame: y is positive to the RIGHT, and openpilot curvature is positive to the RIGHT too.

Dec 18: Lane Hold (lane_hold.py) can hand this a held spot (override_m, up to ~3 ft). The target snaps to that spot
so there's no pull toward center when the hold starts, then eases back at the usual slow rate when it ends.

Dec 21: Lane Keep still slid back to center the moment Stephen let go: the push started from zero and built up over
seconds while the model pulled back right away. Now it uses the firm push and starts already pushing as hard as the
model is pulling at that moment (seed_dk = minus the model's own curvature), so letting go doesn't move the car.

Dec 25: when Move Over ended, that firm push was let go 10x slower than it was built and the learned part barely faded, so
the car sat there 4-6 s and took up to 20 s to get back. Now the push itself is handed back in a straight ramp, timed for
about 6 in a second, and it no longer depends on seeing the lines. ease_dk: while the driver steers over on purpose, cancel the
model's pull back to center.
"""
IN_TO_M = 0.0254
MAX_IN = 10

MIN_SPEED = 9.0         # m/s (~20 mph)
MIN_PROB = 0.6          # both lane lines at least this sure
LANE_W = (2.6, 4.6)     # sane lane width, m
LOOK_T = 4.0            # s: aim to close the gap over this much road (was 2.5: too eager)
LOOK_MIN = 20.0         # m
KI = 2.0e-4             # 1/(m*m*s): slowly learns how hard the model pushes back (was 8e-4)
MAX_LAT_ACCEL = 0.15    # m/s^2: the most sideways push this can add near center (was 0.4)
EXTRA_PER_IN = 0.02     # m/s^2 more per inch of offset set, so far-off settings can still be held
PUSH_RATE = 0.05        # m/s^3: how fast that push may change, so it can't ping-pong
DEADBAND = 2.0 * IN_TO_M  # within 2 in of the setting = close enough, no correcting
POS_TAU = 2.5           # s: smooth the measured lane position (tree shadows make the lines flicker)
TARGET_RATE = 0.05      # m/s: a tap moves the target gradually
FADE_RATE = 1.0         # 1/s: fade in/out over about a second
I_DECAY = 0.2           # 1/s: forget the learned push slowly while it can't see the lines
# Dec 19: Turn Lane Hold (lane_widen.py) needs a firmer, quicker push - the model pulls toward the wider "center" hard
STRONG_LAT_ACCEL = 0.6  # m/s^2
STRONG_PUSH_RATE = 0.5  # m/s^3
STRONG_POS_TAU = 0.5    # s
RETURN_RATE = 6.0 * IN_TO_M  # m/s: Move Over easing back to center (was 2 in/s)
RETURN_MIN_S = 1.0      # never hand the push back quicker than this
EASE_PUSH_RATE = 1.0    # m/s^3: how fast it eases off when the driver steers over
STRONG_FADE_RATE = 4.0  # 1/s: in within ~0.25 s, not a full second


def clip(x, lo, hi):
  return lo if x < lo else hi if x > hi else x


def offset_label(inches: int) -> str:
  if inches == 0:
    return "Centered"
  return f"{abs(inches)} in {'L' if inches > 0 else 'R'}"


class LaneOffset:
  def __init__(self):
    self.target = 0.0   # m, + = left of center (ramps toward the setting)
    self.pos = None     # smoothed position, m, + = car left of lane center
    self.i = 0.0        # learned curvature, 1/m
    self.w = 0.0        # fade weight 0..1
    self.dk = 0.0       # last output, 1/m (+ = right)
    self.seeded = False   # the current hold is Move Over's (not Ghost Lane's)
    self.i_before = 0.0   # the learned push from before Move Over
    self.easing = False
    self.ret = None       # handing the push back: [from, to, seconds in, seconds total, target from, target to]
    self.override = None  # Lane Hold's spot, m (+ = left), while it's holding

  def update(self, dt: float, enabled: bool, setting_in: int, v_ego: float, lat_active: bool, steering_pressed: bool,
             lane_changing: bool, l0: float, r0: float, lp: float, rp: float, override_m=None, strong=False,
             seed_dk=None, ease_dk=None) -> float:
    """Returns the curvature to add to the model's desired curvature (1/m, + = right)."""
    goal = clip(setting_in, -MAX_IN, MAX_IN) * IN_TO_M if enabled else 0.0
    was_move_over, was_easing = self.override is not None and self.seeded, self.easing
    self.easing = ease_dk is not None and override_m is None and lat_active and v_ego > MIN_SPEED
    if (override_m is not None or self.easing) and not (was_move_over or was_easing or self.ret):
      self.i_before = self.i if enabled else 0.0
    if override_m is None and not self.easing and (was_move_over or was_easing):
      # Move Over just ended (or the driver came back without finishing it): hand the push back over a set time
      secs = max(abs(self.target - goal) / RETURN_RATE, RETURN_MIN_S) if was_move_over else RETURN_MIN_S
      self.ret = [self.dk * self.w, self.i_before, 0.0, secs, self.target, goal]
      self.override, self.seeded, self.w = None, False, 1.0
    if self.easing:
      self.ret, self.override = None, None
      v = max(v_ego, MIN_SPEED)
      cap = STRONG_LAT_ACCEL / v ** 2
      if not was_easing:
        self.dk *= self.w
      rate = EASE_PUSH_RATE / v ** 2 * dt
      self.dk += clip(clip(ease_dk, -cap, cap) - self.dk, -rate, rate)
      self.i, self.w, self.pos = self.dk, 1.0, None
      return self.dk
    if override_m is not None:
      self.ret = None
    if self.ret:
      if not lat_active or v_ego <= MIN_SPEED or lane_changing:
        self.ret[3] = min(self.ret[3], self.ret[2] + RETURN_MIN_S)   # no reason to keep pushing: finish within a second
      self.ret[2] += dt
      f = min(self.ret[2] / self.ret[3], 1.0)
      self.dk = self.i = self.ret[0] + (self.ret[1] - self.ret[0]) * f
      self.target = self.ret[4] + (self.ret[5] - self.ret[4]) * f
      if f >= 1.0:
        self.ret = None
        self.pos = None
        if not enabled:
          self.target = self.dk = self.i = self.w = 0.0
      return self.dk * self.w
    if override_m is not None:
      self.seeded = seed_dk is not None
      if self.override is None:
        self.target = override_m   # Lane Hold just took over: hold right where the driver put it
        self.pos = None
        if seed_dk is not None:    # start already pushing as hard as the model pulls back
          v = max(v_ego, MIN_SPEED)
          cap = ((STRONG_LAT_ACCEL if strong else MAX_LAT_ACCEL) + EXTRA_PER_IN * abs(override_m) / IN_TO_M) / v ** 2
          self.i = clip(seed_dk, -cap, cap)
          if not was_easing:       # already easing off: build the rest of the push up from there, no jump
            self.dk = self.i
          self.w = 1.0
      self.override = override_m
      goal = override_m
      enabled = True
    else:
      self.override = None
      if not enabled and abs(self.target) > 0.02:
        enabled = True   # a Lane Hold just ended: keep steering while the target eases back to center
    step = TARGET_RATE * dt
    self.target += clip(goal - self.target, -step, step)

    width = r0 - l0
    ok = (enabled and lat_active and not lane_changing and v_ego > MIN_SPEED and
          lp > MIN_PROB and rp > MIN_PROB and LANE_W[0] < width < LANE_W[1])

    self.w = clip(self.w + ((STRONG_FADE_RATE if strong else FADE_RATE) if ok else -FADE_RATE) * dt, 0.0, 1.0)
    v = max(v_ego, MIN_SPEED)
    dk_max = ((STRONG_LAT_ACCEL if strong else MAX_LAT_ACCEL) + EXTRA_PER_IN * abs(self.target) / IN_TO_M) / v ** 2
    want = self.dk

    if ok:
      raw = (l0 + r0) / 2.0  # lane center to the right of the car -> car is left of center
      self.pos = raw if self.pos is None else self.pos + (raw - self.pos) * min(dt / (STRONG_POS_TAU if strong else POS_TAU), 1.0)
      err = self.target - self.pos                      # > 0: need to move left
      near = abs(err) < DEADBAND                        # close enough: no active correcting,
      err_p = 0.0 if near else err - DEADBAND * (1 if err > 0 else -1)
      look = max(v_ego * LOOK_T, LOOK_MIN)
      p = -2.0 * err_p / look ** 2                      # left = negative curvature
      if not steering_pressed:
        i_new = self.i - KI * (0.1 if near else 1.0) * err * dt  # ...just a very slow drift the rest of the way
        if abs(p + i_new) < dk_max or abs(i_new) < abs(self.i):  # don't wind up against the cap
          self.i = clip(i_new, -dk_max, dk_max)
      want = clip(p + self.i, -dk_max, dk_max)
    else:
      self.pos = None
      self.i *= max(0.0, 1.0 - I_DECAY * dt)
      want = clip(self.dk, -dk_max, dk_max)

    # the push itself changes slowly, so it can't flip back and forth
    rate = (STRONG_PUSH_RATE if strong else PUSH_RATE) / v ** 2 * dt
    self.dk += clip(want - self.dk, -rate, rate)
    return self.dk * self.w
