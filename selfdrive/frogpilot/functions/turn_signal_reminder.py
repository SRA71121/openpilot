"""Turn signal reminder (Smart Eco fork, Dec 17 2026).

Shows an amber "Turn signal is still on" banner (plus one soft chime) when the turn signal was left on:
  - 5 s after a lane change finished, or
  - 5 s after a turn, once the wheel is back near straight, or
  - after ~10 s of signaling above 25 mph with no lane change or turn at all.
Quiet when stopped or slow (waiting to turn), and it clears the moment the signal goes off.

Dec 21: signaling into a turn lane counts as a lane change, so it nagged 5 s later while Stephen was slowing for the
turn (8:3x and 9:05 PM). Now slowing down, braking or stopped with the signal on = waiting to turn: quiet. It only
counts again once you're back up to speed (10 mph above the slowest point, or 8 s of steady driving). The "signaling
with nothing happening" timer is 15 s (was 10).
"""
MPH = 0.44704
AFTER_S = 5.0            # signal still on this long after the lane change / turn is done
CRUISE_S = 15.0          # signaling this long at speed with nothing happening (Dec 18: 20 -> 10; Dec 21: 15)
CRUISE_SPEED = 25 * MPH
MOVING_SPEED = 15 * MPH  # after a lane change or turn: remind once moving at a normal pace
TURN_DEG = 45.0          # steering angle that counts as "turning"
STRAIGHT_DEG = 10.0      # back near straight
SLOW_ACCEL = -0.25       # m/s^2 (smoothed): slowing down
ACCEL_TAU = 1.0          # s: smooth the acceleration so bumps don't count
SPEED_BACK = 10 * MPH    # back up to speed: this much above the slowest point while waiting
STEADY_S = 8.0           # ...or this long without slowing


class TurnSignalReminder:
  def __init__(self):
    self.reset()

  def reset(self):
    self.cruise_t = 0.0      # how long the signal has been on above 25 mph
    self.done_t = None       # time since the lane change / turn finished (None = none yet this signal)
    self.turning = False
    self.lc_seen = False
    self.active = False
    self.waiting = False     # slowing / stopped with the signal on: waiting to turn
    self.wait_min = 0.0
    self.steady_t = 0.0
    self.a = 0.0

  def update(self, dt, blinker_on, v_ego, steer_deg, lc_active, a_ego=0.0, brake_pressed=False):
    """blinker_on: either turn signal on. lc_active: openpilot lane change starting/finishing. Returns True to show."""
    if not blinker_on:
      self.reset()
      return False

    self.a += (a_ego - self.a) * min(dt / ACCEL_TAU, 1.0)
    slowing = brake_pressed or self.a < SLOW_ACCEL or v_ego < MOVING_SPEED
    if slowing:
      if not self.waiting:
        self.waiting, self.wait_min = True, v_ego
      self.wait_min = min(self.wait_min, v_ego)
      self.steady_t = 0.0
    elif self.waiting:
      self.steady_t += dt
      if v_ego > self.wait_min + SPEED_BACK or self.steady_t >= STEADY_S:
        self.waiting = False

    if v_ego > CRUISE_SPEED and not self.waiting:
      self.cruise_t += dt
    if lc_active:
      self.lc_seen = True
      self.done_t = None
    elif self.lc_seen and self.done_t is None:
      self.done_t = 0.0                       # lane change just finished

    if abs(steer_deg) > TURN_DEG:
      self.turning = True
      self.done_t = None
    elif self.turning and abs(steer_deg) < STRAIGHT_DEG and self.done_t is None:
      self.turning = False
      self.done_t = 0.0                       # turn finished, wheel straight again

    if self.done_t is not None:
      self.done_t = 0.0 if self.waiting else self.done_t + dt   # waiting to turn: start the 5 s over once moving

    after_maneuver = self.done_t is not None and self.done_t >= AFTER_S and v_ego > MOVING_SPEED
    cruising = not self.lc_seen and not self.turning and self.done_t is None and self.cruise_t >= CRUISE_S and v_ego > CRUISE_SPEED
    self.active = (after_maneuver or cruising) and not self.waiting
    return self.active
