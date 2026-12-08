#include "libyuv.h"

#include "selfdrive/frogpilot/screenrecorder/screenrecorder.h"
#include "selfdrive/ui/qt/util.h"

static constexpr int BTN_SIZE = 144;  // Smart Eco fork: was 96

static long long milliseconds() {
  struct timespec t;
  clock_gettime(CLOCK_REALTIME, &t);
  return static_cast<long long>(t.tv_sec * 1000.0 + t.tv_nsec * 1e-6);
}

ScreenRecorder::ScreenRecorder(QWidget *parent) : QPushButton(parent), image_queue(30), recording(false), started(0), frame(0) {
  setFixedSize(BTN_SIZE + 25, BTN_SIZE);  // Smart Eco fork: 50% bigger so it's easy to hit with a finger
  setFocusPolicy(Qt::NoFocus);

  screen_height = 1080;
  screen_width = 2160;
  recording_height = 720;
  recording_width = (screen_width * recording_height) / screen_height + (recording_width % 2);

  rgb_scale_buffer = std::make_unique<uint8_t[]>(recording_width * recording_height * 4);

  connect(this, &QPushButton::released, this, &ScreenRecorder::toggle);

  initializeEncoder();
}

void ScreenRecorder::initializeEncoder() {
  const std::string path = "/data/media/0/videos";
  encoder = std::make_unique<OmxEncoder>(path.c_str(), recording_width, recording_height, 60, 2 * 1024 * 1024, false, false);
}

ScreenRecorder::~ScreenRecorder() {
  stop();
}

void ScreenRecorder::applyColor() {
  if (frame % (UI_FREQ / 2) == 0) {
    recording_color = (frame % UI_FREQ < (UI_FREQ / 2)) ? QColor::fromRgbF(1, 1, 1, 1) : QColor::fromRgbF(0, 0, 0, 1);
    update();
  }
}

void ScreenRecorder::paintEvent(QPaintEvent *event) {
  // Smart Eco fork: the record button is a frog eye - red eye by day, teal eye in a blue ring at night (both oval pupils).
  // While recording, the outer ring flashes white/black like before.
  QPainter p(this);
  p.setRenderHint(QPainter::Antialiasing);

  const bool night = uiState()->scene.night_mode;
  const QRectF full(0, 0, BTN_SIZE, BTN_SIZE);
  const QPointF c = full.center();
  const qreal R = full.width() / 2.0;
  qreal ri;  // eye radius

  p.setPen(Qt::NoPen);
  if (!night) {
    // just the red eye, no ring - like the real red-eyed tree frog
    ri = R * 0.97;
    QRadialGradient iris(c, ri);
    iris.setColorAt(0.0, QColor(255, 60, 40));
    iris.setColorAt(0.75, QColor(200, 20, 15));
    iris.setColorAt(1.0, QColor(120, 0, 0));
    p.setBrush(iris);
    p.drawEllipse(c, ri, ri);
    // wide oval pupil (a thin slit read as a snake eye)
    p.setBrush(QColor(5, 5, 5));
    p.drawEllipse(c, ri * 0.42, ri * 0.70);
    // while recording, a thin edge flashes so you can still tell
    if (recording) {
      p.setBrush(Qt::NoBrush);
      p.setPen(QPen(recording_color, 7));
      p.drawEllipse(c, R - 4, R - 4);
      p.setPen(Qt::NoPen);
    }
  } else {
    // dark base, electric blue ring (flashes while recording), big glossy black eye
    p.setBrush(QColor(20, 20, 20, 230));
    p.drawEllipse(full);
    p.setBrush(recording ? recording_color : QColor(0x1F, 0x6B, 0xFF));
    p.drawEllipse(c, R * 0.84, R * 0.84);
    ri = R * 0.68;
    QRadialGradient eye(c, ri);  // teal eye with the same wide oval pupil as the day eye
    eye.setColorAt(0.0, QColor(40, 150, 170));
    eye.setColorAt(0.75, QColor(15, 90, 110));
    eye.setColorAt(1.0, QColor(4, 35, 45));
    p.setBrush(eye);
    p.drawEllipse(c, ri, ri);
    p.setBrush(QColor(3, 3, 5));
    p.drawEllipse(c, ri * 0.42, ri * 0.70);
  }
  // glints
  p.setBrush(QColor(255, 255, 255, 230));
  p.drawEllipse(QPointF(c.x() - ri * 0.42, c.y() - ri * 0.48), ri * 0.20, ri * 0.13);
  p.setBrush(QColor(255, 255, 255, 140));
  p.drawEllipse(QPointF(c.x() + ri * 0.40, c.y() + ri * 0.42), ri * 0.07, ri * 0.07);

  // eyelid (blink): slides up from the bottom. Day: see-through gold-veined membrane like the red-eyed tree frog.
  // Night: dark blue lid to match the dart frog.
  if (lid > 0.01f) {
    QPainterPath eyeClip;
    eyeClip.addEllipse(c, ri, ri);
    p.save();
    p.setClipPath(eyeClip);
    const qreal top = c.y() + ri - lid * ri * 2.1;
    const QRectF lidRect(c.x() - ri * 1.4, top, ri * 2.8, ri * 2.4);
    p.setPen(Qt::NoPen);
    if (!night) {
      p.setBrush(QColor(236, 206, 120, 165));
      p.drawEllipse(lidRect);
      QPainterPath lidClip;
      lidClip.addEllipse(lidRect);
      p.setClipPath(lidClip, Qt::IntersectClip);
      p.setPen(QPen(QColor(196, 150, 40, 200), 2.0));
      p.setBrush(Qt::NoBrush);
      for (int k = -3; k <= 3; k++) {  // fine veins
        QPainterPath vein;
        const qreal vx = c.x() + k * ri * 0.28;
        vein.moveTo(vx, c.y() + ri);
        vein.cubicTo(vx + ri * 0.15, c.y() + ri * 0.3, vx - ri * 0.15, c.y() - ri * 0.3, vx + k * ri * 0.05, c.y() - ri);
        p.drawPath(vein);
      }
    } else {
      p.setBrush(QColor(14, 30, 72, 238));
      p.drawEllipse(lidRect);
    }
    p.restore();
  }
}

void ScreenRecorder::openEncoder(const char *filename) {
  encoder->encoder_open(filename);
}

void ScreenRecorder::closeEncoder() {
  if (encoder) {
    encoder->encoder_close();
  }
}

void ScreenRecorder::toggle() {
  if (!recording) {
    start();
  } else {
    stop();
  }
}

void ScreenRecorder::start() {
  if (recording) return;

  char filename[64];
  const time_t t = time(NULL);
  const struct tm tm = *localtime(&t);
  snprintf(filename, sizeof(filename), "%04d%02d%02d-%02d%02d%02d.mp4",
           tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday,
           tm.tm_hour, tm.tm_min, tm.tm_sec);

  recording = true;
  frame = 0;
  QWidget *widget = this;
  while (widget->parentWidget() != nullptr) {
    widget = widget->parentWidget();
  }
  rootWidget = widget;
  openEncoder(filename);
  encoding_thread = std::thread(&ScreenRecorder::encoding_thread_func, this);

  update();
  started = milliseconds();
}

void ScreenRecorder::encoding_thread_func() {
  const uint64_t start_time = nanos_since_boot();
  while (recording && encoder) {
    QImage popImage;
    if (image_queue.pop_wait_for(popImage, std::chrono::milliseconds(10))) {
      const QImage image = popImage.convertToFormat(QImage::Format_RGBA8888);
      libyuv::ARGBScale(image.bits(), image.width() * 4,
                        image.width(), image.height(),
                        rgb_scale_buffer.get(), recording_width * 4,
                        recording_width, recording_height,
                        libyuv::kFilterLinear);
      encoder->encode_frame_rgba(rgb_scale_buffer.get(), recording_width, recording_height,
                                 static_cast<uint64_t>(nanos_since_boot() - start_time));
    }
  }
}

void ScreenRecorder::stop() {
  if (!recording) return;

  recording = false;
  update();

  if (encoding_thread.joinable()) {
    encoding_thread.join();
  }
  closeEncoder();
  image_queue.clear();
}

void ScreenRecorder::update_screen() {
  if (uiState()->scene.night_mode != last_night_mode) {  // repaint the eye when day/night switches
    last_night_mode = uiState()->scene.night_mode;
    update();
  }

  // Smart Eco fork: blink every 20-30 s at random, like a real frog (they rarely blink). ~0.45 s, lid up then down.
  {
    constexpr int BLINK_MS = 450;
    const long long now = milliseconds();
    if (next_blink_ms == 0) next_blink_ms = now + 20000 + rand() % 10001;
    if (blink_start_ms < 0 && now >= next_blink_ms && isVisible()) {
      blink_start_ms = now;
    }
    if (blink_start_ms >= 0) {
      const float t = float(now - blink_start_ms) / BLINK_MS;
      if (t >= 1.0f) {
        lid = 0.0f;
        blink_start_ms = -1;
        next_blink_ms = now + 20000 + rand() % 10001;
      } else {
        lid = std::sin(float(M_PI) * t);  // 0 -> closed -> 0
      }
      update();
    }
  }
  if (!uiState()->scene.started) {
    if (recording) {
      stop();
    }
    return;
  }
  if (!recording) return;

  if (milliseconds() - started > 1000 * 60 * 3) {
    stop();
    start();
    return;
  }

  applyColor();
  if (rootWidget != nullptr) {
    const QPixmap pixmap = rootWidget->grab();
    image_queue.push(pixmap.toImage());
  }
  frame++;
}
