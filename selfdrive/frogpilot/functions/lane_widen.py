"""
NOT USED since Dec 29 2026: ghost_lane.py replaced it. Kept for the turn lane step, which still needs the "one line pulled away" part.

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

Dec 21: Line Gap Hold. Stephen's Dec 21 night drive (8:33-8:36 PM, 9:05 PM): where the paint has gaps, a line drops out
(or the model grabs a line in the next lane) and openpilot hunts sideways toward whatever lane it guesses. Now, when a
line goes missing or jumps more than ~2 ft while the other stays put, the lane it trusted a moment ago is carried
straight ahead as stand-in lines and the car is held where it was, for up to 10 s (was 5) or until real paint is back:
  - one line still good -> follow it, the other is the good one plus the normal lane width;
  - both gone -> the remembered lines, moved by how far the car itself has moved sideways (from the yaw rate).
Lets go on a signal, a wheel touch, a lane change, steering past 10 degrees, or after 10 s. Same switch as Turn Lane Hold.

Dec 21 (later): both are now one feature, Ghost Lane. From the same night's logs: all 9 "turn lane" holds between 8:34 and
8:37 were intersections, where the line pulling away was faint (0.2-0.6) - far-side paint, not a turn lane. Now only a
clearly seen line pulling away (>= 0.7) counts as a turn lane; a faint one is treated as a gap. And the remembered lane
stops updating the moment the lane starts reading wider, so the hold keeps the spot from before the drift (on 8:34:16 it
had followed ~2 ft of drift before kicking in).
"""
import math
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
GAP_MAX_S = 10.0       # Ghost Lane through a gap: carry the last trusted lane at most this long (Dec 21: 5 -> 10 s)
GAP_CONFIRM_S = 0.25   # a line must be missing this long first (night flicker)
GAP_MEMORY_S = 1.0     # the trusted lane must be this fresh
JUMP_M = 0.6           # m: one line moving this much more than the other in a moment = it grabbed the wrong line
GAP_BACK_S = 0.3       # paint back this long before letting go
TURN_LANE_PROB = 0.7   # a real turn lane's line pulling away is clearly seen; fainter = far-side paint at an intersection
FREEZE_W = 0.25        # m: lane reading this much wider than remembered -> stop updating the memory (drift starting)

IDLE, HOLDING, GAP = 0, 1, 2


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
    self.since_good = 99.0  # s since both lines were last seen good
    self.gap_confirm = 0.0
    self.gap_lines = (0.0, 0.0)  # Line Gap Hold: the remembered lines when the gap began
    self.heading = 0.0      # rad, + = right, since the gap began
    self.drift = 0.0        # m the car has moved right since the gap began
    self.back_t = 0.0

  def reset(self):
    self.state, self.confirm, self.held, self.side = IDLE, 0.0, 0.0, ""
    self.near = self.ahead = None
    self.since_good, self.gap_confirm, self.back_t = 99.0, 0.0, 0.0

  def update(self, dt: float, on: bool, night: bool, v_ego: float, steer_deg: float, steering_pressed: bool,
             blinker: bool, lane_changing: bool, l0: float, r0: float, la: float, ra: float, lp: float,
             rp: float, yaw_rate: float = 0.0) -> Tuple[Optional[Tuple[float, float]], Optional[float], str]:
    """Lines are lateral positions in m (+ = right). yaw_rate rad/s, + = turning right.
    Returns (stand-in near lines or None, car spot to hold, side: "L"/"R" Turn Lane Hold, "G" Line Gap Hold)."""
    usable = on and v_ego > MIN_SPEED and not lane_changing

    if self.state == GAP:
      self.held += dt
      if not usable or steering_pressed or blinker or abs(steer_deg) > STRAIGHT_DEG or self.held > GAP_MAX_S:
        self.reset()
        return None, None, ""
      self.heading += yaw_rate * dt
      self.drift += v_ego * math.sin(self.heading) * dt
      ml, mr = self.gap_lines[0] - self.drift, self.gap_lines[1] - self.drift   # where the trusted lines are now
      good_l = lp >= MIN_PROB and abs(l0 - ml) < JUMP_M
      good_r = rp >= MIN_PROB and abs(r0 - mr) < JUMP_M
      if good_l and good_r and (r0 - l0) < NORMAL_MAX:
        self.back_t += dt
        if self.back_t >= GAP_BACK_S:
          self.reset()   # real paint is back: normal centering
          return None, None, ""
      else:
        self.back_t = 0.0
      if good_l:
        lines = (l0, l0 + self.base_w)
      elif good_r:
        lines = (r0 - self.base_w, r0)
      else:
        lines = (ml, mr)
      return lines, self.pos0, "G"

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

    self.since_good += dt
    bad_l, bad_r = lp < MIN_PROB, rp < MIN_PROB
    if self.near is not None and not bad_l and not bad_r:
      dl, dr = l0 - self.near[0], r0 - self.near[1]
      if abs(dl - dr) > JUMP_M and (r0 - l0) < TRIGGER_W:   # one line jumped (not a lane widening, handled below)
        bad_l, bad_r = abs(dl) > abs(dr), abs(dr) >= abs(dl)
    w_near, w_ahead = r0 - l0, ra - la
    if w_near < NORMAL_MAX and w_ahead < NORMAL_MAX and not (bad_l or bad_r):
      self.since_good = 0.0
      self.gap_confirm = 0.0
      if self.near is not None and w_near - (self.near[1] - self.near[0]) > FREEZE_W:
        return None, None, ""   # starting to read wider: keep the memory from before the drift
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
        if rp >= TURN_LANE_PROB:
          side = "R"   # opened on the right: the left line is the one to follow
        else:
          bad_r = True  # the line pulling away is faint: far-side paint at an intersection -> gap
      elif shift < -GROW_MIN * 0.25 and rp >= MIN_PROB:
        if lp >= TURN_LANE_PROB:
          side = "L"
        else:
          bad_l = True
      if side:
        break

    if not side:
      # not a turn lane opening: a line went missing or grabbed the wrong paint -> Line Gap Hold
      self.confirm, self.side = 0.0, ""
      if (bad_l or bad_r) and self.since_good <= GAP_MEMORY_S + self.gap_confirm:
        self.gap_confirm += dt
        if self.gap_confirm >= GAP_CONFIRM_S:
          self.state, self.held, self.back_t = GAP, 0.0, 0.0
          self.heading = self.drift = 0.0
          self.gap_lines = self.near
          self.base_w = self.near[1] - self.near[0]
          self.pos0 = (self.near[0] + self.near[1]) / 2.0
          self.side = "G"
          return self.near, self.pos0, "G"
        return None, None, ""
      self.gap_confirm = 0.0
      return None, None, ""
    self.gap_confirm = 0.0
    if self.side and side != self.side:
      self.confirm, self.side = 0.0, side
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
