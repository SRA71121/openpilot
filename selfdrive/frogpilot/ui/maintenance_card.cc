#include "selfdrive/frogpilot/ui/maintenance_card.h"

#include <QHBoxLayout>
#include <QJsonDocument>
#include <QJsonObject>
#include <QVBoxLayout>

MaintenanceCard::MaintenanceCard(QWidget *parent) : QFrame(parent) {
  setObjectName("maintCard");
  QVBoxLayout *v = new QVBoxLayout(this);
  v->setContentsMargins(60, 45, 60, 45);
  v->setSpacing(20);

  QLabel *heading = new QLabel(tr("Before you drive"), this);
  heading->setAlignment(Qt::AlignCenter);
  heading->setStyleSheet("font-size: 66px; font-weight: 600; color: white; background: transparent; border: none;");
  header = new QLabel(this);   // "1 of 2 reminders"
  header->setAlignment(Qt::AlignCenter);
  header->setStyleSheet("font-size: 38px; color: #9A9A9A; background: transparent; border: none;");
  title = new QLabel(this);
  title->setAlignment(Qt::AlignCenter);
  title->setWordWrap(true);
  title->setStyleSheet("font-size: 56px; font-weight: 600; color: #F5A742; background: transparent; border: none;");
  body = new QLabel(this);
  body->setAlignment(Qt::AlignCenter);
  body->setWordWrap(true);
  body->setStyleSheet("font-size: 42px; color: #D8D8D8; background: transparent; border: none;");
  QLabel *foot = new QLabel(tr("Hides while driving · returns at the next stop or startup"), this);
  foot->setAlignment(Qt::AlignCenter);
  foot->setStyleSheet("font-size: 32px; color: #8A8A8A; background: transparent; border: none;");
  v->addWidget(heading);
  v->addWidget(header);
  v->addSpacing(15);
  v->addWidget(title);
  v->addWidget(body);
  v->addStretch();

  QHBoxLayout *h = new QHBoxLayout();
  h->setSpacing(40);
  laterBtn = new QPushButton(tr("Got it"), this);   // hides it for good; it stays listed under Service until done
  doneBtn = new QPushButton(this);
  done2Btn = new QPushButton(this);
  h->addStretch();
  h->addWidget(laterBtn);
  h->addWidget(done2Btn);
  h->addWidget(doneBtn);
  h->addStretch();
  v->addLayout(h);
  v->addWidget(foot);

  QObject::connect(laterBtn, &QPushButton::clicked, [this]() { press("later:" + currentId); });
  QObject::connect(doneBtn, &QPushButton::clicked, [this]() { press(currentAction); });
  QObject::connect(done2Btn, &QPushButton::clicked, [this]() { press(currentAction2); });

  setFixedSize(1400, 700);
  restyle(false);
  hide();
}

void MaintenanceCard::restyle(bool night) {
  const QString accent = night ? "#1F6BFF" : "#F76401";   // electric blue at night, frog orange by day
  setStyleSheet(QString("#maintCard { background-color: rgba(34, 34, 38, 245); border: 5px solid %1; border-radius: 40px; }").arg(accent));
  const QString btn = "QPushButton { font-size: 48px; font-weight: 600; border-radius: 25px; height: 115px; min-height: 115px; %1 }"
                      "QPushButton:pressed { background-color: #555555; }";
  laterBtn->setStyleSheet(btn.arg("color: white; background-color: #464646; border: none;"));
  doneBtn->setStyleSheet(btn.arg("color: white; background-color: #36A43A; border: none;"));
  done2Btn->setStyleSheet(btn.arg("color: white; background-color: #36A43A; border: none;"));
}

void MaintenanceCard::press(const QString &action) {
  if (currentId.isEmpty()) return;
  paramsMemory.put("MaintAction", action.toStdString());
  pendingId = currentId;
  pendingTimer.start();
  hide();
}

void MaintenanceCard::updateCard(bool started, bool moving, bool night) {
  if (!readTimer.isValid() || readTimer.elapsed() > 1000) {
    readTimer.start();
    cards = QJsonDocument::fromJson(QByteArray::fromStdString(paramsMemory.get("MaintReminders"))).array();
  }
  if (lastNight != (int)night) {
    lastNight = night;
    restyle(night);
  }

  // skip the card just answered until maintenanced has caught up
  QJsonArray shown;
  for (const auto &c : cards) {
    if (!pendingId.isEmpty() && c.toObject().value("id").toString() == pendingId && pendingTimer.elapsed() < 4000) continue;
    shown.append(c);
  }

  if (!started || moving || shown.isEmpty()) {
    if (isVisible()) hide();
    return;
  }

  const QJsonObject c = shown.first().toObject();
  currentId = c.value("id").toString();
  currentAction = c.value("action").toString();
  header->setText(shown.size() > 1 ? tr("1 of %1 reminders").arg(shown.size()) : "");
  header->setVisible(shown.size() > 1);
  title->setText(c.value("title").toString());
  body->setText(c.value("text").toString());
  doneBtn->setText(c.value("done").toString());
  currentAction2 = c.value("action2").toString();
  const bool two = !currentAction2.isEmpty();
  done2Btn->setText(c.value("done2").toString());
  done2Btn->setVisible(two);
  laterBtn->setText(c.contains("later") ? c.value("later").toString() : tr("Got it"));
  laterBtn->setFixedWidth(two ? 430 : 500);
  done2Btn->setFixedWidth(330);
  doneBtn->setFixedWidth(two ? 430 : 500);
  setFixedSize(1400, two ? 780 : 700);

  if (parentWidget()) {
    move((parentWidget()->width() - width()) / 2, (parentWidget()->height() - height()) / 2);
  }
  if (!isVisible()) {
    show();
    raise();
  }
}
