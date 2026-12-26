"""
Smart Eco fork: 12V Correction (Dec 25 2026, Stephen's idea). Pure logic, no openpilot imports.

The comma can read the 12V lower (or higher) than a meter on the battery posts. With the car off, the driver types what the meter
says; the difference from the comma's own 20-second average is saved and added to every reading the 12V features use.
The comma's own low-voltage shutoff (power_monitoring.py) is not touched: it stays on the raw reading.
"""
import json
import time
from collections import deque
from typing import Optional, Tuple

AVG_S = 20.0
MIN_AVG_S = 15.0
NOT_A_CAR_V = 9.0      # below this the comma is on USB power: nothing to correct
MAX_OFF_V = 1.0        # a bigger difference is a typo or a bad connection
STEADY_V = 0.15        # moving more than this within 20 s: not a fair comparison
METER_V = (9.0, 16.0)


class Correction12V:
  def __init__(self, raw_param=None):
    self.v, self.t = 0.0, 0.0        # volts added to every reading; when it was last changed (0 = never)
    try:
      d = json.loads(raw_param or "{}")
      v, t = float(d["v"]), float(d["t"])
      if abs(v) <= MAX_OFF_V and t >= 0.0:
        self.v, self.t = v, t
    except (ValueError, TypeError, KeyError):
      pass
    self._win = deque()
    self._driving = False
    self._volts: Optional[float] = None

  def to_param(self) -> str:
    return json.dumps({"v": self.v, "t": round(self.t, 1)})

  def apply(self, volts: float) -> float:
    return volts + self.v if volts >= NOT_A_CAR_V else volts

  def feed(self, t: float, volts: float, driving: bool) -> float:
    """Every raw reading. Returns the corrected one."""
    self._driving, self._volts = driving, volts
    if driving or volts < NOT_A_CAR_V:
      self._win.clear()
    else:
      self._win.append((t, volts))
      while self._win and t - self._win[0][0] > AVG_S:
        self._win.popleft()
    return self.apply(volts)

  def average(self) -> Optional[float]:
    if len(self._win) < 3 or self._win[-1][0] - self._win[0][0] < MIN_AVG_S:
      return None
    return sum(v for _, v in self._win) / len(self._win)

  def problem(self, charge_v: float) -> str:
    """Why a meter reading can't be entered right now; empty when it can."""
    if self._driving:
      return "Turn the car off first."
    if self._volts is None or self._volts < NOT_A_CAR_V:
      return "The comma doesn't see the car's 12V battery."
    avg = self.average()
    if avg is None:
      return "The comma is averaging its reading. Try again in 20 seconds."
    if avg >= charge_v:
      return "The battery is being charged right now. Try again when it's done."
    if max(v for _, v in self._win) - min(v for _, v in self._win) > STEADY_V:
      return "The voltage is still moving. Give it a minute, then try again."
    return ""

  def enter(self, t: float, text: str, charge_v: float) -> Tuple[bool, str]:
    """The meter reading the driver typed, or "reset". (changed, what to tell them)"""
    if text == "reset":
      if self.v == 0.0:
        return False, "There's no correction to reset."
      self.v, self.t = 0.0, t
      return True, "Reset. The comma is back to its own reading."
    try:
      meter = float(text)
    except ValueError:
      meter = 0.0
    if not METER_V[0] <= meter <= METER_V[1]:
      return False, "Not saved: type the meter reading in volts, like 12.70."
    why = self.problem(charge_v)
    if why:
      return False, "Not saved: " + why
    if meter >= charge_v:
      return False, f"Not saved: {meter:.2f} V means the battery is being charged. Try again when it's done."
    new = round(meter - self.average(), 2)
    if abs(new) > MAX_OFF_V:
      return False, f"Not saved: that's {abs(new):.2f} V away from the comma's reading. Check the meter's connection and the number."
    if new == self.v:
      return False, "The comma already matches your meter."
    self.v, self.t = new + 0.0, t
    return True, "Saved. The comma now matches your meter."

  def text(self) -> str:
    """The two lines under "12V Correction"."""
    avg = self.average()
    if self._driving:
      first = "Turn the car off to compare with a meter"
    elif avg is None:
      first = "Waiting for a steady reading"
    elif self.v:
      first = f"Comma reads {avg:.2f} V now \u00B7 corrected {self.apply(avg):.2f} V"
    else:
      first = f"Comma reads {avg:.2f} V now"
    if self.v:
      return first + f"\n{self.v:+.2f} V \u00B7 set {time.strftime('%b %d, %Y', time.localtime(self.t))}"
    return first + "\nNo correction"
