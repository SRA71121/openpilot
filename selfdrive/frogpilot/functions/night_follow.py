"""
Smart Eco fork: Night Following Gap (Stephen's spec, Dec 18 2026) - how the comma itself follows after dark.

Separate from the Following Too Close Reminder, which keeps the same numbers day and night.

When openpilot controls your speed and the comma's camera says it's dark (IsDark, the same light/dark the High
Beam Reminder uses), the following gap is at least the Night Gap setting (default 3.0 s - the worst case is a car
ahead with no working brake lights, and the camera judges distance less precisely at night). It's capped at
100 m, about as far as the camera reliably keeps the car ahead (3.0 s = 100 m at 75 mph), but never below the
Relaxed gap. By day nothing changes. Rain mode and Smooth Follow still add on top.
"""
RELAXED_DEFAULT_S = 1.75
DEFAULT_NIGHT_GAP_S = 3.0
MAX_GAP_M = 100.0


def t_follow(t: float, night: bool, night_gap_s: float, v_ego: float) -> float:
  if not night:
    return t
  target = max(night_gap_s or DEFAULT_NIGHT_GAP_S, RELAXED_DEFAULT_S)
  if v_ego > 1.0:
    target = min(target, max(MAX_GAP_M / v_ego, RELAXED_DEFAULT_S))
  return max(t, target)
