"""One-minute parked test: can the comma keep hearing the car's OBD2 port once it's in driving mode?

Listens only. boardd switches the comma's third CAN connection to the OBD2 port while ObdListen is set (and switches it back by
itself after OBD_LISTEN_MAX_S in boardd.cc). The panda's safety rules don't change: it sends nothing on that connection in GM mode.
Runs inside smart_ecod. Tires (0x52A) and pack voltage / current (0x2C7) were found Dec 26, 2026 in the first seconds of a start.
"""
import time

TEST_S = 60.0
SETTLE_S = 20.0        # after the car turns on, so startup is finished before anything is switched
KPA_TO_PSI = 0.1450377
TIRE_NAMES = ("Left front", "Left rear", "Right front", "Right rear")


def tire_psi(raw):
  """Raw x 4 = kPa. None if it can't be a tire pressure (0 or 255 = sensor not heard yet)."""
  psi = raw * 4 * KPA_TO_PSI
  return psi if 5.0 < psi < 80.0 else None


class ListenTest:
  def __init__(self, start_t):
    self.start_t = start_t
    self.active = False
    self.begin = 0.0

  def ready(self, now, parked):
    return not self.active and parked and now - self.start_t > SETTLE_S

  def start(self, now):
    self.active, self.begin = True, now
    self.tires, self.tire_n, self.volts, self.amps, self.hv_n = None, 0, None, None, 0
    self.seconds = set()

  def heard_tires(self, now, raw4):
    self.tires, self.tire_n = [tire_psi(r) for r in raw4], self.tire_n + 1
    self.seconds.add(min(int(now - self.begin), int(TEST_S) - 1))

  def heard_battery(self, now, volts, amps):
    self.volts, self.amps, self.hv_n = volts, amps, self.hv_n + 1
    self.seconds.add(min(int(now - self.begin), int(TEST_S) - 1))

  def update(self, now, parked, wall=None):
    """The report once the test is over, else None."""
    if not self.active:
      return None
    if parked and now - self.begin < TEST_S:
      return None
    self.active = False
    return self.report(now - self.begin, parked, time.time() if wall is None else wall)

  def report(self, lasted, parked, wall):
    stamp = time.strftime("%b %-d, %Y %-I:%M %p", time.localtime(wall))
    lines = [f"Listening test: {stamp}", ""]
    if not parked:
      lines += ["It stopped early because the car left Park.", ""]
    if not self.seconds:
      return "\n".join(lines + ["Nothing came through from the OBD2 port."])
    lines.append(f"Heard the car in {len(self.seconds)} of {max(int(lasted), 1)} seconds.")
    if self.tires:
      lines += ["", "Tires (psi):"] + [f"  {n}: " + (f"{p:.0f}" if p is not None else "no reading") for n, p in zip(TIRE_NAMES, self.tires)]
      lines.append(f"  Heard {self.tire_n} times")
    else:
      lines += ["", "Tires: nothing heard"]
    if self.volts is not None:
      lines += ["", f"Battery: {self.volts:.0f} V, using {-self.volts * self.amps / 1000:.1f} kW", f"  Heard {self.hv_n} times"]
    else:
      lines += ["", "Battery: nothing heard"]
    return "\n".join(lines + ["", "Compare the tires with the Tire Pressure page on the dash."])
