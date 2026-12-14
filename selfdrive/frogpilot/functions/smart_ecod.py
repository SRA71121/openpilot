#!/usr/bin/env python3
"""
smart_ecod - Smart Eco Cruise monitoring daemon (Phase 2/3).

Runs only onroad and only when the "SmartEcoCruise" param is on.
Reads:     carState, carControl, liveLocationKalman, and (optionally) raw CAN
Publishes: smartEcoState
Commands:  NOTHING. This process does not publish sendcan, carControl, or any
           planner message, and nothing in controls/planning subscribes to it.

Measured HV power (GM 0x2C7 BECMBatteryVoltageCurrent) is read with a private
CANParser in this process, NOT added to carstate's parser. If the message isn't
on the bus, the car's CAN validity is unaffected; this daemon just stops looking
after PROBE_S and falls back to the physics estimate.
"""
import datetime
import signal
import time

import cereal.messaging as messaging
from cereal import car, log
from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.frogpilot.functions.smart_eco import EcoInputs, EcoScore, MeasuredPower, MotorTorquePower, RegenLimit, SmartEcoMonitor, \
  parse_config, \
  read_season_bands
from openpilot.selfdrive.frogpilot.functions import smart_eco_trips as trips

RATE_HZ = 20
PARAMS_RELOAD_S = 5.0
PROBE_S = 60.0               # stop draining CAN if the HV message never shows up
HV_MSG = "BECMBatteryVoltageCurrent"
HV_ADDR = 711                # 0x2C7
TQ_MSG = "SmartEcoMotorTorque"
TQ_ADDR = 211                # 0xD3: drive-motor torque (Smart Eco fork, from Stephen's logs)
BRAKE_MSG = "BRAKE_RELATED"
BRAKE_ADDR = 532             # 0x214: driver's hydraulic brake pressure (0 while braking on regen alone)
PADDLE_MSG = "SmartEcoRegenPaddle"
PADDLE_ADDR = 189            # 0xBD: regen paddle, 2 = pulled
REGEN_FULL_N = 2000.0        # regen force that fills the coach's green bar (pedal regen caps near 1500 N)
STALE_S = 0.5
ECO_DBC = "smart_eco_gm"     # read-only extra DBC with just these two messages
PT_BUS = 0
CHECKPOINT_S = 30.0


def read_bands(params):
  return read_season_bands(params.get_float, datetime.date.today().month)  # summer or winter set, by date


def make_hv_parser(CP):
  if CP.carName != "gm":
    return None
  try:
    from opendbc.can.parser import CANParser
    return CANParser(ECO_DBC, [(HV_MSG, 0), (TQ_MSG, 0), (BRAKE_MSG, 0), (PADDLE_MSG, 0)], PT_BUS)
  except Exception:
    cloudlog.exception("smart_ecod: HV parser unavailable, using estimate only")
    return None


def main():
  params = Params()
  with car.CarParams.from_bytes(params.get("CarParams", block=True)) as CP:
    car_mass = float(CP.mass)
    hv_parser = make_hv_parser(CP)

  profiles_raw = params.get("SmartEcoProfiles")
  model_raw = params.get("SmartEcoModel")
  bands = read_bands(params)
  cfg = parse_config(profiles_raw, model_raw, bands)
  score = EcoScore(float(cfg.model.get("usable_kwh") or 65.0))

  measured = MeasuredPower(int(cfg.model.get("measured_current_sign") or 0)) if hv_parser else None
  monitor = SmartEcoMonitor(cfg, car_mass, measured)
  torque = MotorTorquePower() if hv_parser else None

  can_sock = messaging.sub_sock("can", timeout=0) if hv_parser else None
  sm = messaging.SubMaster(["carState", "carControl", "liveLocationKalman"])
  pm = messaging.PubMaster(["smartEcoState"])

  start_t = time.monotonic()
  brake = {"p": 0.0, "t": -1.0, "paddle": False, "paddle_t": -1.0, "outside_c": None, "regen_limit": RegenLimit()}
  last_reload = start_t
  hv_seen = False
  rk = Ratekeeper(RATE_HZ, print_delay_threshold=None)

  # Trip log: store any drive that ended without a clean shutdown, then start a new one
  try:
    trips.recover_unfinished()
  except Exception:
    cloudlog.exception("smart_ecod: trip recovery failed")
  trip = trips.TripLog(time.time())
  last_checkpoint = start_t
  last_t = start_t

  def _stop(*_):
    raise SystemExit
  signal.signal(signal.SIGTERM, _stop)

  try:
    _loop(params, monitor, measured, torque, brake, hv_parser, can_sock, sm, pm, rk, trip, car_mass,
          profiles_raw, model_raw, bands, score, start_t, last_reload, hv_seen, last_checkpoint, last_t)
  finally:
    try:
      trips.finalize(trip)
    except Exception:
      cloudlog.exception("smart_ecod: trip finalize failed")


def _loop(params, monitor, measured, torque, brake, hv_parser, can_sock, sm, pm, rk, trip, car_mass,
          profiles_raw, model_raw, bands, score, start_t, last_reload, hv_seen, last_checkpoint, last_t):
  while True:
    sm.update(0)
    now = time.monotonic()

    # Live-reload settings (cheap: params read every few seconds)
    if now - last_reload > PARAMS_RELOAD_S:
      last_reload = now
      p_raw, m_raw, b_now = params.get("SmartEcoProfiles"), params.get("SmartEcoModel"), read_bands(params)
      if p_raw != profiles_raw or m_raw != model_raw or b_now != bands:
        profiles_raw, model_raw, bands = p_raw, m_raw, b_now
        monitor.reconfigure(parse_config(profiles_raw, model_raw, bands), car_mass)
      try:   # the car's outside temperature (maintenanced), for "Battery Cold" vs "Battery Full"
        oc = Params("/dev/shm/params").get("OutsideTempC", encoding="utf8")
        brake["outside_c"] = float(oc) if oc else None
      except ValueError:
        brake["outside_c"] = None

    # Optional measured power
    if can_sock is not None:
      can_strs = messaging.drain_sock_raw(can_sock)
      if can_strs:
        updated = hv_parser.update_strings(can_strs)
        if HV_ADDR in updated:
          hv_seen = True
          vals = hv_parser.vl[HV_MSG]
          measured.update(now, float(vals["HVBatteryVoltage"]), float(vals["HVBatteryCurrent"]))
        if BRAKE_ADDR in updated:
          brake["p"], brake["t"] = float(hv_parser.vl[BRAKE_MSG]["UserBrakePressure"]), now
        if PADDLE_ADDR in updated:
          brake["paddle"], brake["paddle_t"] = int(hv_parser.vl[PADDLE_MSG]["RegenPaddle"]) == 2, now
        if TQ_ADDR in updated:
          hv_seen = True
          torque.update(now, float(hv_parser.vl[TQ_MSG]["MotorTorqueRaw"]), float(sm["carState"].vEgo))
      if not hv_seen and now - start_t > PROBE_S:
        cloudlog.warning("smart_ecod: no power signals on bus; using power estimate only")
        can_sock = None  # stop paying the CAN-drain cost

    cs = sm["carState"]
    llk = sm["liveLocationKalman"]
    pitch_valid = (sm.valid["liveLocationKalman"] and llk.status == log.LiveLocationKalman.Status.valid
                   and llk.calibratedOrientationNED.valid and len(llk.calibratedOrientationNED.value) == 3)
    inp = EcoInputs(
      t=now,
      v_ego=cs.vEgo,
      a_ego=cs.aEgo,
      pitch=llk.calibratedOrientationNED.value[1] if pitch_valid else 0.0,
      pitch_valid=pitch_valid,
      gas_pressed=cs.gasPressed,
      long_active=sm["carControl"].longActive,
      motor_wheel_kw=torque.kw(now) if torque is not None else None,
    )
    o = monitor.update(inp)

    # Trip log (route detection uses GPS start/end; stored only on this device)
    pos = None
    if sm.valid["liveLocationKalman"] and llk.positionGeodetic.valid and len(llk.positionGeodetic.value) >= 2:
      pos = (llk.positionGeodetic.value[0], llk.positionGeodetic.value[1])
    dt = min(max(now - last_t, 0.0), 0.5)
    last_t = now
    trip.update(dt, inp.v_ego, inp.a_ego, o.drive_kw, o.target_kw, o.measured_kw, pos,
                bool(cs.leftBlinker or cs.rightBlinker))
    score.update(dt, inp.v_ego, o.drive_kw, o.target_kw)
    trip.eco_score = score.trip_score
    if now - last_checkpoint > CHECKPOINT_S:
      last_checkpoint = now
      try:
        trips.checkpoint(trip)
      except Exception:
        cloudlog.exception("smart_ecod: checkpoint failed")

    msg = messaging.new_message("smartEcoState")
    msg.valid = sm.all_checks(["carState"])
    s = msg.smartEcoState
    s.enabled = True
    s.profileIdx = o.profile_idx
    s.profileMinKw = o.profile_min_kw
    s.profileTargetKw = o.profile_target_kw
    s.targetKw = o.target_kw
    s.vEgo = inp.v_ego
    s.estimatedKw = o.estimated_kw
    s.measuredAvailable = o.measured_kw is not None
    s.measuredKw = o.measured_kw if o.measured_kw is not None else 0.0
    if measured is not None:
      s.measuredSign = measured.sign
      s.hvVoltage = measured.voltage
      s.hvCurrent = measured.current
    s.powerKw = o.power_kw
    # Regen coach inputs
    wheel_kw = torque.kw(now) if torque is not None else None
    s.wheelKw = wheel_kw if wheel_kw is not None else -999.0
    if wheel_kw is not None and wheel_kw < 0:
      s.regenFrac = min(-wheel_kw * 1000.0 / max(inp.v_ego, 1.0) / REGEN_FULL_N, 1.0)
    s.brakePressure = brake["p"] if now - brake["t"] < STALE_S else 0.0
    paddle = brake["paddle"] and now - brake["paddle_t"] < STALE_S
    limited = brake["regen_limit"].update(now, inp.v_ego, wheel_kw, paddle, s.brakePressure)
    s.regenLimited = brake["regen_limit"].kind(limited, brake["outside_c"], now - start_t)
    s.roadLoadKw = o.road_load_kw
    s.gradePct = o.grade_pct
    s.overTarget = o.over_target
    s.driverOnAccelerator = inp.gas_pressed
    s.driverOverride = o.driver_override
    s.longActive = inp.long_active
    s.recommendedMaxAccel = o.recommended_max_accel
    s.tripEnergyKwh = o.trip_energy_kwh
    s.tripExcessKwh = o.trip_excess_kwh
    s.tripDistanceKm = o.trip_distance_km
    s.tripOverTargetS = o.trip_over_target_s
    s.ecoScore = score.score if score.score is not None else -1.0
    s.ecoTripScore = score.trip_score if score.trip_score is not None else -1.0
    s.paceMiPerKwh = score.pace_mi_per_kwh or 0.0
    s.paceRangeMi = score.pace_range_mi or 0.0
    s.driveKw = o.drive_kw
    pm.send("smartEcoState", msg)

    rk.keep_time()


if __name__ == "__main__":
  main()
