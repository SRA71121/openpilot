"""
Smart Eco fork: Night Steering (Stephen's idea, Dec 28 2026) - its own Steering Friction and Curve Entry after dark.

Day numbers are never touched. When the comma's camera says it's dark (IsDark: 10 s of steady light or dark, the same
signal the High Beam Reminder uses) the steering eases from the day numbers to the night ones over EASE_S, and back
again in the morning. The feel of the wheel must never change in a curve, so it only moves while the road is straight
now and for the next few seconds, with no signal and no lane change. If a curve shows up part way, it stays exactly
where it is and finishes on the next straight. While openpilot isn't steering it can ease any time.
"""
EASE_S = 5.0
STRAIGHT_S = 1.0          # straight this long before it starts or carries on
STRAIGHT_NOW = 0.30       # m/s^2 of cornering, wanted or measured
STRAIGHT_AHEAD = 0.45     # m/s^2, the most the model plans over the next AHEAD_S
AHEAD_S = 4.0
MAX_FRICTION = 0.20
MIN_ENTRY, MAX_ENTRY = 1.0, 2.5


def night_value(raw, day: float, lo: float, hi: float) -> float:
  """The night setting, or the day one when it was never set (or can't be read)."""
  try:
    v = float(raw)
  except (TypeError, ValueError):
    return day
  if not v > 0.0:         # unset, zero, NaN
    return day
  return min(max(v, lo), hi)


def is_straight(now: float, measured: float, ahead, t_idxs) -> bool:
  if not (abs(now) < STRAIGHT_NOW and abs(measured) < STRAIGHT_NOW):   # NaN counts as a curve
    return False
  if len(ahead) == 0 or len(ahead) != len(t_idxs):
    return False          # no plan to look at: don't guess
  return all(abs(a) < STRAIGHT_AHEAD for a, t in zip(ahead, t_idxs) if t <= AHEAD_S)


class NightSteer:
  def __init__(self):
    self.blend = 0.0      # 0 = day numbers, 1 = night numbers
    self.straight_s = 0.0

  def update(self, dt: float, want_night: bool, steering: bool, straight: bool) -> float:
    self.straight_s = self.straight_s + dt if straight else 0.0
    target = 1.0 if want_night else 0.0
    if self.blend != target and (not steering or self.straight_s >= STRAIGHT_S):
      step = dt / EASE_S
      self.blend = min(self.blend + step, 1.0) if want_night else max(self.blend - step, 0.0)
    return self.blend

  def mix(self, day: float, night: float) -> float:
    if self.blend <= 0.0:
      return day
    if self.blend >= 1.0:
      return night
    return day + (night - day) * self.blend
