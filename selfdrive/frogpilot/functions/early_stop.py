"""
Smart Eco fork: early, gentle slowing for stops ahead (Dec 2026).

The comma usually spots a stopped car only ~3 s / ~100 ft out (Stephen's drives: median 32 m at 20-40 mph),
so braking for it feels late. The driving model often senses the stop sooner (brake lights, a red light,
traffic bunching up): its own predicted speed 5 s ahead drops. On his drives that came a median ~2.5 s earlier,
and 94% of the times it predicted a big slowdown, a real slowdown followed.

When it does, this starts an easy regen slowdown (like lifting off the pedal), staying inside the regen range so
the friction brakes aren't used. Once the stopped car is actually seen, the normal planner takes over and can brake
as hard as it needs to; this never limits braking, it only stops the car from carrying speed toward the stop.
Normal mode only (Experimental already does its own thing). Starts between 10 and 55 mph. If it's still sensing the
stop below 10 mph it just holds off speeding back up; it never brings the car to a stop by itself (with no car
ahead, a red light or stop sign is still on the driver, same as stock).
"""
from openpilot.common.numpy_fast import interp
from openpilot.selfdrive.frogpilot.functions.regen_curves import regen_limit

MIN_SPEED = 4.5         # m/s (~10 mph)
MAX_SPEED = 24.6        # m/s (~55 mph)
TRIGGER_BP = [10.0, 24.6]
TRIGGER_V = [0.5, 0.6]  # how big a slowdown (share of current speed, 5 s out) counts; stricter at higher speed
RELEASE_GAP = 0.15
ON_HOLD = 0.75          # s the model has to keep saying it before we act
OFF_HOLD = 1.0
TAU = 0.4               # s smoothing on the model's signal
EASE_RATE = 0.5         # m/s^3: how fast the slowdown builds and lets go (gentle)


class EarlyStop:
  def __init__(self):
    self.s = 0.0          # smoothed "share of speed the model expects to lose"
    self.active = False
    self.on_t = 0.0
    self.off_t = 0.0
    self.cap = None       # current max-accel cap (m/s^2), None = not limiting

  def update(self, dt: float, enabled: bool, v_ego: float, v_model_5s: float, gas_pressed: bool):
    """Returns a max acceleration to plan with (negative = must slow at least this much), or None."""
    raw = 0.0 if v_ego < 1.0 else min(max(1.0 - v_model_5s / v_ego, 0.0), 1.0)
    self.s += (raw - self.s) * min(dt / TAU, 1.0)

    # starting needs 10-55 mph; once started it keeps going below 10 mph (see below) so it doesn't let go and speed back up
    ok = enabled and not gas_pressed and v_ego < MAX_SPEED and (self.active or v_ego > MIN_SPEED)
    trigger = interp(v_ego, TRIGGER_BP, TRIGGER_V)
    if ok and self.s > trigger:
      self.on_t += dt
      self.off_t = 0.0
    elif not ok or self.s < trigger - RELEASE_GAP:
      self.off_t += dt
      self.on_t = 0.0
    if self.on_t >= ON_HOLD:
      self.active = True
    if self.off_t >= OFF_HOLD or not ok:
      self.active = False

    if self.active:
      # stronger expected slowdown -> a bit more regen, never past the regen range
      want = interp(self.s, [trigger, 1.0], [-0.3, -0.9])
      want = max(want, regen_limit(v_ego))
      if v_ego < MIN_SPEED:
        want = 0.0  # below ~10 mph: just don't speed back up. Stopping for a light with no car ahead stays on the driver.
    else:
      want = None

    # ease in and out instead of stepping
    step = EASE_RATE * dt
    if want is None:
      if self.cap is not None:
        self.cap += step
        if self.cap >= 0.3:  # back above coasting: hand control fully back
          self.cap = None
    else:
      start = 0.3 if self.cap is None else self.cap  # start from a light lift, not a sudden brake
      self.cap = max(min(want, start + step), start - step) if want < start else min(want, start + step)
    return self.cap
