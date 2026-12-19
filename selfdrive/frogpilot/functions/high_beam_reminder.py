"""
Smart Eco fork: High Beam Reminder - display and one soft chime only; never touches the lights.

  Day, driving or in Park: high beams on for 3 s -> "High beams on"
  Night, automatic high beams on (GM "Intellibeam", 0x140 byte 1 bit 5, confirmed Dec 18 2026): never a reminder,
         the car is handling it
  Night, manual high beams:
    - a car ahead within 100 m for 3 s -> "Vehicle ahead, high beams on" /
      "Please use automatic high beams to avoid blinding other drivers"
    - on for 60 s with no car ahead, or 3 s in Park -> "Use automatic high beams"

Each notice shows for 5 s, once per time the high beams are switched on (the vehicle-ahead one can still come after
the 60 s nudge). A quick flash-to-pass never counts. The comma sees cars ahead in your lane, not oncoming cars.
"""
from typing import Optional

DAY_HOLD_S = 3.0
LEAD_HOLD_S = 3.0
NUDGE_S = 60.0
PARK_HOLD_S = 3.0
NIGHT_LEAD_M = 100.0
SHOW_S = 5.0
MIN_SPEED = 4.5  # m/s, ~10 mph: not while creeping (Park has its own rule)

DAY, LEAD, NUDGE = "day", "lead", "nudge"
NIGHT = LEAD   # older name


class HighBeamReminder:
  def __init__(self):
    self.on_s = 0.0
    self.lead_s = 0.0
    self.day_done = False
    self.lead_done = False
    self.nudge_done = False
    self.show_left = 0.0
    self.kind: Optional[str] = None

  def update(self, dt: float, high_beams: bool, dark: bool, lead_close: bool, v_ego: float,
             parked: bool = False, auto: bool = False) -> Optional[str]:
    """Returns DAY, LEAD or NUDGE while the notice should show, else None."""
    if not high_beams or (dark and auto):
      self.on_s = self.lead_s = 0.0
      self.day_done = self.lead_done = self.nudge_done = False
    elif parked:
      self.on_s += dt
      self.lead_s = 0.0
      if self.on_s >= (PARK_HOLD_S if dark else DAY_HOLD_S):
        if not dark and not self.day_done:
          self.day_done = True
          self._start(DAY)
        elif dark and not self.nudge_done:
          self.nudge_done = True
          self._start(NUDGE)
    elif v_ego >= MIN_SPEED:
      self.on_s += dt
      self.lead_s = self.lead_s + dt if (dark and lead_close) else 0.0
      if not dark:
        if self.on_s >= DAY_HOLD_S and not self.day_done:
          self.day_done = True
          self._start(DAY)
      elif self.lead_s >= LEAD_HOLD_S and not self.lead_done:
        self.lead_done = True
        self._start(LEAD)
      elif self.on_s >= NUDGE_S and not self.nudge_done and not self.lead_done:
        self.nudge_done = True
        self._start(NUDGE)

    if self.show_left > 0.0:
      self.show_left = max(self.show_left - dt, 0.0)
      if self.show_left > 0.0:
        return self.kind
    return None

  def _start(self, kind: str):
    self.kind = kind
    self.show_left = SHOW_S


def lead_close(lead_status: bool, d_rel: float) -> bool:
  return bool(lead_status) and 0.0 < d_rel <= NIGHT_LEAD_M
