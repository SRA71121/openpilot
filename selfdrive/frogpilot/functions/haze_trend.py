"""
Smart Eco fork: slow windshield-haze trend (pure logic, no openpilot imports).

fogd already scores each road-camera thumbnail for sharpness (edge strength). Haze on the glass builds
up over weeks, so this keeps one number per day: the median sharpness of daytime frames while driving.
Night frames are skipped (headlights and darkness change the score far more than haze does), and so are
frames the fog check already calls obstructed.

  normal  = upper quartile of the daily scores in the last 90 days (needs 14+ days), so slow haze can't drag it down
  recent  = median of the last 7 days with enough frames, counting only days since the last cleaning
  hazy    = recent below HAZY_RATIO x normal; clears at CLEAR_RATIO x normal, or when marked cleaned

Deliberately conservative: on Stephen's Dec 2026 drives the daytime score swung from ~5.5 to ~11 between
days (sun vs overcast, road, time of day), so only a large drop that lasts a week counts. Tune from his data.

Storage: /data/smart_eco/haze.json  {"days": {"YYYY-MM-DD": [median_edge, frames]}, "cleaned": "YYYY-MM-DD"|null,
                                     "hazy": bool}
"""
import json
import os
from typing import Dict, List, Optional

DATA_PATH = "/data/smart_eco/haze.json"

DAY_BRIGHTNESS = 70        # mean thumbnail brightness (0-255) at or above this = daytime frame
MIN_FRAMES = 200           # a day counts once it has this many daytime frames (~17 min of driving)
MAX_FRAMES_KEPT = 1500     # per day, for the running median
BASELINE_DAYS = 90
MIN_BASELINE_DAYS = 14
RECENT_DAYS = 7
HAZY_RATIO = 0.70
CLEAR_RATIO = 0.85
KEEP_DAYS = 120


def _median(xs: List[float]) -> float:
  s = sorted(xs)
  n = len(s)
  return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _pct(xs: List[float], p: float) -> float:
  s = sorted(xs)
  return s[min(len(s) - 1, int(round(p * (len(s) - 1))))]


class HazeTrend:
  def __init__(self, d: Optional[dict] = None):
    d = d or {}
    self.days: Dict[str, list] = d.get("days") or {}
    self.cleaned: Optional[str] = d.get("cleaned")
    self.hazy: bool = bool(d.get("hazy", False))
    self._today: Optional[str] = None
    self._frames: List[float] = []

  def add(self, day: str, edge: float, brightness: float, fogged: bool) -> None:
    """One road-camera frame while driving."""
    if day != self._today:
      self._today, self._frames = day, []
      if day in self.days:                      # keep counting a day the comma restarted in
        self._frames = [self.days[day][0]] * min(self.days[day][1], MAX_FRAMES_KEPT)
    if fogged or brightness < DAY_BRIGHTNESS:
      return
    self._frames.append(edge)
    if len(self._frames) > MAX_FRAMES_KEPT:
      self._frames = self._frames[-MAX_FRAMES_KEPT:]
    self.days[day] = [round(_median(self._frames), 4), len(self._frames)]

  def mark_cleaned(self, day: str) -> None:
    self.cleaned = day
    self.hazy = False

  def evaluate(self) -> bool:
    """Update and return the hazy flag."""
    good = sorted((k, v[0]) for k, v in self.days.items() if v[1] >= MIN_FRAMES)
    base = [v for _, v in good[-BASELINE_DAYS:]]
    recent = [v for k, v in good if self.cleaned is None or k > self.cleaned][-RECENT_DAYS:]
    if len(base) < MIN_BASELINE_DAYS or len(recent) < RECENT_DAYS:
      return self.hazy if len(base) >= MIN_BASELINE_DAYS else False
    normal, now = _pct(base, 0.75), _median(recent)
    if not self.hazy and now < HAZY_RATIO * normal:
      self.hazy = True
    elif self.hazy and now >= CLEAR_RATIO * normal:
      self.hazy = False
    return self.hazy

  def prune(self) -> None:
    for k in sorted(self.days)[:-KEEP_DAYS]:
      del self.days[k]

  def to_dict(self) -> dict:
    return {"days": self.days, "cleaned": self.cleaned, "hazy": self.hazy}

  def save(self, path: str = DATA_PATH) -> None:
    self.prune()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
      json.dump(self.to_dict(), f)
    os.replace(tmp, path)

  @classmethod
  def load(cls, path: str = DATA_PATH) -> "HazeTrend":
    try:
      with open(path) as f:
        return cls(json.load(f))
    except (OSError, ValueError, TypeError, AttributeError):
      return cls()
