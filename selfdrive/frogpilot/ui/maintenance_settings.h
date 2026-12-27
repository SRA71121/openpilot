#pragma once

#include <map>
#include <vector>

#include <QButtonGroup>
#include <QLabel>
#include <QPushButton>
#include <QTimer>

#include "selfdrive/frogpilot/ui/frogpilot_ui_functions.h"
#include "selfdrive/ui/qt/offroad/settings.h"
#include "selfdrive/ui/qt/widgets/toggle.h"
#include "selfdrive/ui/ui.h"

// One maintenance item: title + status on the left; interval choices, action buttons and an on/off switch on the right.
class MaintRow : public QFrame {
  Q_OBJECT

public:
  MaintRow(const QString &title, const QString &onParam, QWidget *parent = nullptr, const QString &offText = "");
  void addChoices(const QString &param, const QStringList &labels, const QString &customParam = "", const QString &customPrompt = "");
  QPushButton *addButton(const QString &text, bool green, bool alwaysShown = false);   // alwaysShown: even with the switch off
  void setStatus(const QString &text, bool due);
  void refreshEnabled();
  Toggle *toggle = nullptr;

private:
  QLabel *titleLabel, *statusLabel;
  QHBoxLayout *right;
  std::vector<QWidget*> extras;   // hidden when this item's reminder is off
  QString onParam;
  QString offText;
  QString status;
  bool due = false;
  Params params;
};

// Smart Eco fork: "Service" panel - maintenance reminders. Logic lives in maintenanced.
class FrogPilotMaintenancePanel : public FrogPilotListWidget {
  Q_OBJECT

public:
  explicit FrogPilotMaintenancePanel(SettingsWindow *parent);

signals:
  void openParentToggle();
  void closeParentToggle();

protected:
  void showEvent(QShowEvent *event) override;
  void hideEvent(QHideEvent *event) override;

private:
  void refresh();
  void sendAction(const QString &action);
  void confirmDone(const QString &prompt, const QString &yes, const QString &action);
  void updateVisibility();
  void openGroup(const QString &group);
  void showTop();

  std::map<QString, MaintRow*> rows;   // status key -> row
  std::vector<QWidget*> itemRows;      // hidden when the master switch is off
  QPushButton *torqueBtn, *psiBtn;
  double askTireMax();   // returns 0 if cancelled
  bool acceptAbovePlacard(double psi);   // false if the driver declined
  bool editTires();      // false if the required max pressure wasn't entered
  QPushButton *cleanBtn = nullptr;   // Brake clean: Start / Stop
  QPushButton *odoBtn = nullptr;   // hidden while the car gives its own odometer
  MaintRow *notifyRow = nullptr;
  QPushButton *notifyTestBtn = nullptr;

  // groups (Tires, Visibility, Monthly vehicle check, 12V Battery, Phone notifications)
  QString currentGroup;                              // empty = top level
  std::vector<QWidget*> topItems;
  std::map<QString, MaintRow*> groupRows;            // the top-level row for each group
  std::vector<MaintRow*> remindersGroupRows;         // hidden when all reminders are off
  std::map<QString, std::vector<QWidget*>> groups;   // each group's page

  // 12V Battery section
  std::vector<QWidget*> batteryItems;   // hidden when the 12V Battery Monitor is off
  LabelControl *outsideTempLabel = nullptr;
  MaintRow *correctionRow = nullptr;
  FrogPilotButtonParamControl *batteryTypeControl = nullptr;
  FrogPilotParamValueControl *lowWarnControl = nullptr;
  ButtonControl *newBatteryButton, *restTestButton, *chargedButton, *chargeGuideButton, *loadGuideButton;
  void enterLoadTest();
  void enterMeterReading();
  bool restTestBusy();
  bool odometerSet();
  void refreshLastCharge();
  void refreshRestTest(bool pending = false);

  QTimer *timer;
  Params params;
  Params paramsMemory{"/dev/shm/params"};
};
