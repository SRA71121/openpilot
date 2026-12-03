"""
Smart Eco fork: regen-first curve slowing (GM EVs, openpilot controlling speed).

On camera-ACC GM EVs the car only lets openpilot ask for a limited amount of regen; any deceleration past that
threshold is done with the friction brakes (see gm/values.py EV_GAS_BRAKE_THRESHOLD and gm/carcontroller.py).
Curve slowdowns (Vision Turn Control / Map Turn Speed Control) normally plan with A_CRUISE_MIN (-1.2 m/s^2),
which is past that threshold, so the car brakes on the pads for every curve.

This keeps curve slowdowns inside the regen range, so the car glides down to curve speed on regen instead.
Safety valve: if the car is well over the curve's target speed (more than OVER_MS), the normal, firmer limit
comes back so it can still slow down in time. Never touches slowing for lead cars, stops, or anything else.
"""
from openpilot.common.numpy_fast import interp

# Same table the GM car controller uses to decide where regen ends and friction braking starts
# (gm/values.py CarControllerParams.EV_GAS_BRAKE_THRESHOLD_*), copied so this stays importable anywhere.
EV_THRESHOLD_BP = [1.29, 1.52, 1.55, 1.6, 1.7, 1.8, 2.0, 2.2, 2.5, 5.52, 9.6, 20.5, 23.5, 35.0]  # m/s
EV_THRESHOLD_V = [0.0, -0.14, -0.16, -0.18, -0.215, -0.255, -0.32, -0.41, -0.5, -0.72, -0.895, -1.125, -1.145, -1.16]  # m/s^2

MARGIN = 0.9    # stay a bit inside the threshold so small overshoots don't tip onto the pads
OVER_MS = 6.7   # ~15 mph over the curve's target speed: give the firmer limit back
FLOOR = -0.35   # below ~10 mph the regen range shrinks to nothing; still allow a gentle slowdown


def regen_limit(v_ego: float) -> float:
  """Deceleration (negative, m/s^2) openpilot can ask for before the friction brakes come in."""
  return min(interp(v_ego, EV_THRESHOLD_BP, EV_THRESHOLD_V) * MARGIN, FLOOR)


def curve_min_accel(v_ego: float, curve_target: float, base_min_accel: float) -> float:
  """Min accel to plan with while a curve speed target is active."""
  if v_ego - curve_target > OVER_MS:
    return base_min_accel
  return max(base_min_accel, regen_limit(v_ego))
