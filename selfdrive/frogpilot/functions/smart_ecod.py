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

Since Dec 18 2026 this is the only fork process that reads the car's messages. It also keeps
(moved here so maintenanced and raind no longer decode the whole CAN stream in Python):
  - the outside air temperature (0x3FC): OutsideTempC (memory) and OutsideTempLast, as maintenanced did
  - automatic rain mode from the wipers in daylight (0x142), as raind did, when RainAutoWipers is on
"""
import datetime
import json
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
from openpilot.selfdrive.frogpilot.functions import maintenance as mt
from openpilot.selfdrive.frogpilot.functions.rain_auto import RainAuto
from openpilot.selfdrive.frogpilot.functions.listen_test import ListenTest, tire_psi
from openpilot.selfdrive.frogpilot.functions.car_listen import CarListen, TripOdometer
from openpilot.selfdrive.frogpilot.functions import charge_gauge as cg
from openpilot.selfdrive.frogpilot.functions.auto_tune import Recorder
from openpilot.selfdrive.frogpilot.functions.brake_clean import PadCounter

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
WIPER_MSG = "SmartEcoHeadlightWiper"
WIPER_ADDR = 322             # 0x142 byte 6 bit 4: headlights wanted (dark or wipers) - rain mode in daylight
TEMP_MSG = "SmartEcoOutsideTemp"
TEMP_ADDR = 1020             # 0x3FC: outside air temperature
ODO_MSG = "SmartEcoOdometer"
ODO_ADDR = 288               # 0x120: the car's odometer, once a second
WIPER_STALE_S = 60.0         # treat the wiper signal as off if it hasn't been seen in this long (as raind did)
RAIN_EVERY = 4               # rain mode logic at 5 Hz, as raind ran it
TEMP_SAVE_S = 60.0
GAUGE_SAVE_S = 60.0          # charge level kept for a restart mid-drive
REGEN_FULL_N = 2000.0        # regen force that fills the coach's green bar (pedal regen caps near 1500 N)
STALE_S = 0.5
TIRE_MSG = "SmartEcoTires"
TIRE_ADDR = 1322             # 0x52A: tire pressures, only on the OBD2 port
OBD_BUS = 1                  # the OBD2 port, only while ObdListen is set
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
    return CANParser(ECO_DBC, [(HV_MSG, 0), (TQ_MSG, 0), (BRAKE_MSG, 0), (PADDLE_MSG, 0), (WIPER_MSG, 0), (TEMP_MSG, 0), (ODO_MSG, 0)], PT_BUS)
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
  sm = messaging.SubMaster(["carState", "carControl", "liveLocationKalman", "wideRoadCameraState", "gpsLocation"])
  pm = messaging.PubMaster(["smartEcoState"])

  start_t = time.monotonic()
  brake = {"p": 0.0, "t": -1.0, "paddle": False, "paddle_t": -1.0, "outside_c": None, "regen_limit": RegenLimit()}
  # Outside temperature and automatic rain mode (formerly maintenanced and raind)
  extras = {"temp": mt.OutsideTemp(params.get("OutsideTempLast", encoding="utf8")), "temp_save": 0.0, "temp_shown": None, "odo": mt.CarOdometer(),
            "pads": PadCounter(), "presses": 0, "drive_id": int(time.time()), "tune": Recorder(time.time()), "tune_msg": "", "tune_t": 0.0, "limit": 0.0,
            "listen": ListenTest(start_t), "obd_parser": None, "car": CarListen(start_t), "car_parser": None, "car_on": False,
            "trip_odo": TripOdometer(), "tire_n": 0, "gauge_save": start_t,
            "rain": RainAuto(), "rain_on": params.get_bool("RainAutoWipers"), "rain_mode": params.get_bool("RainMode"),
            "wiper": False, "wiper_t": -1e9, "light": 100.0, "frame": 0, "mem": Params("/dev/shm/params"),
            # Trip Report recording (trip_detail.py): lane position read twice a second, only the newest model frame
            "model_sock": messaging.sub_sock("modelV2", conflate=True, timeout=0), "model_t": 0.0, "dark": False,
            "detail_off": False, "next_start_done": False}
  extras["gauge"] = make_gauge(params, extras["mem"])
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
          profiles_raw, model_raw, bands, score, start_t, last_reload, hv_seen, last_checkpoint, last_t, extras)
  finally:
    extras["mem"].put("AutoTuneMsg", "")
    if extras["listen"].active or extras["car_on"]:
      extras["mem"].put_bool("ObdListen", False)
      extras["mem"].remove("ListenTestRequest")
    try:
      if extras["gauge"].soc is not None:
        params.put("BatteryGauge", extras["gauge"].to_json())
      heard = extras["car"].flush(trip.miles)
      if heard is not None:
        save_heard(extras, trip, heard)
    except Exception:
      cloudlog.exception("smart_ecod: last listen failed")
    try:
      trips.finalize(trip)
    except Exception:
      cloudlog.exception("smart_ecod: trip finalize failed")


def step_listen_test(params, ex, now, check, can_strs, parked):
  """Listening Test: runs only when asked, in Park. Never allowed to stop the eco loop."""
  try:
    mem, test = ex["mem"], ex["listen"]
    if check and not test.active and mem.get_bool("ListenTestRequest") and test.ready(now, parked):
      from opendbc.can.parser import CANParser
      ex["obd_parser"] = CANParser(ECO_DBC, [(TIRE_MSG, 0), (HV_MSG, 0)], OBD_BUS)
      test.start(now)
      mem.put_bool("ObdListen", True)
    if not test.active:
      return
    if can_strs:
      p = ex["obd_parser"]
      heard = p.update_strings(can_strs)
      if TIRE_ADDR in heard:
        v = p.vl[TIRE_MSG]
        test.heard_tires(now, [int(v[k]) for k in ("TireLF", "TireLR", "TireRF", "TireRR")])
      if HV_ADDR in heard:
        test.heard_battery(now, float(p.vl[HV_MSG]["HVBatteryVoltage"]), float(p.vl[HV_MSG]["HVBatteryCurrent"]))
    report = test.update(now, parked)
    if report is not None:
      mem.put_bool("ObdListen", False)
      params.put("ListenTestReport", report)
      mem.remove("ListenTestRequest")
      ex["obd_parser"] = None
  except Exception:
    cloudlog.exception("smart_ecod: listening test failed")
    ex["listen"].active = False
    ex["mem"].put_bool("ObdListen", False)
    ex["mem"].remove("ListenTestRequest")


def make_gauge(params, mem):
  """This drive's charge level, from what the car answered at the start. A blank gauge (no number) if anything is wrong."""
  try:
    saved = cg.parse(params.get("BatteryGauge", encoding="utf8"))
    start = cg.parse(mem.get("PackStart", encoding="utf8"))
    g = cg.ChargeGauge(start, saved, None if saved.get("mi") else cg.history_from(trips.load_trips()))
    cloudlog.info(f"smart_ecod: battery {start}, last drive counted off by {g.drift}")
    return g
  except Exception:
    cloudlog.exception("smart_ecod: battery gauge failed to start")
    return cg.ChargeGauge({}, {})


def step_gauge(params, ex, now, dt, v, drive_kw, trip, outside_c=None):
  """Count the charge and the miles left, and notice the heater or A/C. Never allowed to stop the eco loop.
  Returns (percent, miles, 0 none / 1 heater / 2 A/C, how hard it's working 0-1); -1 = not known."""
  try:
    g = ex["gauge"]
    if g.soc is None:
      return -1.0, -1.0, 0, 0.0
    g.update(now, dt, v, drive_kw)
    trip.soc_start, trip.soc_end = g.start_soc, round(g.soc, 1)
    if now - ex["gauge_save"] > GAUGE_SAVE_S:
      ex["gauge_save"] = now
      params.put("BatteryGauge", g.to_json())
    return (g.soc, float(g.shown_mi if g.shown_mi is not None else -1.0), *g.step_climate(now, outside_c))
  except Exception:
    cloudlog.exception("smart_ecod: battery gauge failed")
    return -1.0, -1.0, 0, 0.0


def save_heard(ex, trip, res):
  """Tire pressures go to the service reminders, battery voltage to the trip log."""
  cloudlog.info(f"smart_ecod: heard {json.dumps(res)}")
  if res["psi"] is not None:
    if res["kind"] == "start" and trip.miles < 0.05:
      trip.detail.tires_start = res["psi"]
    elif res["kind"] in ("warm", "park"):
      trip.detail.tires_end = res["psi"]   # after driving: warmed up
    ex["tire_n"] += 1
    ex["mem"].put("CarTires", json.dumps({"id": f"{ex['drive_id']}-{ex['tire_n']}", **{k: res[k] for k in ("kind", "psi", "mi")}}))
  if res["volts"] is not None:
    if res["kind"] == "start" and trip.miles < 0.05:
      trip.v_start = res["volts"]
      trips.note_rested(res["volts"], time.time())
    elif res["kind"] == "park":
      trip.v_end = res["volts"]


def step_car_listen(ex, now, can_strs, trip, parked, standstill, long_active):
  """Tire pressures and the big battery's voltage, a few seconds at a time (car_listen.py). Never allowed to stop the eco loop."""
  try:
    mem, car_l = ex["mem"], ex["car"]
    if can_strs and (car_l.kind is not None or not car_l.start_done):
      if ex["car_parser"] is None:
        from opendbc.can.parser import CANParser
        ex["car_parser"] = CANParser(ECO_DBC, [(TIRE_MSG, 0), (HV_MSG, 0)], OBD_BUS)
      p = ex["car_parser"]
      heard = p.update_strings(can_strs)
      if TIRE_ADDR in heard:
        car_l.heard_tires([tire_psi(int(p.vl[TIRE_MSG][k])) for k in ("TireLF", "TireLR", "TireRF", "TireRR")])
      if HV_ADDR in heard:
        volts, amps = float(p.vl[HV_MSG]["HVBatteryVoltage"]), float(p.vl[HV_MSG]["HVBatteryCurrent"])
        car_l.heard_battery(volts, amps, standstill)
        ex["gauge"].heard(now, volts, amps)
    test = ex["listen"].active
    on, res = car_l.update(now, trip.miles, parked, standstill, long_active or test)
    if on != ex["car_on"]:
      ex["car_on"] = on
      if not test:                 # the Listening Test has the port now; it switches back when it's done
        mem.put_bool("ObdListen", on)
    odo = ex["trip_odo"]
    trip.odo_start, trip.odo_end = odo.first_mi, odo.now_mi
    if res is not None:
      save_heard(ex, trip, res)
  except Exception:
    cloudlog.exception("smart_ecod: car listen failed")
    if ex and ex.get("car_on"):
      ex["car_on"] = False
      ex["mem"].put_bool("ObdListen", False)


def step_trip_detail(ex, now, dt, sm, o, physics_kw, brake_bar, paddle, outside_c, climate, pitch, trip):
  """Everything the Trip Report needs (trip_detail.py). Only reads. If it ever fails, it stops for this drive and the
  rest of the eco loop carries on."""
  if ex["detail_off"]:
    return
  try:
    d, cs, cc = trip.detail, sm["carState"], sm["carControl"]
    g = ex["gauge"]
    d.update(dt, cs.vEgo, cs.aEgo, o.drive_kw, physics_kw, g.last_kw, bool(cc.latActive), bool(cc.longActive),
             bool(cs.steeringPressed), brake_bar, paddle, outside_c, ex["dark"],
             ex["wiper"] and now - ex["wiper_t"] <= WIPER_STALE_S, climate == cg.HEAT)
    d.tilt(pitch, cs.aEgo, cs.vEgo)
    if sm.updated["gpsLocation"]:
      f = sm["gpsLocation"]
      d.gps(now, f.latitude, f.longitude, f.altitude, f.accuracy, f.verticalAccuracy, f.speed, f.flags)
    if now - ex["model_t"] >= 0.5:
      ex["model_t"] = now
      m = messaging.recv_one_or_none(ex["model_sock"])
      if m is not None:
        md = m.modelV2
        if len(md.laneLines) >= 3 and len(md.laneLineProbs) >= 3 and len(md.laneLines[1].y) and len(md.laneLines[2].y):
          off = (md.laneLines[1].y[0] + md.laneLines[2].y[0]) / 2.0
          d.lane(off, md.laneLineProbs[1], md.laneLineProbs[2], bool(cc.latActive), cs.vEgo)
    # drift is only set when the car answered this start and nothing was charged since (not a restart mid-drive)
    if not ex["next_start_done"] and g.drift is not None and g.start_soc is not None and ex["trip_odo"].first_mi is not None:
      ex["next_start_done"] = True
      trips.note_next_start(g.start_soc, ex["trip_odo"].first_mi)
  except Exception:
    cloudlog.exception("smart_ecod: trip report recording failed; off for this drive")
    ex["detail_off"] = True


def step_clean_and_tune(params, ex, now, dt, reload_now, cs, cc, pitch, alt, wheel_kw, user_p, mass_kg):
  """Brake Clean's count and Auto-Tune's measuring. Only reads. Never allowed to stop the eco loop."""
  try:
    mem, tune = ex["mem"], ex["tune"]
    cmd_brake = float(cc.actuatorsOutput.brake) if cc.longActive else 0.0
    if ex["pads"].update(dt, cs.vEgo, user_p, cmd_brake, wheel_kw, mass_kg):
      ex["presses"] += 1
      mem.put("BrakePresses", json.dumps({"id": ex["drive_id"], "n": ex["presses"]}))

    if reload_now:
      tune.load(params.get("AutoTuneRun", encoding="utf8"), params.get("AutoTuneData", encoding="utf8"))
    if tune.active and now - ex["tune_t"] >= 1.0:
      ex["tune_t"] = now
      try:
        ex["limit"] = float(json.loads(mem.get("MapSpeedLimit", encoding="utf8") or "0"))
      except (ValueError, TypeError):
        ex["limit"] = 0.0
    shown_v = cs.vEgoCluster if cs.vEgoCluster > 0.1 else cs.vEgo
    if tune.update(now, dt, cs.vEgo, shown_v, cs.aEgo, pitch, alt, wheel_kw, bool(cs.brakePressed or cs.regenBraking or cmd_brake > 0),
                   mass_kg, ex["limit"]):
      params.put("AutoTuneData", json.dumps(tune.data))
    msg = tune.message(now, shown_v, ex["limit"])
    if msg != ex["tune_msg"]:
      ex["tune_msg"] = msg
      mem.put("AutoTuneMsg", msg)
  except Exception:
    cloudlog.exception("smart_ecod: brake clean / auto-tune failed")


def update_extras(params, ex, now, start_t, updated, vl, sm):
  """Outside temperature, odometer and automatic rain mode. Never allowed to stop the eco loop."""
  try:
    mem = ex["mem"]
    if TEMP_ADDR in updated:
      v = vl[TEMP_MSG]
      raw_c = mt.outside_temp_from_bytes(v["OutsideTempB3"], v["OutsideTempB4"], v["OutsideTempB6"], v["OutsideTempB7"])
      ex["temp"].update(time.time(), raw_c, time.time() - (now - start_t))
      if raw_c is not None and raw_c != ex["temp_shown"]:   # on screen as the car reads it, from the first reading on
        ex["temp_shown"] = raw_c
        mem.put("OutsideTempNow", f"{raw_c:.1f}")
    wall = time.time()
    if ex["temp"].c is not None and wall - ex["temp_save"] > TEMP_SAVE_S:
      ex["temp_save"] = wall
      params.put("OutsideTempLast", ex["temp"].to_json())
      mem.put("OutsideTempC", f"{ex['temp'].c:.1f}")

    if ODO_ADDR in updated:
      ex["trip_odo"].update(int(vl[ODO_MSG]["OdometerRaw"]))
      km = ex["odo"].update(int(vl[ODO_MSG]["OdometerRaw"]), now)
      if km is not None:   # at most every 30 s, and only when it has moved
        params.put("CarOdometer", json.dumps({"km": round(km, 2), "comma_km": round(params.get_float("FrogPilotKilometers"), 2)}))

    if WIPER_ADDR in updated:
      ex["wiper"], ex["wiper_t"] = int(vl[WIPER_MSG]["HeadlightsWanted"]) == 1, now
    if sm.updated["wideRoadCameraState"]:
      cs = sm["wideRoadCameraState"]
      scale = 6.0 if str(cs.sensor) == "ar0231" else 1.0
      ex["light"] = max(100.0 - scale * cs.exposureValPercent, 0.0)
    ex["frame"] += 1
    if ex["rain_on"] and ex["frame"] % RAIN_EVERY == 0:
      if ex["frame"] % (RAIN_EVERY * 5) == 0:
        ex["rain_mode"] = params.get_bool("RainMode")  # the button may have changed it
      bit_on = ex["wiper"] and now - ex["wiper_t"] <= WIPER_STALE_S
      change, auto_on = ex["rain"].update(RAIN_EVERY / RATE_HZ, bit_on, ex["light"], ex["rain_mode"])
      if change is not None:
        ex["rain_mode"] = change
        params.put_bool("RainMode", change)
      mem.put_bool("RainModeAuto", auto_on)
  except Exception:
    cloudlog.exception("smart_ecod: outside temperature / rain mode update failed")


def _loop(params, monitor, measured, torque, brake, hv_parser, can_sock, sm, pm, rk, trip, car_mass,
          profiles_raw, model_raw, bands, score, start_t, last_reload, hv_seen, last_checkpoint, last_t, extras):
  while True:
    sm.update(0)
    now = time.monotonic()

    # Live-reload settings (cheap: params read every few seconds)
    reload_now = now - last_reload > PARAMS_RELOAD_S
    if reload_now:
      last_reload = now
      p_raw, m_raw, b_now = params.get("SmartEcoProfiles"), params.get("SmartEcoModel"), read_bands(params)
      if p_raw != profiles_raw or m_raw != model_raw or b_now != bands:
        profiles_raw, model_raw, bands = p_raw, m_raw, b_now
        monitor.reconfigure(parse_config(profiles_raw, model_raw, bands), car_mass)
      brake["outside_c"] = extras["temp"].current(time.time())   # the car's outside temperature, for "Battery Cold" vs "Battery Full"
      extras["dark"] = extras["mem"].get_bool("IsDark")        # the comma's camera, same as Night Mode
      was_on = extras["rain_on"]
      extras["rain_on"] = params.get_bool("RainAutoWipers")
      if was_on and not extras["rain_on"]:
        extras["mem"].put_bool("RainModeAuto", False)

    # Optional measured power
    updated, can_strs = set(), []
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
    parked = sm["carState"].gearShifter == car.CarState.GearShifter.park and sm["carState"].standstill
    step_listen_test(params, extras, now, reload_now and can_sock is not None and not extras["car_on"], can_strs, parked)
    if can_sock is not None:
      step_car_listen(extras, now, can_strs, trip, parked, bool(sm["carState"].standstill), bool(sm["carControl"].longActive))
    update_extras(params, extras, now, start_t, updated, hv_parser.vl if hv_parser is not None else {}, sm)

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
    step_clean_and_tune(params, extras, now, dt, reload_now, cs, sm["carControl"], inp.pitch if pitch_valid else None,
                        float(llk.positionGeodetic.value[2]) if pos is not None and llk.gpsOK and len(llk.positionGeodetic.value) > 2 else None,
                        torque.kw(now) if torque is not None else None, brake["p"] if now - brake["t"] < STALE_S else 0.0, monitor.model.m)
    trip.eco_score = score.trip_score
    battery_pct, miles_left, climate, climate_level = step_gauge(params, extras, now, dt, inp.v_ego, o.drive_kw, trip, brake["outside_c"])
    step_trip_detail(extras, now, dt, sm, o, o.estimated_kw - monitor.model.aux_kw, brake["p"] if now - brake["t"] < STALE_S else 0.0,
                     brake["paddle"] and now - brake["paddle_t"] < STALE_S, brake["outside_c"], climate,
                     inp.pitch if pitch_valid else None, trip)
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
    s.regenLimited = brake["regen_limit"].kind(limited, brake["outside_c"], now - start_t, extras["gauge"].soc, extras["gauge"].temp_c)
    s.batteryPct, s.milesLeft = battery_pct, miles_left
    s.climateMode, s.climateLevel = climate, climate_level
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
