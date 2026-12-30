#include <QHBoxLayout>
#include <QLabel>
#include <QDateTime>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>

#include "selfdrive/frogpilot/ui/control_settings.h"
#include "selfdrive/frogpilot/ui/feature_readmes.h"
#include "selfdrive/ui/qt/widgets/input.h"

// Smart Eco fork (Dec 19): settings read only when the car starts (part of the car's setup). Changing one while the
// car is on: say so once per session - it's the CAR that needs restarting, not the comma.
static void showCarRestartNote(QWidget *parent) {
  static bool shown = false;
  if (shown) {
    return;
  }
  shown = true;
  FrogPilotConfirmationDialog::toggleAlert("Restart the car for this to take effect.\n\nTurn the car off and back on. Until then it keeps using the old value.", "OK", parent);
}

FrogPilotControlsPanel::FrogPilotControlsPanel(SettingsWindow *parent) : FrogPilotListWidget(parent) {
  const std::vector<std::tuple<QString, QString, QString, QString>> controlToggles {
    {"AdjustablePersonalities", "Adjustable Personalities", "Use the 'Distance' button on the steering wheel or the onroad UI to switch between openpilot's driving personalities.\n\n1 bar = Aggressive\n2 bars = Standard\n3 bars = Relaxed", "../frogpilot/assets/toggle_icons/icon_distance.png"},

    {"AlwaysOnLateral", "Always on Lateral", "Maintain openpilot lateral control when the brake or gas pedals are used.\n\nDeactivation occurs only through the 'Cruise Control' button.", "../frogpilot/assets/toggle_icons/icon_always_on_lateral.png"},
    {"AlwaysOnLateralMain", "Enable On Cruise Main", "Enable 'Always On Lateral' by simply turning on 'Cruise Control'.", ""},
    {"SmartEcoLaunchSteerMph", "Wait After a Stop Until", "After a full stop, Always On Lateral doesn't steer again until you pass this speed. Right after a stop the car ahead can pull the steering off your lane, like when it turns. You steer until then. 0 = off.", ""},
    {"HideAOLStatusBar", "Hide the Status Bar", "Don't use the status bar for 'Always On Lateral'.", ""},

    {"ConditionalExperimental", "Conditional Experimental Mode", "Automatically switches to 'Experimental Mode' under predefined conditions.", "../frogpilot/assets/toggle_icons/icon_conditional.png"},
    {"CECurves", "Curve Detected Ahead", "Switch to 'Experimental Mode' when a curve is detected.", ""},
    {"CENavigation", "Navigation Based", "Switch to 'Experimental Mode' based on navigation data. (i.e. Intersections, stop signs, etc.)", ""},
    {"CESlowerLead", "Slower Lead Detected Ahead", "Switch to 'Experimental Mode' when a slower lead vehicle is detected ahead.", ""},
    {"CEStopLights", "Stop Lights and Stop Signs", "Switch to 'Experimental Mode' when a stop light or stop sign is detected.", ""},
    {"CESignal", "Turn Signal When Below Highway Speeds", "Switch to 'Experimental Mode' when using turn signals below highway speeds to help assit with turns.", ""},
    {"HideCEMStatusBar", "Hide the Status Bar", "Don't use the status bar for 'Conditional Experimental Mode'.", ""},

    {"CustomPersonalities", "Custom Driving Personalities", "Customize the driving personality profiles to your driving style.", "../frogpilot/assets/toggle_icons/icon_custom.png"},
    {"DeviceShutdown", "Device Shutdown Timer", "Configure the timer for automatic device shutdown when offroad conserving energy and preventing battery drain.", "../frogpilot/assets/toggle_icons/icon_time.png"},

    {"ExperimentalModeActivation", "Experimental Mode Activation", "Toggle Experimental Mode with either buttons on ethe steering wheel or the screen.\n\nOverrides 'Conditional Experimental Mode'.", "../assets/img_experimental_white.svg"},
    {"ExperimentalModeViaLKAS", "Double Clicking the LKAS Button", "Enable/disable 'Experimental Mode' by double clicking the 'LKAS' button on your steering wheel.", ""},
    {"ExperimentalModeViaScreen", "Double Taping the Onroad UI", "Enable/disable 'Experimental Mode' by double taping the onroad UI within a 0.5 second time frame.", ""},
    {"ExperimentalModeViaDistance", "Long Pressing the Distance Button", "Enable/disable 'Experimental Mode' by holding down the 'distance' button on your steering wheel for 0.5 seconds.", ""},

    {"FireTheBabysitter", "Fire the Babysitter", "Deactivate some of openpilot's 'Babysitter' protocols for more user autonomy.", "../frogpilot/assets/toggle_icons/icon_babysitter.png"},
    {"MuteOverheated", "Bypass Thermal Safety Limits", "Allow the device to run at any temperature even above comma's recommended thermal limits.", ""},
    {"NoLogging", "Disable Logging", "Turn off all data tracking to enhance privacy or reduce thermal load.\n\nWARNING: This action will prevent drive recording and data cannot be recovered!", ""},
    {"NoUploads", "Disable Uploads", "Turn off all data uploads to comma's servers.\n\nWARNING: This action will prevent your drives from appearing on comma connect which may impact debugging and support!", ""},
    {"OfflineMode", "Offline Mode", "Allow the device to be offline indefinitely.", ""},

    {"LateralTune", "Lateral Tuning", "Modify openpilot's steering behavior.", "../frogpilot/assets/toggle_icons/icon_lateral_tune.png"},
    {"ForceAutoTune", "Force Auto Tune", "Forces comma's auto lateral tuning for unsupported vehicles.", ""},
    {"NNFF", "NNFF - Neural Network Feedforward", "Use Twilsonco's Neural Network Feedforward for enhanced precision in lateral control.", ""},
    {"SteerRatio", steerRatioStock != 0 ? QString("Steer Ratio (Default: %1)").arg(steerRatioStock, 0, 'f', 2) : "Steer Ratio", "Set a custom steer ratio for your vehicle controls.", ""},
    {"UseLateralJerk", "Use Lateral Jerk", "Include steer torque necessary to achieve desired steer rate (lateral jerk).", ""},
    {"LatJerkLookahead", "  Curve Entry", "How far ahead (seconds, at highway speed) the steering watches a curve building so it can ease into it. "
                          "Higher = starts turning in earlier and rounder. Lower = waits and turns in later. City speeds use 70% of this.\n\nDefault: 2.0 s. Needs Use Lateral Jerk on.", ""},
    {"SteeringFriction", "Steering Friction", "A small extra push that gets the wheel moving smoothly instead of in steps (turn, stop, hold, turn). "
                         "Raise it if the steering feels choppy or notchy through curves; lower it if the wheel feels twitchy or darty on straights. "
                         "Works with Force Auto Tune on or off: it's the minimum, so a higher learned value still wins.\n\nDefault: 0.12 (stock was 0.05).", ""},
    {"SteerCorrection", "Steering Correction", "How hard openpilot works to fix a steady miss, like a curve it's under-turning or a steady crosswind. 0.10 = stock. Higher fixes those sooner; too high can feel like the wheel hunts. Raise in small steps. Takes effect the next time you start the car.", ""},
    {"NightSteering", "Night Steering", "Gives the steering its own Steering Friction and Curve Entry after dark. Both start as a copy of your day numbers, and your day numbers are never changed. "
                      "The camera decides when it's dark. The change-over takes about 5 seconds and only happens on a straight road, never in a curve.", ""},
    {"NightSteeringFriction", "  Night Steering Friction", "Steering Friction after dark. Raise it one tap at a time if the steering feels choppy in curves at night; lower it if the wheel feels twitchy on straights.", ""},
    {"NightCurveEntry", "  Night Curve Entry", "Curve Entry after dark. Higher = starts turning in earlier and rounder. Lower = waits and turns in later. Needs Use Lateral Jerk on.", ""},
    {"CurveCentering", "Curve Centering", "Keeps the car from drifting wide in curves. When the camera sees a curve coming up (about 3 seconds ahead), "
                       "it eases the car about 6 inches toward the inside of the curve, holds it there through the curve, and eases back once the road straightens. "
                       "If a tire still gets within a foot of a line, it steers back firmer. Only above about 20 mph with both lane lines clearly visible. "
                       "Straight roads are left alone, and it stays out of curves too sharp for the steering to hold.", ""},
    {"LaneOffsetButtons", "Lane Position Buttons", "Shows arrows on the driving screen to set where the car sits in its lane: 1 inch per tap, up to 10 inches left or right. "
                           "Centered means right between the lane lines. Works above about 20 mph when both lane lines are clearly visible; otherwise the car steers as normal.\n\n"
                           "Turn this off to hide the arrows. The position you set stays. Hidden and set to Centered, steering is stock.", ""},
    {"TurnLaneHold", "Ghost Lane", "When the lane lines can't be trusted (paint gaps, faint or worn lines, the far side of an intersection, a turn lane opening), the car draws faint dashed ghost lines where your lane was and keeps you in it instead of hunting sideways. Up to 10 seconds through a gap, up to 15 seconds beside a turn lane, or until real paint is back. Lets go the moment you signal or steer, on a curve, or when time is up. Straight roads above about 20 mph. Can't help on snow-covered roads.", "../frogpilot/assets/toggle_icons/icon_lateral_tune.png"},
    {"LaneHold", "Move Over", "For cyclists, people walking, parked cars or traffic edging into your lane: steer the car over yourself and hold it there. After Hold After, the car keeps that spot for Hold For, with a countdown at the top of the screen, then eases back to center once you're past. Above 20 mph on straight roads only. Moving the wheel again, a curve, slowing under 20 mph or losing the lane lines ends it right away. Won't start with the turn signal on or coming out of a turn. Up to about 3 ft either way, past the line included: where you hold it is your call.", ""},
    {"LaneHoldArm", "Hold After", "How long you hold the car in its new spot before Move Over takes over.", ""},
    {"LaneHoldTime", "Hold For", "How long Move Over keeps the car there before easing back to center.\n\nDefault: 8 s.", ""},

    {"LongitudinalTune", "Longitudinal Tuning", "Modify openpilot's acceleration and braking behavior.", "../frogpilot/assets/toggle_icons/icon_longitudinal_tune.png"},
    {"AccelerationProfile", "Acceleration Profile", "Change the acceleration rate to be either sporty or eco-friendly.\n\nEco: slow, gentle acceleration (about 20 seconds to 30 mph, about a minute to 60). Braking is not affected. Press the gas to merge faster.", ""},
    {"EcoTime30", "  Eco: 0-30 mph Time", "When the Eco acceleration profile is selected: how many seconds openpilot takes to go from a stop to 30 mph. Higher is gentler. Braking is not affected.", ""},
    {"EcoTime60", "  Eco: 30-60 mph Time", "When the Eco acceleration profile is selected: how many seconds openpilot takes to go from 30 to 60 mph (on-ramps and highway build-up). Higher is gentler.", ""},
    {"DecelerationProfile", "Deceleration Profile", "Change the deceleration rate to be either sporty or eco-friendly.", ""},
    {"AggressiveAcceleration", "Aggressive Acceleration With Lead", "Increase acceleration aggressiveness when following a lead vehicle from a stop.", ""},
    {"StoppingDistance", "Increase Stop Distance Behind Lead", "Increase the stopping distance for a more comfortable stop from lead vehicles.", ""},
    {"EarlyStopEase", "Ease Off for Stops Ahead", "When the driving model senses a stop coming (brake lights, a red light, traffic bunching up) before it actually spots the stopped car, "
                      "the car starts slowing gently on regen, like lifting off the pedal. Once the stopped car is spotted, normal braking takes over and can brake as hard as needed.\n\n"
                      "Works from 10 to 55 mph, only when openpilot controls your speed.", ""},
    {"NightFollowGap", "Night Following Gap", "After dark, when openpilot controls your speed, it keeps a bigger gap to the car ahead: at least the Night Gap below, whatever personality is picked. The worst case it's set for is a car ahead with no working brake lights, and the camera judges distance less precisely at night. Capped at about 100 m, as far as the camera reliably keeps the car ahead. By day nothing changes. The Following Too Close Reminder is separate and keeps its own numbers.", ""},
    {"NightGapSeconds", "Night Gap", "Following gap after dark. 3.0 s is about 200 ft at 45 mph and 100 m (328 ft) at 75 mph.", ""},
    {"SmoothBraking", "Smoother Braking Behind Lead", "Smoothen out the braking behavior when approaching slower vehicles.", ""},

    {"Model", "Model Selector", "Choose your preferred openpilot model.", "../assets/offroad/icon_calibration.png"},

    {"MTSCEnabled", "Map Turn Speed Control", "Slow down for anticipated curves detected by your downloaded maps.", "../frogpilot/assets/toggle_icons/icon_speed_map.png"},
    {"DisableMTSCSmoothing", "Disable MTSC UI Smoothing", "Disables the smoothing for the requested speed in the onroad UI.", ""},
    {"MTSCCurvatureCheck", "Model Curvature Detection Failsafe", "Only trigger MTSC when the model detects a curve in the road. Purely used as a failsafe to prevent false positives. Leave this off if you never experience false positives.", ""},
    {"MTSCLimit", "Speed Change Hard Cap", "Set a hard cap for MTSC. If MTSC requests a speed decrease greater than this value, it ignores the requested speed from MTSC. Purely used as a failsafe to prevent false positives. Leave this off if you never experience false positives.", ""},
    {"MTSCAggressiveness", "Turn Speed Aggressiveness", "Set turn speed aggressiveness. Higher values result in faster turns, lower values yield gentler turns.\n\nA change of +- 1% results in the velocity being raised or lowered by about 1 mph.", ""},

    {"NudgelessLaneChange", "Nudgeless Lane Change", "Enable lane changes without manual steering input.", "../frogpilot/assets/toggle_icons/icon_lane.png"},
    {"LaneChangeTime", "Lane Change Timer", "Specify a delay before executing a nudgeless lane change.", ""},
    {"LaneDetection", "Lane Detection", "Block nudgeless lane changes when a lane isn't detected.", ""},
    {"LaneDetectionWidth", "Lane Detection Threshold", "Set the required lane width to be qualified as a lane.", ""},
    {"OneLaneChange", "One Lane Change Per Signal", "Limit to one nudgeless lane change per turn signal activation.", ""},

    {"QOLControls", "Quality of Life", "Miscellaneous quality of life changes to improve your overall openpilot experience.", "../frogpilot/assets/toggle_icons/quality_of_life.png"},
    {"DisableOnroadUploads", "Disable Onroad Uploads", "Prevent large data uploads when onroad.", ""},
    {"HigherBitrate", "Higher Bitrate Recording", "Increases the quality of the footage uploaded to comma connect.", ""},
    {"NavChill", "Navigate on Chill Mode", "Allows cars without longitudinal support to navigate. Allows navigation without experimental mode.", ""},
    {"PauseLateralOnSignal", "Pause Lateral On Turn Signal Below", "Temporarily disable lateral control during turn signal use below the set speed.", ""},
    {"ReverseCruise", "Reverse Cruise Increase", "Reverses the 'long press' functionality when increasing the max set speed. Useful to increase the max speed quickly.", ""},
    {"SetSpeedOffset", "Set Speed Offset", "Set an offset for your desired set speed.", ""},

    {"SmartEcoCruise", "Smart Eco Cruise", "Energy logging, trip scores and leaderboards, plus optional power-saving speed control when openpilot controls your speed.", "../frogpilot/assets/toggle_icons/icon_custom.png"},
    {"SmartEcoScoreUI", "Show Eco Bar", "Show a slim see-through bar along the bottom of the driving screen with your live 0-10 efficiency score.", ""},
    {"SmartEcoRegenCoach", "Regen Coach", "While you're slowing down, the bottom edge of the screen shows how you're stopping: green from the center to the left = regen (the motor braking and charging the battery); red from the center to the right = the friction brakes are working. Keep it green. Below about 5 mph the car always finishes the stop on the friction brakes, so a little red right at a stop is normal.", ""},
    {"SmartEcoShowScore", "Eco Bar: Eco Score", "Show the live 0-10 eco score in the eco bar.", ""},
    {"SmartEcoBattery", "Battery Gauge", "Show the big battery's charge and the miles left in the lower left corner. The charge is the car's own number, read each time you start the car, then counted down (and up, with regen) as you drive. The miles are based on how you've really been driving over about the last 30 miles, everything included.\n\n\"Heater on\" or \"A/C on\" shows next to the miles while it's using a lot of power. It needs three readings that agree, about 30 seconds apart, and it shows neither between about 60 and 70 degrees, when there's no telling which one it is.\n\nRed at 15% and under, flashing red at 5%. If the car doesn't give its number, nothing is shown.", ""},
    {"SmartEcoOutsideTemp", "Outside Temperature", "Show the car's outside temperature at the right end of the bottom bar. It's the car's own reading, so it can run high for a few minutes after the car has been sitting in the sun.", ""},
    {"SmartEcoShowMotor", "Eco Bar: Motor Output", "Show motor output (kW) in the eco bar: power at the wheels, from the car's own motor torque and speed. Shows power only: regen is shown by the green number at the bottom of the screen.\n\n"
                                                   "Why it doesn't match the Bolt's power display: the comma shows power at the wheels, from the motor's own torque and speed. "
                                                   "The Bolt's display shows power leaving the battery, which also covers the motor and inverter losses and everything else "
                                                   "that's running: the 12V system, lights, fans, and the heater or A/C. So while driving, the Bolt usually reads 1-3 kW higher "
                                                   "(more with the heater on). During regen it reads a little lower, because some of the regen is lost on the way back into the "
                                                   "battery. Both numbers are right; they measure two different points.", ""},
    {"SmartEcoShowEfficiency", "Eco Bar: Efficiency", "Show efficiency (mi/kWh) in the eco bar while the motor is pulling.", ""},
    {"SmartEcoSmoothFollow", "Smooth Follow", "When the car ahead keeps changing speed (speeding up and slowing down every few seconds), stop copying every change: follow their average speed, keep a little extra gap, and slow down on regen only. If they really brake, or the gap closes fast, normal following with full braking comes back at once. Only while openpilot controls your speed.", ""},
    {"SmartEcoPassingBoost", "Passing Boost", "Behind a car that Smooth Follow has flagged as erratic, your left turn signal means you've decided it's safe to pass. "
                             "Lane change assist steers over, and once the car is partly in the next lane it speeds up toward your set speed + 25 mph, "
                             "using up to the power below. Flip the signal right before you're over, or touch the brake, to cancel. After the pass, "
                             "signal right to move back in; once you're back, it returns to your set speed. If the car you're passing speeds up alongside "
                             "and shows up in your right blind-spot monitor, the power limit comes off and it accelerates as hard as openpilot allows to get clear. "
                             "Only works while openpilot controls speed; "
                             "the comma never starts a pass on its own.", ""},
    {"SmartEcoPassingBoostKw", "  Passing Power", "The most motor power Passing Boost may use while passing.\n\nDefault: 80 kW.", ""},
    {"SmartEcoRegenCurves", "Regen-First Curve Slowing", "When openpilot slows for a curve, keep the slowdown gentle enough to stay on regen instead of the friction brakes. If the car is far over the curve's speed, normal braking comes back so it still slows in time. Doesn't change slowing for cars ahead or stops.", ""},
    {"RainAutoWipers", "Auto Rain Mode (Wipers)", "Turns Rain Mode on by itself in rain or snow once the wipers have run for 30 seconds in daylight, "
                        "and off again about 30 seconds after they stop. Quick wipes and car washes don't count. While it's on, a "
                        "RAIN \u00B7 AUTO tag shows under the speed; otherwise nothing is on screen. Rain Mode gives a bigger following gap, "
                        "gentler power and softer speed changes.\n\n"
                        "At night it can't tell: the car's wiper signal reads on all the time in the dark, so Rain Mode stays off after dark."
                        "\n\nNOTE: a gap over 3 seconds (100 m at 75 mph) is pointless and does nothing. The camera can't track the car ahead "
                        "farther than that, especially in spray, so it loses the car and speeds back up. Rain Mode's gap grows from 40 to 75 mph "
                        "and tops out at 100 m on purpose.", ""},
    {"SmartEcoLimiter", "Power Ceiling", "When openpilot controls your speed, limit acceleration to each speed band's kW ceiling below (summer or winter set, by date). The gas pedal always overrides it and braking is never limited.", ""},
    {"SmartEcoGlide", "Highway Glide", "Above 35 mph with openpilot controlling speed: coast down hills and let speed float a little above your set speed instead of regenerating, then glide back down. Turns off for close or slower lead cars and curves.", ""},
    {"SmartEcoGlideBand", "Glide Above Set Speed", "How far above your set speed Highway Glide may let the car coast before regen holds it.", ""},
    {"SmartEcoSagBand", "Allowed Slowdown On Climbs", "How far below your set speed the Power Ceiling may let the car slow on a hill before it holds speed anyway.", ""},

    {"DriverReminders", "Driver Reminders", "Everything that reminds you about your driving, in one place: turn signal, high beams, parking brake, following distance, windshield view, seatbelts and green lights. Each one has its own on/off switch.", "../frogpilot/assets/toggle_icons/icon_light.png"},
    {"TurnSignalReminder", "Turn Signal Reminder", "Shows an amber \"Turn signal is still on\" banner with a flashing arrow, and one soft chime, when your signal is still on 5 seconds after a lane change or turn, or after about 15 seconds of signaling above 25 mph with no lane change. Quiet while slowing, braking or stopped (waiting to turn); clears when you cancel the signal.", "../frogpilot/assets/toggle_icons/icon_custom.png"},
    {"HighBeamReminderOn", "High Beam Reminder", "One soft chime and a 5-second banner; it never touches the lights. Day: \"High beams on\" after 3 seconds. Night with automatic high beams on: never. Night with manual high beams: a car close ahead for 3 seconds shows \"Vehicle ahead, high beams on. Please use automatic high beams to avoid blinding other drivers\"; on for 60 seconds with no car ahead (or 3 seconds in Park) shows \"High beams on. Please use automatic high beams\". The comma sees cars ahead in your lane, not oncoming cars. A quick flash-to-pass never counts.", "../frogpilot/assets/toggle_icons/icon_custom.png"},
    {"ParkingBrakeReminder", "Parking Brake Reminder", "Stopped with the parking brake on: a red brake symbol and \"Parking Brake\" stay at the bottom center of the screen, in any gear, until you release it or the car moves. No sound. Display only.", "../frogpilot/assets/toggle_icons/icon_custom.png"},
    {"FollowWarning", "Following Too Close Reminder", "Two steps, whether openpilot is engaged, on Always On Lateral, or off. Yellow: the gap stays under your setting for 2 seconds. Red: the gap drops under the red setting, or you're closing fast enough to hit in under 2.5 seconds. Accelerating hard toward the car ahead skips the wait. Alert only: it never steers, brakes or slows the car. Quiet with your turn signal on.", "../frogpilot/assets/toggle_icons/icon_custom.png"},
    {"FollowWarningGap", "Yellow Below Gap", "Time gap to the car ahead that turns the reminder yellow. 1.0 s at 60 mph is about 88 ft.", ""},
    {"FollowWarningRedGap", "Red Below Gap", "Time gap that turns it red. 0.6 s at 60 mph is about 53 ft.", ""},
    {"FollowWarningSpeed", "Warn Above Speed", "Only warn above this speed, so stop-and-go traffic doesn't set it off.", ""},


    {"WindshieldCheck", "Windshield View Check", "Watches the road camera for a fogged or blocked windshield. When the view stays blurry, a yellow warning comes up with one chime, stays on screen until the view clears, and openpilot can't be engaged until then. "
                        "Heavy fog outside can set it off too, since the camera can't tell the difference.\n\nTurn this off if something stuck on the glass in front of the camera (like a bug) keeps setting it off.", "../frogpilot/assets/toggle_icons/icon_custom.png"},
    {"SeatbeltWatch", "Seatbelt Watch", "Just for fun. If the driver or the front passenger is unbuckled once the car is rolling (about 3 mph, Drive or Reverse), a red banner calls them out by name, the seat flashes, and the driver camera fills the screen for 10 seconds so they see themselves. Then the road view comes back and the banner stays until the belt clicks in. One chime.\n\nOnly the two front belts are reported by the car. The passenger side only goes off if that belt was buckled first and then comes off while moving. Opening that door, or a bag on the seat, never sets it off. Display only; it never touches the car.", "../frogpilot/assets/toggle_icons/icon_custom.png"},
    {"SeatbeltStyle", "Banner Style", "Dave: \"What are you doing, Dave?\" with your names, top banner and driver camera.\nSkynet: \"Skynet has become self-aware\", top banner and driver camera.\n\nThe rest fill the whole screen until the belt clicks in (openpilot's own alerts still show on top):\nBored: \"Oh good, this again\" with dots ticking in.\nFlight: \"The captain has turned on the fasten seatbelt sign\" with a buckle clicking together.\nAirplane: \"Surely you can't be serious, Dave?\" with your names.\n5th Element: \"Seat. Belt. Seatbelt!\"\nPull Over: \"Self-driving disabled. Pulling over until seatbelt is buckled.\" Just words: nothing changes on the car.", ""},
    {"GreenLightAlert", "Green Light Alert", "Get an alert when a traffic light changes from red to green. Follows only this switch.", "../frogpilot/assets/toggle_icons/icon_green_light.png"},

    {"SpeedLimitController", "Speed Limit Controller", "Automatically adjust vehicle speed to match speed limits using 'Open Street Map's, 'Navigate On openpilot', or your car's dashboard (TSS2 Toyotas only).", "../assets/offroad/icon_speed_limit.png"},
    {"SLCControls", "Controls Settings", "Manage settings for the controls.", ""},
    {"Offset1", "Speed Limit Offset (0-34 mph)", "Speed limit offset for speed limits between 0-34 mph.", ""},
    {"Offset2", "Speed Limit Offset (35-54 mph)", "Speed limit offset for speed limits between 35-54 mph.", ""},
    {"Offset3", "Speed Limit Offset (55-64 mph)", "Speed limit offset for speed limits between 55-64 mph.", ""},
    {"Offset4", "Speed Limit Offset (65-99 mph)", "Speed limit offset for speed limits between 65-99 mph.", ""},
    {"SLCFallback", "Fallback Method", "Choose your fallback method for when there are no speed limits currently being obtained from Navigation, OSM, and the car's dashboard.", ""},
    {"SLCOverride", "Override Method", "Choose your preferred method to override the current speed limit.", ""},
    {"SLCPriority", "Priority Order", "Determine the priority order for what speed limits to use.", ""},
    {"SLCQOL", "Quality of Life Settings", "Manage quality of life settings.", ""},
    {"SLCConfirmation", "Confirm New Speed Limits", "Don't automatically start using the new speed limit until it's been manually confirmed first.", ""},
    {"ForceMPHDashboard", "Force MPH From Dashboard Readings", "Force MPH readings from the dashboard. Only use this if you live in an area where the speed limits from your dashboard are in KPH but you use MPH.", ""},
    {"SetSpeedLimit", "Use Current Speed Limit As Set Speed", "Sets your max speed to the current speed limit if one is populated when you initially enable openpilot.", ""},
    {"SLCVisuals", "Visuals Settings", "Manage visual settings.", ""},
    {"ShowSLCOffset", "Show Speed Limit Offset", "Show the speed limit offset seperated from the speed limit in the onroad UI when using 'Speed Limit Controller'.", ""},
    {"UseVienna", "Use Vienna Speed Limit Signs", "Use the Vienna (EU) speed limit style signs as opposed to MUTCD (US).", ""},

    {"TurnDesires", "Use Turn Desires", "Use turn desires for enhanced precision in turns below the minimum lane change speed.", "../assets/navigation/direction_continue_right.png"},

    {"VisionTurnControl", "Vision Turn Speed Controller", "Slow down for detected road curvature for smoother curve handling.", "../frogpilot/assets/toggle_icons/icon_vtc.png"},
    {"DisableVTSCSmoothing", "Disable VTSC UI Smoothing", "Disables the smoothing for the requested speed in the onroad UI.", ""},
    {"CurveSensitivity", "Curve Detection Sensitivity", "Set curve detection sensitivity. Higher values prompt earlier responses, lower values lead to smoother but later reactions.", ""},
    {"TurnAggressiveness", "Turn Speed Aggressiveness", "Set turn speed aggressiveness. Higher values result in faster turns, lower values yield gentler turns.", ""},
  };

  for (const auto &[param, title, desc, icon] : controlToggles) {
    ParamControl *toggle;

    if (param == "AdjustablePersonalities") {
      std::vector<QString> adjustablePersonalitiesToggles{"PersonalitiesViaWheel", "PersonalitiesViaScreen"};
      std::vector<QString> adjustablePersonalitiesNames{tr("Distance Button"), tr("Screen")};
      toggle = new FrogPilotParamToggleControl(param, title, desc, icon, adjustablePersonalitiesToggles, adjustablePersonalitiesNames);

    } else if (param == "AlwaysOnLateral") {
      FrogPilotParamManageControl *aolToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(aolToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(aolKeys.find(key.c_str()) != aolKeys.end());
        }
      });
      toggle = aolToggle;

    } else if (param == "ConditionalExperimental") {
      FrogPilotParamManageControl *conditionalExperimentalToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(conditionalExperimentalToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        conditionalSpeedsImperial->setVisible(!isMetric);
        conditionalSpeedsMetric->setVisible(isMetric);
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(conditionalExperimentalKeys.find(key.c_str()) != conditionalExperimentalKeys.end());
        }
      });
      toggle = conditionalExperimentalToggle;
    } else if (param == "CECurves") {
      FrogPilotParamValueControl *CESpeedImperial = new FrogPilotParamValueControl("CESpeed", "Below", "Switch to 'Experimental Mode' below this speed in absence of a lead vehicle.", "", 0, 99,
                                                                                   std::map<int, QString>(), this, false, " mph");
      FrogPilotParamValueControl *CESpeedLeadImperial = new FrogPilotParamValueControl("CESpeedLead", "  w/Lead", "Switch to 'Experimental Mode' below this speed when following a lead vehicle.", "", 0, 99,
                                                                                       std::map<int, QString>(), this, false, " mph");
      conditionalSpeedsImperial = new FrogPilotDualParamControl(CESpeedImperial, CESpeedLeadImperial, this);
      addItem(conditionalSpeedsImperial);

      FrogPilotParamValueControl *CESpeedMetric = new FrogPilotParamValueControl("CESpeed", "Below", "Switch to 'Experimental Mode' below this speed in absence of a lead vehicle.", "", 0, 150,
                                                                                 std::map<int, QString>(), this, false, " kph");
      FrogPilotParamValueControl *CESpeedLeadMetric = new FrogPilotParamValueControl("CESpeedLead", "  w/Lead", "Switch to 'Experimental Mode' below this speed when following a lead vehicle.", "", 0, 150,
                                                                                     std::map<int, QString>(), this, false, " kph");
      conditionalSpeedsMetric = new FrogPilotDualParamControl(CESpeedMetric, CESpeedLeadMetric, this);
      addItem(conditionalSpeedsMetric);

      std::vector<QString> curveToggles{"CECurvesLead"};
      std::vector<QString> curveToggleNames{tr("With Lead")};
      toggle = new FrogPilotParamToggleControl(param, title, desc, icon, curveToggles, curveToggleNames);
    } else if (param == "CENavigation") {
      std::vector<QString> navigationToggles{"CENavigationIntersections", "CENavigationTurns", "CENavigationLead"};
      std::vector<QString> navigationToggleNames{tr("Intersections"), tr("Turns"), tr("With Lead")};
      toggle = new FrogPilotParamToggleControl(param, title, desc, icon, navigationToggles, navigationToggleNames);
    } else if (param == "CEStopLights") {
      std::vector<QString> stopLightToggles{"CEStopLightsLead"};
      std::vector<QString> stopLightToggleNames{tr("With Lead")};
      toggle = new FrogPilotParamToggleControl(param, title, desc, icon, stopLightToggles, stopLightToggleNames);

    } else if (param == "CustomPersonalities") {
      FrogPilotParamManageControl *customPersonalitiesToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(customPersonalitiesToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(false);
        }
        aggressiveProfile->setVisible(true);
        standardProfile->setVisible(true);
        relaxedProfile->setVisible(true);
      });
      toggle = customPersonalitiesToggle;

      FrogPilotParamValueControl *aggressiveFollow = new FrogPilotParamValueControl("AggressiveFollow", "Follow",
                                                                                    "Set the 'Aggressive' personality' following distance. "
                                                                                    "Represents seconds to follow behind the lead vehicle.\n\nStock: 1.25 seconds.",
                                                                                    "../frogpilot/assets/other_images/aggressive.png",
                                                                                    1, 5, std::map<int, QString>(), this, false, " sec", 1, 0.01);
      FrogPilotParamValueControl *aggressiveJerk = new FrogPilotParamValueControl("AggressiveJerk", " Jerk",
                                                                                  "Configure brake/gas pedal responsiveness for the 'Aggressive' personality. "
                                                                                  "Higher jerk value = smoother rides.\nLower jerk value = faster response.\n\nStock: 0.5.",
                                                                                  "",
                                                                                  0.01, 5, std::map<int, QString>(), this, false, "", 1, 0.01);
      aggressiveProfile = new FrogPilotDualParamControl(aggressiveFollow, aggressiveJerk, this, true);
      addItem(aggressiveProfile);

      FrogPilotParamValueControl *standardFollow = new FrogPilotParamValueControl("StandardFollow", "Follow",
                                                                                  "Set the 'Standard' personality following distance. "
                                                                                  "Represents seconds to follow behind the lead vehicle.\n\nStock: 1.45 seconds.",
                                                                                  "../frogpilot/assets/other_images/standard.png",
                                                                                  1, 5, std::map<int, QString>(), this, false, " sec", 1, 0.01);
      FrogPilotParamValueControl *standardJerk = new FrogPilotParamValueControl("StandardJerk", " Jerk",
                                                                                "Adjust brake/gas pedal responsiveness for the 'Standard' personality. "
                                                                                "Higher jerk value = smoother rides.\nLower jerk value = faster response.\n\nStock: 1.0.",
                                                                                "",
                                                                                0.01, 5, std::map<int, QString>(), this, false, "", 1, 0.01);
      standardProfile = new FrogPilotDualParamControl(standardFollow, standardJerk, this, true);
      addItem(standardProfile);

      FrogPilotParamValueControl *relaxedFollow = new FrogPilotParamValueControl("RelaxedFollow", "Follow",
                                                                                 "Set the 'Relaxed' personality following distance. "
                                                                                 "Represents seconds to follow behind the lead vehicle.\n\nStock: 1.75 seconds.",
                                                                                 "../frogpilot/assets/other_images/relaxed.png",
                                                                                 1, 5, std::map<int, QString>(), this, false, " sec", 1, 0.01);
      FrogPilotParamValueControl *relaxedJerk = new FrogPilotParamValueControl("RelaxedJerk", " Jerk",
                                                                               "Set brake/gas pedal responsiveness for the 'Relaxed' personality. "
                                                                               "Higher jerk value = smoother rides.\nLower jerk value = faster response.\n\nStock: 1.0.",
                                                                               "",
                                                                               0.01, 5, std::map<int, QString>(), this, false, "", 1, 0.01);
      relaxedProfile = new FrogPilotDualParamControl(relaxedFollow, relaxedJerk, this, true);
      addItem(relaxedProfile);

    } else if (param == "DeviceShutdown") {
      std::map<int, QString> shutdownLabels;
      for (int i = 0; i <= 33; ++i) {
        shutdownLabels[i] = i == 0 ? "Instant" : i <= 3 ? QString::number(i * 15) + " mins" : QString::number(i - 3) + (i == 4 ? " hour" : " hours");
      }
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0, 33, shutdownLabels, this, false);

    } else if (param == "ExperimentalModeActivation") {
      FrogPilotParamManageControl *experimentalModeActivationToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(experimentalModeActivationToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(experimentalModeActivationKeys.find(key.c_str()) != experimentalModeActivationKeys.end());
        }
      });
      toggle = experimentalModeActivationToggle;

    } else if (param == "FireTheBabysitter") {
      FrogPilotParamManageControl *fireTheBabysitterToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(fireTheBabysitterToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(fireTheBabysitterKeys.find(key.c_str()) != fireTheBabysitterKeys.end());
        }
      });
      toggle = fireTheBabysitterToggle;

    } else if (param == "LateralTune") {
      FrogPilotParamManageControl *lateralTuneToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(lateralTuneToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(lateralTuneKeys.find(key.c_str()) != lateralTuneKeys.end());
        }
        updateNightSteeringRows();
      });
      toggle = lateralTuneToggle;
    } else if (param == "LatJerkLookahead") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 1.0, 2.5, std::map<int, QString>(), this, false, " s", 1, 0.1);

    } else if (param == "SmartEcoPassingBoostKw") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 30, 150, std::map<int, QString>(), this, false, " kW", 1, 5);

    } else if (param == "SteerCorrection") {
      FrogPilotParamValueControl *steerCorrection = new FrogPilotParamValueControl(param, title, desc, icon, 0.10, 0.50, std::map<int, QString>(), this, false, "", 1, 0.01);
      QObject::connect(steerCorrection, &FrogPilotParamValueControl::valueChanged, this, [this]() {
        if (started) {
          showCarRestartNote(this);
        }
      });
      toggle = steerCorrection;

    } else if (param == "NightCurveEntry") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 1.0, 2.5, std::map<int, QString>(), this, false, " s", 1, 0.1);

    } else if (param == "SteeringFriction" || param == "NightSteeringFriction") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0.05, 0.20, std::map<int, QString>(), this, false, "", 1, 0.01);

    } else if (param == "SteerRatio") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, steerRatioStock * 0.75, steerRatioStock * 1.25, std::map<int, QString>(), this, false, "", 1, 0.01);

    } else if (param == "LongitudinalTune") {
      FrogPilotParamManageControl *longitudinalTuneToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(longitudinalTuneToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(longitudinalTuneKeys.find(key.c_str()) != longitudinalTuneKeys.end());
        }
      });
      toggle = longitudinalTuneToggle;
    } else if (param == "AccelerationProfile") {
      std::vector<QString> profileOptions{tr("Standard"), tr("Eco"), tr("Sport"), tr("Sport+")};
      FrogPilotButtonParamControl *profileSelection = new FrogPilotButtonParamControl(param, title, desc, icon, profileOptions);
      toggle = profileSelection;

      QObject::connect(static_cast<FrogPilotButtonParamControl*>(toggle), &FrogPilotButtonParamControl::buttonClicked, [this](int id) {
        if (id == 3) {
          FrogPilotConfirmationDialog::toggleAlert("WARNING: This maxes out openpilot's acceleration from 2.0 m/s to 4.0 m/s and may cause oscillations when accelerating!",
          "I understand the risks.", this);
        }
      });
    } else if (param == "DecelerationProfile") {
      std::vector<QString> profileOptions{tr("Standard"), tr("Eco"), tr("Sport")};
      FrogPilotButtonParamControl *profileSelection = new FrogPilotButtonParamControl(param, title, desc, icon, profileOptions);
      toggle = profileSelection;
    } else if (param == "EcoTime30") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 8, 40, std::map<int, QString>(), this, false, " s");
    } else if (param == "EcoTime60") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 15, 90, std::map<int, QString>(), this, false, " s");

    } else if (param == "LaneHoldArm") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 2, 10, std::map<int, QString>(), this, false, " s");
    } else if (param == "LaneHoldTime") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 5, 30, std::map<int, QString>(), this, false, " s");
    } else if (param == "NightGapSeconds") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 1.75, 3.0, std::map<int, QString>(), this, false, " s", 1, 0.25);
    } else if (param == "StoppingDistance") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0, 10, std::map<int, QString>(), this, false, " feet");

    } else if (param == "Model") {
      modelSelectorButton = new FrogPilotButtonIconControl(title, tr("SELECT"), desc, icon);
      QStringList models = {"los-angeles", "certified-herbalist", "duck-amigo", "recertified-herbalist"};
      QStringList modelLabels = {"Los Angeles (Default)", "Certified Herbalist", "Duck Amigo", "Recertified Herbalist"};
      QObject::connect(modelSelectorButton, &FrogPilotButtonIconControl::clicked, this, [this, models, modelLabels]() {
        QString selection = MultiOptionDialog::getSelection(tr("Select a driving model"), modelLabels, "", this);

        if (!selection.isEmpty()) {
          int selectedModelIndex = modelLabels.indexOf(selection);
          QString selectedModelValue = models[selectedModelIndex];
          params.put("Model", selectedModelValue.toStdString());
          modelSelectorButton->setValue(selection);
          if (FrogPilotConfirmationDialog::yesorno("Do you want to start with a fresh calibration for the newly selected model?", this)) {
            params.remove("CalibrationParams");
            params.remove("LiveTorqueParameters");
          }
          if (started) {
            if (FrogPilotConfirmationDialog::toggle("Reboot required to take effect.", "Reboot Now", this)) {
              Hardware::reboot();
            }
          }
        }
      });
      int initialModelIndex = models.indexOf(QString::fromStdString(params.get("Model")));
      QString initialModelLabel = modelLabels[initialModelIndex];
      modelSelectorButton->setValue(initialModelLabel);
      addItem(modelSelectorButton);

    } else if (param == "MTSCEnabled") {
      FrogPilotParamManageControl *mtscToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(mtscToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(mtscKeys.find(key.c_str()) != mtscKeys.end());
        }
      });
      toggle = mtscToggle;
    } else if (param == "MTSCAggressiveness") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 1, 200, std::map<int, QString>(), this, false, "%");
    } else if (param == "MTSCLimit") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0, 99, std::map<int, QString>(), this, false, " mph");

    } else if (param == "QOLControls") {
      FrogPilotParamManageControl *qolToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(qolToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(qolKeys.find(key.c_str()) != qolKeys.end());
        }
      });
      toggle = qolToggle;
    } else if (param == "SmartEcoLaunchSteerMph") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0, 30, std::map<int, QString>(), this, false, " mph");
    } else if (param == "PauseLateralOnSignal") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0, 99, std::map<int, QString>(), this, false, " mph");
    } else if (param == "ReverseCruise") {
      std::vector<QString> reverseCruiseToggles{"ReverseCruiseUI"};
      std::vector<QString> reverseCruiseNames{tr("Control Via UI")};
      toggle = new FrogPilotParamToggleControl(param, title, desc, icon, reverseCruiseToggles, reverseCruiseNames);
    } else if (param == "SetSpeedOffset") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0, 99, std::map<int, QString>(), this, false, " mph");

    } else if (param == "NudgelessLaneChange") {
      FrogPilotParamManageControl *laneChangeToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(laneChangeToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(laneChangeKeys.find(key.c_str()) != laneChangeKeys.end());
        }
      });
      toggle = laneChangeToggle;
    } else if (param == "LaneChangeTime") {
      std::map<int, QString> laneChangeTimeLabels;
      for (int i = 0; i <= 10; ++i) {
        laneChangeTimeLabels[i] = i == 0 ? "Instant" : QString::number(i / 2.0) + " seconds";
      }
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0, 10, laneChangeTimeLabels, this, false);
    } else if (param == "LaneDetectionWidth") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0, 100, std::map<int, QString>(), this, false, " feet", 10);

    } else if (param == "SpeedLimitController") {
      FrogPilotParamManageControl *speedLimitControllerToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(speedLimitControllerToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(speedLimitControllerKeys.find(key.c_str()) != speedLimitControllerKeys.end());
        }
      });
      toggle = speedLimitControllerToggle;
    } else if (param == "SLCControls") {
      FrogPilotParamManageControl *manageSLCControlsToggle = new FrogPilotParamManageControl(param, title, desc, icon, this, true);
      QObject::connect(manageSLCControlsToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(speedLimitControllerControlsKeys.find(key.c_str()) != speedLimitControllerControlsKeys.end());
          subParentToggleClicked();
        }
        slcPriorityButton->setVisible(true);
      });
      toggle = manageSLCControlsToggle;
    } else if (param == "SLCQOL") {
      FrogPilotParamManageControl *manageSLCQOLToggle = new FrogPilotParamManageControl(param, title, desc, icon, this, true);
      QObject::connect(manageSLCQOLToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(speedLimitControllerQOLKeys.find(key.c_str()) != speedLimitControllerQOLKeys.end());
          subParentToggleClicked();
        }
      });
      toggle = manageSLCQOLToggle;
    } else if (param == "SLCConfirmation") {
      std::vector<QString> slcConfirmationToggles{"SLCConfirmationLower", "SLCConfirmationHigher"};
      std::vector<QString> slcConfirmationNames{tr("Lower Limits"), tr("Higher Limits")};
      toggle = new FrogPilotParamToggleControl(param, title, desc, icon, slcConfirmationToggles, slcConfirmationNames);
    } else if (param == "SLCVisuals") {
      FrogPilotParamManageControl *manageSLCVisualsToggle = new FrogPilotParamManageControl(param, title, desc, icon, this, true);
      QObject::connect(manageSLCVisualsToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(speedLimitControllerVisualsKeys.find(key.c_str()) != speedLimitControllerVisualsKeys.end());
          subParentToggleClicked();
        }
      });
      toggle = manageSLCVisualsToggle;
    } else if (param == "Offset1" || param == "Offset2" || param == "Offset3" || param == "Offset4") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, -99, 99, std::map<int, QString>(), this, false, " mph");
    } else if (param == "ShowSLCOffset") {
      std::vector<QString> slcOffsetToggles{"ShowSLCOffsetUI"};
      std::vector<QString> slcOffsetToggleNames{tr("Control Via UI")};
      toggle = new FrogPilotParamToggleControl(param, title, desc, icon, slcOffsetToggles, slcOffsetToggleNames);
    } else if (param == "SLCFallback") {
      std::vector<QString> fallbackOptions{tr("Set Speed"), tr("Experimental Mode"), tr("Previous Limit")};
      FrogPilotButtonParamControl *fallbackSelection = new FrogPilotButtonParamControl(param, title, desc, icon, fallbackOptions);
      toggle = fallbackSelection;
    } else if (param == "SLCOverride") {
      std::vector<QString> overrideOptions{tr("None"), tr("Manual Set Speed"), tr("Set Speed")};
      FrogPilotButtonParamControl *overrideSelection = new FrogPilotButtonParamControl(param, title, desc, icon, overrideOptions);
      toggle = overrideSelection;
    } else if (param == "SLCPriority") {
      slcPriorityButton = new ButtonControl(title, tr("SELECT"), desc);
      QStringList primaryPriorities = {"None", "Dashboard", "Navigation", "Offline Maps", "Highest", "Lowest"};
      QStringList secondaryTertiaryPriorities = {"None", "Dashboard", "Navigation", "Offline Maps"};
      QStringList priorityPrompts = {tr("Select your primary priority"), tr("Select your secondary priority"), tr("Select your tertiary priority")};

      QObject::connect(slcPriorityButton, &ButtonControl::clicked, this, [this, primaryPriorities, secondaryTertiaryPriorities, priorityPrompts]() {
        QStringList availablePriorities = primaryPriorities;
        QStringList selectedPriorities;
        for (int i = 1; i <= 3; ++i) {
          QStringList currentPriorities = (i == 1) ? availablePriorities : secondaryTertiaryPriorities;

          for (const QString &selectedPriority : selectedPriorities) {
            currentPriorities.removeAll(selectedPriority);
          }

          QString priorityKey = QString("SLCPriority%1").arg(i);
          QString selection = MultiOptionDialog::getSelection(priorityPrompts[i - 1], currentPriorities, "", this);
          if (!selection.isEmpty()) {
            params.put(priorityKey.toStdString(), selection.toStdString());
            selectedPriorities.append(selection);

            if (i == 1 && (selection == "Highest" || selection == "Lowest" || selection == "None")) {
              for (int j = i + 1; j <= 3; ++j) {
                QString remainingPriorityKeys = QString("SLCPriority%1").arg(j);
                params.putInt(remainingPriorityKeys.toStdString(), 0);
              }
              break;
            }

            updateToggles();
          } else {
            break;
          }
        }

        selectedPriorities.removeAll("None");
        slcPriorityButton->setValue(selectedPriorities.join(", "));
      });

      QStringList initialPriorities;
      for (int i = 1; i <= 3; ++i) {
        QString priorityKey = QString("SLCPriority%1").arg(i);
        std::string priorityValue = params.get(priorityKey.toStdString());
        QString priorityString = QString::fromStdString(priorityValue);
        if (!priorityString.isEmpty() && primaryPriorities.contains(priorityString) && priorityString != "None") {
          initialPriorities.append(priorityString);
        }
      }
      slcPriorityButton->setValue(initialPriorities.join(", "));
      addItem(slcPriorityButton);

    } else if (param == "SmartEcoCruise") {
      FrogPilotParamManageControl *smartEcoToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(smartEcoToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[eco_key, eco_toggle] : toggles) {
          eco_toggle->setVisible(smartEcoKeys.find(eco_key.c_str()) != smartEcoKeys.end());
        }
        for (FrogPilotDualParamControl *row : smartEcoBandRows) {
          row->setVisible(true);
        }
        for (QWidget *header : smartEcoBandHeaders) {
          header->setVisible(true);
        }
        lockInactiveSeason(true);   // every time the section opens, the off-season starts locked again
      });
      toggle = smartEcoToggle;
    } else if (param == "DriverReminders") {
      // Smart Eco fork: one place for every driver reminder (manage only - each reminder keeps its own switch)
      FrogPilotParamManageControl *remindersToggle = new FrogPilotParamManageControl(param, title, desc, icon, this, true);
      QObject::connect(remindersToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[reminder_key, reminder_toggle] : toggles) {
          reminder_toggle->setVisible(driverRemindersKeys.find(reminder_key.c_str()) != driverRemindersKeys.end());
        }
      });
      toggle = remindersToggle;
    } else if (param == "FollowWarning") {
      FrogPilotParamManageControl *followToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(followToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        subParentOwner = "reminders";
        subParentToggleClicked();
        for (auto &[follow_key, follow_toggle] : toggles) {
          follow_toggle->setVisible(followWarningKeys.find(follow_key.c_str()) != followWarningKeys.end());
        }
      });
      toggle = followToggle;
    } else if (param == "SeatbeltWatch") {
      FrogPilotParamManageControl *seatbeltToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(seatbeltToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        subParentOwner = "reminders";
        subParentToggleClicked();
        for (auto &[sb_key, sb_toggle] : toggles) {
          sb_toggle->setVisible(seatbeltWatchKeys.find(sb_key.c_str()) != seatbeltWatchKeys.end());
        }
        for (ButtonControl *row : seatbeltNameRows) {
          row->setVisible(true);
        }
      });
      toggle = seatbeltToggle;
    } else if (param == "SeatbeltStyle") {
      // Smart Eco fork: 7 styles, so a - / + picker that loops (was 4 buttons)
      std::map<int, QString> styleLabels {{0, tr("Dave")}, {1, tr("Skynet")}, {2, tr("Bored")}, {3, tr("Flight")},
                                          {4, tr("Airplane")}, {5, tr("5th Element")}, {6, tr("Pull Over")}};
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0, 6, styleLabels, this, true);
    } else if (param == "FollowWarningGap" || param == "FollowWarningRedGap") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0.5, 2.0, std::map<int, QString>(), this, false, " s", 1, 0.1);
    } else if (param == "FollowWarningSpeed") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 0, 60, std::map<int, QString>(), this, false, " mph");
    } else if (param == "SmartEcoGlideBand") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 1, 5, std::map<int, QString>(), this, false, " mph");
    } else if (param == "SmartEcoSagBand") {
      // Smart Eco fork: per-band kW ranges (min / max), one set for summer and one for winter. The car uses whichever
      // set matches the date (winter = November through March); the active set is labeled.
      // short name on the left; the band's speeds sit between its two power numbers so it's clear what you're changing
      const std::vector<std::pair<int, QString>> bandNames {
        {1, "Res St"}, {2, "City St"}, {3, "Co Hwy"}, {4, "Hwy"}, {5, "Fwy"}};
      const std::map<int, QString> bandSpeeds {{1, "(0-20 mph)"}, {2, "(20-40 mph)"}, {3, "(40-55 mph)"}, {4, "(55-70 mph)"}, {5, "(70+ mph)"}};
      addAutoTune();
      const bool winterNow = QList<int>{11, 12, 1, 2, 3}.contains(QDate::currentDate().month());
      const std::vector<std::tuple<QString, QString, bool>> seasons {
        {"SmartEcoS", tr("Summer ceilings (April - October)"), !winterNow},
        {"SmartEcoW", tr("Winter ceilings (November - March)"), winterNow}};
      for (const auto &[prefix, heading, active] : seasons) {
        LabelControl *header = new LabelControl(heading, active ? tr("In use now") : tr("Not in use"));
        // in use: bold green; not in use: red. (Dec 17 fix: the control has two text labels and the color went on the
        // empty one, so it never showed. The status text is the one that actually holds text.)
        for (ElidedLabel *state : header->findChildren<ElidedLabel*>()) {
          if (state->text().isEmpty()) continue;
          state->setStyleSheet(active ? "color: #34C759; font-weight: bold;" : "color: #FF2D2D; font-weight: bold;");
          if (!active) {
            smartEcoInactiveState = state;
            state->installEventFilter(this);
          }
        }
        addItem(header);
        smartEcoBandHeaders.push_back(header);
        // column header, once per season: which number is the floor and which is the ceiling
        {
          QWidget *cols = new QWidget(this);
          QHBoxLayout *cl = new QHBoxLayout(cols);
          cl->setContentsMargins(40, 0, 40, 0);
          auto colLabel = [&](const QString &text, Qt::Alignment align, int stretch) {
            QLabel *l = new QLabel(text, cols);
            l->setAlignment(align | Qt::AlignVCenter);
            l->setStyleSheet("color: #A0A0A8; font-size: 38px; font-weight: 500;");
            cl->addWidget(l, stretch);
          };
          colLabel(tr("Band"), Qt::AlignLeft, 2);
          colLabel(tr("Min kW"), Qt::AlignCenter, 4);
          colLabel(tr("Speed"), Qt::AlignCenter, 3);
          colLabel(tr("Max kW"), Qt::AlignCenter, 4);
          addItem(cols);
          smartEcoBandHeaders.push_back(cols);
        }
        for (const auto &[i, name] : bandNames) {
          FrogPilotParamValueControl *bandMin = new FrogPilotParamValueControl(QString("%1%2Min").arg(prefix).arg(i), name,
                                                                               "Lower end of the eco range for this speed band.", "",
                                                                               0, 60, std::map<int, QString>(), this, false, " kW", 1, 0.5);
          FrogPilotParamValueControl *bandMax = new FrogPilotParamValueControl(QString("%1%2Max").arg(prefix).arg(i), bandSpeeds.at(i),
                                                                               "Ceiling for this speed band. Scores, logs and the Power Ceiling use this value.", "",
                                                                               0, 60, std::map<int, QString>(), this, false, " kW", 1, 0.5);
          bandMin->useFlankedButtons();   // Power Ceiling only: blue buttons on both sides of each number
          bandMax->useFlankedButtons();
          QObject::connect(bandMin, &FrogPilotParamValueControl::valueChanged, [this]() { updateToggles(); });
          QObject::connect(bandMax, &FrogPilotParamValueControl::valueChanged, [this]() { updateToggles(); });
          FrogPilotDualParamControl *row = new FrogPilotDualParamControl(bandMin, bandMax, this, true);
          // alternating row shading so one speed band is easy to follow across to its min and max
          const QString base = (i % 2 == 1) ? "FrogPilotDualParamControl { background-color: #34343A; border-radius: 12px; }" : "";
          row->setProperty("baseStyle", base);
          row->setStyleSheet(base);
          addItem(row);
          smartEcoBandRows.push_back(row);
          smartEcoBandValues.push_back(bandMin);
          smartEcoBandValues.push_back(bandMax);
          if (!active) {
            smartEcoInactiveRows.push_back(row);
            smartEcoInactiveValues.push_back(bandMin);
            smartEcoInactiveValues.push_back(bandMax);
          }
        }
      }
      lockInactiveSeason(true);   // the off-season starts locked from the moment the page is built
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 1, 5, std::map<int, QString>(), this, false, " mph");
    } else if (param == "VisionTurnControl") {
      FrogPilotParamManageControl *visionTurnControlToggle = new FrogPilotParamManageControl(param, title, desc, icon, this);
      QObject::connect(visionTurnControlToggle, &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
        parentToggleClicked();
        for (auto &[key, toggle] : toggles) {
          toggle->setVisible(visionTurnControlKeys.find(key.c_str()) != visionTurnControlKeys.end());
        }
      });
      toggle = visionTurnControlToggle;
    } else if (param == "CurveSensitivity" || param == "TurnAggressiveness") {
      toggle = new FrogPilotParamValueControl(param, title, desc, icon, 1, 200, std::map<int, QString>(), this, false, "%");

    } else if (feature_readmes::forParam(param) != feature_readmes::README_COUNT) {
      // Smart Eco fork: plain switches with a README button next to them
      toggle = new feature_readmes::ReadmeParamControl(param, title, desc, icon, feature_readmes::forParam(param), this);
      if (param == "SmartEcoLimiter") {
        // the first time Power Ceiling is turned on, ask them to read the README before their first drive
        QObject::connect(toggle, &ToggleControl::toggleFlipped, [this](bool on) {
          if (!on || params.getBool("PowerCeilingReadmeRead")) return;
          if (ConfirmationDialog::confirm(tr("Before your first drive with Power Ceiling, please read the Power Ceiling README "
                                             "to understand how it works and how to set it for your car."), tr("Read Now"), this)) {
            feature_readmes::show(feature_readmes::POWER_CEILING, this);
          }
        });
      }
    } else {
      toggle = new ParamControl(param, title, desc, icon, this);
    }

    addItem(toggle);
    toggles[param.toStdString()] = toggle;

    QObject::connect(toggle, &ToggleControl::toggleFlipped, [this]() {
      updateToggles();
    });

    QObject::connect(static_cast<FrogPilotButtonParamControl*>(toggle), &FrogPilotButtonParamControl::buttonClicked, [this]() {
      updateToggles();
    });

    QObject::connect(static_cast<FrogPilotParamValueControl*>(toggle), &FrogPilotParamValueControl::valueChanged, [this]() {
      updateToggles();
    });

    QObject::connect(toggle, &AbstractControl::showDescriptionEvent, [this]() {
      update();
    });

    QObject::connect(static_cast<FrogPilotParamManageControl*>(toggle), &FrogPilotParamManageControl::manageButtonClicked, this, [this]() {
      update();
    });
  }

  // Smart Eco fork: Seatbelt Watch names (typed in, shown on the banner)
  const std::vector<std::tuple<QString, QString, QString, QString>> seatbeltNames {
    {"SeatbeltDriverName", tr("Driver Name"), tr("Shown as \"What are you doing, <name>?\" when the driver's belt comes off."), "Dave"},
    {"SeatbeltPassengerName", tr("Passenger Name"), tr("Shown when the front passenger's belt comes off."), "unknown passenger"},
  };
  for (const auto &[key, title, desc, fallback] : seatbeltNames) {
    ButtonControl *nameRow = new ButtonControl(title, tr("EDIT"), desc);
    const std::string k = key.toStdString();
    const QString def = fallback;
    auto refresh = [this, nameRow, k, def]() {
      QString cur = QString::fromStdString(params.get(k)).trimmed();
      nameRow->setValue(cur.isEmpty() ? def : cur);
    };
    refresh();
    QObject::connect(nameRow, &ButtonControl::clicked, [this, k, prompt = title, refresh]() {
      QString v = InputDialog::getText(prompt, this, tr("Up to 20 characters"), false, 1, QString::fromStdString(params.get(k)));
      v = v.trimmed().left(20);
      if (!v.isEmpty()) {
        params.put(k, v.toStdString());
        refresh();
        updateToggles();
      }
    });
    addItem(nameRow);
    nameRow->setVisible(false);
    seatbeltNameRows.push_back(nameRow);
  }

  QObject::connect(toggles["AlwaysOnLateralMain"], &ToggleControl::toggleFlipped, [this]() {
    if (params.getBool("AlwaysOnLateralMain")) {
      FrogPilotConfirmationDialog::toggleAlert(
      "WARNING: This isn't guaranteed to work, so if you run into any issues, please report it in the FrogPilot Discord!",
      "I understand the risks.", this);
    }
  });

  QObject::connect(toggles["MuteOverheated"], &ToggleControl::toggleFlipped, [this]() {
    if (params.getBool("MuteOverheated")) {
      FrogPilotConfirmationDialog::toggleAlert(
      "WARNING: This MAY cause premature wear or damage by running the device over comma's recommended temperature limits!",
      "I understand the risks.", this);
    }
  });

  // Smart Eco fork: Night Steering's numbers start as a copy of day the first time it's switched on
  QObject::connect(toggles["NightSteering"], &ToggleControl::toggleFlipped, [this](bool state) {
    if (state) {
      if (params.get("NightSteeringFriction").empty()) params.putFloat("NightSteeringFriction", params.getFloat("SteeringFriction"));
      if (params.get("NightCurveEntry").empty()) params.putFloat("NightCurveEntry", params.getFloat("LatJerkLookahead"));
    }
    updateNightSteeringRows();
  });

  std::set<std::string> rebootKeys = {"AlwaysOnLateral", "HigherBitrate", "NNFF", "UseLateralJerk", "LatJerkLookahead"};
  for (const std::string &key : rebootKeys) {
    QObject::connect(toggles[key], &ToggleControl::toggleFlipped, [this, key]() {
      if (started) {
        if (FrogPilotConfirmationDialog::toggle("Reboot required to take effect.", "Reboot Now", this)) {
          Hardware::reboot();
        }
      }
    });
  }

  QObject::connect(device(), &Device::interactiveTimeout, this, &FrogPilotControlsPanel::hideSubToggles);
  QObject::connect(parent, &SettingsWindow::closeParentToggle, this, &FrogPilotControlsPanel::hideSubToggles);
  QObject::connect(parent, &SettingsWindow::closeSubParentToggle, this, &FrogPilotControlsPanel::hideSubSubToggles);
  QObject::connect(parent, &SettingsWindow::updateMetric, this, &FrogPilotControlsPanel::updateMetric);
  QObject::connect(uiState(), &UIState::offroadTransition, this, &FrogPilotControlsPanel::updateCarToggles);
  QObject::connect(uiState(), &UIState::uiUpdate, this, &FrogPilotControlsPanel::updateState);

  hideSubToggles();
  updateMetric();
}

void FrogPilotControlsPanel::updateState(const UIState &s) {
  started = s.scene.started;
}

// Smart Eco fork: the two night numbers only show while Night Steering is on
void FrogPilotControlsPanel::updateNightSteeringRows() {
  const bool on = params.getBool("NightSteering");
  toggles["NightSteeringFriction"]->setVisible(on);
  toggles["NightCurveEntry"]->setVisible(on);
}

void FrogPilotControlsPanel::updateToggles() {
  std::thread([this]() {
    paramsMemory.putBool("FrogPilotTogglesUpdated", true);
    std::this_thread::sleep_for(std::chrono::seconds(1));
    paramsMemory.putBool("FrogPilotTogglesUpdated", false);
  }).detach();
}

// Smart Eco fork: Auto-Tune, above the Power Ceiling numbers
void FrogPilotControlsPanel::addAutoTune() {
  autoTuneButton = new ButtonControl(tr("Auto-Tune"), tr("START"),
    tr("Hold a few steady speeds, in any order, and the comma measures the power your car needs for each one. Then it works out "
       "the Power Ceiling numbers below for your car. Nothing changes until you tap Use These."));
  autoTuneStatus = new QLabel(this);
  autoTuneStatus->setWordWrap(true);
  autoTuneStatus->setStyleSheet("font-size: 38px; color: #A0A0A8; padding: 0 40px 10px 0;");
  autoTuneResults = new ButtonControl(tr("Auto-Tune Results"), tr("VIEW"), "");
  autoTuneRestore = new ButtonControl(tr("Put Back My Old Numbers"), tr("RESTORE"), tr("The numbers you had before you last tapped Use These."));

  QObject::connect(autoTuneButton, &ButtonControl::clicked, [this]() {
    const QJsonObject st = QJsonDocument::fromJson(QByteArray::fromStdString(paramsMemory.get("AutoTuneStatus"))).object();
    if (st.value("active").toBool()) {
      if (ConfirmationDialog::confirm(tr("Stop Auto-Tune?\n\nWhat it has measured is kept until you start a new one."), tr("Stop"), this)) autoTuneAction("stop");
      return;
    }
    if (!params.getBool("SmartEcoCruise")) {
      ConfirmationDialog::alert(tr("Turn on Smart Eco Cruise first."), this);
      return;
    }
    const QString head = "<br><b style=\"font-size:48px; color:#FFFFFF;\">%1</b><br>%2<br>";
    ConfirmationDialog d("<b style=\"font-size:58px; color:#FFFFFF;\">" + tr("Before you start") + "</b><br>" +
      head.arg(tr("What this is for"), tr("Helping the comma learn the limits of your car.")) +
      head.arg(tr("Don't be an impediment to traffic"), tr("If someone is behind you, drive normally and try that speed later.")) +
      head.arg(tr("Do it safely, or don't do it"), tr("Never be a danger to yourself or anyone else on the road. You can skip any speed.")) +
      head.arg(tr("Do it in daylight"), tr("Holding a speed takes your attention, so do it when you can see everything around you. Pick a dry, calm day: wind and wet roads throw the numbers off.")) +
      head.arg(tr("Highway speeds are for highways only"), tr("Nowhere else. Always stay within the speed limit.")) +
      head.arg(tr("Where to do each speed"), tr("10 and 20: a neighborhood. 30: a bigger neighborhood street. 40: a city street. 50: a county road. "
                                                "60: a county road or highway. 70 and up: highway only.")),
      tr("I Understand, Start"), tr("Cancel"), true, this);
    if (d.exec()) autoTuneAction("start");
  });
  QObject::connect(autoTuneResults, &ButtonControl::clicked, [this]() {
    const QJsonObject st = QJsonDocument::fromJson(QByteArray::fromStdString(paramsMemory.get("AutoTuneStatus"))).object();
    const QJsonArray now = st.value("old").toArray(), mine = st.value("result").toArray();
    if (mine.size() != 5 || now.size() != 5) {
      ConfirmationDialog::alert(tr("No results yet. It needs at least 4 speeds, with one at 30 mph or under and one at 50 mph or over."), this);
      return;
    }
    const QStringList names {tr("Res St"), tr("City St"), tr("Co Hwy"), tr("Hwy"), tr("Fwy")};
    const QStringList speeds {"0-20 mph", "20-40 mph", "40-55 mph", "55-70 mph", "70+ mph"};
    auto range = [](const QJsonArray &b) { return QString("%1 - %2").arg(b.at(0).toDouble()).arg(b.at(1).toDouble()); };
    QStringList done;
    for (const auto &v : st.value("done").toArray()) done << QString::number(v.toInt());
    QString text = "<b style=\"font-size:58px; color:#FFFFFF;\">" + tr("Auto-Tune results") + "</b><br>" +
                   (st.value("season").toString() == "winter" ? tr("Winter set") : tr("Summer set")) +
                   (st.value("temp_f").isDouble() ? QString(" \u00B7 %1\u00B0F").arg(st.value("temp_f").toInt()) : QString()) +
                   " \u00B7 " + tr("measured at %1 mph, the rest estimated").arg(done.join(", ")) +
                   "<br><br><table width=\"100%\" cellpadding=\"12\"><tr><td>" + tr("Band") + "</td><td>" + tr("Speed") + "</td><td>" + tr("Now (kW)") +
                   "</td><td>" + tr("Your car (kW)") + "</td></tr>";
    for (int i = 0; i < 5; i++) {
      text += "<tr><td>" + names[i] + "</td><td>" + speeds[i] + "</td><td>" + range(now.at(i).toArray()) +
              "</td><td><b style=\"color:#FFFFFF;\">" + range(mine.at(i).toArray()) + "</b></td></tr>";
    }
    ConfirmationDialog d(text + "</table>", tr("Use These"), tr("Keep Mine"), true, this);
    if (d.exec()) autoTuneAction("use");
  });
  QObject::connect(autoTuneRestore, &ButtonControl::clicked, [this]() {
    if (ConfirmationDialog::confirm(tr("Put back the Power Ceiling numbers you had before Auto-Tune?"), tr("Put Them Back"), this)) autoTuneAction("restore");
  });

  for (QWidget *w : std::vector<QWidget*>{autoTuneButton, autoTuneStatus, autoTuneResults, autoTuneRestore}) {
    addItem(w);
    smartEcoBandHeaders.push_back(w);   // shown and hidden with the Power Ceiling numbers
  }
  QTimer *timer = new QTimer(this);
  QObject::connect(timer, &QTimer::timeout, [this]() { if (autoTuneStatus->isVisible()) refreshAutoTune(); });
  timer->start(2000);
  refreshAutoTune();
}

void FrogPilotControlsPanel::autoTuneAction(const QString &action) {
  paramsMemory.put("MaintAction", ("tune:" + action).toStdString());
  QTimer::singleShot(2500, this, [this]() {
    refreshAutoTune();
    for (FrogPilotParamValueControl *v : smartEcoBandValues) v->refresh();
  });
}

void FrogPilotControlsPanel::refreshAutoTune() {
  const QJsonObject st = QJsonDocument::fromJson(QByteArray::fromStdString(paramsMemory.get("AutoTuneStatus"))).object();
  autoTuneButton->setText(st.value("active").toBool() ? tr("STOP") : tr("START"));
  QString text = st.value("text").toString();
  const QJsonObject last = st.value("last").toObject();
  if (!last.isEmpty()) {
    text += "\n" + tr("Last used: %1").arg(QDateTime::fromSecsSinceEpoch((qint64)last.value("t").toDouble()).toString("MMM d")) +
            (last.value("odo_mi").isDouble() ? tr(" at %L1 mi").arg((int)last.value("odo_mi").toDouble()) : QString()) +
            (last.value("temp_f").isDouble() ? QString(" \u00B7 %1\u00B0F").arg(last.value("temp_f").toInt()) : QString()) +
            " \u00B7 " + (last.value("season").toString() == "winter" ? tr("winter set") : tr("summer set"));
  }
  autoTuneStatus->setText(text);
  autoTuneResults->setEnabled(st.value("result").toArray().size() == 5);
  autoTuneRestore->setEnabled(st.value("restore").toBool());
}

void FrogPilotControlsPanel::updateCarToggles() {
  steerRatioStock = params.getFloat("SteerRatioStock");

  if (steerRatioStock == 0.0) {
    QTimer *timer = new QTimer(this);
    timer->setInterval(1000);
    connect(timer, &QTimer::timeout, this, [this, timer]() {
      steerRatioStock = params.getFloat("SteerRatioStock");
      if (steerRatioStock != 0.0) {
        timer->stop();
        timer->deleteLater();

        FrogPilotParamValueControl *steerRatioToggle = static_cast<FrogPilotParamValueControl*>(toggles["SteerRatio"]);
        steerRatioToggle->setTitle(QString("Steer Ratio (Default: %1)").arg(steerRatioStock, 0, 'f', 2));
        steerRatioToggle->updateControl(steerRatioStock * 0.75, steerRatioStock * 1.25, "", 0.01);
        steerRatioToggle->refresh();
      }
    });
    timer->start();
  } else {
    FrogPilotParamValueControl *steerRatioToggle = static_cast<FrogPilotParamValueControl*>(toggles["SteerRatio"]);
    steerRatioToggle->setTitle(QString("Steer Ratio (Default: %1)").arg(steerRatioStock, 0, 'f', 2));
    steerRatioToggle->updateControl(steerRatioStock * 0.75, steerRatioStock * 1.25, "", 0.01);
    steerRatioToggle->refresh();
  }
}

void FrogPilotControlsPanel::updateMetric() {
  bool previousIsMetric = isMetric;
  isMetric = params.getBool("IsMetric");

  if (isMetric != previousIsMetric) {
    double distanceConversion = isMetric ? FOOT_TO_METER : METER_TO_FOOT;
    double speedConversion = isMetric ? MILE_TO_KM : KM_TO_MILE;
    params.putIntNonBlocking("CESpeed", std::nearbyint(params.getInt("CESpeed") * speedConversion));
    params.putIntNonBlocking("CESpeedLead", std::nearbyint(params.getInt("CESpeedLead") * speedConversion));
    params.putIntNonBlocking("LaneDetectionWidth", std::nearbyint(params.getInt("LaneDetectionWidth") * distanceConversion));
    params.putIntNonBlocking("MTSCLimit", std::nearbyint(params.getInt("MTSCLimit") * speedConversion));
    params.putIntNonBlocking("Offset1", std::nearbyint(params.getInt("Offset1") * speedConversion));
    params.putIntNonBlocking("Offset2", std::nearbyint(params.getInt("Offset2") * speedConversion));
    params.putIntNonBlocking("Offset3", std::nearbyint(params.getInt("Offset3") * speedConversion));
    params.putIntNonBlocking("Offset4", std::nearbyint(params.getInt("Offset4") * speedConversion));
    params.putIntNonBlocking("PauseLateralOnSignal", std::nearbyint(params.getInt("PauseLateralOnSignal") * speedConversion));
    params.putIntNonBlocking("SetSpeedOffset", std::nearbyint(params.getInt("SetSpeedOffset") * speedConversion));
    params.putIntNonBlocking("StoppingDistance", std::nearbyint(params.getInt("StoppingDistance") * distanceConversion));
  }

  FrogPilotParamValueControl *laneWidthToggle = static_cast<FrogPilotParamValueControl*>(toggles["LaneDetectionWidth"]);
  FrogPilotParamValueControl *mtscLimitToggle = static_cast<FrogPilotParamValueControl*>(toggles["MTSCLimit"]);
  FrogPilotParamValueControl *offset1Toggle = static_cast<FrogPilotParamValueControl*>(toggles["Offset1"]);
  FrogPilotParamValueControl *offset2Toggle = static_cast<FrogPilotParamValueControl*>(toggles["Offset2"]);
  FrogPilotParamValueControl *offset3Toggle = static_cast<FrogPilotParamValueControl*>(toggles["Offset3"]);
  FrogPilotParamValueControl *offset4Toggle = static_cast<FrogPilotParamValueControl*>(toggles["Offset4"]);
  FrogPilotParamValueControl *pauseLateralToggle = static_cast<FrogPilotParamValueControl*>(toggles["PauseLateralOnSignal"]);
  FrogPilotParamValueControl *setSpeedOffsetToggle = static_cast<FrogPilotParamValueControl*>(toggles["SetSpeedOffset"]);
  FrogPilotParamValueControl *stoppingDistanceToggle = static_cast<FrogPilotParamValueControl*>(toggles["StoppingDistance"]);

  if (isMetric) {
    offset1Toggle->setTitle("Speed Limit Offset (0-34 kph)");
    offset2Toggle->setTitle("Speed Limit Offset (35-54 kph)");
    offset3Toggle->setTitle("Speed Limit Offset (55-64 kph)");
    offset4Toggle->setTitle("Speed Limit Offset (65-99 kph)");

    offset1Toggle->setDescription("Set speed limit offset for limits between 0-34 kph.");
    offset2Toggle->setDescription("Set speed limit offset for limits between 35-54 kph.");
    offset3Toggle->setDescription("Set speed limit offset for limits between 55-64 kph.");
    offset4Toggle->setDescription("Set speed limit offset for limits between 65-99 kph.");

    laneWidthToggle->updateControl(0, 30, " meters", 10);

    mtscLimitToggle->updateControl(0, 99, " kph");

    offset1Toggle->updateControl(-99, 99, " kph");
    offset2Toggle->updateControl(-99, 99, " kph");
    offset3Toggle->updateControl(-99, 99, " kph");
    offset4Toggle->updateControl(-99, 99, " kph");

    pauseLateralToggle->updateControl(0, 150, " kph");
    setSpeedOffsetToggle->updateControl(0, 150, " kph");

    stoppingDistanceToggle->updateControl(0, 5, " meters");
  } else {
    offset1Toggle->setTitle("Speed Limit Offset (0-34 mph)");
    offset2Toggle->setTitle("Speed Limit Offset (35-54 mph)");
    offset3Toggle->setTitle("Speed Limit Offset (55-64 mph)");
    offset4Toggle->setTitle("Speed Limit Offset (65-99 mph)");

    offset1Toggle->setDescription("Set speed limit offset for limits between 0-34 mph.");
    offset2Toggle->setDescription("Set speed limit offset for limits between 35-54 mph.");
    offset3Toggle->setDescription("Set speed limit offset for limits between 55-64 mph.");
    offset4Toggle->setDescription("Set speed limit offset for limits between 65-99 mph.");

    laneWidthToggle->updateControl(0, 100, " feet", 10);

    mtscLimitToggle->updateControl(0, 99, " mph");

    offset1Toggle->updateControl(-99, 99, " mph");
    offset2Toggle->updateControl(-99, 99, " mph");
    offset3Toggle->updateControl(-99, 99, " mph");
    offset4Toggle->updateControl(-99, 99, " mph");

    pauseLateralToggle->updateControl(0, 99, " mph");
    setSpeedOffsetToggle->updateControl(0, 99, " mph");

    stoppingDistanceToggle->updateControl(0, 10, " feet");
  }

  laneWidthToggle->refresh();
  mtscLimitToggle->refresh();
  offset1Toggle->refresh();
  offset2Toggle->refresh();
  offset3Toggle->refresh();
  offset4Toggle->refresh();
  pauseLateralToggle->refresh();
  setSpeedOffsetToggle->refresh();
  stoppingDistanceToggle->refresh();

  previousIsMetric = isMetric;
}

void FrogPilotControlsPanel::parentToggleClicked() {
  aggressiveProfile->setVisible(false);
  conditionalSpeedsImperial->setVisible(false);
  conditionalSpeedsMetric->setVisible(false);
  modelSelectorButton->setVisible(false);
  slcPriorityButton->setVisible(false);
  standardProfile->setVisible(false);
  relaxedProfile->setVisible(false);

  openParentToggle();
}

void FrogPilotControlsPanel::subParentToggleClicked() {
  openSubParentToggle();
}

void FrogPilotControlsPanel::hideSubToggles() {
  aggressiveProfile->setVisible(false);
  conditionalSpeedsImperial->setVisible(false);
  conditionalSpeedsMetric->setVisible(false);
  modelSelectorButton->setVisible(true);
  slcPriorityButton->setVisible(false);
  standardProfile->setVisible(false);
  relaxedProfile->setVisible(false);
  for (FrogPilotDualParamControl *row : smartEcoBandRows) {
    row->setVisible(false);
  }
  for (QWidget *header : smartEcoBandHeaders) {
    header->setVisible(false);
  }
  for (ButtonControl *row : seatbeltNameRows) {
    row->setVisible(false);
  }

  for (auto &[key, toggle] : toggles) {
    bool subToggles = aolKeys.find(key.c_str()) != aolKeys.end() ||
                      smartEcoKeys.find(key.c_str()) != smartEcoKeys.end() ||
                      followWarningKeys.find(key.c_str()) != followWarningKeys.end() ||
                      seatbeltWatchKeys.find(key.c_str()) != seatbeltWatchKeys.end() ||
                      driverRemindersKeys.find(key.c_str()) != driverRemindersKeys.end() ||
                      conditionalExperimentalKeys.find(key.c_str()) != conditionalExperimentalKeys.end() ||
                      experimentalModeActivationKeys.find(key.c_str()) != experimentalModeActivationKeys.end() ||
                      fireTheBabysitterKeys.find(key.c_str()) != fireTheBabysitterKeys.end() ||
                      laneChangeKeys.find(key.c_str()) != laneChangeKeys.end() ||
                      lateralTuneKeys.find(key.c_str()) != lateralTuneKeys.end() ||
                      longitudinalTuneKeys.find(key.c_str()) != longitudinalTuneKeys.end() ||
                      mtscKeys.find(key.c_str()) != mtscKeys.end() ||
                      qolKeys.find(key.c_str()) != qolKeys.end() ||
                      speedLimitControllerKeys.find(key.c_str()) != speedLimitControllerKeys.end() ||
                      speedLimitControllerControlsKeys.find(key.c_str()) != speedLimitControllerControlsKeys.end() ||
                      speedLimitControllerQOLKeys.find(key.c_str()) != speedLimitControllerQOLKeys.end() ||
                      speedLimitControllerVisualsKeys.find(key.c_str()) != speedLimitControllerVisualsKeys.end() ||
                      visionTurnControlKeys.find(key.c_str()) != visionTurnControlKeys.end();
    toggle->setVisible(!subToggles);
  }

  closeParentToggle();
}

void FrogPilotControlsPanel::hideSubSubToggles() {
  slcPriorityButton->setVisible(false);

  for (ButtonControl *row : seatbeltNameRows) {
    row->setVisible(false);
  }
  const std::set<QString> &backTo = subParentOwner == "reminders" ? driverRemindersKeys : speedLimitControllerKeys;
  subParentOwner.clear();
  for (auto &[key, toggle] : toggles) {
    toggle->setVisible(backTo.find(key.c_str()) != backTo.end());
  }

  closeSubParentToggle();
  update();
}

void FrogPilotControlsPanel::hideEvent(QHideEvent *event) {
  hideSubToggles();
}

// Smart Eco fork: gray out the season that isn't in use so it can't be changed by accident
void FrogPilotControlsPanel::lockInactiveSeason(bool locked) {
  for (FrogPilotParamValueControl *v : smartEcoInactiveValues) {
    v->setLocked(locked);   // the buttons themselves refuse changes while locked
  }
  for (FrogPilotDualParamControl *row : smartEcoInactiveRows) {
    row->setEnabled(!locked);
    const QString base = row->property("baseStyle").toString();
    row->setStyleSheet(locked ? base + " QLabel { color: #6E6E6E; }" : base);
  }
  smartEcoInactiveTaps = 0;
}

bool FrogPilotControlsPanel::eventFilter(QObject *obj, QEvent *event) {
  if (obj == smartEcoInactiveState && event->type() == QEvent::MouseButtonPress) {
    if (!smartEcoTapTimer.isValid() || smartEcoTapTimer.elapsed() > 1500) {
      smartEcoInactiveTaps = 0;   // taps have to come within 1.5 s of each other
    }
    smartEcoTapTimer.restart();
    if (++smartEcoInactiveTaps >= 3) {
      lockInactiveSeason(false);
    }
    return true;
  }
  return FrogPilotListWidget::eventFilter(obj, event);
}
