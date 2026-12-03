"""
Smart Eco fork: green light wake-up.

After the normal "Light turned green" chime, if the car is still stopped with the driver's foot on the brake
for WAIT_S more seconds, show a louder nudge with one of Stephen's lines (rotating, no repeats until all used).
Once per light: re-arms only after the car actually moves.
"""
import random

WAIT_S = 3.0
MOVING_MS = 1.0

LINES = [
  "Light's green. Wake up!",
  "Green means go, not stop.",
  "Put the phone down. It's green.",
  "Hello? The light's green.",
  "Not your shade of green?",
  "What does green mean to you?",
  "The people behind you have places to go.",
]


class GreenWakeGate:
  def __init__(self):
    self.armed = False   # a green light alert fired at this stop
    self.done = False    # wake-up already shown at this stop
    self.t = 0.0

  def update(self, dt: float, green_alert_fired: bool, standstill: bool, brake_pressed: bool, v_ego: float) -> bool:
    if v_ego > MOVING_MS:
      self.armed = self.done = False
      self.t = 0.0
      return False
    if green_alert_fired:
      self.armed = True
      self.t = 0.0
    if not self.armed or self.done:
      return False
    if standstill and brake_pressed:
      self.t += dt
    else:
      self.t = 0.0   # foot came off the brake: they're going
    if self.t >= WAIT_S:
      self.done = True
      return True
    return False


class LineRotation:
  def __init__(self, lines=LINES, rng=None):
    self.lines = list(lines)
    self.rng = rng or random.Random()
    self.queue = []

  def next(self) -> str:
    if not self.queue:
      self.queue = self.lines[:]
      self.rng.shuffle(self.queue)
    return self.queue.pop()
