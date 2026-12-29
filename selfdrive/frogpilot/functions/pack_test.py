"""One-tap test: does this Bolt tell the comma its high-voltage battery's charge level and capacity?

Same rules as car_codes.py: runs once, only when asked, inside the fingerprinting window at car start while the panda is in its
diagnostic-only mode. Read requests only (UDS 0x22). The requests and formulas come from OVMS's 2017-18 Bolt support
(vehicle_boltev.cpp), so on a 2022 every number is unproven until it's checked against the car; the raw bytes are kept for that.
"""
import json
import time

TX_ADDR = 0x7E4            # battery system, answers on 0x7EC
NOMINAL_V = 350.0          # 96 cells x 3.65 V, to turn Ah into kWh
PENDING_TIMEOUT = 1.0      # s; "please wait" answers must not hold up startup
BUSES = (1, 0)             # the OBD2 port first, then the camera connector

CHARGE, CAPACITY, CAPACITY_OLD, VOLTS, TEMP = 0x8334, 0x45F9, 0x41A3, 0x432D, 0x434F


def decode(pid: int, d: bytes):
  """The value, or None if it can't be right for a Bolt battery."""
  if len(d) < (1 if pid in (CHARGE, TEMP) else 2):
    return None
  word = (d[0] << 8 | d[1]) if len(d) > 1 else 0
  value, low, high = {
    CHARGE: (min(d[0] * 39 / 99, 100.0), 0, 100),                 # %
    CAPACITY: (word / 100, 100, 220),                             # Ah, 2019 and newer
    CAPACITY_OLD: (word / 10, 100, 220),                          # Ah, 2017-18
    VOLTS: (word * 0.52, 250, 420),
    TEMP: (d[0] - 40, -40, 70),                                   # C
  }[pid]
  return value if low <= value <= high else None


def read_pack(sendcan, logcan, query_class=None, timeout: float = 0.2) -> dict:
  """{"time", "raw": {pid: hex}, "bus"}. Stops at the first connection that answers."""
  if query_class is None:
    from openpilot.selfdrive.car.isotp_parallel_query import IsoTpParallelQuery as query_class
  result = {"time": time.time(), "raw": {}, "bus": None}
  for bus in BUSES:
    for pid in (CHARGE, CAPACITY, CAPACITY_OLD, VOLTS, TEMP):
      if pid == CAPACITY_OLD and CAPACITY in result["raw"]:
        continue
      did = pid.to_bytes(2, "big")
      q = query_class(sendcan, logcan, bus, [TX_ADDR], [b"\x22" + did], [b"\x62" + did], response_pending_timeout=PENDING_TIMEOUT)
      for payload in q.get_data(timeout, total_timeout=2.0).values():
        result["raw"][pid] = bytes(payload).hex()
    if result["raw"]:
      result["bus"] = bus
      break
  return result


def format_report(result: dict) -> str:
  stamp = time.strftime("%b %-d, %Y %-I:%M %p", time.localtime(result["time"]))
  lines = [f"Battery charge test: {stamp}", ""]
  if result.get("error"):
    return "\n".join(lines + [f"The test didn't finish: {result['error']}"])
  raw = result["raw"]
  if not raw:
    return "\n".join(lines + ["The car didn't answer. The comma may not be able to get these numbers on this car."])
  got = {pid: decode(pid, bytes.fromhex(h)) for pid, h in raw.items()}
  cap_pid = CAPACITY if CAPACITY in raw else CAPACITY_OLD
  charge, cap = got.get(CHARGE), got.get(cap_pid)

  def row(name, pid, text):
    lines.append(f"{name}: " + (text(got[pid]) if got.get(pid) is not None else "answer didn't make sense" if pid in raw else "no answer"))

  row("Charge level", CHARGE, lambda v: f"{v:.0f}%")
  row("Battery capacity", cap_pid, lambda v: f"{v:.1f} Ah, about {v * NOMINAL_V / 1000:.1f} kWh when full")
  if charge is not None and cap is not None:
    lines.append(f"In the battery now: about {cap * NOMINAL_V / 1000 * charge / 100:.1f} kWh")
  row("Battery voltage", VOLTS, lambda v: f"{v:.0f} V")
  row("Battery temperature", TEMP, lambda v: f"{v * 9 / 5 + 32:.0f}\u00B0F")
  lines += ["", "The kWh numbers are estimates. None of these are proven on a 2022 Bolt yet, so check the charge level against the car.", "",
            f"Raw ({'OBD2 port' if result['bus'] == 1 else 'camera connector'}): " + ", ".join(f"{pid:04X}={h}" for pid, h in raw.items())]
  return "\n".join(lines)


def run_requested_test(params, logcan, sendcan, set_obd_multiplexing, query_class=None) -> None:
  """Called from fingerprinting while the panda is still in diagnostic-only mode. Never raises; one tap is one try."""
  try:
    if not params.get_bool("PackTestRequest"):
      return
    params.remove("PackTestRequest")
    try:
      set_obd_multiplexing(params, True)
      result = read_pack(sendcan, logcan, query_class)
    except Exception as e:
      result = {"time": time.time(), "error": f"{type(e).__name__}: {e}"[:160]}
    params.put("PackTestReport", format_report(result))
  except Exception:
    pass


def run_start_read(params, params_memory, logcan, sendcan, set_obd_multiplexing, query_class=None) -> None:
  """Charge level, capacity and battery temperature at every start, for the battery on the driving screen (charge_gauge.py).
  Same window and rules as the test above. One short try each, on the OBD2 port that answered on Dec 28; if the first doesn't
  answer, the rest aren't asked, so a silent car costs about 0.2 s. Never raises."""
  try:
    params_memory.remove("PackStart")
    if not params.get_bool("SmartEcoCruise"):
      return
    if query_class is None:
      from openpilot.selfdrive.car.isotp_parallel_query import IsoTpParallelQuery as query_class
    set_obd_multiplexing(params, True)
    got = {}
    for pid in (CHARGE, CAPACITY, TEMP):
      did = pid.to_bytes(2, "big")
      q = query_class(sendcan, logcan, BUSES[0], [TX_ADDR], [b"\x22" + did], [b"\x62" + did], response_pending_timeout=0.3)
      for payload in q.get_data(0.2, total_timeout=0.5).values():
        got[pid] = decode(pid, bytes(payload))
      if got.get(CHARGE) is None:
        return
    now = time.time()
    params_memory.put("PackStart", json.dumps({"id": f"{now:.1f}", "soc": round(got[CHARGE], 1), "ah": got.get(CAPACITY), "temp_c": got.get(TEMP)}))
  except Exception:
    pass
