#!/usr/bin/env python3
import os
import math
import time
import threading
from types import SimpleNamespace
from typing import SupportsFloat

import cereal.messaging as messaging
import openpilot.selfdrive.sentry as sentry

from cereal import car, log, custom
from cereal.visionipc import VisionIpcClient, VisionStreamType

from panda import ALTERNATIVE_EXPERIENCE

from openpilot.common.conversions import Conversions as CV
from openpilot.common.numpy_fast import clip
from openpilot.common.params import Params
from openpilot.common.realtime import config_realtime_process, Priority, Ratekeeper, DT_CTRL
from openpilot.selfdrive.frogpilot.functions.turn_signal_reminder import TurnSignalReminder
from openpilot.selfdrive.frogpilot.functions.high_beam_reminder import HighBeamReminder, lead_close
from openpilot.selfdrive.frogpilot.functions.seatbelt_watch import SeatbeltWatch
from openpilot.common.swaglog import cloudlog

from openpilot.selfdrive.boardd.boardd import can_list_to_can_capnp
from openpilot.selfdrive.car.car_helpers import get_car, get_startup_event, get_one_can
from openpilot.selfdrive.car.interfaces import CarInterfaceBase
from openpilot.selfdrive.controls.lib.alertmanager import AlertManager, set_offroad_alert
from openpilot.selfdrive.controls.lib.drive_helpers import VCruiseHelper, clip_curvature
from openpilot.selfdrive.controls.lib.events import Events, ET
from openpilot.selfdrive.controls.lib.latcontrol import LatControl, MIN_LATERAL_CONTROL_SPEED
from openpilot.selfdrive.controls.lib.latcontrol_pid import LatControlPID
from openpilot.selfdrive.controls.lib.latcontrol_angle import LatControlAngle, STEER_ANGLE_SATURATION_THRESHOLD
from openpilot.selfdrive.controls.lib.latcontrol_torque import LatControlTorque
from openpilot.selfdrive.controls.lib.longcontrol import LongControl
from openpilot.selfdrive.controls.lib.vehicle_model import VehicleModel

from openpilot.system.hardware import HARDWARE
from openpilot.system.version import get_short_branch

from openpilot.selfdrive.frogpilot.functions.frogpilot_functions import CRUISING_SPEED

from openpilot.selfdrive.frogpilot.functions.speed_limit_controller import SpeedLimitController
from openpilot.selfdrive.frogpilot.functions.green_light import GreenLightGate
from openpilot.selfdrive.frogpilot.functions.follow_warning import FollowWarning
from openpilot.selfdrive.frogpilot.functions.lane_offset import LaneOffset
from openpilot.selfdrive.frogpilot.functions.lane_hold import LaneHold, ARMING, DEFAULT_ARM_S, DEFAULT_HOLD_S, EASE_FRACTION, SLOW_ACCEL, road_curvature
from openpilot.selfdrive.frogpilot.functions.lane_widen import GAP_MAX_S, MAX_HOLD_S, LaneWiden, ahead_index
from openpilot.selfdrive.frogpilot.functions.curve_guard import CurveGuard
from openpilot.selfdrive.frogpilot.functions.blindspot_guard import BlindSpotGuard
from openpilot.selfdrive.frogpilot.functions.night_steer import MAX_ENTRY, MAX_FRICTION, MIN_ENTRY, NightSteer, is_straight, night_value
from openpilot.selfdrive.modeld.constants import ModelConstants

LANE_CHANGE_JERK = 0.6  # m/s^3: Smart Eco fork, how quickly a lane change may build sideways force (gentle, not a dart)

SOFT_DISABLE_TIME = 3  # seconds
LDW_MIN_SPEED = 31 * CV.MPH_TO_MS
LANE_DEPARTURE_THRESHOLD = 0.1
CAMERA_OFFSET = 0.04

REPLAY = "REPLAY" in os.environ
SIMULATION = "SIMULATION" in os.environ
TESTING_CLOSET = "TESTING_CLOSET" in os.environ
IGNORE_PROCESSES = {"loggerd", "encoderd", "statsd"}

ThermalStatus = log.DeviceState.ThermalStatus
State = log.ControlsState.OpenpilotState
PandaType = log.PandaState.PandaType
Desire = log.Desire
LaneChangeState = log.LaneChangeState
LaneChangeDirection = log.LaneChangeDirection
EventName = car.CarEvent.EventName
ButtonType = car.CarState.ButtonEvent.Type
SafetyModel = car.CarParams.SafetyModel
GearShifter = car.CarState.GearShifter

IGNORED_SAFETY_MODES = (SafetyModel.silent, SafetyModel.noOutput)
CSID_MAP = {"1": EventName.roadCameraError, "2": EventName.wideRoadCameraError, "0": EventName.driverCameraError}
ACTUATOR_FIELDS = tuple(car.CarControl.Actuators.schema.fields.keys())
ACTIVE_STATES = (State.enabled, State.softDisabling, State.overriding)
ENABLED_STATES = (State.preEnabled, *ACTIVE_STATES)


class CarD:
  CI: CarInterfaceBase
  CS: car.CarState

  def __init__(self, CI=None):
    self.can_sock = messaging.sub_sock('can', timeout=20)
    self.sm = messaging.SubMaster(['pandaStates'])
    self.pm = messaging.PubMaster(['sendcan', 'carState', 'carParams'])

    self.can_rcv_timeout_counter = 0      # conseuctive timeout count
    self.can_rcv_cum_timeout_counter = 0  # cumulative timeout count

    self.params = Params()

    if CI is None:
      # wait for one pandaState and one CAN packet
      print("Waiting for CAN messages...")
      get_one_can(self.can_sock)

      num_pandas = len(messaging.recv_one_retry(self.sm.sock['pandaStates']).pandaStates)
      experimental_long_allowed = self.params.get_bool("ExperimentalLongitudinalEnabled")
      self.CI, self.CP = get_car(self.can_sock, self.pm.sock['sendcan'], experimental_long_allowed, num_pandas)
    else:
      self.CI, self.CP = CI, CI.CP

  def initialize(self):
    """Initialize CarInterface, once controls are ready"""
    self.CI.init(self.CP, self.can_sock, self.pm.sock['sendcan'])

  def state_update(self, CC: car.CarControl, frogpilot_variables):
    """carState update loop, driven by can"""

    # TODO: This should not depend on carControl

    # Update carState from CAN
    can_strs = messaging.drain_sock_raw(self.can_sock, wait_for_one=True)
    self.CS = self.CI.update(CC, can_strs, frogpilot_variables)

    self.sm.update(0)

    can_rcv_valid = len(can_strs) > 0

    # Check for CAN timeout
    if not can_rcv_valid:
      self.can_rcv_timeout_counter += 1
      self.can_rcv_cum_timeout_counter += 1
    else:
      self.can_rcv_timeout_counter = 0

    self.can_rcv_timeout = self.can_rcv_timeout_counter >= 5

    if can_rcv_valid and REPLAY:
      self.can_log_mono_time = messaging.log_from_bytes(can_strs[0]).logMonoTime

    return self.CS

  def state_publish(self, car_events):
    """carState and carParams publish loop"""

    # TODO: carState should be independent of the event loop

    # carState
    cs_send = messaging.new_message('carState')
    cs_send.valid = self.CS.canValid
    cs_send.carState = self.CS
    cs_send.carState.events = car_events
    self.pm.send('carState', cs_send)

    # carParams - logged every 50 seconds (> 1 per segment)
    if (self.sm.frame % int(50. / DT_CTRL) == 0):
      cp_send = messaging.new_message('carParams')
      cp_send.valid = True
      cp_send.carParams = self.CP
      self.pm.send('carParams', cp_send)

  def controls_update(self, CC: car.CarControl, frogpilot_variables):
    """control update loop, driven by carControl"""

    # send car controls over can
    now_nanos = self.can_log_mono_time if REPLAY else int(time.monotonic() * 1e9)
    actuators_output, can_sends = self.CI.apply(CC, now_nanos, frogpilot_variables)
    self.pm.send('sendcan', can_list_to_can_capnp(can_sends, msgtype='sendcan', valid=self.CS.canValid))

    return actuators_output




class Controls:
  def __init__(self, CI=None):
    self.card = CarD(CI)

    self.CP = self.card.CP
    self.CI = self.card.CI

    config_realtime_process(4, Priority.CTRL_HIGH)

    # Ensure the current branch is cached, otherwise the first iteration of controlsd lags
    self.branch = get_short_branch()

    # Setup sockets
    self.pm = messaging.PubMaster(['controlsState', 'carControl', 'onroadEvents', 'frogpilotCarControl'])

    self.sensor_packets = ["accelerometer", "gyroscope"]
    self.camera_packets = ["roadCameraState", "driverCameraState", "wideRoadCameraState"]

    self.log_sock = messaging.sub_sock('androidLog')

    # FrogPilot variables
    self.params = Params()
    self.params_memory = Params("/dev/shm/params")
    self.params_storage = Params("/persist/comma/params")

    self.frogpilot_variables = SimpleNamespace()

    self.drive_added = False
    self.driving_gear = False
    self.fcw_random_event_triggered = False
    self.holiday_theme_alerted = False
    self.previously_enabled = False
    self.openpilot_crashed = False
    self.previously_enabled = False
    self.random_event_triggered = False
    self.stopped_for_light_previously = False
    self.green_light_gate = GreenLightGate()
    self.lead_departed_shown = False
    # Smart Eco fork: Brake Clean Mode (all slowing on the friction brakes while openpilot drives) - 30 min max
    self.frogpilot_variables.brake_clean = False
    self.brake_clean_frame = 0

    # Smart Eco fork: lane position (on-screen arrows). Read once a second.
    self.lane_offset = LaneOffset()
    self.lane_offset_on = False
    self.lane_offset_in = 0
    self.lane_offset_dk = 0.0
    self.lane_offset_model_frame = -1
    self.lane_offset_frame = 0
    self.lane_hold = LaneHold()   # Smart Eco fork: Lane Hold (lane_hold.py)
    self.lane_hold_on = False
    self.center_pull = 0.0   # 1/m, how hard the model is steering back toward the lane center (Move Over)
    self.lane_hold_arm_s = DEFAULT_ARM_S
    self.lane_hold_s = DEFAULT_HOLD_S
    self.lane_widen = LaneWiden()   # Smart Eco fork: Turn Lane Hold (lane_widen.py)
    self.lane_widen_on = False
    self.curve_guard = CurveGuard()
    self.curve_guard_on = False
    self.curve_guard_dk = 0.0
    self.bsm_guard = BlindSpotGuard()
    self.bsm_guard_dk = 0.0
    self.prev_lc_state = LaneChangeState.off
    self.prev_lc_dir = LaneChangeDirection.none
    self.lc_abort_alert_frames = 0
    self.windshield_fogged = False
    self.ts_reminder = TurnSignalReminder()
    self.ts_reminder_on = True
    self.ts_shown = False
    self.hb_reminder = HighBeamReminder()
    self.seatbelt_watch = SeatbeltWatch()
    self.seatbelt_shown = ""
    self.hb_reminder_on = True
    self.seatbelt_watch_on = False
    self.hb_shown = None
    self.hb_dark = False
    self.night_steer = NightSteer()   # Smart Eco fork: day/night steering numbers, changed over only on a straight
    self.night_entry_set = False
    self.hb_dark_frame = 0

    self.drive_distance = 0
    self.drive_time = 0
    self.max_acceleration = 0
    self.previous_lead_distance = 0
    self.follow_warning = FollowWarning()
    self.battery_banner_checked = False
    self.previous_speed_limit = SpeedLimitController.desired_speed_limit
    self.random_event_timer = 0

    ignore = self.sensor_packets + ['testJoystick']
    if SIMULATION:
      ignore += ['driverCameraState', 'managerState']
    self.sm = messaging.SubMaster(['deviceState', 'pandaStates', 'peripheralState', 'modelV2', 'liveCalibration',
                                   'driverMonitoringState', 'longitudinalPlan', 'liveLocationKalman',
                                   'managerState', 'liveParameters', 'radarState', 'liveTorqueParameters',
                                   'testJoystick', 'frogpilotPlan'] + self.camera_packets + self.sensor_packets,
                                  ignore_alive=ignore, ignore_avg_freq=ignore+['radarState', 'testJoystick'], ignore_valid=['testJoystick', ],
                                  frequency=int(1/DT_CTRL))

    self.joystick_mode = self.params.get_bool("JoystickDebugMode")

    # set alternative experiences from parameters
    self.disengage_on_accelerator = self.params.get_bool("DisengageOnAccelerator")
    self.CP.alternativeExperience = 0
    if not self.disengage_on_accelerator:
      self.CP.alternativeExperience |= ALTERNATIVE_EXPERIENCE.DISABLE_DISENGAGE_ON_GAS

    # Set "Always On Lateral" conditions
    self.always_on_lateral = self.params.get_bool("AlwaysOnLateral")
    self.launch_hold = False
    self.launch_hold_speed = self.params.get_int("SmartEcoLaunchSteerMph") * CV.MPH_TO_MS
    self.always_on_lateral_main = self.params.get_bool("AlwaysOnLateralMain")
    if self.always_on_lateral:
      self.CP.alternativeExperience |= ALTERNATIVE_EXPERIENCE.ALWAYS_ON_LATERAL
      if self.disengage_on_accelerator:
        self.disengage_on_accelerator = False
        self.params.put_bool("DisengageOnAccelerator", False)

    self.CP.alternativeExperience |= ALTERNATIVE_EXPERIENCE.RAISE_LONGITUDINAL_LIMITS_TO_ISO_MAX

    # read params
    self.is_metric = self.params.get_bool("IsMetric")
    self.is_ldw_enabled = self.params.get_bool("IsLdwEnabled")
    openpilot_enabled_toggle = self.params.get_bool("OpenpilotEnabledToggle")

    self.update_frogpilot_params()

    # detect sound card presence and ensure successful init
    sounds_available = HARDWARE.get_sound_card_online()

    car_recognized = self.CP.carName != 'mock'

    controller_available = self.CI.CC is not None and openpilot_enabled_toggle and not self.CP.dashcamOnly
    self.CP.passive = not car_recognized or not controller_available or self.CP.dashcamOnly
    if self.CP.passive:
      safety_config = car.CarParams.SafetyConfig.new_message()
      safety_config.safetyModel = car.CarParams.SafetyModel.noOutput
      self.CP.safetyConfigs = [safety_config]

    # Write previous route's CarParams
    prev_cp = self.params.get("CarParamsPersistent")
    if prev_cp is not None:
      self.params.put("CarParamsPrevRoute", prev_cp)

    # Write CarParams for radard
    cp_bytes = self.CP.to_bytes()
    self.params.put("CarParams", cp_bytes)
    self.params.put_nonblocking("CarParamsCache", cp_bytes)
    self.params.put_nonblocking("CarParamsPersistent", cp_bytes)

    # cleanup old params
    if not self.CP.experimentalLongitudinalAvailable:
      self.params.remove("ExperimentalLongitudinalEnabled")
    if not self.CP.openpilotLongitudinalControl:
      self.params.remove("ExperimentalMode")

    self.CC = car.CarControl.new_message()
    self.CS_prev = car.CarState.new_message()
    self.FPCC = custom.FrogPilotCarControl.new_message()
    self.AM = AlertManager()
    self.events = Events()

    self.LoC = LongControl(self.CP)
    self.VM = VehicleModel(self.CP)

    self.LaC: LatControl
    if self.CP.steerControlType == car.CarParams.SteerControlType.angle:
      self.LaC = LatControlAngle(self.CP, self.CI)
    elif self.CP.lateralTuning.which() == 'pid':
      self.LaC = LatControlPID(self.CP, self.CI)
    elif self.CP.lateralTuning.which() == 'torque':
      self.LaC = LatControlTorque(self.CP, self.CI)
      self.LaC.set_friction_floor(self.steering_friction)
    self.day_curve_entry = getattr(self.LaC, "friction_look_ahead_v", [0.0, 0.0])[1]

    self.initialized = False
    self.state = State.disabled
    self.enabled = False
    self.active = False
    self.soft_disable_timer = 0
    self.mismatch_counter = 0
    self.cruise_mismatch_counter = 0
    self.last_blinker_frame = 0
    self.last_steering_pressed_frame = 0
    self.distance_traveled = 0
    self.last_functional_fan_frame = 0
    self.events_prev = []
    self.current_alert_types = [ET.PERMANENT]
    self.logged_comm_issue = None
    self.not_running_prev = None
    self.last_actuators = car.CarControl.Actuators.new_message()
    self.steer_limited = False
    self.desired_curvature = 0.0
    self.experimental_mode = False
    self.v_cruise_helper = VCruiseHelper(self.CP)
    self.recalibrating_seen = False

    self.can_log_mono_time = 0

    self.startup_event = get_startup_event(car_recognized, controller_available, len(self.CP.carFw) > 0)

    if not sounds_available:
      self.events.add(EventName.soundsUnavailable, static=True)
    if not car_recognized:
      self.events.add(EventName.carUnrecognized, static=True)
      if len(self.CP.carFw) > 0:
        set_offroad_alert("Offroad_CarUnrecognized", True)
      else:
        set_offroad_alert("Offroad_NoFirmware", True)
    elif self.CP.passive:
      self.events.add(EventName.dashcamMode, static=True)

    # controlsd is driven by can recv, expected at 100Hz
    self.rk = Ratekeeper(100, print_delay_threshold=None)

  def set_initial_state(self):
    if REPLAY:
      controls_state = Params().get("ReplayControlsState")
      if controls_state is not None:
        with log.ControlsState.from_bytes(controls_state) as controls_state:
          self.v_cruise_helper.v_cruise_kph = controls_state.vCruise

      if any(ps.controlsAllowed for ps in self.sm['pandaStates']):
        self.state = State.enabled

  def update_events(self, CS):
    """Compute onroadEvents from carState"""

    self.events.clear()

    frogpilot_plan = self.sm['frogpilotPlan']

    # Show crash log event if openpilot crashed
    if os.path.isfile(os.path.join(sentry.CRASHES_DIR, 'error.txt')):
      self.events.add(EventName.openpilotCrashed)
      if self.random_events and not self.openpilot_crashed:
        self.events.add(EventName.openpilotCrashedRandomEvents)
        self.openpilot_crashed = True
      return

    # Show holiday related event to indicate which holiday is active
    if self.sm.frame >= 1000 and self.holiday_themes and self.params_memory.get_int("CurrentHolidayTheme") != 0 and not self.holiday_theme_alerted:
      self.events.add(EventName.holidayActive)
      self.holiday_theme_alerted = True

    # Add joystick event, static on cars, dynamic on nonCars
    if self.joystick_mode:
      self.events.add(EventName.joystickDebug)
      self.startup_event = None

    # Add startup event
    if self.startup_event is not None:
      self.events.add(self.startup_event)
      self.startup_event = None

    # Don't add any more events if not initialized
    if not self.initialized:
      self.events.add(EventName.controlsInitializing)
      return

    # no more events while in dashcam mode
    if self.CP.passive:
      return

    # show alert to indicate whether NNFF is loaded
    if self.sm.frame == 550 and self.CP.lateralTuning.which() == 'torque' and self.CI.has_lateral_torque_nn:
      self.events.add(EventName.torqueNNLoad)

    # Block resume if cruise never previously enabled
    resume_pressed = any(be.type in (ButtonType.accelCruise, ButtonType.resumeCruise) for be in CS.buttonEvents)
    if not self.CP.pcmCruise and not self.v_cruise_helper.v_cruise_initialized and resume_pressed:
      self.events.add(EventName.resumeBlocked)

    # Disable on rising edge of accelerator or brake. Also disable on brake when speed > 0
    if (CS.gasPressed and not self.CS_prev.gasPressed and self.disengage_on_accelerator) or \
      (CS.brakePressed and (not self.CS_prev.brakePressed or not CS.standstill)) or \
      (CS.regenBraking and (not self.CS_prev.regenBraking or not CS.standstill)):
      self.events.add(EventName.pedalPressed)

    if CS.brakePressed and CS.standstill:
      self.events.add(EventName.preEnableStandstill)

    if CS.gasPressed:
      self.events.add(EventName.gasPressedOverride)

    if not self.CP.notCar:
      self.events.add_from_msg(self.sm['driverMonitoringState'].events)

    # Add car events, ignore if CAN isn't valid
    if CS.canValid:
      self.events.add_from_msg(CS.events)

    # Create events for temperature, disk space, and memory
    if self.sm['deviceState'].thermalStatus >= ThermalStatus.red:
      self.events.add(EventName.overheat)
    if self.sm['deviceState'].freeSpacePercent < 7 and not SIMULATION:
      # under 7% of space free no enable allowed
      self.events.add(EventName.outOfSpace)
    if self.sm['deviceState'].memoryUsagePercent > 90 and not SIMULATION:
      self.events.add(EventName.lowMemory)

    # TODO: enable this once loggerd CPU usage is more reasonable
    #cpus = list(self.sm['deviceState'].cpuUsagePercent)
    #if max(cpus, default=0) > 95 and not SIMULATION:
    #  self.events.add(EventName.highCpuUsage)

    # Alert if fan isn't spinning for 5 seconds
    if self.sm['peripheralState'].pandaType != log.PandaState.PandaType.unknown:
      if self.sm['peripheralState'].fanSpeedRpm < 500 and self.sm['deviceState'].fanSpeedPercentDesired > 50:
        # allow enough time for the fan controller in the panda to recover from stalls
        if (self.sm.frame - self.last_functional_fan_frame) * DT_CTRL > 15.0:
          self.events.add(EventName.fanMalfunction)
      else:
        self.last_functional_fan_frame = self.sm.frame

    # Handle calibration status
    cal_status = self.sm['liveCalibration'].calStatus
    if cal_status != log.LiveCalibrationData.Status.calibrated:
      if cal_status == log.LiveCalibrationData.Status.uncalibrated:
        self.events.add(EventName.calibrationIncomplete)
      elif cal_status == log.LiveCalibrationData.Status.recalibrating:
        if not self.recalibrating_seen:
          set_offroad_alert("Offroad_Recalibration", True)
        self.recalibrating_seen = True
        self.events.add(EventName.calibrationRecalibrating)
      else:
        self.events.add(EventName.calibrationInvalid)

    # Handle lane change
    if self.sm['modelV2'].meta.laneChangeState == LaneChangeState.preLaneChange:
      direction = self.sm['modelV2'].meta.laneChangeDirection
      desired_lane = frogpilot_plan.laneWidthLeft if direction == LaneChangeDirection.left else frogpilot_plan.laneWidthRight
      lane_available = desired_lane >= self.lane_detection_width

      if (CS.leftBlindspot and direction == LaneChangeDirection.left) or \
         (CS.rightBlindspot and direction == LaneChangeDirection.right):
        if self.loud_blindspot_alert:
          self.events.add(EventName.laneChangeBlockedLoud)
        else:
          self.events.add(EventName.laneChangeBlocked)
      elif not lane_available:
        self.events.add(EventName.noLaneAvailable)
      else:
        if direction == LaneChangeDirection.left:
          self.events.add(EventName.preLaneChangeLeft)
        else:
          self.events.add(EventName.preLaneChangeRight)
    elif self.sm['modelV2'].meta.laneChangeState in (LaneChangeState.laneChangeStarting,
                                                    LaneChangeState.laneChangeFinishing):
      self.events.add(EventName.laneChange)

    # Smart Eco fork: lane change called off for a car in the blind spot, or the safety nudge is steering back
    # Only the blind spot on the side you were moving toward counts (Dec 14: a car passing on the RIGHT set this off
    # while Stephen was signaling LEFT into a turn lane).
    lc_state = self.sm['modelV2'].meta.laneChangeState
    lc_dir = self.sm['modelV2'].meta.laneChangeDirection
    if self.prev_lc_state == LaneChangeState.laneChangeStarting and lc_state == LaneChangeState.off and \
       ((self.prev_lc_dir == LaneChangeDirection.left and CS.leftBlindspot) or
        (self.prev_lc_dir == LaneChangeDirection.right and CS.rightBlindspot)):
      self.lc_abort_alert_frames = 200  # 2 s
    self.prev_lc_state = lc_state
    if lc_state != LaneChangeState.off:
      self.prev_lc_dir = lc_dir
    if self.lc_abort_alert_frames > 0 or self.bsm_guard.active:
      self.lc_abort_alert_frames = max(self.lc_abort_alert_frames - 1, 0)
      self.events.add(EventName.laneChangeBlockedLoud)

    # Handle turning
    if not CS.standstill:
      if self.sm['modelV2'].meta.turnDirection == Desire.turnLeft:
        self.events.add(EventName.turningLeft)
      elif self.sm['modelV2'].meta.turnDirection == Desire.turnRight:
        self.events.add(EventName.turningRight)

    for i, pandaState in enumerate(self.sm['pandaStates']):
      # All pandas must match the list of safetyConfigs, and if outside this list, must be silent or noOutput
      if i < len(self.CP.safetyConfigs):
        safety_mismatch = pandaState.safetyModel != self.CP.safetyConfigs[i].safetyModel or \
                          pandaState.safetyParam != self.CP.safetyConfigs[i].safetyParam or \
                          pandaState.alternativeExperience != self.CP.alternativeExperience
      else:
        safety_mismatch = pandaState.safetyModel not in IGNORED_SAFETY_MODES

      # safety mismatch allows some time for boardd to set the safety mode and publish it back from panda
      if (safety_mismatch and self.sm.frame*DT_CTRL > 10.) or pandaState.safetyRxChecksInvalid or self.mismatch_counter >= 200:
        self.events.add(EventName.controlsMismatch)

      if log.PandaState.FaultType.relayMalfunction in pandaState.faults:
        self.events.add(EventName.relayMalfunction)

    # Handle HW and system malfunctions
    # Order is very intentional here. Be careful when modifying this.
    # All events here should at least have NO_ENTRY and SOFT_DISABLE.
    num_events = len(self.events)

    not_running = {p.name for p in self.sm['managerState'].processes if not p.running and p.shouldBeRunning}
    if self.sm.recv_frame['managerState'] and (not_running - IGNORE_PROCESSES):
      self.events.add(EventName.processNotRunning)
      if not_running != self.not_running_prev:
        cloudlog.event("process_not_running", not_running=not_running, error=True)
      self.not_running_prev = not_running
    else:
      if not SIMULATION and not self.rk.lagging:
        if not self.sm.all_alive(self.camera_packets):
          self.events.add(EventName.cameraMalfunction)
        elif not self.sm.all_freq_ok(self.camera_packets):
          self.events.add(EventName.cameraFrameRate)
    if not REPLAY and self.rk.lagging:
      self.events.add(EventName.controlsdLagging)
    if len(self.sm['radarState'].radarErrors) or (not self.rk.lagging and not self.sm.all_checks(['radarState'])):
      self.events.add(EventName.radarFault)
    if not self.sm.valid['pandaStates']:
      self.events.add(EventName.usbError)
    if CS.canTimeout:
      self.events.add(EventName.canBusMissing)
    elif not CS.canValid:
      self.events.add(EventName.canError)

    # generic catch-all. ideally, a more specific event should be added above instead
    has_disable_events = self.events.contains(ET.NO_ENTRY) and (self.events.contains(ET.SOFT_DISABLE) or self.events.contains(ET.IMMEDIATE_DISABLE))
    no_system_errors = (not has_disable_events) or (len(self.events) == num_events)
    if (not self.sm.all_checks() or self.card.can_rcv_timeout) and no_system_errors:
      if not self.sm.all_alive():
        self.events.add(EventName.commIssue)
      elif not self.sm.all_freq_ok():
        self.events.add(EventName.commIssueAvgFreq)
      else:  # invalid or can_rcv_timeout.
        self.events.add(EventName.commIssue)

      logs = {
        'invalid': [s for s, valid in self.sm.valid.items() if not valid],
        'not_alive': [s for s, alive in self.sm.alive.items() if not alive],
        'not_freq_ok': [s for s, freq_ok in self.sm.freq_ok.items() if not freq_ok],
        'can_rcv_timeout': self.card.can_rcv_timeout,
      }
      if logs != self.logged_comm_issue:
        cloudlog.event("commIssue", error=True, **logs)
        self.logged_comm_issue = logs
    else:
      self.logged_comm_issue = None

    if not (self.CP.notCar and self.joystick_mode):
      if not self.sm['liveLocationKalman'].posenetOK:
        self.events.add(EventName.posenetInvalid)
      if not self.sm['liveLocationKalman'].deviceStable:
        self.events.add(EventName.deviceFalling)
      if not self.sm['liveLocationKalman'].inputsOK:
        self.events.add(EventName.locationdTemporaryError)
      if not self.sm['liveParameters'].valid and not TESTING_CLOSET and (not SIMULATION or REPLAY):
        self.events.add(EventName.paramsdTemporaryError)

    # conservative HW alert. if the data or frequency are off, locationd will throw an error
    if any((self.sm.frame - self.sm.recv_frame[s])*DT_CTRL > 10. for s in self.sensor_packets):
      self.events.add(EventName.sensorDataInvalid)

    if not REPLAY:
      # Check for mismatch between openpilot and car's PCM
      cruise_mismatch = CS.cruiseState.enabled and (not self.enabled or not self.CP.pcmCruise)
      self.cruise_mismatch_counter = self.cruise_mismatch_counter + 1 if cruise_mismatch else 0
      if self.cruise_mismatch_counter > int(6. / DT_CTRL):
        self.events.add(EventName.cruiseMismatch)

    # Check for FCW
    stock_long_is_braking = self.enabled and not self.CP.openpilotLongitudinalControl and CS.aEgo < -1.25
    model_fcw = self.sm['modelV2'].meta.hardBrakePredicted and not CS.brakePressed and not stock_long_is_braking
    planner_fcw = self.sm['longitudinalPlan'].fcw and self.enabled
    if planner_fcw or model_fcw:
      self.events.add(EventName.fcw)
      self.fcw_random_event_triggered = True
    elif self.fcw_random_event_triggered and self.random_events:
      self.events.add(EventName.yourFrogTriedToKillMe)
      self.fcw_random_event_triggered = False
      self.random_event_triggered = True

    for m in messaging.drain_sock(self.log_sock, wait_for_one=False):
      try:
        msg = m.androidLog.message
        if any(err in msg for err in ("ERROR_CRC", "ERROR_ECC", "ERROR_STREAM_UNDERFLOW", "APPLY FAILED")):
          csid = msg.split("CSID:")[-1].split(" ")[0]
          evt = CSID_MAP.get(csid, None)
          if evt is not None:
            self.events.add(evt)
      except UnicodeDecodeError:
        pass

    # TODO: fix simulator
    if not SIMULATION or REPLAY:
      # Not show in first 1 km to allow for driving out of garage. This event shows after 5 minutes
      if not self.sm['liveLocationKalman'].gpsOK and self.sm['liveLocationKalman'].inputsOK and (self.distance_traveled > 1000):
        self.events.add(EventName.noGps)
      if self.sm['liveLocationKalman'].gpsOK:
        self.distance_traveled = 0
      self.distance_traveled += CS.vEgo * DT_CTRL

      if self.sm['modelV2'].frameDropPerc > 20:
        self.events.add(EventName.modeldLagging)

    # Store the total distance traveled
    self.drive_distance += CS.vEgo * DT_CTRL
    self.drive_time += DT_CTRL

    # Store the current drive's data after a minute when at a standstill - Need to do this live for comma powerless users
    if self.drive_time > 60 and CS.standstill:
      current_total_distance = self.params.get_float("FrogPilotKilometers")
      distance_to_add = self.drive_distance / 1000
      new_total_distance = current_total_distance + distance_to_add

      self.params.put_float("FrogPilotKilometers", new_total_distance)
      self.params_storage.put_float("FrogPilotKilometers", new_total_distance)

      self.drive_distance = 0

      current_total_time = self.params.get_float("FrogPilotMinutes")
      time_to_add = self.drive_time / 60
      new_total_time = current_total_time + time_to_add

      self.params.put_float("FrogPilotMinutes", new_total_time)
      self.params_storage.put_float("FrogPilotMinutes", new_total_time)

      self.drive_time = 0

      # Only count the drive if it lasted longer than 5 minutes
      if self.sm.frame * DT_CTRL > 60 * 5 and not self.drive_added:
        new_total_drives = self.params.get_int("FrogPilotDrives") + 1

        self.params.put_int("FrogPilotDrives", new_total_drives)
        self.params_storage.put_int("FrogPilotDrives", new_total_drives)

        self.drive_added = True

    # Acceleration Random Event alerts
    if self.random_events:
      acceleration = CS.aEgo

      if not CS.gasPressed:
        self.max_acceleration = max(acceleration, self.max_acceleration)
      else:
        self.max_acceleration = 0

      if self.max_acceleration >= 3.0 and acceleration < 1.5:
        self.events.add(EventName.accel30)
        self.params_memory.put_int("CurrentRandomEvent", 2)
        self.random_event_triggered = True
        self.max_acceleration = 0

    # Green light alert
    if self.green_light_alert:
      # Smart Eco fork: once per stop, only after a real stop and a steady "go" (no repeats while waiting)
      green_light = self.green_light_gate.update(DT_CTRL, frogpilot_plan.redLight, CS.standstill, CS.vEgo)

      # Smart Eco fork: also when you're driving yourself with cruise off - that's when a heads-up matters most.
      # Armed by any real driving in a forward gear, not just openpilot being engaged.
      self.previously_enabled |= CS.vEgo > CRUISING_SPEED
      self.previously_enabled &= self.driving_gear

      green_light &= self.previously_enabled
      green_light &= not CS.gasPressed
      green_light &= not self.sm['longitudinalPlan'].hasLead

      if green_light:
        self.events.add(EventName.greenLight)

      # Smart Eco fork: the louder wake-up follow-up line was dropped Dec 21 - the comma can't see the light itself, so
      # a far-off light or cross traffic clearing at a wide intersection set it off while the driver was paying attention.

    # Smart Eco fork: 12V banner ~8 s after start (after battery12vd records the last park), once per low reading, not every start
    if not self.battery_banner_checked and self.sm.frame * DT_CTRL >= 8.0:
      self.battery_banner_checked = True
      battery_status = self.params.get_int("SmartEco12VStatus") if self.params.get_bool("Battery12VMonitor") else 0
      banner = self.params.get("SmartEco12VBanner", encoding='utf8') or ""
      if battery_status and banner:
        if banner == self.params.get("SmartEco12VBannerSeen", encoding='utf8'):
          battery_status = 0
        else:
          self.params.put_nonblocking("SmartEco12VBannerSeen", banner)
      low_status, draining = battery_status % 10, battery_status >= 10
      if low_status == 2:
        self.events.add(EventName.battery12VRepeat)
      elif low_status == 3:
        self.events.add(EventName.battery12VCold)
      elif low_status == 1:
        self.events.add(EventName.battery12VLow)
      elif draining:
        self.events.add(EventName.battery12VDrain)

    # Smart Eco fork: two-step following-too-close reminder (alert only; engaged, Always On Lateral or off)
    if self.follow_warning_enabled:
      lead = self.sm['radarState'].leadOne
      follow_level = self.follow_warning.update(DT_CTRL, self.driving_gear, CS.vEgo, CS.aEgo, lead.status, lead.dRel, lead.vLead,
                                                self.follow_warning_gap, self.follow_warning_red_gap, self.follow_warning_speed,
                                                CS.leftBlinker or CS.rightBlinker, CS.standstill)
      if follow_level == 2:
        self.events.add(EventName.followingTooCloseRed)
      elif follow_level == 1:
        self.events.add(EventName.followingTooClose)

    # Lead departing alert
    if self.lead_departing_alert and self.sm.frame % 50 == 0:
      lead = self.sm['radarState'].leadOne
      lead_distance = lead.dRel
      lead_departing = lead_distance - self.previous_lead_distance > 0.5 and self.previous_lead_distance != 0 and CS.standstill
      self.previous_lead_distance = lead_distance

      lead_departing &= not CS.gasPressed
      lead_departing &= lead.vLead > 1
      lead_departing &= self.driving_gear

      # Smart Eco fork: once per stop (re-arms when the car moves), so it doesn't chime repeatedly
      if CS.vEgo > 1.0:
        self.lead_departed_shown = False
      if lead_departing and not self.lead_departed_shown:
        self.lead_departed_shown = True
        self.events.add(EventName.leadDeparting)

    # Speed limit changed alert
    if self.speed_limit_alert or self.speed_limit_confirmation:
      current_speed_limit = frogpilot_plan.slcSpeedLimit
      desired_speed_limit = SpeedLimitController.desired_speed_limit

      speed_limit_changed = desired_speed_limit != self.previous_speed_limit and abs(current_speed_limit - desired_speed_limit) > 1

      speed_limit_changed_lower = speed_limit_changed and self.previous_speed_limit > desired_speed_limit
      speed_limit_changed_higher = speed_limit_changed and self.previous_speed_limit < desired_speed_limit

      self.previous_speed_limit = desired_speed_limit

      if speed_limit_changed_lower:
        if self.speed_limit_confirmation_lower:
          self.FPCC.speedLimitChanged = True
        else:
          self.params_memory.put_bool("SLCConfirmed", True)
      if speed_limit_changed_higher:
        if self.speed_limit_confirmation_higher:
          self.FPCC.speedLimitChanged = True
        else:
          self.params_memory.put_bool("SLCConfirmed", True)

      if self.params_memory.get_bool("SLCConfirmedPressed") or abs(current_speed_limit - desired_speed_limit) < 1 or not self.speed_limit_confirmation:
        self.FPCC.speedLimitChanged = False
        self.params_memory.put_bool("SLCConfirmedPressed", False)

      if speed_limit_changed and self.speed_limit_alert:
        self.events.add(EventName.speedLimitChanged)

      # Cancel the confirmation message after 10 seconds
      if self.FPCC.speedLimitChanged:
        self.speed_limit_timer += 1
        if self.speed_limit_timer * DT_CTRL >= 10:
          self.FPCC.speedLimitChanged = False
          self.speed_limit_timer = 0
      else:
        self.speed_limit_timer = 0
    else:
      self.FPCC.speedLimitChanged = False

    # vCruise set to 69 Random Event alert
    if self.random_events:
      conversion = 1 if self.is_metric else CV.KPH_TO_MPH
      v_cruise = self.v_cruise_helper.v_cruise_cluster_kph if self.v_cruise_helper.v_cruise_cluster_kph != 0.0 else self.v_cruise_helper.v_cruise_kph
      v_cruise *= conversion

      if 70 > v_cruise >= 69:
        if not self.vCruise69_alert_played:
          self.events.add(EventName.vCruise69)
          self.vCruise69_alert_played = True
      else:
        self.vCruise69_alert_played = False

  def data_sample(self):
    """Receive data from sockets and update carState"""

    CS = self.card.state_update(self.CC, self.frogpilot_variables)

    self.sm.update(0)

    if not self.initialized:
      all_valid = CS.canValid and self.sm.all_checks()
      timed_out = self.sm.frame * DT_CTRL > 6.
      if all_valid or timed_out or (SIMULATION and not REPLAY):
        available_streams = VisionIpcClient.available_streams("camerad", block=False)
        if VisionStreamType.VISION_STREAM_ROAD not in available_streams:
          self.sm.ignore_alive.append('roadCameraState')
        if VisionStreamType.VISION_STREAM_WIDE_ROAD not in available_streams:
          self.sm.ignore_alive.append('wideRoadCameraState')

        if not self.CP.passive:
          self.card.initialize()

        self.initialized = True
        self.set_initial_state()
        self.params.put_bool_nonblocking("ControlsReady", True)

        cloudlog.event(
          "controlsd.initialized",
          dt=self.sm.frame*DT_CTRL,
          timeout=timed_out,
          canValid=CS.canValid,
          invalid=[s for s, valid in self.sm.valid.items() if not valid],
          not_alive=[s for s, alive in self.sm.alive.items() if not alive],
          not_freq_ok=[s for s, freq_ok in self.sm.freq_ok.items() if not freq_ok],
          error=True,
        )

    # When the panda and controlsd do not agree on controls_allowed
    # we want to disengage openpilot. However the status from the panda goes through
    # another socket other than the CAN messages and one can arrive earlier than the other.
    # Therefore we allow a mismatch for two samples, then we trigger the disengagement.
    if not self.enabled:
      self.mismatch_counter = 0

    # All pandas not in silent mode must have controlsAllowed when openpilot is enabled
    if self.enabled and any(not ps.controlsAllowed for ps in self.sm['pandaStates']
           if ps.safetyModel not in IGNORED_SAFETY_MODES):
      self.mismatch_counter += 1

    return CS

  def state_transition(self, CS):
    """Compute conditional state transitions and execute actions on state transitions"""

    self.v_cruise_helper.update_v_cruise(CS, self.enabled, self.is_metric, self.FPCC.speedLimitChanged, self.frogpilot_variables)

    # decrement the soft disable timer at every step, as it's reset on
    # entrance in SOFT_DISABLING state
    self.soft_disable_timer = max(0, self.soft_disable_timer - 1)

    self.current_alert_types = [ET.PERMANENT]

    # ENABLED, SOFT DISABLING, PRE ENABLING, OVERRIDING
    if self.state != State.disabled:
      # user and immediate disable always have priority in a non-disabled state
      if self.events.contains(ET.USER_DISABLE):
        self.state = State.disabled
        self.current_alert_types.append(ET.USER_DISABLE)

      elif self.events.contains(ET.IMMEDIATE_DISABLE):
        self.state = State.disabled
        self.current_alert_types.append(ET.IMMEDIATE_DISABLE)

      else:
        # ENABLED
        if self.state == State.enabled:
          if self.events.contains(ET.SOFT_DISABLE):
            self.state = State.softDisabling
            self.soft_disable_timer = int(SOFT_DISABLE_TIME / DT_CTRL)
            self.current_alert_types.append(ET.SOFT_DISABLE)

          elif self.events.contains(ET.OVERRIDE_LATERAL) or self.events.contains(ET.OVERRIDE_LONGITUDINAL):
            self.state = State.overriding
            self.current_alert_types += [ET.OVERRIDE_LATERAL, ET.OVERRIDE_LONGITUDINAL]

        # SOFT DISABLING
        elif self.state == State.softDisabling:
          if not self.events.contains(ET.SOFT_DISABLE):
            # no more soft disabling condition, so go back to ENABLED
            self.state = State.enabled

          elif self.soft_disable_timer > 0:
            self.current_alert_types.append(ET.SOFT_DISABLE)

          elif self.soft_disable_timer <= 0:
            self.state = State.disabled

        # PRE ENABLING
        elif self.state == State.preEnabled:
          if not self.events.contains(ET.PRE_ENABLE):
            self.state = State.enabled
          else:
            self.current_alert_types.append(ET.PRE_ENABLE)

        # OVERRIDING
        elif self.state == State.overriding:
          if self.events.contains(ET.SOFT_DISABLE):
            self.state = State.softDisabling
            self.soft_disable_timer = int(SOFT_DISABLE_TIME / DT_CTRL)
            self.current_alert_types.append(ET.SOFT_DISABLE)
          elif not (self.events.contains(ET.OVERRIDE_LATERAL) or self.events.contains(ET.OVERRIDE_LONGITUDINAL)):
            self.state = State.enabled
          else:
            self.current_alert_types += [ET.OVERRIDE_LATERAL, ET.OVERRIDE_LONGITUDINAL]

    # DISABLED
    elif self.state == State.disabled:
      if self.events.contains(ET.ENABLE):
        if self.events.contains(ET.NO_ENTRY):
          self.current_alert_types.append(ET.NO_ENTRY)

        else:
          if self.events.contains(ET.PRE_ENABLE):
            self.state = State.preEnabled
          elif self.events.contains(ET.OVERRIDE_LATERAL) or self.events.contains(ET.OVERRIDE_LONGITUDINAL):
            self.state = State.overriding
          else:
            self.state = State.enabled
          self.current_alert_types.append(ET.ENABLE)
          self.v_cruise_helper.initialize_v_cruise(CS, self.experimental_mode, self.sm['frogpilotPlan'].unconfirmedSlcSpeedLimit, self.frogpilot_variables)

    # Check if openpilot is engaged and actuators are enabled
    self.enabled = self.state in ENABLED_STATES
    self.active = self.state in ACTIVE_STATES
    if self.active:
      self.current_alert_types.append(ET.WARNING)

  def state_control(self, CS):
    """Given the state, this function returns a CarControl packet"""

    # Update VehicleModel
    lp = self.sm['liveParameters']
    x = max(lp.stiffnessFactor, 0.1)
    sr = max(self.steer_ratio, 0.1) if self.use_custom_steer_ratio else max(lp.steerRatio, 0.1)
    self.VM.update_params(x, sr)

    # Update Torque Params
    if self.CP.lateralTuning.which() == 'torque':
      torque_params = self.sm['liveTorqueParameters']
      if self.sm.all_checks(['liveTorqueParameters']) and (torque_params.useParams or self.force_auto_tune):
        self.LaC.update_live_torque_params(torque_params.latAccelFactorFiltered, torque_params.latAccelOffsetFiltered,
                                           torque_params.frictionCoefficientFiltered)

    long_plan = self.sm['longitudinalPlan']
    model_v2 = self.sm['modelV2']

    CC = car.CarControl.new_message()
    CC.enabled = self.enabled

    # FrogPilot functions
    frogpilot_plan = self.sm['frogpilotPlan']

    # Reset the Random Event flag after 5 seconds
    if self.random_event_triggered:
      self.random_event_timer += 1
      if self.random_event_timer * DT_CTRL >= 4:
        self.random_event_triggered = False
        self.random_event_timer = 0
        self.params_memory.remove("CurrentRandomEvent")

    # Update Experimental Mode
    if self.frogpilot_variables.conditional_experimental_mode:
      self.experimental_mode = frogpilot_plan.conditionalExperimental

    # Gear Check
    self.driving_gear = CS.gearShifter not in (GearShifter.neutral, GearShifter.park, GearShifter.reverse, GearShifter.unknown)

    signal_check = not ((CS.leftBlinker or CS.rightBlinker) and CS.vEgo < self.pause_lateral_on_signal and not CS.standstill)

    # Smart Eco fork: launch hold. After a full stop, Always On Lateral (driver on the pedals, cruise off) doesn't
    # steer again until the car passes the set speed. Right after a stop the model has the least lane to go on and
    # can latch onto the car ahead turning (Dec 10, 8:56 PM). Doesn't apply when openpilot is fully engaged.
    if CS.standstill or CS.vEgo < 0.3:
      self.launch_hold = self.launch_hold_speed > 0
    elif CS.vEgo > self.launch_hold_speed:
      self.launch_hold = False
    launch_check = not (self.launch_hold and not self.active)

    # Always on lateral
    self.FPCC.alwaysOnLateral |= CS.cruiseState.enabled or self.always_on_lateral_main
    self.FPCC.alwaysOnLateral &= self.always_on_lateral
    self.FPCC.alwaysOnLateral &= CS.cruiseState.available
    self.FPCC.alwaysOnLateral &= self.driving_gear
    self.FPCC.alwaysOnLateral &= not self.openpilot_crashed

    if self.FPCC.alwaysOnLateral:
      self.current_alert_types.append(ET.WARNING)

    # Check which actuators can be enabled
    standstill = CS.vEgo <= max(self.CP.minSteerSpeed, MIN_LATERAL_CONTROL_SPEED) or CS.standstill
    CC.latActive = (self.active or self.FPCC.alwaysOnLateral) and signal_check and launch_check and not CS.steerFaultTemporary and not CS.steerFaultPermanent and \
                   (not standstill or self.joystick_mode) and not self.openpilot_crashed
    CC.longActive = self.enabled and not self.events.contains(ET.OVERRIDE_LONGITUDINAL) and self.CP.openpilotLongitudinalControl and not self.openpilot_crashed

    actuators = CC.actuators
    actuators.longControlState = self.LoC.long_control_state

    # Enable blinkers while lane changing
    if model_v2.meta.laneChangeState != LaneChangeState.off:
      CC.leftBlinker = model_v2.meta.laneChangeDirection == LaneChangeDirection.left
      CC.rightBlinker = model_v2.meta.laneChangeDirection == LaneChangeDirection.right

    if CS.leftBlinker or CS.rightBlinker:
      self.last_blinker_frame = self.sm.frame

    # State specific actions

    if not CC.latActive:
      self.LaC.reset()
    if not CC.longActive:
      self.LoC.reset(v_pid=CS.vEgo)

    if not self.joystick_mode:
      # accel PID loop
      pid_accel_limits = self.CI.get_pid_accel_limits(self.CP, CS.vEgo, self.v_cruise_helper.v_cruise_kph * CV.KPH_TO_MS, self.frogpilot_variables)
      t_since_plan = (self.sm.frame - self.sm.recv_frame['longitudinalPlan']) * DT_CTRL
      actuators.accel = self.LoC.update(CC.longActive, CS, long_plan, pid_accel_limits, t_since_plan)

      # Steering PID loop and lateral MPC
      self.update_lane_offset(CS, CC, model_v2)
      prev_curvature = self.desired_curvature
      self.desired_curvature = clip_curvature(CS.vEgo, self.desired_curvature,
                                              model_v2.action.desiredCurvature + self.lane_offset_dk + self.curve_guard_dk + self.bsm_guard_dk)
      # Smart Eco fork: gentle lane changes - ease into and out of the move instead of darting
      if model_v2.meta.laneChangeState in (LaneChangeState.laneChangeStarting, LaneChangeState.laneChangeFinishing):
        step = LANE_CHANGE_JERK / max(CS.vEgo, 9.0) ** 2 * DT_CTRL
        self.desired_curvature = clip(self.desired_curvature, prev_curvature - step, prev_curvature + step)
      actuators.curvature = self.desired_curvature
      self.update_night_steer(CS, CC, model_v2)
      actuators.steer, actuators.steeringAngleDeg, lac_log = self.LaC.update(CC.latActive, CS, self.VM, lp,
                                                                             self.steer_limited, self.desired_curvature,
                                                                             self.sm['liveLocationKalman'],
                                                                             model_data=self.sm['modelV2'])
    else:
      lac_log = log.ControlsState.LateralDebugState.new_message()
      if self.sm.recv_frame['testJoystick'] > 0:
        # reset joystick if it hasn't been received in a while
        should_reset_joystick = (self.sm.frame - self.sm.recv_frame['testJoystick'])*DT_CTRL > 0.2
        if not should_reset_joystick:
          joystick_axes = self.sm['testJoystick'].axes
        else:
          joystick_axes = [0.0, 0.0]

        if CC.longActive:
          actuators.accel = 4.0*clip(joystick_axes[0], -1, 1)

        if CC.latActive:
          steer = clip(joystick_axes[1], -1, 1)
          # max angle is 45 for angle-based cars, max curvature is 0.02
          actuators.steer, actuators.steeringAngleDeg, actuators.curvature = steer, steer * 90., steer * -0.02

        lac_log.active = self.active
        lac_log.steeringAngleDeg = CS.steeringAngleDeg
        lac_log.output = actuators.steer
        lac_log.saturated = abs(actuators.steer) >= 0.9

    if CS.steeringPressed:
      self.last_steering_pressed_frame = self.sm.frame
    recent_steer_pressed = (self.sm.frame - self.last_steering_pressed_frame)*DT_CTRL < 2.0

    # Send a "steering required alert" if saturation count has reached the limit
    if lac_log.active and not recent_steer_pressed and not self.CP.notCar:
      if self.CP.lateralTuning.which() == 'torque' and not self.joystick_mode:
        undershooting = abs(lac_log.desiredLateralAccel) / abs(1e-3 + lac_log.actualLateralAccel) > 1.2
        turning = abs(lac_log.desiredLateralAccel) > 1.0
        good_speed = CS.vEgo > 5
        max_torque = abs(self.last_actuators.steer) > 0.99
        if undershooting and turning and good_speed and max_torque and not self.random_event_triggered:
          if self.sm.frame % 10000 == 0 and self.random_events:
            lac_log.active and self.events.add(EventName.firefoxSteerSaturated)
            self.params_memory.put_int("CurrentRandomEvent", 1)
            self.random_event_triggered = True
          else:
            lac_log.active and self.events.add(EventName.frogSteerSaturated if self.goat_scream else EventName.steerSaturated)
      elif lac_log.saturated:
        # TODO probably should not use dpath_points but curvature
        dpath_points = model_v2.position.y
        if len(dpath_points):
          # Check if we deviated from the path
          # TODO use desired vs actual curvature
          if self.CP.steerControlType == car.CarParams.SteerControlType.angle:
            steering_value = actuators.steeringAngleDeg
          else:
            steering_value = actuators.steer

          left_deviation = steering_value > 0 and dpath_points[0] < -0.20
          right_deviation = steering_value < 0 and dpath_points[0] > 0.20

          if left_deviation or right_deviation:
            self.events.add(EventName.steerSaturated)

    # Ensure no NaNs/Infs
    for p in ACTUATOR_FIELDS:
      attr = getattr(actuators, p)
      if not isinstance(attr, SupportsFloat):
        continue

      if not math.isfinite(attr):
        cloudlog.error(f"actuators.{p} not finite {actuators.to_dict()}")
        setattr(actuators, p, 0.0)

    return CC, lac_log

  def publish_logs(self, CS, start_time, CC, lac_log):
    """Send actuators and hud commands to the car, send controlsstate and MPC logging"""

    # Orientation and angle rates can be useful for carcontroller
    # Only calibrated (car) frame is relevant for the carcontroller
    orientation_value = list(self.sm['liveLocationKalman'].calibratedOrientationNED.value)
    if len(orientation_value) > 2:
      CC.orientationNED = orientation_value
    angular_rate_value = list(self.sm['liveLocationKalman'].angularVelocityCalibrated.value)
    if len(angular_rate_value) > 2:
      CC.angularVelocity = angular_rate_value

    CC.cruiseControl.override = self.enabled and not CC.longActive and self.CP.openpilotLongitudinalControl
    CC.cruiseControl.cancel = CS.cruiseState.enabled and (not self.enabled or not self.CP.pcmCruise)
    if self.joystick_mode and self.sm.recv_frame['testJoystick'] > 0 and self.sm['testJoystick'].buttons[0]:
      CC.cruiseControl.cancel = True

    speeds = self.sm['longitudinalPlan'].speeds
    if len(speeds):
      CC.cruiseControl.resume = self.enabled and CS.cruiseState.standstill and speeds[-1] > 0.1

    hudControl = CC.hudControl
    hudControl.setSpeed = float(self.v_cruise_helper.v_cruise_cluster_kph * CV.KPH_TO_MS)
    hudControl.speedVisible = self.enabled
    hudControl.lanesVisible = self.enabled
    hudControl.leadVisible = self.sm['longitudinalPlan'].hasLead

    hudControl.rightLaneVisible = True
    hudControl.leftLaneVisible = True

    recent_blinker = (self.sm.frame - self.last_blinker_frame) * DT_CTRL < 5.0  # 5s blinker cooldown
    ldw_allowed = self.is_ldw_enabled and CS.vEgo > LDW_MIN_SPEED and not recent_blinker \
                  and not CC.latActive and self.sm['liveCalibration'].calStatus == log.LiveCalibrationData.Status.calibrated

    model_v2 = self.sm['modelV2']
    desire_prediction = model_v2.meta.desirePrediction
    if len(desire_prediction) and ldw_allowed:
      right_lane_visible = model_v2.laneLineProbs[2] > 0.5
      left_lane_visible = model_v2.laneLineProbs[1] > 0.5
      l_lane_change_prob = desire_prediction[Desire.laneChangeLeft]
      r_lane_change_prob = desire_prediction[Desire.laneChangeRight]

      lane_lines = model_v2.laneLines
      l_lane_close = left_lane_visible and (lane_lines[1].y[0] > -(1.08 + CAMERA_OFFSET))
      r_lane_close = right_lane_visible and (lane_lines[2].y[0] < (1.08 - CAMERA_OFFSET))

      hudControl.leftLaneDepart = bool(l_lane_change_prob > LANE_DEPARTURE_THRESHOLD and l_lane_close)
      hudControl.rightLaneDepart = bool(r_lane_change_prob > LANE_DEPARTURE_THRESHOLD and r_lane_close)

    if hudControl.rightLaneDepart or hudControl.leftLaneDepart:
      self.events.add(EventName.ldw)

    clear_event_types = set()
    if ET.WARNING not in self.current_alert_types:
      clear_event_types.add(ET.WARNING)
    if self.enabled:
      clear_event_types.add(ET.NO_ENTRY)

    alerts = self.events.create_alerts(self.current_alert_types, [self.CP, CS, self.sm, self.is_metric, self.soft_disable_timer])
    self.AM.add_many(self.sm.frame, alerts)
    current_alert = self.AM.process_alerts(self.sm.frame, clear_event_types)
    if current_alert:
      hudControl.visualAlert = current_alert.visual_alert

    if not self.CP.passive and self.initialized:
      self.last_actuators = self.card.controls_update(CC, self.frogpilot_variables)
      CC.actuatorsOutput = self.last_actuators
      if self.CP.steerControlType == car.CarParams.SteerControlType.angle:
        self.steer_limited = abs(CC.actuators.steeringAngleDeg - CC.actuatorsOutput.steeringAngleDeg) > \
                             STEER_ANGLE_SATURATION_THRESHOLD
      else:
        self.steer_limited = abs(CC.actuators.steer - CC.actuatorsOutput.steer) > 1e-2

    force_decel = (self.sm['driverMonitoringState'].awarenessStatus < 0.) or \
                  (self.state == State.softDisabling)

    # Curvature & Steering angle
    lp = self.sm['liveParameters']

    steer_angle_without_offset = math.radians(CS.steeringAngleDeg - lp.angleOffsetDeg)
    curvature = -self.VM.calc_curvature(steer_angle_without_offset, CS.vEgo, lp.roll)

    # controlsState
    dat = messaging.new_message('controlsState')
    dat.valid = CS.canValid
    controlsState = dat.controlsState
    if current_alert:
      controlsState.alertText1 = current_alert.alert_text_1
      controlsState.alertText2 = current_alert.alert_text_2
      controlsState.alertSize = current_alert.alert_size
      controlsState.alertStatus = current_alert.alert_status
      controlsState.alertBlinkingRate = current_alert.alert_rate
      controlsState.alertType = current_alert.alert_type
      controlsState.alertSound = current_alert.audible_alert

    controlsState.longitudinalPlanMonoTime = self.sm.logMonoTime['longitudinalPlan']
    controlsState.lateralPlanMonoTime = self.sm.logMonoTime['modelV2']
    controlsState.enabled = self.enabled
    controlsState.active = self.active
    controlsState.curvature = curvature
    controlsState.desiredCurvature = self.desired_curvature
    controlsState.state = self.state
    controlsState.engageable = not self.events.contains(ET.NO_ENTRY)
    controlsState.longControlState = self.LoC.long_control_state
    controlsState.vPid = float(self.LoC.v_pid)
    controlsState.vCruise = float(self.v_cruise_helper.v_cruise_kph)
    controlsState.vCruiseCluster = float(self.v_cruise_helper.v_cruise_cluster_kph)
    controlsState.upAccelCmd = float(self.LoC.pid.p)
    controlsState.uiAccelCmd = float(self.LoC.pid.i)
    controlsState.ufAccelCmd = float(self.LoC.pid.f)
    controlsState.cumLagMs = -self.rk.remaining * 1000.
    controlsState.startMonoTime = int(start_time * 1e9)
    controlsState.forceDecel = bool(force_decel)
    controlsState.canErrorCounter = self.card.can_rcv_cum_timeout_counter
    controlsState.experimentalMode = self.experimental_mode

    lat_tuning = self.CP.lateralTuning.which()
    if self.joystick_mode:
      controlsState.lateralControlState.debugState = lac_log
    elif self.CP.steerControlType == car.CarParams.SteerControlType.angle:
      controlsState.lateralControlState.angleState = lac_log
    elif lat_tuning == 'pid':
      controlsState.lateralControlState.pidState = lac_log
    elif lat_tuning == 'torque':
      controlsState.lateralControlState.torqueState = lac_log

    self.pm.send('controlsState', dat)

    car_events = self.events.to_msg()

    self.card.state_publish(car_events)

    # onroadEvents - logged every second or on change
    if (self.sm.frame % int(1. / DT_CTRL) == 0) or (self.events.names != self.events_prev):
      ce_send = messaging.new_message('onroadEvents', len(self.events))
      ce_send.valid = True
      ce_send.onroadEvents = car_events
      self.pm.send('onroadEvents', ce_send)
    self.events_prev = self.events.names.copy()

    # carControl
    cc_send = messaging.new_message('carControl')
    cc_send.valid = CS.canValid
    cc_send.carControl = CC
    self.pm.send('carControl', cc_send)

    # copy CarControl to pass to CarInterface on the next iteration
    self.CC = CC

    # Publish FrogPilot variables
    self.FPCC.nightSteering = float(self.night_steer.blend)
    fpcs_send = messaging.new_message('frogpilotCarControl')
    fpcs_send.valid = CS.canValid
    fpcs_send.frogpilotCarControl = self.FPCC
    self.pm.send('frogpilotCarControl', fpcs_send)

  def set_lane_hold_state(self, state=0, offset=0.0, time_left=0.0, steady_line=0, lane_width=0.0, gap_left=0.0):
    # Smart Eco fork: Lane Hold / Turn Lane Hold / Line Gap Hold state for the screen (strip + held-spot path) and the drive log
    self.FPCC.laneHoldState = state
    self.FPCC.laneHoldOffset = float(offset)
    self.FPCC.laneHoldTimeLeft = float(time_left)
    self.FPCC.laneHoldSteadyLine = steady_line
    self.FPCC.laneHoldLaneWidth = float(lane_width)
    self.FPCC.laneHoldGapLeftLine = float(gap_left)

  def yaw_rate(self):
    # rad/s, + = turning right (same sign as openpilot curvature); 0 if the location filter isn't giving one
    try:
      v = self.sm['liveLocationKalman'].angularVelocityCalibrated.value
      return float(v[2]) if len(v) > 2 else 0.0
    except Exception:
      return 0.0

  def update_lane_offset(self, CS, CC, model_v2):
    # Smart Eco fork: nudge where the car sits in the lane (see lane_offset.py). Off and Centered = stock.
    self.lane_offset_frame += 1
    if self.lane_offset_frame % 100 == 1:
      self.lane_offset_on = self.params.get_bool("LaneOffsetButtons")
      try:
        self.lane_offset_in = int(self.params.get("LaneOffset", encoding="utf-8") or 0)
      except ValueError:
        self.lane_offset_in = 0
      self.windshield_fogged = self.params.get_bool("WindshieldCheck") and self.params_memory.get_bool("WindshieldFogged")
      self.curve_guard_on = self.params.get_bool("CurveCentering")
      self.lane_hold_on = self.params.get_bool("LaneHold")
      self.lane_hold_arm_s = self.params.get_float("LaneHoldArm") or DEFAULT_ARM_S
      self.lane_hold_s = self.params.get_float("LaneHoldTime") or DEFAULT_HOLD_S
      self.lane_widen_on = self.params.get_bool("TurnLaneHold")
    model_frame = self.sm.recv_frame['modelV2']
    if model_frame == self.lane_offset_model_frame:
      return  # only recompute when the model sends new lane lines (20x a second)
    dt = 0.05 if self.lane_offset_model_frame < 0 else (model_frame - self.lane_offset_model_frame) * DT_CTRL
    self.lane_offset_model_frame = model_frame
    lines, probs = model_v2.laneLines, model_v2.laneLineProbs
    if len(lines) < 3 or len(probs) < 3 or not len(lines[1].y):
      self.lane_hold.update(dt, False, CS.vEgo, CS.steeringAngleDeg, CS.steeringPressed, False, None, False)
      self.set_lane_hold_state()
      self.lane_offset_dk = self.lane_offset.update(dt, False, 0, CS.vEgo, False, False, False, 0., 0., 0., 0.)
      self.curve_guard_dk = self.curve_guard.update(dt, False, CS.vEgo, False, False, False, 0., 0., 0., 0., 0.)
      self.bsm_guard_dk = self.bsm_guard.update(dt, False, CS.vEgo, False, False, False, False, False, 0., 0., 0., 0.)
      return
    enabled = self.lane_offset_on or self.lane_offset_in != 0
    lane_changing = model_v2.meta.laneChangeState != LaneChangeState.off
    # Smart Eco fork: Lane Hold - where you steered the car and held it (lane_hold.py)
    lines_ok = probs[1] > 0.6 and probs[2] > 0.6
    pos = (lines[1].y[0] + lines[2].y[0]) / 2.0 if lines_ok else None
    hold_m, _, hold_left = self.lane_hold.update(dt, self.lane_hold_on and CC.latActive, CS.vEgo, CS.steeringAngleDeg,
                                                         CS.steeringPressed, lines_ok, pos, lane_changing,
                                                         self.lane_hold_arm_s, self.lane_hold_s,
                                                         CS.leftBlinker or CS.rightBlinker, CS.steeringTorque,
                                                         CS.brakePressed or CS.aEgo < SLOW_ACCEL)
    # the model's pull toward center = its steering minus what the road itself needs. Smoothed a little: line flicker.
    pull = 0.0
    if self.lane_hold_on and lines_ok:
      pull = model_v2.action.desiredCurvature - road_curvature(lines[1].x, lines[1].y, lines[2].y)
    self.center_pull += (pull - self.center_pull) * min(dt / 0.3, 1.0)
    # only ever cancels a pull back toward center, never pushes further out
    ease_dk = None
    if self.lane_hold.easing and pos is not None:
      ease_dk = EASE_FRACTION * (min(-self.center_pull, 0.0) if pos > 0 else max(-self.center_pull, 0.0))
    # Smart Eco fork: Turn Lane Hold - a turn lane opening makes the lane look wider; keep the gap to the line that
    # stayed put (lane_widen.py). Lane Hold (your own spot) wins if both want the wheel.
    ai = ahead_index(lines[1].x)
    widen_lines, widen_m, _ = self.lane_widen.update(dt, self.lane_widen_on and CC.latActive, getattr(self, "hb_dark", False),
                                                     CS.vEgo, CS.steeringAngleDeg, CS.steeringPressed,
                                                     CS.leftBlinker or CS.rightBlinker, lane_changing,
                                                     lines[1].y[0], lines[2].y[0], lines[1].y[ai], lines[2].y[ai],
                                                     probs[1], probs[2], self.yaw_rate())
    l0, r0, lp, rp = lines[1].y[0], lines[2].y[0], probs[1], probs[2]
    strong = seed = False
    if hold_m is not None:
      strong = seed = True   # Dec 21: the gentle Lane Position push lost to the model the moment the driver let go
      self.set_lane_hold_state(2, hold_m, hold_left)
    elif widen_lines is not None:
      l0, r0 = widen_lines
      hold_m, strong = widen_m, True
      if self.lane_widen.side == "G":   # Line Gap Hold: stand-in lines carried straight through the paint gap
        lp = rp = 1.0
        self.set_lane_hold_state(4, widen_m, max(GAP_MAX_S - self.lane_widen.held, 0.0), 0, self.lane_widen.base_w, l0)
      else:
        lp = rp = max(probs[1], probs[2])   # the stand-in lane is built on the steady line
        self.set_lane_hold_state(3, widen_m, max(MAX_HOLD_S - self.lane_widen.held, 0.0), 1 if self.lane_widen.side == "R" else 2,
                                 self.lane_widen.base_w)
    elif self.lane_hold.state == ARMING:
      self.set_lane_hold_state(1, self.lane_hold.anchor, self.lane_hold.arm_left)
    else:
      self.set_lane_hold_state()
    self.lane_offset_dk = self.lane_offset.update(dt, enabled, self.lane_offset_in, CS.vEgo, CC.latActive, CS.steeringPressed,
                                                  lane_changing, l0, r0, lp, rp, override_m=hold_m, strong=strong,
                                                  seed_dk=-self.center_pull if seed else None, ease_dk=ease_dk)
    # Smart Eco fork: curve centering - only in curves, only when a tire gets within 12 in of a line (curve_guard.py)
    # the sharpest curve in the model's plan over the next ~3 s, so curve centering can get ready before the curve
    ahead_k = 0.0
    orient, vel = model_v2.orientationRate, model_v2.velocity
    for t_i, oz, vx in zip(orient.t, orient.z, vel.x):
      if t_i > 3.0:
        break
      if t_i >= 0.5:
        k_i = oz / max(vx, 1.0)
        if abs(k_i) > abs(ahead_k):
          ahead_k = k_i
    self.curve_guard_dk = self.curve_guard.update(dt, self.curve_guard_on, CS.vEgo, CC.latActive, CS.steeringPressed, lane_changing,
                                                  model_v2.action.desiredCurvature, lines[1].y[0], lines[2].y[0], probs[1], probs[2],
                                                  ahead_k)
    # Smart Eco fork: blinker on + that mirror lit + drifting toward that line -> firm steer back (blindspot_guard.py)
    self.bsm_guard_dk = self.bsm_guard.update(dt, self.CP.enableBsm, CS.vEgo, CC.latActive, CS.leftBlinker, CS.rightBlinker,
                                              CS.leftBlindspot, CS.rightBlindspot, lines[1].y[0], lines[2].y[0], probs[1], probs[2])

  def update_brake_clean(self):
    # Checked once a second. "car:<presses>" means the driver picked "Let the car do it": the brake pads take the easy
    # slowdowns while openpilot drives (carcontroller). maintenanced keeps count and ends it after 10 presses.
    self.brake_clean_frame += 1
    if self.brake_clean_frame % 100:
      return
    self.frogpilot_variables.brake_clean = (self.params_memory.get("BrakeClean") or b"").startswith(b"car")
    if self.params_memory.get_bool("BrakeCleanDone"):
      self.params_memory.put_bool("BrakeCleanDone", False)
      self.events.add(EventName.brakeCleanDone)

  def update_turn_signal_reminder(self, CS):
    # Smart Eco fork: amber "Turn signal is still on" banner + one soft chime (see turn_signal_reminder.py)
    show = False
    if self.ts_reminder_on:
      lc_state = self.sm['modelV2'].meta.laneChangeState
      lc_active = lc_state in (LaneChangeState.laneChangeStarting, LaneChangeState.laneChangeFinishing)
      show = self.ts_reminder.update(DT_CTRL, CS.leftBlinker or CS.rightBlinker, CS.vEgo, CS.steeringAngleDeg, lc_active,
                                     CS.aEgo, CS.brakePressed)
    if show != self.ts_shown:
      self.ts_shown = show
      self.params_memory.put_bool("TurnSignalStillOn", show)
      if show:
        self.events.add(EventName.turnSignalStillOn)   # the chime, once

  def apply_night_steer(self):
    # Smart Eco fork: puts today's mix of the day and night steering numbers into the steering controller
    lac = getattr(self, "LaC", None)
    if not hasattr(lac, "set_friction_floor"):
      return
    night = night_value(self.night_friction_raw, self.steering_friction, 0.0, MAX_FRICTION)
    lac.set_friction_floor(self.night_steer.mix(self.steering_friction, night))
    if self.day_curve_entry > 0.0 and (self.night_steer.blend > 0.0 or self.night_entry_set):
      entry = night_value(self.night_curve_entry_raw, self.day_curve_entry, MIN_ENTRY, MAX_ENTRY)
      lac.set_curve_entry(self.night_steer.mix(self.day_curve_entry, entry))
      self.night_entry_set = self.night_steer.blend > 0.0

  def update_night_steer(self, CS, CC, model_v2):
    # Smart Eco fork: ease between the day and night steering numbers, only on a straight road (see night_steer.py)
    want = self.night_steer_on and self.hb_dark
    if self.night_steer.blend == (1.0 if want else 0.0):
      return   # nothing to change over, which is nearly always
    lp = self.sm['liveParameters']
    measured = -self.VM.calc_curvature(math.radians(CS.steeringAngleDeg - lp.angleOffsetDeg), CS.vEgo, lp.roll)
    straight = not (CS.leftBlinker or CS.rightBlinker) and model_v2.meta.laneChangeState == LaneChangeState.off and \
      is_straight(self.desired_curvature * CS.vEgo ** 2, measured * CS.vEgo ** 2, model_v2.acceleration.y, ModelConstants.T_IDXS)
    before = self.night_steer.blend
    if self.night_steer.update(DT_CTRL, want, CC.latActive, straight) != before:
      self.apply_night_steer()

  def update_high_beam_reminder(self, CS):
    # Smart Eco fork: day "High beams on"; night manual: vehicle ahead -> please use automatic, or a 60 s nudge; 5 s, one chime
    show = None
    # light/dark from the UI's camera light sensor, read once a second (also used by Turn Lane Hold, so always read)
    if self.sm.frame - self.hb_dark_frame >= 100:
      self.hb_dark_frame = self.sm.frame
      self.hb_dark = self.params_memory.get_bool("IsDark")
    if self.hb_reminder_on:
      lead = self.sm['radarState'].leadOne
      show = self.hb_reminder.update(DT_CTRL, getattr(self.CI.CS, "high_beams", False), self.hb_dark,
                                     lead_close(lead.status, lead.dRel), CS.vEgo,
                                     parked=CS.gearShifter == car.CarState.GearShifter.park,
                                     auto=getattr(self.CI.CS, "auto_high_beams", False))
    if show != self.hb_shown:
      self.hb_shown = show
      self.params_memory.put("HighBeamReminder", show or "")
      if show:
        self.events.add(EventName.highBeamReminder)   # the chime, once

  def update_seatbelt_watch(self, CS):
    # Smart Eco fork: Seatbelt Watch joke banner; "D"/"P"/"DP" plus "1" while the driver camera is up, one chime per trigger
    status = ""
    if self.seatbelt_watch_on:
      seats, cam, chime = self.seatbelt_watch.update(DT_CTRL, CS.vEgo, not CS.seatbeltUnlatched,
                                                     getattr(self.CI.CS, "pass_belt_latched", True),
                                                     getattr(self.CI.CS, "pass_door_open", False),
                                                     CS.gearShifter == car.CarState.GearShifter.park)
      if seats:
        status = seats + ("1" if cam else "0")
      if chime:
        self.events.add(EventName.seatbeltWatch)
    if status != self.seatbelt_shown:
      self.seatbelt_shown = status
      self.params_memory.put("SeatbeltWatchStatus", status)

  def step(self):
    start_time = time.monotonic()

    # Sample data from sockets and get a carState
    CS = self.data_sample()
    cloudlog.timestamp("Data sampled")

    self.update_events(CS)
    self.update_brake_clean()  # after update_events, which clears the event list
    if self.windshield_fogged:
      self.events.add(EventName.windshieldObstructed)
    self.update_turn_signal_reminder(CS)
    self.update_high_beam_reminder(CS)
    self.update_seatbelt_watch(CS)
    cloudlog.timestamp("Events updated")

    if not self.CP.passive and self.initialized:
      # Update control state
      self.state_transition(CS)

    # Compute actuators (runs PID loops and lateral MPC)
    CC, lac_log = self.state_control(CS)

    # Publish data
    self.publish_logs(CS, start_time, CC, lac_log)

    self.CS_prev = CS

  def params_thread(self, evt):
    while not evt.is_set():
      self.is_metric = self.params.get_bool("IsMetric")
      if self.CP.openpilotLongitudinalControl:
         if not self.frogpilot_variables.conditional_experimental_mode:
           self.experimental_mode = self.params.get_bool("ExperimentalMode") or SpeedLimitController.experimental_mode
      else:
        self.experimental_mode = False
      if self.CP.notCar:
        self.joystick_mode = self.params.get_bool("JoystickDebugMode")
      time.sleep(0.1)

      # Update FrogPilot parameters
      if self.params_memory.get_bool("FrogPilotTogglesUpdated"):
        self.update_frogpilot_params()

  def controlsd_thread(self):
    e = threading.Event()
    t = threading.Thread(target=self.params_thread, args=(e, ))
    try:
      t.start()
      while True:
        self.step()
        self.rk.monitor_time()
    except SystemExit:
      e.set()
      t.join()

  def update_frogpilot_params(self):
    self.frogpilot_variables.conditional_experimental_mode = self.params.get_bool("ConditionalExperimental")

    custom_alerts = self.params.get_bool("CustomAlerts")
    self.green_light_alert = self.params.get_bool("GreenLightAlert")
    self.lead_departing_alert = custom_alerts and self.params.get_bool("LeadDepartingAlert")
    self.loud_blindspot_alert = custom_alerts and self.params.get_bool("LoudBlindspotAlert")

    self.follow_warning_enabled = self.params.get_bool("FollowWarning")
    self.ts_reminder_on = self.params.get_bool("TurnSignalReminder")
    self.hb_reminder_on = self.params.get_bool("HighBeamReminderOn")
    self.seatbelt_watch_on = self.params.get_bool("SeatbeltWatch")
    self.follow_warning_gap = self.params.get_float("FollowWarningGap") or 1.0
    self.follow_warning_red_gap = self.params.get_float("FollowWarningRedGap") or 0.6
    self.follow_warning_speed = (self.params.get_float("FollowWarningSpeed") or 0.0) * CV.MPH_TO_MS

    custom_theme = self.params.get_bool("CustomTheme")
    custom_sounds = self.params.get_int("CustomSounds") if custom_theme else 0
    frog_sounds = custom_sounds == 1
    self.goat_scream = frog_sounds and self.params.get_bool("GoatScream")
    self.holiday_themes = False  # Smart Eco fork: holiday themes disabled

    experimental_mode_activation = self.params.get_bool("ExperimentalModeActivation")
    self.frogpilot_variables.experimental_mode_via_distance = experimental_mode_activation and self.params.get_bool("ExperimentalModeViaDistance")
    self.frogpilot_variables.experimental_mode_via_lkas = experimental_mode_activation and self.params.get_bool("ExperimentalModeViaLKAS")

    lateral_tune = self.params.get_bool("LateralTune")
    self.force_auto_tune = lateral_tune and self.params.get_float("ForceAutoTune")
    stock_steer_ratio = self.params.get_float("SteerRatioStock")
    self.steer_ratio = self.params.get_float("SteerRatio") if lateral_tune else stock_steer_ratio
    self.use_custom_steer_ratio = self.steer_ratio != stock_steer_ratio
    self.steering_friction = self.params.get_float("SteeringFriction") if lateral_tune else 0.0
    # Smart Eco fork: Night Steering has its own Steering Friction and Curve Entry; unset = same as day
    self.night_steer_on = lateral_tune and self.params.get_bool("NightSteering")
    self.night_friction_raw = self.params.get("NightSteeringFriction")
    self.night_curve_entry_raw = self.params.get("NightCurveEntry")
    self.apply_night_steer()

    self.frogpilot_variables.lock_doors = self.params.get_bool("LockDoors")
    self.frogpilot_variables.long_pitch = self.params.get_bool("LongPitch")

    longitudinal_tune = self.params.get_bool("LongitudinalTune")
    self.frogpilot_variables.sport_plus = longitudinal_tune and self.params.get_int("AccelerationProfile") == 3

    self.lane_detection = self.params.get_bool("LaneDetection") and self.params.get_bool("NudgelessLaneChange")
    self.lane_detection_width = self.params.get_int("LaneDetectionWidth") * (1 if self.is_metric else CV.FOOT_TO_METER) / 10 if self.lane_detection else 0

    self.frogpilot_variables.personalities_via_wheel = self.params.get_bool("PersonalitiesViaWheel") and self.params.get_bool("AdjustablePersonalities")
    self.frogpilot_variables.sng_hack = self.params.get_bool("SNGHack")

    quality_of_life = self.params.get_bool("QOLControls")
    self.launch_hold_speed = self.params.get_int("SmartEcoLaunchSteerMph") * CV.MPH_TO_MS
    self.pause_lateral_on_signal = self.params.get_int("PauseLateralOnSignal") * (CV.KPH_TO_MS if self.is_metric else CV.MPH_TO_MS) if quality_of_life else 0
    self.frogpilot_variables.reverse_cruise_increase = quality_of_life and self.params.get_bool("ReverseCruise")
    self.frogpilot_variables.set_speed_offset = self.params.get_int("SetSpeedOffset") * (1 if self.is_metric else CV.MPH_TO_KPH) if quality_of_life else 0

    self.random_events = self.params.get_bool("RandomEvents")
    self.frogpilot_variables.use_ev_tables = self.params.get_bool("EVTable")

    self.speed_limit_controller = self.params.get_bool("SpeedLimitController")
    self.frogpilot_variables.force_mph_dashboard = self.speed_limit_controller and self.params.get_bool("ForceMPHDashboard")
    self.frogpilot_variables.set_speed_limit = self.speed_limit_controller and self.params.get_bool("SetSpeedLimit")
    self.speed_limit_alert = self.speed_limit_controller and self.params.get_bool("SpeedLimitChangedAlert")
    self.speed_limit_confirmation = self.speed_limit_controller and self.params.get_bool("SLCConfirmation")
    self.speed_limit_confirmation_lower = self.speed_limit_confirmation and self.params.get_bool("SLCConfirmationLower")
    self.speed_limit_confirmation_higher = self.speed_limit_confirmation and self.params.get_bool("SLCConfirmationHigher")

def main():
  controls = Controls()
  controls.controlsd_thread()


if __name__ == "__main__":
  main()
