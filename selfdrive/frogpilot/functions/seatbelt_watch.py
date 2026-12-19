"""
Smart Eco fork: Seatbelt Watch - a joke banner (and the driver camera for 10 s) when a front belt is off while moving
(from ~3 mph, any gear but Park). Bored and Flight styles fill the whole screen instead (drawn by the UI).
Display and one chime only; it never touches the car.

  Driver: belt unlatched while moving.
  Passenger: the car doesn't say whether anyone is in the seat, so the passenger door is the clue. Once it has opened and
  closed since the car started, someone is assumed to be there. If the passenger belt then comes off (or never goes on)
  while moving, it shows. A buckled passenger who unbuckles while stopped and then opens the door is taken as getting
  out. Riding alone, it never triggers.

  Shows until the belt clicks in (or the car is put in Park). The driver camera fills the screen for the first 10 s of
  each new trigger, then the normal road view comes back with the banner still up.
"""
from typing import Tuple

MIN_SPEED = 1.3   # m/s, ~3 mph: catches pulling out of the driveway (Drive or Reverse)
CAMERA_S = 10.0


class SeatbeltWatch:
  def __init__(self):
    self.passenger_present = False
    self.door_was_open = False
    self.exit_pending = False
    self.prev_pass_latched = False
    self.driver_on = False
    self.pass_on = False
    self.cam_left = 0.0

  def update(self, dt: float, v_ego: float, driver_latched: bool, pass_latched: bool, pass_door_open: bool,
             parked: bool) -> Tuple[str, bool, bool]:
    """Returns (seats "D"/"P"/"DP"/"", camera on, chime now)."""
    moving = v_ego >= MIN_SPEED

    # passenger presence from the door
    if pass_latched:
      self.passenger_present = True
    elif self.prev_pass_latched and not moving:
      self.exit_pending = True   # unbuckled while stopped: probably getting out
    self.prev_pass_latched = pass_latched
    if pass_door_open:
      self.door_was_open = True
    elif self.door_was_open:
      self.door_was_open = False
      self.passenger_present = not self.exit_pending
      self.exit_pending = False

    chime = False
    if parked:
      self.driver_on = self.pass_on = False
      self.cam_left = 0.0
    else:
      d_new = moving and not driver_latched and not self.driver_on
      p_new = moving and self.passenger_present and not pass_latched and not self.pass_on
      if d_new or p_new:
        chime = True
        self.cam_left = CAMERA_S
      self.driver_on = (self.driver_on or d_new) and not driver_latched
      self.pass_on = (self.pass_on or p_new) and not pass_latched
      if not (self.driver_on or self.pass_on):
        self.cam_left = 0.0

    self.cam_left = max(self.cam_left - dt, 0.0)
    seats = ("D" if self.driver_on else "") + ("P" if self.pass_on else "")
    return seats, self.cam_left > 0.0, chime
