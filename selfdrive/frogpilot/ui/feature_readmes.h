#pragma once

// Smart Eco fork: Feature READMEs - what each driving feature does and how to use it, built into the comma.
// Each one opens from the README button next to its setting, and all of them are listed together in
// Settings, Service, Notes. Same four headings every time: What it does, How to turn it on, How to use it,
// Things to know. (The battery pages stay "Notes": see battery_guides.h.)

#include <QPushButton>
#include <QString>

#include "common/params.h"
#include "selfdrive/ui/qt/widgets/controls.h"
#include "selfdrive/ui/qt/widgets/input.h"

namespace feature_readmes {

enum Readme { LANE_HOLD, TURN_LANE_HOLD, POWER_CEILING };

inline QString h(const QString &text) {
  return "<br><b style=\"font-size:52px; color:#FFFFFF;\">" + text + "</b><br>";
}

inline QString mark(const QString &html) {
  return "<span style=\"background-color:#FFD000; color:#000000;\">&nbsp;" + html + "&nbsp;</span>";
}

inline QString title(Readme r) {
  switch (r) {
    case LANE_HOLD: return QObject::tr("Lane Hold README");
    case TURN_LANE_HOLD: return QObject::tr("Turn Lane Hold README");
    default: return QObject::tr("Power Ceiling README");
  }
}

inline QString footer() {
  return "<br><span style=\"font-size:36px; color:#9A9A9A;\">Read this while parked, never while driving. Change settings only while "
         "parked. You are always the driver: keep your hands on the wheel and your eyes on the road.</span><br><br>"
         "<span style=\"font-size:42px; color:#FFFFFF;\"><b>This is driver assist, not self-driving.</b> It doesn't replace your "
         "attention, and it doesn't take away your responsibility if something happens. Stay alert. Every careless driver makes it "
         "harder for the rest of us.</span>";
}

inline QString laneHold() {
  return "<b style=\"font-size:60px; color:#FFFFFF;\">Lane Hold README</b><br>" +
         h("What it does") +
         "For cyclists, people walking, parked cars or odd traffic. You steer the car over in the lane yourself and hold it "
         "there. After a few seconds the car takes over and keeps that spot for a while, then eases back to the center.<br>" +
         h("How to turn it on") +
         "Settings, Controls, Lateral Tuning, Lane Hold. Set <b>Hold After</b> (how long you hold the spot before it takes over) "
         "and <b>Hold For</b> (how long it keeps the spot).<br>" +
         h("How to use it") +
         "1. Above 20 mph on a straight road, steer the car over to where you want it and keep it there.<br>"
         "2. A faded strip at the top counts down: <b>Lane hold in 3…</b> A faint blue path shows the spot.<br>"
         "3. When the count ends, the strip turns solid and counts down the hold: <b>Lane hold · 12 s</b>. The solid blue path "
         "is where the car is being held. You can relax your hands on the wheel.<br>"
         "4. When the time runs out, the car eases back to the center by itself.<br>" +
         h("Things to know") +
         "&bull; Moving the wheel again, a curve, dropping under 20 mph, losing the lane lines or a lane change ends it right away.<br>"
         "&bull; It holds up to about 3 ft either way, past the line included. Where you put the car is your call.<br>"
         "&bull; The green path is where the driving model wants to go. The blue path is where Lane Hold is keeping the car.<br>"
         "&bull; Each hold is saved in the drive log: when it started, how far from center, and for how long.<br>" +
         footer();
}

inline QString turnLaneHold() {
  return "<b style=\"font-size:60px; color:#FFFFFF;\">Turn Lane Hold README</b><br>" +
         h("What it does") +
         "When a turn lane opens beside you, the lane suddenly looks wider and openpilot can slide toward the new middle or into "
         "the turn lane. Turn Lane Hold keeps the car the same distance from the line that stayed put until the lane is normal again.<br>" +
         h("How to turn it on") +
         "Settings, Controls, Lateral Tuning, Turn Lane Hold.<br>" +
         h("How to use it") +
         "Nothing to do. It works by itself on straight roads above about 20 mph. While it's working, the top of the screen shows "
         "<b>Turn lane hold</b> and a blue path shows where the car is being kept.<br>" +
         h("Things to know") +
         "&bull; It kicks in within half a second (a quarter second at night).<br>"
         "&bull; It lets go the moment you signal or steer, on a curve, or after 15 seconds.<br>"
         "&bull; Want the turn lane? Signal or steer into it, and it lets go.<br>"
         "&bull; It isn't the same as <b>Lane Hold</b>, where you choose the spot yourself.<br>" +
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
         h("How to find your own numbers") +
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

inline QString html(Readme r) {
  switch (r) {
    case LANE_HOLD: return laneHold();
    case TURN_LANE_HOLD: return turnLaneHold();
    default: return powerCeiling();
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
