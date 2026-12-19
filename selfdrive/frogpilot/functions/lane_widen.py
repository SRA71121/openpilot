"""
Smart Eco fork: Turn Lane Hold (Dec 19 2026) - keep the car in its lane when a turn lane opens beside it.

Stephen's Dec 18 drive (8:26-8:27 PM): when a turn lane opened, the lane looked wider and openpilot slid toward the
new "center" (0.6 m and 1.1 m right as the lane read 4.4 and 5.4 m; once straight into a left turn lane).

What this does: while the lane is normal it remembers where both lines sit and how wide the lane is. When the lane
suddenly reads wider and only ONE line moved away (the other stayed put), it holds the car the same distance from the
line that stayed put, by handing the lane offset controller a stand-in lane: the steady line plus the normal width.
  Turn lane opening on the right -> hold off the left line.  Opening on the left -> hold off the right line.

Kicks in after 0.5 s of the wider reading (0.25 s at night, when the drifts happened). Lets go right away if you
signal, steer, or a lane change starts; otherwise eases back to normal centering once the lane is normal again, the
steady line is lost, the road bends (judged from the lines, not the wheel), or after 15 s. Straight roads above ~20 mph only. Off by default.
"""
from typing import Optional, Tuple

MIN_SPEED = 9.0        # m/s, ~20 mph
STRAIGHT_DEG = 10.0    # steering angle: only starts on a straight
CURVE_M = 0.6          # m: while holding, the followed line bending this much over ~15 m = a curve, let go
                       # (judged from the road, not the wheel - the wheel turns when openpilot itself drifts)
MIN_PROB = 0.5         # the steady line must be at least this sure
NORMAL_MAX = 3.9       # m: a normal lane is narrower than this
TRIGGER_W = 4.0        # m: wider than this counts as "suddenly wider"
GROW_MIN = 0.35        # m: at least this much wider than it just was
CONFIRM_DAY_S = 0.5
CONFIRM_NIGHT_S = 0.25
MAX_HOLD_S = 15.0
BASE_TAU = 1.0         # s: how quickly the remembered lane follows the real one while normal
AHEAD_M = 15.0         # m: look this far ahead to notice the lane widening before the car gets there

IDLE, HOLDING = 0, 1


def _ema(old, new, k):
  return new if old is None else old + (new - old) * k


class LaneWiden:
  def __init__(self):
    self.state = IDLE
    self.confirm = 0.0
    self.held = 0.0
    self.side = ""          # "R": extra on the right, hold off the left line; "L": the opposite
    self.near = None        # remembered (left, right) at the car
    self.ahead = None       # remembered (left, right) ~15 m ahead
    self.base_w = 0.0
    self.pos0 = 0.0         # where the car sat in the lane before it widened (+ = left of center)

  def reset(self):
    self.state, self.confirm, self.held, self.side = IDLE, 0.0, 0.0, ""
    self.near = self.ahead = None

  def update(self, dt: float, on: bool, night: bool, v_ego: float, steer_deg: float, steering_pressed: bool,
             blinker: bool, lane_changing: bool, l0: float, r0: float, la: float, ra: float, lp: float,
             rp: float) -> Tuple[Optional[Tuple[float, float]], Optional[float], str]:
    """Lines are lateral positions in m (+ = right). Returns (stand-in near lines or None, car spot to hold, side)."""
    usable = on and v_ego > MIN_SPEED and not lane_changing

    if self.state == HOLDING:
      self.held += dt
      steady_p = lp if self.side == "R" else rp
      bend = abs((la - l0) if self.side == "R" else (ra - r0))
      width_now = r0 - l0
      if (not usable or steering_pressed or blinker or steady_p < MIN_PROB or self.held > MAX_HOLD_S or
          bend > CURVE_M or (width_now < NORMAL_MAX and self.held > 1.0)):
        self.reset()
        return None, None, ""
      if self.side == "R":
        lines = (l0, l0 + self.base_w)
      else:
        lines = (r0 - self.base_w, r0)
      return lines, self.pos0, self.side

    if not usable or steering_pressed or blinker or abs(steer_deg) > STRAIGHT_DEG:
      self.reset()
      return None, None, ""

    w_near, w_ahead = r0 - l0, ra - la
    if w_near < NORMAL_MAX and w_ahead < NORMAL_MAX:
      if lp < MIN_PROB or rp < MIN_PROB:
        return None, None, ""
      # normal lane: keep remembering it
      k = min(dt / BASE_TAU, 1.0)
      self.near = (_ema(self.near[0] if self.near else None, l0, k), _ema(self.near[1] if self.near else None, r0, k))
      self.ahead = (_ema(self.ahead[0] if self.ahead else None, la, k), _ema(self.ahead[1] if self.ahead else None, ra, k))
      self.confirm = 0.0
      return None, None, ""

    if self.near is None or self.ahead is None:
      return None, None, ""

    # wider than normal: which side opened? The lane's center jumps toward the side that opened, even if the car has
    # already started sliding (that shifts both lines the same amount, so it doesn't change the center jump much).
    side = ""
    for (bl, br), lnow, rnow in ((self.ahead, la, ra), (self.near, l0, r0)):
      dl, dr = lnow - bl, rnow - br
      if (rnow - lnow) < TRIGGER_W or dr - dl < GROW_MIN:
        continue
      shift = (dl + dr) / 2.0
      if shift > GROW_MIN * 0.25 and lp >= MIN_PROB:
        side = "R"   # opened on the right: the left line is the one to follow
      elif shift < -GROW_MIN * 0.25 and rp >= MIN_PROB:
        side = "L"
      if side:
        break

    if not side or (self.side and side != self.side):
      self.confirm, self.side = 0.0, side
      if not side:
        return None, None, ""
    self.side = side
    self.confirm += dt
    if self.confirm >= (CONFIRM_NIGHT_S if night else CONFIRM_DAY_S):
      self.state, self.held = HOLDING, 0.0
      self.base_w = self.near[1] - self.near[0]
      self.pos0 = (self.near[0] + self.near[1]) / 2.0
      lines = (l0, l0 + self.base_w) if side == "R" else (r0 - self.base_w, r0)
      return lines, self.pos0, side
    return None, None, ""


def ahead_index(xs, dist: float = AHEAD_M) -> int:
  for i, x in enumerate(xs):
    if x >= dist:
      return i
  return max(len(xs) - 1, 0)
