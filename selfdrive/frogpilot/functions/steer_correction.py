"""
Smart Eco fork: Steering Correction (Dec 19 2026) - the steering controller's ki for the Bolt.

ki is the part that fixes a steady miss: a curve the car keeps under-turning (Stephen's gyro data: right curves at
56-77% of what was asked), or a steady crosswind. Stock is 0.10; the StarPilot "Torque Tune" branch runs 1.07 on a
much newer openpilot, so this is a slider to raise it gently. Read when the car starts (it's part of the car's setup),
so a change can't make the wheel tug mid-drive.
"""
STOCK = 0.10
MIN_KI = 0.10
MAX_KI = 0.50


def steer_correction_ki(value) -> float:
  try:
    v = float(value)
  except (TypeError, ValueError):
    return STOCK
  if v != v:   # NaN
    return STOCK
  return min(max(v, MIN_KI), MAX_KI)
