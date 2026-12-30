#pragma once

// Smart Eco fork: Feature READMEs - what each driving feature does and how to use it, built into the comma.
// Each one opens from the README button next to its setting, and all of them are listed together in
// Settings, Service, Notes. Same four headings every time: What it does, How to turn it on, How to use it,
// Things to know. (The battery pages stay "Notes": see battery_guides.h.)

#include <map>

#include <QPushButton>
#include <QString>

#include "common/params.h"
#include "selfdrive/ui/qt/widgets/controls.h"
#include "selfdrive/ui/qt/widgets/input.h"

namespace feature_readmes {

enum Readme {
  LANE_HOLD, TURN_LANE_HOLD, POWER_CEILING,
  SMART_ECO, ECO_BAR, REGEN_COACH, SMOOTH_FOLLOW, PASSING_BOOST, REGEN_CURVES, HIGHWAY_GLIDE, NIGHT_GAP,
  STEER_CORRECTION, STEER_FRICTION, CURVE_CENTERING, LANE_POSITION, WAIT_AFTER_STOP,
  TURN_SIGNAL_REMINDER, HIGH_BEAM_REMINDER, PARKING_BRAKE, FOLLOW_WARNING, WINDSHIELD_CHECK, SEATBELT_WATCH,
  BRAKE_CLEAN, TROUBLE_CODES, PASSING_EVENTS, BOLT_EV, BATTERY_12V, MONTHLY_CHECK, PHONE_NOTIFY, MY_SETTINGS, ECO_ACCEL, CURVE_ENTRY,
  README_COUNT
};

inline QString h(const QString &text) {
  return "<br><b style=\"font-size:52px; color:#FFFFFF;\">" + text + "</b><br>";
}

inline QString mark(const QString &html) {
  return "<span style=\"background-color:#FFD000; color:#000000;\">&nbsp;" + html + "&nbsp;</span>";
}

inline QString name(Readme r) {
  switch (r) {
    case LANE_HOLD: return QObject::tr("Move Over");
    case TURN_LANE_HOLD: return QObject::tr("Ghost Lane");
    case POWER_CEILING: return QObject::tr("Power Ceiling");
    case SMART_ECO: return QObject::tr("Smart Eco Cruise");
    case ECO_BAR: return QObject::tr("Eco Bar");
    case REGEN_COACH: return QObject::tr("Regen Coach");
    case SMOOTH_FOLLOW: return QObject::tr("Smooth Follow");
    case PASSING_BOOST: return QObject::tr("Passing Boost");
    case REGEN_CURVES: return QObject::tr("Regen-First Curve Slowing");
    case HIGHWAY_GLIDE: return QObject::tr("Highway Glide");
    case NIGHT_GAP: return QObject::tr("Night Following Gap");
    case STEER_CORRECTION: return QObject::tr("Steering Correction");
    case STEER_FRICTION: return QObject::tr("Steering Friction");
    case CURVE_CENTERING: return QObject::tr("Curve Centering");
    case LANE_POSITION: return QObject::tr("Lane Position Buttons");
    case WAIT_AFTER_STOP: return QObject::tr("Wait After a Stop");
    case TURN_SIGNAL_REMINDER: return QObject::tr("Turn Signal Reminder");
    case HIGH_BEAM_REMINDER: return QObject::tr("High Beam Reminder");
    case PARKING_BRAKE: return QObject::tr("Parking Brake Reminder");
    case FOLLOW_WARNING: return QObject::tr("Following Too Close Reminder");
    case WINDSHIELD_CHECK: return QObject::tr("Windshield View Check");
    case SEATBELT_WATCH: return QObject::tr("Seatbelt Watch");
    case BRAKE_CLEAN: return QObject::tr("Brake Clean");
    case TROUBLE_CODES: return QObject::tr("Trouble Codes");
    case PASSING_EVENTS: return QObject::tr("Passing Events");
    case BOLT_EV: return QObject::tr("Bolt EV (Hatchback)");
    case BATTERY_12V: return QObject::tr("12V Battery Monitor");
    case MONTHLY_CHECK: return QObject::tr("Monthly Vehicle Check");
    case PHONE_NOTIFY: return QObject::tr("Phone Notifications");
    case MY_SETTINGS: return QObject::tr("My Settings (Save/Restore)");
    case ECO_ACCEL: return QObject::tr("Eco Acceleration Times");
    default: return QObject::tr("Curve Entry");
  }
}

inline QString title(Readme r) { return name(r) + " " + QObject::tr("README"); }

// Which plain settings switch gets which README button (README_COUNT = none). Switches with their own special
// controls (Steering Correction, Seatbelt Watch and so on) have their README in Service, Notes.
inline Readme forParam(const QString &param) {
  static const std::map<QString, Readme> m {
    {"LaneHold", LANE_HOLD}, {"TurnLaneHold", TURN_LANE_HOLD}, {"SmartEcoLimiter", POWER_CEILING},
    {"SmartEcoScoreUI", ECO_BAR}, {"SmartEcoRegenCoach", REGEN_COACH}, {"SmartEcoSmoothFollow", SMOOTH_FOLLOW},
    {"SmartEcoPassingBoost", PASSING_BOOST}, {"SmartEcoRegenCurves", REGEN_CURVES}, {"SmartEcoGlide", HIGHWAY_GLIDE},
    {"NightFollowGap", NIGHT_GAP}, {"CurveCentering", CURVE_CENTERING}, {"LaneOffsetButtons", LANE_POSITION},
    {"TurnSignalReminder", TURN_SIGNAL_REMINDER}, {"HighBeamReminderOn", HIGH_BEAM_REMINDER}, {"ParkingBrakeReminder", PARKING_BRAKE},
    {"WindshieldCheck", WINDSHIELD_CHECK},
  };
  const auto it = m.find(param);
  return it == m.end() ? README_COUNT : it->second;
}

inline QString footer() {
  return "<br><span style=\"font-size:36px; color:#9A9A9A;\">Read this while parked, never while driving. Change settings only while "
         "parked. You are always the driver: keep your hands on the wheel and your eyes on the road.</span><br><br>"
         "<span style=\"font-size:42px; color:#FFFFFF;\"><b>This is driver assist, not self-driving.</b> It doesn't replace your "
         "attention, and it doesn't take away your responsibility if something happens. Stay alert. Every careless driver makes it "
         "harder for the rest of us.</span>";
}

inline QString laneHold() {
  return "<b style=\"font-size:60px; color:#FFFFFF;\">Move Over README</b><br>" +
         h("What it does") +
         "For cyclists, people walking, parked cars or traffic edging into your lane. You steer the car over in the lane yourself "
         "and hold it there. After a few seconds the car takes over and keeps that spot while you pass, then eases back to the "
         "center.<br>" +
         h("How to turn it on") +
         "Settings, Controls, Lateral Tuning, Move Over. Set <b>Hold After</b> (how long you hold the spot before it takes over) "
         "and <b>Hold For</b> (how long it keeps the spot).<br>" +
         h("How to use it") +
         "1. Above 20 mph on a straight road, steer the car over to where you want it and keep it there. "
         "While you steer over, the wheel feels normal for the first 2 seconds, then the car eases off most of its pull toward center so it's easier to hold.<br>"
         "2. A faded strip at the top counts down: <b>Move over in 3…</b> A faint blue path shows the spot.<br>"
         "3. When the count ends, the strip turns solid and counts down the hold: <b>Move over · 8 s</b>. The solid blue path "
         "is where the car is being held. You can relax your hands on the wheel.<br>"
         "4. When the time runs out, the car eases back to the center by itself, about 6 inches a second.<br>" +
         h("Things to know") +
         "&bull; Moving the wheel again, a curve, dropping under 20 mph, losing the lane lines or a lane change ends it right away.<br>"
         "&bull; It won't start with your turn signal on or coming out of a turn. Relax the wheel for a moment after the turn first.<br>"
         "&bull; Steering around something won't set it off: braking, slowing down hard, or steering back toward center cancels it.<br>"
         "&bull; If it ever starts when you didn't mean it to, raise Hold After.<br>"
         "&bull; It holds up to about 3 ft either way, past the line included. Where you put the car is your call.<br>"
         "&bull; The green path is where the driving model wants to go. The blue path is where Move Over is holding the car.<br>"
         "&bull; Each hold is saved in the drive log: when it started, how far from center, and for how long.<br>" +
         footer();
}

inline QString turnLaneHold() {
  return "<b style=\"font-size:60px; color:#FFFFFF;\">Ghost Lane README</b><br>" +
         h("What it does") +
         "When the lane lines can't be trusted, openpilot can hunt sideways toward whatever lane it guesses. Ghost Lane draws faint "
         "dashed ghost lines where your lane was and keeps the car in it instead. It covers:<br>"
         "&bull; Gaps in the paint, worn or faint lines, and the dark.<br>"
         "&bull; The far side of an intersection, where faint paint makes the lane look much wider.<br>"
         "&bull; A turn lane opening beside you: it keeps the same distance from the line that stayed put.<br>"
         "&bull; openpilot grabbing a line in the next lane.<br>" +
         h("How to turn it on") +
         "Settings, Controls, Lateral Tuning, Ghost Lane.<br>" +
         h("How to use it") +
         "Nothing to do. It works by itself on straight roads above about 20 mph. While it's working, the ghost lines show on the "
         "road as faint dashed lines and a blue path shows where the car is being kept. There's no banner: the ghost lines are "
         "the sign it's working.<br>" +
         h("Things to know") +
         "&bull; It holds where the car was before the lines went bad, not where it had started to drift.<br>"
         "&bull; Up to 10 seconds through a gap, up to 15 seconds beside a turn lane, or until real paint is back.<br>"
         "&bull; It lets go the moment you signal or steer, on a curve, or when time is up. Want the turn lane? Signal or steer "
         "into it.<br>"
         "&bull; If it still can't hold, the gap in the paint was longer than it can bridge.<br>"
         "&bull; It can't help on snow-covered roads: with no lane to remember, there's nothing to hold.<br>"
         "&bull; It isn't the same as <b>Move Over</b>, where you choose the spot yourself.<br>" +
         footer();
}

inline QString powerCeiling() {
  return "<b style=\"font-size:60px; color:#FFFFFF;\">Power Ceiling README</b><br>" +
         mark("<b>Before your first drive with Power Ceiling, read all of this.</b>") + "<br>" +
         h("What it does") +
         "When openpilot controls your speed, Power Ceiling limits how much motor power it uses to accelerate, by speed band. "
         "The result is smoother, more controlled, more efficient driving. The gas pedal always overrides it, and braking is "
         "never limited.<br>" +
         h("How to turn it on") +
         "Settings, Controls, Smart Eco Cruise, Power Ceiling. Then set the kW ceiling for each speed band (summer and winter sets, picked by date) "
         "and <b>Allowed Slowdown On Climbs</b>.<br>" +
         h("The default numbers are NOT your numbers") +
         mark("The default values came from one modified Chevy Bolt.") + " Tires, wheels, mods, weather and how you drive all "
         "change the numbers. You will need to adjust them so the limits fit your car.<br>" +
         h("Auto-Tune: let the comma find your numbers") +
         mark("<b>Don't be an impediment to traffic. Do it safely, or don't do it.</b>") + " Never be a danger to yourself or anyone else. Highway speeds "
         "are for highways only, always within the speed limit. Do it in daylight, when you can see everything around you.<br>"
         "Tap START on Auto-Tune, then hold each speed for about 15 seconds, any order, over as many drives as you like. 10 and 20: a neighborhood. "
         "30: a bigger neighborhood street. 40: a city street. 50: a county road. 60: a county road or highway. 70 and up: highway only. The bottom of the "
         "screen says what's left. You can skip any speed; it estimates the rest from the ones you did (at least 4, with one at 30 or under and one at 50 or "
         "over). A calm day gives the best numbers. When you're parked, VIEW shows your numbers next to the old ones. Nothing changes until you tap Use "
         "These, and RESTORE puts the old ones back. Run it once for summer and once for winter.<br>" +
         h("Or find them by hand") +
         "1. Set your Bolt's driver display to show the <b>power meter</b> on the right side, instead of the moving green ball. "
         "That's the only way to see your actual power output while driving.<br>"
         "2. Drive normally and watch how much power it takes to hold steady at the speeds you drive most, for example 30, 45 "
         "and 60 mph.<br>"
         "3. Set each band's ceiling a little above what it takes to hold that speed. That's your own zone for your car.<br>"
         "Note: the comma shows <b>motor output</b> only, not everything the car uses (heat, A/C, lights, the 12V system). "
         "The car's power meter and the comma won't always match.<br>" +
         h("Things to know") +
         "&bull; " + mark("<b>Don't impede traffic.</b>") + " If you're holding people up, press the gas or raise the ceiling. "
         "This is for efficient driving, not for chasing a high score.<br>"
         "&bull; On climbs, the car may slow down by up to your Allowed Slowdown before it holds speed anyway.<br>"
         "&bull; Don't change settings while driving. Pull over or wait until you're parked.<br>" +
         footer();
}

// Same four headings as the others, for the shorter READMEs
inline QString page(Readme r, const QString &what, const QString &on, const QString &use, const QString &know) {
  return "<b style=\"font-size:60px; color:#FFFFFF;\">" + title(r) + "</b><br>" +
         h("What it does") + what + "<br>" + h("How to turn it on") + on + "<br>" +
         h("How to use it") + use + "<br>" + h("Things to know") + know + footer();
}

inline QString otherReadme(Readme r) {
  const QString eco = "Settings, Controls, Smart Eco Cruise, ";
  const QString lat = "Settings, Controls, Lateral Tuning, ";
  const QString rem = "Settings, Controls, Driver Reminders, ";
  switch (r) {
    case SMART_ECO: return page(r,
      "Tracks the energy your drive uses and helps you use less. It logs every trip, scores your driving 0-10, and adds optional "
      "features that make openpilot's speed control gentler on the battery.",
      "Settings, Controls, Smart Eco Cruise. Each feature inside has its own switch and its own README.",
      "Turn on the pieces you want: Eco Bar to see how you're doing, Regen Coach for stops, Power Ceiling, Smooth Follow, Highway "
      "Glide and Regen-First Curve Slowing for openpilot's speed control.",
      "&bull; The logging and scores only watch. They never change how the car drives.<br>"
      "&bull; The speed-control features only work while openpilot controls your speed. The gas pedal always overrides them.<br>");
    case ECO_BAR: return page(r,
      "A slim see-through bar along the bottom of the driving screen: your ECO score (0-10), motor output, and efficiency.",
      eco + "Show Eco Bar. The Eco Bar switches below it pick which numbers show.",
      "Glance at it, don't watch it. The ECO score compares the motor power you're using with what your speed needs: 10 means you're "
      "using only what's needed, and hard acceleration pulls it down. The efficiency number takes the same color as the ECO score.<br>"
      "Green lines are earned in two stages. Hold an ECO score of 9.5 or better with your foot on the gas for 10 seconds "
      "straight and the road edges turn green; keep it up 10 more seconds and the two lines of your own lane turn green too. "
      "Letting off the pedal, pushing too hard, or stopping sends both straight back, and you earn them again from the start.",
      "&bull; Motor output is the motor only, not heat, A/C or the 12V system.<br>"
      "&bull; The ECO score is a running average, so it reacts over a few seconds, not instantly.<br>");
    case REGEN_COACH: return page(r,
      "While you slow down, the bottom edge of the screen shows how you're stopping. Green runs from the center to the left: that's regen, the "
      "motor braking and charging the battery, with the power in the center and a blue current flowing into the battery. Red runs from the center "
      "to the right: that's the friction brakes, and the center says Brakes. You'll see both when the car uses both.",
      eco + "Regen Coach.",
      "Keep it green: start slowing earlier and more gently so regen does the work.",
      "&bull; Below about 5 mph the car always finishes the stop on the friction brakes, so a little red right at a stop is normal.<br>"
      "&bull; The battery says Full or Cold when the car is holding regen back.<br>");
    case SMOOTH_FOLLOW: return page(r,
      "When the car ahead keeps changing speed every few seconds, openpilot stops copying every change. It follows their average "
      "speed, keeps a little extra gap, and slows on regen only.",
      eco + "Smooth Follow.",
      "Nothing to do. It works by itself while openpilot controls your speed.",
      "&bull; If the car ahead really brakes or the gap closes fast, normal following with full braking comes back at once.<br>"
      "&bull; Only while openpilot controls your speed.<br>");
    case PASSING_BOOST: return page(r,
      "Behind a car that Smooth Follow has flagged as erratic, your left turn signal tells openpilot you've decided it's safe to "
      "pass. Lane change assist steers over, and once the car is partly in the next lane it speeds up toward your set speed + 25 mph, "
      "using up to Passing Power.",
      eco + "Passing Boost, and set Passing Power (default 80 kW).",
      "Check that it's safe and legal to pass, then signal left. You decide when to pass; it only allows the power.",
      "&bull; To cancel, flip the signal right before you're over, or touch the brake.<br>"
      "&bull; It only works behind a car Smooth Follow has flagged.<br>"
      "&bull; " + mark("You are responsible for deciding it's safe and legal to pass.") + "<br>");
    case REGEN_CURVES: return page(r,
      "When openpilot slows for a curve, it keeps the slowdown gentle enough to stay on regen instead of the friction brakes.",
      eco + "Regen-First Curve Slowing.",
      "Nothing to do. It works by itself while openpilot controls your speed.",
      "&bull; If the car is far over the curve's speed, normal braking comes back so it still slows in time.<br>"
      "&bull; It doesn't change slowing for cars ahead or for stops.<br>");
    case HIGHWAY_GLIDE: return page(r,
      "Above 35 mph with openpilot controlling speed, the car coasts down hills and lets speed float a little above your set speed "
      "instead of regenerating, then glides back down.",
      eco + "Highway Glide, and set Glide Above Set Speed.",
      "Nothing to do. It works by itself on downhill stretches.",
      "&bull; It turns off for close or slower cars ahead and for curves.<br>"
      "&bull; Keep Glide Above Set Speed small enough that you stay within the speed limit.<br>");
    case NIGHT_GAP: return page(r,
      "After dark, when openpilot controls your speed, it keeps a bigger gap to the car ahead: at least your Night Gap, whatever "
      "personality is picked.",
      "Settings, Controls, Night Following Gap.",
      "Nothing to do. It switches on by itself after dark. By day nothing changes.",
      "&bull; It's set for the worst case: a car ahead with no working brake lights. The camera also judges distance less precisely at night.<br>"
      "&bull; Capped at about 100 m, as far as the camera reliably keeps the car ahead.<br>"
      "&bull; The Following Too Close Reminder is separate and keeps its own numbers.<br>");
    case STEER_CORRECTION: return page(r,
      "Sets how hard openpilot works to fix a steady miss, like a curve it's under-turning or a steady crosswind.",
      lat + "Steering Correction. 0.10 is stock.",
      "If the car keeps running wide in curves, raise it in small steps (0.05 at a time) and test on roads you know.",
      "&bull; " + mark("Takes effect the next time you start the car.") + " Turn the car off and back on after changing it.<br>"
      "&bull; Too high can make the wheel feel like it's hunting back and forth. If that happens, go back down a step.<br>"
      "&bull; Change it only while parked.<br>");
    case STEER_FRICTION: return page(r,
      "A small extra push that gets the wheel moving smoothly instead of in steps (turn, stop, hold, turn).",
      lat + "Steering Friction.",
      "Raise it if the steering feels choppy or notchy through curves; lower it if the wheel feels twitchy or darty on straights.",
      "&bull; Default 0.12 (stock was 0.05). It's a minimum: a higher learned value still wins.<br>"
      "&bull; Small changes make a big difference. Change it only while parked.<br>");
    case CURVE_CENTERING: return page(r,
      "Keeps the car from drifting wide in curves. When the camera sees a curve coming up (about 3 seconds ahead), it eases the car "
      "about 6 inches toward the inside of the curve, holds it there through the curve, and eases back once the road straightens.",
      lat + "Curve Centering.",
      "Nothing to do. It works by itself on curves while openpilot is steering.",
      "&bull; If a tire still gets within a foot of a line, it steers back firmer.<br>"
      "&bull; Only above about 20 mph with both lane lines clearly visible.<br>");
    case LANE_POSITION: return page(r,
      "Shows arrows on the driving screen to set where the car sits in its lane: 1 inch per tap, up to 10 inches left or right.",
      lat + "Lane Position Buttons.",
      "Tap the arrows while stopped to set your preferred spot in the lane. Centered means right between the lane lines.",
      "&bull; " + mark("Don't tap buttons on the screen while driving.") + " Set it while stopped.<br>"
      "&bull; Works above about 20 mph when both lane lines are clearly visible; otherwise the car steers as normal.<br>"
      "&bull; Turning this off hides the arrows, and the position you set stays. Hidden and set to Centered, steering is stock.<br>");
    case WAIT_AFTER_STOP: return page(r,
      "After a full stop, Always On Lateral doesn't steer again until you pass this speed. Right after a stop, the car ahead can "
      "pull the steering off your lane, like when it turns.",
      "Settings, Controls, Wait After a Stop Until. 0 = off.",
      "After a stop, you steer until you pass the set speed, then openpilot picks the steering back up.",
      "&bull; Expect to steer yourself when pulling away from a stop.<br>");
    case TURN_SIGNAL_REMINDER: return page(r,
      "Shows an amber \"Turn signal is still on\" banner with a flashing arrow, and one soft chime, when your signal is still on 5 "
      "seconds after a lane change or turn, or after about 15 seconds of signaling above 25 mph with no lane change.",
      rem + "Turn Signal Reminder.",
      "Cancel your signal and the banner clears.",
      "&bull; Slowing down, braking or stopped with the signal on counts as waiting to turn, so it stays quiet, even right "
      "after moving into a turn lane.<br>"
      "&bull; It only counts again once you're back up to speed.<br>"
      "&bull; Switching the signal off, even for a second, starts it over, so lane after lane in traffic won't set it off.<br>");
    case HIGH_BEAM_REMINDER: return page(r,
      "One soft chime and a 5-second banner when your high beams may be bothering someone. It never touches the lights.",
      rem + "High Beam Reminder.",
      "Day: \"High beams on\" after 3 seconds.<br>"
      "Night with automatic high beams on: never.<br>"
      "Night with manual high beams: a car close ahead for 3 seconds shows a reminder to use automatic high beams. On for 60 seconds "
      "with no car ahead (or 3 seconds in Park) also reminds you.",
      "&bull; The comma sees cars ahead in your lane, not oncoming cars.<br>"
      "&bull; A quick flash-to-pass never counts.<br>");
    case PARKING_BRAKE: return page(r,
      "When you're stopped with the parking brake on, a red brake symbol and \"Parking Brake\" stay at the bottom center of the screen.",
      rem + "Parking Brake Reminder.",
      "Handy at a drive-through or a long light, when you're looking up and not at the dash. It works in any gear, and goes away when you "
      "release the parking brake or the car moves.",
      "&bull; Display only: no sound, and it never sets or releases the brake.<br>");
    case FOLLOW_WARNING: return page(r,
      "Warns you when you're following too close, in two steps, whether openpilot is engaged, on Always On Lateral, or off.",
      rem + "Following Too Close Reminder, and set Yellow Below Gap and Red Below Gap.",
      "Yellow: the gap stays under your setting for 2 seconds. Red: the gap drops under the red setting, or you're closing fast "
      "enough to hit in under 2.5 seconds. Back off until it clears.",
      "&bull; " + mark("Alert only: it never steers, brakes or slows the car.") + "<br>"
      "&bull; Accelerating hard toward the car ahead skips the wait.<br>"
      "&bull; Quiet with your turn signal on.<br>");
    case WINDSHIELD_CHECK: return page(r,
      "Watches the road camera for a fogged or blocked windshield.",
      rem + "Windshield View Check.",
      "When the view stays blurry, a yellow warning comes up with one chime and stays until the view clears. Clear the windshield "
      "in front of the comma (defrost, wipe it clean).",
      "&bull; openpilot can't be engaged until the view clears.<br>"
      "&bull; Heavy fog outside can set it off too, since the camera can't tell the difference.<br>"
      "&bull; Turn it off if something stuck on the glass in front of the camera (like a bug) keeps setting it off.<br>");
    case TROUBLE_CODES: return page(r,
      "Reads the trouble codes stored in the car's modules and shows what each one means. Read-only: it never clears codes and "
      "can't send anything that controls the car.",
      "Settings, Vehicle, Read Trouble Codes, READ.",
      "1. While parked, tap READ.<br>"
      "2. Turn the car off and back on. The scan runs once at startup and adds a few seconds that one time.<br>"
      "3. Settings, Vehicle, Last Trouble Code Scan, VIEW shows the list.<br>"
      "4. Tap Send to Phone to get the list as a notification (Phone Notifications must be set up).",
      "&bull; Results also show on the Car Tools page in Fleet Manager.<br>"
      "&bull; It tries three kinds of request, because not every module answers on the comma's connection. An empty result "
      "doesn't always mean there are no codes. A real scan tool is still the final word.<br>"
      "&bull; Codes are never cleared, on purpose.<br>");
    case PASSING_EVENTS: return page(r,
      "When a car you're passing with Passing Boost speeds up alongside you, the comma saves a note: when and where, speeds before "
      "and during the pass, and when you pressed the accelerator. The drive is bookmarked so the footage is kept.",
      "It's part of Passing Boost. Nothing extra to turn on.",
      "Settings, Vehicle, Passing Events, VIEW. Clear List deletes the notes (bookmarked footage is not affected).",
      "&bull; The notes stay on the comma. Nothing is sent anywhere.<br>");
    case BOLT_EV: return page(r,
      "The 2022-23 Bolt EV and the longer Bolt EUV share the same openpilot support, so the comma may identify an EV as an EUV. "
      "This switch tells it you have the EV, so the steering math uses the EV's real wheelbase (2.60 m) and weight.",
      "Settings, Vehicle, Bolt EV (Hatchback). Turn it on only if your car is the Bolt EV hatchback, not the EUV.",
      "Set it once while parked, then restart the car.",
      "&bull; " + mark("Takes effect the next time you start the car.") + " Turn the car off and back on after changing it. "
      "The comma doesn't need a reboot.<br>"
      "&bull; Leave it off on a Bolt EUV.<br>");
    case BATTERY_12V: return page(r,
      "Watches the 12V battery while parked: low, cold and repeated-low warnings, the 6-Hour 12V Test, and a history of each battery.",
      "Settings, Service, 12V Battery Monitor. Set <b>Battery Type</b> to match the label on your 12V: Lead-acid (regular or "
      "AGM) or LiFePO4. It sets the low warning for you.",
      "&bull; One 12V reading is taken per park, right before the comma shuts itself off. Your Device Shutdown Timer sets how long "
      "the battery has rested.<br>"
      "&bull; <b>Low warnings:</b> one low reading is mentioned once when you start the car, and a good reading clears it. If it reads "
      "low more than once in two weeks, you're told to charge it and have it load tested, at most once a day.<br>"
      "&bull; <b>6-Hour 12V Test:</b> tap START. The comma stays on for 6 hours after you shut the car "
      "off and reads the 12V at 1 and 15 minutes, 30 minutes, 2, 4 and 6 hours, logged with date, time and mileage. 12V Test "
      "Reminder sets when you're reminded that one is due.<br>"
      "&bull; <b>New 12V Battery Installed:</b> starts a new entry in the battery history so you can see how long each one lasts.<br>"
      "&bull; <b>12V Correction:</b> if a meter on the battery posts doesn't match the comma, tap Enter with the car off and type what "
      "the meter says at that moment. The comma saves the difference and uses it for the 12V warnings, tests and history. The comma's "
      "own low-battery shutoff stays on its raw reading.<br>"
      "&bull; <b>12V load test:</b> tap Enter and type the rated amps on the label and the amps the tester measured. It shows the "
      "plain percentage of the rating: 80% or more is good, 70 to 79% is worn but still working, under 70% is time to replace. "
      "Charge the battery fully first, or a low result only means charge and retest.<br>"
      "&bull; <b>12V Fully Charged:</b> logs when you fully charged it with a battery charger.",
      "&bull; " + mark("Don't charge the car during a 6-Hour 12V Test,") + " or the test is canceled.<br>"
      "&bull; It's a monitoring aid, not a battery test. Use a real load test for that (see 12V Load Test Notes).<br>"
      "&bull; Off: no warnings, and the comma always shuts off on your normal timer.<br>");
    case BRAKE_CLEAN: return page(r,
      "Your Bolt slows with regen nearly all the time, so the brake rotors rust from lack of use. About once a month, Brake Clean gets the real "
      "brakes working. It's done after 10 presses where the brakes did the work, not after a set time, and it picks up where it left off on your next drive.",
      "Settings, Service, Monthly vehicle check, Brake clean. Pick 1 or 3 months, or tap Start any time. If normal driving already uses the brakes "
      "enough, it skips the reminder.",
      "<b>Let the car do it:</b> use autopilot. Easy slowdowns use the brakes instead of regen, and the car also slows for lower speed limits ahead, "
      "like a 40 zone at the bottom of a 55 hill or the road after an off-ramp. Your speed limit settings stay the way you have them: no signs, no alerts. "
      "Tap the gas to skip a slowdown.<br>"
      "<b>I'll do it:</b> brake a little firmer than usual with the pedal. The comma only counts, it never touches the brakes. A light press "
      "only gets regen, so it doesn't count.",
      "&bull; Service saves the date, the mileage it started and finished at, and who did it.<br>"
      "&bull; Hard braking always works like normal, with everything the car has.<br>"
      "&bull; On a long hill it takes turns between the brakes and regen so the brakes stay cool.<br>"
      "&bull; Speed limits come from the offline map. Download your area, and know that some back roads don't have a limit listed.<br>"
      "&bull; Watch your mirror: slow down where it won't surprise the car behind you.<br>"
      "&bull; It takes off light rust. It can't fix deep pitting.<br>");
    case MONTHLY_CHECK: return page(r,
      "Service reminders for the things that are easy to forget: fluid levels, emergency kit, tire rotation and pressure, "
      "windshield, wipers and the cabin air filter. Each one has its own switch.",
      "Settings, Service, Monthly vehicle check. Turn on the reminders you want. The mileage comes from the car by itself; if it can't, a Set odometer button shows up.",
      "When a reminder is due, do the job, then tap its button (Checked, Rotated and so on) to log it and start the count again.",
      "&bull; Tire pressure: always set it cold, to your driver's door-jamb sticker, and never above the tire's sidewall maximum. "
      "Use a gauge, not the dash.<br>"
      "&bull; With Phone Notifications on, each new reminder is also sent to your phone.<br>");
    case PHONE_NOTIFY: return page(r,
      "Sends one notification to your phone for each new service reminder, and lets you send Notes and trouble code reports to "
      "your phone, through the free ntfy app.",
      "Settings, Service, Phone notifications. Pick a channel name, then subscribe to that same name in the ntfy app on your phone.",
      "Use the test button to check it works. After that it's automatic: service reminders arrive on their own, and Notes and "
      "trouble codes have a Send to Phone button.",
      "&bull; Anyone who knows your channel name can read it, so keep the name hard to guess.<br>"
      "&bull; The comma needs an internet connection to send.<br>"
      "&bull; Phone Setup Notes walks through the ntfy app step by step.<br>");
    case MY_SETTINGS: return page(r,
      "Keeps a copy of every setting where a reinstall or reset can't erase it.",
      "Settings, Device, My Settings (Survives Reinstall).",
      "&bull; <b>Save</b> keeps a copy of your current settings, replacing the previous copy.<br>"
      "&bull; <b>Restore</b> puts them all back and reboots the comma.",
      "&bull; Save again whenever you change something you want to keep.<br>"
      "&bull; " + mark("Restore reboots the comma.") + " Only do it while parked.<br>"
      "&bull; Device identity and update bookkeeping are not copied, so updates and comma connect aren't confused.<br>");
    case ECO_ACCEL: return page(r,
      "When the Eco acceleration profile is selected, these set how gently openpilot speeds up: seconds from a stop to 30 mph, and "
      "from 30 to 60 mph (on-ramps and highway build-up).",
      "Settings, Controls, pick the Eco acceleration profile, then set Eco: 0-30 mph Time and Eco: 30-60 mph Time.",
      "Higher numbers are gentler. Start with the defaults and adjust in small steps.",
      "&bull; Braking is not affected.<br>"
      "&bull; Only while openpilot controls your speed. The gas pedal always overrides it.<br>"
      "&bull; " + mark("Don't impede traffic:") + " if you're holding people up, press the gas or lower the times.<br>");
    case CURVE_ENTRY: return page(r,
      "Sets how far ahead (seconds, at highway speed) the steering watches a curve building so it can ease into it.",
      "Settings, Controls, Lateral Tuning, Curve Entry. Needs Use Lateral Jerk on. Default 2.0 s.",
      "Higher starts turning in earlier and rounder. Lower waits and turns in later. City speeds use 70% of the setting.",
      "&bull; " + mark("Changing it reboots the comma.") + " Only change it while parked.<br>"
      "&bull; Change it in small steps and test on roads you know.<br>");
    default: return page(r,
      "Just for fun. If the driver or the front passenger is unbuckled once the car is rolling (about 3 mph, Drive or Reverse), the "
      "screen calls them out by name in the banner style you pick, and some styles switch to the driver camera so they see themselves.",
      rem + "Seatbelt Watch. Pick a Banner Style and enter the names.",
      "Nothing to do. Buckle up and it clears.",
      "&bull; Only the two front belts are reported by the car.<br>"
      "&bull; The passenger side only goes off if that belt was buckled first and then comes off while moving. Opening that door, or a bag on the seat, never sets it off.<br>"
      "&bull; Display only: it never touches the car. The \"Pull Over\" style is just words.<br>");
  }
}

inline QString html(Readme r) {
  switch (r) {
    case LANE_HOLD: return laneHold();
    case TURN_LANE_HOLD: return turnLaneHold();
    case POWER_CEILING: return powerCeiling();
    default: return otherReadme(r);
  }
}

inline void show(Readme r, QWidget *parent) {
  if (r == POWER_CEILING) Params().putBool("PowerCeilingReadmeRead", true);
  ConfirmationDialog::rich(html(r), parent);
}

// A settings toggle with a README button next to it
class ReadmeParamControl : public ParamControl {
public:
  ReadmeParamControl(const QString &param, const QString &title, const QString &desc, const QString &icon, Readme r,
                     QWidget *parent = nullptr) : ParamControl(param, title, desc, icon, parent) {
    QPushButton *btn = new QPushButton(QObject::tr("README"), this);
    btn->setFixedSize(220, 100);
    btn->setStyleSheet(R"(
      QPushButton { padding: 0; border-radius: 50px; font-size: 35px; font-weight: 500; color: #E4E4E4; background-color: #393939; }
      QPushButton:pressed { background-color: #4a4a4a; }
    )");
    hlayout->insertWidget(hlayout->indexOf(&toggle), btn);
    hlayout->insertSpacing(hlayout->indexOf(&toggle), 20);
    QObject::connect(btn, &QPushButton::clicked, [r, this]() { feature_readmes::show(r, this); });
  }
};

}  // namespace feature_readmes
