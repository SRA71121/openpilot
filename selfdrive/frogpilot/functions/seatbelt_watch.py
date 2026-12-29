"""
Smart Eco fork: Seatbelt Watch - a joke banner (and the driver camera for 10 s) when a front belt is off while moving
(from ~3 mph, any gear but Park). Bored and Flight styles fill the whole screen instead (drawn by the UI).
Display and one chime only; it never touches the car.

  Driver: belt unlatched while moving.
  Passenger: the car doesn't say whether anyone is in the seat, so the belt has to buckle first (since the car started). Only
  then does it coming off while moving count. The passenger door never sets it off (Dec 28: loading a package did); it only
  clears it: unbuckled, then the door opens, means they got out.

  Shows until the belt clicks in (or the car is put in Park). The driver camera fills the screen for the first 10 s of
  each new trigger, then the normal road view comes back with the banner still up.
"""
from typing import Tuple

MIN_SPEED = 1.3   # m/s, ~3 mph: catches pulling out of the driveway (Drive or Reverse)
CAMERA_S = 10.0


class SeatbeltWatch:
  def __init__(self):
    self.passenger_present = False
    self.driver_on = False
    self.pass_on = False
    self.cam_left = 0.0

  def update(self, dt: float, v_ego: float, driver_latched: bool, pass_latched: bool, pass_door_open: bool,
             parked: bool) -> Tuple[str, bool, bool]:
    """Returns (seats "D"/"P"/"DP"/"", camera on, chime now)."""
    moving = v_ego >= MIN_SPEED

    # someone is in the passenger seat only once their belt has clicked in; an unbuckled belt and an open door means they left
    if pass_latched:
      self.passenger_present = True
    elif pass_door_open:
      self.passenger_present = self.pass_on = False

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
