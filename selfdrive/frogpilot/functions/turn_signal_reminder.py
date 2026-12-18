"""Turn signal reminder (Smart Eco fork, Dec 17 2026).

Shows an amber "Turn signal is still on" banner (plus one soft chime) when the turn signal was left on:
  - 5 s after a lane change finished, or
  - 5 s after a turn, once the wheel is back near straight, or
  - after ~10 s of signaling above 25 mph with no lane change or turn at all.
Quiet when stopped or slow (waiting to turn), and it clears the moment the signal goes off.
"""
MPH = 0.44704
AFTER_S = 5.0            # signal still on this long after the lane change / turn is done
CRUISE_S = 10.0          # signaling this long at speed with nothing happening (Dec 18: was 20)
CRUISE_SPEED = 25 * MPH
MOVING_SPEED = 15 * MPH  # after a lane change or turn: remind once moving at a normal pace
TURN_DEG = 45.0          # steering angle that counts as "turning"
STRAIGHT_DEG = 10.0      # back near straight


class TurnSignalReminder:
  def __init__(self):
    self.reset()

  def reset(self):
    self.cruise_t = 0.0      # how long the signal has been on above 25 mph
    self.done_t = None       # time since the lane change / turn finished (None = none yet this signal)
    self.turning = False
    self.lc_seen = False
    self.active = False

  def update(self, dt, blinker_on, v_ego, steer_deg, lc_active):
    """blinker_on: either turn signal on. lc_active: openpilot lane change starting/finishing. Returns True to show."""
    if not blinker_on:
      self.reset()
      return False

    if v_ego > CRUISE_SPEED:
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
      self.done_t += dt

    after_maneuver = self.done_t is not None and self.done_t >= AFTER_S and v_ego > MOVING_SPEED
    cruising = not self.lc_seen and not self.turning and self.done_t is None and self.cruise_t >= CRUISE_S and v_ego > CRUISE_SPEED
    self.active = after_maneuver or cruising
    return self.active
