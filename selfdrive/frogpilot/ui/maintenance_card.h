#pragma once

#include <QElapsedTimer>
#include <QFrame>
#include <QJsonArray>
#include <QLabel>
#include <QPushButton>

#include "common/params.h"

// Smart Eco fork: "Before you drive" maintenance card. Shown onroad only while stopped;
// stays until Done or Remind me later. Content comes from maintenanced (MaintReminders).
class MaintenanceCard : public QFrame {
  Q_OBJECT

public:
  explicit MaintenanceCard(QWidget *parent = nullptr);
  void updateCard(bool started, bool moving, bool night);

private:
  void press(const QString &action);
  void restyle(bool night);

  QLabel *header, *title, *body;
  QPushButton *laterBtn, *doneBtn, *done2Btn;   // done2Btn: a second choice, only when the card has one (Brake Clean)
  QJsonArray cards;
  QString currentAction, currentAction2, currentId;
  QString pendingId;
  QElapsedTimer pendingTimer, readTimer;
  int lastNight = -1;
  Params paramsMemory{"/dev/shm/params"};
};
