"""
Smart Eco fork: High Beam Reminder - display and one soft chime only; never touches the lights.

  Day:   high beams on for 3 s while it's light out, driving or in Park -> "High beams are on"
  Night, in Park: high beams on for 3 s -> "Turn on automatic high beams"
         (automatic high beams don't run in Park, so they were turned on by hand)
  Night, driving: high beams on for 4 s with a car ahead within 100 m -> "Turn on automatic high beams"
         (automatic high beams would have dimmed for that car by now, so they're on by hand)

Each notice shows for 5 s, once per time the high beams are switched on. A quick flash-to-pass never counts.
The Bolt reports its high beams in BCMTurnSignals (0x140) HighBeamsActive - confirmed in the 2026-12-13 night rlog.
"""
from typing import Optional

DAY_HOLD_S = 3.0
NIGHT_HOLD_S = 4.0
NIGHT_LEAD_M = 100.0
SHOW_S = 5.0
MIN_SPEED = 4.5  # m/s, ~10 mph: not while parked or creeping

DAY, NIGHT = "day", "night"


class HighBeamReminder:
  def __init__(self):
    self.on_s = 0.0           # high beams on (and moving) this long
    self.lead_s = 0.0         # ...with a car close ahead, at night, this long
    self.done = False         # already reminded for this time the high beams were switched on
    self.show_left = 0.0
    self.kind: Optional[str] = None

  def update(self, dt: float, high_beams: bool, dark: bool, lead_close: bool, v_ego: float,
             parked: bool = False) -> Optional[str]:
    """Returns DAY or NIGHT while the notice should show, else None."""
    if not high_beams:
      self.on_s = self.lead_s = 0.0
      self.done = False
    elif parked:
      self.on_s += dt
      self.lead_s = 0.0
      if not self.done and self.on_s >= DAY_HOLD_S:
        self._start(NIGHT if dark else DAY)
    elif v_ego >= MIN_SPEED:
      self.on_s += dt
      self.lead_s = self.lead_s + dt if (dark and lead_close) else 0.0
      if not self.done:
        if not dark and self.on_s >= DAY_HOLD_S:
          self._start(DAY)
        elif dark and self.lead_s >= NIGHT_HOLD_S:
          self._start(NIGHT)

    if self.show_left > 0.0:
      self.show_left = max(self.show_left - dt, 0.0)
      if self.show_left > 0.0:
        return self.kind
    return None

  def _start(self, kind: str):
    self.done = True
    self.kind = kind
    self.show_left = SHOW_S


def lead_close(lead_status: bool, d_rel: float) -> bool:
  return bool(lead_status) and 0.0 < d_rel <= NIGHT_LEAD_M
