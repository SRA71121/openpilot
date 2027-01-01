import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import brake_clean as bc  # noqa: E402
import maintenance as mt  # noqa: E402

DT = 0.05
MPH = bc.MPH
DAY = 86400.0


def press(c, secs, user=0.0, cmd=0.0, kw=0.0, v=35 * MPH, rest=1.5):
  n = 0
  for _ in range(int(secs / DT)):
    n += c.update(DT, v, user, cmd, kw, 1740.0)
  for _ in range(int(rest / DT)):
    n += c.update(DT, v, 0.0, 0.0, 0.0, 1740.0)
  return n


class TestPadCounter(unittest.TestCase):
  def test_firm_press_counts_once(self):
    c = bc.PadCounter()
    self.assertEqual(press(c, 6, user=40), 1)
    self.assertEqual(press(c, 6, user=40), 1)

  def test_regen_light_short_and_parked_do_not_count(self):
    c = bc.PadCounter()
    self.assertEqual(press(c, 6, user=0, kw=-30), 0)       # regen only
    self.assertEqual(press(c, 6, user=15), 0)              # barely touching
    self.assertEqual(press(c, 1, user=60), 0)              # a tap
    self.assertEqual(press(c, 6, user=100, v=0.0), 0)      # sitting still with a foot on the brake
    self.assertEqual(press(c, 6, user=40), 1)              # and none of that carried over

  def test_brief_letup_is_one_press(self):
    c = bc.PadCounter()
    self.assertEqual(press(c, 2, user=40, rest=0.4) + press(c, 2, user=40), 1)

  def test_car_only_counts_when_the_pads_did_more_than_regen(self):
    c = bc.PadCounter()
    self.assertEqual(press(c, 4, cmd=90, kw=-2), 1)
    self.assertEqual(press(c, 4, cmd=90, kw=-30), 0)       # the car turned it back into regen (1.1 m/s^2 of it)
    self.assertEqual(press(c, 4, cmd=30, kw=0), 0)


class TestPadHandoff(unittest.TestCase):
  ARGS = (6144, 400, -4.0)

  def test_off_changes_nothing(self):
    h = bc.PadHandoff()
    for a, g, b in ((-0.2, 6000, 0), (-3.5, 5610, 330), (0.5, 6600, 0), (-1.0, 5700, 40), (0.0, 6144, 0)):
      self.assertEqual(h.update(False, a, g, b, *self.ARGS), (g, b))

  def test_hard_stop_is_exactly_normal_even_from_the_first_update(self):
    h = bc.PadHandoff()
    self.assertEqual(h.update(True, -3.5, 5610, 330, *self.ARGS), (5610, 330))
    for _ in range(100):
      h.update(True, -1.0, 5700, 0, *self.ARGS)
    g, b = h.update(True, -3.5, 5610, 330, *self.ARGS)     # in the middle of a clean: full regen and at least the full brakes, at once
    self.assertEqual(g, 5610)
    self.assertGreaterEqual(b, 330)

  def test_easy_slowdown_moves_to_the_pads_without_a_hole(self):
    h = bc.PadHandoff()
    worst, last = 9.0, 0
    for _ in range(int(bc.PULSE_ON_S / bc.RATE_S)):                # through the first pulse
      g, b = h.update(True, -1.0, 5610, 0, *self.ARGS)
      slowing = (6144 - g) / (6144 - 5610) * 1.0 + b / 100.0    # regen's share + the pads'
      worst = min(worst, slowing)
      self.assertLessEqual(abs(b - last), bc.PAD_STEP)
      last = b
    self.assertGreater(worst, 0.97)
    self.assertEqual((g, b), (6144, 100))

  def test_pulses_pads_then_regen_and_each_one_counts_as_a_press(self):
    # Jan 1 2027: pads about 1.8 s, regen about 1.5 s, again and again; each pulse is its own press
    h, c = bc.PadHandoff(), bc.PadCounter()
    brakes, presses = [], 0
    for _ in range(int(20 / bc.RATE_S)):
      g, b = h.update(True, -0.9, 5700, 0, *self.ARGS)
      brakes.append(b)
      slowing = (6144 - g) / (6144 - 5700) * 0.9 + b / 100.0
      self.assertGreater(slowing, 0.85)                              # never a hole: regen covers the gaps
      presses += c.update(bc.RATE_S, 20.0, 0.0, b, 0.0, 1700)
    on = [b > bc.CMD_BRAKE for b in brakes]
    starts = sum(1 for a, z in zip(on, on[1:]) if z and not a) + (1 if on[0] else 0)
    self.assertGreaterEqual(starts, 5)
    self.assertGreaterEqual(presses, 5)                              # about one press every 3.3 s

  def test_small_corrections_stay_on_regen(self):
    h = bc.PadHandoff()
    self.assertEqual(h.update(True, -0.25, 6000, 0, *self.ARGS), (6000, 0))
    self.assertEqual(h.update(True, 0.8, 6900, 0, *self.ARGS), (6900, 0))

  def test_long_hill_takes_turns(self):
    h = bc.PadHandoff()
    on = sum(h.update(True, -0.9, 5700, 0, *self.ARGS)[1] > 40 for _ in range(25 * 60))
    self.assertGreater(on / 25, 15)
    self.assertLess(on / 25, 30)        # under half of a minute of steady downhill

  def test_eases_off_when_switched_off_mid_slowdown(self):
    h = bc.PadHandoff()
    for _ in range(60):
      h.update(True, -1.0, 5610, 0, *self.ARGS)
    b = [h.update(False, -1.0, 5610, 0, *self.ARGS)[1] for _ in range(40)]
    self.assertTrue(all(x - y <= bc.PAD_STEP for x, y in zip(b, b[1:])))
    self.assertEqual(b[-1], 0)

  def test_follow_forgets(self):
    h = bc.PadHandoff()
    for _ in range(60):
      h.update(True, -1.0, 5610, 0, *self.ARGS)
    h.follow(0)
    self.assertEqual(h.update(True, 0.5, 6600, 0, *self.ARGS), (6600, 0))


class Hill:
  """55 at the top, a 40 zone 800 m ahead, 55 again 1500 m later. Set speed 55."""
  def __init__(self, on=True, limits=((0, 55), (800, 40), (2300, 55))):
    self.d, self.v, self.x, self.on, self.limits, self.log = bc.LimitDrop(), 55 * MPH, 0.0, on, limits, []

  def here(self, x):
    return [v for s, v in self.limits if x >= s][-1] * MPH

  def run(self, secs, gas=None, engaged=True):
    for i in range(int(secs / DT)):
      seen = max(self.x - self.v, 0.0)                                # the map runs about a second behind
      nxt = next(((s, v) for s, v in self.limits if s > seen), None)
      t = self.d.update(DT, self.on, engaged, bool(gas and gas(self.x)), self.v, self.here(seen), nxt[1] * MPH if nxt else None,
                        abs(nxt[0] - self.x) if nxt else 1e9)
      goal = min(55 * MPH, t) if t else 55 * MPH
      a = max(min((goal - self.v) * 0.8, 1.0), -1.0)
      self.v += a * DT
      self.x += self.v * DT
      self.log.append((self.x, self.v / MPH, t))
    return self

  def at(self, x):
    return next(r for r in self.log if r[0] >= x)


class TestLimitDrop(unittest.TestCase):
  def test_slows_before_the_sign_and_speeds_up_after_the_zone(self):
    h = Hill().run(150)
    self.assertGreater(h.at(400)[1], 54.5)                  # not too early
    self.assertLess(h.at(815)[1], 42.5)                     # down by the sign
    self.assertLess(h.at(2290)[1], 40.6)
    self.assertGreater(h.at(2700)[1], 50)

  def test_downhill_starts_slowing_right_away(self):
    d = bc.LimitDrop()
    self.assertIsNone(d.update(DT, True, True, False, 55 * MPH, 55 * MPH, 40 * MPH, 900.0, grade=0.0))   # flat: not yet
    d = bc.LimitDrop()
    self.assertAlmostEqual(d.update(DT, True, True, False, 55 * MPH, 55 * MPH, 40 * MPH, 900.0, grade=-0.05), 40 * MPH)
    d = bc.LimitDrop()
    self.assertIsNone(d.update(DT, True, True, False, 55 * MPH, 55 * MPH, 40 * MPH, 1500.0, grade=-0.05))  # too far yet
    d = bc.LimitDrop()
    self.assertIsNone(d.update(DT, False, True, False, 55 * MPH, 55 * MPH, 40 * MPH, 900.0, grade=-0.05))  # Brake Clean off

  def test_off_does_nothing(self):
    self.assertTrue(all(t is None for _, _, t in Hill(on=False).run(130).log))

  def test_does_not_care_about_speeding(self):
    h = Hill(limits=((0, 40),)).run(60)                     # set 55 in a 40 zone the whole way
    self.assertTrue(all(t is None for _, _, t in h.log))

  def test_gas_lets_go_for_the_whole_zone(self):
    h = Hill().run(130, gas=lambda x: 1000 < x < 1020)
    self.assertGreater(h.at(1600)[1], 54)

  def test_finishing_inside_the_zone_keeps_it_slow_until_it_ends(self):
    h = Hill().run(45)
    self.assertTrue(800 < h.x < 2200)
    h.on = False
    h.run(105)
    self.assertLess(h.at(2290)[1], 40.6)
    self.assertGreater(h.at(2700)[1], 50)

  def test_disengaging_resets(self):
    h = Hill().run(45)
    h.run(1, engaged=False)
    self.assertIsNone(h.d.target)

  def test_turning_off_before_the_zone_lets_go(self):
    h = Hill().run(27)
    self.assertIsNotNone(h.d.target)
    h.limits = ((0, 55),)
    h.run(8)
    self.assertIsNone(h.d.target)

  def test_drop_the_map_did_not_see_coming(self):
    d = bc.LimitDrop()
    self.assertIsNone(d.update(DT, True, True, False, 24, 55 * MPH, None, 1e9))
    self.assertAlmostEqual(d.update(DT, True, True, False, 24, 40 * MPH, None, 1e9), 40 * MPH)

  def test_off_ramp(self):
    h = Hill(limits=((0, 55), (600, 0), (900, 35))).run(75)        # highway, a ramp with no limit listed, then a 35 road
    self.assertGreater(h.at(550)[1], 54)
    self.assertLess(h.at(915)[1], 37.5)
    self.assertLess(h.at(1300)[1], 35.6)
    h = Hill(limits=((0, 55), (600, 40), (900, 35))).run(75)       # a ramp with its own limit
    self.assertLess(h.at(615)[1], 42.5)
    self.assertLess(h.at(915)[1], 36.5)

  def test_unlisted_road_with_nothing_after_it(self):
    h = Hill(limits=((0, 55), (600, 0))).run(60)
    self.assertTrue(all(t is None for _, _, t in h.log))

  def test_unknown_limits(self):
    d = bc.LimitDrop()
    for _ in range(100):
      self.assertIsNone(d.update(DT, True, True, False, 24, 0.0, None, 1e9))

  def test_parse(self):
    self.assertEqual(bc.parse_next_limit(b'{"latitude":40.1,"longitude":-105.0,"speedlimit":17.88}'), (40.1, -105.0, 17.88))
    for bad in (None, b"", b"{}", b"x", b'{"latitude":0,"longitude":0,"speedlimit":0}'):
      self.assertIsNone(bc.parse_next_limit(bad))
    self.assertAlmostEqual(bc.distance_m(40.0, -105.0, 40.001, -105.0), 111.2, delta=0.5)


class TestSchedule(unittest.TestCase):
  def setUp(self):
    self.t = 1_800_000_000.0
    self.s = mt.new_state(self.t, 1000.0)
    self.s["odo"] = {"odo_mi": 57901.0, "km": 1000.0}
    self.c = mt.config_from({"MaintEnabled": "1", "SmartEcoCruise": "1"})

  def card(self, now):
    return next((r for r in mt.reminders(self.s, self.c, now, 1000.0) if r["id"] == "brake_clean"), None)

  def n(self, n, now, km=1000.0, drive=1):
    return mt.clean_presses(self.s, json.dumps({"id": drive, "n": n}), now, km)

  def test_due_after_a_month_with_both_choices(self):
    self.assertIsNone(self.card(self.t + 29 * DAY))
    c = self.card(self.t + 31 * DAY)
    self.assertEqual((c["action"], c["action2"], c["later"]), ("clean:car", "clean:you", "Remind me later"))

  def test_later_comes_back_in_a_week(self):
    now = self.t + 31 * DAY
    self.assertTrue(mt.apply_action(self.s, "later:brake_clean", now, 1000.0))
    self.assertIsNone(self.card(now + 6 * DAY))
    self.assertIsNotNone(self.card(now + 7.1 * DAY))

  def test_ten_presses_across_two_drives(self):
    mt.apply_action(self.s, "clean:car", self.t, 1000.0)
    self.assertEqual(mt.clean_live(self.s, self.c), "car:0")
    self.assertEqual(self.n(6, self.t + 100), (True, False))
    self.assertEqual(self.n(6, self.t + 101), (False, False))        # the same count again adds nothing
    self.assertIn("6 of 10", mt.status(self.s, self.c, self.t + 100, 1000.0)["brake_clean"])
    s = mt.load_state(json.dumps(self.s), self.t, 1000.0)            # parked, restarted
    self.s = s
    self.assertEqual(mt.clean_live(self.s, self.c), "car:6")
    km = 1000.0 + 47 / mt.KM_TO_MI
    self.assertEqual(self.n(4, self.t + 2 * DAY, km, drive=2), (True, True))
    self.assertEqual(mt.clean_live(self.s, self.c), "")
    self.assertIn("57,901 to 57,948 mi", mt.status(self.s, self.c, self.t + 2 * DAY, km)["brake_clean"])
    self.assertIn("by the car", mt.status(self.s, self.c, self.t + 2 * DAY, km)["brake_clean"])
    self.assertIsNone(self.card(self.t + 31 * DAY))                  # the month started over

  def test_normal_braking_skips_the_reminder_quietly(self):
    self.assertEqual(self.n(12, self.t + 20 * DAY), (True, False))
    self.assertIsNone(self.card(self.t + 40 * DAY))
    self.assertIn("from normal driving", mt.status(self.s, self.c, self.t + 20 * DAY, 1000.0)["brake_clean"])

  def test_cancel_and_switch(self):
    self.assertFalse(mt.apply_action(self.s, "clean:cancel", self.t, 1000.0))
    mt.apply_action(self.s, "clean:car", self.t, 1000.0)
    self.n(3, self.t + 5)
    mt.apply_action(self.s, "clean:you", self.t + 6, 1000.0)
    self.assertEqual(mt.clean_live(self.s, self.c), "you:3")
    self.assertTrue(mt.apply_action(self.s, "clean:cancel", self.t + 7, 1000.0))
    self.assertEqual(mt.clean_live(self.s, self.c), "")
    self.assertFalse(mt.apply_action(self.s, "clean:nonsense", self.t, 1000.0))

  def test_needs_smart_eco(self):
    self.c = mt.config_from({"MaintEnabled": "1", "SmartEcoCruise": "0"})
    self.assertIsNone(self.card(self.t + 60 * DAY))
    mt.apply_action(self.s, "clean:car", self.t, 1000.0)
    self.assertEqual(mt.clean_live(self.s, self.c), "")

  def test_bad_count_is_ignored(self):
    for raw in (None, "", "x", "{}", "[]", '{"id":1}'):
      self.assertEqual(mt.clean_presses(self.s, raw, self.t, 1000.0), (False, False))


if __name__ == "__main__":
  unittest.main()
