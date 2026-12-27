#include "selfdrive/frogpilot/ui/maintenance_settings.h"

#include <algorithm>
#include <functional>

#include <QColor>
#include <QDateTime>
#include <QHBoxLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRandomGenerator>
#include <QRegularExpression>
#include <QVBoxLayout>

#include "selfdrive/frogpilot/ui/battery_guides.h"
#include "selfdrive/frogpilot/ui/feature_readmes.h"
#include "selfdrive/ui/qt/widgets/input.h"

static const QString CHOICE_STYLE = R"(
  QPushButton { border-radius: 30px; font-size: 38px; font-weight: 500; height: 90px; padding: 0 30px;
                color: #E4E4E4; background-color: #393939; }
  QPushButton:pressed { background-color: #4a4a4a; }
  QPushButton:checked { background-color: #1F6BFF; color: white; }
)";
static const QString GREEN_STYLE = R"(
  QPushButton { border-radius: 30px; font-size: 40px; font-weight: 600; height: 90px; padding: 0 35px;
                color: white; background-color: #36A43A; }
  QPushButton:pressed { background-color: #2B8530; }
)";

// ---------- MaintRow ----------

MaintRow::MaintRow(const QString &title, const QString &onParam, QWidget *parent, const QString &offText)
    : QFrame(parent), onParam(onParam), offText(offText.isEmpty() ? tr("Reminder off") : offText) {
  QHBoxLayout *h = new QHBoxLayout(this);
  h->setContentsMargins(0, 20, 0, 20);
  h->setSpacing(18);

  QVBoxLayout *left = new QVBoxLayout();
  left->setSpacing(6);
  titleLabel = new QLabel(title, this);
  statusLabel = new QLabel(this);
  statusLabel->setWordWrap(true);
  left->addWidget(titleLabel);
  left->addWidget(statusLabel);
  h->addLayout(left, 1);

  right = new QHBoxLayout();
  right->setSpacing(16);
  h->addLayout(right);

  if (!onParam.isEmpty()) {
    toggle = new Toggle(this);
    toggle->setFixedSize(150, 100);
    if (params.getBool(onParam.toStdString())) toggle->togglePosition();
    h->addWidget(toggle);
    QObject::connect(toggle, &Toggle::stateChanged, [this](bool on) {
      params.putBool(this->onParam.toStdString(), on);
      refreshEnabled();
    });
  }
  refreshEnabled();
}

void MaintRow::addChoices(const QString &param, const QStringList &labels, const QString &customParam, const QString &customPrompt) {
  QButtonGroup *group = new QButtonGroup(this);
  group->setExclusive(true);
  const std::string key = param.toStdString();
  const int current = atoi(params.get(key).c_str());
  QStringList all = labels;
  if (!customParam.isEmpty()) all << tr("Custom");
  for (int i = 0; i < all.size(); i++) {
    QPushButton *b = new QPushButton(all[i], this);
    b->setCheckable(true);
    b->setChecked(i == current);
    b->setStyleSheet(CHOICE_STYLE);
    group->addButton(b, i);
    right->addWidget(b);
    extras.push_back(b);
  }
  const int customId = customParam.isEmpty() ? -1 : labels.size();
  QObject::connect(group, QOverload<int>::of(&QButtonGroup::buttonClicked), [=](int id) {
    if (id == customId) {
      const std::string ck = customParam.toStdString();
      QString v = InputDialog::getText(customPrompt, this, tr("Miles, 500 to 100,000"), false, 1, QString::fromStdString(params.get(ck)));
      bool ok; int mi = v.remove(',').toInt(&ok);
      if (!ok || mi < 500 || mi > 100000) {
        group->button(atoi(params.get(key).c_str()))->setChecked(true);   // cancelled: keep the old choice
        return;
      }
      params.put(ck, std::to_string(mi));
    }
    params.put(key, std::to_string(id));
  });
  refreshEnabled();
}

QPushButton *MaintRow::addButton(const QString &text, bool green, bool alwaysShown) {
  QPushButton *b = new QPushButton(text, this);
  b->setStyleSheet(green ? GREEN_STYLE : CHOICE_STYLE);
  right->addWidget(b);
  if (!alwaysShown) extras.push_back(b);
  refreshEnabled();
  return b;
}

void MaintRow::setStatus(const QString &text, bool isDue) {
  status = text;
  due = isDue;
  refreshEnabled();
}

void MaintRow::refreshEnabled() {
  const bool on = onParam.isEmpty() || params.getBool(onParam.toStdString());
  titleLabel->setStyleSheet(QString("font-size: 50px; font-weight: 500; color: %1;").arg(on ? "#FFFFFF" : "#6A6A6A"));
  statusLabel->setStyleSheet(QString("font-size: 38px; color: %1;").arg(!on ? "#5A5A5A" : due ? "#F5A742" : "#A0A0A0"));
  statusLabel->setText(on ? status : offText);
  for (QWidget *w : extras) w->setVisible(on);
}

// ---------- Panel ----------

FrogPilotMaintenancePanel::FrogPilotMaintenancePanel(SettingsWindow *parent) : FrogPilotListWidget(parent) {
  QLabel *title = new QLabel(tr("Service"), this);
  title->setStyleSheet("font-size: 62px; font-weight: 600; color: white; padding-top: 10px;");
  addItem(title);
  QLabel *note = new QLabel(tr("Reminders are a convenience. Follow your owner's manual for required service."), this);
  note->setWordWrap(true);
  note->setStyleSheet("font-size: 38px; color: #A0A0A0; padding-bottom: 10px;");
  addItem(note);

  // master switch + odometer
  MaintRow *master = new MaintRow(tr("All maintenance reminders"), "MaintEnabled", this);
  odoBtn = master->addButton(tr("Set odometer"), false);
  QObject::connect(odoBtn, &QPushButton::clicked, [this]() {
    QString v = InputDialog::getText(tr("Odometer (miles)"), this, tr("Type the number on your dash"), false, 1);
    bool ok; double mi = v.remove(',').toDouble(&ok);
    if (ok && mi > 0 && mi < 1000000) sendAction(QString("odo:%1").arg(mi, 0, 'f', 0));
  });
  QObject::connect(master->toggle, &Toggle::stateChanged, this, &FrogPilotMaintenancePanel::updateVisibility);
  QObject::connect(parent, &SettingsWindow::closeParentToggle, this, &FrogPilotMaintenancePanel::showTop);
  addItem(master);
  rows["odometer"] = master;
  topItems = {title, note, master};

  // Groups: the top level shows one row per group; tapping Open shows that group's page (Back returns)
  auto groupRow = [&](const QString &group, const QString &title, bool reminders) {
    MaintRow *r = new MaintRow(title, "", this);
    QObject::connect(r->addButton(tr("Open"), false), &QPushButton::clicked, [this, group]() { openGroup(group); });
    addItem(r);
    groupRows[group] = r;
    if (reminders) remindersGroupRows.push_back(r);
    return r;
  };
  groupRow("monthly", tr("Monthly vehicle check"), false);   // fluids, kit, tires, visibility and the 12V battery: always shown
  groupRow("notify", tr("Phone notifications"), false);
  groupRow("notes", tr("Notes"), false)->setStatus(tr("Feature READMEs, 12V charging, 12V load test, phone setup"), false);   // every Notes page in one place, always shown

  auto heading = [&](const QString &group, const QString &text, bool sub = false) {
    QLabel *h = new QLabel(text, this);
    h->setStyleSheet(sub ? "font-size: 54px; font-weight: 600; color: white; padding-top: 30px;"
                         : "font-size: 62px; font-weight: 600; color: white; padding-top: 10px;");
    addItem(h);
    groups[group].push_back(h);
    if (sub) itemRows.push_back(h);   // reminder sub-sections hide with "All maintenance reminders" off
  };
  auto addRow = [&](const QString &key, MaintRow *r, const QString &group) {
    addItem(r);
    itemRows.push_back(r);
    rows[key] = r;
    groups[group].push_back(r);
    return r;
  };

  heading("monthly", tr("Monthly vehicle check"));
  heading("monthly", tr("Fluids and emergency kit"), true);
  MaintRow *monthly = addRow("monthly", new MaintRow(tr("Fluid levels"), "MaintMonthlyOn", this), "monthly");
  QObject::connect(monthly->addButton(tr("Checked"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Coolant, brake fluid and washer fluid levels checked?\nSee your owner's manual for proper levels."), tr("Checked"), "done:monthly");
  });

  MaintRow *kit = addRow("kit", new MaintRow(tr("Emergency kit"), "MaintKitOn", this), "monthly");
  QObject::connect(kit->addButton(tr("Checked"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Kit checked?\nGauge, inflator, flashlight, tools, jump pack, sealant or spare, gloves, triangle, blanket.\n"
                   "Lithium jump packs and inflators charged?"), tr("Checked"), "done:kit");
  });

  heading("monthly", tr("Tires and rotation"), true);
  MaintRow *tire = addRow("tire_rotation", new MaintRow(tr("Tire rotation"), "MaintTireRotOn", this), "monthly");
  tire->addChoices("MaintTireRotInterval", {"2,500", "5,000", "7,500"}, "MaintTireRotCustom", tr("Rotate every how many miles?"));
  QObject::connect(tire->addButton(tr("Rotated"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Log a tire rotation today?\nInspect the brakes while the wheels are off."), tr("Rotated"), "done:tire_rotation");
  });

  MaintRow *lastRot = addRow("tire_history", new MaintRow(tr("Rotated before setting this up?"), "", this), "monthly");
  lastRot->setStatus(tr("Enter the odometer at your last rotation (set the odometer first)"), false);
  QObject::connect(lastRot->addButton(tr("Enter"), false), &QPushButton::clicked, [this]() {
    QString v = InputDialog::getText(tr("Odometer at last rotation"), this, tr("At or below the current odometer"), false, 1);
    bool ok; double mi = v.remove(',').toDouble(&ok);
    if (ok && mi >= 0) sendAction(QString("lastrot:%1").arg(mi, 0, 'f', 0));
  });

  MaintRow *after = addRow("after_rotation", new MaintRow(tr("After a rotation"), "MaintAfterRotOn", this), "monthly");
  torqueBtn = after->addButton("", false);
  psiBtn = after->addButton("", false);
  auto editNum = [this](const char *key, const QString &prompt, int lo, int hi) {
    QString v = InputDialog::getText(prompt, this, QString("%1 to %2").arg(lo).arg(hi), false, 1, QString::fromStdString(params.get(key)));
    bool ok; int n = v.toInt(&ok);
    if (ok && n >= lo && n <= hi) params.put(key, std::to_string(n));
    refresh();
  };
  QObject::connect(torqueBtn, &QPushButton::clicked, [=]() { editNum("MaintLugTorque", tr("Lug nut torque (ft-lb)"), 40, 200); });
  QObject::connect(psiBtn, &QPushButton::clicked, [this]() {
    // No pressure advice: the driver checks their own car and tires first
    if (!ConfirmationDialog::confirm(tr("Have you checked the pressure on your driver's door-jamb sticker and the maximum printed "
                                        "on your tire's sidewall?\n\nNever set it above the sidewall maximum."), tr("I've Checked"), this)) {
      return;
    }
    QString v = InputDialog::getText(tr("Cold tire pressure (psi)"), this, tr("20 to 60, half psi allowed"), false, 1,
                                     QString::fromStdString(params.get("MaintPressureTarget")));
    bool ok; double n = v.toDouble(&ok);
    const double tmax = QString::fromStdString(params.get("MaintTireMaxPsi")).toDouble();
    const double sticker = QString::fromStdString(params.get("MaintPlacardPsi")).toDouble();
    const double safeTop = std::max(qRound(tmax * 0.9 * 2) / 2.0, sticker);
    if (ok && tmax > 0 && n > safeTop) {
      ConfirmationDialog::alert(tr("That's above your safe range (up to %1 psi; your tires' max is %2 psi).").arg(safeTop).arg(tmax), this);
      return;
    }
    if (ok && n >= 20 && n <= 60 && acceptAbovePlacard(qRound(n * 2) / 2.0)) {
      params.put("MaintPressureTarget", QString::number(qRound(n * 2) / 2.0).toStdString());
    }
    refresh();
  });
  QObject::connect(after->addButton(tr("Checked"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Lug nuts torqued and pressures set?"), tr("Checked"), "done:after_rotation");
  });

  MaintRow *pressure = addRow("pressure", new MaintRow(tr("Tire pressure check"), "MaintPressureOn", this), "monthly");
  QObject::connect(pressure->addButton(tr("More"), false), &QPushButton::clicked, [this]() {
    ConfirmationDialog::rich("<b style=\"font-size:52px; color:#FFFFFF;\">" + tr("Tire pressure") + "</b><br><br>" +
      "<span style=\"background-color:#FFD000; color:#000000;\">&nbsp;\u26A0\uFE0F " +
      tr("Set your tires to the pressure on your <b>driver's door-jamb sticker</b>, checked cold. <b>Never go above the "
         "\"Max. Press.\" on the tire's sidewall.</b> Don't use numbers from online posts or videos.") + "&nbsp;</span><br><br>" +
      "<span style=\"background-color:#FFD000; color:#000000;\">&nbsp;\u26A0\uFE0F <b>" + tr("Tire pressure rises 3-6 psi while driving. That's normal.") +
      "</b> " + tr("Always check and set pressure <b>cold</b> (before driving, or after the car has sat 3+ hours). "
                   "<b>Never let air out of hot tires.</b>") + "&nbsp;</span><br><br>" +
      "<b>" + tr("Only add or adjust air with the car fully stopped and the tires cold:") + "</b> " +
      tr("parked 3+ hours, or driven less than a mile. Right after driving, tires read 3-6 psi higher, so numbers at the gas "
         "station after a drive aren't the real cold pressure.") + "<br><br>" +
      "<b>" + tr("Safe range: from your door sticker pressure up to 10% under your tires' max (50 psi max: up to 45).") + "</b> " +
      tr("The door sticker pressure is the vehicle manufacturer's recommendation. Running above it is your choice and at "
         "your own risk; the creators and developers of this software accept no liability. ") +
      tr("The door sticker pressure is set so the tires carry the car's full rated load, so never run below it. "
         "Loaded up? Keep the total weight of people and cargo under the limit on your door sticker. Towing: check your "
         "owner's manual first.") + "<br><br>" +
      "<b>" + tr("Use a tire gauge, not the dash.") + "</b> " +
      tr("The car's tire pressure reading can be off by a few psi compared with a gauge. It often reads lower, and it changes "
         "with temperature.") + "<br><br>" +
      "<b>" + tr("No gauge? Use the car's Tire Fill Alert.") + "</b> " +
      tr("In Park with the parking brake set and the car on (hazards off), add air. The turn signal flashes while you fill, and "
         "the horn <b>chirps once</b> at the sticker pressure. <b>Several honks</b> means too much: let some air out until it "
         "chirps once.") + "<br><br><b>" +
      tr("Tire Fill Alert is great when it's raining or snowing and you need to fill up quickly without stopping to use a gauge.") +
      "</b> " + tr("It isn't a substitute for checking your tires with a gauge. Use it as an aid, or as a last resort."), this);
  });
  QObject::connect(pressure->addButton(tr("Checked"), true), &QPushButton::clicked, [this]() {
    // Each check logs what the tires were set to (cold); the comma adds the date, time and outside temperature
    double tmax = QString::fromStdString(params.get("MaintTireMaxPsi")).toDouble();
    if (tmax <= 0) {
      tmax = askTireMax();
      if (tmax <= 0) return;   // required
    }
    QString v = InputDialog::getText(tr("What pressure did you set them to, cold? (psi)"), this,
                                     tr("Your tires' max is %1 psi").arg(tmax), false, 1,
                                     QString::fromStdString(params.get("MaintPressureTarget")));
    bool ok; double psi = v.toDouble(&ok);
    if (!ok || psi < 15 || psi > 80) return;
    const double placard = QString::fromStdString(params.get("MaintPlacardPsi")).toDouble();
    const double top = std::max(qRound(tmax * 0.9 * 2) / 2.0, placard);   // safe range top: 10% under the max, never below the sticker
    if (psi > top) {   // refused: no "are you sure"
      ConfirmationDialog::alert(tr("That's above your safe range (up to %1 psi; your tires' max is %2 psi). "
                                   "Let air out to within the safe range, checked cold.").arg(top).arg(tmax), this);
      return;
    }
    if (placard > 0 && psi < placard &&
        !ConfirmationDialog::confirm(tr("That's below your door sticker pressure (%1 psi). Your tires may not carry a full load "
                                        "safely.").arg(placard), tr("Yes, I Checked"), this)) {
      return;
    }
    if (!acceptAbovePlacard(qRound(psi * 2) / 2.0)) return;
    sendAction(QString("done:pressure:%1").arg(qRound(psi * 2) / 2.0));
  });
  QLabel *psiWarning = new QLabel("<span style=\"background-color:#FFD000; color:#000000;\">&nbsp;\u26A0\uFE0F " +
    tr("Set your tires to the pressure on your <b>driver's door-jamb sticker</b>, checked cold. <b>Never go above the "
       "\"Max. Press.\" printed on the tire's sidewall.</b> Don't use numbers from online posts or videos; every tire and car "
       "is different. Only add or adjust air with the car fully stopped and the tires cold (parked 3+ hours, or driven less "
       "than a mile); right after driving they read 3-6 psi higher. Never let air out of hot tires. "
       "Tap More for using a gauge, loads, and the car's Tire Fill Alert.") + "&nbsp;</span>", this);
  psiWarning->setWordWrap(true);
  psiWarning->setStyleSheet("font-size: 38px; padding: 0 0 10px 0;");
  addItem(psiWarning);
  itemRows.push_back(psiWarning);
  groups["monthly"].push_back(psiWarning);

  // My Tires: brand, model, size, sidewall max, door sticker pressure, and when they were installed
  MaintRow *tiresRow = addRow("my_tires", new MaintRow(tr("My tires"), "", this), "monthly");
  QObject::connect(tiresRow->addButton(tr("Edit"), false), &QPushButton::clicked, [this]() { editTires(); });
  QObject::connect(tiresRow->addButton(tr("New Tires Installed"), false), &QPushButton::clicked, [this]() {
    if (!ConfirmationDialog::confirm(tr("Log new tires installed today?\n\nThis restarts the rotation count and starts the "
                                        "lug nut check (re-torque after 50 miles)."), tr("New Tires"), this)) return;
    if (editTires()) sendAction("newtires:");
  });

  // Brake Clean: about once a month, 10 presses where the real brakes did the work, by the driver or by the car
  MaintRow *clean = addRow("brake_clean", new MaintRow(tr("Brake clean"), "MaintBrakeCleanOn", this), "monthly");
  clean->addChoices("MaintBrakeCleanMonths", {tr("1 mo"), tr("3 mo")});
  cleanBtn = clean->addButton(tr("Start"), true, true);   // works with the reminder off too
  QObject::connect(cleanBtn, &QPushButton::clicked, [this]() {
    const QJsonObject st = QJsonDocument::fromJson(QByteArray::fromStdString(paramsMemory.get("MaintStatus"))).object();
    if (st.value("clean_running").toBool()) {
      confirmDone(tr("Stop the brake clean that's in progress?"), tr("Stop It"), "clean:cancel");
      return;
    }
    if (!params.getBool("SmartEcoCruise")) {
      ConfirmationDialog::alert(tr("Turn on Smart Eco Cruise first (Settings, Controls). It's what counts the brake presses."), this);
      return;
    }
    const QString car = tr("Let the car do it: use autopilot, it slows with the real brakes"), you = tr("I'll do it: brake a little firmer with the pedal");
    const QString pick = MultiOptionDialog::getSelection(tr("Brake clean: who does it?"), {car, you}, "", this);
    if (!pick.isEmpty()) sendAction(pick == car ? "clean:car" : "clean:you");
  });

  heading("monthly", tr("Visibility"), true);
  MaintRow *windshield = addRow("windshield", new MaintRow(tr("Clean windshield"), "MaintWindshieldOn", this), "monthly");
  windshield->addChoices("MaintWindshieldMonths", {tr("1 mo"), tr("3 mo")});
  QObject::connect(windshield->addButton(tr("Cleaned"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Windshield cleaned inside and out today?"), tr("Cleaned"), "done:windshield");
  });

  MaintRow *wipers = addRow("wipers", new MaintRow(tr("Wipers"), "MaintWipersOn", this), "monthly");
  wipers->addChoices("MaintWipersMonths", {tr("6 mo"), tr("12 mo")});
  QObject::connect(wipers->addButton(tr("Replaced"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Wiper blades checked or replaced today?"), tr("Done"), "done:wipers");
  });

  MaintRow *cabin = addRow("cabin", new MaintRow(tr("Cabin air filter"), "MaintCabinOn", this), "monthly");
  cabin->addChoices("MaintCabinInterval", {"12,000", "22,500"}, "MaintCabinCustom", tr("Replace every how many miles?"));
  QObject::connect(cabin->addButton(tr("Replaced"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Cabin air filter replaced today?"), tr("Replaced"), "done:cabin");
  });

  // ---------- 12V Battery (moved here from Controls: all the battery work in one place) ----------
  QLabel *battHeading = new QLabel(tr("12V Battery"), this);
  battHeading->setStyleSheet("font-size: 54px; font-weight: 600; color: white; padding-top: 30px;");
  addItem(battHeading);
  groups["monthly"].push_back(battHeading);

  ParamControl *monitorToggle = new ParamControl("Battery12VMonitor", tr("12V Battery Monitor"), tr("Watches the 12V battery while parked: low, cold and repeated-low warnings, the 6-Hour 12V Test, and a history of each battery. Off: no warnings, and the comma always shuts off on your normal timer."), "", this);
  QObject::connect(monitorToggle, &ToggleControl::toggleFlipped, this, &FrogPilotMaintenancePanel::updateVisibility);
  addItem(monitorToggle);
  groups["monthly"].push_back(monitorToggle);

  // Smart Eco fork: which 12V is installed. battery12vd sets the low warning and starts learning over when it changes
  std::vector<QString> typeOptions{tr("Lead-acid"), tr("LiFePO4")};
  batteryTypeControl = new FrogPilotButtonParamControl("Battery12VType", tr("Battery Type"), tr("What's on the label of the 12V battery in the car now. Lead-acid covers regular and AGM batteries. This sets the low warning (lead-acid 12.2 V, LiFePO4 13.0 V) and what counts as charging, and starts learning what's normal over again. It cancels a 6-Hour 12V Test that's running."), "", typeOptions, 300);
  addItem(batteryTypeControl);
  batteryItems.push_back(batteryTypeControl);

  // Smart Eco fork: 12V load test as the plain percentage of the battery's rating (testers score "health" their own way)
  MaintRow *load = new MaintRow(tr("12V load test"), "", this);
  addItem(load);
  rows["loadtest"] = load;
  batteryItems.push_back(load);
  QObject::connect(load->addButton(tr("Enter"), true), &QPushButton::clicked, [this]() { enterLoadTest(); });
  QObject::connect(load->addButton(tr("Pass"), false), &QPushButton::clicked, [this]() {
    confirmDone(tr("Log a passed 12V load test today?\n(If you have the amps, use Enter instead.)"), tr("Log it"), "loadtest:pass");
  });
  QObject::connect(load->addButton(tr("Fail"), false), &QPushButton::clicked, [this]() {
    confirmDone(tr("Log a failed 12V load test today?\n(If you have the amps, use Enter instead.)"), tr("Log it"), "loadtest:fail");
  });

  // Smart Eco fork: 12V Correction. The driver types what a meter on the battery says; battery12vd saves the difference
  correctionRow = new MaintRow(tr("12V Correction"), "", this);
  addItem(correctionRow);
  batteryItems.push_back(correctionRow);
  QObject::connect(correctionRow->addButton(tr("Enter"), true), &QPushButton::clicked, [this]() { enterMeterReading(); });
  QObject::connect(correctionRow->addButton(tr("Reset"), false), &QPushButton::clicked, [this]() {
    if (ConfirmationDialog::confirm(tr("Go back to the comma's own 12V reading?\n\nThis cancels a 6-Hour 12V Test that's running and starts "
                                       "learning what's normal over again."), tr("Reset"), this)) {
      paramsMemory.put("Battery12VMeter", "reset");
      QTimer::singleShot(1500, this, &FrogPilotMaintenancePanel::refresh);
    }
  });

  // The car's outside temperature (read while it's on): compare with the dash; the 12V test uses it for warm or cold
  outsideTempLabel = new LabelControl(tr("Outside temperature (from the car)"), "");
  addItem(outsideTempLabel);
  batteryItems.push_back(outsideTempLabel);

  std::vector<QString> whenOptions{tr("Start the Car"), tr("Park")};
  FrogPilotButtonParamControl *whenControl = new FrogPilotButtonParamControl("Rest12VPromptWhen", tr("12V Test Reminder"), tr("When a 6-Hour 12V Test is due, a reminder pops up while the car is on and in Park. Start the car: right after you start it, before you drive off (the test then runs after your next shutoff). Park: the moment you shift into Park at the end of a drive."), "", whenOptions, 300);
  addItem(whenControl);
  batteryItems.push_back(whenControl);

  FrogPilotParamValueControl *warnControl = new FrogPilotParamValueControl("SmartEco12VWarn", tr("12V Low Warning Below"), tr("One 12V reading is taken per park, right before the comma shuts itself off (your Device Shutdown Timer sets how long the battery has rested). Warn when it drops below this. Battery Type sets this for you: 12.2 V for lead-acid (about half charged), 13.0 V for LiFePO4 (about 30% left)."), "",
                                                                           11.5, 13.5, std::map<int, QString>(), this, false, " V", 1, 0.1);
  addItem(warnControl);
  batteryItems.push_back(warnControl);
  lowWarnControl = warnControl;

  // Smart Eco fork: record a new 12V battery (starts a new entry in the battery history)
  newBatteryButton = new ButtonControl(tr("New 12V Battery Installed"), tr("RECORD"),
    tr("Starts a new entry in the 12V battery history with today's date, so you can see how long each battery lasts. "
       "Warnings start fresh for the new battery. A different install date can be entered in Fleet Manager."));
  QObject::connect(newBatteryButton, &ButtonControl::clicked, [this]() {
    QStringList types = {"Lead-acid (flooded)", "AGM", "LiFePO4", "Other"};
    QString type = MultiOptionDialog::getSelection(tr("Battery type"), types, "", this);
    if (type.isEmpty()) return;
    if (ConfirmationDialog::confirm(tr("Record a new %1 battery installed today?").arg(type), tr("Record"), this)) {
      params.put("SmartEco12VInstallRequest", (QString::number(QDateTime::currentSecsSinceEpoch()) + "|" + type).toStdString());
    }
  });
  addItem(newBatteryButton);

  // Smart Eco fork: 6-Hour 12V Test (replaced the daily 2-hour parked test)
  restTestButton = new ButtonControl(tr("6-Hour 12V Test"), tr("START"), "");
  QObject::connect(restTestButton, &ButtonControl::clicked, [this]() {
    if (restTestBusy()) {
      if (ConfirmationDialog::confirm(tr("Cancel the 12V test that's in progress?"), tr("Cancel Test"), this)) {
        params.put("Rest12VArm", "cancel");
      }
    } else if (!odometerSet()) {
      ConfirmationDialog::alert(tr("The odometer isn't known yet. Take a short drive so the comma can read it from the car, or type it in: Settings, Service, Set odometer.\n\n"
                                   "Each 12V test is logged with the date, time and mileage, so results can be tracked over the life of the battery."), this);
    } else if (ConfirmationDialog::confirm(tr("Start the 6-Hour 12V Test?\n\n"
                                              "If you just parked, it starts now, counting from when you shut the car off. Otherwise it starts "
                                              "the next time you shut the car off. The comma stays on for 6 hours and reads the 12V at "
                                              "1 and 15 minutes, 30 minutes, 2, 4 and 6 hours, logged with the date, time and mileage.\n\n"
                                              "DO NOT charge the car until it's done, or the test is canceled and you won't get a result.\n\n"
                                              "This is a monitoring aid, not a battery test."), tr("Start"), this)) {
      params.put("Rest12VArm", "monthly");
    }
    refreshRestTest(true);
  });
  addItem(restTestButton);


  // Smart Eco fork: log a full charge with a battery charger (date and time)
  chargedButton = new ButtonControl(tr("12V Fully Charged"), tr("LOG"), "");
  QObject::connect(chargedButton, &ButtonControl::clicked, [this]() {
    if (ConfirmationDialog::confirm(tr("Log that the 12V was fully charged with a battery charger, as of now?"), tr("Log It"), this)) {
      params.put("Rest12VLastCharge", std::to_string(QDateTime::currentSecsSinceEpoch()));
      refreshLastCharge();
    }
  });
  addItem(chargedButton);
  refreshLastCharge();

  // Smart Eco fork: Notes for this section, scrollable (all Notes are also listed together at the bottom of Service)
  QLabel *battNotesHeading = new QLabel(tr("Notes"), this);
  battNotesHeading->setStyleSheet("font-size: 46px; font-weight: 600; color: #C8C8C8; padding-top: 20px;");
  addItem(battNotesHeading);
  batteryItems.push_back(battNotesHeading);

  chargeGuideButton = new ButtonControl(tr("12V Charging Notes"), tr("READ"),
    tr("How to fully charge the 12V battery with a battery charger before a test, and again after."));
  QObject::connect(chargeGuideButton, &ButtonControl::clicked, [this]() { battery_guides::show(battery_guides::CHARGING, this); });
  addItem(chargeGuideButton);

  loadGuideButton = new ButtonControl(tr("12V Load Test Notes"), tr("READ"),
    tr("How to remove the 12V battery safely, get it load tested out of the car, and put it back."));
  QObject::connect(loadGuideButton, &ButtonControl::clicked, [this]() { battery_guides::show(battery_guides::LOAD_TEST, this); });
  addItem(loadGuideButton);
  batteryItems.push_back(newBatteryButton);
  batteryItems.push_back(restTestButton);
  batteryItems.push_back(chargedButton);
  batteryItems.push_back(chargeGuideButton);
  batteryItems.push_back(loadGuideButton);

  for (QWidget *w : batteryItems) groups["monthly"].push_back(w);

  heading("notify", tr("Phone notifications"));
  // Phone notifications (phone_notifyd): one push per new service reminder, through the free ntfy app
  notifyRow = new MaintRow(tr("Phone notifications"), "PhoneNotify", this, tr("Off"));
  QObject::connect(notifyRow->addButton(tr("Setup Notes"), false, true), &QPushButton::clicked, [this]() {
    ConfirmationDialog::rich(battery_guides::phoneSetupGuide(), this);
  });
  QObject::connect(notifyRow->addButton(tr("Set Up"), false), &QPushButton::clicked, [this]() {
    QString current = QString::fromStdString(params.get("PhoneNotifyChannel"));
    if (current.isEmpty()) {
      const QString chars = "abcdefghjkmnpqrstuvwxyz23456789";
      current = "bolt-";
      for (int i = 0; i < 10; i++) current += chars[QRandomGenerator::global()->bounded(chars.size())];
    }
    QString v = InputDialog::getText(tr("Channel name"), this,
                                     tr("Subscribe to this same name in the free ntfy app on your phone. Keep it hard to guess."),
                                     false, 6, current);
    v.remove(QRegularExpression("[^A-Za-z0-9_-]"));
    if (!v.isEmpty()) params.put("PhoneNotifyChannel", v.left(64).toStdString());
    refresh();
  });
  notifyTestBtn = notifyRow->addButton(tr("Test"), false);
  QObject::connect(notifyTestBtn, &QPushButton::clicked, [this]() {
    paramsMemory.putBool("PhoneNotifyTest", true);
    QTimer::singleShot(1500, this, &FrogPilotMaintenancePanel::refresh);
  });
  addItem(notifyRow);
  groups["notify"].push_back(notifyRow);

  // All Notes together (the same pages as in each section, so they're easy to find)
  heading("notes", tr("Notes"));
  auto noteButton = [&](const QString &title, const QString &desc, std::function<void()> open) {
    ButtonControl *b = new ButtonControl(title, tr("READ"), desc);
    QObject::connect(b, &ButtonControl::clicked, open);
    addItem(b);
    groups["notes"].push_back(b);
  };
  // Smart Eco fork: every feature README (the same pages as the README buttons next to each setting)
  QLabel *readmeHeading = new QLabel(tr("Feature READMEs"), this);
  readmeHeading->setStyleSheet("font-size: 54px; font-weight: 600; color: white; padding-top: 30px;");
  addItem(readmeHeading);
  groups["notes"].push_back(readmeHeading);
  for (int i = 0; i < feature_readmes::README_COUNT; i++) {
    const feature_readmes::Readme rr = static_cast<feature_readmes::Readme>(i);
    noteButton(feature_readmes::title(rr), "", [this, rr]() { feature_readmes::show(rr, this); });
  }
  QLabel *notesHeading = new QLabel(tr("Battery and phone notes"), this);
  notesHeading->setStyleSheet("font-size: 54px; font-weight: 600; color: white; padding-top: 30px;");
  addItem(notesHeading);
  groups["notes"].push_back(notesHeading);
  noteButton(tr("12V Charging Notes"), tr("How to fully charge the 12V battery with a battery charger before a test, and again after."),
             [this]() { battery_guides::show(battery_guides::CHARGING, this); });
  noteButton(tr("12V Load Test Notes"), tr("How to remove the 12V battery safely, get it load tested out of the car, and put it back."),
             [this]() { battery_guides::show(battery_guides::LOAD_TEST, this); });
  noteButton(tr("Phone Setup Notes"), tr("How to get service reminders and these notes on your phone with the free ntfy app."),
             [this]() { ConfirmationDialog::rich(battery_guides::phoneSetupGuide(), this); });

  timer = new QTimer(this);
  QObject::connect(timer, &QTimer::timeout, this, &FrogPilotMaintenancePanel::refresh);
  updateVisibility();
}

bool FrogPilotMaintenancePanel::acceptAbovePlacard(double psi) {
  // Above the manufacturer's recommended (door sticker) pressure: the driver accepts the risk. Asked again only for a
  // higher pressure than the one already accepted; the acceptance is saved with the date.
  const double placard = QString::fromStdString(params.get("MaintPlacardPsi")).toDouble();
  if (placard <= 0 || psi <= placard) return true;
  const QJsonObject ack = QJsonDocument::fromJson(QByteArray::fromStdString(params.get("MaintAbovePlacardAck"))).object();
  if (ack.value("psi").toDouble() >= psi && ack.value("placard").toDouble() == placard) return true;
  const QString text = tr("%1 psi is the pressure on your door sticker, recommended by the vehicle manufacturer. You entered %2 psi.\n\n"
                          "Running above the recommended pressure is your choice and at your own risk. By tapping I Accept, you "
                          "acknowledge that you do so at your own risk, and that the creators and developers of this software "
                          "accept no liability.").arg(placard).arg(psi);
  if (!ConfirmationDialog::confirm(text, tr("I Accept"), this)) return false;
  QJsonObject rec;
  rec["psi"] = psi;
  rec["placard"] = placard;
  rec["t"] = (double)QDateTime::currentSecsSinceEpoch();
  params.put("MaintAbovePlacardAck", QJsonDocument(rec).toJson(QJsonDocument::Compact).toStdString());
  return true;
}

bool FrogPilotMaintenancePanel::editTires() {
  // Brand, model and size are optional; the sidewall max and the door sticker pressure are required
  auto ask = [this](const char *key, const QString &title, const QString &hint, int minLen) -> QString {
    return InputDialog::getText(title, this, hint, false, minLen, QString::fromStdString(params.get(key)));
  };
  // Cancel at any step stops here and keeps what was already saved
  QString brand = ask("MaintTireBrand", tr("Tire brand"), tr("Optional, for example Michelin"), -1);
  if (brand.isNull()) return false;
  QString model = ask("MaintTireModel", tr("Tire model"), tr("Optional, for example CrossClimate2"), -1);
  if (model.isNull()) return false;
  QString size = ask("MaintTireSize", tr("Tire size"), tr("Optional, from the sidewall, for example 215/50R17"), -1);
  if (size.isNull()) return false;
  if (askTireMax() <= 0) return false;
  params.put("MaintTireBrand", brand.trimmed().left(40).toStdString());
  params.put("MaintTireModel", model.trimmed().left(40).toStdString());
  params.put("MaintTireSize", size.trimmed().toUpper().left(20).toStdString());
  QString v = ask("MaintPlacardPsi", tr("Door sticker pressure (psi)"), tr("From the sticker on the driver's door jamb"), 1);
  bool ok; double n = v.toDouble(&ok);
  const double tmax = QString::fromStdString(params.get("MaintTireMaxPsi")).toDouble();
  if (ok && n >= 20 && n <= tmax) params.put("MaintPlacardPsi", QString::number(qRound(n * 2) / 2.0).toStdString());
  refresh();
  return true;
}

double FrogPilotMaintenancePanel::askTireMax() {
  QString v = InputDialog::getText(tr("Tire max pressure (psi)"), this,
                                   tr("The \"Max. Press.\" printed on your tire's sidewall"), false, 1,
                                   QString::fromStdString(params.get("MaintTireMaxPsi")));
  bool ok; double n = v.toDouble(&ok);
  if (!ok || n < 30 || n > 100) return 0;
  params.put("MaintTireMaxPsi", QString::number(qRound(n * 2) / 2.0).toStdString());
  refresh();
  return n;
}

void FrogPilotMaintenancePanel::confirmDone(const QString &prompt, const QString &yes, const QString &action) {
  if (ConfirmationDialog::confirm(prompt, yes, this)) sendAction(action);
}

void FrogPilotMaintenancePanel::sendAction(const QString &action) {
  paramsMemory.put("MaintAction", action.toStdString());
  QTimer::singleShot(1500, this, &FrogPilotMaintenancePanel::refresh);
}

void FrogPilotMaintenancePanel::openGroup(const QString &group) {
  currentGroup = group;
  emit openParentToggle();
  updateVisibility();
  refresh();
}

void FrogPilotMaintenancePanel::showTop() {
  if (currentGroup.isEmpty()) return;
  currentGroup.clear();
  emit closeParentToggle();
  updateVisibility();
  refresh();
}

void FrogPilotMaintenancePanel::updateVisibility() {
  const bool top = currentGroup.isEmpty();
  const bool on = params.getBool("MaintEnabled");
  const bool battery = params.getBool("Battery12VMonitor");
  for (QWidget *w : topItems) w->setVisible(top);
  for (auto &[group, row] : groupRows) {
    const bool reminders = std::find(remindersGroupRows.begin(), remindersGroupRows.end(), row) != remindersGroupRows.end();
    row->setVisible(top && (on || !reminders));
  }
  for (auto &[group, widgets] : groups) {
    for (QWidget *w : widgets) {
      bool show = group == currentGroup;
      if (show && std::find(itemRows.begin(), itemRows.end(), w) != itemRows.end()) show = on;
      if (show && std::find(batteryItems.begin(), batteryItems.end(), w) != batteryItems.end()) show = battery;
      w->setVisible(show);
    }
  }
  update();
}

void FrogPilotMaintenancePanel::refresh() {
  refreshRestTest();
  refreshLastCharge();
  if (batteryTypeControl) batteryTypeControl->syncFromParam();
  if (lowWarnControl) lowWarnControl->refresh();
  if (correctionRow) {
    const QJsonObject live = QJsonDocument::fromJson(QByteArray::fromStdString(paramsMemory.get("Battery12VLive"))).object();
    const QString answer = live.value("answer").toString();
    const QString text = live.isEmpty() ? tr("Waiting for a reading") : live.value("text").toString();
    correctionRow->setStatus(answer.isEmpty() ? text : answer + "\n" + text, !answer.isEmpty());
  }
  if (outsideTempLabel) {
    const QJsonObject last = QJsonDocument::fromJson(QByteArray::fromStdString(params.get("OutsideTempLast"))).object();
    if (last.contains("c") && last.contains("t")) {
      const double f = last.value("c").toDouble() * 9.0 / 5.0 + 32.0;
      const qint64 ago = std::max<qint64>(0, QDateTime::currentSecsSinceEpoch() - (qint64)last.value("t").toDouble());
      const QString when = ago < 120 ? tr("just now") : ago < 7200 ? tr("%1 min ago").arg(ago / 60)
                         : ago < 2 * 86400 ? tr("%1 h ago").arg(ago / 3600) : tr("%1 days ago").arg(ago / 86400);
      outsideTempLabel->setText(QString("%1\u00B0F \u00B7 %2").arg(qRound(f)).arg(when));
    } else {
      outsideTempLabel->setText(tr("Not read yet: drive once"));
    }
  }
  if (notifyRow) {
    if (notifyRow->toggle && notifyRow->toggle->on != params.getBool("PhoneNotify")) notifyRow->toggle->togglePosition();
    QString ns = QString::fromStdString(paramsMemory.get("PhoneNotifyStatus"));
    notifyRow->setStatus(ns.isEmpty() ? tr("One notification per service reminder, sent through the free ntfy app") : ns, false);
    const bool wifi = battery_guides::wifiConnected();   // notifications only go out over Wi-Fi
    notifyTestBtn->setEnabled(wifi);
    notifyTestBtn->setText(wifi ? tr("Test") : tr("Test (needs Wi-Fi)"));
  }
  const QJsonObject st = QJsonDocument::fromJson(QByteArray::fromStdString(paramsMemory.get("MaintStatus"))).object();
  if (cleanBtn) cleanBtn->setText(st.value("clean_running").toBool() ? tr("Stop") : tr("Start"));
  if (odoBtn) odoBtn->setVisible(!st.value("odometer_car").toBool());
  QStringList due;
  for (const auto &v : st.value("due").toArray()) due << v.toString();

  const QString torque = QString::fromStdString(params.get("MaintLugTorque"));
  const QString psi = QString::fromStdString(params.get("MaintPressureTarget"));
  torqueBtn->setText(torque + " ft-lb");

  psiBtn->setText(psi + " psi");

  // one-line summaries on the top level
  if (groupRows.count("monthly")) {
    const std::vector<std::pair<const char*, QString>> names {
      {"tire_rotation", tr("tire rotation")}, {"after_rotation", tr("lug nut check")}, {"pressure", tr("tire pressure")},
      {"monthly", tr("fluids")}, {"kit", tr("emergency kit")}, {"windshield", tr("windshield")}, {"wipers", tr("wipers")},
      {"cabin", tr("cabin filter")}, {"brake_clean", tr("brake clean")}};
    QStringList dueNow;
    if (params.getBool("MaintEnabled")) {
      for (const auto &[k, name] : names) if (due.contains(k)) dueNow << name;
    }
    const QString rest = QString::fromStdString(params.get("Rest12VStatus"));
    const QString battery = params.getBool("Battery12VMonitor") ? (rest.isEmpty() ? tr("no tests yet") : rest) : tr("monitor off");
    groupRows["monthly"]->setStatus((dueNow.isEmpty() ? tr("All caught up") : tr("Due: %1").arg(dueNow.join(", "))) +
                                    " \u00B7 " + tr("12V: %1").arg(battery), !dueNow.isEmpty());
    const QString ns = QString::fromStdString(paramsMemory.get("PhoneNotifyStatus"));
    groupRows["notify"]->setStatus(params.getBool("PhoneNotify") ? (ns.isEmpty() ? tr("On") : ns) : tr("Off"), false);
  }

  for (auto &[key, row] : rows) {
    if (key == "tire_history") continue;
    if (key == "my_tires") {
      const double tmax = QString::fromStdString(params.get("MaintTireMaxPsi")).toDouble();
      const double placard = QString::fromStdString(params.get("MaintPlacardPsi")).toDouble();
      QStringList parts;
      const QString name = (QString::fromStdString(params.get("MaintTireBrand")) + " " + QString::fromStdString(params.get("MaintTireModel"))).trimmed();
      if (!name.isEmpty()) parts << name;
      if (!params.get("MaintTireSize").empty()) parts << QString::fromStdString(params.get("MaintTireSize"));
      if (tmax > 0) parts << tr("max %1 psi").arg(tmax);
      if (placard > 0) parts << tr("door sticker %1 psi").arg(placard);
      if (!st.value("tire_install").toString().isEmpty()) parts << st.value("tire_install").toString();
      QString text = tmax > 0 ? parts.join(" \u00B7 ") : tr("Tap Edit: the \"Max. Press.\" on your tire's sidewall is needed for pressure checks");
      if (tmax > 0 && placard > 0) text += "\n" + tr("Safe range: %1\u2013%2 psi (door sticker to 10% under your tires' max)").arg(placard).arg(std::max(qRound(tmax * 0.9 * 2) / 2.0, placard));
      row->setStatus(text, tmax <= 0);
      continue;
    }
    QString text = st.value(key).toString();
    if (key == "odometer") text = st.isEmpty() ? "" : tr("Odometer: %1").arg(text);
    if (key == "after_rotation" && text.isEmpty()) text = tr("Lugs %1 ft-lb · %2 psi · re-check +50 mi").arg(torque, psi);
    if (key == "monthly") text = tr("Fluids: coolant, brake, washer · %1").arg(text.toLower());
    if (key == "pressure") text = tr("Every 2 weeks Nov-Mar, 3 weeks Apr-Oct · %1").arg(QString(text.left(1).toLower() + text.mid(1)));
    row->setStatus(text, due.contains(key) || (key == "loadtest" && st.value("loadtest_replace").toBool()));
  }
}

void FrogPilotMaintenancePanel::showEvent(QShowEvent *event) {
  FrogPilotListWidget::showEvent(event);
  updateVisibility();
  refresh();
  timer->start(2000);
}

void FrogPilotMaintenancePanel::hideEvent(QHideEvent *event) {
  timer->stop();
  showTop();   // back to the top level next time
  FrogPilotListWidget::hideEvent(event);
}

// 12V Battery section helpers
bool FrogPilotMaintenancePanel::odometerSet() {
  const QJsonObject st = QJsonDocument::fromJson(QByteArray::fromStdString(params.get("MaintState"))).object();
  return st.value("odo").isObject();
}

// 12V Correction: what a meter on the battery posts says right now (battery12vd checks it again before saving)
void FrogPilotMaintenancePanel::enterMeterReading() {
  const QJsonObject live = QJsonDocument::fromJson(QByteArray::fromStdString(paramsMemory.get("Battery12VLive"))).object();
  const QString problem = live.isEmpty() ? tr("Waiting for the comma to read the 12V. Try again in a minute.") : live.value("problem").toString();
  if (!problem.isEmpty()) {
    ConfirmationDialog::alert(problem, this);
    return;
  }
  QString v = InputDialog::getText(tr("Meter reading (volts)"), this, tr("Car off, meter on the battery posts, like 12.70"), false, 1);
  if (v.isEmpty()) return;   // cancelled
  bool ok = false;
  const double volts = v.trimmed().toDouble(&ok);
  if (!ok || volts < 9.0 || volts > 16.0) {
    ConfirmationDialog::alert(tr("Type the meter reading in volts, like 12.70. Nothing was saved."), this);
    return;
  }
  const QString reading = QString::number(volts, 'f', 2);
  if (ConfirmationDialog::confirm(tr("Match the comma to your meter at %1 V?\n\nThis cancels a 6-Hour 12V Test that's running and starts "
                                     "learning what's normal over again.").arg(reading), tr("Save"), this)) {
    paramsMemory.put("Battery12VMeter", reading.toStdString());
    QTimer::singleShot(1500, this, &FrogPilotMaintenancePanel::refresh);
  }
}

// Load test: rated amps (remembered for this battery), measured amps, and whether it was fully charged first
void FrogPilotMaintenancePanel::enterLoadTest() {
  const QJsonObject st = QJsonDocument::fromJson(QByteArray::fromStdString(paramsMemory.get("MaintStatus"))).object();
  auto askAmps = [this](const QString &title, const QString &hint, const QString &current) {
    QString v = InputDialog::getText(title, this, hint, false, 1, current);
    if (v.isEmpty()) return 0;   // cancelled
    bool ok = false;
    const int amps = v.remove(',').trimmed().toInt(&ok);
    if (ok && amps >= 50 && amps <= 3000) return amps;
    ConfirmationDialog::alert(tr("Enter whole amps, 50 to 3,000. Nothing was saved."), this);
    return 0;
  };
  const int rated = askAmps(tr("Rated amps (CCA)"), tr("Cold cranking amps on the battery's label"), st.value("loadtest_rated").toString());
  if (rated == 0) return;
  const int measured = askAmps(tr("Measured amps (CCA)"), tr("The amps the tester measured, not its percentage"), "");
  if (measured == 0) return;
  const QString yes = tr("Yes"), no = tr("No");
  const QString charged = MultiOptionDialog::getSelection(tr("Was it fully charged before the test?"), {yes, no}, "", this);
  if (charged.isEmpty()) return;
  sendAction(QString("loadtest:amps:%1/%2/%3").arg(measured).arg(rated).arg(charged == yes ? 1 : 0));
}

bool FrogPilotMaintenancePanel::restTestBusy() {
  QString status = QString::fromStdString(params.get("Rest12VStatus"));
  return params.get("Rest12VArm") != "" || status.contains("charge the car", Qt::CaseInsensitive);
}

void FrogPilotMaintenancePanel::refreshLastCharge() {
  const QString raw = QString::fromStdString(params.get("Rest12VLastCharge"));
  bool ok = false;
  const qint64 t = raw.toLongLong(&ok);
  const QString when = (ok && t > 0) ? QDateTime::fromSecsSinceEpoch(t).toString("MMM d, yyyy h:mm AP") : tr("not logged yet");
  chargedButton->setDescription(tr("Last full charge: %1").arg(when) + "<br><br>" +
    tr("Tap LOG after you fully charge the 12V with a battery charger, so you know when it was last charged."));
}

void FrogPilotMaintenancePanel::refreshRestTest(bool pending) {
  QString arm = QString::fromStdString(params.get("Rest12VArm"));
  QString status = QString::fromStdString(params.get("Rest12VStatus"));
  const bool cancelling = pending && arm == "cancel";
  if (cancelling) {
    status = tr("Cancelling...");
  } else if (pending && !arm.isEmpty()) {
    status = tr("6-hour test starting. Don't charge the car until it's done.");
  } else if (status.isEmpty()) {
    status = tr("No tests yet");
  }
  const bool busy = !cancelling && status.contains("charge the car", Qt::CaseInsensitive);
  const QString disclaimer = tr("Based on readings from the comma and the car. This is a monitoring aid, not a battery test. It may not catch every "
                                "weak or failing battery, and a \"Watch\" or \"Load test\" result doesn't prove the battery is bad. Have the battery "
                                "properly load tested before replacing it.");
  restTestButton->setText(busy ? tr("CANCEL") : tr("START"));
  const QString meaning = (pending || busy) ? QString() : QString::fromStdString(params.get("Rest12VMeaning"));
  QString color = (pending || busy) ? QString() : QString::fromStdString(params.get("Rest12VColor"));
  if (!QColor::isValidColor(color)) color = "#9A9A9A";
  restTestButton->setDescription("<b><span style=\"color:" + color + "\">" + status + "</span></b>" + (meaning.isEmpty() ? QString() : "<br>" + meaning) + "<br><br>" +
    tr("Watches your 12V battery settle and drop over 6 hours parked: readings with the car on, then at 1, 15 and 30 minutes, "
       "2, 4 and 6 hours. Run it about once a month; the first 3 tests learn what's normal for your battery. "
       "Results are kept in Fleet Manager.") + "<br><br>" +
    tr("Warm or cold is automatic: the car's outside temperature when you shut off decides. Below 32\u00B0F it's a cold test, "
       "32\u00B0F or warmer a warm test. After a \"Watch\" result, the comma reminds you on the first day at 32\u00B0F or warmer, "
       "and that test tells cold from weak.") + "<br><br>" +
    "<span style=\"background-color:#FFD000; color:#000000;\">&nbsp;<b style=\"color:#D00000;\">" + tr("DO NOT") + "</b> " +
    tr("charge the car during the battery test, or the test is canceled and you won't get a result.") + "&nbsp;</span><br><br>" + disclaimer);
}
