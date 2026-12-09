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

Model frame: y is positive to the RIGHT; openpilot curvature is positive to the RIGHT too.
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


def clip(x, lo, hi):
  return lo if x < lo else hi if x > hi else x


class CurveGuard:
  def __init__(self):
    self.gap_l = None
    self.gap_r = None
    self.push = 0.0   # m/s^2, + = push right

  def update(self, dt: float, enabled: bool, v_ego: float, lat_active: bool, steering_pressed: bool, lane_changing: bool,
             desired_curvature: float, l0: float, r0: float, lp: float, rp: float) -> float:
    """Returns curvature to add to the model's desired curvature (1/m, + = right)."""
    width = r0 - l0
    ok = (enabled and lat_active and not steering_pressed and not lane_changing and v_ego > MIN_SPEED and
          abs(desired_curvature) > CURVE_MIN and lp > MIN_PROB and rp > MIN_PROB and LANE_W[0] < width < LANE_W[1])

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
    return self.push / max(v_ego, MIN_SPEED) ** 2
