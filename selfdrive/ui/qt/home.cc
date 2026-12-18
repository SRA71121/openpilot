#include "selfdrive/ui/qt/home.h"

#include <QDate>
#include <QTime>
#include <QJsonDocument>
#include <QJsonObject>
#include <algorithm>

#include <QLabel>
#include <QTimer>
#include <QHBoxLayout>
#include <QMouseEvent>
#include <QStackedWidget>
#include <QVBoxLayout>

#include "selfdrive/frogpilot/ui/battery_guides.h"
#include "selfdrive/ui/qt/offroad/experimental_mode.h"
#include "selfdrive/ui/qt/util.h"
#include "selfdrive/ui/qt/widgets/input.h"
#include "selfdrive/ui/qt/widgets/drive_stats.h"
#include "selfdrive/ui/qt/widgets/prime.h"

#ifdef ENABLE_MAPS
#include "selfdrive/ui/qt/maps/map_settings.h"
#endif

// HomeWindow: the container for the offroad and onroad UIs

HomeWindow::HomeWindow(QWidget* parent) : QWidget(parent) {
  QHBoxLayout *main_layout = new QHBoxLayout(this);
  main_layout->setMargin(0);
  main_layout->setSpacing(0);

  sidebar = new Sidebar(this);
  main_layout->addWidget(sidebar);

  battery_guides::publishPhoneCopies();   // Smart Eco fork: plain-text guides for phone notifications

  // Smart Eco fork: offer a due 12V test while the car is on and in Park, either right after it's
  // started (setting "When I start the car", the default) or the moment it's shifted into Park after driving
  QTimer *park_timer = new QTimer(this);
  QObject::connect(park_timer, &QTimer::timeout, [this]() {
    static bool was_parked = true;
    static bool was_started = false;
    static bool asked = false;
    static int started_ticks = 0;
    const UIScene &scene = uiState()->scene;
    const bool parked = scene.started && scene.parked;
    const bool at_start = params.getInt("Rest12VPromptWhen") == 0;
    started_ticks = scene.started ? (was_started ? started_ticks + 1 : 0) : 0;
    if (!scene.started) asked = false;
    // The gear isn't known for the first several seconds after the car starts (the comma is still identifying the
    // car), so don't check just once: "start" mode asks the first time it sees Park within the first minute, and if
    // you've already pulled away by then it asks at your next shift into Park instead.
    const bool in_start_window = started_ticks >= 30 && started_ticks <= 120;   // 15 s to 60 s after start
    if (!asked && parked && ((at_start && in_start_window) || !was_parked)) {
      asked = true;
      promptRestTest(true);
    }
    was_parked = parked || !scene.started;
    was_started = scene.started;
  });
  park_timer->start(500);

  // Smart Eco fork: hot-comma notice. When the car is on and the comma reports it's too hot (the same point where it
  // holds off starting), show one 5-second notice per time the car is turned on. Display only.
  QLabel *hotNotice = new QLabel(tr("Comma is too hot.\nTurn on your air conditioning to help cool it down."), this);
  hotNotice->setAlignment(Qt::AlignCenter);
  hotNotice->setWordWrap(true);
  hotNotice->setStyleSheet("background-color: rgba(224, 154, 58, 235); color: #FFFFFF; font-size: 60px; font-weight: 600;"
                           "border-radius: 24px; padding: 36px 48px;");
  hotNotice->hide();
  QTimer *hot_timer = new QTimer(this);
  QObject::connect(hot_timer, &QTimer::timeout, [this, hotNotice]() {
    static bool shown_this_ignition = false;
    const UIScene &scene = uiState()->scene;
    if (!scene.ignition) {
      shown_this_ignition = false;
      return;
    }
    SubMaster &sm = *(uiState()->sm);
    if (shown_this_ignition || !sm.alive("deviceState")) return;
    if (sm["deviceState"].getDeviceState().getThermalStatus() >= cereal::DeviceState::ThermalStatus::RED) {
      shown_this_ignition = true;
      hotNotice->setFixedWidth(std::min(width() - 120, 1500));
      hotNotice->adjustSize();
      hotNotice->move((width() - hotNotice->width()) / 2, 80);
      hotNotice->raise();
      hotNotice->show();
      QTimer::singleShot(5000, hotNotice, &QLabel::hide);
    }
  });
  hot_timer->start(1000);
  QObject::connect(sidebar, &Sidebar::openSettings, this, &HomeWindow::openSettings);

  slayout = new QStackedLayout();
  main_layout->addLayout(slayout);

  home = new OffroadHome(this);
  QObject::connect(home, &OffroadHome::openSettings, this, &HomeWindow::openSettings);
  slayout->addWidget(home);

  onroad = new OnroadWindow(this);
  QObject::connect(onroad, &OnroadWindow::mapPanelRequested, this, [=] { sidebar->hide(); });
  slayout->addWidget(onroad);

  body = new BodyWindow(this);
  slayout->addWidget(body);

  driver_view = new DriverViewWindow(this);
  connect(driver_view, &DriverViewWindow::done, [=] {
    showDriverView(false);
  });
  slayout->addWidget(driver_view);
  setAttribute(Qt::WA_NoSystemBackground);
  QObject::connect(uiState(), &UIState::uiUpdate, this, &HomeWindow::updateState);
  QObject::connect(uiState(), &UIState::offroadTransition, this, &HomeWindow::offroadTransition);
  QObject::connect(uiState(), &UIState::offroadTransition, sidebar, &Sidebar::offroadTransition);
}

void HomeWindow::showSidebar(bool show) {
  sidebar->setVisible(show);
}

void HomeWindow::showMapPanel(bool show) {
  onroad->showMapPanel(show);
}

void HomeWindow::updateState(const UIState &s) {
  const SubMaster &sm = *(s.sm);

  // switch to the generic robot UI
  if (onroad->isVisible() && !body->isEnabled() && sm["carParams"].getCarParams().getNotCar()) {
    body->setEnabled(true);
    slayout->setCurrentWidget(body);
  }
}

void HomeWindow::offroadTransition(bool offroad) {
  body->setEnabled(false);
  sidebar->setVisible(offroad);
  if (offroad) {
    slayout->setCurrentWidget(home);
  } else {
    slayout->setCurrentWidget(onroad);
  }

  // Smart Eco fork: right after the car is shut off, offer the monthly 6-Hour 12V Test when it's due
  static bool was_onroad = false;
  if (!offroad) {
    was_onroad = true;
  } else if (was_onroad) {
    was_onroad = false;
    QTimer::singleShot(3000, this, [this]() { promptRestTest(false); });   // backup if Park was skipped
  }
}

void HomeWindow::promptRestTest(bool in_park) {
  const UIScene &scene = uiState()->scene;
  if (!params.getBool("Battery12VMonitor")) {
    return;
  }
  if (in_park ? !(scene.started && scene.parked) : scene.started) {
    return;
  }
  const std::string today = QDate::currentDate().toString(Qt::ISODate).toStdString();

  // The test itself is only offered before 5 PM (the battery gets charged the night before, not tested that night).
  // Otherwise, at the first shutoff after 8 AM when a test is due by tomorrow, remind to charge the 12V tonight,
  // early enough in the day to plan for it. The same reminder stays on the home screen as an alert.
  const int hour = QTime::currentTime().hour();
  const bool due = params.getBool("Rest12VDue");
  const bool warm_recheck = params.getBool("Rest12VWarmRecheck");   // after a Watch, and it's 32 F or warmer today
  const bool offer_test = hour < 17 && (due || warm_recheck) && params.get("Rest12VPromptDay") != today;
  if (!offer_test) {
    // Dec 15: only when the car really was left in Park - this popped up mid-drive when the comma briefly lost
    // "car on" while still in Drive. The last gear seen has to be Park and the car stopped.
    const bool really_parked = scene.parked && (*uiState()->sm)["carState"].getCarState().getVEgo() < 0.5;
    if (!in_park && really_parked && hour >= 8 && params.getBool("Rest12VDueSoon") && params.get("Rest12VChargePromptDay") != today) {
      params.put("Rest12VChargePromptDay", today);
      ConfirmationDialog dlg("<span style=\"font-weight:400; font-size:50px;\">" + tr("Routine maintenance reminder") + "</span><br><br>" +
                             "<span style=\"font-weight:400; font-size:58px;\">" +
                             (due ? tr("Your 12V battery test is due.") : tr("Your 12V battery test is due tomorrow.")) + "<br><br>" +
                             tr("Tonight, charge the 12V with a battery charger.") + "</span><br><br>" +
                             "<span style=\"font-weight:400; font-size:54px; background-color:#FFD000; color:#000000;\">&nbsp;<b style=\"color:#D00000;\">" +
                             tr("DON'T") + "</b> " + tr("plug in the car while the 12V charger is charging.") + "&nbsp;</span>",
                             tr("Read the Notes"), tr("OK"), false, this);
      if (dlg.exec()) {
        battery_guides::show(battery_guides::CHARGING, this);
      }
    }
    return;
  }

  if (params.get("Rest12VPromptDay") == today) {
    return;   // once a day at most
  }
  params.put("Rest12VPromptDay", today);
  const QJsonObject st = QJsonDocument::fromJson(QByteArray::fromStdString(params.get("MaintState"))).object();
  if (!st.value("odo").isObject()) {
    ConfirmationDialog::alert(tr("Your 12V battery test is due.\n\n"
                                 "To run it, first set your odometer: Settings, Service, Set odometer."), this);
    return;
  }
  // The dialog's label is bold by default; regular weight for the plain lines, bold kept for the last one.
  ConfirmationDialog dlg("<span style=\"font-weight:400; font-size:58px;\">" +
                         (warm_recheck ? tr("It's 32\u00B0F or warmer today: a good day to recheck the 12V after its \"Watch\" result.")
                                       : tr("Your 12V battery test is due.")) + "<br><br>" +
                         tr("Start the 6-Hour 12V Test now?") + "</span><br>" +
                         "<span style=\"font-weight:400; font-size:46px;\">" +
                         tr("Did you charge the 12V with a battery charger last night? If not, tap Not Now and charge it tonight.") + "</span><br><br>" +
                         "<span style=\"font-weight:400; font-size:54px; background-color:#FFD000; color:#000000;\">&nbsp;<b style=\"color:#D00000;\">" +
                         tr("DO NOT") + "</b> " + tr("charge the car for the next 6 hours, or the test is canceled.") + "&nbsp;</span><br><br>" +
                         "<b style=\"font-size:60px; color:#FFFFFF;\">" + tr("This is a monitoring aid, not a battery test!") + "</b><br>" +
                         "<span style=\"font-weight:400; font-size:46px;\">" +
                         tr("It's preventive maintenance that helps catch problems as they start. It doesn't replace a real load test.") + "</span>",
                         tr("Start Test"), tr("Not Now"), false, this);
  // never leave it covering the screen once the car is out of Park
  QTimer guard;
  QObject::connect(&guard, &QTimer::timeout, [&dlg]() {
    const UIScene &sc = uiState()->scene;
    if (sc.started && !sc.parked) dlg.reject();
  });
  guard.start(200);
  if (dlg.exec()) {
    params.put("Rest12VArm", "monthly");
  }
}

void HomeWindow::showDriverView(bool show) {
  if (show) {
    emit closeSettings();
    slayout->setCurrentWidget(driver_view);
  } else {
    slayout->setCurrentWidget(home);
  }
  sidebar->setVisible(show == false);
}

void HomeWindow::mousePressEvent(QMouseEvent* e) {
  // Handle sidebar collapsing
  if ((onroad->isVisible() || body->isVisible()) && (!sidebar->isVisible() || e->x() > sidebar->width())) {
    sidebar->setVisible(!sidebar->isVisible() && !onroad->isMapVisible());
    params.putBool("Sidebar", sidebar->isVisible());
  }
}

void HomeWindow::mouseDoubleClickEvent(QMouseEvent* e) {
  HomeWindow::mousePressEvent(e);
  const SubMaster &sm = *(uiState()->sm);
  if (sm["carParams"].getCarParams().getNotCar()) {
    if (onroad->isVisible()) {
      slayout->setCurrentWidget(body);
    } else if (body->isVisible()) {
      slayout->setCurrentWidget(onroad);
    }
    showSidebar(false);
  }
}

// OffroadHome: the offroad home page

OffroadHome::OffroadHome(QWidget* parent) : QFrame(parent) {
  QVBoxLayout* main_layout = new QVBoxLayout(this);
  main_layout->setContentsMargins(40, 40, 40, 40);

  // top header
  QHBoxLayout* header_layout = new QHBoxLayout();
  header_layout->setContentsMargins(0, 0, 0, 0);
  header_layout->setSpacing(16);

  update_notif = new QPushButton(tr("UPDATE"));
  update_notif->setVisible(false);
  update_notif->setStyleSheet("background-color: #364DEF;");
  QObject::connect(update_notif, &QPushButton::clicked, [=]() { center_layout->setCurrentIndex(1); });
  header_layout->addWidget(update_notif, 0, Qt::AlignHCenter | Qt::AlignLeft);

  alert_notif = new QPushButton();
  alert_notif->setVisible(false);
  alert_notif->setStyleSheet("background-color: #E22C2C;");
  QObject::connect(alert_notif, &QPushButton::clicked, [=] { center_layout->setCurrentIndex(2); });
  header_layout->addWidget(alert_notif, 0, Qt::AlignHCenter | Qt::AlignLeft);

  date = new ElidedLabel();
  header_layout->addWidget(date, 0, Qt::AlignHCenter | Qt::AlignLeft);

  version = new ElidedLabel();
  header_layout->addWidget(version, 0, Qt::AlignHCenter | Qt::AlignRight);

  main_layout->addLayout(header_layout);

  // main content
  main_layout->addSpacing(25);
  center_layout = new QStackedLayout();

  QWidget *home_widget = new QWidget(this);
  {
    QHBoxLayout *home_layout = new QHBoxLayout(home_widget);
    home_layout->setContentsMargins(0, 0, 0, 0);
    home_layout->setSpacing(30);

    // left: MapSettings/PrimeAdWidget
    QStackedWidget *left_widget = new QStackedWidget(this);
#ifdef ENABLE_MAPS
    left_widget->addWidget(new MapSettings);
#else
    left_widget->addWidget(new QWidget);
#endif
    left_widget->addWidget(new PrimeAdWidget);
    left_widget->addWidget(new DriveStats);
    left_widget->setStyleSheet("border-radius: 10px;");

    left_widget->setCurrentIndex(params.getBool("DriveStats") ? 2 : uiState()->hasPrime() ? 0 : 1);
    connect(uiState(), &UIState::primeChanged, [=](bool prime) {
      left_widget->setCurrentIndex(params.getBool("DriveStats") ? 2 : uiState()->hasPrime() ? 0 : 1);
    });

    home_layout->addWidget(left_widget, 1);

    // right: ExperimentalModeButton, SetupWidget
    QWidget* right_widget = new QWidget(this);
    QVBoxLayout* right_column = new QVBoxLayout(right_widget);
    right_column->setContentsMargins(0, 0, 0, 0);
    right_widget->setFixedWidth(750);
    right_column->setSpacing(30);

    ExperimentalModeButton *experimental_mode = new ExperimentalModeButton(this);
    QObject::connect(experimental_mode, &ExperimentalModeButton::openSettings, this, &OffroadHome::openSettings);
    right_column->addWidget(experimental_mode, 1);

    SetupWidget *setup_widget = new SetupWidget;
    QObject::connect(setup_widget, &SetupWidget::openSettings, this, &OffroadHome::openSettings);
    right_column->addWidget(setup_widget, 1);

    home_layout->addWidget(right_widget, 1);
  }
  center_layout->addWidget(home_widget);

  // add update & alerts widgets
  update_widget = new UpdateAlert();
  QObject::connect(update_widget, &UpdateAlert::dismiss, [=]() { center_layout->setCurrentIndex(0); });
  center_layout->addWidget(update_widget);
  alerts_widget = new OffroadAlert();
  QObject::connect(alerts_widget, &OffroadAlert::dismiss, [=]() { center_layout->setCurrentIndex(0); });
  center_layout->addWidget(alerts_widget);

  main_layout->addLayout(center_layout, 1);

  // set up refresh timer
  timer = new QTimer(this);
  timer->callOnTimeout(this, &OffroadHome::refresh);

  setStyleSheet(R"(
    * {
      color: white;
    }
    OffroadHome {
      background-color: black;
    }
    OffroadHome > QPushButton {
      padding: 15px 30px;
      border-radius: 5px;
      font-size: 40px;
      font-weight: 500;
    }
    OffroadHome > QLabel {
      font-size: 55px;
    }
  )");

  // Set the model name
  MODEL_NAME = {
    {"los-angeles", "Los Angeles"},
    {"certified-herbalist", "Certified Herbalist"},
    {"duck-amigo", "Duck Amigo"},
    {"recertified-herbalist", "Recertified Herbalist"},
  };
}

void OffroadHome::showEvent(QShowEvent *event) {
  refresh();
  timer->start(10 * 1000);
}

void OffroadHome::hideEvent(QHideEvent *event) {
  timer->stop();
}

void OffroadHome::refresh() {
  QString model = QString::fromStdString(params.get("Model"));

  date->setText(QLocale(uiState()->language.mid(5)).toString(QDateTime::currentDateTime(), "dddd, MMMM d"));
  version->setText(getBrand() + " v" + getVersion().left(14).trimmed() + " - " + MODEL_NAME[model]);

  bool updateAvailable = update_widget->refresh();
  int alerts = alerts_widget->refresh();

  // pop-up new notification
  int idx = center_layout->currentIndex();
  if (!updateAvailable && !alerts) {
    idx = 0;
  } else if (updateAvailable && (!update_notif->isVisible() || (!alerts && idx == 2))) {
    idx = 1;
  } else if (alerts && (!alert_notif->isVisible() || (!updateAvailable && idx == 1))) {
    idx = 2;
  }
  center_layout->setCurrentIndex(idx);

  update_notif->setVisible(updateAvailable);
  alert_notif->setVisible(alerts);
  if (alerts) {
    alert_notif->setText(QString::number(alerts) + (alerts > 1 ? tr(" ALERTS") : tr(" ALERT")));
  }
}
