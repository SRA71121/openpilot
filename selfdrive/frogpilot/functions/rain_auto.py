"""
Smart Eco fork: automatic rain mode in daylight (Dec 2026).

The Bolt's body module raises one bit (CAN 0x142 byte 6 bit 4) whenever the car wants its headlights on:
when it's dark, or when the wipers are running. Stephen's Dec 3 test (parked, wipers on 4 min then off 4 min,
light unchanged) showed it following the wipers. At night it's always on, so it can't tell rain from dark.

So: bit on while the comma's camera says it's clearly not night (light > LIGHT_MIN) -> wipers are running.
  - held ON_HOLD_S (30 s) -> rain mode on (marked automatic); short wipes and car washes don't count
  - bit off OFF_HOLD_S -> rain mode off, but only if it was turned on automatically
  - if the driver switches it off while the wipers are still going, it stays off until the wipers stop
"""
LIGHT_MIN = 80.0     # comma light reading 0-100: real night ~0, dry day ~100, Dec 3 rainy morning ~96
ON_HOLD_S = 30.0  # wipers must stay on 30 s (a car wash or a quick washer wipe won't trigger it)
OFF_HOLD_S = 30.0
WIPER_BIT = (0x142, 6, 4)  # (address, byte, bit) on bus 0


def wiper_bit(dat: bytes) -> bool:
  _, byte, bit = WIPER_BIT
  return len(dat) > byte and bool((dat[byte] >> bit) & 1)


class RainAuto:
  def __init__(self):
    self.auto_on = False      # rain mode is on because of the wipers
    self.override = False     # driver turned it off while wipers were running
    self.on_t = 0.0
    self.off_t = 0.0

  def update(self, dt: float, bit_on: bool, light: float, rain_mode: bool):
    """Returns (new_rain_mode or None for no change, auto_on)."""
    if self.auto_on and not rain_mode:     # driver tapped it off
      self.auto_on = False
      self.override = True

    daylight = light > LIGHT_MIN
    wipers = bit_on and daylight

    self.on_t = self.on_t + dt if wipers else 0.0
    self.off_t = self.off_t + dt if (not bit_on and daylight) else 0.0

    if not bit_on:
      self.override = False

    if self.on_t >= ON_HOLD_S and not rain_mode and not self.override:
      self.auto_on = True
      return True, True
    if self.auto_on and self.off_t >= OFF_HOLD_S:
      self.auto_on = False
      return False, False
    return None, self.auto_on
