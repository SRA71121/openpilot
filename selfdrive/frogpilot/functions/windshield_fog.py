"""
Smart Eco fork: windshield view check (Dec 2026).

Fog on the glass (or thick fog outside) makes the road camera's picture soft and washed out: almost no sharp
edges, and the darkest parts of the picture lifted to a grey haze. Tuned on Stephen's Dec 7 drive (windshield
fully fogged for the first ~2.5 minutes, then clear) and checked against 7 other drives, day and night:
  - fogged:            edges 1.0-1.7, dark floor 28-34
  - dark roads/parked: edges can be just as low, but the dark floor stays at the camera's black (~24-26)
  - day and lit roads: edges 2.3 and up
Uses the road camera thumbnail (one every 5 s). It must look fogged 3 thumbnails in a row (~15 s) to turn on,
and clear 2 in a row (~10 s) to turn off, so a single odd frame can't trigger it.
"""
EDGE_MAX = 1.85   # average edge strength at or below this = soft picture
FLOOR_MIN = 28    # 2nd-percentile brightness at or above this = hazy (not just dark)
ON_COUNT = 3
OFF_COUNT = 2


def view_score(img):
  """img: PIL image. Returns (edge, floor) over the middle 70% of the picture (sky and hood trimmed)."""
  from PIL import ImageFilter
  g = img.convert('L')
  g = g.crop((0, int(g.height * 0.15), g.width, int(g.height * 0.85)))
  edges = g.filter(ImageFilter.FIND_EDGES)
  e_hist = edges.histogram()
  n = sum(e_hist)
  edge = sum(i * c for i, c in enumerate(e_hist)) / max(n, 1)
  hist = g.histogram()
  target, run, floor = n * 0.02, 0, 0
  for i, c in enumerate(hist):
    run += c
    if run > target:
      floor = i
      break
  return edge, floor


def mean_brightness(img) -> float:
  """Average brightness 0-255 (day/night check for the haze trend)."""
  from PIL import ImageStat
  return ImageStat.Stat(img.convert("L")).mean[0]


def looks_fogged(edge: float, floor: int) -> bool:
  return edge <= EDGE_MAX and floor >= FLOOR_MIN


class FogCheck:
  def __init__(self):
    self.fogged = False
    self.on_n = 0
    self.off_n = 0
    self.first = True

  def update(self, edge: float, floor: int) -> bool:
    if self.first:          # the very first thumbnail after startup is often a black frame
      self.first = False
      return self.fogged
    if looks_fogged(edge, floor):
      self.on_n += 1
      self.off_n = 0
      if self.on_n >= ON_COUNT:
        self.fogged = True
    else:
      self.off_n += 1
      self.on_n = 0
      if self.off_n >= OFF_COUNT:
        self.fogged = False
    return self.fogged
