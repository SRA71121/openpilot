#pragma once

#include <set>
#include <QElapsedTimer>
#include <vector>

#include "selfdrive/frogpilot/ui/frogpilot_ui_functions.h"
#include "selfdrive/ui/qt/offroad/settings.h"
#include "selfdrive/ui/ui.h"

class FrogPilotControlsPanel : public FrogPilotListWidget {
  Q_OBJECT

public:
  explicit FrogPilotControlsPanel(SettingsWindow *parent);

signals:
  void closeParentToggle();
  void closeSubParentToggle();
  void openParentToggle();
  void openSubParentToggle();

private:
  void hideEvent(QHideEvent *event);
  void hideSubSubToggles();
  void hideSubToggles();
  void parentToggleClicked();
  void subParentToggleClicked();
  void updateCarToggles();
  void updateMetric();
  void updateState(const UIState &s);
  void updateToggles();
  void updateNightSteeringRows();

  ButtonControl *slcPriorityButton;

  FrogPilotButtonIconControl *modelSelectorButton;

  FrogPilotDualParamControl *aggressiveProfile;
  FrogPilotDualParamControl *conditionalSpeedsImperial;
  FrogPilotDualParamControl *conditionalSpeedsMetric;
  FrogPilotDualParamControl *standardProfile;
  FrogPilotDualParamControl *relaxedProfile;

  std::set<QString> aolKeys = {"AlwaysOnLateralMain", "SmartEcoLaunchSteerMph", "HideAOLStatusBar"};
  std::set<QString> conditionalExperimentalKeys = {"CECurves", "CECurvesLead", "CESlowerLead", "CENavigation", "CEStopLights", "CESignal", "HideCEMStatusBar"};
  std::set<QString> experimentalModeActivationKeys = {"ExperimentalModeViaDistance", "ExperimentalModeViaLKAS", "ExperimentalModeViaScreen"};
  std::set<QString> fireTheBabysitterKeys = {"NoLogging", "MuteOverheated", "NoUploads", "OfflineMode"};
  std::set<QString> laneChangeKeys = {"LaneChangeTime", "LaneDetection", "LaneDetectionWidth", "OneLaneChange"};
  std::set<QString> lateralTuneKeys = {"ForceAutoTune", "NNFF", "SteerRatio", "UseLateralJerk", "LatJerkLookahead", "SteeringFriction", "SteerCorrection", "NightSteering", "NightSteeringFriction", "NightCurveEntry", "LaneOffsetButtons", "LaneHold", "LaneHoldArm", "LaneHoldTime", "TurnLaneHold", "CurveCentering"};
  std::set<QString> longitudinalTuneKeys = {"AccelerationProfile", "EcoTime30", "EcoTime60", "DecelerationProfile", "AggressiveAcceleration", "SmoothBraking", "StoppingDistance", "EarlyStopEase", "NightFollowGap", "NightGapSeconds"};
  std::set<QString> mtscKeys = {"DisableMTSCSmoothing", "MTSCAggressiveness", "MTSCCurvatureCheck", "MTSCLimit"};
  std::set<QString> qolKeys = {"DisableOnroadUploads", "HigherBitrate", "NavChill", "PauseLateralOnSignal", "ReverseCruise", "SetSpeedOffset"};
  std::set<QString> smartEcoKeys = {"SmartEcoScoreUI", "SmartEcoRegenCoach", "SmartEcoShowScore", "SmartEcoShowMotor", "SmartEcoBattery", "SmartEcoOutsideTemp", "SmartEcoShowEfficiency", "SmartEcoRegenCurves", "SmartEcoSmoothFollow", "SmartEcoPassingBoost", "SmartEcoPassingBoostKw", "RainAutoWipers", "SmartEcoLimiter", "SmartEcoGlide", "SmartEcoGlideBand", "SmartEcoSagBand"};
  std::set<QString> followWarningKeys = {"FollowWarningGap", "FollowWarningRedGap", "FollowWarningSpeed"};
  std::set<QString> driverRemindersKeys = {"TurnSignalReminder", "HighBeamReminderOn", "ParkingBrakeReminder", "FollowWarning", "WindshieldCheck", "SeatbeltWatch", "GreenLightAlert"};
  std::set<QString> seatbeltWatchKeys = {"SeatbeltStyle"};
  std::vector<ButtonControl*> seatbeltNameRows;
  QString subParentOwner;   // which section a sub-section returns to when closed ("reminders" or the speed limit controller)
  std::vector<FrogPilotDualParamControl*> smartEcoBandRows;
  std::vector<QWidget*> smartEcoBandHeaders;
  std::vector<FrogPilotParamValueControl*> smartEcoBandValues;
  // Smart Eco fork: Auto-Tune (measured in smart_ecod, results from maintenanced)
  QLabel *autoTuneStatus = nullptr;
  ButtonControl *autoTuneButton = nullptr, *autoTuneResults = nullptr, *autoTuneRestore = nullptr;
  void addAutoTune();
  void refreshAutoTune();
  void autoTuneAction(const QString &action);
  // Smart Eco fork: the season that's "Not in use" is grayed out; tap its red "Not in use" 3 times quickly to unlock
  std::vector<FrogPilotDualParamControl*> smartEcoInactiveRows;
  std::vector<FrogPilotParamValueControl*> smartEcoInactiveValues;   // locked at the button level too
  QWidget *smartEcoInactiveState = nullptr;
  int smartEcoInactiveTaps = 0;
  QElapsedTimer smartEcoTapTimer;
  void lockInactiveSeason(bool locked);
  bool eventFilter(QObject *obj, QEvent *event) override;  // Smart Eco fork: "Summer ceilings" / "Winter ceilings" labels
  std::set<QString> speedLimitControllerKeys = {"SLCControls", "SLCQOL", "SLCVisuals"};
  std::set<QString> speedLimitControllerControlsKeys = {"Offset1", "Offset2", "Offset3", "Offset4", "SLCFallback", "SLCOverride", "SLCPriority"};
  std::set<QString> speedLimitControllerQOLKeys = {"SLCConfirmation", "ForceMPHDashboard", "SetSpeedLimit"};
  std::set<QString> speedLimitControllerVisualsKeys = {"ShowSLCOffset", "UseVienna"};
  std::set<QString> visionTurnControlKeys = {"DisableVTSCSmoothing", "CurveSensitivity", "TurnAggressiveness"};

  std::map<std::string, ParamControl*> toggles;

  Params params;
  Params paramsMemory{"/dev/shm/params"};

  bool isMetric = params.getBool("IsMetric");
  bool started = false;

  float steerRatioStock = params.getFloat("SteerRatioStock");
};
