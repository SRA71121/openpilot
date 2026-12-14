"""Passing Boost (Smart Eco fork, Dec 14 2026).

Stephen's spec: when Smooth Follow has flagged the car ahead as erratic (speeding up / slowing down), the DRIVER
decides whether it's safe to pass. The left turn signal is the go: openpilot's own lane change assist steers over,
and once the car is partly into the next lane this raises the target speed to the set speed + 25 mph and lets the
car accelerate with up to ~80 kW (a slider). Flipping the signal to the right before the move is done, touching the
brake, or 25 s without finishing cancels it. After the pass, the right signal brings the car back over; once that
lane change is done the target drops back to the normal set speed.

If the car being passed speeds up to match and lands in the right-side blind-spot monitor while the pass is under way,
the power cap comes off and it asks for openpilot's full acceleration to get clear (Stephen: backing off to tuck in
behind them is the riskier move at that point). The brake still cancels everything.

The comma never decides on its own to pass: no left signal, no boost. It only runs while openpilot controls speed.
"""

MPH = 0.44704
BOOST_MPH = 25.0          # target = set speed + this
MASS_KG = 1750.0          # Bolt + driver, for the power -> acceleration cap
ACCEL_CEILING = 2.0       # m/s^2: never more than openpilot's own max request
ARM_HOLD_S = 15.0         # the erratic flag stays "armed" this long after Smooth Follow lets go
START_WAIT_S = 8.0        # signal on but no lane change started within this long -> give up
PARTLY_OVER_S = 1.0       # boost begins this long into the lane change (car partly over)
MAX_S = 25.0              # whole maneuver must finish within this long
MIN_SPEED = 15.0 * MPH

IDLE, PENDING, BOOST, RETURNING = "idle", "pending", "boost", "returning"


class PassingBoost:
  def __init__(self):
    self.reset()
    self.armed_t = 0.0
    self.need_release = False   # after a cancel/give-up, the signal must go off before it can start again

  def reset(self) -> None:
    self.state = IDLE
    self.t = 0.0           # time in the current maneuver
    self.lc_t = 0.0        # time the current left lane change has been running
    self.left_done = False
    self.emergency = False   # stays on for the rest of this pass once the right blind spot lit up

  @property
  def active(self) -> bool:
    return self.state in (BOOST, RETURNING)

  def update(self, dt: float, ok: bool, v_ego: float, erratic: bool, left: bool, right: bool, brake: bool,
             lc_active: bool, lc_left: bool, power_kw: float, right_blindspot: bool = False):
    """ok: openpilot controls speed in normal mode and gas isn't pressed.
    lc_active / lc_left: openpilot lane change starting or finishing, and whether it's toward the left.
    Returns (boost_mps or None, accel_cap or None)."""
    self.armed_t = ARM_HOLD_S if erratic else max(self.armed_t - dt, 0.0)

    if not ok or brake:
      if self.state != IDLE:
        self.need_release = True
      self.reset()
      return None, None

    if self.state == IDLE:
      if self.need_release:
        self.need_release = left
        return None, None
      if left and not right and self.armed_t > 0.0 and v_ego > MIN_SPEED:
        self.state, self.t, self.lc_t, self.left_done = PENDING, 0.0, 0.0, False
      return None, None

    self.t += dt
    if self.t > MAX_S:
      self.reset()
      self.need_release = True
      return None, None

    if self.state == PENDING:
      if right or not left and not lc_active:
        self.reset()           # changed their mind before moving over
        return None, None
      if lc_active and lc_left:
        self.lc_t += dt
        if self.lc_t >= PARTLY_OVER_S:
          self.state = BOOST
      elif self.t > START_WAIT_S:
        self.reset()
        self.need_release = True
        return None, None
      if self.state == PENDING:
        return None, None

    if self.state == BOOST:
      if lc_active and lc_left:
        if right:              # flipped the signal mid-move: cancel the boost right away
          self.reset()
          self.need_release = True
          return None, None
      else:
        self.left_done = True
      if self.left_done and right:
        self.state = RETURNING  # moving back in front of the car that was passed

    if self.state == RETURNING:
      self.lc_t = 0.0
      if not right and not lc_active:
        self.reset()           # back in the lane: normal set speed again
        return None, None

    if right_blindspot:
      self.emergency = True    # they sped up alongside: no cap, get clear
    cap = ACCEL_CEILING if self.emergency else min(power_kw * 1000.0 / (MASS_KG * max(v_ego, 5.0)), ACCEL_CEILING)
    return BOOST_MPH * MPH, cap
