"""
Smart Eco fork: rain mode following gap for road spray (Stephen's spec, Dec 2026).

  - Below 40 mph: no change - the normal gap (no real spray at city speeds).
  - 40 -> 75 mph: the gap in metres grows steadily from your normal gap at 40 to 100 m at 75. No drops.
  - Above 75 mph: holds 100 m (outside the intended operating range; past ~100 m the camera can lose the car ahead).
"""
MPH = 0.44704
START_MS = 40 * MPH
END_MS = 75 * MPH
MAX_GAP_M = 100.0


def rain_t_follow(v_ego: float, normal_t_follow: float) -> float:
  if v_ego < START_MS:
    return normal_t_follow
  start_m = normal_t_follow * START_MS
  if v_ego >= END_MS:
    gap_m = MAX_GAP_M
  else:
    gap_m = start_m + (MAX_GAP_M - start_m) * (v_ego - START_MS) / (END_MS - START_MS)
  return max(normal_t_follow, gap_m / v_ego)
