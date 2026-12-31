#include "selfdrive/ui/ui.h"

#include <algorithm>
#include <cassert>
#include <cmath>

#include <QtConcurrent>

#include "common/transformations/orientation.hpp"
#include "common/params.h"
#include "common/swaglog.h"
#include "common/util.h"
#include "common/watchdog.h"
#include "system/hardware/hw.h"
#define BACKLIGHT_DT 0.05
#define BACKLIGHT_TS 10.00

// Projects a point in car to space to the corresponding point in full frame
// image space.
static bool calib_frame_to_full_frame(const UIState *s, float in_x, float in_y, float in_z, QPointF *out) {
  const float margin = 500.0f;
  const QRectF clip_region{-margin, -margin, s->fb_w + 2 * margin, s->fb_h + 2 * margin};

  const vec3 pt = (vec3){{in_x, in_y, in_z}};
  const vec3 Ep = matvecmul3(s->scene.wide_cam ? s->scene.view_from_wide_calib : s->scene.view_from_calib, pt);
  const vec3 KEp = matvecmul3(s->scene.wide_cam ? ECAM_INTRINSIC_MATRIX : FCAM_INTRINSIC_MATRIX, Ep);

  // Project.
  QPointF point = s->car_space_transform.map(QPointF{KEp.v[0] / KEp.v[2], KEp.v[1] / KEp.v[2]});
  if (clip_region.contains(point)) {
    *out = point;
    return true;
  }
  return false;
}

int get_path_length_idx(const cereal::XYZTData::Reader &line, const float path_height) {
  const auto line_x = line.getX();
  int max_idx = 0;
  for (int i = 1; i < line_x.size() && line_x[i] <= path_height; ++i) {
    max_idx = i;
  }
  return max_idx;
}

void update_leads(UIState *s, const cereal::RadarState::Reader &radar_state, const cereal::XYZTData::Reader &line) {
  for (int i = 0; i < 2; ++i) {
    auto lead_data = (i == 0) ? radar_state.getLeadOne() : radar_state.getLeadTwo();
    if (lead_data.getStatus()) {
      float z = line.getZ()[get_path_length_idx(line, lead_data.getDRel())];
      calib_frame_to_full_frame(s, lead_data.getDRel(), -lead_data.getYRel(), z + 1.22, &s->scene.lead_vertices[i]);
    }
  }
}

void update_line_data(const UIState *s, const cereal::XYZTData::Reader &line,
                      float y_off, float z_off, QPolygonF *pvd, int max_idx, bool allow_invert=true) {
  const auto line_x = line.getX(), line_y = line.getY(), line_z = line.getZ();
  QPolygonF left_points, right_points;
  left_points.reserve(max_idx + 1);
  right_points.reserve(max_idx + 1);

  for (int i = 0; i <= max_idx; i++) {
    // highly negative x positions  are drawn above the frame and cause flickering, clip to zy plane of camera
    if (line_x[i] < 0) continue;
    QPointF left, right;
    bool l = calib_frame_to_full_frame(s, line_x[i], line_y[i] - y_off, line_z[i] + z_off, &left);
    bool r = calib_frame_to_full_frame(s, line_x[i], line_y[i] + y_off, line_z[i] + z_off, &right);
    if (l && r) {
      // For wider lines the drawn polygon will "invert" when going over a hill and cause artifacts
      if (!allow_invert && left_points.size() && left.y() > left_points.back().y()) {
        continue;
      }
      left_points.push_back(left);
      right_points.push_front(right);
    }
  }
  *pvd = left_points + right_points;
}

void update_model(UIState *s,
                  const cereal::ModelDataV2::Reader &model,
                  const cereal::UiPlan::Reader &plan) {
  UIScene &scene = s->scene;
  auto plan_position = plan.getPosition();
  if (plan_position.getX().size() < model.getPosition().getX().size()) {
    plan_position = model.getPosition();
  }
  float max_distance = scene.unlimited_road_ui_length ? *(plan_position.getX().end() - 1) :
                       std::clamp(*(plan_position.getX().end() - 1),
                                  MIN_DRAW_DISTANCE, MAX_DRAW_DISTANCE);

  // update lane lines
  const auto lane_lines = model.getLaneLines();
  const auto lane_line_probs = model.getLaneLineProbs();
  int max_idx = get_path_length_idx(lane_lines[0], max_distance);
  for (int i = 0; i < std::size(scene.lane_line_vertices); i++) {
    scene.lane_line_probs[i] = lane_line_probs[i];
    update_line_data(s, lane_lines[i], scene.model_ui ? scene.lane_line_width * scene.lane_line_probs[i] : 0.025 * scene.lane_line_probs[i], 0, &scene.lane_line_vertices[i], max_idx);
  }

  // update road edges
  const auto road_edges = model.getRoadEdges();
  const auto road_edge_stds = model.getRoadEdgeStds();
  for (int i = 0; i < std::size(scene.road_edge_vertices); i++) {
    scene.road_edge_stds[i] = road_edge_stds[i];
    update_line_data(s, road_edges[i], scene.model_ui ? scene.road_edge_width : 0.025, 0, &scene.road_edge_vertices[i], max_idx);
  }

  // update path
  float path;

  if (scene.dynamic_path_width) {
    float multiplier = scene.enabled ? 1.0f : scene.always_on_lateral_active ? 0.75f : 0.50f;
    path = scene.path_width * multiplier;
  } else {
    path = scene.path_width;
  }

  auto lead_one = (*s->sm)["radarState"].getRadarState().getLeadOne();
  if (lead_one.getStatus()) {
    const float lead_d = lead_one.getDRel() * 2.;
    max_distance = std::clamp((float)(lead_d - fmin(lead_d * 0.35, 10.)), 0.0f, max_distance);
  }
  max_idx = get_path_length_idx(plan_position, max_distance);
  update_line_data(s, plan_position, scene.model_ui ? path * (1 - scene.path_edge_width / 100) : 0.9, 1.22, &scene.track_vertices, max_idx, false);

  // Update path edges
  update_line_data(s, plan_position, scene.model_ui ? path : 0, 1.22, &scene.track_edge_vertices, max_idx, false);

  // Update adjacent paths
  for (int i = 4; i <= 5; i++) {
    update_line_data(s, lane_lines[i], scene.blind_spot_path ? (i == 4 ? scene.lane_width_left : scene.lane_width_right) / 2.0f : 0, 0, &scene.track_adjacent_vertices[i], max_idx);
  }

  // Smart Eco fork: Move Over / Ghost Lane held-spot path. Built from the lane lines (y + = right in this frame):
  // Move Over = lane center shifted by the held spot; Ghost Lane = the stand-in lane (on the line that stayed put, or the
  // remembered lane carried straight ahead), with its ghost lines drawn faint and dashed.
  scene.lane_hold_vertices.clear();
  scene.lane_gap_lines[0].clear();
  scene.lane_gap_lines[1].clear();
  if (scene.lane_hold_state != 0 && lane_lines.size() >= 3) {
    const auto lx = lane_lines[1].getX(), ly = lane_lines[1].getY(), lz = lane_lines[1].getZ();
    const auto ry = lane_lines[2].getY(), rz = lane_lines[2].getZ();
    const float half_w = 0.35f;
    QPolygonF left_pts, right_pts;
    for (int i = 0; i <= std::min<int>(max_idx, std::min<int>(lx.size(), ry.size()) - 1); i++) {
      if (lx[i] < 0) continue;
      float c;
      if (scene.lane_hold_state == 4) {   // Ghost Lane through a paint gap: the stand-in lane runs straight ahead
        c = scene.lane_hold_gap_left + scene.lane_hold_lane_width / 2.0f;
      } else if (scene.lane_hold_state == 3) {
        c = scene.lane_hold_steady_line == 1 ? ly[i] + scene.lane_hold_lane_width / 2.0f : ry[i] - scene.lane_hold_lane_width / 2.0f;
      } else {
        c = (ly[i] + ry[i]) / 2.0f;
      }
      c -= scene.lane_hold_offset;   // + offset = left of center = smaller y
      const float z = (lz[i] + rz[i]) / 2.0f;
      QPointF l_pt, r_pt;
      if (scene.lane_hold_state >= 3) {   // Ghost Lane: the ghost lines, faint and dashed
        QPointF gl, gr;
        float gy = scene.lane_hold_gap_left;
        if (scene.lane_hold_state == 3) gy = scene.lane_hold_steady_line == 1 ? ly[i] : ry[i] - scene.lane_hold_lane_width;
        if (calib_frame_to_full_frame(s, lx[i], gy, z, &gl) && calib_frame_to_full_frame(s, lx[i], gy + scene.lane_hold_lane_width, z, &gr)) {
          scene.lane_gap_lines[0].push_back(gl);
          scene.lane_gap_lines[1].push_back(gr);
        }
      }
      if (calib_frame_to_full_frame(s, lx[i], c - half_w, z, &l_pt) && calib_frame_to_full_frame(s, lx[i], c + half_w, z, &r_pt)) {
        if (left_pts.size() && l_pt.y() > left_pts.back().y()) continue;   // don't fold over at a hill crest
        left_pts.push_back(l_pt);
        right_pts.push_front(r_pt);
      }
    }
    scene.lane_hold_vertices = left_pts + right_pts;
  }
}

void update_dmonitoring(UIState *s, const cereal::DriverStateV2::Reader &driverstate, float dm_fade_state, bool is_rhd) {
  UIScene &scene = s->scene;
  const auto driver_orient = is_rhd ? driverstate.getRightDriverData().getFaceOrientation() : driverstate.getLeftDriverData().getFaceOrientation();
  for (int i = 0; i < std::size(scene.driver_pose_vals); i++) {
    float v_this = (i == 0 ? (driver_orient[i] < 0 ? 0.7 : 0.9) : 0.4) * driver_orient[i];
    scene.driver_pose_diff[i] = fabs(scene.driver_pose_vals[i] - v_this);
    scene.driver_pose_vals[i] = 0.8 * v_this + (1 - 0.8) * scene.driver_pose_vals[i];
    scene.driver_pose_sins[i] = sinf(scene.driver_pose_vals[i]*(1.0-dm_fade_state));
    scene.driver_pose_coss[i] = cosf(scene.driver_pose_vals[i]*(1.0-dm_fade_state));
  }

  const mat3 r_xyz = (mat3){{
    scene.driver_pose_coss[1]*scene.driver_pose_coss[2],
    scene.driver_pose_coss[1]*scene.driver_pose_sins[2],
    -scene.driver_pose_sins[1],

    -scene.driver_pose_sins[0]*scene.driver_pose_sins[1]*scene.driver_pose_coss[2] - scene.driver_pose_coss[0]*scene.driver_pose_sins[2],
    -scene.driver_pose_sins[0]*scene.driver_pose_sins[1]*scene.driver_pose_sins[2] + scene.driver_pose_coss[0]*scene.driver_pose_coss[2],
    -scene.driver_pose_sins[0]*scene.driver_pose_coss[1],

    scene.driver_pose_coss[0]*scene.driver_pose_sins[1]*scene.driver_pose_coss[2] - scene.driver_pose_sins[0]*scene.driver_pose_sins[2],
    scene.driver_pose_coss[0]*scene.driver_pose_sins[1]*scene.driver_pose_sins[2] + scene.driver_pose_sins[0]*scene.driver_pose_coss[2],
    scene.driver_pose_coss[0]*scene.driver_pose_coss[1],
  }};

  // transform vertices
  for (int kpi = 0; kpi < std::size(default_face_kpts_3d); kpi++) {
    vec3 kpt_this = default_face_kpts_3d[kpi];
    kpt_this = matvecmul3(r_xyz, kpt_this);
    scene.face_kpts_draw[kpi] = (vec3){{(float)kpt_this.v[0], (float)kpt_this.v[1], (float)(kpt_this.v[2] * (1.0-dm_fade_state) + 8 * dm_fade_state)}};
  }
}

static void update_sockets(UIState *s) {
  s->sm->update(0);
}

static void update_state(UIState *s) {
  SubMaster &sm = *(s->sm);
  UIScene &scene = s->scene;

  if (sm.updated("liveCalibration")) {
    auto live_calib = sm["liveCalibration"].getLiveCalibration();
    auto rpy_list = live_calib.getRpyCalib();
    auto wfde_list = live_calib.getWideFromDeviceEuler();
    Eigen::Vector3d rpy;
    Eigen::Vector3d wfde;
    if (rpy_list.size() == 3) rpy << rpy_list[0], rpy_list[1], rpy_list[2];
    if (wfde_list.size() == 3) wfde << wfde_list[0], wfde_list[1], wfde_list[2];
    Eigen::Matrix3d device_from_calib = euler2rot(rpy);
    Eigen::Matrix3d wide_from_device = euler2rot(wfde);
    Eigen::Matrix3d view_from_device;
    view_from_device << 0, 1, 0,
                        0, 0, 1,
                        1, 0, 0;
    Eigen::Matrix3d view_from_calib = view_from_device * device_from_calib;
    Eigen::Matrix3d view_from_wide_calib = view_from_device * wide_from_device * device_from_calib;
    for (int i = 0; i < 3; i++) {
      for (int j = 0; j < 3; j++) {
        scene.view_from_calib.v[i*3 + j] = view_from_calib(i, j);
        scene.view_from_wide_calib.v[i*3 + j] = view_from_wide_calib(i, j);
      }
    }
    scene.calibration_valid = live_calib.getCalStatus() == cereal::LiveCalibrationData::Status::CALIBRATED;
    scene.calibration_wide_valid = wfde_list.size() == 3;
  }
  if (sm.updated("pandaStates")) {
    auto pandaStates = sm["pandaStates"].getPandaStates();
    if (pandaStates.size() > 0) {
      scene.pandaType = pandaStates[0].getPandaType();

      if (scene.pandaType != cereal::PandaState::PandaType::UNKNOWN) {
        scene.ignition = false;
        for (const auto& pandaState : pandaStates) {
          scene.ignition |= pandaState.getIgnitionLine() || pandaState.getIgnitionCan();
        }
      }
    }
  } else if ((s->sm->frame - s->sm->rcv_frame("pandaStates")) > 5*UI_FREQ) {
    scene.pandaType = cereal::PandaState::PandaType::UNKNOWN;
  }
  if (sm.updated("carParams")) {
    scene.longitudinal_control = sm["carParams"].getCarParams().getOpenpilotLongitudinalControl();
  }
  if (sm.updated("carState")) {
    auto carState = sm["carState"].getCarState();
    if (scene.blind_spot_path || scene.custom_signals) {
      scene.blind_spot_left = carState.getLeftBlindspot();
      scene.blind_spot_right = carState.getRightBlindspot();
    }
    if (scene.custom_signals) {
      scene.turn_signal_left = carState.getLeftBlinker();
      scene.turn_signal_right = carState.getRightBlinker();
    }
    // FrogPilot reverse camera, or the Smart Eco Seatbelt Watch's first 10 s
    scene.show_driver_camera = (scene.driver_camera && carState.getGearShifter() == cereal::CarState::GearShifter::REVERSE) ||
                               scene.seatbelt_cam;
    if (scene.lead_info || scene.pedals_on_ui) {
      scene.acceleration = carState.getAEgo();
    }
    if (scene.pedals_on_ui) {
      scene.standstill = carState.getStandstill();
    }
    if (scene.rotating_wheel) {
      scene.steering_angle_deg = carState.getSteeringAngleDeg();
    }
    scene.parked = carState.getGearShifter() == cereal::CarState::GearShifter::PARK;
    scene.parking_brake = scene.parking_brake_reminder && carState.getParkingBrake() && carState.getStandstill();
  }
  if (sm.updated("controlsState")) {
    auto controlsState = sm["controlsState"].getControlsState();
    scene.enabled = controlsState.getEnabled();
    scene.experimental_mode = controlsState.getExperimentalMode();
  }
  if (sm.updated("driverMonitoringState")) {
    auto driverMonitoringState = sm["driverMonitoringState"].getDriverMonitoringState();
    scene.right_hand_drive = driverMonitoringState.getIsRHD();
  }
  if (sm.updated("frogpilotCarControl")) {
    auto frogpilotCarControl = sm["frogpilotCarControl"].getFrogpilotCarControl();
    if (scene.always_on_lateral) {
      scene.always_on_lateral_active = !scene.enabled && frogpilotCarControl.getAlwaysOnLateral();
    }
    if (scene.speed_limit_controller) {
      scene.speed_limit_changed = frogpilotCarControl.getSpeedLimitChanged();
    }
    scene.lane_hold_state = frogpilotCarControl.getLaneHoldState();
    scene.lane_hold_offset = frogpilotCarControl.getLaneHoldOffset();
    scene.lane_hold_left = frogpilotCarControl.getLaneHoldTimeLeft();
    scene.lane_hold_steady_line = frogpilotCarControl.getLaneHoldSteadyLine();
    scene.lane_hold_lane_width = frogpilotCarControl.getLaneHoldLaneWidth();
    scene.lane_hold_gap_left = frogpilotCarControl.getLaneHoldGapLeftLine();
  }
  if (sm.updated("smartEcoState")) {
    auto eco = sm["smartEcoState"].getSmartEcoState();
    scene.eco_score = eco.getEcoScore();
    scene.eco_trip_score = eco.getEcoTripScore();
    scene.eco_pace_range = eco.getPaceRangeMi();
    scene.eco_drive_kw = eco.getDriveKw();
    scene.eco_wheel_kw = eco.getWheelKw();
    scene.eco_power_kw = eco.getPowerKw();
    scene.eco_regen_frac = eco.getRegenFrac();
    scene.eco_brake_p = eco.getBrakePressure();
    scene.eco_regen_limited = eco.getRegenLimited();
    scene.eco_soc = scene.eco_battery ? eco.getBatteryPct() : -1.0f;
    scene.eco_miles_left = eco.getMilesLeft();
    scene.eco_climate = eco.getClimateMode();
    scene.eco_climate_level = eco.getClimateLevel();
    if (scene.eco_regen_frac > 0.08f || scene.eco_brake_p > 2.0f || scene.eco_regen_limited > 0) {
      scene.eco_coach_frame = sm.frame;  // keep the regen coach up ~2 s after braking ends
    }
  }
  if (sm.updated("carState")) {
    const float v_ego = sm["carState"].getCarState().getVEgo();
    scene.eco_v_ego = v_ego;
    scene.eco_stopped = v_ego < (scene.eco_stopped ? 0.9f : 0.3f);  // ~2 mph to wake, ~0.7 mph to sleep
  }
  scene.eco_alive = sm.alive("smartEcoState");

  // Smart Eco fork: Passing Boost blind-spot emergency, set by the planner; checked 5x a second
  static uint64_t pass_frame = 0;
  if (!scene.started) {
    scene.passing_alongside = false;
    scene.turn_signal_still_on = false;
    scene.high_beam_reminder = 0;
    scene.parking_brake = false;
    scene.outside_temp_known = false;
    scene.lane_hold_state = 0;
    scene.seatbelt_seats.clear();
    scene.seatbelt_cam = false;
  } else if (sm.frame - pass_frame >= UI_FREQ / 5) {
    pass_frame = sm.frame;
    Params mem("/dev/shm/params");
    scene.passing_alongside = mem.getBool("PassingAlongside");
    scene.turn_signal_still_on = mem.getBool("TurnSignalStillOn");
    const std::string hb = mem.get("HighBeamReminder");
    scene.high_beam_reminder = hb == "day" ? 1 : hb == "nudge" ? 2 : hb == "lead" ? 3 : 0;
    if (scene.outside_temp_ui) {
      scene.outside_temp_c = QString::fromStdString(mem.get("OutsideTempNow")).toFloat(&scene.outside_temp_known);
    } else {
      scene.outside_temp_known = false;
    }
    const QString sb = QString::fromStdString(mem.get("SeatbeltWatchStatus"));
    scene.seatbelt_seats = sb.size() > 1 ? sb.left(sb.size() - 1) : QString();
    scene.seatbelt_cam = sb.endsWith("1") && scene.seatbelt_style < 2;   // the full-screen styles (2-6) show no camera
  }

  // Smart Eco fork: smooth the eco bar numbers so they follow the pedal within a few seconds without jumping on every
  // wobble: motor output and regen ~0.5 s, efficiency and eco score ~4 s. What's shown refreshes twice a second.
  {
    constexpr float DT = 1.0f / UI_FREQ, K_FAST = DT / 2.0f, K_SLOW = DT / 4.0f;
    const float mph = sm["carState"].getCarState().getVEgo() * 2.23694f;
    const float kw = scene.eco_drive_kw > -900.0f ? scene.eco_drive_kw : 0.0f;
    if (scene.eco_score >= 0) {
      scene.eco_score_avg = scene.eco_score_avg < 0 ? scene.eco_score : scene.eco_score_avg + (scene.eco_score - scene.eco_score_avg) * K_SLOW;
    }
    // Motor output and the regen number show pure wheel power (motor torque x speed) when the car sends it;
    // efficiency keeps using drive power, which includes motor losses, so mi/kWh stays battery-side.
    const float wkw = scene.eco_wheel_kw > -900.0f ? scene.eco_wheel_kw : kw;
    scene.eco_kw_avg += (wkw - scene.eco_kw_avg) * (DT / 0.5f);   // motor output: ~0.5 s, as quick as the regen number
    // regen number: its own ~0.5 s average and 4 refreshes a second, so it shows up right after lifting off the pedal
    scene.eco_regen_avg += (std::max(-wkw, 0.0f) - scene.eco_regen_avg) * (DT / 0.5f);
    if (sm.frame - scene.eco_regen_frame >= UI_FREQ / 4) {
      scene.eco_regen_frame = sm.frame;
      scene.eco_regen_kw_shown = scene.eco_regen_avg;
      scene.eco_kw_shown = scene.eco_kw_avg;   // motor output refreshes with the regen number, 4x a second
    }
    scene.eco_mph_avg += (mph - scene.eco_mph_avg) * K_FAST;
    scene.eco_kw_avg_eff += (kw - scene.eco_kw_avg_eff) * K_SLOW;
    scene.eco_mph_avg_eff += (mph - scene.eco_mph_avg_eff) * K_SLOW;
    if (sm.frame - scene.eco_shown_frame >= UI_FREQ / 2) {
      scene.eco_shown_frame = sm.frame;
      scene.eco_score_shown = scene.eco_score_avg;
      // mi/kWh only makes sense while the motor is pulling; coasting/regen shows "--"
      scene.eco_eff_shown = (scene.eco_kw_avg_eff > 1.0f && scene.eco_mph_avg_eff > 3.0f)
                              ? std::min(scene.eco_mph_avg_eff / scene.eco_kw_avg_eff, 9.9f) : -1.0f;
    }
    if (sm.frame - scene.eco_params_frame >= UI_FREQ) {   // settings that can change while driving: once a second is plenty
      scene.eco_params_frame = sm.frame;
      scene.rain_mode = Params().getBool("RainMode");  // follows the button; resets when the comma starts
      scene.rain_auto = Params("/dev/shm/params").getBool("RainModeAuto");  // turned on by the wipers
      // Brake Clean: "car:4" or "you:4" (who does it, presses so far). Its note only shows until it gets going.
      Params mem("/dev/shm/params");
      const QString clean = QString::fromStdString(mem.get("BrakeClean"));
      scene.brake_clean = !clean.isEmpty();
      if (!scene.started || clean.isEmpty()) {
        scene.brake_clean_first = -1;
        scene.brake_clean_begun = false;
      } else {
        const int presses = clean.section(':', 1, 1).toInt();
        if (scene.brake_clean_first < 0) scene.brake_clean_first = presses;
        if (clean.startsWith("car") ? sm["controlsState"].getControlsState().getEnabled() : presses > scene.brake_clean_first) {
          scene.brake_clean_begun = true;
        }
      }
      QString note = QString::fromStdString(mem.get("TireNote"));
      if (note.isEmpty()) note = QString::fromStdString(mem.get("AutoTuneMsg"));
      if (note.isEmpty() && scene.brake_clean && !scene.brake_clean_begun) {
        note = clean.startsWith("car") ? QObject::tr("Brake clean in progress. Use autopilot to begin testing")
                                       : QObject::tr("Brake clean in progress. Use the brake pedal to begin");
      }
      scene.bottom_note = scene.started ? note : QString();
      scene.lane_offset_btns = Params().getBool("LaneOffsetButtons");
    }
  }
  if (sm.updated("frogpilotPlan")) {
    auto frogpilotPlan = sm["frogpilotPlan"].getFrogpilotPlan();
    if (scene.blind_spot_path) {
      scene.lane_width_left = frogpilotPlan.getLaneWidthLeft();
      scene.lane_width_right = frogpilotPlan.getLaneWidthRight();
    }
    if (scene.lead_info) {
      scene.desired_follow = frogpilotPlan.getDesiredFollowDistance();
      scene.obstacle_distance = frogpilotPlan.getSafeObstacleDistance();
      scene.obstacle_distance_stock = frogpilotPlan.getSafeObstacleDistanceStock();
      scene.stopped_equivalence = frogpilotPlan.getStoppedEquivalenceFactor();
    }
    if (scene.speed_limit_controller) {
      scene.speed_limit = frogpilotPlan.getSlcSpeedLimit();
      scene.speed_limit_offset = frogpilotPlan.getSlcSpeedLimitOffset();
      scene.speed_limit_overridden = frogpilotPlan.getSlcOverridden();
      scene.speed_limit_overridden_speed = frogpilotPlan.getSlcOverriddenSpeed();
      scene.unconfirmed_speed_limit = frogpilotPlan.getUnconfirmedSlcSpeedLimit();
    }
    scene.adjusted_cruise = frogpilotPlan.getAdjustedCruise();
    scene.vtsc_controlling_curve = frogpilotPlan.getVtscControllingCurve();
  }
  if (sm.updated("liveLocationKalman")) {
    auto liveLocationKalman = sm["liveLocationKalman"].getLiveLocationKalman();
    if (scene.compass || scene.road_name_ui) {
      auto orientation = liveLocationKalman.getCalibratedOrientationNED();
      scene.bearing_valid = orientation.getValid() && liveLocationKalman.getGpsOK();
      if (orientation.getValid()) {
        scene.bearing_deg = RAD2DEG(orientation.getValue()[2]);
      }
    }
  }
  if (sm.updated("wideRoadCameraState")) {
    auto cam_state = sm["wideRoadCameraState"].getWideRoadCameraState();
    float scale = (cam_state.getSensor() == cereal::FrameData::ImageSensor::AR0231) ? 6.0f : 1.0f;
    scene.light_sensor = std::max(100.0f - scale * cam_state.getExposureValPercent(), 0.0f);
  }
  scene.started = sm["deviceState"].getDeviceState().getStarted() && scene.ignition;

  // Smart Eco fork: light/dark for the High Beam Reminder - same light sensor and thresholds as Night Mode, but
  // works whether or not Night Mode is switched on. Shared with controls through IsDark (written only on change).
  {
    constexpr float DARK_ENTER = 97.0f, DARK_EXIT = 98.0f;
    static int dark_frames = 0;
    static bool dark = false, dark_written = false;
    if (scene.started) {
      const bool past = dark ? scene.light_sensor > DARK_EXIT : scene.light_sensor < DARK_ENTER;
      dark_frames = past ? dark_frames + 1 : 0;
      if (dark_frames > 10 * UI_FREQ) {
        dark = !dark;
        dark_frames = 0;
        dark_written = false;
      }
      if (!dark_written) {
        Params("/dev/shm/params").putBool("IsDark", dark);
        dark_written = true;
      }
    } else {
      dark_frames = 0;
    }
  }

  // Smart Eco fork: Night Mode from the camera light sensor (0 dark .. 100 bright).
  // Thresholds from the 2026-11-27 dusk drive (OX03C10): overcast daytime read ~98-99, the Bolt's own dash dimmed
  // around 96-98, full dusk was ~93. Needs 10 s past the threshold to switch either way so a tunnel, overpass or
  // passing headlights doesn't flicker it.
  {
    constexpr float NIGHT_ENTER = 97.0f, NIGHT_EXIT = 98.0f;
    static int night_frames = 0;
    if (scene.night_mode_enabled && scene.started) {
      const bool past = scene.night_mode ? scene.light_sensor > NIGHT_EXIT : scene.light_sensor < NIGHT_ENTER;
      night_frames = past ? night_frames + 1 : 0;
      if (night_frames > 10 * UI_FREQ) {
        scene.night_mode = !scene.night_mode;
        night_frames = 0;
      }
    } else {
      scene.night_mode = false;
      night_frames = 0;
    }
  }

  scene.world_objects_visible = scene.world_objects_visible ||
                                (scene.started &&
                                 sm.rcv_frame("liveCalibration") > scene.started_frame &&
                                 sm.rcv_frame("modelV2") > scene.started_frame &&
                                 sm.rcv_frame("uiPlan") > scene.started_frame);
}

void ui_update_params(UIState *s) {
  auto params = Params();
  s->scene.is_metric = params.getBool("IsMetric");
  s->scene.map_on_left = params.getBool("NavSettingLeftSide");
}

void ui_update_frogpilot_params(UIState *s) {
  ui_update_params(s);

  Params params = Params();
  UIScene &scene = s->scene;

  scene.always_on_lateral = params.getBool("AlwaysOnLateral");
  scene.hide_aol_status_bar = scene.always_on_lateral && params.getBool("HideAOLStatusBar");

  scene.camera_view = params.getInt("CameraView");
  scene.compass = params.getBool("Compass");

  scene.conditional_experimental = params.getBool("ConditionalExperimental");
  scene.conditional_speed = scene.conditional_experimental ? params.getInt("CESpeed") : 0;
  scene.conditional_speed_lead = scene.conditional_experimental ? params.getInt("CESpeedLead") : 0;
  scene.hide_cem_status_bar = scene.conditional_experimental && params.getBool("HideCEMStatusBar");

  bool custom_onroad_ui = params.getBool("CustomUI");
  scene.acceleration_path = custom_onroad_ui && params.getBool("AccelerationPath");
  scene.adjacent_path = custom_onroad_ui && params.getBool("AdjacentPath");
  scene.adjacent_path_metrics = scene.adjacent_path && params.getBool("AdjacentPathMetrics");
  scene.blind_spot_path = custom_onroad_ui && params.getBool("BlindSpotPath");
  scene.fps_counter = custom_onroad_ui && params.getBool("FPSCounter");
  scene.lead_info = custom_onroad_ui && params.getBool("LeadInfo");
  scene.use_si = scene.lead_info && params.getBool("UseSI");
  scene.pedals_on_ui = custom_onroad_ui && params.getBool("PedalsOnUI");
  scene.road_name_ui = custom_onroad_ui && params.getBool("RoadNameUI");
  scene.smart_eco_score_ui = params.getBool("SmartEcoCruise") && params.getBool("SmartEcoScoreUI");
  scene.eco_detail = params.getBool("SmartEcoScoreDetail");
  scene.eco_regen_coach = params.getBool("SmartEcoCruise") && params.getBool("SmartEcoRegenCoach");
  scene.outside_temp_ui = params.getBool("SmartEcoCruise") && params.getBool("SmartEcoOutsideTemp");
  scene.parking_brake_reminder = params.getBool("ParkingBrakeReminder");
  scene.eco_show_score = params.getBool("SmartEcoShowScore");
  scene.eco_show_motor = params.getBool("SmartEcoShowMotor");
  scene.eco_battery = params.getBool("SmartEcoCruise") && params.getBool("SmartEcoBattery");
  scene.eco_show_eff = params.getBool("SmartEcoShowEfficiency");

  bool custom_theme = params.getBool("CustomTheme");
  scene.custom_colors = custom_theme ? params.getInt("CustomColors") : 0;
  scene.custom_icons = custom_theme ? params.getInt("CustomIcons") : 0;
  scene.custom_signals = custom_theme ? params.getInt("CustomSignals") : 0;
  scene.holiday_themes = false;  // Smart Eco fork: holiday themes disabled; the driver's chosen theme always stays

  scene.disable_smoothing_mtsc = params.getBool("DisableMTSCSmoothing");
  scene.disable_smoothing_vtsc = params.getBool("DisableVTSCSmoothing");
  scene.driver_camera = params.getBool("DriverCamera");
  scene.seatbelt_style = params.getInt("SeatbeltStyle");
  scene.seatbelt_driver_name = QString::fromStdString(params.get("SeatbeltDriverName")).trimmed();
  scene.seatbelt_passenger_name = QString::fromStdString(params.get("SeatbeltPassengerName")).trimmed();
  if (scene.seatbelt_driver_name.isEmpty()) scene.seatbelt_driver_name = "Dave";
  if (scene.seatbelt_passenger_name.isEmpty()) scene.seatbelt_passenger_name = "unknown passenger";
  scene.experimental_mode_via_screen = params.getBool("ExperimentalModeViaScreen") && params.getBool("ExperimentalModeActivation");
  scene.fahrenheit = params.getBool("Fahrenheit");

  scene.model_ui = params.getBool("ModelUI");
  scene.dynamic_path_width = scene.model_ui && params.getBool("DynamicPathWidth");
  scene.hide_lead_marker = scene.model_ui && params.getBool("HideLeadMarker");
  scene.lane_line_width = params.getInt("LaneLinesWidth") * (scene.is_metric ? 1.0f : INCH_TO_CM) / 200.0f;
  scene.path_edge_width = params.getInt("PathEdgeWidth");
  scene.path_width = params.getInt("PathWidth") / 10.0f * (scene.is_metric ? 1.0f : FOOT_TO_METER) / 2.0f;
  scene.road_edge_width = params.getInt("RoadEdgesWidth") * (scene.is_metric ? 1.0f : INCH_TO_CM) / 200.0f;
  scene.unlimited_road_ui_length = scene.model_ui && params.getBool("UnlimitedLength");

  scene.numerical_temp = params.getBool("NumericalTemp");

  bool quality_of_life_controls = params.getBool("QOLControls");
  scene.reverse_cruise = quality_of_life_controls && params.getBool("ReverseCruise");
  scene.reverse_cruise_ui = scene.reverse_cruise && params.getBool("ReverseCruiseUI");

  bool quality_of_life_visuals = params.getBool("QOLVisuals");
  scene.full_map = quality_of_life_visuals && params.getBool("FullMap");
  scene.hide_speed = quality_of_life_visuals && params.getBool("HideSpeed");
  scene.hide_speed_ui = scene.hide_speed && params.getBool("HideSpeedUI");
  scene.map_style = quality_of_life_visuals ? params.getInt("MapStyle") : 0;
  scene.wheel_speed = quality_of_life_visuals && params.getBool("WheelSpeed");

  scene.personalities_via_screen = params.getBool("PersonalitiesViaScreen") && params.getBool("AdjustablePersonalities");
  scene.random_events = params.getBool("RandomEvents");
  scene.rotating_wheel = params.getBool("RotatingWheel");

  bool screen_management = params.getBool("ScreenManagement");
  bool hide_ui_elements = screen_management && params.getBool("HideUIElements");
  scene.hide_alerts = hide_ui_elements && params.getBool("HideAlerts");
  scene.hide_map_icon = hide_ui_elements && params.getBool("HideMapIcon");
  scene.hide_max_speed = hide_ui_elements && params.getBool("HideMaxSpeed");
  scene.screen_brightness = screen_management ? params.getInt("ScreenBrightness") : 101;
  scene.screen_brightness_onroad = screen_management ? params.getInt("ScreenBrightnessOnroad") : 101;
  scene.night_mode_enabled = params.getBool("NightMode");
  scene.night_brightness = std::clamp(params.getInt("NightBrightness"), 1, 100);
  scene.screen_recorder = screen_management && params.getBool("ScreenRecorder");
  scene.screen_timeout = screen_management ? params.getInt("ScreenTimeout") : 30;
  scene.screen_timeout_onroad = screen_management ? params.getInt("ScreenTimeoutOnroad") : 10;
  scene.standby_mode = screen_management && params.getBool("StandbyMode");

  scene.speed_limit_controller = params.getBool("SpeedLimitController");
  scene.show_slc_offset = scene.speed_limit_controller && params.getBool("ShowSLCOffset");
  scene.show_slc_offset_ui = scene.speed_limit_controller && params.getBool("ShowSLCOffsetUI");
  scene.use_vienna_slc_sign = scene.speed_limit_controller && params.getBool("UseVienna");

  scene.wheel_icon = params.getInt("WheelIcon");
}

void UIState::updateStatus() {
  if (scene.started && sm->updated("controlsState")) {
    auto controls_state = (*sm)["controlsState"].getControlsState();
    auto state = controls_state.getState();
    if (state == cereal::ControlsState::OpenpilotState::PRE_ENABLED || state == cereal::ControlsState::OpenpilotState::OVERRIDING) {
      status = STATUS_OVERRIDE;
    } else if (scene.always_on_lateral_active) {
      status = STATUS_LATERAL_ACTIVE;
    } else {
      status = controls_state.getEnabled() ? STATUS_ENGAGED : STATUS_DISENGAGED;
    }

    // Trigger standby mode on alerts and status changes
    scene.active_alert = controls_state.getAlertStatus() != cereal::ControlsState::AlertStatus::NORMAL;
    scene.status_changed = status != previous_status;

    previous_status = status;
  }

  // Handle onroad/offroad transition
  if (scene.started != started_prev || sm->frame == 1) {
    if (scene.started) {
      status = STATUS_DISENGAGED;
      scene.started_frame = sm->frame;
    }
    started_prev = scene.started;
    scene.world_objects_visible = false;
    emit offroadTransition(!scene.started);
    wifi->setTetheringEnabled(scene.started && scene.tethering_enabled);
  }
}

UIState::UIState(QObject *parent) : QObject(parent) {
  sm = std::make_unique<SubMaster, const std::initializer_list<const char *>>({
    "modelV2", "controlsState", "liveCalibration", "radarState", "deviceState",
    "pandaStates", "carParams", "driverMonitoringState", "carState", "liveLocationKalman", "driverStateV2",
    "wideRoadCameraState", "managerState", "navInstruction", "navRoute", "uiPlan",
    "frogpilotCarControl", "frogpilotDeviceState", "frogpilotPlan", "smartEcoState",
  });

  Params params;
  language = QString::fromStdString(params.get("LanguageSetting"));
  auto prime_value = params.get("PrimeType");
  if (!prime_value.empty()) {
    prime_type = static_cast<PrimeType>(std::atoi(prime_value.c_str()));
  }

  // update timer
  timer = new QTimer(this);
  QObject::connect(timer, &QTimer::timeout, this, &UIState::update);
  timer->start(1000 / UI_FREQ);

  wifi = new WifiManager(this);

  ui_update_frogpilot_params(this);
}

void UIState::update() {
  update_sockets(this);
  update_state(this);
  updateStatus();

  if (sm->frame % UI_FREQ == 0) {
    watchdog_kick(nanos_since_boot());
  }
  emit uiUpdate(*this);

  // Update FrogPilot variables when they are changed
  Params paramsMemory{"/dev/shm/params"};
  if (paramsMemory.getBool("FrogPilotTogglesUpdated")) {
    std::thread updateFrogPilotParams(ui_update_frogpilot_params, this);
    updateFrogPilotParams.detach();
  }

  // FrogPilot live variables that need to be constantly checked
  scene.conditional_status = scene.conditional_experimental ? paramsMemory.getInt("CEStatus") : 0;
  scene.current_holiday_theme = scene.holiday_themes ? paramsMemory.getInt("CurrentHolidayTheme") : 0;
  scene.current_random_event = scene.random_events ? paramsMemory.getInt("CurrentRandomEvent") : 0;
}

void UIState::setPrimeType(PrimeType type) {
  if (type != prime_type) {
    bool prev_prime = hasPrime();

    prime_type = type;
    Params().put("PrimeType", std::to_string(prime_type));
    emit primeTypeChanged(prime_type);

    bool prime = hasPrime();
    if (prev_prime != prime) {
      emit primeChanged(prime);
    }
  }
}

Device::Device(QObject *parent) : brightness_filter(BACKLIGHT_OFFROAD, BACKLIGHT_TS, BACKLIGHT_DT), QObject(parent) {
  setAwake(true);
  resetInteractiveTimeout();

  QObject::connect(uiState(), &UIState::uiUpdate, this, &Device::update);
}

void Device::update(const UIState &s) {
  updateBrightness(s);
  updateWakefulness(s);
}

void Device::setAwake(bool on) {
  if (on != awake) {
    awake = on;
    Hardware::set_display_power(awake);
    LOGD("setting display power %d", awake);
    emit displayPowerChanged(awake);
  }
}

void Device::resetInteractiveTimeout(int timeout, int timeout_onroad) {
  if (timeout == -1) {
    timeout = (ignition_on ? 10 : 30);
  } else {
    timeout = (ignition_on ? timeout_onroad : timeout);
  }
  interactive_timeout = timeout * UI_FREQ;
}

void Device::updateBrightness(const UIState &s) {
  float clipped_brightness = offroad_brightness;
  if (s.scene.started) {
    clipped_brightness = s.scene.light_sensor;

    // CIE 1931 - https://www.photonstophotos.net/GeneralTopics/Exposure/Psychometric_Lightness_and_Gamma.htm
    if (clipped_brightness <= 8) {
      clipped_brightness = (clipped_brightness / 903.3);
    } else {
      clipped_brightness = std::pow((clipped_brightness + 16.0) / 116.0, 3.0);
    }

    // Scale back to 10% to 100%
    clipped_brightness = std::clamp(100.0f * clipped_brightness, 10.0f, 100.0f);

    // Smart Eco fork: Night Mode uses the driver's night brightness instead
    if (s.scene.night_mode) {
      clipped_brightness = s.scene.night_brightness;
    }
  }

  int brightness = brightness_filter.update(clipped_brightness);
  if (!awake) {
    brightness = 0;
  } else if (s.scene.started && s.scene.screen_brightness_onroad != 101) {
    // Bring the screen brightness up to 5% upon screen tap
    brightness = interactive_timeout > 0 ? fmax(5, s.scene.screen_brightness_onroad) : s.scene.screen_brightness_onroad;
  } else if (s.scene.screen_brightness != 101) {
    brightness = fmax(5, s.scene.screen_brightness);
  }

  if (brightness != last_brightness) {
    if (!brightness_future.isRunning()) {
      brightness_future = QtConcurrent::run(Hardware::set_brightness, brightness);
      last_brightness = brightness;
    }
  }
}

void Device::updateWakefulness(const UIState &s) {
  bool ignition_state_changed = s.scene.ignition != ignition_on;
  ignition_on = s.scene.ignition;

  if (ignition_on && s.scene.standby_mode) {
    if (s.scene.active_alert || s.scene.speed_limit_changed || s.scene.status_changed) {
      resetInteractiveTimeout(s.scene.screen_timeout, s.scene.screen_timeout_onroad);
    }
  }

  if (ignition_state_changed) {
    // Instantly turn off the screen if the onroad brightness is set to 0%
    if (ignition_on && s.scene.screen_brightness_onroad == 0 && !s.scene.standby_mode) {
      resetInteractiveTimeout(0, 0);
    } else {
      resetInteractiveTimeout(s.scene.screen_timeout, s.scene.screen_timeout_onroad);
    }
  } else if (interactive_timeout > 0 && --interactive_timeout == 0) {
    emit interactiveTimeout();
  }

  if (s.scene.screen_brightness_onroad != 0) {
    setAwake(s.scene.ignition || interactive_timeout > 0);
  } else {
    setAwake(interactive_timeout > 0);
  }
}

UIState *uiState() {
  static UIState ui_state;
  return &ui_state;
}

Device *device() {
  static Device _device;
  return &_device;
}
