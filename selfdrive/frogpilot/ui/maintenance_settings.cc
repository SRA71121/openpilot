#include "selfdrive/frogpilot/ui/maintenance_settings.h"

#include <QHBoxLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRandomGenerator>
#include <QRegularExpression>
#include <QVBoxLayout>

#include "selfdrive/frogpilot/ui/battery_guides.h"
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
  QLabel *heading = new QLabel(tr("Scheduled Maintenance"), this);
  heading->setStyleSheet("font-size: 62px; font-weight: 600; color: white; padding-top: 10px;");
  addItem(heading);
  QLabel *note = new QLabel(tr("Reminders are a convenience. Follow your owner's manual for required service."), this);
  note->setWordWrap(true);
  note->setStyleSheet("font-size: 38px; color: #A0A0A0; padding-bottom: 10px;");
  addItem(note);

  // master switch + odometer
  MaintRow *master = new MaintRow(tr("All maintenance reminders"), "MaintEnabled", this);
  QPushButton *odoBtn = master->addButton(tr("Set odometer"), false);
  QObject::connect(odoBtn, &QPushButton::clicked, [this]() {
    QString v = InputDialog::getText(tr("Odometer (miles)"), this, tr("Type the number on your dash"), false, 1);
    bool ok; double mi = v.remove(',').toDouble(&ok);
    if (ok && mi > 0 && mi < 1000000) sendAction(QString("odo:%1").arg(mi, 0, 'f', 0));
  });
  QObject::connect(master->toggle, &Toggle::stateChanged, this, &FrogPilotMaintenancePanel::updateVisibility);
  addItem(master);
  rows["odometer"] = master;

  auto addRow = [&](const QString &key, MaintRow *r) {
    addItem(r);
    itemRows.push_back(r);
    rows[key] = r;
    return r;
  };

  MaintRow *tire = addRow("tire_rotation", new MaintRow(tr("Tire rotation"), "MaintTireRotOn", this));
  tire->addChoices("MaintTireRotInterval", {"2,500", "5,000", "7,500"}, "MaintTireRotCustom", tr("Rotate every how many miles?"));
  QObject::connect(tire->addButton(tr("Rotated"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Log a tire rotation today?\nInspect the brakes while the wheels are off."), tr("Rotated"), "done:tire_rotation");
  });

  MaintRow *lastRot = addRow("tire_history", new MaintRow(tr("Rotated before setting this up?"), "", this));
  lastRot->setStatus(tr("Enter the odometer at your last rotation (set the odometer first)"), false);
  QObject::connect(lastRot->addButton(tr("Enter"), false), &QPushButton::clicked, [this]() {
    QString v = InputDialog::getText(tr("Odometer at last rotation"), this, tr("At or below the current odometer"), false, 1);
    bool ok; double mi = v.remove(',').toDouble(&ok);
    if (ok && mi >= 0) sendAction(QString("lastrot:%1").arg(mi, 0, 'f', 0));
  });

  MaintRow *after = addRow("after_rotation", new MaintRow(tr("After a rotation"), "MaintAfterRotOn", this));
  torqueBtn = after->addButton("", false);
  psiBtn = after->addButton("", false);
  auto editNum = [this](const char *key, const QString &prompt, int lo, int hi) {
    QString v = InputDialog::getText(prompt, this, QString("%1 to %2").arg(lo).arg(hi), false, 1, QString::fromStdString(params.get(key)));
    bool ok; int n = v.toInt(&ok);
    if (ok && n >= lo && n <= hi) params.put(key, std::to_string(n));
    refresh();
  };
  QObject::connect(torqueBtn, &QPushButton::clicked, [=]() { editNum("MaintLugTorque", tr("Lug nut torque (ft-lb)"), 40, 200); });
  QObject::connect(psiBtn, &QPushButton::clicked, [=]() { editNum("MaintPressureTarget", tr("Cold tire pressure (psi)"), 20, 60); });
  QObject::connect(after->addButton(tr("Checked"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Lug nuts torqued and pressures set?"), tr("Checked"), "done:after_rotation");
  });

  MaintRow *pressure = addRow("pressure", new MaintRow(tr("Tire pressure check"), "MaintPressureOn", this));
  pressure->addChoices("MaintPressureWeeks", {tr("2 wk"), tr("3 wk")});
  QObject::connect(pressure->addButton(tr("Checked"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Tire pressures checked today?"), tr("Checked"), "done:pressure");
  });

  MaintRow *monthly = addRow("monthly", new MaintRow(tr("Monthly vehicle check"), "MaintMonthlyOn", this));
  QObject::connect(monthly->addButton(tr("Checked"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Coolant, brake fluid and washer fluid levels checked?\nSee your owner's manual for proper levels."), tr("Checked"), "done:monthly");
  });

  MaintRow *cabin = addRow("cabin", new MaintRow(tr("Cabin air filter"), "MaintCabinOn", this));
  cabin->addChoices("MaintCabinInterval", {"12,000", "22,500"}, "MaintCabinCustom", tr("Replace every how many miles?"));
  QObject::connect(cabin->addButton(tr("Replaced"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Cabin air filter replaced today?"), tr("Replaced"), "done:cabin");
  });

  MaintRow *brake = addRow("brake_fluid", new MaintRow(tr("Brake fluid"), "MaintBrakeFluidOn", this));
  brake->addChoices("MaintBrakeFluidYears", {tr("3 yr"), tr("5 yr")});
  QObject::connect(brake->addButton(tr("Replaced"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Brake fluid replaced today?"), tr("Replaced"), "done:brake_fluid");
  });

  MaintRow *wipers = addRow("wipers", new MaintRow(tr("Wipers"), "MaintWipersOn", this));
  wipers->addChoices("MaintWipersMonths", {tr("6 mo"), tr("12 mo")});
  QObject::connect(wipers->addButton(tr("Replaced"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Wiper blades checked or replaced today?"), tr("Done"), "done:wipers");
  });

  MaintRow *windshield = addRow("windshield", new MaintRow(tr("Clean windshield"), "MaintWindshieldOn", this));
  windshield->addChoices("MaintWindshieldMonths", {tr("1 mo"), tr("3 mo")});
  QObject::connect(windshield->addButton(tr("Cleaned"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Windshield cleaned inside and out today?"), tr("Cleaned"), "done:windshield");
  });

  MaintRow *kit = addRow("kit", new MaintRow(tr("Emergency kit"), "MaintKitOn", this));
  QObject::connect(kit->addButton(tr("Checked"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Kit checked?\nGauge, inflator, flashlight, tools, jump pack, sealant or spare, gloves, triangle, blanket.\n"
                   "Lithium jump packs and inflators charged?"), tr("Checked"), "done:kit");
  });

  MaintRow *load = addRow("loadtest", new MaintRow(tr("12V load test"), "", this));
  QObject::connect(load->addButton(tr("Pass"), true), &QPushButton::clicked, [this]() {
    confirmDone(tr("Log a passed 12V load test today?\n(Battery by itself, disconnected.)"), tr("Log it"), "loadtest:pass");
  });
  QObject::connect(load->addButton(tr("Fail"), false), &QPushButton::clicked, [this]() {
    confirmDone(tr("Log a failed 12V load test today?"), tr("Log it"), "loadtest:fail");
  });

  // Brake Clean Mode: not a reminder - a 30-minute mode where openpilot does all its slowing on the friction brakes
  cleanRow = new MaintRow(tr("Brake clean mode"), "BrakeCleanMode", this, tr("Off"));
  cleanRow->setStatus(tr("On: cruise slows with the brake pads only. Ends after 30 min of cruise."), false);
  addItem(cleanRow);  // always shown, even with reminders off - it's a mode, not a reminder

  // Phone notifications (phone_notifyd): one push per new service reminder, through the free ntfy app
  notifyRow = new MaintRow(tr("Phone notifications"), "PhoneNotify", this, tr("Off"));
  QObject::connect(notifyRow->addButton(tr("How to Set Up"), false, true), &QPushButton::clicked, [this]() {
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
  addItem(notifyRow);  // always shown: it covers the 12V reminders too

  QLabel *later = new QLabel(tr("Coming later: temperature-swing pressure note · snow/ice startup notice"), this);
  later->setWordWrap(true);
  later->setStyleSheet("font-size: 34px; color: #7A7A7A; padding: 10px 0;");
  addItem(later);
  itemRows.push_back(later);

  timer = new QTimer(this);
  QObject::connect(timer, &QTimer::timeout, this, &FrogPilotMaintenancePanel::refresh);
  updateVisibility();
}

void FrogPilotMaintenancePanel::confirmDone(const QString &prompt, const QString &yes, const QString &action) {
  if (ConfirmationDialog::confirm(prompt, yes, this)) sendAction(action);
}

void FrogPilotMaintenancePanel::sendAction(const QString &action) {
  paramsMemory.put("MaintAction", action.toStdString());
  QTimer::singleShot(1500, this, &FrogPilotMaintenancePanel::refresh);
}

void FrogPilotMaintenancePanel::updateVisibility() {
  const bool on = params.getBool("MaintEnabled");
  for (QWidget *w : itemRows) w->setVisible(on);
  update();
}

void FrogPilotMaintenancePanel::refresh() {
  // Brake Clean Mode switches itself off after 30 minutes: keep the switch in step
  if (cleanRow && cleanRow->toggle && cleanRow->toggle->on != params.getBool("BrakeCleanMode")) {
    cleanRow->toggle->togglePosition();
    cleanRow->refreshEnabled();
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
  QStringList due;
  for (const auto &v : st.value("due").toArray()) due << v.toString();

  const QString torque = QString::fromStdString(params.get("MaintLugTorque"));
  const QString psi = QString::fromStdString(params.get("MaintPressureTarget"));
  torqueBtn->setText(torque + " ft-lb");
  psiBtn->setText(psi + " psi");

  for (auto &[key, row] : rows) {
    if (key == "tire_history") continue;
    QString text = st.value(key).toString();
    if (key == "odometer") text = st.isEmpty() ? "" : tr("Odometer: %1").arg(text);
    if (key == "after_rotation" && text.isEmpty()) text = tr("Lugs %1 ft-lb · %2 psi · re-check +50 mi").arg(torque, psi);
    if (key == "monthly") text = tr("Fluids: coolant, brake, washer · %1").arg(text.toLower());
    if (key == "loadtest") text = tr("Battery alone · last: %1").arg(text);
    row->setStatus(text, due.contains(key));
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
  FrogPilotListWidget::hideEvent(event);
}
