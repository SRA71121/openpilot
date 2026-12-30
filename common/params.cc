#include "common/params.h"

#include <dirent.h>
#include <sys/file.h>

#include <algorithm>
#include <cassert>
#include <csignal>
#include <unordered_map>

#include "common/queue.h"
#include "common/swaglog.h"
#include "common/util.h"
#include "system/hardware/hw.h"

namespace {

volatile sig_atomic_t params_do_exit = 0;
void params_sig_handler(int signal) {
  params_do_exit = 1;
}

int fsync_dir(const std::string &path) {
  int result = -1;
  int fd = HANDLE_EINTR(open(path.c_str(), O_RDONLY, 0755));
  if (fd >= 0) {
    result = fsync(fd);
    close(fd);
  }
  return result;
}

bool create_params_path(const std::string &param_path, const std::string &key_path) {
  // Make sure params path exists
  if (!util::file_exists(param_path) && !util::create_directories(param_path, 0775)) {
    return false;
  }

  // See if the symlink exists, otherwise create it
  if (!util::file_exists(key_path)) {
    // 1) Create temp folder
    // 2) Symlink it to temp link
    // 3) Move symlink to <params>/d

    std::string tmp_path = param_path + "/.tmp_XXXXXX";
    // this should be OK since mkdtemp just replaces characters in place
    char *tmp_dir = mkdtemp((char *)tmp_path.c_str());
    if (tmp_dir == NULL) {
      return false;
    }

    std::string link_path = std::string(tmp_dir) + ".link";
    if (symlink(tmp_dir, link_path.c_str()) != 0) {
      return false;
    }

    // don't return false if it has been created by other
    if (rename(link_path.c_str(), key_path.c_str()) != 0 && errno != EEXIST) {
      return false;
    }
  }

  return true;
}

std::string ensure_params_path(const std::string &prefix, const std::string &path = {}) {
  std::string params_path = path.empty() ? Path::params() : path;
  if (!create_params_path(params_path, params_path + prefix)) {
    throw std::runtime_error(util::string_format(
        "Failed to ensure params path, errno=%d, path=%s, param_prefix=%s",
        errno, params_path.c_str(), prefix.c_str()));
  }
  return params_path;
}

class FileLock {
public:
  FileLock(const std::string &fn) {
    fd_ = HANDLE_EINTR(open(fn.c_str(), O_CREAT, 0775));
    if (fd_ < 0 || HANDLE_EINTR(flock(fd_, LOCK_EX)) < 0) {
      LOGE("Failed to lock file %s, errno=%d", fn.c_str(), errno);
    }
  }
  ~FileLock() { close(fd_); }

private:
  int fd_ = -1;
};

std::unordered_map<std::string, uint32_t> keys = {
    {"AccessToken", CLEAR_ON_MANAGER_START | DONT_LOG},
    {"ApiCache_Device", PERSISTENT},
    {"ApiCache_NavDestinations", PERSISTENT},
    {"AssistNowToken", PERSISTENT},
    {"AthenadPid", PERSISTENT},
    {"AthenadUploadQueue", PERSISTENT},
    {"AthenadRecentlyViewedRoutes", PERSISTENT},
    {"BootCount", PERSISTENT},
    {"CalibrationParams", PERSISTENT},
    {"CameraDebugExpGain", CLEAR_ON_MANAGER_START},
    {"CameraDebugExpTime", CLEAR_ON_MANAGER_START},
    {"CarBatteryCapacity", PERSISTENT},
    {"CarParams", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"CarParamsCache", CLEAR_ON_MANAGER_START},
    {"CarParamsPersistent", PERSISTENT},
    {"CarParamsPrevRoute", PERSISTENT},
    {"CarVin", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"CompletedTrainingVersion", PERSISTENT},
    {"ControlsReady", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"CurrentBootlog", PERSISTENT},
    {"CurrentRoute", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"DisableLogging", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"DisablePowerDown", PERSISTENT},
    {"DisableUpdates", PERSISTENT},
    {"DisengageOnAccelerator", PERSISTENT},
    {"DmModelInitialized", CLEAR_ON_ONROAD_TRANSITION},
    {"DongleId", PERSISTENT},
    {"DoReboot", CLEAR_ON_MANAGER_START},
    {"DoShutdown", CLEAR_ON_MANAGER_START},
    {"DoUninstall", CLEAR_ON_MANAGER_START},
    {"ExperimentalLongitudinalEnabled", PERSISTENT | DEVELOPMENT_ONLY},
    {"ExperimentalMode", PERSISTENT},
    {"ExperimentalModeConfirmed", PERSISTENT},
    {"FirmwareQueryDone", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"ForcePowerDown", PERSISTENT},
    {"GitBranch", PERSISTENT},
    {"GitCommit", PERSISTENT},
    {"GitCommitDate", PERSISTENT},
    {"GitDiff", PERSISTENT},
    {"GithubSshKeys", PERSISTENT},
    {"GithubUsername", PERSISTENT},
    {"GitRemote", PERSISTENT},
    {"GsmApn", PERSISTENT},
    {"GsmMetered", PERSISTENT},
    {"GsmRoaming", PERSISTENT},
    {"HardwareSerial", PERSISTENT},
    {"HasAcceptedTerms", PERSISTENT},
    {"IMEI", PERSISTENT},
    {"InstallDate", PERSISTENT},
    {"IsDriverViewEnabled", CLEAR_ON_MANAGER_START},
    {"IsEngaged", PERSISTENT},
    {"IsLdwEnabled", PERSISTENT},
    {"IsMetric", PERSISTENT},
    {"IsOffroad", CLEAR_ON_MANAGER_START},
    {"IsOnroad", PERSISTENT},
    {"IsRhdDetected", PERSISTENT},
    {"IsReleaseBranch", CLEAR_ON_MANAGER_START},
    {"IsTakingSnapshot", CLEAR_ON_MANAGER_START},
    {"IsTestedBranch", CLEAR_ON_MANAGER_START},
    {"JoystickDebugMode", CLEAR_ON_MANAGER_START | CLEAR_ON_OFFROAD_TRANSITION},
    {"LanguageSetting", PERSISTENT},
    {"LastAthenaPingTime", CLEAR_ON_MANAGER_START},
    {"LastGPSPosition", PERSISTENT},
    {"LastManagerExitReason", CLEAR_ON_MANAGER_START},
    {"LastOffroadStatusPacket", CLEAR_ON_MANAGER_START | CLEAR_ON_OFFROAD_TRANSITION},
    {"LastPowerDropDetected", CLEAR_ON_MANAGER_START},
    {"LastUpdateException", CLEAR_ON_MANAGER_START},
    {"LastUpdateTime", PERSISTENT},
    {"LiveParameters", PERSISTENT},
    {"LiveTorqueParameters", PERSISTENT | DONT_LOG},
    {"LongitudinalPersonality", PERSISTENT},
    {"NavDestination", CLEAR_ON_MANAGER_START | CLEAR_ON_OFFROAD_TRANSITION},
    {"NavDestinationWaypoints", CLEAR_ON_MANAGER_START | CLEAR_ON_OFFROAD_TRANSITION},
    {"NavPastDestinations", PERSISTENT},
    {"NavSettingLeftSide", PERSISTENT},
    {"NavSettingTime24h", PERSISTENT},
    {"NetworkMetered", PERSISTENT},
    {"ObdMultiplexingChanged", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"ObdMultiplexingEnabled", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"Offroad_BadNvme", CLEAR_ON_MANAGER_START},
    {"Offroad_CarUnrecognized", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"Offroad_ConnectivityNeeded", CLEAR_ON_MANAGER_START},
    {"Offroad_ConnectivityNeededPrompt", CLEAR_ON_MANAGER_START},
    {"Offroad_InvalidTime", CLEAR_ON_MANAGER_START},
    {"Offroad_IsTakingSnapshot", CLEAR_ON_MANAGER_START},
    {"Offroad_NeosUpdate", CLEAR_ON_MANAGER_START},
    {"Offroad_NoFirmware", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"Offroad_Recalibration", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"Offroad_StorageMissing", CLEAR_ON_MANAGER_START},
    {"Offroad_TemperatureTooHigh", CLEAR_ON_MANAGER_START},
    {"Offroad_SmartEco12VLow", CLEAR_ON_MANAGER_START},
    {"Offroad_SmartEco12VRepeat", CLEAR_ON_MANAGER_START},
    {"Offroad_SmartEco12VCold", CLEAR_ON_MANAGER_START},
    {"Offroad_SmartEco12VDrain", CLEAR_ON_MANAGER_START},
    {"Offroad_Rest12VDue", CLEAR_ON_MANAGER_START},
    {"Offroad_Rest12VWatch", CLEAR_ON_MANAGER_START},
    {"Offroad_Rest12VLoadTest", CLEAR_ON_MANAGER_START},
    {"Offroad_Rest12VRecharge", CLEAR_ON_MANAGER_START},
    {"Offroad_Rest12VChargeTonight", CLEAR_ON_MANAGER_START},
    {"Rest12VArm", PERSISTENT},
    {"Rest12VStatus", PERSISTENT},
    {"Rest12VMeaning", PERSISTENT},
    {"Rest12VColor", PERSISTENT},
    {"Rest12VDue", PERSISTENT},
    {"Rest12VDueSoon", PERSISTENT},
    {"Rest12VWarmRecheck", CLEAR_ON_MANAGER_START},
    {"Rest12VChargePromptDay", PERSISTENT},
    {"Rest12VLastCharge", PERSISTENT},
    {"Rest12VPromptWhen", PERSISTENT},
    {"Rest12VPromptDay", PERSISTENT},
    {"Rest12VConfirm", PERSISTENT},
    {"SmartEco12VDrain", PERSISTENT},
    {"SmartEco12VInstallRequest", PERSISTENT},
    {"SmartEco12VHold", CLEAR_ON_MANAGER_START},
    {"SmartEco12VStatus", PERSISTENT},
    {"SmartEco12VBanner", PERSISTENT},
    {"SmartEco12VBannerSeen", PERSISTENT},
    {"MaintEnabled", PERSISTENT},
    {"MaintTireRotOn", PERSISTENT},
    {"MaintAfterRotOn", PERSISTENT},
    {"MaintPressureOn", PERSISTENT},
    {"MaintMonthlyOn", PERSISTENT},
    {"MaintCabinOn", PERSISTENT},
    {"MaintBrakeFluidOn", PERSISTENT},
    {"MaintWipersOn", PERSISTENT},
    {"MaintKitOn", PERSISTENT},
    {"MaintBrakeCleanOn", PERSISTENT},
    {"MaintBrakeCleanMonths", PERSISTENT},
    {"MaintTireRotInterval", PERSISTENT},
    {"MaintPressureWeeks", PERSISTENT},
    {"MaintCabinInterval", PERSISTENT},
    {"MaintBrakeFluidYears", PERSISTENT},
    {"MaintWipersMonths", PERSISTENT},
    {"MaintWindshieldOn", PERSISTENT},
    {"MaintWindshieldMonths", PERSISTENT},
    {"WindshieldHazy", PERSISTENT},
    {"WindshieldCleanedDay", PERSISTENT},
    {"MaintLugTorque", PERSISTENT},
    {"MaintPressureTarget", PERSISTENT},
    {"MaintTireMaxPsi", PERSISTENT},
    {"MaintPlacardPsi", PERSISTENT},
    {"MaintAbovePlacardAck", PERSISTENT},
    {"MaintTireBrand", PERSISTENT},
    {"MaintTireModel", PERSISTENT},
    {"MaintTireSize", PERSISTENT},
    {"MaintState", PERSISTENT},
    {"MaintTireRotCustom", PERSISTENT},
    {"MaintCabinCustom", PERSISTENT},
    {"MaintAction", CLEAR_ON_MANAGER_START},
    {"MaintReminders", CLEAR_ON_MANAGER_START},
    {"MaintStatus", CLEAR_ON_MANAGER_START},
    {"OutsideTempLast", PERSISTENT},
    {"CarOdometer", PERSISTENT},
    {"OutsideTempC", CLEAR_ON_MANAGER_START},
    {"OutsideTempNow", CLEAR_ON_MANAGER_START},
    {"PhoneNotify", PERSISTENT},
    {"PhoneNotifyChannel", PERSISTENT},
    {"PhoneNotifyTest", CLEAR_ON_MANAGER_START},
    {"PhoneNotifyStatus", CLEAR_ON_MANAGER_START},
    {"PhoneNotifySendGuide", CLEAR_ON_MANAGER_START},
    {"BatteryGuideChargingText", CLEAR_ON_MANAGER_START},
    {"BatteryGuideLoadTestText", CLEAR_ON_MANAGER_START},
    {"Offroad_UnofficialHardware", CLEAR_ON_MANAGER_START},
    {"Offroad_UpdateFailed", CLEAR_ON_MANAGER_START},
    {"OpenpilotEnabledToggle", PERSISTENT},
    {"PandaHeartbeatLost", CLEAR_ON_MANAGER_START | CLEAR_ON_OFFROAD_TRANSITION},
    {"PandaSomResetTriggered", CLEAR_ON_MANAGER_START | CLEAR_ON_OFFROAD_TRANSITION},
    {"PandaSignatures", CLEAR_ON_MANAGER_START},
    {"PrimeType", PERSISTENT},
    {"RecordFront", PERSISTENT},
    {"RecordFrontLock", PERSISTENT},  // for the internal fleet
    {"ReplayControlsState", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"SnoozeUpdate", CLEAR_ON_MANAGER_START | CLEAR_ON_OFFROAD_TRANSITION},
    {"SshEnabled", PERSISTENT},
    {"TermsVersion", PERSISTENT},
    {"Timezone", PERSISTENT},
    {"TrainingVersion", PERSISTENT},
    {"UbloxAvailable", PERSISTENT},
    {"UpdateAvailable", CLEAR_ON_MANAGER_START | CLEAR_ON_ONROAD_TRANSITION},
    {"UpdateFailedCount", CLEAR_ON_MANAGER_START},
    {"UpdaterAvailableBranches", PERSISTENT},
    {"UpdaterCurrentDescription", CLEAR_ON_MANAGER_START},
    {"UpdaterCurrentReleaseNotes", CLEAR_ON_MANAGER_START},
    {"UpdaterFetchAvailable", CLEAR_ON_MANAGER_START},
    {"UpdaterNewDescription", CLEAR_ON_MANAGER_START},
    {"UpdaterNewReleaseNotes", CLEAR_ON_MANAGER_START},
    {"UpdaterState", CLEAR_ON_MANAGER_START},
    {"UpdaterTargetBranch", CLEAR_ON_MANAGER_START},
    {"UpdaterLastFetchTime", PERSISTENT},
    {"Version", PERSISTENT},
    {"VisionRadarToggle", PERSISTENT},

    // FrogPilot parameters
    {"AccelerationPath", PERSISTENT},
    {"AccelerationProfile", PERSISTENT},
    {"SmartEcoCruise", PERSISTENT},
    {"Battery12VMonitor", PERSISTENT},
    {"Battery12VType", PERSISTENT},
    {"Battery12VCorrection", PERSISTENT},
    {"Battery12VMeter", CLEAR_ON_MANAGER_START},
    {"Battery12VLive", CLEAR_ON_MANAGER_START},
    {"CameraAutoExposure", PERSISTENT},
    {"CameraSensor", PERSISTENT},
    {"CarCodesRequest", PERSISTENT},
    {"CarCodesSummary", PERSISTENT},
    {"CarCodesReport", PERSISTENT},
    {"PackTestRequest", PERSISTENT},
    {"PackTestReport", PERSISTENT},
    {"ListenTestReport", PERSISTENT},
    {"ListenTestRequest", CLEAR_ON_MANAGER_START},
    {"ObdListen", CLEAR_ON_MANAGER_START},
    {"FollowWarning", PERSISTENT},
    {"FollowWarningGap", PERSISTENT},
    {"FollowWarningRedGap", PERSISTENT},
    {"FollowWarningSpeed", PERSISTENT},
    {"SmartEco12VWarn", PERSISTENT},
    {"SmartEcoGlide", PERSISTENT},
    {"SmartEcoGlideBand", PERSISTENT},
    {"SmartEcoLimiter", PERSISTENT},
    {"SmartEcoSagBand", PERSISTENT},
    {"SmartEcoScoreUI", PERSISTENT},
    {"SmartEcoScoreDetail", PERSISTENT},
    {"SmartEcoRegenCoach", PERSISTENT},
    {"SmartEcoShowScore", PERSISTENT},
    {"SmartEcoShowMotor", PERSISTENT},
    {"SmartEcoBattery", PERSISTENT},
    {"SmartEcoOutsideTemp", PERSISTENT},
    {"SmartEcoShowEfficiency", PERSISTENT},
    {"SmartEcoShowBattery", PERSISTENT},
    {"SmartEcoRegenCurves", PERSISTENT},
    {"SmartEcoSmoothFollow", PERSISTENT},
    {"SmartEcoPassingBoost", PERSISTENT},
    {"SmartEcoPassingBoostKw", PERSISTENT},
    {"SmartEcoB1Min", PERSISTENT},
    {"SmartEcoB1Max", PERSISTENT},
    {"SmartEcoB2Min", PERSISTENT},
    {"SmartEcoB2Max", PERSISTENT},
    {"SmartEcoB3Min", PERSISTENT},
    {"SmartEcoB3Max", PERSISTENT},
    {"SmartEcoB4Min", PERSISTENT},
    {"SmartEcoB4Max", PERSISTENT},
    {"SmartEcoB5Min", PERSISTENT},
    {"SmartEcoB5Max", PERSISTENT},
    {"SmartEcoModel", PERSISTENT},
    {"SmartEcoOnroadUI", PERSISTENT},
    {"SmartEcoProfiles", PERSISTENT},
    {"AdjacentPath", PERSISTENT},
    {"AdjacentPathMetrics", PERSISTENT},
    {"AdjustablePersonalities", PERSISTENT},
    {"AggressiveAcceleration", PERSISTENT},
    {"AggressiveFollow", PERSISTENT},
    {"AggressiveJerk", PERSISTENT},
    {"AlertVolumeControl", PERSISTENT},
    {"AlwaysOnLateral", PERSISTENT},
    {"AlwaysOnLateralMain", PERSISTENT},
    {"AMapKey1", PERSISTENT},
    {"AMapKey2", PERSISTENT},
    {"ApiCache_DriveStats", PERSISTENT},
    {"BlindSpotPath", PERSISTENT},
    {"CameraFPS", PERSISTENT},
    {"CameraView", PERSISTENT},
    {"CarMake", PERSISTENT},
    {"CarModel", PERSISTENT},
    {"CarSpeedLimit", PERSISTENT},
    {"CECurves", PERSISTENT},
    {"CECurvesLead", PERSISTENT},
    {"CENavigation", PERSISTENT},
    {"CENavigationIntersections", PERSISTENT},
    {"CENavigationLead", PERSISTENT},
    {"CENavigationTurns", PERSISTENT},
    {"CESignal", PERSISTENT},
    {"CESlowerLead", PERSISTENT},
    {"CESpeed", PERSISTENT},
    {"CESpeedLead", PERSISTENT},
    {"CEStatus", PERSISTENT},
    {"CEStopLights", PERSISTENT},
    {"CEStopLightsLead", PERSISTENT},
    {"Compass", PERSISTENT},
    {"ConditionalExperimental", PERSISTENT},
    {"CrosstrekTorque", PERSISTENT},
    {"CurrentHolidayTheme", PERSISTENT},
    {"CurrentRandomEvent", PERSISTENT},
    {"CurveSensitivity", PERSISTENT},
    {"CustomAlerts", PERSISTENT},
    {"CustomColors", PERSISTENT},
    {"CustomIcons", PERSISTENT},
    {"CustomPersonalities", PERSISTENT},
    {"CustomUI", PERSISTENT},
    {"CustomSignals", PERSISTENT},
    {"CustomSounds", PERSISTENT},
    {"CustomTheme", PERSISTENT},
    {"CydiaTune", PERSISTENT},
    {"DecelerationProfile", PERSISTENT},
    {"DeviceShutdown", PERSISTENT},
    {"DisableMTSCSmoothing", PERSISTENT},
    {"DisableOnroadUploads", PERSISTENT},
    {"DisableVTSCSmoothing", PERSISTENT},
    {"DisengageVolume", PERSISTENT},
    {"DragonPilotTune", PERSISTENT},
    {"DriverCamera", PERSISTENT},
    {"DriveStats", PERSISTENT},
    {"DynamicPathWidth", PERSISTENT},
    {"EngageVolume", PERSISTENT},
    {"EVTable", PERSISTENT},
    {"ExperimentalModeActivation", PERSISTENT},
    {"ExperimentalModeViaDistance", PERSISTENT},
    {"ExperimentalModeViaLKAS", PERSISTENT},
    {"ExperimentalModeViaScreen", PERSISTENT},
    {"Fahrenheit", PERSISTENT},
    {"FireTheBabysitter", PERSISTENT},
    {"ForceAutoTune", PERSISTENT},
    {"ForceFingerprint", PERSISTENT},
    {"ForceMPHDashboard", PERSISTENT},
    {"FPSCounter", PERSISTENT},
    {"FrogPilotDrives", PERSISTENT},
    {"FrogPilotKilometers", PERSISTENT},
    {"FrogPilotMinutes", PERSISTENT},
    {"FrogPilotTogglesUpdated", PERSISTENT},
    {"FrogsGoMoo", PERSISTENT},
    {"FrogsGoMooTune", PERSISTENT},
    {"FullMap", PERSISTENT},
    {"GasRegenCmd", PERSISTENT},
    {"GMapKey", PERSISTENT},
    {"GoatScream", PERSISTENT},
    {"GreenLightAlert", PERSISTENT},
    {"HideAlerts", PERSISTENT},
    {"HideAOLStatusBar", PERSISTENT},
    {"HideCEMStatusBar", PERSISTENT},
    {"HideLeadMarker", PERSISTENT},
    {"HideMapIcon", PERSISTENT},
    {"HideMaxSpeed", PERSISTENT},
    {"HideSpeed", PERSISTENT},
    {"HideSpeedUI", PERSISTENT},
    {"HideUIElements", PERSISTENT},
    {"HigherBitrate", PERSISTENT},
    {"HolidayThemes", PERSISTENT},
    {"LaneChangeTime", PERSISTENT},
    {"LaneDetection", PERSISTENT},
    {"LaneDetectionWidth", PERSISTENT},
    {"LaneLinesWidth", PERSISTENT},
    {"LastMapsUpdate", PERSISTENT},
    {"LateralTune", PERSISTENT},
    {"LeadDepartingAlert", PERSISTENT},
    {"LeadInfo", PERSISTENT},
    {"LockDoors", PERSISTENT},
    {"LongitudinalTune", PERSISTENT},
    {"LongPitch", PERSISTENT},
    {"LoudBlindspotAlert", PERSISTENT},
    {"LowerVolt", PERSISTENT},
    {"ManualUpdateInitiated", CLEAR_ON_MANAGER_START},
    {"MapboxPublicKey", PERSISTENT},
    {"MapboxSecretKey", PERSISTENT},
    {"MapsSelected", PERSISTENT},
    {"MapSpeedLimit", PERSISTENT},
    {"MapSpeedLimitControl", PERSISTENT},
    {"MapStyle", PERSISTENT},
    {"MapTargetLatA", PERSISTENT},
    {"MapTargetVelocities", PERSISTENT},
    {"Model", PERSISTENT},
    {"ModelUI", PERSISTENT},
    {"MTSCAggressiveness", PERSISTENT},
    {"MTSCCurvatureCheck", PERSISTENT},
    {"MTSCEnabled", PERSISTENT},
    {"MTSCLimit", PERSISTENT},
    {"MuteOverheated", PERSISTENT},
    {"NavChill", PERSISTENT},
    {"NavEnable", PERSISTENT},
    {"NavSpeedLimit", PERSISTENT},
    {"NavSpeedLimitControl", PERSISTENT},
    {"NNFF", PERSISTENT},
    {"NNFFModelFuzzyMatch", PERSISTENT},
    {"NNFFModelName", PERSISTENT},
    {"NoLogging", PERSISTENT},
    {"NoUploads", PERSISTENT},
    {"NudgelessLaneChange", PERSISTENT},
    {"NumericalTemp", PERSISTENT},
    {"OfflineMode", PERSISTENT},
    {"Offset1", PERSISTENT},
    {"Offset2", PERSISTENT},
    {"Offset3", PERSISTENT},
    {"Offset4", PERSISTENT},
    {"OneLaneChange", PERSISTENT},
    {"OSMDownloadLocations", PERSISTENT},
    {"OSMDownloadProgress", CLEAR_ON_MANAGER_START},
    {"PathEdgeWidth", PERSISTENT},
    {"PathWidth", PERSISTENT},
    {"PauseLateralOnSignal", PERSISTENT},
    {"SmartEcoLaunchSteerMph", PERSISTENT},
    {"PedalsOnUI", PERSISTENT},
    {"PersonalitiesViaScreen", PERSISTENT},
    {"PersonalitiesViaWheel", PERSISTENT},
    {"PersonalityChangedViaUI", PERSISTENT},
    {"PersonalityChangedViaWheel", PERSISTENT},
    {"PreferredSchedule", PERSISTENT},
    {"PreviousSpeedLimit", PERSISTENT},
    {"PromptVolume", PERSISTENT},
    {"PromptDistractedVolume", PERSISTENT},
    {"QOLControls", PERSISTENT},
    {"QOLVisuals", PERSISTENT},
    {"RandomEvents", PERSISTENT},
    {"RefuseVolume", PERSISTENT},
    {"RelaxedFollow", PERSISTENT},
    {"RelaxedJerk", PERSISTENT},
    {"ReverseCruise", PERSISTENT},
    {"ReverseCruiseUI", PERSISTENT},
    {"RoadEdgesWidth", PERSISTENT},
    {"RoadName", PERSISTENT},
    {"RoadNameUI", PERSISTENT},
    {"RotatingWheel", PERSISTENT},
    {"SchedulePending", PERSISTENT},
    {"ScreenBrightness", PERSISTENT},
    {"ScreenBrightnessOnroad", PERSISTENT},
    {"ScreenManagement", PERSISTENT},
    {"ScreenRecorder", PERSISTENT},
    {"ScreenTimeout", PERSISTENT},
    {"ScreenTimeoutOnroad", PERSISTENT},
    {"SearchInput", PERSISTENT},
    {"SetSpeedLimit", PERSISTENT},
    {"SetSpeedOffset", PERSISTENT},
    {"SilentMode", PERSISTENT},
    {"ShowCPU", PERSISTENT},
    {"ShowGPU", PERSISTENT},
    {"ShowIP", PERSISTENT},
    {"ShowMemoryUsage", PERSISTENT},
    {"ShowSLCOffset", PERSISTENT},
    {"ShowSLCOffsetUI", PERSISTENT},
    {"ShowStorageLeft", PERSISTENT},
    {"ShowStorageUsed", PERSISTENT},
    {"Sidebar", PERSISTENT},
    {"SLCConfirmation", PERSISTENT},
    {"SLCConfirmationLower", PERSISTENT},
    {"SLCConfirmationHigher", PERSISTENT},
    {"SLCConfirmed", PERSISTENT},
    {"SLCConfirmedPressed", PERSISTENT},
    {"SLCFallback", PERSISTENT},
    {"SLCOverride", PERSISTENT},
    {"SLCPriority", PERSISTENT},
    {"SLCPriority1", PERSISTENT},
    {"SLCPriority2", PERSISTENT},
    {"SLCPriority3", PERSISTENT},
    {"SmoothBraking", PERSISTENT},
    {"SNGHack", PERSISTENT},
    {"SpeedLimitController", PERSISTENT},
    {"SpeedLimitChangedAlert", PERSISTENT},
    {"StandardFollow", PERSISTENT},
    {"StandardJerk", PERSISTENT},
    {"StandbyMode", PERSISTENT},
    {"SteerRatio", PERSISTENT},
    {"SteerRatioStock", PERSISTENT},
    {"StockTune", PERSISTENT},
    {"StoppingDistance", PERSISTENT},
    {"EcoTime30", PERSISTENT},
    {"NightMode", PERSISTENT},
    {"BoltEV", PERSISTENT},
    {"SmartEcoTestBaseline", PERSISTENT},
    {"SmartEcoPersonalityReset", PERSISTENT},
    {"SmartEcoLeadDepartOn", PERSISTENT},
    {"SmartEcoDetailOn", PERSISTENT},
    {"LatJerkLookahead", PERSISTENT},
    {"SteeringFriction", PERSISTENT},
    {"SteerCorrection", PERSISTENT},
    {"NightSteering", PERSISTENT},
    {"NightSteeringFriction", PERSISTENT},
    {"NightCurveEntry", PERSISTENT},
    {"LaneOffsetButtons", PERSISTENT},
    {"LaneOffset", PERSISTENT},
    {"CurveCentering", PERSISTENT},
    {"SmartEcoLatJerkOn", PERSISTENT},
    {"SmartEcoLaneChange2s", PERSISTENT},
    {"RainMode", CLEAR_ON_MANAGER_START},
    {"RainModeAuto", CLEAR_ON_MANAGER_START},
    {"PassingAlongside", CLEAR_ON_MANAGER_START},
    {"TurnSignalStillOn", CLEAR_ON_MANAGER_START},
    {"TurnSignalReminder", PERSISTENT},
    {"HighBeamReminder", CLEAR_ON_MANAGER_START},
    {"HighBeamReminderOn", PERSISTENT},
    {"ParkingBrakeReminder", PERSISTENT},
    {"SeatbeltWatch", PERSISTENT},
    {"SeatbeltWatchStatus", CLEAR_ON_MANAGER_START},
    {"SeatbeltStyle", PERSISTENT},
    {"SeatbeltDriverName", PERSISTENT},
    {"SeatbeltPassengerName", PERSISTENT},
    {"DriverReminders", PERSISTENT},
    {"NightFollowGap", PERSISTENT},
    {"NightGapSeconds", PERSISTENT},
    {"LaneHold", PERSISTENT},
    {"TurnLaneHold", PERSISTENT},
    {"LaneHoldArm", PERSISTENT},
    {"PowerCeilingReadmeRead", PERSISTENT},
    {"LaneHoldTime", PERSISTENT},
    {"IsDark", CLEAR_ON_MANAGER_START},
    {"DismissedAlerts", PERSISTENT},
    {"PassingEvents", PERSISTENT},
    {"Offroad_PassingEvent", CLEAR_ON_MANAGER_START},
    {"RainAutoWipers", PERSISTENT},
    {"BrakeClean", CLEAR_ON_MANAGER_START},
    {"BrakeCleanDone", CLEAR_ON_MANAGER_START},
    {"CarTires", CLEAR_ON_MANAGER_START},
    {"TireNote", CLEAR_ON_MANAGER_START},
    {"PackStart", CLEAR_ON_MANAGER_START},
    {"BatteryGauge", PERSISTENT},
    {"BrakePresses", CLEAR_ON_MANAGER_START},
    {"PhoneNotifyNote", CLEAR_ON_MANAGER_START},
    {"NextMapSpeedLimit", CLEAR_ON_MANAGER_START},
    {"AutoTuneRun", PERSISTENT},
    {"AutoTuneData", PERSISTENT},
    {"AutoTuneStatus", CLEAR_ON_MANAGER_START},
    {"AutoTuneActive", CLEAR_ON_MANAGER_START},
    {"AutoTuneMsg", CLEAR_ON_MANAGER_START},
    {"WindshieldFogged", CLEAR_ON_MANAGER_START},
    {"WindshieldCheck", PERSISTENT},
    {"EarlyStopEase", PERSISTENT},
    {"SmartEcoS1Min", PERSISTENT},
    {"SmartEcoS1Max", PERSISTENT},
    {"SmartEcoS2Min", PERSISTENT},
    {"SmartEcoS2Max", PERSISTENT},
    {"SmartEcoS3Min", PERSISTENT},
    {"SmartEcoS3Max", PERSISTENT},
    {"SmartEcoS4Min", PERSISTENT},
    {"SmartEcoS4Max", PERSISTENT},
    {"SmartEcoS5Min", PERSISTENT},
    {"SmartEcoS5Max", PERSISTENT},
    {"SmartEcoW1Min", PERSISTENT},
    {"SmartEcoW1Max", PERSISTENT},
    {"SmartEcoW2Min", PERSISTENT},
    {"SmartEcoW2Max", PERSISTENT},
    {"SmartEcoW3Min", PERSISTENT},
    {"SmartEcoW3Max", PERSISTENT},
    {"SmartEcoW4Min", PERSISTENT},
    {"SmartEcoW4Max", PERSISTENT},
    {"SmartEcoW5Min", PERSISTENT},
    {"SmartEcoW5Max", PERSISTENT},
    {"RainFollow", PERSISTENT},
    {"NightBrightness", PERSISTENT},
    {"EcoTime60", PERSISTENT},
    {"TetheringEnabled", PERSISTENT},
    {"TurnAggressiveness", PERSISTENT},
    {"TurnDesires", PERSISTENT},
    {"UnlimitedLength", PERSISTENT},
    {"Updated", PERSISTENT},
    {"UpdateSchedule", PERSISTENT},
    {"UpdateTime", PERSISTENT},
    {"UseLateralJerk", PERSISTENT},
    {"UseSI", PERSISTENT},
    {"UseVienna", PERSISTENT},
    {"VisionTurnControl", PERSISTENT},
    {"WarningSoftVolume", PERSISTENT},
    {"WarningImmediateVolume", PERSISTENT},
    {"WheelIcon", PERSISTENT},
    {"WheelSpeed", PERSISTENT},
};

} // namespace


Params::Params(const std::string &path) {
  params_prefix = "/" + util::getenv("OPENPILOT_PREFIX", "d");
  params_path = ensure_params_path(params_prefix, path);
}

Params::~Params() {
  if (future.valid()) {
    future.wait();
  }
  assert(queue.empty());
}

std::vector<std::string> Params::allKeys() const {
  std::vector<std::string> ret;
  for (auto &p : keys) {
    ret.push_back(p.first);
  }
  return ret;
}

bool Params::checkKey(const std::string &key) {
  return keys.find(key) != keys.end();
}

ParamKeyType Params::getKeyType(const std::string &key) {
  return static_cast<ParamKeyType>(keys[key]);
}

int Params::put(const char* key, const char* value, size_t value_size) {
  // Information about safely and atomically writing a file: https://lwn.net/Articles/457667/
  // 1) Create temp file
  // 2) Write data to temp file
  // 3) fsync() the temp file
  // 4) rename the temp file to the real name
  // 5) fsync() the containing directory
  std::string tmp_path = params_path + "/.tmp_value_XXXXXX";
  int tmp_fd = mkstemp((char*)tmp_path.c_str());
  if (tmp_fd < 0) return -1;

  int result = -1;
  do {
    // Write value to temp.
    ssize_t bytes_written = HANDLE_EINTR(write(tmp_fd, value, value_size));
    if (bytes_written < 0 || (size_t)bytes_written != value_size) {
      result = -20;
      break;
    }

    // fsync to force persist the changes.
    if ((result = fsync(tmp_fd)) < 0) break;

    FileLock file_lock(params_path + "/.lock");

    // Move temp into place.
    if ((result = rename(tmp_path.c_str(), getParamPath(key).c_str())) < 0) break;

    // fsync parent directory
    result = fsync_dir(getParamPath());
  } while (false);

  close(tmp_fd);
  ::unlink(tmp_path.c_str());
  return result;
}

int Params::remove(const std::string &key) {
  FileLock file_lock(params_path + "/.lock");
  int result = unlink(getParamPath(key).c_str());
  if (result != 0) {
    return result;
  }
  return fsync_dir(getParamPath());
}

std::string Params::get(const std::string &key, bool block) {
  if (!block) {
    return util::read_file(getParamPath(key));
  } else {
    // blocking read until successful
    params_do_exit = 0;
    void (*prev_handler_sigint)(int) = std::signal(SIGINT, params_sig_handler);
    void (*prev_handler_sigterm)(int) = std::signal(SIGTERM, params_sig_handler);

    std::string value;
    while (!params_do_exit) {
      if (value = util::read_file(getParamPath(key)); !value.empty()) {
        break;
      }
      util::sleep_for(100);  // 0.1 s
    }

    std::signal(SIGINT, prev_handler_sigint);
    std::signal(SIGTERM, prev_handler_sigterm);
    return value;
  }
}

std::map<std::string, std::string> Params::readAll() {
  FileLock file_lock(params_path + "/.lock");
  return util::read_files_in_dir(getParamPath());
}

void Params::clearAll(ParamKeyType key_type) {
  FileLock file_lock(params_path + "/.lock");

  // 1) delete params of key_type
  // 2) delete files that are not defined in the keys.
  if (DIR *d = opendir(getParamPath().c_str())) {
    struct dirent *de = NULL;
    while ((de = readdir(d))) {
      if (de->d_type != DT_DIR) {
        auto it = keys.find(de->d_name);
        if (it == keys.end() || (it->second & key_type)) {
          unlink(getParamPath(de->d_name).c_str());
        }
      }
    }
    closedir(d);
  }

  fsync_dir(getParamPath());
}

void Params::putNonBlocking(const std::string &key, const std::string &val) {
   queue.push(std::make_pair(key, val));
  // start thread on demand
  if (!future.valid() || future.wait_for(std::chrono::milliseconds(0)) == std::future_status::ready) {
    future = std::async(std::launch::async, &Params::asyncWriteThread, this);
  }
}

void Params::asyncWriteThread() {
  // TODO: write the latest one if a key has multiple values in the queue.
  std::pair<std::string, std::string> p;
  while (queue.try_pop(p, 0)) {
    // Params::put is Thread-Safe
    put(p.first, p.second);
  }
}
