"""
Smart Eco fork: smooth follow behind an erratic lead (Stephen's spec, Dec 2026).

The problem: a lead car that won't hold a speed (55 set, lead going 50 51 52 57 52 51 50 53) makes openpilot copy every
change, so the car brakes and accelerates every few seconds. That's whiplash and an upset stomach.

What this does, only while openpilot controls speed (cruise engaged):
  - Erratic lead: over the last 10 s, the lead's speed wobbles around its own trend (what's left after a straight-line
    fit) by more than ERRATIC_ON_MS, above MIN_SPEED. Off again under ERRATIC_OFF_MS. A lead that's simply slowing down
    or speeding up steadily is a trend, not a wobble, so it never counts.
  - While erratic: follow the lead's ~3 s average speed instead of every change (and ignore its jittery
    acceleration), keep EXTRA_T_FOLLOW s more gap as a cushion, and slow down on regen only (no friction brakes).
  - Safety bypass, back to normal at once with full braking allowed, if the lead really brakes, the gap is closing
    fast, the gap gets too short, or the lead is well below its average. Holds BYPASS_HOLD_S after it clears.
"""
from collections import deque
import math

MIN_SPEED = 15 * 0.44704          # m/s; below this, normal following
WINDOW_S = 10.0
MIN_HISTORY_S = 5.0
ERRATIC_ON_MS = 0.6               # ~1.3 mph wobble (standard deviation around the 10 s trend)
ERRATIC_OFF_MS = 0.35
SMOOTH_TAU_S = 3.0
EXTRA_T_FOLLOW = 0.3              # s of extra gap while the lead is erratic
LEAD_JUMP_M = 8.0                 # a jump this big in one step: a different car, start over

BRAKE_HARD = -1.5                 # m/s^2: the lead really braking
TTC_S = 4.0                       # closing this fast: real slowdown
GAP_FRAC = 0.75                   # gap under this share of the normal gap
DROP_MS = 3.0                     # lead this far under its average
BYPASS_HOLD_S = 3.0


def wobble(v) -> float:
  """Standard deviation of the speeds around their best straight-line trend."""
  n = len(v)
  xm = (n - 1) / 2.0
  ym = sum(v) / n
  sxx = sum((i - xm) ** 2 for i in range(n))
  slope = sum((i - xm) * (y - ym) for i, y in enumerate(v)) / sxx if sxx > 0 else 0.0
  return math.sqrt(sum((y - (ym + slope * (i - xm))) ** 2 for i, y in enumerate(v)) / n)


class SmoothFollow:
  def __init__(self, dt: float = 0.05):
    self.dt = dt
    self._v = deque(maxlen=int(WINDOW_S / dt))
    self._last_d = None
    self.v_smooth = None
    self.erratic = False
    self.bypass = False
    self._bypass_until = -1.0
    self._t = 0.0

  def reset(self) -> None:
    self._v.clear()
    self._last_d = None
    self.v_smooth = None
    self.erratic = False
    self.bypass = False
    self._bypass_until = -1.0

  @property
  def smoothing(self) -> bool:
    """Use the averaged lead speed and regen-only slowing right now."""
    return self.erratic and not self.bypass

  @property
  def extra_t_follow(self) -> float:
    return EXTRA_T_FOLLOW if self.erratic else 0.0

  def update(self, active: bool, v_ego: float, lead_status: bool, d_rel: float, v_lead: float, a_lead: float,
             t_follow: float) -> None:
    self._t += self.dt
    if not active or not lead_status:
      self.reset()
      return
    if self._last_d is not None and abs(d_rel - self._last_d) > LEAD_JUMP_M:
      self.reset()   # a different car ahead
    self._last_d = d_rel

    self._v.append(v_lead)
    k = min(self.dt / SMOOTH_TAU_S, 1.0)
    self.v_smooth = v_lead if self.v_smooth is None else self.v_smooth + (v_lead - self.v_smooth) * k

    if len(self._v) >= int(MIN_HISTORY_S / self.dt) and v_ego > MIN_SPEED:
      std = wobble(self._v)
      if std > ERRATIC_ON_MS:
        self.erratic = True
      elif std < ERRATIC_OFF_MS:
        self.erratic = False
    elif v_ego <= MIN_SPEED:
      self.erratic = False

    # Safety: real braking or a closing gap always gets normal following with full brakes
    closing = v_ego - v_lead
    ttc = d_rel / closing if closing > 0.5 else math.inf
    normal_gap = v_ego * t_follow + 6.0
    danger = (a_lead < BRAKE_HARD or ttc < TTC_S or d_rel < GAP_FRAC * normal_gap or
              (self.v_smooth is not None and v_lead < self.v_smooth - DROP_MS))
    if danger:
      self._bypass_until = self._t + BYPASS_HOLD_S
    self.bypass = self._t < self._bypass_until
