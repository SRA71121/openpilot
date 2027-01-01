"""
Smart Eco fork: Brake Clean (Stephen's idea, Dec 27 2026). Pure logic, no openpilot imports.

A Bolt slows with regen nearly all the time, so the rotors rust from lack of use. About once a month the comma says it's
time, and the driver picks who does it:
  you: brake with the pedal a little firmer than usual. The comma only counts, it never touches the brakes.
  car: with openpilot driving, real slowdowns go to the brake pads instead of regen (carcontroller), and the car also
       slows for drops in the speed limit ahead (55 to 40 at the bottom of a hill).
       Jan 1 2027 (Stephen): the pads work in pulses, about 1.8 s on and 1.2 s off with regen between, so every pulse counts as
       a press. Going downhill toward a lower limit it doesn't hold the set speed: it starts pulsing down to it right away.
Either way it's done after PRESSES_NEEDED presses where the real brakes did the work, not after a time limit.

  PadCounter   (smart_ecod)     counts those presses, always, from the car's own messages
  PadHandoff   (carcontroller)  moves an easy slowdown from regen to the pads; a hard stop always gets everything at once
  LimitDrop    (planner)        the lower speed limit ahead, and when to start slowing for it
"""
import json
import math

PRESSES_NEEDED = 10       # Hyundai and Kia's own brake disc cleaning uses about 10
MPH = 0.44704

# ---- counting ----
MIN_SPEED = 8 * MPH       # below this the pads do the last bit of nearly every stop anyway
HOLD_S = 1.5              # real pad work for this long makes a press
GAP_S = 1.0               # let go this long and the next one is a new press
USER_P = 10.0             # 0x214, the driver's brake pressure: 0 while the pedal is only getting regen
USER_PEAK = 25.0          # and it has to reach this: a light touch barely moves the pads against the rotor
CMD_BRAKE = 40.0          # openpilot's friction brake command (100 = about 1 m/s^2)


class PadCounter:
  """update() returns True once per press, when it ends."""
  def __init__(self):
    self.on_s = 0.0      # this press so far
    self.off_s = 0.0
    self.cmd_s = 0.0     # how much of it the car did
    self.peak = 0.0      # the most the driver pushed

  def update(self, dt, v_ego, user_p, cmd_brake, wheel_kw, mass_kg):
    user = user_p >= USER_P
    cmd = cmd_brake >= CMD_BRAKE
    if cmd and not user and wheel_kw is not None:
      # The car may turn a brake command back into regen: only count it when the pads are doing more than the motor
      regen_ms2 = max(-wheel_kw, 0.0) * 1000.0 / max(v_ego, 1.0) / max(mass_kg, 1.0)
      cmd = regen_ms2 < cmd_brake / 100.0
    working = v_ego > MIN_SPEED and (user or cmd)
    if working:
      self.on_s += dt
      self.off_s = 0.0
      self.peak = max(self.peak, user_p)
      self.cmd_s += dt if cmd else 0.0
      return False
    self.off_s += dt
    if self.on_s > 0.0 and self.off_s >= GAP_S:
      done = self.on_s >= HOLD_S and (self.peak >= USER_PEAK or self.cmd_s >= HOLD_S)
      self.on_s = self.cmd_s = self.peak = 0.0
      return done
    return False


# ---- regen to pads ----
PAD_START = 0.3           # m/s^2 of slowing regen still handles by itself (speed holding)
PAD_BLEND = 0.4           # handed over across this much more (all pads by 0.7)
PAD_FIRM = 1.5            # asking for more than this is a real stop: regen and brakes together, right away, as always
PAD_STEP = 5.0            # brake command change per update (25 a second)
PAD_MAX_S = 10.0          # longest stretch on the pads before regen takes over, so a long hill doesn't heat them up
PAD_REST_S = 20.0
RATE_S = 0.04
PULSE_ON_S = 1.8          # pads this long (a press needs HOLD_S of pad work)...
PULSE_OFF_S = 1.5         # ...then regen this long (a press ends after GAP_S off, pads ramping down), so each pulse counts


class PadHandoff:
  """Returns (gas/regen command, friction brake command) for one update."""
  def __init__(self):
    self.brake = 0.0
    self.mixing = False       # the pads are carrying some of regen's share right now
    self.pad_s = 0.0
    self.rest_s = 0.0
    self.pulse_s = 0.0        # time into the current run of pulses

  def follow(self, brake):
    """Something else set the brakes this update (stopping, not driving)."""
    self.brake, self.mixing = float(brake), False

  def update(self, on, accel, gas, brake, zero_gas, max_brake, accel_min):
    """accel: slowing asked for (m/s^2, negative); gas, brake: what openpilot would send without Brake Clean."""
    if self.rest_s > 0.0:
      self.rest_s -= RATE_S
    if accel < -PAD_FIRM:                        # never slower to brake than normal
      self.brake = max(float(brake), self.brake - PAD_STEP) if self.mixing else float(brake)
      self.mixing = self.brake > brake
      self.pad_s = 0.0
      return gas, int(round(min(self.brake, max_brake)))
    blend = min(max((-accel - PAD_START) / PAD_BLEND, 0.0), 1.0) if on and self.rest_s <= 0.0 else 0.0
    if blend > 0.0:          # pulses: pads, then regen, then pads again, for as long as this slowdown lasts
      phase = self.pulse_s % (PULSE_ON_S + PULSE_OFF_S)
      self.pulse_s += RATE_S
      if phase >= PULSE_ON_S:
        blend = 0.0
    else:
      self.pulse_s = 0.0
    if blend == 0.0 and (not self.mixing or self.brake <= brake):   # plain driving: hands off completely
      self.follow(brake)
      self.pad_s = max(self.pad_s - RATE_S, 0.0)
      return gas, brake
    self.mixing = True
    pad = max_brake * min(accel / accel_min, 1.0) if accel < 0.0 else 0.0
    want = brake * (1.0 - blend) + max(pad, brake) * blend
    self.brake = max(min(want, self.brake + PAD_STEP), self.brake - PAD_STEP, float(brake) if blend == 0.0 else 0.0)
    if blend > 0.5:
      self.pad_s += RATE_S
      if self.pad_s >= PAD_MAX_S:
        self.pad_s, self.rest_s = 0.0, PAD_REST_S
    # Regen only lets go as far as the pads have actually taken over
    share = blend * min(self.brake / pad, 1.0) if pad > 0.0 else 0.0
    out_gas = int(round(gas + (zero_gas - gas) * share)) if gas < zero_gas else gas
    return out_gas, int(round(self.brake))


# ---- lower speed limit ahead ----
DROP_MIN = 4 * MPH        # smaller than this isn't a drop
TARGET_MIN = 20 * MPH
SLOW_MS2 = 0.9            # planned slowing: firm enough for the pads, easy on whoever's behind
LEAD_S = 1.5
UNKNOWN_S = 10.0
GONE_S = 3.0              # the lower limit is no longer on the road ahead (turned off, or the map changed its mind)
A_SLOW = -1.2             # the normal cruise slowing limit
DOWNHILL_GRADE = 0.03     # 3% down or steeper = downhill
DOWNHILL_LOOK_M = 1000.0  # downhill toward a lower limit this close: start slowing now instead of holding the set speed


def parse_next_limit(raw):
  """(lat, lon, m/s) from mapd's NextMapSpeedLimit, or None."""
  try:
    d = json.loads(raw) if raw else {}
    lat, lon, v = float(d["latitude"]), float(d["longitude"]), float(d["speedlimit"])
    return (lat, lon, v) if v > 1.0 and (lat or lon) else None
  except (ValueError, TypeError, KeyError):
    return None


def distance_m(lat1, lon1, lat2, lon2):
  x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
  return 6371000.0 * math.hypot(x, math.radians(lat2 - lat1))


class LimitDrop:
  """Only acts where the limit goes DOWN. It doesn't care how fast the driver set the car otherwise. A tap on the gas lets go
  of it until the next drop. If the clean finishes inside the slower zone it holds until that zone ends, so the car doesn't
  speed back up."""
  def __init__(self):
    self.target = None        # m/s being held
    self.skip = None          # the drop the driver overrode
    self.prev_limit = 0.0
    self.unknown_s = 0.0
    self.gone_s = 0.0
    self.inside = False

  def update(self, dt, on, engaged, gas_pressed, v_ego, limit, ahead, dist, grade=0.0):
    """limit: limit here (m/s, 0 unknown); ahead: next limit (m/s) or None, dist meters away; grade: + uphill, - downhill.
    Returns the target or None."""
    prev, known = self.prev_limit, limit > 1.0
    if known:
      self.prev_limit = limit
    if not engaged:
      self.target, self.skip, self.inside = None, None, False
      return None
    if self.target is not None:
      if gas_pressed:
        self.skip, self.target, self.inside = self.target, None, False
        return None
      if known and limit <= self.target + 0.5:
        self.inside = True
      coming = ahead is not None and abs(ahead - self.target) <= 0.5
      self.unknown_s = 0.0 if coming or (known and (self.inside or ahead is not None)) else self.unknown_s + dt
      left_zone = self.inside and known and limit > self.target + 0.5
      gone = not self.inside and (ahead is None or abs(ahead - self.target) > 0.5) and known and limit > self.target + 0.5
      self.gone_s = self.gone_s + dt if gone else 0.0
      if left_zone or self.gone_s > GONE_S or self.unknown_s > UNKNOWN_S:
        self.target, self.inside, self.unknown_s, self.gone_s = None, False, 0.0, 0.0
    if known and self.skip is not None and limit > self.skip + 0.5 and (ahead is None or abs(ahead - self.skip) > 0.5):
      self.skip = None        # past the one they overrode
    if not on or gas_pressed:
      return self.target
    # a drop coming up, or one the map only noticed once we were in it
    # (off-ramps often have no limit listed: compare with the last road's, and look at the road the ramp leads to)
    new, came_from = None, limit if known else prev
    if ahead is not None and ahead >= TARGET_MIN and ahead < came_from - DROP_MIN and v_ego > ahead:
      downhill = grade <= -DOWNHILL_GRADE
      if dist <= (v_ego ** 2 - ahead ** 2) / (2 * SLOW_MS2) + v_ego * LEAD_S or (downhill and dist <= DOWNHILL_LOOK_M):
        new = ahead
    elif known and prev > 1.0 and TARGET_MIN <= limit < prev - DROP_MIN:
      new = limit
    if new is not None and new != self.skip and (self.target is None or new < self.target):
      self.target, self.inside, self.unknown_s, self.gone_s = new, False, 0.0, 0.0
    return self.target
