import math
import datetime
import cereal.messaging as messaging
import numpy as np

from openpilot.common.conversions import Conversions as CV
from openpilot.common.numpy_fast import clip
from openpilot.selfdrive.car.interfaces import ACCEL_MIN, ACCEL_MAX
from openpilot.selfdrive.controls.lib.desire_helper import LANE_CHANGE_SPEED_MIN
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import STOP_DISTANCE
from openpilot.selfdrive.controls.lib.longitudinal_planner import A_CRUISE_MIN, get_max_accel

from openpilot.selfdrive.frogpilot.functions.frogpilot_functions import CRUISING_SPEED, FrogPilotFunctions, eco_accel_scales

from openpilot.selfdrive.frogpilot.functions.conditional_experimental_mode import ConditionalExperimentalMode
from openpilot.selfdrive.frogpilot.functions.map_turn_speed_controller import MapTurnSpeedController
from openpilot.selfdrive.frogpilot.functions.speed_limit_controller import SpeedLimitController
from openpilot.selfdrive.frogpilot.functions import brake_clean
from openpilot.selfdrive.frogpilot.functions.smart_eco import EcoLongControl, parse_config, read_season_bands
from openpilot.selfdrive.frogpilot.functions.regen_curves import curve_min_accel
from openpilot.selfdrive.frogpilot.functions.early_stop import EarlyStop
from openpilot.selfdrive.frogpilot.functions.smooth_follow import SmoothFollow
from openpilot.selfdrive.frogpilot.functions.passing_boost import PassingBoost, PENDING
from openpilot.selfdrive.frogpilot.functions import passing_events
from openpilot.selfdrive.controls.lib.alertmanager import set_offroad_alert
import time
from cereal import log as cereal_log
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.car.gm.values import EV_CAR as GM_EV_CAR


TARGET_LAT_A = 1.9  # m/s^2

# Smart Eco fork: rain mode settings
RAIN_MAX_ACCEL = 0.9      # m/s^2 cap on acceleration while openpilot drives (about 0.09 g)
RAIN_CURVE_SPEED = 0.9    # curve target speeds x0.9
RAIN_CURVE_LAT_A = RAIN_CURVE_SPEED ** 2  # same 10% for vision curves (lat accel scales with speed squared)


class FrogPilotPlanner:
  def __init__(self, CP, params, params_memory):
    self.CP = CP
    self.params_memory = params_memory

    self.fpf = FrogPilotFunctions()

    self.cem = ConditionalExperimentalMode(self.params_memory)
    self.mtsc = MapTurnSpeedController()

    self.override_slc = False

    self.overridden_speed = 0
    self.mtsc_target = 0
    self.road_curvature = 0
    self.slc_target = 0
    self.stop_distance = 0
    self.v_cruise = 0
    self.vtsc_target = 0

    self.accel_limits = [A_CRUISE_MIN, get_max_accel(0)]

    # Smart Eco fork: Brake Clean by the car slows for lower speed limits ahead; Auto-Tune pauses the Power Ceiling
    self.limit_drop = brake_clean.LimitDrop()
    self.drop_grade = 0.0
    self.clean_by_car = False
    self.auto_tuning = False
    self.map_limits = (0.0, None)

    self.eco_long = None
    self.eco_state = "off"
    self.early_stop = EarlyStop()
    self.early_stop_on = False
    self.smooth_follow = SmoothFollow(DT_MDL)
    self.smooth_follow_on = False
    self.passing_boost = PassingBoost()
    self.passing_boost_on = False
    self.passing_boost_kw = 80.0
    self.boost_mps = None
    self.boost_cap = None
    self.alongside_shown = False
    self.pass_log = passing_events.PassingEventLog()
    self.pb_prev_state = 'idle'
    self.pb_recording = False

    # Smart Eco fork: rain mode (one tap on the driving screen; resets every time the comma starts)
    self.params = params
    self.rain_mode = False
    self.night_gap = False   # Smart Eco fork: Night Following Gap active (dark + switch on)
    self.rain_frame = 0

    self.update_frogpilot_params(params)

  def update(self, carState, controlsState, modelData, mpc, sm, v_cruise, v_ego):
    enabled = controlsState.enabled

    self.rain_frame += 1
    if self.rain_frame % 20 == 0:  # check the rain button about once a second
      self.rain_mode = self.params.get_bool("RainMode")
      self.clean_by_car = (self.params_memory.get("BrakeClean") or b"").startswith(b"car")
      self.auto_tuning = self.params_memory.get_bool("AutoTuneActive")
      self.read_map_limits()
      self.night_gap = self.night_follow_on and self.params_memory.get_bool("IsDark")

    # Use the stock deceleration profile to handle MTSC/VTSC more precisely
    v_cruise_changed = (self.mtsc_target or self.vtsc_target) < v_cruise

    # Configure the deceleration profile
    if v_cruise_changed and self.regen_curves:
      # Smart Eco fork: slow for curves on regen, not the friction brakes (see regen_curves.py)
      min_accel = curve_min_accel(v_ego, min(self.mtsc_target, self.vtsc_target), A_CRUISE_MIN)
    elif v_cruise_changed:
      min_accel = A_CRUISE_MIN
    elif self.deceleration_profile == 1:
      min_accel = self.fpf.get_min_accel_eco(v_ego)
    elif self.deceleration_profile == 2:
      min_accel = self.fpf.get_min_accel_sport(v_ego)
    elif mpc.mode == 'acc':
      min_accel = A_CRUISE_MIN
    else:
      min_accel = ACCEL_MIN

    # Configure the acceleration profile
    if self.acceleration_profile == 1:
      max_accel = self.fpf.get_max_accel_eco(v_ego, *self.eco_scales)
    elif self.acceleration_profile in (2, 3):
      max_accel = self.fpf.get_max_accel_sport(v_ego)
    elif mpc.mode == 'acc':
      max_accel = get_max_accel(v_ego)
    else:
      max_accel = ACCEL_MAX

    if self.limit_drop.target is not None and v_ego > self.limit_drop.target:
      min_accel = min(min_accel, brake_clean.A_SLOW)   # slowing for the lower limit: firm enough to use the pads

    if self.rain_mode:
      max_accel = min(max_accel, RAIN_MAX_ACCEL)  # gentler power on wet pavement
    self.accel_limits = [min_accel, max_accel]

    # Update Conditional Experimental Mode
    if self.conditional_experimental_mode and self.CP.openpilotLongitudinalControl or self.green_light_alert and carState.standstill:
      self.cem.update(carState, enabled, sm['frogpilotNavigation'], modelData, sm['radarState'], self.road_curvature, self.stop_distance, mpc.t_follow, v_ego)

    # Update the current lane widths
    check_lane_width = self.adjacent_lanes or self.blind_spot_path or self.lane_detection
    if check_lane_width and v_ego >= LANE_CHANGE_SPEED_MIN:
      self.lane_width_left = float(self.fpf.calculate_lane_width(modelData.laneLines[0], modelData.laneLines[1], modelData.roadEdges[0]))
      self.lane_width_right = float(self.fpf.calculate_lane_width(modelData.laneLines[3], modelData.laneLines[2], modelData.roadEdges[1]))
    else:
      self.lane_width_left = 0
      self.lane_width_right = 0

    # Update the current road curvature
    self.road_curvature = self.fpf.road_curvature(modelData, v_ego)

    # Update the desired stopping distance
    self.stop_distance = STOP_DISTANCE

    # Smart Eco fork: Passing Boost (see passing_boost.py). The driver's left signal behind an erratic lead is the go;
    # once the lane change is partly done the target becomes set speed + 25 mph with a power cap.
    lc_state = modelData.meta.laneChangeState
    lc_active = lc_state in (cereal_log.LaneChangeState.laneChangeStarting, cereal_log.LaneChangeState.laneChangeFinishing)
    lc_left = modelData.meta.laneChangeDirection == cereal_log.LaneChangeDirection.left
    pb_ok = (self.passing_boost_on and self.smooth_follow_on and enabled and self.CP.openpilotLongitudinalControl
             and mpc.mode == 'acc' and (not carState.gasPressed or (self.passing_boost.active and self.passing_boost.emergency)))
    self.boost_mps, self.boost_cap = self.passing_boost.update(DT_MDL, pb_ok, v_ego, self.smooth_follow.erratic,
                                                               bool(carState.leftBlinker), bool(carState.rightBlinker),
                                                               bool(carState.brakePressed), lc_active, lc_left, self.passing_boost_kw,
                                                               bool(carState.rightBlindspot))
    if self.boost_mps is not None:
      v_cruise = v_cruise + self.boost_mps
    alongside = self.passing_boost.active and self.passing_boost.emergency

    # Passing event record: what happened before the signal, and what happened once they sped up alongside
    pb_state = self.passing_boost.state
    if pb_state == PENDING and self.pb_prev_state != PENDING:
      lead = sm['radarState'].leadOne
      self.pass_log.signaled(int(round(lead.vLead / passing_events.MPH)) if lead.status else None,
                             int(round((v_cruise - (self.boost_mps or 0.0)) / passing_events.MPH)))
    self.pb_prev_state = pb_state
    if alongside and not self.pb_recording:
      self.pb_recording = True
      lat = lon = None
      try:
        llk = sm['liveLocationKalman']
        if llk.gpsOK and len(llk.positionGeodetic.value) >= 2:
          lat, lon = float(llk.positionGeodetic.value[0]), float(llk.positionGeodetic.value[1])
      except Exception:
        pass
      self.pass_log.start(time.time(), v_ego, lat, lon)
    if self.pb_recording:
      self.pass_log.sample(DT_MDL, v_ego, bool(carState.rightBlindspot), bool(carState.gasPressed))
      if not self.passing_boost.active:
        self.pb_recording = False
        note = self.pass_log.finish()
        if note:
          try:
            passing_events.save(self.params, note)
            set_offroad_alert(passing_events.ALERT, True, extra_text=note.replace("\n", "<br>"))
          except Exception:
            pass

    if alongside != self.alongside_shown:
      self.alongside_shown = alongside
      self.params_memory.put_bool("PassingAlongside", alongside)   # red + yellow banners on screen

    # Update the max allowed speed
    self.v_cruise = self.update_v_cruise(carState, controlsState, enabled, modelData, v_cruise, v_ego)

    # Brake Clean by the car: slow down for a lower speed limit ahead, on the brakes
    drop = self.update_limit_drop(sm, enabled, carState, v_ego)
    if drop is not None and self.boost_mps is None:   # never holds back a pass
      self.v_cruise = min(self.v_cruise, drop)

    # Smart Eco (opt-in): power ceiling + highway glide. Only when openpilot controls speed in
    # normal (non-experimental) mode. Only lowers max acceleration; braking is never limited.
    self.eco_state = "off"
    if self.boost_cap is not None:
      # passing: the power cap replaces the eco caps, and nothing below holds the car back
      self.accel_limits[1] = max(self.boost_cap, self.accel_limits[0])
    elif self.eco_long is not None and not self.auto_tuning and enabled and self.CP.openpilotLongitudinalControl and mpc.mode == 'acc':
      pitch = 0.0
      try:
        llk = sm['liveLocationKalman']
        if sm.valid['liveLocationKalman'] and llk.calibratedOrientationNED.valid and len(llk.calibratedOrientationNED.value) == 3:
          pitch = float(llk.calibratedOrientationNED.value[1])
      except Exception:
        pitch = 0.0
      lead = sm['radarState'].leadOne
      cap, v_target = self.eco_long.update(v_ego, v_cruise, self.v_cruise, pitch,
                                           bool(lead.status), float(lead.dRel), float(lead.vLead), bool(carState.gasPressed))
      if cap is not None:
        self.accel_limits[1] = max(min(self.accel_limits[1], cap), self.accel_limits[0])
      if v_target is not None and self.v_cruise >= v_cruise - 0.5:
        self.v_cruise = v_target
      self.eco_state = self.eco_long.state

    # Smart Eco fork: start an easy regen slowdown when the model senses a stop ahead, before the stopped car
    # itself is detected (see early_stop.py). Only lowers max acceleration; braking is never limited.
    v_model = modelData.velocity.x
    early_ok = self.boost_cap is None and self.early_stop_on and enabled and self.CP.openpilotLongitudinalControl and mpc.mode == 'acc' and len(v_model) == 33
    cap = self.early_stop.update(DT_MDL, early_ok, v_ego, float(v_model[23]) if len(v_model) == 33 else v_ego, bool(carState.gasPressed))
    if cap is not None:
      self.accel_limits[1] = max(min(self.accel_limits[1], cap), self.accel_limits[0])

    # Smart Eco fork: smooth follow behind an erratic lead (see smooth_follow.py). The long planner reads it next cycle.
    lead = sm['radarState'].leadOne
    sf_ok = (self.smooth_follow_on and enabled and self.CP.openpilotLongitudinalControl and mpc.mode == 'acc'
             and not carState.gasPressed and self.boost_cap is None)
    self.smooth_follow.update(sf_ok, v_ego, bool(lead.status), float(lead.dRel), float(lead.vLead), float(lead.aLeadK), mpc.t_follow)

  def read_map_limits(self):
    # Once a second, and only while it's needed
    if not (self.clean_by_car or self.limit_drop.target is not None):
      self.map_limits = (0.0, None)
      return
    try:
      here = float(self.params_memory.get("MapSpeedLimit") or 0)
    except ValueError:
      here = 0.0
    self.map_limits = (here, brake_clean.parse_next_limit(self.params_memory.get("NextMapSpeedLimit")))

  def update_limit_drop(self, sm, enabled, carState, v_ego):
    if not self.clean_by_car and self.limit_drop.target is None:
      return None
    here, ahead = self.map_limits
    dist = 1e9
    if ahead is not None:
      ahead_v = None
      try:
        llk = sm['liveLocationKalman']
        if llk.gpsOK and len(llk.positionGeodetic.value) >= 2:
          dist = brake_clean.distance_m(float(llk.positionGeodetic.value[0]), float(llk.positionGeodetic.value[1]), ahead[0], ahead[1])
          ahead_v = ahead[2]
      except Exception:
        pass
    else:
      ahead_v = None
    # how steep the road is (+ uphill), smoothed: downhill toward a lower limit starts the slowdown right away
    try:
      llk = sm['liveLocationKalman']
      if sm.valid['liveLocationKalman'] and llk.calibratedOrientationNED.valid and len(llk.calibratedOrientationNED.value) == 3:
        self.drop_grade += (math.tan(float(llk.calibratedOrientationNED.value[1])) - self.drop_grade) * 0.05
    except Exception:
      pass
    return self.limit_drop.update(DT_MDL, self.clean_by_car, enabled and self.CP.openpilotLongitudinalControl, bool(carState.gasPressed),
                                  v_ego, here, ahead_v, dist, self.drop_grade)

  def update_v_cruise(self, carState, controlsState, enabled, modelData, v_cruise, v_ego):
    # Offsets to adjust the max speed to match the cluster
    v_ego_cluster = max(carState.vEgoCluster, v_ego)
    v_ego_diff = v_ego_cluster - v_ego

    v_cruise_cluster = max(controlsState.vCruiseCluster, controlsState.vCruise) * CV.KPH_TO_MS
    v_cruise_diff = v_cruise_cluster - v_cruise

    # Pfeiferj's Map Turn Speed Controller
    if self.map_turn_speed_controller and v_ego > CRUISING_SPEED and enabled:
      mtsc_active = self.mtsc_target < v_cruise
      self.mtsc_target = np.clip(self.mtsc.target_speed(v_ego, carState.aEgo), CRUISING_SPEED, v_cruise)

      # MTSC failsafes
      if self.mtsc_curvature_check and self.road_curvature < 1.0 and not mtsc_active:
        self.mtsc_target = v_cruise
      if v_ego - self.mtsc_limit >= self.mtsc_target:
        self.mtsc_target = v_cruise
      elif self.rain_mode and self.mtsc_target < v_cruise:
        self.mtsc_target = max(self.mtsc_target * RAIN_CURVE_SPEED, CRUISING_SPEED)
    else:
      self.mtsc_target = v_cruise

    # Pfeiferj's Speed Limit Controller
    if self.speed_limit_controller:
      SpeedLimitController.update_speed_limits()
      unconfirmed_slc_target = SpeedLimitController.desired_speed_limit

      # Check if the new speed limit has been confirmed by the user
      if self.speed_limit_confirmation:
        if self.params_memory.get_bool("SLCConfirmed") or self.slc_target == 0:
          self.slc_target = unconfirmed_slc_target
          self.params_memory.put_bool("SLCConfirmed", False)
      else:
        self.slc_target = unconfirmed_slc_target

      # Override SLC upon gas pedal press and reset upon brake/cancel button
      self.override_slc &= self.overridden_speed > self.slc_target
      self.override_slc |= carState.gasPressed and v_ego > self.slc_target > CRUISING_SPEED
      self.override_slc &= enabled and not carState.standstill

      # Use the override speed if SLC is being overridden
      if self.override_slc:
        if self.speed_limit_controller_override == 1:
          # Set the speed limit to the manual set speed
          if carState.gasPressed:
            self.overridden_speed = v_ego + v_ego_diff
          self.overridden_speed = np.clip(self.overridden_speed, self.slc_target, v_cruise + v_cruise_diff)
        elif self.speed_limit_controller_override == 2:
          # Set the speed limit to the max set speed
          self.overridden_speed = v_cruise + v_cruise_diff
      else:
        self.overridden_speed = 0
    else:
      self.slc_target = v_cruise

    # Pfeiferj's Vision Turn Controller
    if self.vision_turn_controller and v_ego > CRUISING_SPEED and enabled:
      # Set the curve sensitivity
      orientation_rate = np.array(np.abs(modelData.orientationRate.z)) * self.curve_sensitivity
      velocity = np.array(modelData.velocity.x)

      # Get the maximum lat accel from the model
      max_pred_lat_acc = np.amax(orientation_rate * velocity)

      # Get the maximum curve based on the current velocity
      max_curve = max_pred_lat_acc / (v_ego**2)

      # Set the target lateral acceleration
      adjusted_target_lat_a = TARGET_LAT_A * self.turn_aggressiveness
      if self.rain_mode:
        adjusted_target_lat_a *= RAIN_CURVE_LAT_A  # rain: curves about 10% slower

      # Get the target velocity for the maximum curve
      self.vtsc_target = (adjusted_target_lat_a / max_curve)**0.5
      self.vtsc_target = np.clip(self.vtsc_target, CRUISING_SPEED, v_cruise)
    else:
      self.vtsc_target = v_cruise

    targets = [self.mtsc_target, max(self.overridden_speed, self.slc_target) - v_ego_diff, self.vtsc_target]
    filtered_targets = [target for target in targets if target > CRUISING_SPEED]

    return min(filtered_targets + [v_cruise]) if filtered_targets else v_cruise

  def publish(self, sm, pm, mpc):
    frogpilot_plan_send = messaging.new_message('frogpilotPlan')
    frogpilot_plan_send.valid = sm.all_checks(service_list=['carState', 'controlsState'])
    frogpilotPlan = frogpilot_plan_send.frogpilotPlan

    frogpilotPlan.adjustedCruise = float(min(self.mtsc_target, self.vtsc_target) * (CV.MS_TO_KPH if self.is_metric else CV.MS_TO_MPH))
    frogpilotPlan.conditionalExperimental = self.cem.experimental_mode

    frogpilotPlan.desiredFollowDistance = mpc.safe_obstacle_distance - mpc.stopped_equivalence_factor
    frogpilotPlan.safeObstacleDistance = mpc.safe_obstacle_distance
    frogpilotPlan.safeObstacleDistanceStock = mpc.safe_obstacle_distance_stock
    frogpilotPlan.stoppedEquivalenceFactor = mpc.stopped_equivalence_factor

    frogpilotPlan.laneWidthLeft = self.lane_width_left
    frogpilotPlan.laneWidthRight = self.lane_width_right

    frogpilotPlan.redLight = self.cem.red_light_detected

    frogpilotPlan.slcOverridden = bool(self.override_slc)
    frogpilotPlan.slcOverriddenSpeed = float(self.overridden_speed)
    frogpilotPlan.slcSpeedLimit = float(self.slc_target)
    frogpilotPlan.slcSpeedLimitOffset = SpeedLimitController.offset
    frogpilotPlan.unconfirmedSlcSpeedLimit = SpeedLimitController.desired_speed_limit

    frogpilotPlan.vtscControllingCurve = bool(self.mtsc_target > self.vtsc_target)

    pm.send('frogpilotPlan', frogpilot_plan_send)

  def update_frogpilot_params(self, params):
    self.is_metric = params.get_bool("IsMetric")

    self.conditional_experimental_mode = params.get_bool("ConditionalExperimental")
    if self.conditional_experimental_mode:
      self.cem.update_frogpilot_params(self.is_metric, params)
      params.put_bool("ExperimentalMode", True)

    self.green_light_alert = params.get_bool("GreenLightAlert")
    if self.green_light_alert and not self.conditional_experimental_mode:
      self.cem.update_frogpilot_params(self.is_metric, params)

    self.custom_personalities = params.get_bool("CustomPersonalities")
    self.aggressive_follow = params.get_float("AggressiveFollow")
    self.standard_follow = params.get_float("StandardFollow")
    self.relaxed_follow = params.get_float("RelaxedFollow")
    self.night_follow_on = params.get_bool("NightFollowGap")
    self.night_gap_s = params.get_float("NightGapSeconds")
    self.rain_follow = min(max(params.get_float("RainFollow") or 4.0, 3.0), 4.5)
    self.aggressive_jerk = params.get_float("AggressiveJerk")
    self.standard_jerk = params.get_float("StandardJerk")
    self.relaxed_jerk = params.get_float("RelaxedJerk")

    custom_ui = params.get_bool("CustomUI")
    self.adjacent_lanes = custom_ui and params.get_bool("AdjacentPath")
    self.blind_spot_path = custom_ui and params.get_bool("BlindSpotPath")

    nudgeless_lane_change = params.get_bool("NudgelessLaneChange")
    self.lane_detection = nudgeless_lane_change and params.get_bool("LaneDetection")

    longitudinal_tune = params.get_bool("LongitudinalTune")
    self.acceleration_profile = params.get_int("AccelerationProfile") if longitudinal_tune else 0
    self.eco_scales = eco_accel_scales(params.get_int("EcoTime30"), params.get_int("EcoTime60"))
    self.deceleration_profile = params.get_int("DecelerationProfile") if longitudinal_tune else 0
    self.aggressive_acceleration = longitudinal_tune and params.get_bool("AggressiveAcceleration")
    self.increased_stopping_distance = params.get_int("StoppingDistance") * (1 if self.is_metric else CV.FOOT_TO_METER) if longitudinal_tune else 0
    self.smoother_braking = longitudinal_tune and params.get_bool("SmoothBraking")

    # Smart Eco speed control (both off by default)
    eco_on = params.get_bool("SmartEcoCruise")
    eco_limiter = eco_on and params.get_bool("SmartEcoLimiter")
    eco_glide = eco_on and params.get_bool("SmartEcoGlide")
    if eco_limiter or eco_glide:
      bands = read_season_bands(params.get_float, datetime.date.today().month)  # summer or winter set, by date
      cfg = parse_config(params.get("SmartEcoProfiles"), params.get("SmartEcoModel"), bands)
      glide_band = params.get_float("SmartEcoGlideBand") or 3.0
      sag_band = params.get_float("SmartEcoSagBand") or 3.0
      if self.eco_long is None:
        self.eco_long = EcoLongControl(cfg, self.CP.mass, eco_limiter, eco_glide, glide_band, sag_band)
      else:
        self.eco_long.reconfigure(cfg, self.CP.mass, eco_limiter, eco_glide, glide_band, sag_band)
    else:
      self.eco_long = None

    self.regen_curves = self.CP.carName == "gm" and self.CP.carFingerprint in GM_EV_CAR and params.get_bool("SmartEcoRegenCurves")
    self.early_stop_on = self.CP.carName == "gm" and self.CP.carFingerprint in GM_EV_CAR and params.get_bool("EarlyStopEase")
    self.smooth_follow_on = params.get_bool("SmartEcoSmoothFollow")
    self.passing_boost_on = params.get_bool("SmartEcoPassingBoost")
    self.passing_boost_kw = min(max(params.get_float("SmartEcoPassingBoostKw"), 30.0), 150.0)
    self.map_turn_speed_controller = params.get_bool("MTSCEnabled")
    if self.map_turn_speed_controller:
      self.mtsc_curvature_check = params.get_bool("MTSCCurvatureCheck")
      self.mtsc_limit = params.get_float("MTSCLimit") * (CV.KPH_TO_MS if self.is_metric else CV.MPH_TO_MS)
      self.params_memory.put_float("MapTargetLatA", 2 * (params.get_int("MTSCAggressiveness") / 100))

    self.speed_limit_controller = params.get_bool("SpeedLimitController")
    if self.speed_limit_controller:
      self.speed_limit_confirmation = params.get_bool("SLCConfirmation")
      self.speed_limit_controller_override = params.get_int("SLCOverride")

    self.vision_turn_controller = params.get_bool("VisionTurnControl")
    if self.vision_turn_controller:
      self.curve_sensitivity = params.get_int("CurveSensitivity") / 100
      self.turn_aggressiveness = params.get_int("TurnAggressiveness") / 100
