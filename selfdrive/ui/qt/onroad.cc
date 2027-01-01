#include "selfdrive/ui/qt/onroad.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <functional>
#include <map>
#include <memory>
#include <sstream>
#include <vector>

#include <QApplication>
#include <QDateTime>
#include <QDebug>
#include <QMouseEvent>
#include <QRandomGenerator>

#include "common/swaglog.h"
#include "common/timing.h"
#include "selfdrive/ui/qt/util.h"
#ifdef ENABLE_MAPS
#include "selfdrive/ui/qt/maps/map_helpers.h"
#include "selfdrive/ui/qt/maps/map_panel.h"
#endif

static void drawIcon(QPainter &p, const QPoint &center, const QPixmap &img, const QBrush &bg, float opacity, const int angle = 0) {
  p.setRenderHint(QPainter::Antialiasing);
  p.setOpacity(1.0);  // bg dictates opacity of ellipse
  p.setPen(Qt::NoPen);
  p.setBrush(bg);
  p.drawEllipse(center, btn_size / 2, btn_size / 2);
  p.save();
  p.translate(center);
  p.rotate(-angle);
  p.setOpacity(opacity);
  p.drawPixmap(-QPoint(img.width() / 2, img.height() / 2), img);
  p.setOpacity(1.0);
  p.restore();
}

static void drawIconGif(QPainter &p, const QPoint &center, const QMovie &img, const QBrush &bg, float opacity) {
  p.setRenderHint(QPainter::Antialiasing);
  p.setOpacity(1.0);  // bg dictates opacity of ellipse
  p.setPen(Qt::NoPen);
  p.setBrush(bg);
  p.drawEllipse(center.x() - btn_size / 2, center.y() - btn_size / 2, btn_size, btn_size);
  p.setOpacity(opacity);
  QPixmap currentFrame = img.currentPixmap();
  p.drawPixmap(center - QPoint(currentFrame.width() / 2, currentFrame.height() / 2), currentFrame);
  p.setOpacity(1.0);
}

OnroadWindow::OnroadWindow(QWidget *parent) : QWidget(parent), scene(uiState()->scene) {
  QVBoxLayout *main_layout  = new QVBoxLayout(this);
  main_layout->setMargin(UI_BORDER_SIZE);
  QStackedLayout *stacked_layout = new QStackedLayout;
  stacked_layout->setStackingMode(QStackedLayout::StackAll);
  main_layout->addLayout(stacked_layout);

  nvg = new AnnotatedCameraWidget(VISION_STREAM_ROAD, this);

  QWidget * split_wrapper = new QWidget;
  split = new QHBoxLayout(split_wrapper);
  split->setContentsMargins(0, 0, 0, 0);
  split->setSpacing(0);
  split->addWidget(nvg);

  if (getenv("DUAL_CAMERA_VIEW")) {
    CameraWidget *arCam = new CameraWidget("camerad", VISION_STREAM_ROAD, true, this);
    split->insertWidget(0, arCam);
  }

  if (getenv("MAP_RENDER_VIEW")) {
    CameraWidget *map_render = new CameraWidget("navd", VISION_STREAM_MAP, false, this);
    split->insertWidget(0, map_render);
  }

  stacked_layout->addWidget(split_wrapper);

  alerts = new OnroadAlerts(this);
  alerts->setAttribute(Qt::WA_TransparentForMouseEvents, true);
  stacked_layout->addWidget(alerts);

  // setup stacking order
  alerts->raise();

  // Smart Eco fork: "Before you drive" maintenance card (floats above everything, positioned by itself)
  maintCard = new MaintenanceCard(this);

  setAttribute(Qt::WA_OpaquePaintEvent);
  QObject::connect(uiState(), &UIState::uiUpdate, this, &OnroadWindow::updateState);
  QObject::connect(uiState(), &UIState::offroadTransition, this, &OnroadWindow::offroadTransition);
  QObject::connect(uiState(), &UIState::primeChanged, this, &OnroadWindow::primeChanged);

  QObject::connect(&clickTimer, &QTimer::timeout, this, [this]() {
    clickTimer.stop();
    QMouseEvent *event = new QMouseEvent(QEvent::MouseButtonPress, timeoutPoint, Qt::LeftButton, Qt::LeftButton, Qt::NoModifier);
    QApplication::postEvent(this, event);
  });
}

void OnroadWindow::updateState(const UIState &s) {
  // Smart Eco fork: reminders pop up only once the car is in Park - never while driving or stopped at a light
  const auto cs_maint = (*s.sm)["carState"].getCarState();
  maintCard->updateCard(s.scene.started, cs_maint.getGearShifter() != cereal::CarState::GearShifter::PARK, s.scene.night_mode);
  if (!s.scene.started) {
    return;
  }

  QColor bgColor = bg_colors[s.status];
  // Smart Eco fork: the border stays black (off, or steering only) and only lights up when openpilot is fully
  // driving - lime green by day (red-eyed tree frog), electric blue at night (blue poison dart frog).
  if (s.status == STATUS_ENGAGED) {
    bgColor = s.scene.night_mode ? QColor(ELECTRIC_BLUE.red(), ELECTRIC_BLUE.green(), ELECTRIC_BLUE.blue(), 0xf1) : DAY_FROG_GREEN;
  } else if (s.status == STATUS_DISENGAGED || s.status == STATUS_LATERAL_ACTIVE) {
    bgColor = QColor(0x00, 0x00, 0x00, 0xf1);
  }
  Alert alert = Alert::get(*(s.sm), s.scene.started_frame);
  alerts->updateAlert(alert);

  if (s.scene.map_on_left || scene.full_map) {
    split->setDirection(QBoxLayout::LeftToRight);
  } else {
    split->setDirection(QBoxLayout::RightToLeft);
  }

  nvg->updateState(s);

  if (bg != bgColor) {
    // repaint border
    bg = bgColor;
    update();
  }
}

void OnroadWindow::mousePressEvent(QMouseEvent* e) {
  Params params = Params();

  // FrogPilot clickable widgets
  bool widgetClicked = false;

  // Change cruise control increments button
  QRect maxSpeedRect(7, 25, 225, 225);
  bool isMaxSpeedClicked = maxSpeedRect.contains(e->pos());

  // Hide speed button
  QRect hideSpeedRect(rect().center().x() - 175, 50, 350, 350);
  bool isSpeedClicked = hideSpeedRect.contains(e->pos());

  // Speed limit confirmation buttons
  QSize size = this->size();
  QRect leftRect(0, 0, size.width() / 2, size.height());
  QRect rightRect = leftRect.translated(size.width() / 2, 0);
  bool isLeftSideClicked = leftRect.contains(e->pos()) && scene.speed_limit_changed;
  bool isRightSideClicked = rightRect.contains(e->pos()) && scene.speed_limit_changed;

  // Speed limit offset button
  QRect speedLimitRect(7, 250, 225, 225);
  bool isSpeedLimitClicked = speedLimitRect.contains(e->pos());

  if (isMaxSpeedClicked || isSpeedClicked || isSpeedLimitClicked) {
    if (isMaxSpeedClicked && scene.reverse_cruise_ui) {
      bool currentReverseCruise = scene.reverse_cruise;

      uiState()->scene.reverse_cruise = !currentReverseCruise;
      params.putBoolNonBlocking("ReverseCruise", !currentReverseCruise);

    } else if (isSpeedClicked && scene.hide_speed_ui) {
      bool currentHideSpeed = scene.hide_speed;

      uiState()->scene.hide_speed = !currentHideSpeed;
      params.putBoolNonBlocking("HideSpeed", !currentHideSpeed);
    } else if (isSpeedLimitClicked && scene.show_slc_offset_ui) {
      bool currentShowSLCOffset = scene.show_slc_offset;

      uiState()->scene.show_slc_offset = !currentShowSLCOffset;
      params.putBoolNonBlocking("ShowSLCOffset", !currentShowSLCOffset);
    }

    widgetClicked = true;
  } else if (isLeftSideClicked || isRightSideClicked) {
    bool slcConfirmed = isLeftSideClicked && !scene.right_hand_drive || isRightSideClicked && scene.right_hand_drive;
    paramsMemory.putBool("SLCConfirmed", slcConfirmed);
    paramsMemory.putBool("SLCConfirmedPressed", true);

    widgetClicked = true;
  // If the click wasn't for anything specific, change the value of "ExperimentalMode"
  } else if (scene.experimental_mode_via_screen && e->pos() != timeoutPoint) {
    if (clickTimer.isActive()) {
      clickTimer.stop();

      if (scene.conditional_experimental) {
        int override_value = (scene.conditional_status >= 1 && scene.conditional_status <= 6) ? 0 : scene.conditional_status >= 7 ? 1 : 2;
        paramsMemory.putIntNonBlocking("CEStatus", override_value);
      } else {
        bool experimentalMode = params.getBool("ExperimentalMode");
        params.putBoolNonBlocking("ExperimentalMode", !experimentalMode);
      }

    } else {
      clickTimer.start(500);
    }
    widgetClicked = true;
  }

#ifdef ENABLE_MAPS
  if (map != nullptr && !widgetClicked) {
    // Switch between map and sidebar when using navigate on openpilot
    bool sidebarVisible = geometry().x() > 0;
    bool show_map = uiState()->scene.navigate_on_openpilot ? sidebarVisible : !sidebarVisible;
    if (!clickTimer.isActive()) {
      map->setVisible(show_map && !map->isVisible());
      if (scene.full_map) {
        map->setFixedWidth(width());
      } else {
        map->setFixedWidth(topWidget(this)->width() / 2 - UI_BORDER_SIZE);
      }
    }
  }
#endif
  // propagation event to parent(HomeWindow)
  if (!widgetClicked) {
    QWidget::mousePressEvent(e);
  }
}

void OnroadWindow::offroadTransition(bool offroad) {
#ifdef ENABLE_MAPS
  if (!offroad) {
    if (map == nullptr && (uiState()->hasPrime() || !MAPBOX_TOKEN.isEmpty())) {
      auto m = new MapPanel(get_mapbox_settings());
      map = m;

      QObject::connect(m, &MapPanel::mapPanelRequested, this, &OnroadWindow::mapPanelRequested);
      QObject::connect(nvg->map_settings_btn, &MapSettingsButton::clicked, m, &MapPanel::toggleMapSettings);
      QObject::connect(nvg->map_settings_btn_bottom, &MapSettingsButton::clicked, m, &MapPanel::toggleMapSettings);
      nvg->map_settings_btn->setEnabled(true);

      m->setFixedWidth(topWidget(this)->width() / 2 - UI_BORDER_SIZE);
      split->insertWidget(0, m);

      // hidden by default, made visible when navRoute is published
      m->setVisible(false);
    }
  }
#endif

  alerts->updateAlert({});
}

void OnroadWindow::primeChanged(bool prime) {
#ifdef ENABLE_MAPS
  if (map && (!prime && MAPBOX_TOKEN.isEmpty())) {
    nvg->map_settings_btn->setEnabled(false);
    nvg->map_settings_btn->setVisible(false);
    map->deleteLater();
    map = nullptr;
  }
#endif
}

void OnroadWindow::paintEvent(QPaintEvent *event) {
  QPainter p(this);
  p.fillRect(rect(), QColor(bg.red(), bg.green(), bg.blue(), 255));

  // Draw FPS on screen
  if (scene.fps_counter) {
    updateFPSCounter();

    // Format the FPS string
    QString fpsDisplayString = QString("FPS: %1 (%2) | Min: %3 | Max: %4 | Avg: %5")
      .arg(fps, 0, 'f', 2)
      .arg(paramsMemory.getInt("CameraFPS"))
      .arg(minFPS, 0, 'f', 2)
      .arg(maxFPS, 0, 'f', 2)
      .arg(avgFPS, 0, 'f', 2);

    // Configure the text
    p.setFont(InterFont(30, QFont::DemiBold));
    p.setRenderHint(QPainter::TextAntialiasing);
    p.setPen(Qt::white);

    // Center the text
    QRect currentRect = rect();
    int textWidth = p.fontMetrics().horizontalAdvance(fpsDisplayString);
    int xPos = (currentRect.width() - textWidth) / 2;
    int yPos = currentRect.bottom() - 5;

    // Draw the text
    p.drawText(xPos, yPos, fpsDisplayString);

    update();
  }
}

void OnroadWindow::updateFPSCounter() {
  qint64 currentMillis = QDateTime::currentMSecsSinceEpoch();
  std::queue<std::pair<qint64, double>> fpsQueue = std::queue<std::pair<qint64, double>>();

  minFPS = qMin(minFPS, fps);
  maxFPS = qMax(maxFPS, fps);
  fpsQueue.push({currentMillis, fps});

  while (!fpsQueue.empty() && currentMillis - fpsQueue.front().first > 60000) {
    fpsQueue.pop();
  }

  if (!fpsQueue.empty()) {
    double totalFPS = 0;
    std::queue<std::pair<qint64, double>> tempQueue = fpsQueue;
    while (!tempQueue.empty()) {
      totalFPS += tempQueue.front().second;
      tempQueue.pop();
    }
    avgFPS = totalFPS / fpsQueue.size();
  }
}

// ***** onroad widgets *****

// OnroadAlerts
void OnroadAlerts::updateAlert(const Alert &a) {
  if (!alert.equal(a)) {
    alert = a;
    update();
  }
}

void OnroadAlerts::paintEvent(QPaintEvent *event) {
  if (alert.size == cereal::ControlsState::AlertSize::NONE || scene.show_driver_camera && alert.status != cereal::ControlsState::AlertStatus::CRITICAL) {
    return;
  }

  if (scene.hide_alerts && alert.size == cereal::ControlsState::AlertSize::SMALL) {
    return;
  }

  static std::map<cereal::ControlsState::AlertSize, const int> alert_heights = {
    {cereal::ControlsState::AlertSize::SMALL, 271},
    {cereal::ControlsState::AlertSize::MID, 420},
    {cereal::ControlsState::AlertSize::FULL, height()},
  };
  int h = alert_heights[alert.size];

  int margin = 40;
  int radius = 30;
  int offset = scene.always_on_lateral || scene.conditional_experimental || scene.road_name_ui ? 25 : 0;
  if (alert.size == cereal::ControlsState::AlertSize::FULL) {
    margin = 0;
    radius = 0;
    offset = 0;
  }
  QRect r = QRect(0 + margin, height() - h + margin - offset, width() - margin*2, h - margin*2);

  QPainter p(this);

  // draw background + gradient
  p.setPen(Qt::NoPen);
  p.setCompositionMode(QPainter::CompositionMode_SourceOver);
  QColor alertBg = alert_colors[alert.status];
  // Smart Eco fork: Reverse Gear matches the frog theme - lime green by day, electric blue at night
  if (alert.type.startsWith("greenLightWakeUp")) {
    alertBg = QColor(0xC9, 0x22, 0x31, 0xf1);  // wake-up nudge: red
  } else if (alert.type.startsWith("greenLight")) {
    alertBg = QColor(0x2E, 0x8B, 0x3C, 0xf1);  // "Light turned green" in green, not blue
  } else if (alert.type.startsWith("windshieldObstructed")) {
    alertBg = QColor(0xFF, 0xD0, 0x00, 0xf1);  // bright yellow; text gets a black outline below
  } else if (alert.type.startsWith("followingTooClose/")) {
    alertBg = QColor(0x4A, 0x41, 0x2A, 0xf1);  // step 1 only: Pantone 448 C, deliberately unpleasant so the habit fades (red step unchanged)
  } else if (alert.type.startsWith("reverseGear")) {
    alertBg = scene.night_mode ? QColor(ELECTRIC_BLUE.red(), ELECTRIC_BLUE.green(), ELECTRIC_BLUE.blue(), 0xf1) : QColor(0x4F, 0x86, 0x17, 0xf1);  // deeper lime so white text stays readable
  }
  p.setBrush(QBrush(alertBg));
  p.drawRoundedRect(r, radius, radius);
  if (alert.type.startsWith("followingTooClose")) {   // both steps: brown + yellow, then red + yellow
    p.setPen(QPen(QColor(0xFF, 0xD0, 0x00), 10));  // yellow border so the dark brown still stands out at night
    p.setBrush(Qt::NoBrush);
    p.drawRoundedRect(r.adjusted(5, 5, -5, -5), radius, radius);
    p.setPen(Qt::NoPen);
  }

  QLinearGradient g(0, r.y(), 0, r.bottom());
  g.setColorAt(0, QColor::fromRgbF(0, 0, 0, 0.05));
  g.setColorAt(1, QColor::fromRgbF(0, 0, 0, 0.35));

  p.setCompositionMode(QPainter::CompositionMode_DestinationOver);
  p.setBrush(QBrush(g));
  p.drawRoundedRect(r, radius, radius);
  p.setCompositionMode(QPainter::CompositionMode_SourceOver);

  // text
  const QPoint c = r.center();
  p.setPen(QColor(0xff, 0xff, 0xff));
  p.setRenderHint(QPainter::TextAntialiasing);
  if (alert.size == cereal::ControlsState::AlertSize::SMALL) {
    p.setFont(InterFont(74, QFont::DemiBold));
    p.drawText(r, Qt::AlignCenter, alert.text1);
  } else if (alert.size == cereal::ControlsState::AlertSize::MID && alert.type.startsWith("windshieldObstructed")) {
    // Smart Eco fork: white text with a black outline so it reads on the bright yellow
    auto outlined = [&](const QString &text, const QFont &font, int baseline_y) {
      QPainterPath path;
      path.addText(0, 0, font, text);
      const QRectF b = path.boundingRect();
      path.translate((width() - b.width()) / 2.0 - b.x(), baseline_y);
      p.setPen(QPen(Qt::black, 8, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
      p.setBrush(Qt::NoBrush);
      p.drawPath(path);
      p.setPen(Qt::NoPen);
      p.setBrush(Qt::white);
      p.drawPath(path);
    };
    outlined(alert.text1, InterFont(88, QFont::Bold), c.y() - 125 + QFontMetrics(InterFont(88, QFont::Bold)).ascent());
    outlined(alert.text2, InterFont(66), c.y() + 21 + QFontMetrics(InterFont(66)).ascent());
  } else if (alert.size == cereal::ControlsState::AlertSize::MID) {
    p.setFont(InterFont(88, QFont::Bold));
    p.drawText(QRect(0, c.y() - 125, width(), 150), Qt::AlignHCenter | Qt::AlignTop, alert.text1);
    p.setFont(InterFont(66));
    p.drawText(QRect(0, c.y() + 21, width(), 90), Qt::AlignHCenter, alert.text2);
  } else if (alert.size == cereal::ControlsState::AlertSize::FULL) {
    bool l = alert.text1.length() > 15;
    p.setFont(InterFont(l ? 132 : 177, QFont::Bold));
    p.drawText(QRect(0, r.y() + (l ? 240 : 270), width(), 600), Qt::AlignHCenter | Qt::TextWordWrap, alert.text1);
    p.setFont(InterFont(88));
    p.drawText(QRect(0, r.height() - (l ? 361 : 420), width(), 300), Qt::AlignHCenter | Qt::TextWordWrap, alert.text2);
  }
}

// ExperimentalButton
ExperimentalButton::ExperimentalButton(QWidget *parent) : experimental_mode(false), engageable(false), QPushButton(parent), scene(uiState()->scene) {
  setFixedSize(btn_size, btn_size + 10);

  engage_img = loadPixmap("../assets/img_chffr_wheel.png", {img_size, img_size});
  experimental_img = loadPixmap("../assets/img_experimental.svg", {img_size, img_size});
  QObject::connect(this, &QPushButton::clicked, this, &ExperimentalButton::changeMode);

  // Custom steering wheel images
  wheelImages = {
    {0, loadPixmap("../assets/img_chffr_wheel.png", {img_size, img_size})},
    {1, loadPixmap("../frogpilot/assets/wheel_images/lexus.png", {img_size, img_size})},
    {2, loadPixmap("../frogpilot/assets/wheel_images/toyota.png", {img_size, img_size})},
    {3, loadPixmap("../frogpilot/assets/wheel_images/frog.png", {img_size, img_size})},
    {4, loadPixmap("../frogpilot/assets/wheel_images/rocket.png", {img_size, img_size})},
    {5, loadPixmap("../frogpilot/assets/wheel_images/hyundai.png", {img_size, img_size})},
    {6, loadPixmap("../frogpilot/assets/wheel_images/stalin.png", {img_size, img_size})},
    {7, loadPixmap("../frogpilot/assets/random_events/images/firefox.png", {img_size, img_size})},
    {8, loadPixmap("../frogpilot/assets/wheel_images/donut.png", {img_size, img_size})},
    {9, loadPixmap("../frogpilot/assets/wheel_images/donut2.png", {img_size, img_size})},
  };

  wheelImagesGif[1] = new QMovie("../frogpilot/assets/random_events/images/weeb_wheel.gif", QByteArray(), this);
}

void ExperimentalButton::changeMode() {
  Params paramsMemory = Params("/dev/shm/params");

  const auto cp = (*uiState()->sm)["carParams"].getCarParams();
  bool can_change = hasLongitudinalControl(cp) && (params.getBool("ExperimentalModeConfirmed") || scene.experimental_mode_via_screen);
  if (can_change) {
    if (scene.conditional_experimental) {
      int override_value = (scene.conditional_status >= 1 && scene.conditional_status <= 4) ? 0 : scene.conditional_status >= 5 ? 3 : 4;
      paramsMemory.putIntNonBlocking("ConditionalStatus", override_value);
    } else {
      params.putBool("ExperimentalMode", !experimental_mode);
    }
  }
}

void ExperimentalButton::updateState(const UIState &s, bool leadInfo) {
  const auto cs = (*s.sm)["controlsState"].getControlsState();
  bool eng = cs.getEngageable() || cs.getEnabled() || scene.always_on_lateral_active;
  if ((cs.getExperimentalMode() != experimental_mode) || (eng != engageable)) {
    engageable = eng;
    experimental_mode = cs.getExperimentalMode();
    update();
  }

  // FrogPilot variables
  firefoxRandomEventTriggered = scene.current_random_event == 1;
  weebRandomEventTriggered = scene.current_random_event == 2;
  rotatingWheel = scene.rotating_wheel;
  wheelIcon = scene.wheel_icon;
  wheelIconGif = 0;

  y_offset = leadInfo && scene.map_open ? 10 : 0;   // Smart Eco fork: only in its upper right spot

  if (firefoxRandomEventTriggered) {
    static int rotationDegree = 0;
    rotationDegree = (rotationDegree + 36) % 360;
    steeringAngleDeg = rotationDegree;
    wheelIcon = 7;
    update();

  } else if (weebRandomEventTriggered) {
    if (!gifLabel) {
      gifLabel = new QLabel(this);
      QMovie *movie = new QMovie("../frogpilot/assets/random_events/images/weeb_wheel.gif");
      gifLabel->setMovie(movie);
      movie->start();
      gifLabel->setFixedSize(img_size, img_size);
      gifLabel->move((width() - gifLabel->width()) / 2, (height() - gifLabel->height()) / 2 + y_offset);
    }
    gifLabel->show();
    wheelIconGif = 1;
    update();

  } else {
    if (gifLabel) {
      gifLabel->hide();
    }
    if (rotatingWheel) {
      // Update the icon so the steering wheel rotates in real time
      if (steeringAngleDeg != scene.steering_angle_deg) {
        steeringAngleDeg = scene.steering_angle_deg;
        update();
      }
    } else {
      steeringAngleDeg = 0;
    }
  }
}

void ExperimentalButton::paintEvent(QPaintEvent *event) {
  if (wheelIcon < 0) {
    return;
  }

  QPainter p(this);
  // Custom steering wheel icon
  engage_img = wheelImages[wheelIcon];
  QPixmap img = wheelIcon ? engage_img : (experimental_mode ? experimental_img : engage_img);

  QMovie *gif = wheelImagesGif[wheelIconGif];

  QColor background_color = wheelIcon != 0 && !isDown() && engageable ?
    (scene.always_on_lateral_active ? QColor(53, 0, 128, 255) :
    (scene.conditional_status == 1 ? QColor(255, 246, 0, 255) :
    (experimental_mode ? QColor(255, 170, 0, 241) :
    (scene.navigate_on_openpilot ? QColor(49, 161, 238, 255) : QColor(0, 0, 0, 166))))) :
    QColor(0, 0, 0, 166);

  if (!(scene.show_driver_camera || scene.map_open && scene.full_map)) {
    if (wheelIconGif != 0) {
      QBrush backgroundBrush(background_color);
      drawIconGif(p, QPoint(btn_size / 2, btn_size / 2 + y_offset), *gif, backgroundBrush, 1.0);
    } else {
      drawIcon(p, QPoint(btn_size / 2, btn_size / 2 + y_offset), img, background_color, (isDown() || !(engageable || scene.always_on_lateral_active)) ? 0.6 : 1.0, steeringAngleDeg);
    }
  }
}


// MapSettingsButton
MapSettingsButton::MapSettingsButton(QWidget *parent) : QPushButton(parent) {
  setFixedSize(btn_size, btn_size + 20);
  settings_img = loadPixmap("../assets/navigation/icon_directions_outlined.svg", {img_size, img_size});

  // hidden by default, made visible if map is created (has prime or mapbox token)
  setVisible(false);
  setEnabled(false);
}

void MapSettingsButton::paintEvent(QPaintEvent *event) {
  QPainter p(this);
  drawIcon(p, QPoint(btn_size / 2, btn_size / 2), settings_img, QColor(0, 0, 0, 166), isDown() ? 0.6 : 1.0);
}


// Window that shows camera view and variety of info drawn on top
AnnotatedCameraWidget::AnnotatedCameraWidget(VisionStreamType type, QWidget* parent) : fps_filter(UI_FREQ, 3, 1. / UI_FREQ), CameraWidget("camerad", type, true, parent), scene(uiState()->scene) {
  pm = std::make_unique<PubMaster, const std::initializer_list<const char *>>({"uiDebug"});

  main_layout = new QVBoxLayout(this);
  main_layout->setMargin(UI_BORDER_SIZE);
  main_layout->setSpacing(0);

  QHBoxLayout *buttons_layout = new QHBoxLayout();
  buttons_layout->setSpacing(0);

  // Neokii screen recorder
  recorder_btn = new ScreenRecorder(this);
  buttons_layout->addWidget(recorder_btn);

  // Smart Eco fork: the steering wheel icon sits in the lower right, past the efficiency number (placeWheelIcon). Its old
  // room stays empty so the record button doesn't move.
  experimental_btn = new ExperimentalButton(this);
  buttons_layout->addSpacerItem(new QSpacerItem(btn_size, btn_size + 10, QSizePolicy::Fixed, QSizePolicy::Fixed));

  QVBoxLayout *top_right_layout = new QVBoxLayout();
  top_right_layout->setSpacing(0);
  top_right_layout->addLayout(buttons_layout);

  pedal_icons = new PedalIcons(this);
  top_right_layout->addWidget(pedal_icons, 0, Qt::AlignRight);

  main_layout->addLayout(top_right_layout, 0);
  main_layout->setAlignment(top_right_layout, Qt::AlignTop | Qt::AlignRight);

  map_settings_btn = new MapSettingsButton(this);
  main_layout->addWidget(map_settings_btn, 0, Qt::AlignBottom | Qt::AlignRight);

  dm_img = loadPixmap("../assets/img_driver_face.png", {img_size + 5, img_size + 5});

  // Initialize FrogPilot widgets
  initializeFrogPilotWidgets();
}

void AnnotatedCameraWidget::updateState(const UIState &s) {
  const int SET_SPEED_NA = 255;
  const SubMaster &sm = *(s.sm);

  // Night view: brighten shadows/contrast of the camera picture as it gets dark.
  // light_sensor is 0 (dark) .. 100 (bright). Full effect at <=10, none at >=40.
  // Display only; the driving model never sees this.
  float darkness = std::clamp((40.0f - s.scene.light_sensor) / 30.0f, 0.0f, 1.0f);
  const float NIGHT_VIEW_STRENGTH = 0.7f;  // 0.0 = off, 1.0 = maximum
  float night_target = darkness * NIGHT_VIEW_STRENGTH;
  night_boost += 0.05f * (night_target - night_boost);  // ease in/out, no flicker

  const bool cs_alive = sm.alive("controlsState");
  const bool nav_alive = sm.alive("navInstruction") && sm["navInstruction"].getValid();
  const auto cs = sm["controlsState"].getControlsState();
  const auto car_state = sm["carState"].getCarState();
  const auto nav_instruction = sm["navInstruction"].getNavInstruction();

  // Handle older routes where vCruiseCluster is not set
  float v_cruise = cs.getVCruiseCluster() == 0.0 ? cs.getVCruise() : cs.getVCruiseCluster();
  setSpeed = cs_alive ? v_cruise : SET_SPEED_NA;
  is_cruise_set = setSpeed > 0 && (int)setSpeed != SET_SPEED_NA;
  if (is_cruise_set && !s.scene.is_metric) {
    setSpeed *= KM_TO_MILE;
  }

  // Handle older routes where vEgoCluster is not set
  v_ego_cluster_seen = v_ego_cluster_seen || car_state.getVEgoCluster() != 0.0;
  float v_ego = v_ego_cluster_seen && !scene.wheel_speed ? car_state.getVEgoCluster() : car_state.getVEgo();
  speed = cs_alive ? std::max<float>(0.0, v_ego) : 0.0;
  speed *= s.scene.is_metric ? MS_TO_KPH : MS_TO_MPH;

  auto speed_limit_sign = nav_instruction.getSpeedLimitSign();
  speedLimit = slcOverridden ? scene.speed_limit_overridden_speed : speedLimitController ? slcSpeedLimit : nav_alive ? nav_instruction.getSpeedLimit() : 0.0;
  speedLimit *= (s.scene.is_metric ? MS_TO_KPH : MS_TO_MPH);
  if (speedLimitController && !slcOverridden) {
    speedLimit = speedLimit - (showSLCOffset ? slcSpeedLimitOffset : 0);
  }

  has_us_speed_limit = (nav_alive && speed_limit_sign == cereal::NavInstruction::SpeedLimitSign::MUTCD) || (speedLimitController && !useViennaSLCSign);
  has_eu_speed_limit = (nav_alive && speed_limit_sign == cereal::NavInstruction::SpeedLimitSign::VIENNA) || (speedLimitController && useViennaSLCSign);
  is_metric = s.scene.is_metric;
  speedUnit =  s.scene.is_metric ? tr("km/h") : tr("mph");
  hideBottomIcons = (cs.getAlertSize() != cereal::ControlsState::AlertSize::NONE || customSignals && (turnSignalLeft || turnSignalRight)) || fullMapOpen || showDriverCamera;
  status = s.status;

  // update engageability/experimental mode button
  experimental_btn->updateState(s, leadInfo);
  placeWheelIcon();

  // update DM icon
  auto dm_state = sm["driverMonitoringState"].getDriverMonitoringState();
  dmActive = dm_state.getIsActiveMode();
  rightHandDM = dm_state.getIsRHD();
  // DM icon transition
  dm_fade_state = std::clamp(dm_fade_state+0.2*(0.5-dmActive), 0.0, 1.0);

  // hide map settings button for alerts and flip for right hand DM
  if (map_settings_btn->isEnabled()) {
    map_settings_btn->setVisible(!hideBottomIcons && compass && !scene.hide_map_icon);
    main_layout->setAlignment(map_settings_btn, (rightHandDM ? Qt::AlignLeft : Qt::AlignRight) | (compass ? Qt::AlignTop : Qt::AlignBottom));
  }
}

void AnnotatedCameraWidget::placeWheelIcon() {
  // Across from the driver-monitoring face, at the same height and distance from the edge. With the map open there's no
  // room next to the numbers, so it goes back to the upper right.
  const int edge = UI_BORDER_SIZE + (alwaysOnLateral || conditionalExperimental || roadNameUI ? 25 : 0);
  const bool low = !mapOpen;
  const int x = low && rightHandDM ? edge : width() - (low ? edge : UI_BORDER_SIZE) - btn_size;
  const QPoint spot(x, low ? height() - edge - btn_size : UI_BORDER_SIZE);
  if (experimental_btn->pos() != spot) experimental_btn->move(spot);

  // what else can sit in the lower right (map button, lane position arrows, compass) goes above it
  const int room = low && !onroadAdjustableProfiles ? btn_size + 30 : 0;
  if (bottom_layout->contentsMargins().bottom() != room) bottom_layout->setContentsMargins(0, 0, 0, room);
}

void AnnotatedCameraWidget::drawHud(QPainter &p) {
  p.save();

  // Header gradient
  QLinearGradient bg(0, UI_HEADER_HEIGHT - (UI_HEADER_HEIGHT / 2.5), 0, UI_HEADER_HEIGHT);
  bg.setColorAt(0, QColor::fromRgbF(0, 0, 0, 0.45));
  bg.setColorAt(1, QColor::fromRgbF(0, 0, 0, 0));
  p.fillRect(0, 0, width(), UI_HEADER_HEIGHT, bg);

  QString speedLimitStr = (speedLimit > 1) ? QString::number(std::nearbyint(speedLimit)) : "–";
  QString speedLimitOffsetStr = slcSpeedLimitOffset == 0 ? "–" : QString::number(slcSpeedLimitOffset, 'f', 0).prepend(slcSpeedLimitOffset > 0 ? "+" : "");
  QString speedStr = QString::number(std::nearbyint(speed));
  QString setSpeedStr = is_cruise_set ? QString::number(std::nearbyint(setSpeed - cruiseAdjustment)) : "–";

  if (!(scene.hide_max_speed || showDriverCamera)) {
    // Draw outer box + border to contain set speed and speed limit
    const int sign_margin = 12;
    const int us_sign_height = 186;
    const int eu_sign_size = 176;

    const QSize default_size = {172, 204};
    QSize set_speed_size = default_size;
    if (is_metric || has_eu_speed_limit) set_speed_size.rwidth() = 200;
    if (has_us_speed_limit && speedLimitStr.size() >= 3) set_speed_size.rwidth() = 223;

    if (has_us_speed_limit) set_speed_size.rheight() += us_sign_height + sign_margin;
    else if (has_eu_speed_limit) set_speed_size.rheight() += eu_sign_size + sign_margin;

    int top_radius = 32;
    int bottom_radius = has_eu_speed_limit ? 100 : 32;

    QRect set_speed_rect(QPoint(60 + (default_size.width() - set_speed_size.width()) / 2, 45), set_speed_size);
    if (is_cruise_set && cruiseAdjustment) {
      float transition = qBound(0.0f, 4.0f * (cruiseAdjustment / setSpeed), 1.0f);
      QColor min = whiteColor(75);
      QColor max = vtscControllingCurve ? redColor(75) : greenColor(75);

      p.setPen(QPen(QColor::fromRgbF(
        min.redF()   + transition * (max.redF()   - min.redF()),
        min.greenF() + transition * (max.greenF() - min.greenF()),
        min.blueF()  + transition * (max.blueF()  - min.blueF())
      ), 6));
    } else if (scene.reverse_cruise) {
      p.setPen(QPen(QColor(0, 150, 255), 6));
    } else if (!scene.night_mode) {
      p.setPen(QPen(DAY_FROG_ORANGE, 6));  // day theme accent
    } else {
      p.setPen(QPen(ELECTRIC_BLUE, 6));  // night theme accent: the dart frog's electric blue
    }
    p.setBrush(blackColor(166));
    drawRoundedRect(p, set_speed_rect, top_radius, top_radius, bottom_radius, bottom_radius);

    // Draw MAX
    QColor max_color = QColor(0x80, 0xd8, 0xa6, 0xff);
    QColor set_speed_color = whiteColor();
    if (is_cruise_set) {
      if (status == STATUS_DISENGAGED) {
        max_color = whiteColor();
      } else if (status == STATUS_OVERRIDE) {
        max_color = QColor(0x91, 0x9b, 0x95, 0xff);
      } else if (speedLimit > 0) {
        auto interp_color = [=](QColor c1, QColor c2, QColor c3) {
          return speedLimit > 0 ? interpColor(setSpeed, {speedLimit + 5, speedLimit + 15, speedLimit + 25}, {c1, c2, c3}) : c1;
        };
        max_color = interp_color(max_color, QColor(0xff, 0xe4, 0xbf), QColor(0xff, 0xbf, 0xbf));
        set_speed_color = interp_color(set_speed_color, QColor(0xff, 0x95, 0x00), QColor(0xff, 0x00, 0x00));
      }
    } else {
      max_color = QColor(0xa6, 0xa6, 0xa6, 0xff);
      set_speed_color = QColor(0x72, 0x72, 0x72, 0xff);
    }
    p.setFont(InterFont(40, QFont::DemiBold));
    p.setPen(max_color);
    p.drawText(set_speed_rect.adjusted(0, 27, 0, 0), Qt::AlignTop | Qt::AlignHCenter, tr("MAX"));
    p.setFont(InterFont(90, QFont::Bold));
    p.setPen(set_speed_color);
    p.drawText(set_speed_rect.adjusted(0, 77, 0, 0), Qt::AlignTop | Qt::AlignHCenter, setSpeedStr);

    // Smart Eco fork: small "RAIN MODE" tag under the MAX box while rain mode is on
    if (scene.rain_mode) {
      const QRect tag(set_speed_rect.x(), set_speed_rect.bottom() + 14, set_speed_rect.width(), 52);
      p.setPen(Qt::NoPen);
      p.setBrush(QColor(ELECTRIC_BLUE.red(), ELECTRIC_BLUE.green(), ELECTRIC_BLUE.blue(), 210));
      p.drawRoundedRect(tag, 18, 18);
      p.setPen(Qt::white);
      p.setFont(InterFont(30, QFont::DemiBold));
      p.drawText(tag, Qt::AlignCenter, scene.rain_auto ? tr("RAIN · AUTO") : tr("RAIN MODE"));
    }
    // Smart Eco fork: "BRAKE CLEAN" tag (stacks under the rain tag if both are on)
    if (scene.brake_clean) {
      const int y0 = set_speed_rect.bottom() + 14 + (scene.rain_mode ? 66 : 0);
      const QRect tag(set_speed_rect.x(), y0, set_speed_rect.width(), 52);
      p.setPen(Qt::NoPen);
      p.setBrush(QColor(0x8A, 0x8F, 0x96, 220));
      p.drawRoundedRect(tag, 18, 18);
      p.setPen(Qt::white);
      p.setFont(InterFont(30, QFont::DemiBold));
      p.drawText(tag, Qt::AlignCenter, tr("BRAKE CLEAN"));
    }

    const QRect sign_rect = set_speed_rect.adjusted(sign_margin, default_size.height(), -sign_margin, -sign_margin);
    // US/Canada (MUTCD style) sign
    if (has_us_speed_limit) {
      p.setPen(Qt::NoPen);
      p.setBrush(whiteColor());
      p.drawRoundedRect(sign_rect, 24, 24);
      p.setPen(QPen(blackColor(), 6));
      p.drawRoundedRect(sign_rect.adjusted(9, 9, -9, -9), 16, 16);

      p.save();
      p.setOpacity(slcOverridden ? 0.25 : 1.0);
      if (speedLimitController && showSLCOffset && !slcOverridden) {
        p.setFont(InterFont(28, QFont::DemiBold));
        p.drawText(sign_rect.adjusted(0, 22, 0, 0), Qt::AlignTop | Qt::AlignHCenter, tr("LIMIT"));
        p.setFont(InterFont(70, QFont::Bold));
        p.drawText(sign_rect.adjusted(0, 51, 0, 0), Qt::AlignTop | Qt::AlignHCenter, speedLimitStr);
        p.setFont(InterFont(50, QFont::DemiBold));
        p.drawText(sign_rect.adjusted(0, 120, 0, 0), Qt::AlignTop | Qt::AlignHCenter, speedLimitOffsetStr);
      } else {
        p.setFont(InterFont(28, QFont::DemiBold));
        p.drawText(sign_rect.adjusted(0, 22, 0, 0), Qt::AlignTop | Qt::AlignHCenter, tr("SPEED"));
        p.drawText(sign_rect.adjusted(0, 51, 0, 0), Qt::AlignTop | Qt::AlignHCenter, tr("LIMIT"));
        p.setFont(InterFont(70, QFont::Bold));
        p.drawText(sign_rect.adjusted(0, 85, 0, 0), Qt::AlignTop | Qt::AlignHCenter, speedLimitStr);
      }
      p.restore();
    }

    // EU (Vienna style) sign
    if (has_eu_speed_limit) {
      p.setPen(Qt::NoPen);
      p.setBrush(whiteColor());
      p.drawEllipse(sign_rect);
      p.setPen(QPen(Qt::red, 20));
      p.drawEllipse(sign_rect.adjusted(16, 16, -16, -16));

      p.save();
      p.setOpacity(slcOverridden ? 0.25 : 1.0);
      p.setPen(blackColor());
      if (showSLCOffset) {
        p.setFont(InterFont((speedLimitStr.size() >= 3) ? 60 : 70, QFont::Bold));
        p.drawText(sign_rect.adjusted(0, -25, 0, 0), Qt::AlignCenter, speedLimitStr);
        p.setFont(InterFont(40, QFont::DemiBold));
        p.drawText(sign_rect.adjusted(0, 100, 0, 0), Qt::AlignTop | Qt::AlignHCenter, speedLimitOffsetStr);
      } else {
        p.setFont(InterFont((speedLimitStr.size() >= 3) ? 60 : 70, QFont::Bold));
        p.drawText(sign_rect, Qt::AlignCenter, speedLimitStr);
      }
      p.restore();
    }
    p.restore();
  }

  // current speed
  if (!(scene.hide_speed || fullMapOpen || showDriverCamera)) {
    p.setFont(InterFont(176, QFont::Bold));
    drawText(p, rect().center().x(), 210, speedStr);
    p.setFont(InterFont(66));
    drawText(p, rect().center().x(), 290, speedUnit, 200);
  }

  p.restore();
}

void AnnotatedCameraWidget::drawText(QPainter &p, int x, int y, const QString &text, int alpha) {
  QRect real_rect = p.fontMetrics().boundingRect(text);
  real_rect.moveCenter({x, y - real_rect.height() / 2});

  p.setPen(QColor(0xff, 0xff, 0xff, alpha));
  p.drawText(real_rect.x(), real_rect.bottom(), text);
}

void AnnotatedCameraWidget::initializeGL() {
  CameraWidget::initializeGL();
  qInfo() << "OpenGL version:" << QString((const char*)glGetString(GL_VERSION));
  qInfo() << "OpenGL vendor:" << QString((const char*)glGetString(GL_VENDOR));
  qInfo() << "OpenGL renderer:" << QString((const char*)glGetString(GL_RENDERER));
  qInfo() << "OpenGL language version:" << QString((const char*)glGetString(GL_SHADING_LANGUAGE_VERSION));

  prev_draw_t = millis_since_boot();
  setBackgroundColor(bg_colors[STATUS_DISENGAGED]);
}

void AnnotatedCameraWidget::updateFrameMat() {
  CameraWidget::updateFrameMat();
  UIState *s = uiState();
  int w = width(), h = height();

  s->fb_w = w;
  s->fb_h = h;

  // Apply transformation such that video pixel coordinates match video
  // 1) Put (0, 0) in the middle of the video
  // 2) Apply same scaling as video
  // 3) Put (0, 0) in top left corner of video
  s->car_space_transform.reset();
  s->car_space_transform.translate(w / 2 - x_offset, h / 2 - y_offset)
      .scale(zoom, zoom)
      .translate(-intrinsic_matrix.v[2], -intrinsic_matrix.v[5]);
}

void AnnotatedCameraWidget::drawLaneLines(QPainter &painter, const UIState *s) {
  painter.save();

  SubMaster &sm = *(s->sm);

  // lanelines (Stephen: white by day, black at night; fades with the model's confidence like stock)
  const float lineShade = scene.night_mode ? 0.0 : 1.0;
  // Smart Eco fork: green lines, earned in two stages (Dec 20-21). With your foot on the gas and the ECO score at 9.5 or
  // higher: after 10 seconds straight the road edges turn the ECO green, after 10 more the two lines of your own lane do
  // too. Green only, never yellow or red. Letting off the pedal, dropping under 9.5, stopping, or turning the eco numbers
  // off sends both straight back to plain (about half a second, no flicker) and the 20 seconds start over.
  const bool onGas = sm["carState"].getCarState().getGasPressed();
  const bool inZone = onGas && scene.smart_eco_score_ui && scene.eco_alive && !scene.eco_stopped && scene.eco_score_shown >= 9.5f;
  static qint64 zoneSinceMs = -1;
  const qint64 nowMs = QDateTime::currentMSecsSinceEpoch();
  if (!inZone) {
    zoneSinceMs = -1;
  } else if (zoneSinceMs < 0) {
    zoneSinceMs = nowMs;
  }
  const qint64 zoneMs = zoneSinceMs >= 0 ? nowMs - zoneSinceMs : -1;
  static float edgeGreen = 0.0f, laneGreen = 0.0f;
  edgeGreen += std::clamp((zoneMs >= 10000 ? 1.0f : 0.0f) - edgeGreen, -0.04f, 0.04f);   // ~0.5 s fade at 20 fps
  laneGreen += std::clamp((zoneMs >= 20000 ? 1.0f : 0.0f) - laneGreen, -0.04f, 0.04f);
  auto greened = [&](float g) {
    return std::array<float, 3>{lineShade + (0x4C / 255.0f - lineShade) * g, lineShade + (0xC3 / 255.0f - lineShade) * g,
                                lineShade + (0x6A / 255.0f - lineShade) * g};
  };
  const auto laneRGB = greened(laneGreen);

  for (int i = 0; i < std::size(scene.lane_line_vertices); ++i) {
    if (true) {
      const bool ownLane = i == 1 || i == 2;   // the two lines of your own lane go green in stage two
      painter.setBrush(ownLane ? QColor::fromRgbF(laneRGB[0], laneRGB[1], laneRGB[2], std::clamp<float>(scene.lane_line_probs[i], 0.0, 0.7))
                               : QColor::fromRgbF(lineShade, lineShade, lineShade, std::clamp<float>(scene.lane_line_probs[i], 0.0, 0.7)));
    } else if (currentHolidayTheme != 0) {
      painter.setBrush(std::get<3>(holidayThemeConfiguration[currentHolidayTheme]).begin()->second);
    } else if (customColors != 0) {
      painter.setBrush(std::get<3>(themeConfiguration[customColors]).begin()->second);
    } else {
      painter.setBrush(QColor::fromRgbF(1.0, 1.0, 1.0, std::clamp<float>(scene.lane_line_probs[i], 0.0, 0.7)));
    }
    painter.drawPolygon(scene.lane_line_vertices[i]);
  }

  const auto edgeRGB = greened(edgeGreen);
  for (int i = 0; i < std::size(scene.road_edge_vertices); ++i) {
    if (true) {
      painter.setBrush(QColor::fromRgbF(edgeRGB[0], edgeRGB[1], edgeRGB[2], std::clamp<float>(1.0 - scene.road_edge_stds[i], 0.0, 1.0)));
    } else if (currentHolidayTheme != 0) {
      painter.setBrush(std::get<3>(holidayThemeConfiguration[currentHolidayTheme]).begin()->second);
    } else if (customColors != 0) {
      painter.setBrush(std::get<3>(themeConfiguration[customColors]).begin()->second);
    } else {
      painter.setBrush(QColor::fromRgbF(1.0, 0, 0, std::clamp<float>(1.0 - scene.road_edge_stds[i], 0.0, 1.0)));
    }
    painter.drawPolygon(scene.road_edge_vertices[i]);
  }

  // paint path
  QLinearGradient bg(0, height(), 0, 0);
  if (sm["controlsState"].getControlsState().getExperimentalMode() || scene.acceleration_path) {
    // The first half of track_vertices are the points for the right side of the path
    // and the indices match the positions of accel from uiPlan
    const auto &acceleration_const = sm["uiPlan"].getUiPlan().getAccel();
    const int max_len = std::min<int>(scene.track_vertices.length() / 2, acceleration_const.size());

    // Copy of the acceleration vector
    std::vector<float> acceleration;
    for (int i = 0; i < acceleration_const.size(); i++) {
      acceleration.push_back(acceleration_const[i]);
    }

    for (int i = 0; i < max_len; ++i) {
      // Some points are out of frame
      if (scene.track_vertices[i].y() < 0 || scene.track_vertices[i].y() > height()) continue;

      // Flip so 0 is bottom of frame
      float lin_grad_point = (height() - scene.track_vertices[i].y()) / height();

      // If acceleration is between -0.2 and 0.2, resort to the theme color
      if (std::abs(acceleration[i]) < 0.2 && (currentHolidayTheme != 0)) {
        const auto &colorMap = std::get<3>(holidayThemeConfiguration[currentHolidayTheme]);
        for (const auto &[position, brush] : colorMap) {
          bg.setColorAt(position, brush.color());
        }
      } else if (std::abs(acceleration[i]) < 0.2 && (customColors != 0)) {
        const auto &colorMap = std::get<3>(themeConfiguration[customColors]);
        for (const auto &[position, brush] : colorMap) {
          bg.setColorAt(position, brush.color());
        }
      } else {
        // speed up: 120, slow down: 0
        float path_hue = fmax(fmin(60 + acceleration[i] * 35, 120), 0);
        // FIXME: painter.drawPolygon can be slow if hue is not rounded
        path_hue = int(path_hue * 100 + 0.5) / 100;

        float saturation = fmin(fabs(acceleration[i] * 1.5), 1);
        float lightness = util::map_val(saturation, 0.0f, 1.0f, 0.95f, 0.62f);  // lighter when grey
        float alpha = util::map_val(lin_grad_point, 0.75f / 2.f, 0.75f, 0.4f, 0.0f);  // matches previous alpha fade
        bg.setColorAt(lin_grad_point, QColor::fromHslF(path_hue / 360., saturation, lightness, alpha));

        // Skip a point, unless next is last
        i += (i + 2) < max_len ? 1 : 0;
      }
    }

  } else if (currentHolidayTheme != 0) {
    const auto &colorMap = std::get<3>(holidayThemeConfiguration[currentHolidayTheme]);
    for (const auto &[position, brush] : colorMap) {
      bg.setColorAt(position, brush.color());
    }
  } else if (customColors != 0) {
    const auto &colorMap = std::get<3>(themeConfiguration[customColors]);
    for (const auto &[position, brush] : colorMap) {
      bg.setColorAt(position, brush.color());
    }
  } else {
    bg.setColorAt(0.0, QColor::fromHslF(148 / 360., 0.94, 0.51, 0.4));
    bg.setColorAt(0.5, QColor::fromHslF(112 / 360., 1.0, 0.68, 0.35));
    bg.setColorAt(1.0, QColor::fromHslF(112 / 360., 1.0, 0.68, 0.0));
  }

  // Stephen's mode colors (override themes/acceleration coloring):
  //   Day (tree frog): Always On Lateral fill lime green, outline electric blue. Night: electric blue fill, black outline.
  //   Same colors whether steering only or fully engaged (no silver); off = faint neutral.
  const UIStatus mode = uiState()->status;
  const bool modeOn = mode == STATUS_LATERAL_ACTIVE || mode == STATUS_ENGAGED || mode == STATUS_OVERRIDE;
  const QColor modeFill = modeOn ? (scene.night_mode ? ELECTRIC_BLUE : DAY_FROG_GREEN) : QColor(0x80, 0x80, 0x80);
  const QColor modeEdge = scene.night_mode ? QColor(0x00, 0x00, 0x00) : ELECTRIC_BLUE;  // day: tree-frog blue flanks; night: black edges on the blue path
  const bool modeOff = !modeOn;
  bg = QLinearGradient(0, height(), 0, 0);
  // Day lime is far brighter than the night blue, so it gets less opacity to look equally see-through
  const bool dayLime = modeOn && !scene.night_mode;
  bg.setColorAt(0.0, QColor(modeFill.red(), modeFill.green(), modeFill.blue(), modeOff ? 30 : (dayLime ? 90 : 140)));
  bg.setColorAt(0.5, QColor(modeFill.red(), modeFill.green(), modeFill.blue(), modeOff ? 20 : (dayLime ? 65 : 110)));
  bg.setColorAt(1.0, QColor(modeFill.red(), modeFill.green(), modeFill.blue(), 0));

  painter.setBrush(bg);
  painter.drawPolygon(scene.track_vertices);

  // Create new path with track vertices and track edge vertices
  QPainterPath path;
  path.addPolygon(scene.track_vertices);
  path.addPolygon(scene.track_edge_vertices);

  // Paint path edges
  QLinearGradient pe(0, height(), 0, 0);
  if (alwaysOnLateralActive) {
    pe.setColorAt(0.0, QColor::fromHslF(178 / 360., 0.90, 0, 1.0));
    pe.setColorAt(0.5, QColor::fromHslF(178 / 360., 0.90, 0, 0.5));
    pe.setColorAt(1.0, QColor::fromHslF(178 / 360., 0.90, 0, 0.1));
  } else if (conditionalStatus == 1 || conditionalStatus == 3) {
    pe.setColorAt(0.0, QColor::fromHslF(58 / 360., 1.00, 0.50, 1.0));
    pe.setColorAt(0.5, QColor::fromHslF(58 / 360., 1.00, 0.50, 0.5));
    pe.setColorAt(1.0, QColor::fromHslF(58 / 360., 1.00, 0.50, 0.1));
  } else if (experimentalMode) {
    pe.setColorAt(0.0, QColor::fromHslF(40 / 360., 1.0, 0.50, 1.0));
    pe.setColorAt(0.5, QColor::fromHslF(40 / 360., 1.0, 0.50, 0.5));
    pe.setColorAt(1.0, QColor::fromHslF(40 / 360., 1.0, 0.50, 0.1));
  } else if (scene.navigate_on_openpilot) {
    pe.setColorAt(0.0, QColor::fromHslF(205 / 360., 0.85, 0.56, 1.0));
    pe.setColorAt(0.5, QColor::fromHslF(205 / 360., 0.85, 0.56, 0.5));
    pe.setColorAt(1.0, QColor::fromHslF(205 / 360., 0.85, 0.56, 0.1));
  } else if (currentHolidayTheme != 0) {
    const auto &colorMap = std::get<3>(holidayThemeConfiguration[currentHolidayTheme]);
    for (const auto &[position, brush] : colorMap) {
      QColor darkerColor = brush.color().darker(20);
      pe.setColorAt(position, darkerColor);
    }
  } else if (customColors != 0) {
    const auto &colorMap = std::get<3>(themeConfiguration[customColors]);
    for (const auto &[position, brush] : colorMap) {
      QColor darkerColor = brush.color().darker(20);
      pe.setColorAt(position, darkerColor);
    }
  } else {
    pe.setColorAt(0.0, QColor::fromHslF(148 / 360., 0.94, 0.51, 1.0));
    pe.setColorAt(0.5, QColor::fromHslF(112 / 360., 1.00, 0.68, 0.5));
    pe.setColorAt(1.0, QColor::fromHslF(112 / 360., 1.00, 0.68, 0.1));
  }

  pe = QLinearGradient(0, height(), 0, 0);
  pe.setColorAt(0.0, QColor(modeEdge.red(), modeEdge.green(), modeEdge.blue(), modeOff ? 60 : 230));
  pe.setColorAt(0.5, QColor(modeEdge.red(), modeEdge.green(), modeEdge.blue(), modeOff ? 30 : 120));
  pe.setColorAt(1.0, QColor(modeEdge.red(), modeEdge.green(), modeEdge.blue(), 25));

  painter.setBrush(pe);
  painter.drawPath(path);

  // Smart Eco fork: Move Over / Ghost Lane - where the car is being held, over the model's own path.
  // Faint and dashed while Move Over is counting down, solid once it has the wheel.
  // Ghost Lane (4) has no blue path: it doesn't hold the car to a spot, the dashed ghost lines below are its sign.
  if (scene.lane_hold_state != 0 && scene.lane_hold_state != 4 && scene.lane_hold_vertices.size() > 2) {
    const bool arming = scene.lane_hold_state == 1;
    QLinearGradient hold_bg(0, height(), 0, 0);
    hold_bg.setColorAt(0.0, QColor(133, 183, 235, arming ? 60 : 150));
    hold_bg.setColorAt(1.0, QColor(133, 183, 235, arming ? 10 : 30));
    QPen hold_pen(QColor(181, 212, 244, arming ? 150 : 230), 4);
    if (arming) hold_pen.setStyle(Qt::DashLine);
    painter.setPen(hold_pen);
    painter.setBrush(hold_bg);
    painter.drawPolygon(scene.lane_hold_vertices);
    painter.setPen(Qt::NoPen);
  }

  // Smart Eco fork: Ghost Lane - the lane it trusted, drawn as faint dashed ghost lines while it holds
  if (scene.lane_hold_state >= 3) {
    QPen gap_pen(QColor(232, 232, 232, 115), 6, Qt::DashLine);
    painter.setPen(gap_pen);
    painter.setBrush(Qt::NoBrush);
    for (const QPolygonF &line : scene.lane_gap_lines) {
      if (line.size() > 1) painter.drawPolyline(line);
    }
    painter.setPen(Qt::NoPen);
  }

  // Paint blindspot path
  if (scene.blind_spot_path) {
    QLinearGradient bs(0, height(), 0, 0);
    if (blindSpotLeft || blindSpotRight) {
      bs.setColorAt(0.0, QColor::fromHslF(0 / 360., 0.75, 0.50, 0.6));
      bs.setColorAt(0.5, QColor::fromHslF(0 / 360., 0.75, 0.50, 0.4));
      bs.setColorAt(1.0, QColor::fromHslF(0 / 360., 0.75, 0.50, 0.2));
    }

    painter.setBrush(bs);
    if (blindSpotLeft) {
      painter.drawPolygon(scene.track_adjacent_vertices[4]);
    }
    if (blindSpotRight) {
      painter.drawPolygon(scene.track_adjacent_vertices[5]);
    }
  }

  // Paint adjacent lane paths
  if (scene.adjacent_path && (laneWidthLeft != 0 || laneWidthRight != 0)) {
    // Set up the units
    double distanceValue = is_metric ? 1.0 : METER_TO_FOOT;
    QString unit_d = is_metric ? " meters" : " feet";

    // Declare the lane width thresholds
    constexpr float minLaneWidth = 2.0f;
    constexpr float maxLaneWidth = 4.0f;

    // Set gradient colors based on laneWidth and blindspot
    auto setGradientColors = [](QLinearGradient &gradient, float laneWidth, bool blindspot) {
      // Make the path red for smaller paths or if there's a car in the blindspot and green for larger paths
      double hue = (laneWidth < minLaneWidth || laneWidth > maxLaneWidth || blindspot)
                         ? 0.0 : 120.0 * (laneWidth - minLaneWidth) / (maxLaneWidth - minLaneWidth);
      double hue_ratio = hue / 360.0;
      gradient.setColorAt(0.0, QColor::fromHslF(hue_ratio, 0.75, 0.50, 0.6));
      gradient.setColorAt(0.5, QColor::fromHslF(hue_ratio, 0.75, 0.50, 0.4));
      gradient.setColorAt(1.0, QColor::fromHslF(hue_ratio, 0.75, 0.50, 0.2));
    };

    // Paint the lanes
    auto paintLane = [&](QPainter &painter, const QPolygonF &lane, float laneWidth, bool blindspot) {
      QLinearGradient gradient(0, height(), 0, 0);
      setGradientColors(gradient, laneWidth, blindspot);

      painter.setFont(InterFont(30, QFont::DemiBold));
      painter.setBrush(gradient);
      painter.setPen(Qt::transparent);
      painter.drawPolygon(lane);
      painter.setPen(Qt::white);

      QRectF boundingRect = lane.boundingRect();
      if (scene.adjacent_path_metrics) {
        painter.drawText(boundingRect.center(),
                         blindspot ? "Vehicle in blind spot" :
                         QString("%1%2").arg(laneWidth * distanceValue, 0, 'f', 2).arg(unit_d));
      }
      painter.setPen(Qt::NoPen);
    };

    paintLane(painter, scene.track_adjacent_vertices[4], laneWidthLeft, blindSpotLeft);
    paintLane(painter, scene.track_adjacent_vertices[5], laneWidthRight, blindSpotRight);
  }

  painter.restore();
}

void AnnotatedCameraWidget::drawDriverState(QPainter &painter, const UIState *s) {
  painter.save();

  // base icon
  int offset = UI_BORDER_SIZE + btn_size / 2;
  offset += alwaysOnLateral || conditionalExperimental || roadNameUI ? 25 : 0;
  int x = rightHandDM ? width() - offset : offset;
  x += onroadAdjustableProfiles ? 250 : 0;
  int y = height() - offset;
  float opacity = dmActive ? 0.65 : 0.2;
  drawIcon(painter, QPoint(x, y), dm_img, blackColor(70), opacity);

  // face
  QPointF face_kpts_draw[std::size(default_face_kpts_3d)];
  float kp;
  for (int i = 0; i < std::size(default_face_kpts_3d); ++i) {
    kp = (scene.face_kpts_draw[i].v[2] - 8) / 120 + 1.0;
    face_kpts_draw[i] = QPointF(scene.face_kpts_draw[i].v[0] * kp + x, scene.face_kpts_draw[i].v[1] * kp + y);
  }

  painter.setPen(QPen(QColor::fromRgbF(1.0, 1.0, 1.0, opacity), 5.2, Qt::SolidLine, Qt::RoundCap));
  painter.drawPolyline(face_kpts_draw, std::size(default_face_kpts_3d));

  // tracking arcs
  const int arc_l = 133;
  const float arc_t_default = 6.7;
  const float arc_t_extend = 12.0;
  QColor arc_color = QColor::fromRgbF(0.545 - 0.445 * s->engaged(),
                                      0.545 + 0.4 * s->engaged(),
                                      0.545 - 0.285 * s->engaged(),
                                      0.4 * (1.0 - dm_fade_state));
  float delta_x = -scene.driver_pose_sins[1] * arc_l / 2;
  float delta_y = -scene.driver_pose_sins[0] * arc_l / 2;
  painter.setPen(QPen(arc_color, arc_t_default+arc_t_extend*fmin(1.0, scene.driver_pose_diff[1] * 5.0), Qt::SolidLine, Qt::RoundCap));
  painter.drawArc(QRectF(std::fmin(x + delta_x, x), y - arc_l / 2, fabs(delta_x), arc_l), (scene.driver_pose_sins[1]>0 ? 90 : -90) * 16, 180 * 16);
  painter.setPen(QPen(arc_color, arc_t_default+arc_t_extend*fmin(1.0, scene.driver_pose_diff[0] * 5.0), Qt::SolidLine, Qt::RoundCap));
  painter.drawArc(QRectF(x - arc_l / 2, std::fmin(y + delta_y, y), arc_l, fabs(delta_y)), (scene.driver_pose_sins[0]>0 ? 0 : 180) * 16, 180 * 16);

  painter.restore();
}

void AnnotatedCameraWidget::drawLead(QPainter &painter, const cereal::RadarState::LeadData::Reader &lead_data, const QPointF &vd) {
  painter.save();

  const float speedBuff = customColors ? 25. : 10.;  // Make the center of the chevron appear sooner if a custom theme is active
  const float leadBuff = customColors ? 100. : 40.;  // Make the center of the chevron appear sooner if a custom theme is active
  const float d_rel = lead_data.getDRel();
  const float v_rel = lead_data.getVRel();

  float fillAlpha = 0;
  if (d_rel < leadBuff) {
    fillAlpha = 255 * (1.0 - (d_rel / leadBuff));
    if (v_rel < 0) {
      fillAlpha += 255 * (-1 * (v_rel / speedBuff));
    }
    fillAlpha = (int)(fmin(fillAlpha, 255));
  }

  float sz = std::clamp((25 * 30) / (d_rel / 3 + 30), 15.0f, 30.0f) * 2.35;
  float x = std::clamp((float)vd.x(), 0.f, width() - sz / 2);
  float y = std::fmin(height() - sz * .6, (float)vd.y());

  float g_xo = sz / 5;
  float g_yo = sz / 10;

  QPointF glow[] = {{x + (sz * 1.35) + g_xo, y + sz + g_yo}, {x, y - g_yo}, {x - (sz * 1.35) - g_xo, y + sz + g_yo}};
  painter.setBrush(QColor(218, 202, 37, 255));  // stock glow (no orange - orange is only on the set-speed box)
  painter.drawPolygon(glow, std::size(glow));

  // chevron
  QPointF chevron[] = {{x + (sz * 1.25), y + sz}, {x, y}, {x - (sz * 1.25), y + sz}};
  if (currentHolidayTheme != 0) {
    painter.setBrush(std::get<3>(holidayThemeConfiguration[currentHolidayTheme]).begin()->second);
  } else if (customColors != 0) {
    painter.setBrush(std::get<3>(themeConfiguration[customColors]).begin()->second);
  } else {
    painter.setBrush(redColor(fillAlpha));
  }
  painter.drawPolygon(chevron, std::size(chevron));

  // Add lead info
  if (leadInfo) {
    // Declare the variables
    float lead_speed = std::max(lead_data.getVLead(), 0.0f);  // Ensure lead speed doesn't go under 0 m/s cause that's dumb

    // Form the text and center it below the chevron
    painter.setPen(Qt::white);
    painter.setFont(InterFont(35, QFont::Bold));

    QString text = QString("%1 %2 | %3 %4")
                           .arg(qRound(d_rel * distanceConversion))
                           .arg(leadDistanceUnit)
                           .arg(qRound(lead_speed * speedConversion))
                           .arg(leadSpeedUnit);

    // Calculate the text starting position
    QFontMetrics metrics(painter.font());
    int middle_x = (chevron[2].x() + chevron[0].x()) / 2;
    int textWidth = metrics.horizontalAdvance(text);
    painter.drawText(middle_x - textWidth / 2, chevron[0].y() + metrics.height() + 5, text);
  }

  painter.restore();
}

void AnnotatedCameraWidget::paintGL() {
}

void AnnotatedCameraWidget::paintEvent(QPaintEvent *event) {
  UIState *s = uiState();
  SubMaster &sm = *(s->sm);
  QPainter painter(this);
  const double start_draw_t = millis_since_boot();
  const cereal::ModelDataV2::Reader &model = sm["modelV2"].getModelV2();

  // draw camera frame
  {
    std::lock_guard lk(frame_lock);

    if (frames.empty()) {
      if (skip_frame_count > 0) {
        skip_frame_count--;
        qDebug() << "skipping frame, not ready";
        return;
      }
    } else {
      // skip drawing up to this many frames if we're
      // missing camera frames. this smooths out the
      // transitions from the narrow and wide cameras
      skip_frame_count = 5;
    }

    // Wide or narrow cam dependent on speed
    bool has_wide_cam = available_streams.count(VISION_STREAM_WIDE_ROAD);
    if (has_wide_cam && cameraView == 0) {
      float v_ego = sm["carState"].getCarState().getVEgo();
      if ((v_ego < 10) || available_streams.size() == 1) {
        wide_cam_requested = true;
      } else if (v_ego > 15) {
        wide_cam_requested = false;
      }
      wide_cam_requested = wide_cam_requested && sm["controlsState"].getControlsState().getExperimentalMode();
      // for replay of old routes, never go to widecam
      wide_cam_requested = wide_cam_requested && s->scene.calibration_wide_valid;
    }
    CameraWidget::setStreamType(cameraView == 3 || showDriverCamera ? VISION_STREAM_DRIVER :
                                cameraView == 2 || wide_cam_requested ? VISION_STREAM_WIDE_ROAD :
                                VISION_STREAM_ROAD);
    }

  s->scene.wide_cam = CameraWidget::getStreamType() == VISION_STREAM_WIDE_ROAD;
  if (s->scene.calibration_valid) {
    auto calib = s->scene.wide_cam ? s->scene.view_from_wide_calib : s->scene.view_from_calib;
    CameraWidget::updateCalibration(calib);
  } else {
    CameraWidget::updateCalibration(DEFAULT_CALIBRATION);
  }
  painter.beginNativePainting();
  CameraWidget::setFrameId(model.getFrameId());
  CameraWidget::paintGL();
  painter.endNativePainting();

  painter.setRenderHint(QPainter::Antialiasing);
  painter.setPen(Qt::NoPen);

  if (s->scene.world_objects_visible && !showDriverCamera) {
    update_model(s, model, sm["uiPlan"].getUiPlan());
    drawLaneLines(painter, s);

    if (s->scene.longitudinal_control && sm.rcv_frame("radarState") > s->scene.started_frame && !scene.hide_lead_marker) {
      auto radar_state = sm["radarState"].getRadarState();
      update_leads(s, radar_state, model.getPosition());
      auto lead_one = radar_state.getLeadOne();
      auto lead_two = radar_state.getLeadTwo();
      if (lead_one.getStatus()) {
        drawLead(painter, lead_one, s->scene.lead_vertices[0]);
      }
      if (lead_two.getStatus() && (std::abs(lead_one.getDRel() - lead_two.getDRel()) > 3.0)) {
        drawLead(painter, lead_two, s->scene.lead_vertices[1]);
      }
    }
  }

  // DMoji
  if (!hideBottomIcons && (sm.rcv_frame("driverStateV2") > s->scene.started_frame)) {
    update_dmonitoring(s, sm["driverStateV2"].getDriverStateV2(), dm_fade_state, rightHandDM);
    drawDriverState(painter, s);
  }

  drawHud(painter);

  double cur_draw_t = millis_since_boot();
  double dt = cur_draw_t - prev_draw_t;
  fps = fps_filter.update(1. / dt * 1000);
  if (fps < 15) {
    LOGW("slow frame rate: %.2f fps", fps);
  }
  prev_draw_t = cur_draw_t;

  // publish debug msg
  MessageBuilder msg;
  auto m = msg.initEvent().initUiDebug();
  m.setDrawTimeMillis(cur_draw_t - start_draw_t);
  pm->send("uiDebug", msg);

  // Update FrogPilot widgets
  updateFrogPilotWidgets(painter);
}

void AnnotatedCameraWidget::showEvent(QShowEvent *event) {
  CameraWidget::showEvent(event);

  ui_update_params(uiState());
  prev_draw_t = millis_since_boot();
}

// Smart Eco fork: rain mode button. One tap on/off; bigger following gap, gentler power, softer speed changes,
// slower curves (see frogpilot_planner.py). Resets every time the comma starts.
RainButton::RainButton(QWidget *parent) : QPushButton(parent) {
  setFixedSize(144, 144);
  QObject::connect(this, &QPushButton::clicked, [this]() {
    UIScene &scene = uiState()->scene;
    scene.rain_mode = !scene.rain_mode;
    params.putBool("RainMode", scene.rain_mode);
    update();
  });
  // repaint if rain mode was switched from Settings instead of the button
  QObject::connect(uiState(), &UIState::uiUpdate, this, [this](const UIState &s) {
    if (s.scene.rain_mode != shown_on) {
      shown_on = s.scene.rain_mode;
      update();
    }
  });
}

void RainButton::paintEvent(QPaintEvent *event) {
  QPainter p(this);
  p.setRenderHint(QPainter::Antialiasing);
  const bool on = uiState()->scene.rain_mode;
  const QPointF c(width() / 2.0, height() / 2.0);
  const qreal R = width() / 2.0;
  p.setPen(Qt::NoPen);
  p.setBrush(on ? QColor(ELECTRIC_BLUE.red(), ELECTRIC_BLUE.green(), ELECTRIC_BLUE.blue(), 235) : QColor(0, 0, 0, 166));
  p.drawEllipse(c, R, R);
  // three raindrops
  p.setBrush(QColor(255, 255, 255, on ? 255 : 220));
  const struct { qreal dx, dy, s; } drops[] = {{-0.30, -0.10, 0.36}, {0.25, -0.28, 0.30}, {0.14, 0.34, 0.28}};
  for (const auto &d : drops) {
    const qreal x = c.x() + d.dx * R, y = c.y() + d.dy * R, s = d.s * R;
    QPainterPath drop;
    drop.moveTo(x, y - s);
    drop.cubicTo(x + s * 0.15, y - s * 0.55, x + s * 0.62, y - s * 0.05, x + s * 0.62, y + s * 0.30);
    drop.cubicTo(x + s * 0.62, y + s * 0.70, x + s * 0.30, y + s * 0.92, x, y + s * 0.92);
    drop.cubicTo(x - s * 0.30, y + s * 0.92, x - s * 0.62, y + s * 0.70, x - s * 0.62, y + s * 0.30);
    drop.cubicTo(x - s * 0.62, y - s * 0.05, x - s * 0.15, y - s * 0.55, x, y - s);
    p.drawPath(drop);
  }
}

// Smart Eco fork: lane position arrows. Saved in LaneOffset (inches, + = left); controlsd applies it.
static const int LANE_OFFSET_MAX_IN = 10;

LaneOffsetButtons::LaneOffsetButtons(QWidget *parent) : QWidget(parent) {
  setFixedSize(460, 144);
  setVisible(false);
  offset_in = std::clamp(QString::fromStdString(params.get("LaneOffset")).toInt(), -LANE_OFFSET_MAX_IN, LANE_OFFSET_MAX_IN);
  QObject::connect(uiState(), &UIState::uiUpdate, this, [this](const UIState &s) {
    if (isVisible() != s.scene.lane_offset_btns) {
      if (s.scene.lane_offset_btns) {
        offset_in = std::clamp(QString::fromStdString(params.get("LaneOffset")).toInt(), -LANE_OFFSET_MAX_IN, LANE_OFFSET_MAX_IN);
      }
      setVisible(s.scene.lane_offset_btns);
    }
  });
}

void LaneOffsetButtons::mousePressEvent(QMouseEvent *event) {
  const int side = event->pos().x() < width() / 2 ? -1 : 1;
  const int next = std::clamp(offset_in - side, -LANE_OFFSET_MAX_IN, LANE_OFFSET_MAX_IN);  // left arrow = +1 (left)
  pressed_side = side;
  if (next != offset_in) {
    offset_in = next;
    params.putNonBlocking("LaneOffset", std::to_string(offset_in));
  }
  update();
  QTimer::singleShot(150, this, [this]() { pressed_side = 0; update(); });
}

void LaneOffsetButtons::paintEvent(QPaintEvent *event) {
  QPainter p(this);
  p.setRenderHint(QPainter::Antialiasing);
  const qreal h = height(), w = width(), r = h / 2.0;
  p.setPen(Qt::NoPen);
  p.setBrush(QColor(0, 0, 0, 166));
  p.drawRoundedRect(QRectF(0, 0, w, h), r, r);

  // arrows: dimmed when that side is maxed out
  auto arrow = [&](int side) {
    const bool maxed = side < 0 ? offset_in >= LANE_OFFSET_MAX_IN : offset_in <= -LANE_OFFSET_MAX_IN;
    const qreal cx = side < 0 ? 62 : w - 62, cy = h / 2.0, s = 28;
    if (pressed_side == side) {
      p.setBrush(QColor(255, 255, 255, 60));
      p.drawEllipse(QPointF(cx, cy), 52, 52);
    }
    QPainterPath tri;
    tri.moveTo(cx + side * s, cy);
    tri.lineTo(cx - side * s * 0.7, cy - s);
    tri.lineTo(cx - side * s * 0.7, cy + s);
    tri.closeSubpath();
    p.setBrush(QColor(255, 255, 255, maxed ? 70 : 235));
    p.drawPath(tri);
  };
  arrow(-1);
  arrow(1);

  const QString label = offset_in == 0 ? tr("Centered") : QString("%1 in %2").arg(std::abs(offset_in)).arg(offset_in > 0 ? "L" : "R");
  p.setFont(InterFont(offset_in == 0 ? 42 : 54, QFont::Bold));
  p.setPen(QColor(255, 255, 255, 240));
  p.drawText(QRectF(104, 0, w - 208, h), Qt::AlignCenter, label);
}

// FrogPilot widgets
void AnnotatedCameraWidget::initializeFrogPilotWidgets() {
  bottom_layout = new QHBoxLayout();

  personality_btn = new PersonalityButton(this);
  bottom_layout->addWidget(personality_btn);

  QSpacerItem *spacer = new QSpacerItem(0, 0, QSizePolicy::Expanding, QSizePolicy::Minimum);
  bottom_layout->addItem(spacer);

  compass_img = new Compass(this);
  bottom_layout->addWidget(compass_img);

  map_settings_btn_bottom = new MapSettingsButton(this);
  bottom_layout->addWidget(map_settings_btn_bottom);

  // Smart Eco fork: lane position arrows, just left of the rain button (shown from Settings)
  lane_offset_btns = new LaneOffsetButtons(this);
  bottom_layout->addWidget(lane_offset_btns);
  bottom_layout->addSpacing(UI_BORDER_SIZE);

  // Smart Eco fork: no rain mode button on screen (nothing to tap while driving). Auto Rain Mode turns it on from the
  // wipers, and the RAIN \u00B7 AUTO tag under the speed shows only while it's on.
  rain_btn = nullptr;

  main_layout->addLayout(bottom_layout);

  // Custom themes configuration
  themeConfiguration = {
    {1, {"frog_theme", 4, QColor(255, 255, 16, 155), {{0.1, QBrush(QColor(0, 0, 0, 255))}, 
							                                            {0.27, QBrush(QColor(145, 255, 0, 255))}, 
							                                            {0.4, QBrush(QColor(255, 255, 16, 255))}, 
							                                            {0.6, QBrush(QColor(145, 255, 0, 255))}, 
							                                            {1.0, QBrush(QColor(0, 0, 0, 255))}}}},
{2, {"tesla_theme", 4, QColor(0, 255, 208, 155), {{0.0, QBrush(QColor(101, 0, 110, 255))}, 
							                                            {0.1, QBrush(QColor(255, 0, 0, 255))},
												                                  {0.2, QBrush(QColor(255, 242, 0, 255))}, 
							                                            {0.3, QBrush(QColor(0, 255, 208, 255))},
												                                  {0.4, QBrush(QColor(0, 178, 255, 255))}, 
							                                            {0.5, QBrush(QColor(89, 0, 255, 255))}, 
							                                            {1.0, QBrush(QColor(255, 0, 0, 255))}}}},
{3, {"stalin_theme", 4, QColor(90, 0, 169, 155), {{0.1, QBrush(QColor(0, 0, 0, 255))}, 
							                                            {0.27, QBrush(QColor(255, 89, 0, 255))}, 
							                                            {0.4, QBrush(QColor(255, 255, 16, 255))}, 
							                                            {0.6, QBrush(QColor(155, 0, 0, 255))}, 
							                                            {1.0, QBrush(QColor(0, 0, 0, 255))}}}},
{4, {"icenana_theme", 4, QColor(0, 247, 255, 155), {{0.1, QBrush(QColor(0, 247, 255, 255))}, 
							                                            {0.27, QBrush(QColor(234, 255, 0, 255))}, 
							                                            {0.4, QBrush(QColor(0, 247, 255, 255))}, 
							                                            {0.6, QBrush(QColor(234, 255, 0, 255))}, 
							                                            {1.0, QBrush(QColor(0, 247, 255, 255))}}}},
{5, {"joker_theme", 4, QColor(174, 255, 0, 155), {{0.1, QBrush(QColor(0, 0, 0, 255))}, 
							                                            {0.27, QBrush(QColor(82, 0, 133, 255))}, 
							                                            {0.4, QBrush(QColor(174, 255, 0, 255))}, 
							                                            {0.6, QBrush(QColor(82, 0, 133, 255))}, 
							                                            {1.0, QBrush(QColor(0, 0, 0, 255))}}}},
{6, {"night_theme", 4, QColor(0, 255, 212, 155), {{0.1, QBrush(QColor(0, 0, 0, 255))}, 
							                                            {0.27, QBrush(QColor(18, 0, 133, 255))}, 
							                                            {0.4, QBrush(QColor(0, 255, 212, 255))}, 
							                                            {0.6, QBrush(QColor(18, 0, 133, 255))}, 
							                                            {1.0, QBrush(QColor(0, 0, 0, 255))}}}},
{7, {"love_theme", 4, QColor(255, 0, 0, 155), {{0.1, QBrush(QColor(0, 0, 0, 255))}, 
							                                            {0.27, QBrush(QColor(255, 0, 195, 255))}, 
							                                            {0.4, QBrush(QColor(255, 0, 0, 255))}, 
							                                            {0.6, QBrush(QColor(255, 0, 195, 255))}, 
							                                            {1.0, QBrush(QColor(0, 0, 0, 255))}}}},
{8, {"duck_theme", 4, QColor(255, 255, 255, 155), {{0.1, QBrush(QColor(0, 0, 0, 255))}, 
							                                            {0.27, QBrush(QColor(255, 189, 34, 255))}, 
							                                            {0.4, QBrush(QColor(255, 255, 255, 255))}, 
							                                            {0.6, QBrush(QColor(64, 255, 0, 255))}, 
							                                            {1.0, QBrush(QColor(0, 0, 0, 255))}}}},
{9, {"heat_theme", 4, QColor(255, 255, 16, 155), {{0.1, QBrush(QColor(0, 0, 0, 255))}, 
							                                            {0.27, QBrush(QColor(255, 89, 0, 255))}, 
							                                            {0.4, QBrush(QColor(255, 255, 16, 255))}, 
							                                            {0.6, QBrush(QColor(155, 0, 0, 255))}, 
							                                            {1.0, QBrush(QColor(0, 0, 0, 255))}}}},
{10, {"blackhole_theme", 4, QColor(48, 0, 90, 155), {{0.0, QBrush(QColor(48, 0, 90, 255))}, 
							                                            {0.1, QBrush(QColor(170, 0, 255, 255))},
												                                  {0.2, QBrush(QColor(2, 0, 96, 255))}, 
							                                            {0.3, QBrush(QColor(0, 0, 0, 255))},
												                                  {0.4, QBrush(QColor(2, 0, 96, 255))}, 
							                                            {0.5, QBrush(QColor(170, 0, 255, 255))}, 
							                                            {1.0, QBrush(QColor(48, 0, 90, 255))}}}},
{11, {"desert_theme", 4, QColor(48, 0, 90, 255), {{0.0, QBrush(QColor(0, 0, 0, 255))}, 
							                                            {0.1, QBrush(QColor(132, 0, 0, 255))},
												                                  {0.2, QBrush(QColor(255, 179, 0, 255))}, 
							                                            {0.3, QBrush(QColor(255, 255, 255, 255))},
												                                  {0.4, QBrush(QColor(255, 179, 0, 255))}, 
							                                            {0.5, QBrush(QColor(132, 0, 0, 255))}, 
							                                            {1.0, QBrush(QColor(0, 0, 0, 255))}}}},
{12, {"bigcat_theme", 4, QColor(255, 132, 0, 255), {{0.0, QBrush(QColor(0, 0, 0, 255))}, 
							                                            {0.1, QBrush(QColor(255, 132, 0, 255))},
												                                  {0.2, QBrush(QColor(255, 77, 0, 255))}, 
							                                            {0.3, QBrush(QColor(0, 0, 0, 255))},
												                                  {0.4, QBrush(QColor(255, 179, 0, 255))}, 
							                                            {0.5, QBrush(QColor(0, 0, 0, 255))}, 
							                                            {1.0, QBrush(QColor(255, 132, 0, 255))}}}},
{13, {"donut_theme", 4, QColor(255, 170, 229, 155), {{0.0, QBrush(QColor(255, 219, 147, 255))}, 
							                                            {0.15, QBrush(QColor(179, 141, 64, 255))},
												                                  {0.20, QBrush(QColor(71, 46, 0, 255))}, 
							                                            {0.25, QBrush(QColor(255, 0, 230, 255))},
												                                  {0.35, QBrush(QColor(255, 170, 229, 255))}, 
							                                            {0.40, QBrush(QColor(255, 0, 157, 255))},
                                                          {0.45, QBrush(QColor(0, 0, 0, 255))},
							                                            {1.0, QBrush(QColor(0, 0, 0, 255))}}}},
{14, {"sunburst_theme", 4, QColor(255, 247, 0, 155), {{0.0, QBrush(QColor(100, 0, 177, 255))}, 
							                                            {0.1, QBrush(QColor(255, 247, 0, 255))},
												                                  {0.2, QBrush(QColor(59, 0, 105, 255))}, 
							                                            {0.3, QBrush(QColor(132, 0, 255, 255))},
												                                  {0.4, QBrush(QColor(55, 0, 106, 255))}, 
							                                            {0.5, QBrush(QColor(255, 247, 0, 255))},
 												                                  {0.7, QBrush(QColor(54, 0, 95, 255))},
							                                            {1.0, QBrush(QColor(0, 0, 0, 255))}}}},

                                                         
                                                                                                                                                                                                                                                                                        
  };

  // Holiday themes configuration
  holidayThemeConfiguration = {
    {1, {"april_fools", 4, QColor(23, 134, 68, 242), {{0.0, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.9))},
                                                      {0.5, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.5))},
                                                      {1.0, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.1))}}}},
    {2, {"christmas", 4, QColor(0, 72, 255, 255), {{0.0, QBrush(QColor::fromHslF(223 / 360., 1.0, 0.5, 0.9))},
                                                   {0.5, QBrush(QColor::fromHslF(223 / 360., 1.0, 0.5, 0.5))},
                                                   {1.0, QBrush(QColor::fromHslF(223 / 360., 1.0, 0.5, 0.1))}}}},
    {3, {"cinco_de_mayo", 6, QColor(255, 0, 0, 255), {{0.0, QBrush(QColor::fromHslF(0 / 360., 1.0, 0.5, 0.9))},
                                                      {0.5, QBrush(QColor::fromHslF(0 / 360., 1.0, 0.5, 0.5))},
                                                      {1.0, QBrush(QColor::fromHslF(0 / 360., 1.0, 0.5, 0.1))}}}},
    {4, {"easter", 4, QColor(200, 150, 200, 255), {{0.0, QBrush(QColor::fromHslF(300 / 360., 0.31, 0.69, 0.9))},
                                                   {0.5, QBrush(QColor::fromHslF(300 / 360., 0.31, 0.69, 0.5))},
                                                   {1.0, QBrush(QColor::fromHslF(300 / 360., 0.31, 0.69, 0.1))}}}},
    {5, {"fourth_of_july", 4, QColor(0, 72, 255, 255), {{0.0, QBrush(QColor::fromHslF(223 / 360., 1.0, 0.5, 0.9))},
                                                        {0.5, QBrush(QColor::fromHslF(223 / 360., 1.0, 0.5, 0.5))},
                                                        {1.0, QBrush(QColor::fromHslF(223 / 360., 1.0, 0.5, 0.1))}}}},
    {6, {"halloween", 6, QColor(255, 0, 0, 255), {{0.0, QBrush(QColor::fromHslF(0 / 360., 1.0, 0.5, 0.9))},
                                                  {0.5, QBrush(QColor::fromHslF(0 / 360., 1.0, 0.5, 0.5))},
                                                  {1.0, QBrush(QColor::fromHslF(0 / 360., 1.0, 0.5, 0.1))}}}},
    {7, {"new_years_day", 4, QColor(23, 134, 68, 242), {{0.0, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.9))},
                                                        {0.5, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.5))},
                                                        {1.0, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.1))}}}},
    {8, {"st_patricks_day", 4, QColor(0, 128, 0, 255), {{0.0, QBrush(QColor::fromHslF(120 / 360., 1.0, 0.25, 0.9))},
                                                        {0.5, QBrush(QColor::fromHslF(120 / 360., 1.0, 0.25, 0.5))},
                                                        {1.0, QBrush(QColor::fromHslF(120 / 360., 1.0, 0.25, 0.1))}}}},
    {9, {"thanksgiving", 6, QColor(255, 0, 0, 255), {{0.0, QBrush(QColor::fromHslF(0 / 360., 1.0, 0.5, 0.9))},
                                                     {0.5, QBrush(QColor::fromHslF(0 / 360., 1.0, 0.5, 0.5))},
                                                     {1.0, QBrush(QColor::fromHslF(0 / 360., 1.0, 0.5, 0.1))}}}},
    {10, {"valentines_day", 4, QColor(23, 134, 68, 242), {{0.0, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.9))},
                                                          {0.5, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.5))},
                                                          {1.0, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.1))}}}},
    {11, {"world_frog_day", 4, QColor(23, 134, 68, 242), {{0.0, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.9))},
                                                          {0.5, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.5))},
                                                          {1.0, QBrush(QColor::fromHslF(144 / 360., 0.71, 0.31, 0.1))}}}},
  };

  // Initialize the timer for the turn signal animation
  animationTimer = new QTimer(this);
  connect(animationTimer, &QTimer::timeout, this, [this] {
    animationFrameIndex = (animationFrameIndex + 1) % totalFrames;
  });

  // Initialize the timer for the screen recorder
  QTimer *record_timer = new QTimer(this);
  connect(record_timer, &QTimer::timeout, this, [this]() {
    if (recorder_btn) {
      recorder_btn->update_screen();
    }
  });
  record_timer->start(1000 / UI_FREQ);
}

void AnnotatedCameraWidget::updateFrogPilotWidgets(QPainter &p) {
  alwaysOnLateral = scene.always_on_lateral && !scene.hide_aol_status_bar;
  alwaysOnLateralActive = scene.always_on_lateral_active;

  blindSpotLeft = scene.blind_spot_left;
  blindSpotRight = scene.blind_spot_right;

  cameraView = scene.camera_view;

  compass = scene.compass;

  conditionalExperimental = scene.conditional_experimental && !scene.hide_cem_status_bar;
  conditionalSpeed = scene.conditional_speed;
  conditionalSpeedLead = scene.conditional_speed_lead;
  conditionalStatus = scene.conditional_status;

  bool disableSmoothing = vtscControllingCurve ? scene.disable_smoothing_vtsc : scene.disable_smoothing_mtsc;
  cruiseAdjustment = disableSmoothing ? fmax(setSpeed - scene.adjusted_cruise, 0) : fmax(0.25 * (setSpeed - scene.adjusted_cruise) + 0.75 * cruiseAdjustment - 1, 0);
  vtscControllingCurve = scene.vtsc_controlling_curve;

  customColors = scene.custom_colors;

  experimentalMode = scene.experimental_mode;

  laneWidthLeft = scene.lane_width_left;
  laneWidthRight = scene.lane_width_right;

  leadInfo = scene.lead_info;
  obstacleDistance = scene.obstacle_distance;
  obstacleDistanceStock = scene.obstacle_distance_stock;

  mapOpen = scene.map_open;
  fullMapOpen = mapOpen && scene.full_map;

  onroadAdjustableProfiles = scene.personalities_via_screen;

  pedalsOnUI = scene.pedals_on_ui;

  rightHandDrive = scene.right_hand_drive;

  roadNameUI = scene.road_name_ui;

  showDriverCamera = scene.show_driver_camera;

  speedLimitController = scene.speed_limit_controller;
  showSLCOffset = speedLimitController && scene.show_slc_offset;
  slcOverridden = speedLimitController && scene.speed_limit_overridden;
  slcSpeedLimit = scene.speed_limit;
  slcSpeedLimitOffset = scene.speed_limit_offset * (is_metric ? MS_TO_KPH : MS_TO_MPH);
  useViennaSLCSign = scene.use_vienna_slc_sign;

  turnSignalLeft = scene.turn_signal_left;
  turnSignalRight = scene.turn_signal_right;

  if (!(showDriverCamera || fullMapOpen)) {
    if (leadInfo) {
      drawLeadInfo(p);
    }

    if (alwaysOnLateral || conditionalExperimental || roadNameUI || !scene.bottom_note.isEmpty()) {
      drawStatusBar(p);
    }

    if (scene.smart_eco_score_ui && scene.eco_alive && scene.eco_score >= 0) {
      drawEcoScore(p);
    }
    const bool slowing = scene.eco_regen_coach && scene.eco_alive && scene.eco_coach_frame > 0 &&
                         uiState()->sm->frame - scene.eco_coach_frame < 2 * UI_FREQ;
    if (!slowing) drawOutsideTemp(p);   // while slowing it's drawn on the strip, under the brakes' red
    if (slowing || batteryShown()) {
      drawRegenCoach(p, slowing);
    }
    if (scene.parking_brake) {
      drawParkingBrake(p);
    }
    // Seatbelt Watch takes the top spot (drawn below); the turn signal and high beam banners wait until it's gone
    if (scene.seatbelt_seats.isEmpty()) {
      if (scene.passing_alongside) {
        drawPassingAlert(p);
      } else if (scene.turn_signal_still_on) {
        drawTurnSignalReminder(p);
      }
      if (scene.high_beam_reminder != 0 && !scene.passing_alongside) {
        drawHighBeamReminder(p);
      }
    }
    if (scene.lane_hold_state != 0) {
      drawLaneHold(p);
    }

    if (customSignals && (turnSignalLeft || turnSignalRight)) {
      if (!animationTimer->isActive()) {
        animationTimer->start(totalFrames * 11);  // 440 milliseconds per loop; syncs up perfectly with my 2019 Lexus ES 350 turn signal clicks
      }
      drawTurnSignals(p);
    } else if (animationTimer->isActive()) {
      animationTimer->stop();
    }

    if (scene.speed_limit_changed) {
      drawSLCConfirmation(p);
    }
  }
  if (!scene.seatbelt_seats.isEmpty() && !fullMapOpen) {
    drawSeatbeltWatch(p);   // Smart Eco fork: also over the driver camera, so they see themselves with it
  }

  bool enableCompass = compass && !hideBottomIcons;
  compass_img->setVisible(enableCompass);
  if (enableCompass) {
    compass_img->updateState(scene.bearing_deg);
    bottom_layout->setAlignment(compass_img, (rightHandDM ? Qt::AlignLeft : Qt::AlignRight));
  }

  bool enablePedalIcons = pedalsOnUI && !(fullMapOpen || showDriverCamera);
  pedal_icons->setVisible(enablePedalIcons);
  if (enablePedalIcons) {
    pedal_icons->updateState();
  }

  bool enablePersonalityButton = onroadAdjustableProfiles && !hideBottomIcons;
  personality_btn->setVisible(enablePersonalityButton);
  if (enablePersonalityButton) {
    if (paramsMemory.getBool("PersonalityChangedViaWheel")) {
      personality_btn->checkUpdate();
    }
    bottom_layout->setAlignment(personality_btn, (rightHandDM ? Qt::AlignRight : Qt::AlignLeft));
  }

  map_settings_btn_bottom->setEnabled(map_settings_btn->isEnabled());
  if (map_settings_btn_bottom->isEnabled()) {
    map_settings_btn_bottom->setVisible(!hideBottomIcons && !compass && !scene.hide_map_icon);
    bottom_layout->setAlignment(map_settings_btn_bottom, rightHandDM ? Qt::AlignLeft : Qt::AlignRight);
  }

  recorder_btn->setVisible(scene.screen_recorder && !(mapOpen || showDriverCamera));

  // Update the turn signal animation images upon toggle change
  if (customSignals != scene.custom_signals || currentHolidayTheme != scene.current_holiday_theme) {
    currentHolidayTheme = scene.current_holiday_theme;
    customSignals = scene.custom_signals;

    if (currentHolidayTheme != 0) {
      auto themeConfigIt = holidayThemeConfiguration.find(currentHolidayTheme);
      QString themeConfigKey = themeConfigIt != holidayThemeConfiguration.end() ? std::get<0>(themeConfigIt->second) : "";
      themePath = QString("../frogpilot/assets/holiday_themes/%1/images").arg(themeConfigKey);
      availableImages = std::get<1>(themeConfigIt->second);
    } else {
      auto themeConfigIt = themeConfiguration.find(customSignals);
      QString themeConfigKey = themeConfigIt != themeConfiguration.end() ? std::get<0>(themeConfigIt->second) : "";
      themePath = QString("../frogpilot/assets/custom_themes/%1/images").arg(themeConfigKey);
      availableImages = std::get<1>(themeConfigIt->second);
    }

    for (int i = 1; i <= totalFrames; ++i) {
      int imageIndex = ((i - 1) % availableImages) + 1;
      QString imagePath = themePath + QString("/turn_signal_%1.png").arg(imageIndex);
      imagePaths.push_back(imagePath);
    }

    signalImgVector.clear();
    signalImgVector.reserve(2 * imagePaths.size());  // Reserve space for both regular and flipped images
    for (const QString &imagePath : imagePaths) {
      QPixmap pixmap(imagePath);
      signalImgVector.push_back(pixmap);  // Regular image
      signalImgVector.push_back(pixmap.transformed(QTransform().scale(-1, 1)));  // Flipped image
    }

    signalImgVector.push_back(QPixmap(themePath + "/turn_signal_1_red.png"));  // Regular blindspot image
    signalImgVector.push_back(QPixmap(themePath + "/turn_signal_1_red.png").transformed(QTransform().scale(-1, 1)));  // Flipped blindspot image
  }
}

Compass::Compass(QWidget *parent) : QWidget(parent) {
  setFixedSize(btn_size * 1.5, btn_size * 1.5);

  compassSize = btn_size;
  circleOffset = compassSize / 2;
  degreeLabelOffset = circleOffset + 25;
  innerCompass = compassSize / 2;

  x = (btn_size * 1.5) / 2 + 20;
  y = (btn_size * 1.5) / 2;

  compassInnerImg = loadPixmap("../frogpilot/assets/other_images/compass_inner.png", QSize(compassSize / 1.75, compassSize / 1.75));

  staticElements = QPixmap(size());
  staticElements.fill(Qt::transparent);
  QPainter p(&staticElements);

  p.setRenderHints(QPainter::Antialiasing | QPainter::TextAntialiasing);

  // Configure the circles
  QPen whitePen(Qt::white, 2);
  p.setPen(whitePen);

  // Draw the circle background and white inner circle
  p.setOpacity(1.0);
  p.setBrush(QColor(0, 0, 0, 100));
  p.drawEllipse(x - circleOffset, y - circleOffset, circleOffset * 2, circleOffset * 2);

  // Draw the white circles
  p.setBrush(Qt::NoBrush);
  p.drawEllipse(x - (innerCompass + 5), y - (innerCompass + 5), (innerCompass + 5) * 2, (innerCompass + 5) * 2);
  p.drawEllipse(x - degreeLabelOffset, y - degreeLabelOffset, degreeLabelOffset * 2, degreeLabelOffset * 2);

  // Draw the black background for the bearing degrees
  QPainterPath outerCircle, innerCircle;
  outerCircle.addEllipse(x - degreeLabelOffset, y - degreeLabelOffset, degreeLabelOffset * 2, degreeLabelOffset * 2);
  innerCircle.addEllipse(x - circleOffset, y - circleOffset, compassSize, compassSize);
  p.fillPath(outerCircle.subtracted(innerCircle), Qt::black);

  // Draw the static degree lines
  for (int i = 0; i < 360; i += 15) {
    bool isCardinalDirection = i % 90 == 0;
    int lineLength = isCardinalDirection ? 15 : 10;
    p.setPen(QPen(Qt::white, isCardinalDirection ? 3 : 1));
    p.save();
    p.translate(x, y);
    p.rotate(i);
    p.drawLine(0, -(compassSize / 2 - lineLength), 0, -(compassSize / 2));
    p.restore();
  }
}

void Compass::updateState(int bearing_deg) {
  if (bearingDeg != bearing_deg) {
    update();
    bearingDeg = bearing_deg;
  }
}

void Compass::paintEvent(QPaintEvent *event) {
  QPainter p(this);
  p.setRenderHints(QPainter::Antialiasing | QPainter::TextAntialiasing);

  // Normalize bearingDeg to be in the range [0, 360)
  bearingDeg = fmod(bearingDeg, 360);
  if (bearingDeg < 0) {
    bearingDeg += 360;
  }

  // Draw static elements
  p.drawPixmap(0, 0, staticElements);

  // Rotate and draw the compassInnerImg image
  p.translate(x, y);
  p.rotate(bearingDeg);
  p.drawPixmap(-compassInnerImg.width() / 2, -compassInnerImg.height() / 2, compassInnerImg);
  p.rotate(-bearingDeg);
  p.translate(-x, -y);

  // Draw the bearing degree numbers
  QFont font = InterFont(10, QFont::Normal);
  for (int i = 0; i < 360; i += 15) {
    bool isBold = abs(i - bearingDeg) <= 7;
    font.setWeight(isBold ? QFont::Bold : QFont::Normal);
    p.setFont(font);
    p.setPen(QPen(Qt::white, i % 90 == 0 ? 2 : 1));

    p.save();
    p.translate(x, y);
    p.rotate(i);
    p.drawLine(0, -(compassSize / 2 - (i % 90 == 0 ? 12 : 8)), 0, -(compassSize / 2));
    p.translate(0, -(compassSize / 2 + 12));
    p.rotate(-i);
    p.drawText(QRect(-20, -10, 40, 20), Qt::AlignCenter, QString::number(i));
    p.restore();
  }

  // Draw cardinal directions
  p.setFont(InterFont(20, QFont::Bold));
  std::map<QString, std::tuple<QPair<float, float>, int, QColor>> directionInfo = {
    {"N", {{292.5, 67.5}, Qt::AlignTop | Qt::AlignHCenter, Qt::white}},
    {"E", {{22.5, 157.5}, Qt::AlignRight | Qt::AlignVCenter, Qt::white}},
    {"S", {{112.5, 247.5}, Qt::AlignBottom | Qt::AlignHCenter, Qt::white}},
    {"W", {{202.5, 337.5}, Qt::AlignLeft | Qt::AlignVCenter, Qt::white}}
  };
  int directionOffset = 20;

  for (auto &item : directionInfo) {
    QString direction = item.first;
    auto &[range, alignmentFlag, color] = item.second;
    auto &[minRange, maxRange] = range;

    QRect textRect(x - innerCompass + directionOffset, y - innerCompass + directionOffset, innerCompass * 2 - 2 * directionOffset, innerCompass * 2 - 2 * directionOffset);

    bool isInRange = false;
    if (minRange > maxRange) {
      isInRange = bearingDeg >= minRange || bearingDeg <= maxRange;
    } else {
      isInRange = bearingDeg >= minRange && bearingDeg <= maxRange;
    }

    p.setOpacity(isInRange ? 1.0 : 0.2);
    p.setPen(QPen(color));
    p.drawText(textRect, alignmentFlag, direction);
  }
}

// Smart Eco fork: eco bar - a slim see-through strip along the bottom, right of the driver-monitoring face.
// Basic: just the 0-10 score. Detailed: score, motor output (kW) and efficiency (mi/kWh).
// The score's color fades smoothly red -> amber -> yellow -> yellow-green -> green (same day and night),
// and every number is a ~10 s average refreshed once a second (see ui.cc). Stopped: score reads 0.0 in gray.
static QColor ecoScoreColor(float score) {
  struct Stop { float at; int r, g, b; };
  static const Stop stops[] = {
    {0.0f, 0xD6, 0x50, 0x50},   // red
    {3.5f, 0xE0, 0x96, 0x3C},   // amber
    {5.5f, 0xE2, 0xC4, 0x3C},   // yellow
    {7.5f, 0xAA, 0xCD, 0x46},   // yellow-green
    {9.0f, 0x4C, 0xC3, 0x6A},   // green
    {10.0f, 0x4C, 0xC3, 0x6A},
  };
  score = std::clamp(score, 0.0f, 10.0f);
  for (int i = 0; i < (int)std::size(stops) - 1; i++) {
    const Stop &a = stops[i], &b = stops[i + 1];
    if (score <= b.at) {
      const float t = (score - a.at) / (b.at - a.at);
      return QColor(a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t);
    }
  }
  return QColor(0x4C, 0xC3, 0x6A);
}

void AnnotatedCameraWidget::drawEcoScore(QPainter &p) {
  const UIScene &s = uiState()->scene;
  p.save();

  // Smart Eco fork: each number in the eco bar has its own on/off setting; the bar sizes to what's on.
  const bool showScore = s.eco_show_score, showMotor = s.eco_show_motor, showEff = s.eco_show_eff;
  const int nWide = (showMotor ? 1 : 0) + (showEff ? 1 : 0);
  if (!showScore && nWide == 0) {
    p.restore();
    return;
  }
  const int scoreW = nWide == 0 ? 420 : 340, wideW = 620;
  const int h = 104;
  const int w = (showScore ? scoreW : 0) + nWide * wideW;
  const bool statusBar = alwaysOnLateral || conditionalExperimental || roadNameUI || batteryShown();
  int x = UI_BORDER_SIZE + btn_size + 40 + (onroadAdjustableProfiles ? 250 : 0) + (statusBar ? 25 : 0);
  if (rightHandDM) x = width() - x - w;
  const int y = height() - h - (statusBar ? 60 : 25);

  // no background at all: just the numbers floating over the road (Stephen's request); the dark outline below keeps them readable

  const QColor dim(0xD8, 0xDE, 0xE4);
  const bool stopped = s.eco_stopped;
  const float score = stopped ? 0.0f : std::max(s.eco_score_shown, 0.0f);
  const QColor scoreColor = stopped ? QColor(0xB0, 0xB8, 0xC0) : ecoScoreColor(score);

  // unit (optional): drawn in white right after the colored number, e.g. "5.1" colored + " mi/kWh" white
  auto drawPair = [&](const QRect &r, const QString &label, const QString &value, const QColor &valueColor, const QString &unit = QString()) {
    p.setFont(InterFont(42, QFont::DemiBold));
    const int lw = QFontMetrics(p.font()).horizontalAdvance(label);
    p.setFont(InterFont(62, QFont::Bold));
    const int vw = QFontMetrics(p.font()).horizontalAdvance(value);
    const int uw = unit.isEmpty() ? 0 : QFontMetrics(InterFont(42, QFont::DemiBold)).horizontalAdvance(unit);
    const int gap = 22;
    int cx = r.x() + (r.width() - (lw + gap + vw + uw)) / 2;
    // dark outline all the way around the text so it reads over any background, bright or dark
    p.setPen(QColor(0, 0, 0, 200));
    for (int dx = -2; dx <= 2; dx += 2) {
      for (int dy = -2; dy <= 2; dy += 2) {
        if (dx == 0 && dy == 0) continue;
        p.setFont(InterFont(42, QFont::DemiBold));
        p.drawText(QRect(cx + dx, r.y() + dy, lw, r.height()), Qt::AlignVCenter | Qt::AlignLeft, label);
        p.setFont(InterFont(62, QFont::Bold));
        p.drawText(QRect(cx + lw + gap + dx, r.y() + dy, vw, r.height()), Qt::AlignVCenter | Qt::AlignLeft, value);
        if (uw) {
          p.setFont(InterFont(42, QFont::DemiBold));
          p.drawText(QRect(cx + lw + gap + vw + dx, r.y() + dy, uw, r.height()), Qt::AlignVCenter | Qt::AlignLeft, unit);
        }
      }
    }
    p.setPen(dim);
    p.setFont(InterFont(42, QFont::DemiBold));
    p.drawText(QRect(cx, r.y(), lw, r.height()), Qt::AlignVCenter | Qt::AlignLeft, label);
    p.setPen(valueColor);
    p.setFont(InterFont(62, QFont::Bold));
    p.drawText(QRect(cx + lw + gap, r.y(), vw, r.height()), Qt::AlignVCenter | Qt::AlignLeft, value);
    if (uw) {
      p.setPen(Qt::white);
      p.setFont(InterFont(42, QFont::DemiBold));
      p.drawText(QRect(cx + lw + gap + vw, r.y(), uw, r.height()), Qt::AlignVCenter | Qt::AlignLeft, unit);
    }
  };

  const QString scoreText = QString::number(score, 'f', 1);
  int cx0 = x;
  auto divider = [&]() {
    if (cx0 > x) {
      p.setPen(QPen(QColor(255, 255, 255, 110), 3));
      p.drawLine(cx0, y + 20, cx0, y + h - 20);
    }
  };
  if (showScore) {
    drawPair(QRect(cx0, y, scoreW, h), "ECO", scoreText, scoreColor);
    cx0 += scoreW;
  }
  if (showMotor) {
    divider();
    // Smart Eco fork: power only - regen is shown by the green regen number, so this never goes negative
    drawPair(QRect(cx0, y, wideW, h), "Motor output", QString("%1 kW").arg(std::max(s.eco_kw_shown, 0.0f), 0, 'f', 1), Qt::white);
    cx0 += wideW;
  }
  if (showEff) {
    divider();
    const QString eff = s.eco_eff_shown > 0 ? QString::number(s.eco_eff_shown, 'f', 1) : QString("--");
    // Smart Eco fork: only the number is colored, and it takes the ECO score's color, so a poor number lines up with
    // how hard you're pushing (not with your speed). Label and "mi/kWh" stay white.
    drawPair(QRect(cx0, y, wideW, h), "Efficiency", eff, scoreColor, " mi/kWh");
    cx0 += wideW;
  }

  p.restore();
}

void AnnotatedCameraWidget::drawOutsideTemp(QPainter &p) {
  // Smart Eco fork: the car's outside temperature at the right end of the bottom bar, the size of the miles on the left
  const UIScene &s = uiState()->scene;
  if (!s.outside_temp_known) return;
  p.save();
  p.setRenderHint(QPainter::Antialiasing);
  const QString text = QString::number(qRound(s.is_metric ? s.outside_temp_c : s.outside_temp_c * 1.8f + 32.0f)) + QChar(0x00B0);
  const QFont font = InterFont(53, QFont::Bold);   // the size of the battery percentage, thin outline (Stephen, Jan 1 2027)
  QPainterPath path;
  path.setFillRule(Qt::WindingFill);
  path.addText(QPointF(rect().right() - 24 - QFontMetrics(font).horizontalAdvance(text), rect().bottom() - 5), font, text);
  p.setBrush(Qt::NoBrush);
  p.setPen(QPen(QColor(0x0B, 0x1A, 0x10), 3, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
  p.drawPath(path);
  p.setPen(Qt::NoPen);
  p.setBrush(Qt::white);
  p.drawPath(path);
  p.restore();
}

void AnnotatedCameraWidget::drawParkingBrake(QPainter &p) {
  // Smart Eco fork: stopped with the parking brake on, in any gear (Stephen's idea, Dec 29 2026). Red, bottom center, where
  // "Regen" and "Brakes" show. Stays until it's released or the car moves. No sound, no flashing.
  p.save();
  p.setRenderHint(QPainter::Antialiasing);
  const QString words = tr("Parking Brake");
  const QFont font = InterFont(48, QFont::ExtraBold), letter = InterFont(23, QFont::ExtraBold);
  const QColor red(0xFF, 0x2A, 0x2A), dark(0x1A, 0x04, 0x04);
  const double symbolW = 47, space = 16, wordsW = QFontMetrics(font).horizontalAdvance(words);
  const double x0 = rect().left() + (rect().width() - symbolW - space - wordsW) / 2.0, cy = rect().bottom() - 24;
  const QPointF c(x0 + symbolW / 2.0, cy);

  QPainterPath text;
  text.setFillRule(Qt::WindingFill);   // no holes where a letter's strokes cross
  text.addText(QPointF(x0 + symbolW + space, cy + 17), font, words);
  text.addText(QPointF(c.x() - QFontMetrics(letter).horizontalAdvance("P") / 2.0, cy + 8.3), letter, "P");

  auto drawAll = [&](const QColor &color, double wider) {
    p.setBrush(Qt::NoBrush);
    p.setPen(QPen(color, 4.5 + wider, Qt::SolidLine, Qt::RoundCap));
    p.drawEllipse(c, 15, 15);
    p.drawArc(QRectF(c.x() - 23.5, c.y() - 23.5, 47, 47), int(-46 * 16), int(92 * 16));
    p.drawArc(QRectF(c.x() - 23.5, c.y() - 23.5, 47, 47), int(134 * 16), int(92 * 16));
    p.setPen(wider > 0.0 ? QPen(color, 9, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin) : QPen(Qt::NoPen));
    p.setBrush(color);
    p.drawPath(text);
  };
  drawAll(dark, 7.0);
  drawAll(red, 0.0);
  p.restore();
}

void AnnotatedCameraWidget::drawRegenCoach(QPainter &p, bool slowing) {
  // Smart Eco fork: the bottom strip while slowing down (Stephen's design, Dec 28 2026).
  // Regen: green runs from the center to the left, farther with stronger regen, with "Regen" and the kW in the center. Blue
  // current runs along the top and bottom edges from the center into the battery and around its outer edge, and white arrows
  // flow toward the miles, faster with stronger regen (Stephen, Dec 31 2026).
  // Brakes: heat wisps build just above the red the longer the brakes work while moving, and fade slowly (Stephen, Dec 31 2026).
  // Friction brakes: red runs from the center to the right, farther with more pressure, and the center says "Brakes".
  // The two overlap for as long as the car uses both. Nothing here pulses.
  // The battery, its charge and the miles left stay up the whole drive; the rest only while slowing.
  const UIScene &s = uiState()->scene;

  static QElapsedTimer clock;
  static double t = 0.0, regen = 0.0, brake = 0.0;
  const double since = clock.isValid() ? clock.restart() / 1000.0 : (clock.start(), 10.0);
  static double brakeHeat = 0.0, heatReach = 0.0;
  if (since > 0.5) regen = brake = brakeHeat = heatReach = 0.0;   // a new slowdown grows out from the center
  const double dt = std::min(since, 0.1);
  t = std::fmod(t + dt, 3600.0);
  const double ease = 1.0 - std::exp(-dt / 0.12);
  const bool braking = slowing && s.eco_brake_p > 2.0f && !s.parking_brake;   // the parking brake has that spot (drawParkingBrake)
  regen += ((slowing ? std::clamp(double(s.eco_regen_frac), 0.0, 1.0) : 0.0) - regen) * ease;
  brake += ((braking ? std::clamp(s.eco_brake_p / 60.0, 0.06, 1.0) : 0.0) - brake) * ease;

  p.save();
  p.setRenderHint(QPainter::Antialiasing);
  const int barH = 50;
  const QRect full(rect().left(), rect().bottom() - barH + 1, rect().width(), barH);
  const double left = full.left(), top = full.top(), cx = left + full.width() / 2.0;
  const double gap = 195;   // half the room kept for the words in the center
  const QColor green(0x39, 0xFF, 0x14), edge(0x0B, 0x1A, 0x10);

  p.setPen(Qt::NoPen);
  if (slowing) {
    p.setBrush(QColor(0x2A, 0x2F, 0x35));
    p.drawRect(full);
    drawOutsideTemp(p);   // the red may run over it: braking is brief (Stephen, Dec 29 2026)
    p.setPen(Qt::NoPen);
  }

  const double greenRight = cx - gap;
  const double gw = slowing && regen > 0.02 ? (greenRight - left) * regen : 0.0;
  if (gw > 0) {
    p.setBrush(green);
    p.drawRect(QRectF(greenRight - gw, top, gw, barH));
  }
  if (slowing && brake > 0.01) {
    p.setBrush(QColor(0xFF, 0x2D, 0x2D));
    p.drawRect(QRectF(cx + gap, top, (left + full.width() - cx - gap) * brake, barH));
  }
  {   // brake heat: builds only while the brakes work and the car moves; nothing on a quick tap, fades slowly after
    const double movingF = std::clamp(double(s.eco_v_ego) * 2.23694 / 40.0, 0.0, 1.0);
    const double pushF = braking ? brake * movingF : 0.0;
    brakeHeat = std::clamp(brakeHeat + (pushF * 0.18 - brakeHeat * (pushF > 0.02 ? 0.06 : 0.22)) * dt, 0.0, 1.0);
    const double redW = slowing && brake > 0.01 ? (left + full.width() - cx - gap) * brake : 0.0;
    heatReach = redW > heatReach ? redW : heatReach + (redW - heatReach) * dt * 0.4;
    const double heatShow = std::max(0.0, (brakeHeat - 0.08) / 0.92);
    static double wPhase[16], wSpot[16];
    static int wCycle[16];
    static bool wReady = false;
    if (!wReady) {
      for (int i = 0; i < 16; i++) { wPhase[i] = std::fmod(i * 0.37, 1.0); wSpot[i] = std::fmod(i * 0.618, 1.0); wCycle[i] = 0; }
      wReady = true;
    }
    if (heatShow > 0.0 && heatReach > 5.0) {
      const int count = int(std::round(16 * heatShow));
      for (int i = 0; i < count; i++) {
        const double speedW = 0.6 + 0.6 * (std::sin(i * 12.9898) * 0.5 + 0.5);
        wPhase[i] += dt * speedW * (0.5 + 0.6 * heatShow);
        if (wPhase[i] > 1.0) {
          wPhase[i] -= 1.0;
          wCycle[i]++;
          wSpot[i] = std::fmod(std::fabs(std::sin(i * 7.3 + wCycle[i] * 3.1) * 43758.5453), 1.0);
        }
        const double ph = wPhase[i], wx0 = cx + gap + 20 + wSpot[i] * std::max(10.0, heatReach - 40);
        const double yb = top + 2 - ph * (8 + 16 * heatShow);
        QPolygonF wisp;
        for (int q = 0; q <= 6; q++) {
          wisp << QPointF(wx0 + std::sin(q * 0.9 + t * 4 + i * 1.7) * (1.5 + 2.5 * heatShow) * (q / 6.0 + 0.3), yb - q * (1.4 + 0.8 * heatShow));
        }
        const int alpha = int(255 * std::clamp(std::sin(M_PI * ph) * (0.3 + 0.7 * heatShow), 0.0, 1.0));
        p.setBrush(Qt::NoBrush);
        p.setPen(QPen(QColor(255, int(190 - 110 * heatShow), int(90 - 50 * heatShow), alpha), 2 + 1.5 * heatShow, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        p.drawPolyline(wisp);
      }
      p.setPen(Qt::NoPen);
    }
  }

  // words with a dark edge, readable on gray, green and white
  auto drawWords = [&](const QString &text, double x, double baseline, int size, QFont::Weight weight, const QColor &color,
                       const QColor &outline, double outlineW, bool centered) {
    const QFont f = InterFont(size, weight);
    if (centered) x -= QFontMetrics(f).horizontalAdvance(text) / 2.0;
    QPainterPath path;
    path.setFillRule(Qt::WindingFill);
    path.addText(QPointF(x, baseline), f, text);
    p.setBrush(Qt::NoBrush);
    p.setPen(QPen(outline, outlineW, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.drawPath(path);
    p.setPen(Qt::NoPen);
    p.setBrush(color);
    p.drawPath(path);
  };

  const double feeding = slowing ? std::clamp(regen / 0.15, 0.0, 1.0) : 0.0;   // the regen animation fades in and out with regen

  // The car didn't give its charge level (eco_soc < 0): the battery shows a bolt instead of a level, and no miles
  const double soc = s.eco_soc;
  const bool known = soc >= 0.0;
  const int pct = known ? std::clamp(int(std::round(soc)), 0, 100) : -1;
  const bool low = known && pct <= 15;
  const bool isFull = pct >= 100 || (s.eco_regen_limited == 1 && (!known || pct >= 95));
  const bool isCold = s.eco_regen_limited == 2 && !low;   // running out matters more than reduced regen
  // Cold or Full replaces the percentage only while regen is held back; then "Regen limited" takes the Heater on spot
  const bool limitedNow = slowing && (isFull || isCold);
  const QString word = (isFull || isCold) && (limitedNow || !known) ? (isFull ? tr("Full") : tr("Cold")) : QString();

  // As big as fits inside the strip, a paper-thin edge, and the percentage filling it top to bottom (Stephen, Dec 31 2026)
  const double bw = known ? 196 : 112, bh = 44;
  const QRectF body(left + 16, top + 3, bw, bh);
  const double tip = body.right() + 1, midY = body.center().y();
  const double dashX = tip + 22, mx = dashX + 42;   // battery - miles

  // Miles left, with a reward when they go up: the number turns green and a white +1 rises above it (Stephen, Dec 31 2026)
  static int lastMi = -1, fromMi = 0;
  static double rewardT = -1.0, milesKnownT = 0.0;
  const bool milesKnown = known && s.eco_miles_left >= 0.0f;
  const int miNow = milesKnown ? qRound(s.eco_miles_left) : -1;
  if (!milesKnown) {
    lastMi = -1;
    milesKnownT = 0.0;
    rewardT = -1.0;
  } else {
    milesKnownT += dt;
    if (lastMi >= 0 && miNow > lastMi && miNow - lastMi <= 3 && milesKnownT > 5.0 && rewardT < 0.0) {
      rewardT = 0.0;
      fromMi = lastMi;
    }
    lastMi = miNow;
  }
  if (rewardT >= 0.0) {
    rewardT += dt;
    if (rewardT > 3.7) rewardT = -1.0;
  }
  const QString miles = tr("%1 mi").arg(rewardT >= 0.0 && rewardT < 0.6 ? fromMi : miNow);
  const double milesEnd = milesKnown ? mx + QFontMetrics(InterFont(46, QFont::Bold)).horizontalAdvance(miles) : tip;

  // Miles left. While the heater or A/C is running they take its color, with an arrow pointing at them and "Heater on" or
  // "A/C on" next to it (Stephen's design, Dec 28 2026). It fades in and out, and gets livelier the harder it's working.
  static double climate = 0.0, strength = 0.0;
  static int climateMode = 0;
  static double limitFade = 0.0;
  limitFade += ((limitedNow && known ? 1.0 : 0.0) - limitFade) * (1.0 - std::exp(-dt / 0.25));
  const bool limitShown = limitFade > 0.02;
  const bool wanted = known && s.eco_climate > 0 && (climateMode == s.eco_climate || climate < 0.02);
  if (wanted) climateMode = s.eco_climate;
  climate += ((wanted ? 1.0 : 0.0) - climate) * (1.0 - std::exp(-dt / 0.25));
  strength += ((wanted ? std::clamp(double(s.eco_climate_level), 0.0, 1.0) : strength) - strength) * (1.0 - std::exp(-dt / 0.6));
  // with "Heater on", "A/C on" or "Regen limited" showing, the arrows stop before those words too
  const bool labelOn = milesKnown && (limitShown || climate > 0.02);
  const QString labelWord = limitShown ? tr("Regen limited") : (climateMode != 2 ? tr("Heater on") : tr("A/C on"));
  const double arrowEnd = labelOn ? milesEnd + 24 + 58 + QFontMetrics(InterFont(42, QFont::Bold)).horizontalAdvance(labelWord) + 22 : milesEnd + 22;

  static double regenFlash = 0.0;   // each surge that reaches the battery flashes its outline
  static std::vector<std::array<double, 3>> surges;   // regen surges on their way to the battery: x, which edge, length
  static double surgeAcc = 0.0;
  regenFlash = std::max(0.0, regenFlash - dt * 3.5);
  if (feeding > 0.0) {
    // white arrows from the center toward the miles, faster with stronger regen; they stop before the miles
    const double gapA = 58, off = std::fmod(t * (90 + 380 * regen), gapA);
    for (double x = greenRight - 20 - off; x > arrowEnd; x -= gapA) {
      const double fadeA = std::clamp((x - arrowEnd) / 30.0, 0.0, 1.0) * feeding;
      QPolygonF chev;
      chev << QPointF(x + 9, top + 13) << QPointF(x - 9, top + 25) << QPointF(x + 9, top + 37);
      p.setBrush(Qt::NoBrush);
      p.setPen(QPen(QColor(0x0B, 0x1A, 0x10, int(217 * fadeA)), 11, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
      p.drawPolyline(chev);
      p.setPen(QPen(QColor(255, 255, 255, int(255 * fadeA)), 6, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
      p.drawPolyline(chev);
    }
    // Lively electricity along the top and bottom edges, from the center into the battery, whatever the green's length
    // (Stephen, Jan 1 2027): it crackles and flickers, bright surges run along it into the battery, small sparks fork off.
    // More regen: more surges, faster, more sparks. Each surge that reaches the battery flashes its outline.
    auto rnd = []() { return QRandomGenerator::global()->generateDouble(); };
    auto layered = [&](const QPolygonF &line, double w0, double w1, double w2, double alpha, double alphaCore) {
      p.setBrush(Qt::NoBrush);
      p.setPen(QPen(QColor(0x0A, 0x2A, 0x9E, int(255 * std::clamp(0.55 * alpha, 0.0, 1.0))), w0, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
      p.drawPolyline(line);
      p.setPen(QPen(QColor(0x2F, 0x7D, 0xFF, int(255 * std::clamp(alpha, 0.0, 1.0))), w1, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
      p.drawPolyline(line);
      p.setPen(QPen(QColor(0xE6, 0xF2, 0xFF, int(255 * std::clamp(alphaCore, 0.0, 1.0))), w2, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
      p.drawPolyline(line);
    };
    const double eStart = greenRight, eEnd = body.right() + 2;
    static QPolygonF edgeRows[2];
    static int edgeFrame = 0;
    edgeFrame++;
    const double amp = 2 + 4 * regen;
    for (int row = 0; row < 2; row++) {
      if (edgeRows[row].isEmpty() || edgeFrame % 2 == 0) {   // reshaped every other frame, so it flickers
        const double ey = row == 0 ? top + 1.5 : top + 48.5;
        QPolygonF line;
        for (double x = eStart; x >= eEnd; x -= 7) {
          const bool still = x < eEnd + 10 || x > eStart - 6;
          line << QPointF(x, ey + (still ? 0.0 : (rnd() * 2 - 1) * amp * (0.6 + 0.4 * rnd())));
        }
        edgeRows[row] = line;
      }
    }
    const double flick = 0.75 + 0.25 * rnd();
    for (int row = 0; row < 2; row++) layered(edgeRows[row], 7, 3.5, 1.4, feeding * flick, feeding);
    surgeAcc += dt * (1.2 + 5 * regen);
    while (surgeAcc >= 1.0) {
      surgeAcc -= 1.0;
      surges.push_back({eStart, rnd() < 0.5 ? 0.0 : 1.0, 26 + 20 * rnd()});
    }
    const double surgeV = 320 + 900 * regen;
    for (auto it = surges.begin(); it != surges.end();) {
      (*it)[0] -= surgeV * dt;
      if ((*it)[0] < eEnd + 4) {
        regenFlash = std::min(1.6, regenFlash + 0.9);
        it = surges.erase(it);
        continue;
      }
      QPolygonF seg;
      for (const QPointF &q : edgeRows[int((*it)[1])]) {
        if (q.x() <= (*it)[0] + (*it)[2] && q.x() >= (*it)[0]) seg << q;
      }
      if (seg.size() > 1) {
        p.setBrush(Qt::NoBrush);
        p.setPen(QPen(QColor(0x5F, 0xA8, 0xFF, int(153 * feeding)), 8, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        p.drawPolyline(seg);
        p.setPen(QPen(QColor(255, 255, 255, int(255 * feeding)), 3, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        p.drawPolyline(seg);
      }
      ++it;
    }
    const int forks = rnd() < 0.25 + 0.6 * regen ? 1 + int(rnd() * (1 + 3 * regen)) : 0;
    for (int f = 0; f < forks; f++) {
      const bool upper = rnd() < 0.5;
      const double fy = upper ? top + 1.5 : top + 48.5, dir = upper ? 1.0 : -1.0;
      double fx = eEnd + 30 + rnd() * std::max(0.0, eStart - eEnd - 60), fyy = fy;
      QPolygonF fork;
      fork << QPointF(fx, fy);
      for (int k = 0; k < 3; k++) {
        fx -= 4 + rnd() * 6;
        fyy += dir * (2 + rnd() * 3);
        fork << QPointF(fx, fyy);
      }
      p.setPen(QPen(QColor(0x2F, 0x7D, 0xFF, int(204 * feeding)), 2.4, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
      p.drawPolyline(fork);
      p.setPen(QPen(QColor(255, 255, 255, int(230 * feeding)), 1.0, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
      p.drawPolyline(fork);
    }
  } else {
    regenFlash = 0.0;
    surges.clear();
    surgeAcc = 0.0;
  }

  if (milesKnown) {
    const bool heat = climateMode != 2;
    const QColor tint = heat ? QColor(255, 58, 48) : QColor(80, 176, 255);
    auto blend = [&](int from, int to) { return int(from + (to - from) * std::clamp(climate, 0.0, 1.0)); };
    const double ht = top;   // top of the "Heater on" row
    if (limitShown) {   // "Regen limited" takes the Heater on spot while regen is held back
      const QColor limitTint = isFull ? QColor(0x2F, 0xD8, 0x4F) : QColor(0x2F, 0x7D, 0xFF);
      const double lax = milesEnd + 24, lwx = lax + 58;
      p.setOpacity(std::clamp(limitFade, 0.0, 1.0));
      QPolygonF larrow;
      larrow << QPointF(lax, ht + 24) << QPointF(lax + 22, ht + 10) << QPointF(lax + 22, ht + 18.5) << QPointF(lax + 44, ht + 18.5)
             << QPointF(lax + 44, ht + 29.5) << QPointF(lax + 22, ht + 29.5) << QPointF(lax + 22, ht + 38);
      p.setBrush(edge);
      p.setPen(QPen(edge, 8, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
      p.drawPolygon(larrow);
      p.setPen(Qt::NoPen);
      p.setBrush(limitTint);
      p.drawPolygon(larrow);
      drawWords(tr("Regen limited"), lwx, ht + 38, 42, QFont::Bold, limitTint, edge, 9, false);
      p.setOpacity(1.0);
    } else if (climate > 0.02) {
      const QString modeWord = heat ? tr("Heater on") : tr("A/C on");
      const double ax = mx + QFontMetrics(InterFont(46, QFont::Bold)).horizontalAdvance(miles) + 24, wx = ax + 58;
      const double ww = QFontMetrics(InterFont(42, QFont::Bold)).horizontalAdvance(modeWord);
      // a soft wavy line, brightest in the middle: a glow under a thin bright core
      auto drawWisp = [&](const std::function<QPointF(double)> &at, double alpha, double w, const QColor &glow, const QColor &core) {
        constexpr int N = 10;
        for (int layer = 0; layer < 2; layer++) {
          QColor c = layer == 0 ? glow : core;
          for (int i = 0; i < N; i++) {
            c.setAlpha(int(255 * std::clamp(alpha * (layer == 0 ? 0.35 : 1.0) * std::sin(M_PI * (i + 0.5) / N), 0.0, 1.0)));
            p.setPen(QPen(c, layer == 0 ? w * 2.4 : w, Qt::SolidLine, Qt::RoundCap));
            p.drawLine(at(double(i) / N), at(double(i + 1) / N));
          }
        }
      };
      if (heat) {   // heat rising off the words: a few wisps at the outer edges, then all across
        const double pos[] = {0.03, 0.97, 0.2, 0.8, 0.36, 0.64, 0.5, 0.12, 0.88};
        for (int i = 0; i < 9; i++) {
          const double a = std::clamp(2.2 + strength * 6.8 - i, 0.0, 1.0) * climate;
          if (a <= 0.0) continue;
          const double u = std::fmod(t * (0.35 + 0.35 * strength) + i * 0.37, 1.0), y0 = ht + 12 - u * 6, rise = 20 + 16 * strength;
          const double sway = -t * (2.6 + 2.6 * strength) + i * 1.9;
          drawWisp([&](double q) { return QPointF(wx + ww * pos[i] + std::sin(q * 6.6 + sway) * (3 + 2 * strength) * (0.4 + q), y0 - rise * q); },
                   a * (0.6 + 0.4 * strength) * (0.6 + 0.4 * std::sin(M_PI * u)), 2.6 + 1.2 * strength, QColor(255, 60, 20), QColor(255, 140, 90));
        }
      }
      p.setOpacity(std::clamp(climate, 0.0, 1.0));
      QPolygonF arrow;
      arrow << QPointF(ax, ht + 24) << QPointF(ax + 22, ht + 10) << QPointF(ax + 22, ht + 18.5) << QPointF(ax + 44, ht + 18.5)
            << QPointF(ax + 44, ht + 29.5) << QPointF(ax + 22, ht + 29.5) << QPointF(ax + 22, ht + 38);
      p.setBrush(edge);
      p.setPen(QPen(edge, 8, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
      p.drawPolygon(arrow);
      p.setPen(Qt::NoPen);
      p.setBrush(tint);
      p.drawPolygon(arrow);
      drawWords(modeWord, wx, ht + 38, 42, QFont::Bold, tint, edge, 9, false);
      p.setOpacity(1.0);
      if (!heat) {   // cool air blowing across the words toward the miles
        const double row[] = {18, 32, 7, 25, 40};
        for (int i = 0; i < 5; i++) {
          const double a = std::clamp(2.0 + strength * 3.0 - i, 0.0, 1.0) * climate;
          if (a <= 0.0) continue;
          const double u = std::fmod(t * (0.4 + 0.3 * strength) + i * 0.23, 1.0), x0 = wx + ww + 8 - (ww + 76) * u;
          drawWisp([&](double q) { return QPointF(x0 + 62 * q, ht + row[i] + std::sin(q * 5.2 + u * 7) * 3.2); },
                   a * (0.75 + 0.25 * strength) * std::sin(M_PI * u), 2.2 + 0.7 * strength, QColor(30, 110, 255), QColor(190, 232, 255));
        }
      }
    }
    p.setPen(QPen(edge, 15, Qt::SolidLine, Qt::FlatCap));   // the hyphen between the battery and the miles
    p.drawLine(QPointF(dashX - 4, midY), QPointF(dashX + 30, midY));
    p.setPen(QPen(Qt::white, 7, Qt::SolidLine, Qt::FlatCap));
    p.drawLine(QPointF(dashX, midY), QPointF(dashX + 26, midY));
    QColor milesColor = limitShown ? QColor(Qt::white) : QColor(blend(255, tint.red()), blend(255, tint.green()), blend(255, tint.blue()));
    if (rewardT >= 0.0) {   // green for a moment, then back
      const double a = rewardT, g = a < 0.3 ? a / 0.3 : (a < 2.6 ? 1.0 : std::max(0.0, 1.0 - (a - 2.6)));
      auto toGreen = [&](int from, int to) { return int(from + (to - from) * g); };
      milesColor = QColor(toGreen(milesColor.red(), 0x39), toGreen(milesColor.green(), 0xFF), toGreen(milesColor.blue(), 0x14));
      const double plusA = a < 0.25 ? a / 0.25 : (a < 1.4 ? 1.0 : std::max(0.0, 1.0 - (a - 1.4) / 0.6));
      if (plusA > 0.0) {
        const double numW = QFontMetrics(InterFont(46, QFont::Bold)).horizontalAdvance(QString::number(miNow));
        p.setOpacity(plusA);
        drawWords("+1", mx + numW / 2.0, top - 4 - std::min(a, 1.4) * 12, 34, QFont::ExtraBold, Qt::white, QColor(0x0B, 0x1A, 0x10), 6, true);
        p.setOpacity(1.0);
      }
    }
    drawWords(miles, mx, midY + 16.5, 46, QFont::Bold, milesColor, edge, 9, false);
  }


  // battery: white with a dark edge, colored up to the charge level
  p.setPen(Qt::NoPen);
  p.setBrush(edge);
  p.drawRoundedRect(body.adjusted(-1, -1, 1, 1), 7, 7);
  p.drawRect(QRectF(tip - 1, top + 13, 11, 24));
  p.setBrush(QColor(0xF4, 0xF6, 0xF8));
  p.drawRoundedRect(body, 6, 6);
  p.drawRect(QRectF(tip, top + 15, 8, 20));

  static QElapsedTimer blink;
  if (!blink.isValid()) blink.start();
  const bool lit = (blink.elapsed() / 500) % 2 == 0;
  QColor charge(0x1F, 0xAE, 0x3C), empty(0xC9, 0xCE, 0xD4);
  if (isFull) {   // flashes only while regen is held back; at 100% otherwise it stays solid (Stephen, Dec 31 2026)
    if (limitedNow) charge = lit ? QColor(0x2F, 0xD8, 0x4F) : QColor(0x13, 0x7A, 0x2A);
  } else if (isCold) {
    charge = limitedNow && !lit ? QColor(0x1A, 0x4F, 0xB0) : QColor(0x2F, 0x7D, 0xFF);   // flashes while regen is held back
  } else if (low) {
    charge = QColor(0xE0, 0x1B, 0x1B);
    empty = QColor(0xF0, 0xB4, 0xB4);
    if (pct <= 5) {   // the whole inside flashes: at 5% the charge itself is only a sliver
      charge = lit ? QColor(0xFF, 0x1A, 0x1A) : QColor(0x8C, 0x10, 0x10);
      if (lit) empty = charge;
    }
  }
  const QRectF inside = body.adjusted(1, 1, -1, -1);
  const double level = known ? inside.width() * pct / 100.0 : (word.isEmpty() ? 0.0 : inside.width());
  p.setBrush(empty);
  p.drawRoundedRect(inside, 5, 5);
  if (level > 0.0) {
    const QRectF charged(inside.left(), inside.top(), level, inside.height());
    p.setBrush(charge);
    p.drawRoundedRect(charged, std::min(5.0, level / 2.0), 5);
    if (feeding > 0.0 && known && !isFull && !low) {   // soft light drifting in from the tip while power goes in
      p.save();
      p.setClipRect(charged);
      for (int i = 0; i < 4; i++) {
        const double u = std::fmod(t * 0.55 + i / 4.0, 1.0), x = charged.right() - level * u;
        QLinearGradient light(x - 26, 0, x + 26, 0);
        light.setColorAt(0.0, QColor(170, 255, 160, 0));
        light.setColorAt(0.5, QColor(170, 255, 160, int(128 * feeding * std::sin(M_PI * u))));
        light.setColorAt(1.0, QColor(170, 255, 160, 0));
        p.setBrush(light);
        p.drawRect(QRectF(x - 26, charged.top(), 52, charged.height()));
      }
      p.restore();
    }
  }
  if (feeding > 0.0) {   // one connected current around the battery's outer edge, nub included, livelier with more regen
    const double x0 = body.left() - 2, x1 = body.right() + 2, nx = body.right() + 12, y0 = top + 1, y1 = top + 49;
    const double na = top + 12, nb = top + 38;
    std::vector<std::array<double, 4>> ring;   // x, y, and which way is outward
    for (double x = x0 + 6; x <= x1 - 6; x += 4) ring.push_back({x, y0, 0, -1});
    ring.push_back({x1, y0 + 4, 0.7, -0.7});
    for (double y = y0 + 8; y <= na; y += 4) ring.push_back({x1, y, 1, 0});
    for (double x = x1; x <= nx; x += 4) ring.push_back({x, na, 0, -1});
    for (double y = na; y <= nb; y += 4) ring.push_back({nx, y, 1, 0});
    for (double x = nx; x >= x1; x -= 4) ring.push_back({x, nb, 0, 1});
    for (double y = nb; y <= y1 - 8; y += 4) ring.push_back({x1, y, 1, 0});
    ring.push_back({x1, y1 - 4, 0.7, 0.7});
    for (double x = x1 - 6; x >= x0 + 6; x -= 4) ring.push_back({x, y1, 0, 1});
    ring.push_back({x0 + 4, y1 - 4, -0.7, 0.7});
    for (double y = y1 - 8; y >= y0 + 8; y -= 4) ring.push_back({x0, y, -1, 0});
    ring.push_back({x0 + 4, y0 + 4, -0.7, -0.7});
    // a steady blue glow that crackles (reshaped every frame), brighter and wider for a moment when a surge arrives
    const double ringAmp = 0.8 + 1.6 * regen + 1.5 * regenFlash;
    QPolygonF loop;
    for (size_t i = 0; i < ring.size(); i++) {
      const double j = (QRandomGenerator::global()->generateDouble() * 2 - 1) * ringAmp;
      loop << QPointF(ring[i][0] + ring[i][2] * j, ring[i][1] + ring[i][3] * j);
    }
    loop << loop.first();
    const double ringA = feeding;
    p.setBrush(Qt::NoBrush);
    p.setPen(QPen(QColor(0x0A, 0x2A, 0x9E, int(153 * ringA)), 6 + 3 * regenFlash, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.drawPolyline(loop);
    p.setPen(QPen(QColor(0x2F, 0x7D, 0xFF, int(255 * ringA)), 3 + 1.5 * regenFlash, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.drawPolyline(loop);
    p.setPen(QPen(QColor(0xE6, 0xF2, 0xFF, int(255 * std::min(1.0, 0.7 + 0.4 * regenFlash) * ringA)), 1.2 + 0.8 * regenFlash, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.drawPolyline(loop);
  }
  if (known || !word.isEmpty()) {
    // white with a thin dark outline, filling the battery; Cold or Full alone while regen is held back (Stephen, Dec 31 2026)
    const QString text = word.isEmpty() ? QString("%1%").arg(pct) : word;
    const int size = known ? 53 : 40;   // the battery is narrower when the charge isn't known
    drawWords(text, body.center().x(), midY + size * 0.36, size, QFont::Bold, Qt::white, QColor(0x08, 0x21, 0x0E), 3, true);
  } else {
    const double bx = -60, by = -25.5;   // drawn around the middle of the battery
    p.save();
    p.translate(body.center());
    QPolygonF bolt;
    bolt << QPointF(bx + 65, by + 11) << QPointF(bx + 48, by + 28) << QPointF(bx + 59, by + 28)
         << QPointF(bx + 55, by + 41) << QPointF(bx + 73, by + 22) << QPointF(bx + 62, by + 22);
    p.setPen(QPen(edge, 4, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.setBrush(QColor(0xFF, 0xD0, 0x00));
    p.drawPolygon(bolt);
    p.restore();
  }

  // center: what's slowing the car. The brakes win the words the moment they work; the green still shows any regen.
  if (braking) {
    drawWords(tr("Brakes"), cx - 60, top + 42, 48, QFont::ExtraBold, Qt::white, QColor(0x3A, 0x06, 0x06), 9, false);
    const QPointF c(cx - 100, top + barH / 2.0);
    p.setBrush(Qt::NoBrush);
    p.setPen(QPen(Qt::white, 4.5, Qt::SolidLine, Qt::RoundCap));
    p.drawEllipse(c, 14, 14);
    p.drawArc(QRectF(c.x() - 22, c.y() - 22, 44, 44), int(-46 * 16), int(92 * 16));
    p.drawArc(QRectF(c.x() - 22, c.y() - 22, 44, 44), int(134 * 16), int(92 * 16));
    p.drawLine(QPointF(c.x(), c.y() - 7.5), QPointF(c.x(), c.y() + 1.5));
    p.drawPoint(QPointF(c.x(), c.y() + 7.5));
  } else if (slowing && s.eco_regen_kw_shown >= 1.0f && regen > 0.02 && !s.parking_brake) {
    drawWords(tr("Regen %1 kW").arg(qRound(s.eco_regen_kw_shown)), cx, top + 38, 48, QFont::ExtraBold, green, QColor(0x0B, 0x2A, 0x04), 9, true);
  }
  p.restore();
}

void AnnotatedCameraWidget::drawLeadInfo(QPainter &p) {
  // Declare the variables
  static QElapsedTimer timer;
  static bool isFiveSecondsPassed = false;
  constexpr int maxAccelDuration = 5000;

  // Constants for units and conversions
  QString accelerationUnit = " m/s²";
  leadDistanceUnit = mapOpen ? "m" : "meters";
  leadSpeedUnit = "m/2";

  float accelerationConversion = 1.0f;
  distanceConversion = 1.0f;
  speedConversion = 1.0f;

  if (!scene.use_si) {
    if (is_metric) {
      // Metric conversion
      leadSpeedUnit = "kph";
      speedConversion = MS_TO_KPH;
    } else {
      // US imperial conversion
      accelerationUnit = " ft/s²";
      leadDistanceUnit = mapOpen ? "ft" : "feet";
      leadSpeedUnit = "mph";

      accelerationConversion = METER_TO_FOOT;
      distanceConversion = METER_TO_FOOT;
      speedConversion = MS_TO_MPH;
    }
  }

  // Update acceleration
  double currentAcceleration = std::round(scene.acceleration * 100) / 100;
  static double maxAcceleration = 0.0;

  if (currentAcceleration > maxAcceleration && status == STATUS_ENGAGED) {
    maxAcceleration = currentAcceleration;
    isFiveSecondsPassed = false;
    timer.start();
  } else {
    isFiveSecondsPassed = timer.hasExpired(maxAccelDuration);
  }

  // Construct text segments
  auto createText = [&](const QString &title, const double data) {
    return title + QString::number(std::round(data * distanceConversion)) + " " + leadDistanceUnit;
  };

  // Create segments for insights
  QString accelText = QString("Accel: %1%2")
    .arg(currentAcceleration * accelerationConversion, 0, 'f', 2)
    .arg(accelerationUnit);

  QString maxAccSuffix = QString(mapOpen ? "" : " - Max: %1%2")
    .arg(maxAcceleration * accelerationConversion, 0, 'f', 2)
    .arg(accelerationUnit);

  QString obstacleText = createText(mapOpen ? " | Obstacle: " : "  |  Obstacle Factor: ", obstacleDistance);
  QString stopText = createText(mapOpen ? " - Stop: " : "  -  Stop Factor: ", scene.stopped_equivalence);
  QString followText = " = " + createText(mapOpen ? "Follow: " : "Follow Distance: ", scene.desired_follow);

  // Check if the longitudinal toggles have an impact on the driving logics
  auto createDiffText = [&](const double data, const double stockData) {
    double difference = std::round((data - stockData) * distanceConversion);
    return difference != 0 ? QString(" (%1%2)").arg(difference > 0 ? "+" : "").arg(difference) : QString();
  };

  // Prepare rectangle for insights
  p.save();
  QRect insightsRect(rect().left() - 1, rect().top() - 60, rect().width() + 2, 100);
  p.setBrush(QColor(0, 0, 0, 150));
  p.drawRoundedRect(insightsRect, 30, 30);
  p.setFont(InterFont(30, QFont::DemiBold));
  p.setRenderHint(QPainter::TextAntialiasing);

  // Calculate positioning for text drawing
  QRect adjustedRect = insightsRect.adjusted(0, 27, 0, 27);
  int textBaseLine = adjustedRect.y() + (adjustedRect.height() + p.fontMetrics().height()) / 2 - p.fontMetrics().descent();

  // Calculate the entire text width to ensure perfect centering
  int totalTextWidth = p.fontMetrics().horizontalAdvance(accelText)
                     + p.fontMetrics().horizontalAdvance(maxAccSuffix)
                     + p.fontMetrics().horizontalAdvance(obstacleText)
                     + p.fontMetrics().horizontalAdvance(createDiffText(obstacleDistance, obstacleDistanceStock))
                     + p.fontMetrics().horizontalAdvance(stopText)
                     + p.fontMetrics().horizontalAdvance(followText);

  int textStartPos = adjustedRect.x() + (adjustedRect.width() - totalTextWidth) / 2;

  // Draw the text
  auto drawText = [&](const QString &text, const QColor color) {
    p.setPen(color);
    p.drawText(textStartPos, textBaseLine, text);
    textStartPos += p.fontMetrics().horizontalAdvance(text);
  };

  drawText(accelText, Qt::white);
  drawText(maxAccSuffix, isFiveSecondsPassed ? Qt::white : Qt::red);
  drawText(obstacleText, Qt::white);
  drawText(createDiffText(obstacleDistance, obstacleDistanceStock), (obstacleDistance - obstacleDistanceStock) > 0 ? Qt::green : Qt::red);
  drawText(stopText, Qt::white);
  drawText(followText, Qt::white);

  p.restore();
}

PedalIcons::PedalIcons(QWidget *parent) : QWidget(parent), scene(uiState()->scene) {
  setFixedSize(btn_size, btn_size);

  brake_pedal_img = loadPixmap("../frogpilot/assets/other_images/brake_pedal.png", QSize(img_size, img_size));
  gas_pedal_img = loadPixmap("../frogpilot/assets/other_images/gas_pedal.png", QSize(img_size, img_size));
}

void PedalIcons::updateState() {
  acceleration = scene.acceleration;

  accelerating = acceleration > 0.25;
  decelerating = acceleration < -0.25;

  if (accelerating || decelerating) {
    update();
  }
}

void PedalIcons::paintEvent(QPaintEvent *event) {
  QPainter p(this);
  p.setRenderHint(QPainter::Antialiasing);

  int totalWidth = 2 * img_size;
  int startX = (width() - totalWidth) / 2;

  int brakeX = startX + img_size / 2;
  int gasX = startX + img_size;

  float brakeOpacity = scene.standstill ? 1.0f : decelerating ? std::max(0.25f, std::abs(acceleration)) : 0.25f;
  float gasOpacity = accelerating ? std::max(0.25f, acceleration) : 0.25f;

  p.setOpacity(brakeOpacity);
  p.drawPixmap(brakeX, (height() - img_size) / 2, brake_pedal_img);

  p.setOpacity(gasOpacity);
  p.drawPixmap(gasX, (height() - img_size) / 2, gas_pedal_img);
}

void AnnotatedCameraWidget::drawSLCConfirmation(QPainter &p) {
  p.save();

  // Get screen size
  QSize size = this->size();

  // Configure the screen halves
  QRect leftRect(0, 0, size.width() / 2, size.height());
  QRect rightRect = leftRect.translated(size.width() / 2, 0);

  // Fill in the screen halves
  p.setOpacity(0.5);
  p.fillRect(leftRect, rightHandDrive ? redColor() : greenColor());
  p.fillRect(rightRect, rightHandDrive ? greenColor() : redColor());
  p.setOpacity(1.0);

  // Configure the font
  p.setFont(InterFont(75, QFont::Bold));
  p.setPen(Qt::white);

  // Configure the text
  QString unitText = is_metric ? "kph" : "mph";
  QString speedText = QString::number(std::nearbyint(scene.unconfirmed_speed_limit * (is_metric ? MS_TO_KPH : MS_TO_MPH))) + " " + unitText;
  QString confirmText = "Confirm speed limit\n" + speedText;
  QString ignoreText = "Ignore speed limit\n" + speedText;

  // Draw the text
  p.drawText(leftRect, Qt::AlignCenter | Qt::AlignTop, rightHandDrive ? ignoreText : confirmText);
  p.drawText(rightRect, Qt::AlignCenter | Qt::AlignTop, rightHandDrive ? confirmText : ignoreText);

  p.restore();
}

PersonalityButton::PersonalityButton(QWidget *parent) : QPushButton(parent), scene(uiState()->scene) {
  setFixedSize(btn_size * 1.5, btn_size * 1.5);

  // Configure the profile vector
  profile_data = {
    {QPixmap("../frogpilot/assets/other_images/aggressive.png"), "Aggressive"},
    {QPixmap("../frogpilot/assets/other_images/standard.png"), "Standard"},
    {QPixmap("../frogpilot/assets/other_images/relaxed.png"), "Relaxed"}
  };

  personalityProfile = params.getInt("LongitudinalPersonality");

  transitionTimer.start();

  connect(this, &QPushButton::clicked, this, &PersonalityButton::handleClick);
}

void PersonalityButton::checkUpdate() {
  // Sync with the steering wheel button
  personalityProfile = params.getInt("LongitudinalPersonality");
  updateState();
  paramsMemory.putBool("PersonalityChangedViaWheel", false);
}

void PersonalityButton::handleClick() {
  int mapping[] = {2, 0, 1};
  personalityProfile = mapping[personalityProfile];

  params.putInt("LongitudinalPersonality", personalityProfile);
  paramsMemory.putBool("PersonalityChangedViaUI", true);

  updateState();
}

void PersonalityButton::updateState() {
  // Start the transition
  transitionTimer.restart();
}

void PersonalityButton::paintEvent(QPaintEvent *) {
  // Declare the constants
  constexpr qreal fadeDuration = 1000.0;  // 1 second
  constexpr qreal textDuration = 3000.0;  // 3 seconds

  QPainter p(this);
  int elapsed = transitionTimer.elapsed();
  qreal textOpacity = qBound(0.0, 1.0 - ((elapsed - textDuration) / fadeDuration), 1.0);
  qreal imageOpacity = qBound(0.0, (elapsed - textDuration) / fadeDuration, 1.0);

  // Enable Antialiasing
  p.setRenderHints(QPainter::Antialiasing | QPainter::TextAntialiasing);

  // Configure the button
  auto &[profile_image, profile_text] = profile_data[personalityProfile];
  QRect rect(0, 0, width(), height() + 95);

  // Draw the profile text with the calculated opacity
  if (textOpacity > 0.0) {
    p.setOpacity(textOpacity);
    p.setFont(InterFont(40, QFont::Bold));
    p.setPen(Qt::white);
    p.drawText(rect, Qt::AlignCenter, profile_text);
  }

  // Draw the profile image with the calculated opacity
  if (imageOpacity > 0.0) {
    drawIcon(p, QPoint((btn_size / 2) * 1.25, btn_size / 2 + 95), profile_image, Qt::transparent, imageOpacity);
  }
}

void AnnotatedCameraWidget::drawStatusBar(QPainter &p) {
  p.save();

  // Variable declarations
  static QElapsedTimer timer;
  static QString lastShownStatus;

  QString newStatus;

  static bool displayStatusText = false;

  constexpr qreal fadeDuration = 1500.0;
  constexpr qreal textDuration = 5000.0;

  // Draw status bar
  QRect currentRect = rect();
  QRect statusBarRect(currentRect.left() - 1, currentRect.bottom() - 50, currentRect.width() + 2, 100);
  p.setBrush(QColor(0, 0, 0, 150));
  p.setOpacity(1.0);
  p.drawRoundedRect(statusBarRect, 30, 30);

  std::map<int, QString> conditionalStatusMap = {
    {0, "Conditional Experimental Mode ready"},
    {1, "Conditional Experimental overridden"},
    {2, "Experimental Mode manually activated"},
    {3, "Conditional Experimental overridden"},
    {4, "Experimental Mode manually activated"},
    {5, "Conditional Experimental overridden"},
    {6, "Experimental Mode manually activated"},
    {7, "Experimental Mode activated for" + (mapOpen ? " intersection" : QString(" upcoming intersection"))},
    {8, "Experimental Mode activated for" + (mapOpen ? " turn" : QString(" upcoming turn"))},
    {9, "Experimental Mode activated due to" + (mapOpen ? "SLC" : QString(" no speed limit set"))},
    {10, "Experimental Mode activated due to" + (mapOpen ? " speed" : " speed being less than " + QString::number(conditionalSpeedLead) + (is_metric ? " kph" : " mph"))},
    {11, "Experimental Mode activated due to" + (mapOpen ? " speed" : " speed being less than " + QString::number(conditionalSpeed) + (is_metric ? " kph" : " mph"))},
    {12, "Experimental Mode activated for slower lead"},
    {13, "Experimental Mode activated for turn" + (mapOpen ? "" : QString(" / lane change"))},
    {14, "Experimental Mode activated for curve"},
    {15, "Experimental Mode activated for stop" + (mapOpen ? "" : QString(" sign / stop light"))},
  };

  QString roadName = roadNameUI ? QString::fromStdString(paramsMemory.get("RoadName")) : QString();

  // Prefix the travel direction ("Heading Northeast on Main St") so it can be read off when calling someone.
  // Direction comes from the comma's own GPS/IMU, so it works even without offline map data.
  if (roadNameUI && uiState()->scene.bearing_valid) {
    static const char *dirs[] = {"North", "Northeast", "East", "Southeast", "South", "Southwest", "West", "Northwest"};
    double b = fmod(uiState()->scene.bearing_deg + 360.0, 360.0);
    QString heading = QString("Heading ") + dirs[int((b + 22.5) / 45.0) % 8];
    roadName = roadName.isEmpty() ? heading : heading + " on " + roadName;
  }

  // Update status text
  if (alwaysOnLateralActive) {
    newStatus = QString("Always On Lateral active") + (mapOpen ? "" : ". Press the \"Cruise Control\" button to disable");
  } else if (conditionalExperimental) {
    newStatus = conditionalStatusMap[status != STATUS_DISENGAGED ? conditionalStatus : 0];
  }

  // Smart Eco fork: the battery and miles left sit at the left end. Text stays centered on the screen when it fits beside
  // them, and moves over when it's too long.
  auto textArea = [&](const QString &text) {
    const int batteryW = uiState()->scene.eco_climate > 0 ? 780 : 470;   // room for "Heater on" too
    const bool tight = batteryShown() && QFontMetrics(InterFont(40, QFont::Bold)).horizontalAdvance(text) > statusBarRect.width() - 2 * batteryW;
    return tight ? statusBarRect.adjusted(batteryW, 0, -140, 0) : statusBarRect;
  };

  if (uiState()->scene.parking_brake) {   // Smart Eco fork: drawParkingBrake has the center while it's showing
    p.restore();
    return;
  }

  // Smart Eco fork: the Brake Clean / Auto-Tune line borrows this bar while it has something to say
  const QString note = uiState()->scene.bottom_note;
  if (!note.isEmpty()) {
    p.setFont(InterFont(40, QFont::Bold));
    p.setPen(Qt::white);
    p.setRenderHint(QPainter::TextAntialiasing);
    p.drawText(QRect(textArea(note).left(), currentRect.bottom() - 50, textArea(note).width(), 50), Qt::AlignCenter, note);
    p.restore();
    return;
  }

  // Append suffix to the status
  QString distanceSuffix = ". Long press the \"distance\" button to revert";
  QString lkasSuffix = ". Double press the \"LKAS\" button to revert";
  QString screenSuffix = ". Double tap the screen to revert";

  if (!alwaysOnLateralActive && !mapOpen && status != STATUS_DISENGAGED && !newStatus.isEmpty()) {
    if (conditionalStatus == 1 || conditionalStatus == 2) {
      newStatus += screenSuffix;
    } else if (conditionalStatus == 3 || conditionalStatus == 4) {
      newStatus += distanceSuffix;
    } else if (conditionalStatus == 5 || conditionalStatus == 6) {
      newStatus += lkasSuffix;
    }
  }

  // Check if status has changed or if the road name is empty
  if (newStatus != lastShownStatus || roadName.isEmpty()) {
    displayStatusText = true;
    lastShownStatus = newStatus;
    timer.restart();
  } else if (displayStatusText && timer.hasExpired(textDuration + fadeDuration)) {
    displayStatusText = false;
  }

  // Configure the text
  p.setFont(InterFont(40, QFont::Bold));
  p.setPen(Qt::white);
  p.setRenderHint(QPainter::TextAntialiasing);

  // Calculate text opacity
  static qreal roadNameOpacity;
  static qreal statusTextOpacity;
  int elapsed = timer.elapsed();
  if (displayStatusText) {
    statusTextOpacity = qBound(0.0, 1.0 - (elapsed - textDuration) / fadeDuration, 1.0);
    roadNameOpacity = 1.0 - statusTextOpacity;
  } else {
    roadNameOpacity = qBound(0.0, elapsed / fadeDuration, 1.0);
    statusTextOpacity = 0.0;
  }

  // Draw the status text
  p.setOpacity(statusTextOpacity);
  QRect textRect = p.fontMetrics().boundingRect(textArea(newStatus), Qt::AlignCenter | Qt::TextWordWrap, newStatus);
  textRect.moveBottom(statusBarRect.bottom() - 50);
  p.drawText(textRect, Qt::AlignCenter | Qt::TextWordWrap, newStatus);

  // Draw the road name with the calculated opacity
  if (!roadName.isEmpty()) {
    p.setOpacity(roadNameOpacity);
    textRect = p.fontMetrics().boundingRect(textArea(roadName), Qt::AlignCenter | Qt::TextWordWrap, roadName);
    textRect.moveBottom(statusBarRect.bottom() - 50);
    p.drawText(textRect, Qt::AlignCenter | Qt::TextWordWrap, roadName);
  }

  p.restore();
}

void AnnotatedCameraWidget::drawTurnSignals(QPainter &p) {
  // Declare the turn signal size
  constexpr int signalHeight = 480;
  constexpr int signalWidth = 360;

  // Enable Antialiasing
  p.setRenderHint(QPainter::Antialiasing);

  // Calculate the vertical position for the turn signals
  int baseYPosition = (height() - signalHeight) / 2 + (alwaysOnLateral || conditionalExperimental || roadNameUI ? 225 : 300);
  // Calculate the x-coordinates for the turn signals
  int leftSignalXPosition = 75 + width() - signalWidth - 300 * (blindSpotLeft ? 0 : animationFrameIndex);
  int rightSignalXPosition = -75 + 300 * (blindSpotRight ? 0 : animationFrameIndex);

  // Draw the turn signals
  if (animationFrameIndex < signalImgVector.size()) {
    auto drawSignal = [&](bool signalActivated, int xPosition, bool flip, bool blindspot) {
      if (signalActivated) {
        // Get the appropriate image from the signalImgVector
        int uniqueImages = signalImgVector.size() / 4;  // Each image has a regular, flipped, and two blindspot versions
        int index = (blindspot ? 2 * uniqueImages : 2 * animationFrameIndex % totalFrames) + (flip ? 1 : 0);
        QPixmap &signal = signalImgVector[index];
        p.drawPixmap(xPosition, baseYPosition, signalWidth, signalHeight, signal);
      }
    };

    // Display the animation based on which signal is activated
    drawSignal(turnSignalLeft, leftSignalXPosition, false, blindSpotLeft);
    drawSignal(turnSignalRight, rightSignalXPosition, true, blindSpotRight);
  }
}

// Smart Eco fork: Passing Boost - the car being passed sped up into the right blind spot mid-pass.
// Top: flashing red (same red as the blind-spot warning). Below: steady yellow telling the driver to floor it.
void AnnotatedCameraWidget::drawPassingAlert(QPainter &p) {
  p.save();
  const int bw = std::min(width() - 160, 1500);
  const int x0 = (width() - bw) / 2;
  const bool flash_on = (uiState()->sm->frame / (UI_FREQ / 4)) % 2 == 0;   // ~2 flashes a second

  const QRect red_r(x0, 40, bw, 170);
  p.setPen(Qt::NoPen);
  p.setBrush(flash_on ? QColor(0xC9, 0x22, 0x31) : QColor(0x5A, 0x12, 0x18));
  p.drawRoundedRect(red_r, 30, 30);
  p.setPen(Qt::white);
  p.setFont(InterFont(84, QFont::Bold));
  p.drawText(red_r, Qt::AlignCenter, tr("Car passing alongside"));

  const QRect yel_r(x0, height() - 230 - 260, bw, 230);
  p.setPen(Qt::NoPen);
  p.setBrush(QColor(0xDA, 0xA5, 0x20));
  p.drawRoundedRect(yel_r, 30, 30);
  p.setPen(Qt::black);
  p.setFont(InterFont(84, QFont::Bold));
  p.drawText(yel_r.adjusted(0, 20, 0, -100), Qt::AlignCenter, tr("Manually press the accelerator"));
  p.setFont(InterFont(60, QFont::DemiBold));
  p.drawText(yel_r.adjusted(0, 120, 0, -10), Qt::AlignCenter, tr("for maximum acceleration and power"));
  p.restore();
}

// Smart Eco fork: soft amber banner with a turn-signal-green arrow pointing the way the signal is blinking
// Smart Eco fork: driver reminder banners sit across the top of the screen
static constexpr int REMINDER_TOP = 25;
static constexpr int REMINDER_H = 240;

void AnnotatedCameraWidget::drawTurnSignalReminder(QPainter &p) {
  const auto cs = (*uiState()->sm)["carState"].getCarState();
  const bool right = cs.getRightBlinker() && !cs.getLeftBlinker();
  p.save();
  // Dec 18: big, across the very top of the screen (over the speed) so openpilot's own alerts at the bottom stay readable
  const int bw = std::min(width() - 160, 1700);
  const QRect r((width() - bw) / 2, REMINDER_TOP, bw, REMINDER_H);
  p.setPen(Qt::NoPen);
  p.setBrush(QColor(0xE0, 0x9A, 0x3A));
  p.drawRoundedRect(r, 40, 40);

  // arrow, outlined so the green reads on amber
  const int ax = right ? r.right() - 130 : r.left() + 130;
  const int ay = r.center().y();
  const int d = right ? 1 : -1;
  QPolygon arrow;
  arrow << QPoint(ax + d * 55, ay) << QPoint(ax, ay - 50) << QPoint(ax, ay - 22) << QPoint(ax - d * 50, ay - 22)
        << QPoint(ax - d * 50, ay + 22) << QPoint(ax, ay + 22) << QPoint(ax, ay + 50);
  // flashes like the dash arrow: ~0.4 s on, ~0.4 s off (frame-based, 20 Hz UI)
  const bool lit = ((uiState()->sm->frame / 8) % 2) == 0;
  p.setPen(QPen(QColor(0x1E, 0x1E, 0x1E), 5, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
  p.setBrush(lit ? QColor(0x2E, 0xD1, 0x4A) : QColor(0x8A, 0x5C, 0x22));
  p.drawPolygon(arrow);

  p.setPen(QColor(0x1E, 0x1E, 0x1E));
  p.setFont(InterFont(95, QFont::Bold));
  p.drawText(r.adjusted(right ? 0 : 140, 0, right ? -140 : 0, 0), Qt::AlignCenter, tr("Turn signal is still on"));
  p.restore();
}

// Smart Eco fork: High Beam Reminder banner (5 s, from controls). Blue like the dash high-beam light; sits above the
// turn signal banner so both can show at once.
void AnnotatedCameraWidget::drawHighBeamReminder(QPainter &p) {
  p.save();
  // Dec 18: big, across the very top of the screen (over the speed); below the turn signal banner if both show
  const int bw = std::min(width() - 160, 1700);
  const int top = REMINDER_TOP + (scene.turn_signal_still_on && !scene.passing_alongside ? REMINDER_H + 20 : 0);
  const QRect r((width() - bw) / 2, top, bw, REMINDER_H);
  p.setPen(Qt::NoPen);
  p.setBrush(QColor(0x2F, 0x6F, 0xDB, 235));
  p.drawRoundedRect(r, 40, 40);
  p.setPen(Qt::white);
  const int kind = scene.high_beam_reminder;
  if (kind == 1) {
    p.setFont(InterFont(95, QFont::Bold));
    p.drawText(r, Qt::AlignCenter, tr("High beams on"));
  } else {
    // two lines: short headline, then the ask in smaller type
    const QRect top_line(r.x(), r.y() + 22, r.width(), 110);
    const QRect bottom_line(r.x() + 30, r.y() + 135, r.width() - 60, 80);
    p.setFont(InterFont(85, QFont::Bold));
    p.drawText(top_line, Qt::AlignCenter, kind == 3 ? tr("Vehicle ahead · High beams on") : tr("High beams on"));
    p.setFont(InterFont(52, QFont::Medium));
    p.drawText(bottom_line, Qt::AlignCenter, kind == 3 ? tr("Please use automatic high beams to avoid blinding other drivers")
                                                       : tr("Please use automatic high beams"));
  }
  p.restore();
}

// Smart Eco fork: Seatbelt Watch - red banner across the top, the seat line flashing, until the belt clicks in.
// Styles: 0 What are you doing, 1 Skynet (top banner); 2 Bored, 3 Flight, 4 Airplane, 5 Fifth Element, 6 Pull Over
// (whole screen, until buckled).

static QFont fitFont(const QString &txt, int size, QFont::Weight weight, int max_w) {
  InterFont f(size, weight);
  while (size > 30 && QFontMetrics(f).horizontalAdvance(txt) > max_w) {
    size -= 4;
    f = InterFont(size, weight);
  }
  return f;
}

// a seatbelt buckle drawn in a 300 x 56 box: tongue from the left, latch from the right, k = 0 apart .. 1 latched
static void drawBuckle(QPainter &p, const QRect &box, double k, bool latched) {
  p.save();
  p.setClipRect(box);
  const double s = std::min(box.width() / 300.0, box.height() / 56.0);
  p.translate(box.center().x() - 150 * s, box.center().y() - 28 * s);
  p.scale(s, s);
  p.setPen(Qt::NoPen);
  const double d = k * 30.0;

  auto webbing = [&](double x0, double x1) {
    p.setPen(Qt::NoPen);
    p.setBrush(QColor(0x3C, 0x3C, 0x3C));
    p.drawRect(QRectF(x0, 20, x1 - x0, 16));
    p.setPen(QPen(QColor(0x2C, 0x2C, 0x2C), 1));
    for (int y : {24, 28, 32}) p.drawLine(QPointF(x0, y), QPointF(x1, y));
    p.setPen(Qt::NoPen);
  };

  // left half: webbing + metal tongue
  p.save();
  p.translate(43 + d, 0);
  webbing(-200, 30);
  p.setBrush(QColor(0x5E, 0x5E, 0x5E));
  p.drawRect(QRectF(30, 16, 14, 24));
  QPainterPath tongue;
  tongue.moveTo(44, 18); tongue.lineTo(66, 18); tongue.quadTo(72, 18, 74, 22); tongue.lineTo(78, 28);
  tongue.lineTo(74, 34); tongue.quadTo(72, 38, 66, 38); tongue.lineTo(44, 38); tongue.closeSubpath();
  p.setBrush(QColor(0xC9, 0xCC, 0xD0));
  p.drawPath(tongue);
  QPainterPath shine;
  shine.moveTo(44, 18); shine.lineTo(66, 18); shine.quadTo(72, 18, 74, 22); shine.lineTo(76, 25); shine.lineTo(44, 25);
  shine.closeSubpath();
  p.setBrush(QColor(0xE6, 0xE8, 0xEA));
  p.drawPath(shine);
  p.setBrush(QColor(0x5E, 0x5E, 0x5E));
  p.drawRoundedRect(QRectF(52, 24, 12, 8), 2, 2);
  p.restore();

  // right half: webbing + latch with the PRESS button
  p.save();
  p.translate(-45 - d, 0);
  webbing(270, 500);
  p.setBrush(QColor(0x1F, 0x1F, 0x1F));
  p.drawRoundedRect(QRectF(206, 10, 66, 36), 8, 8);
  p.setBrush(QColor(0x2C, 0x2C, 0x2C));
  p.drawRoundedRect(QRectF(206, 10, 66, 10), 5, 5);
  p.setBrush(QColor(0x0B, 0x0B, 0x0B));
  p.drawRect(QRectF(206, 21, 6, 14));
  p.setBrush(latched ? QColor(0x63, 0x99, 0x22) : QColor(0xC6, 0x28, 0x28));
  p.drawRoundedRect(QRectF(226, 18, 34, 20), 4, 4);
  p.setPen(QColor(0xFC, 0xEB, 0xEB));
  p.setFont(InterFont(8, QFont::Bold));
  p.drawText(QRectF(226, 18, 34, 20), Qt::AlignCenter, "PRESS");
  p.restore();
  p.restore();
}

void AnnotatedCameraWidget::drawSeatbeltWatch(QPainter &p) {
  static QElapsedTimer sb_clock;
  if (!sb_clock.isValid()) sb_clock.start();
  const qint64 ms = sb_clock.elapsed();
  const bool lit = (ms / 500) % 2 == 0;
  const bool drv = scene.seatbelt_seats.contains('D'), pas = scene.seatbelt_seats.contains('P');
  const int style = scene.seatbelt_style;

  QString headline;
  QString seat;
  const QString who = drv && pas ? tr("DRIVER & PASSENGER SEATBELTS") : (drv ? tr("DRIVER SEATBELT") : tr("PASSENGER SEATBELT"));
  if (style == 1) {
    headline = tr("Skynet has become self-aware");
    seat = who + " " + tr("UNBUCKLED");
  } else if (style == 2) {
    headline = tr("Oh good, this again") + QString((ms / 1000) % 7, '.');   // one more dot each second, up to six
    seat = who + " " + tr("UNBUCKLED");
  } else if (style == 3) {
    headline = tr("The captain has turned on the fasten seatbelt sign.");
    seat = drv && pas ? tr("EVERYONE, PLEASE FASTEN YOUR SEATBELTS")
                      : (drv ? tr("DRIVER") : tr("PASSENGER")) + tr(", PLEASE FASTEN YOUR SEATBELT");
  } else if (style == 4) {
    headline = drv && pas ? tr("Surely you two can't be serious?")
                          : tr("Surely you can't be serious, %1?").arg(drv ? scene.seatbelt_driver_name : scene.seatbelt_passenger_name);
    seat = who + " " + tr("UNBUCKLED");
  } else if (style == 5) {
    headline = tr("Seat. Belt. Seatbelt!");
    seat = drv && pas ? tr("EVERYONE, PLEASE FASTEN YOUR SEATBELTS")
                      : (drv ? tr("DRIVER") : tr("PASSENGER")) + tr(", PLEASE FASTEN YOUR SEATBELT");
  } else if (style == 6) {
    headline = tr("Seatbelt unbuckled.");   // just words: the comma never pulls over
    seat = who + " " + tr("UNBUCKLED");
  } else {
    headline = drv && pas ? tr("What are you two doing?")
                          : tr("What are you doing, %1?").arg(drv ? scene.seatbelt_driver_name : scene.seatbelt_passenger_name);
    seat = who + " " + tr("UNPLUGGED");
  }

  p.save();
  if (style >= 2) {
    // Bored / Flight: the whole screen goes red until the belt clicks in (openpilot's own alerts still draw on top)
    const QRect r = rect();
    const int text_w = r.width() - 160;
    p.fillRect(r, QColor(0xA3, 0x2D, 0x2D));
    p.setPen(Qt::white);
    int seat_y;
    if (style == 6) {
      p.setFont(fitFont(headline, 150, QFont::Bold, text_w));
      p.drawText(QRect(r.x() + 80, r.y() + r.height() * 16 / 100, text_w, 200), Qt::AlignCenter, headline);
      const QString sub = tr("Self-driving disabled. Pulling over until seatbelt is buckled.");
      p.setFont(fitFont(sub, 80, QFont::Bold, text_w));
      p.drawText(QRect(r.x() + 80, r.y() + r.height() * 40 / 100, text_w, 140), Qt::AlignCenter, sub);
      seat_y = r.y() + r.height() * 64 / 100;
    } else if (style == 4 || style == 5) {
      p.setFont(fitFont(headline, 140, QFont::Bold, text_w));
      p.drawText(QRect(r.x() + 80, r.y() + r.height() * 26 / 100, text_w, 220), Qt::AlignCenter, headline);
      seat_y = r.y() + r.height() * 58 / 100;
    } else if (style == 2) {
      const QString full = tr("Oh good, this again......");
      p.setFont(fitFont(full, 150, QFont::Bold, text_w));
      const int base_w = QFontMetrics(p.font()).horizontalAdvance(full);
      p.drawText(QRect(r.x() + (r.width() - base_w) / 2, r.y() + r.height() * 26 / 100, base_w + 20, 220),
                 Qt::AlignLeft | Qt::AlignVCenter, headline);   // the words stay still while the dots tick in
      seat_y = r.y() + r.height() * 58 / 100;
    } else {
      p.setFont(fitFont(headline, 110, QFont::Bold, text_w));
      p.drawText(QRect(r.x() + 80, r.y() + r.height() * 12 / 100, text_w, 180), Qt::AlignCenter, headline);
      // buckle: slides together (0.92 s), holds latched (0.5 s), backs out (0.42 s)
      const double c = (ms % 1840) / 1840.0 * 110.0;
      const double k = c < 55 ? (1 - std::cos(M_PI * c / 55)) / 2 : (c < 85 ? 1.0 : 1.0 - (c - 85) / 25);
      drawBuckle(p, QRect(r.x() + r.width() / 10, r.y() + r.height() * 34 / 100, r.width() * 8 / 10, r.height() * 30 / 100),
                 k, c >= 55 && c < 85);
      seat_y = r.y() + r.height() * 70 / 100;
    }
    p.setPen(lit ? QColor(Qt::white) : QColor(255, 255, 255, 60));
    p.setFont(fitFont(seat, 90, QFont::Bold, text_w));
    p.drawText(QRect(r.x() + 80, seat_y, text_w, 160), Qt::AlignCenter, seat);
    p.restore();
    return;
  }

  const int bw = std::min(width() - 160, 1700);
  const QRect r((width() - bw) / 2, REMINDER_TOP, bw, REMINDER_H);
  const int text_w = r.width() - 60;
  p.setPen(Qt::NoPen);
  p.setBrush(QColor(0xA3, 0x2D, 0x2D, 240));
  p.drawRoundedRect(r, 40, 40);
  p.setPen(Qt::white);
  p.setFont(fitFont(headline, 80, QFont::Bold, text_w));
  p.drawText(QRect(r.x() + 30, r.y() + 22, text_w, 110), Qt::AlignCenter, headline);
  p.setPen(lit ? QColor(Qt::white) : QColor(255, 255, 255, 60));
  p.setFont(fitFont(seat, 56, QFont::Bold, text_w));
  p.drawText(QRect(r.x() + 30, r.y() + 135, text_w, 80), Qt::AlignCenter, seat);
  p.restore();
}

// Smart Eco fork: Move Over / Ghost Lane countdown - a slim strip across the top (it stays up for the whole hold, so it's half the
// height of the reminder banners). Below any reminder banners that are showing.
void AnnotatedCameraWidget::drawLaneHold(QPainter &p) {
  const int state = scene.lane_hold_state;
  if (state >= 3) return;   // Ghost Lane: no strip, the dashed ghost lines on the road say it's working (Dec 21)
  const bool left = scene.lane_hold_offset > 0;
  const int secs = (int)std::ceil(std::max(scene.lane_hold_left, 0.0f));
  int top = REMINDER_TOP;
  if (!scene.seatbelt_seats.isEmpty()) {
    top += REMINDER_H + 20;
  } else {
    if (scene.turn_signal_still_on && !scene.passing_alongside) top += REMINDER_H + 20;
    if (scene.high_beam_reminder != 0 && !scene.passing_alongside) top += REMINDER_H + 20;
  }
  p.save();
  const int bw = std::min(width() - 400, 1100);
  const QRect r((width() - bw) / 2, top, bw, 120);
  const QString arrow = left ? "\u25C0" : "\u25B6";
  QString text;
  const bool ready = state == 1 && scene.lane_hold_steady_line == 1;   // letting go now holds the spot
  if (ready) {
    text = QString("%1  %2").arg(arrow).arg(tr("Move over: let go to hold"));
  } else if (state == 1) {
    text = QString("%1  %2 %3\u2026").arg(arrow).arg(tr("Move over in")).arg(std::max(secs, 1));
  } else if (state == 2) {
    text = QString("%1  %2 \u00B7 %3 s").arg(arrow).arg(tr("Move over, holding")).arg(secs);
  } else {
    text = QString("%1 \u00B7 %2 s").arg(tr("Ghost lane")).arg(std::max(secs, 1));
  }
  // Move Over takes the day or night theme color: lime by day, electric blue at night (Stephen, Jan 1 2027)
  const QColor themed = scene.night_mode ? QColor(ELECTRIC_BLUE.red(), ELECTRIC_BLUE.green(), ELECTRIC_BLUE.blue()) : QColor(0x4F, 0x86, 0x17);
  const QColor fill = state <= 2 ? themed : QColor(0x4A, 0x5A, 0x6E);
  if (state == 1) {   // not holding yet: faded strip with a dashed edge
    QPen dash(QColor(0xE6, 0xF2, 0xFF, 200), 4, Qt::DashLine);
    p.setPen(dash);
    p.setBrush(QColor(fill.red(), fill.green(), fill.blue(), 140));
  } else {            // holding: solid
    p.setPen(Qt::NoPen);
    p.setBrush(QColor(fill.red(), fill.green(), fill.blue(), 235));
  }
  p.drawRoundedRect(r, 28, 28);
  p.setPen(Qt::white);
  p.setFont(InterFont(66, QFont::DemiBold));
  p.drawText(r, Qt::AlignCenter, text);
  p.restore();
}
