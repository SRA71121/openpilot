import json
import math
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import auto_tune as at  # noqa: E402
import smart_eco as se  # noqa: E402

DT = 0.05
MASS = 1740.0
WINTER = se.seasonal_bands("winter")


class Drive:
  """A car with known drag, on hills, with a comma that's mounted a little crooked."""
  def __init__(self, crr=0.0115, cda=0.70, rho=1.08, tilt=0.006, hills=0.012, seed=1, drive=100):
    self.r, self.a = crr * MASS * at.G, 0.5 * rho * cda
    self.tilt, self.hills, self.rng = tilt, hills, random.Random(seed)
    self.t = self.x = 0.0
    self.alt = 1500.0
    self.rec = at.Recorder(drive)
    self.saved = None
    self.msgs = []

  def start(self, run=7, data=None):
    self.rec.load(json.dumps({"id": run, "active": True}), data)
    return self

  def hold(self, mph, secs, limit=0.0, **kw):
    v = mph * at.MPH
    for _ in range(int(secs / DT)):
      grade = self.hills * math.sin(self.x / 400.0)
      self.x += v * DT
      self.alt += grade * v * DT
      self.t += DT
      kwheel = (self.r + self.a * v * v + MASS * at.G * grade + self.rng.gauss(0, 40)) * v / 1000.0
      if self.rec.update(self.t, DT, v, v, kw.get("a", 0.0), grade + self.tilt, self.alt + self.rng.gauss(0, 1.0), kw.get("kw", kwheel),
                         kw.get("brake", False), MASS, limit * at.MPH):
        self.saved = json.dumps(self.rec.data)
      m = self.rec.message(self.t, v, limit * at.MPH)
      if not self.msgs or self.msgs[-1] != m:
        self.msgs.append(m)
    return self

  def true_kw(self, mph):
    v = mph * at.MPH
    return (self.r + self.a * v * v) * v / 1000.0 / 0.88 + 0.4


class TestRecorder(unittest.TestCase):
  def test_finds_the_real_numbers_through_hills_and_a_crooked_mount(self):
    for seed in range(5):
      d = Drive(seed=seed).start()
      for s in (10, 50, 30, 20, 40, 60, 70):
        d.hold(s, 60)
      data = json.loads(d.saved)
      self.assertEqual(sorted(map(int, data["speeds"])), [10, 20, 30, 40, 50, 60, 70])
      bands = at.new_bands(data, WINTER, WINTER)
      for (lo, hi), top, (olo, ohi) in zip(bands, at.BAND_TOP_MPH, WINTER):
        self.assertLess(abs(lo - d.true_kw(top)), max(1.0, 0.07 * lo), (seed, top))
        self.assertAlmostEqual(hi - lo, ohi - olo)

  def test_not_active_does_nothing(self):
    d = Drive().hold(50, 30)
    self.assertIsNone(d.saved)
    self.assertEqual(d.msgs, [""])

  def test_messages(self):
    d = Drive().start().hold(50, 30)
    self.assertIn("Auto-Tune: hold 50 mph, 15 seconds to go", d.msgs)
    self.assertIn("Auto-Tune: hold 50 mph, 1 seconds to go", d.msgs)
    self.assertTrue(any(m.startswith("Got 50 mph. Still need ") for m in d.msgs))
    self.assertTrue(all(len(m) < 75 for m in d.msgs))

  def test_only_asks_for_what_the_road_allows(self):
    d = Drive().start().hold(26, 5, limit=25)
    self.assertEqual(d.msgs[-1], "Still need 20 mph, neighborhood")
    d.hold(40, 40, limit=25)                       # speeding in a 25 zone is never measured
    self.assertIsNone(d.saved)
    d.hold(20, 25, limit=25).hold(10, 25, limit=25).hold(15, 10, limit=25)
    self.assertEqual(d.msgs[-1], "")               # nothing left for this road: quiet
    self.assertNotIn(80, d.rec.left())
    self.assertIn(80, d.rec.left(80.0))

  def test_braking_speeding_up_or_no_signal_never_counts(self):
    for kw in ({"brake": True}, {"a": 0.4}):
      self.assertIsNone(Drive().start().hold(50, 40, **kw).saved)
    d = Drive().start()
    for _ in range(800):
      self.assertFalse(d.rec.update(1, DT, 22.0, 22.35, 0.0, 0.0, 1500.0, None, False, MASS, 0.0))

  def test_picks_up_on_another_drive(self):
    a = Drive().start()
    for s in (10, 30):
      a.hold(s, 25)
    b = Drive(drive=200, tilt=-0.004).start(data=a.saved)
    self.assertEqual(b.rec.left(), [20, 40, 50, 60, 70])
    for s in (50, 60, 70):
      b.hold(s, 60)
    data = json.loads(b.saved)
    self.assertTrue(at.enough(data))
    self.assertIn("200", data["bias"])

  def test_a_new_run_starts_empty(self):
    a = Drive().start().hold(50, 25)
    a.rec.load(json.dumps({"id": 8, "active": True}), a.saved)
    self.assertEqual(a.rec.data["speeds"], {})
    a.rec.load(json.dumps({"id": 8, "active": False}), a.saved)
    self.assertFalse(a.rec.active)
    a.rec.load(None, None)


class TestResults(unittest.TestCase):
  def data(self, speeds=(10, 30, 50, 70), roll=200.0, air=0.38):
    return {"id": 7, "bias": {}, "speeds": {str(s): {"v": s * at.MPH, "n": roll + air * (s * at.MPH) ** 2, "g": 0.0, "d": "1", "m": MASS} for s in speeds}}

  def test_needs_enough(self):
    self.assertIsNone(at.new_bands(self.data((10, 20, 30, 40)), WINTER, WINTER))
    self.assertIsNone(at.new_bands(self.data((40, 50, 60, 70)), WINTER, WINTER))
    self.assertIsNotNone(at.new_bands(self.data(), WINTER, WINTER))

  def test_nonsense_is_refused(self):
    self.assertIsNone(at.new_bands(self.data(roll=-50), WINTER, WINTER))
    self.assertIsNone(at.new_bands(self.data(air=-0.1), WINTER, WINTER))
    self.assertIsNone(at.new_bands(self.data(roll=900, air=1.5), WINTER, WINTER))

  def test_start_results_use_restore(self):
    old = [(3.0, 5.5), (7.5, 11.0), (13.5, 17.0), (22.5, 27.0), (30.5, 36.0)]
    run, bands, _ = at.handle("start", {}, {}, 1000, old, "winter", 24, 57901)
    self.assertTrue(run["active"] and bands is None)
    data = {**self.data(), "id": run["id"]}
    self.assertEqual(at.finish(run, {**data, "id": 1}, 1, old, WINTER, "winter", 24, 57901), run)     # another run's data
    run = at.finish(run, data, 1100, old, WINTER, "winter", 24, 57901)
    self.assertIs(at.finish(run, data, 1101, old, WINTER, "winter", 24, 57901), run)                  # no change, no rewrite
    st = at.status(json.loads(json.dumps(run)), data, old)
    self.assertEqual(len(st["result"]), 5)
    self.assertIn("enough for results", st["text"])
    new, bands, season = at.handle("use", run, data, 1200, old, "winter", 24, 57901)
    self.assertEqual(season, "winter")
    self.assertAlmostEqual(bands[0][1] - bands[0][0], 2.5)                                            # the driver's own room kept
    self.assertFalse(at.status(new, {}, bands)["active"])
    self.assertTrue(at.status(new, {}, bands)["restore"])
    back, bands, season = at.handle("restore", json.loads(json.dumps(new)), {}, 1300, bands, "summer", 80, 60000)
    self.assertEqual(([tuple(b) for b in bands], season), (old, "winter"))
    self.assertFalse(at.status(back, {}, old)["restore"])

  def test_stop_keeps_results(self):
    run = {"id": 7, "active": True, "result": [[1, 2]] * 5}
    run, _, _ = at.handle("stop", run, {}, 1, WINTER, "winter", None, None)
    self.assertEqual(at.status(run, self.data(), WINTER)["text"], "Results are ready")

  def test_odd_actions(self):
    for a in ("use", "restore", "nope", ""):
      self.assertEqual(at.handle(a, {}, {}, 1, WINTER, "winter", None, None), ({}, None, "winter"))


if __name__ == "__main__":
  unittest.main()
