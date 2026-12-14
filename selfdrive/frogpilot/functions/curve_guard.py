"""
Smart Eco fork: curve centering (Dec 2026).

Stephen's logs show the driving model cutting tight curves: within a foot of the line in about 1 in 7 tight-curve
moments, sometimes onto or over it (worst on right-hand curves). This does NOT try to hold dead center all the time
(that's what made the first lane-centering version ping-pong). It only acts:
  - in a curve (the model is asking for a real turn),
  - above ~20 mph, with both lane lines clearly seen,
  - and only once a tire gets within 12 in of a line.
Then it pushes back toward the middle, harder the closer the tire gets, and lets go as soon as the car is back
in the comfortable middle of the lane. No memory, no learning: nothing to wind up and swing back.

Dec 13 update: it now also gets ready BEFORE the curve. Stephen's Dec 13 night logs show the car sitting centered
on straights but drifting toward the outside in curves (median ~0.2 m in hard lefts, ~0.4 m in hard rights). So when
the model's plan shows a curve coming up in the next ~3 s, it eases the car 6 in toward the INSIDE of that curve, holds
that through the curve, and eases back to the model's own spot once the road straightens. The 12 in line guard below
still applies on top. It skips the inside bias in curves where the steering is already at its limit (it would have
nothing left to shift with), and it never touches straights.

Model frame: y is positive to the RIGHT; openpilot curvature is positive to the RIGHT too (checked against the Dec 13
logs: the model's planned curvature and desiredCurvature share the same sign).
"""
HALF_WIDTH = 0.90       # m, Bolt is ~1.77 m wide: center to tire edge
GUARD = 0.30            # m (12 in): start pushing when a tire is closer than this to a line
MIN_SPEED = 9.0         # m/s (~20 mph)
MIN_PROB = 0.6
LANE_W = (2.6, 4.6)
CURVE_MIN = 0.0015      # 1/m: only in curves (straights are left to the model)
MAX_LAT_ACCEL = 0.6     # m/s^2: the most push back toward center, at the line
PUSH_RATE = 0.6         # m/s^3: how fast the push may build or let go
POS_TAU = 0.4           # s: light smoothing of the measured line distances

# inside-of-curve bias (Dec 13)
BIAS_M = 6 * 0.0254     # m: how far toward the inside of the curve to sit
BIAS_LOOK_T = 2.0       # s: close the gap to that spot over about this much road
BIAS_LOOK_MIN = 15.0    # m
BIAS_MAX_ACC = 0.5      # m/s^2: the most sideways push the bias may use
BIAS_RATE = 0.4         # m/s^3: how fast that push may build or let go
BIAS_DEADBAND = 1.5 * 0.0254  # m: close enough
BIAS_POS_TAU = 0.5      # s: smoothing of the measured lane position
BIAS_KI = 1.5e-3        # 1/(m*m*s): slowly takes up how hard the model pushes back toward its own spot
TARGET_RATE = 0.15      # m/s: the 6 in spot moves in (and back out) over about a second
SAT_LAT_ACCEL = 3.0     # m/s^2: curves that need more than this max out the steering; no bias there
CURVE_HOLD_S = 1.0      # s: stay in 'curve' mode this long after the curve signal drops, so it doesn't flicker
TOTAL_MAX_ACC = 0.8     # m/s^2: bias + line guard together never push harder than this


def clip(x, lo, hi):
  return lo if x < lo else hi if x > hi else x


class CurveGuard:
  def __init__(self):
    self.gap_l = None
    self.gap_r = None
    self.push = 0.0   # m/s^2, + = push right
    self.target = 0.0  # m, where the bias wants the car relative to lane center, + = right
    self.pos = None    # smoothed car position relative to lane center, m, + = right
    self.bias_dk = 0.0  # 1/m, + = right
    self.bias_i = 0.0   # 1/m, learned part of the bias while in a curve
    self.curve_t = 0.0  # s left in curve mode
    self.curve_sign = 0.0
    self.curve_sat = False  # this curve maxed out the steering: no bias until it's over

  def update(self, dt: float, enabled: bool, v_ego: float, lat_active: bool, steering_pressed: bool, lane_changing: bool,
             desired_curvature: float, l0: float, r0: float, lp: float, rp: float, ahead_curvature: float = 0.0) -> float:
    """Returns curvature to add to the model's desired curvature (1/m, + = right).
    ahead_curvature: the sharpest curvature in the model's plan over the next ~3 s (1/m, + = right)."""
    width = r0 - l0
    lines_ok = (enabled and lat_active and not steering_pressed and not lane_changing and v_ego > MIN_SPEED and
                lp > MIN_PROB and rp > MIN_PROB and LANE_W[0] < width < LANE_W[1])
    ok = lines_ok and abs(desired_curvature) > CURVE_MIN
    v = max(v_ego, MIN_SPEED)

    # --- inside-of-curve bias: starts when a curve shows up ahead, not once the car is already in it ---
    k = ahead_curvature if abs(ahead_curvature) >= abs(desired_curvature) else desired_curvature
    if abs(k) > CURVE_MIN:
      self.curve_t, self.curve_sign = CURVE_HOLD_S, (1.0 if k > 0 else -1.0)
    else:
      self.curve_t = max(self.curve_t - dt, 0.0)
    in_curve = self.curve_t > 0.0
    if abs(k) * v_ego ** 2 > SAT_LAT_ACCEL:
      self.curve_sat = True
    elif not in_curve:
      self.curve_sat = False
    goal = BIAS_M * self.curve_sign if (lines_ok and in_curve and not self.curve_sat) else 0.0
    tstep = TARGET_RATE * dt
    self.target += clip(goal - self.target, -tstep, tstep)

    want_b = 0.0
    if lines_ok and abs(self.target) > 1e-3:
      raw = -(l0 + r0) / 2.0   # lane center left of the car -> car is right of center
      self.pos = raw if self.pos is None else self.pos + (raw - self.pos) * min(dt / BIAS_POS_TAU, 1.0)
      err = self.target - self.pos            # > 0: car needs to move right
      if abs(err) > BIAS_DEADBAND:
        err -= BIAS_DEADBAND * (1.0 if err > 0 else -1.0)
      else:
        err = 0.0
      cap_b = BIAS_MAX_ACC / v ** 2
      look = max(v_ego * BIAS_LOOK_T, BIAS_LOOK_MIN)
      p = 2.0 * err / look ** 2
      i_new = clip(self.bias_i + BIAS_KI * err * dt, -cap_b, cap_b)
      if abs(p + i_new) < cap_b or abs(i_new) < abs(self.bias_i):   # don't wind up against the cap
        self.bias_i = i_new
      if goal == 0.0:   # curve is over: let go of the learned part quickly so it doesn't carry past the exit
        self.bias_i *= max(0.0, 1.0 - 3.0 * dt)
      want_b = clip(p + self.bias_i, -cap_b, cap_b)
    else:
      self.pos = None
      self.bias_i = 0.0
      if not lines_ok:
        self.target = 0.0
    bstep = BIAS_RATE / v ** 2 * dt
    self.bias_dk += clip(want_b - self.bias_dk, -bstep, bstep)

    want = 0.0
    if ok:
      gl, gr = -l0 - HALF_WIDTH, r0 - HALF_WIDTH   # distance from each tire to its line
      a = min(dt / POS_TAU, 1.0)
      self.gap_l = gl if self.gap_l is None else self.gap_l + (gl - self.gap_l) * a
      self.gap_r = gr if self.gap_r is None else self.gap_r + (gr - self.gap_r) * a
      left_in = clip((GUARD - self.gap_l) / GUARD, 0.0, 1.0)    # 0 = fine, 1 = tire at the left line
      right_in = clip((GUARD - self.gap_r) / GUARD, 0.0, 1.0)
      want = MAX_LAT_ACCEL * (left_in - right_in)               # near left line -> push right (+)
    else:
      self.gap_l = self.gap_r = None

    step = PUSH_RATE * dt
    self.push += clip(want - self.push, -step, step)
    cap = TOTAL_MAX_ACC / v ** 2
    return clip(self.bias_dk + self.push / v ** 2, -cap, cap)
