#include "libyuv.h"

#include "selfdrive/frogpilot/screenrecorder/screenrecorder.h"
#include "selfdrive/ui/qt/util.h"

static long long milliseconds() {
  struct timespec t;
  clock_gettime(CLOCK_REALTIME, &t);
  return static_cast<long long>(t.tv_sec * 1000.0 + t.tv_nsec * 1e-6);
}

ScreenRecorder::ScreenRecorder(QWidget *parent) : QPushButton(parent), image_queue(30), recording(false), started(0), frame(0) {
  setFixedSize(192 / 2 + 25, 192 / 2);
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
  // Smart Eco fork: the record button is a frog eye - red-eyed tree frog by day, blue poison dart frog at night.
  // While recording, the outer ring flashes white/black like before.
  QPainter p(this);
  p.setRenderHint(QPainter::Antialiasing);

  const bool night = uiState()->scene.night_mode;
  const QRectF full(0, 0, 192 / 2, 192 / 2);
  const QPointF c = full.center();
  const qreal R = full.width() / 2.0;

  // dark button base
  p.setPen(Qt::NoPen);
  p.setBrush(QColor(20, 20, 20, 230));
  p.drawEllipse(full);

  // ring: gold (day) / electric blue skin (night); flashes while recording
  const QColor ring = recording ? recording_color : (night ? QColor(0x1F, 0x6B, 0xFF) : QColor(0xE8, 0xC1, 0x3A));
  p.setBrush(ring);
  p.drawEllipse(c, R * 0.84, R * 0.84);

  const qreal ri = R * 0.68;  // eye radius
  if (!night) {
    // red iris, brighter in the middle
    QRadialGradient iris(c, ri);
    iris.setColorAt(0.0, QColor(255, 60, 40));
    iris.setColorAt(0.75, QColor(200, 20, 15));
    iris.setColorAt(1.0, QColor(120, 0, 0));
    p.setBrush(iris);
    p.drawEllipse(c, ri, ri);
    // vertical slit pupil
    p.setBrush(QColor(5, 5, 5));
    p.drawEllipse(c, ri * 0.20, ri * 0.82);
  } else {
    // big glossy black eye
    QRadialGradient eye(c, ri);
    eye.setColorAt(0.0, QColor(36, 36, 44));
    eye.setColorAt(0.7, QColor(10, 10, 14));
    eye.setColorAt(1.0, QColor(2, 2, 4));
    p.setBrush(eye);
    p.drawEllipse(c, ri, ri);
  }
  // glints
  p.setBrush(QColor(255, 255, 255, 230));
  p.drawEllipse(QPointF(c.x() - ri * 0.42, c.y() - ri * 0.48), ri * 0.20, ri * 0.13);
  p.setBrush(QColor(255, 255, 255, 140));
  p.drawEllipse(QPointF(c.x() + ri * 0.40, c.y() + ri * 0.42), ri * 0.07, ri * 0.07);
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
