import unittest

from openpilot.selfdrive.frogpilot.functions import seatbelt_watch as sw

DT = 0.1


def run(w, seconds, **kw):
  a = dict(v_ego=20.0, driver_latched=True, pass_latched=False, pass_door_open=False, parked=False)
  a.update(kw)
  return [w.update(DT, **a) for _ in range(int(round(seconds / DT)))]


def door_cycle(w, **kw):
  run(w, 1, v_ego=0, pass_door_open=True, **kw)
  run(w, 1, v_ego=0, **kw)


class TestSeatbeltWatch(unittest.TestCase):
  def test_alone_never_triggers(self):
    w = sw.SeatbeltWatch()
    self.assertTrue(all(s == "" for s, _, _ in run(w, 60)))

  def test_driver_unbuckles_while_moving(self):
    w = sw.SeatbeltWatch()
    run(w, 5)
    out = run(w, 15, driver_latched=False)
    self.assertEqual(out[0][0], "D")
    self.assertTrue(out[0][2])                              # one chime
    self.assertEqual(sum(c for _, _, c in out), 1)
    self.assertTrue(out[50][1])                             # camera at 5 s
    self.assertFalse(out[-1][1])                            # camera off after 10 s
    self.assertEqual(out[-1][0], "D")                       # banner stays
    self.assertEqual(run(w, 1)[-1][0], "")                  # clicks in: gone

  def test_driver_unbuckled_while_stopped_waits_for_moving(self):
    w = sw.SeatbeltWatch()
    self.assertEqual(run(w, 5, v_ego=0, driver_latched=False)[-1][0], "")
    self.assertEqual(run(w, 1, driver_latched=False)[-1][0], "D")

  def test_package_loaded_never_triggers(self):              # Dec 28: opened and closed the door, nobody got in
    w = sw.SeatbeltWatch()
    door_cycle(w)
    self.assertTrue(all(s == "" and not c for s, _, c in run(w, 60)))

  def test_door_clears_it(self):
    w = sw.SeatbeltWatch()
    run(w, 5, pass_latched=True)
    run(w, 1)
    self.assertEqual(run(w, 1, v_ego=0, pass_door_open=True)[-1][0], "")
    self.assertTrue(all(s == "" for s, _, _ in run(w, 30)))

  def test_rebuckle_then_off_again(self):
    w = sw.SeatbeltWatch()
    run(w, 5, pass_latched=True)
    run(w, 1)
    run(w, 1, pass_latched=True)
    self.assertEqual(run(w, 1)[-1][0], "P")

  def test_passenger_unbuckles_moving(self):
    w = sw.SeatbeltWatch()
    run(w, 5, pass_latched=True)
    self.assertEqual(run(w, 1)[-1][0], "P")

  def test_passenger_gets_out(self):
    w = sw.SeatbeltWatch()
    door_cycle(w)
    run(w, 5, pass_latched=True)
    run(w, 1, v_ego=0)                                      # unbuckles at a stop
    door_cycle(w)                                           # gets out
    self.assertTrue(all(s == "" for s, _, _ in run(w, 30)))

  def test_both_and_retrigger_chimes_again(self):
    w = sw.SeatbeltWatch()
    door_cycle(w, pass_latched=True)
    run(w, 3, pass_latched=True)
    self.assertEqual(run(w, 1, driver_latched=False, pass_latched=False)[-1][0], "DP")
    run(w, 1)                                               # driver buckles again, passenger still off
    out = run(w, 1, driver_latched=False)                   # driver off again: new chime
    self.assertEqual(sum(c for _, _, c in out), 1)

  def test_starts_at_driveway_speed(self):
    w = sw.SeatbeltWatch()
    self.assertEqual(run(w, 2, v_ego=1.0, driver_latched=False)[-1][0], "")   # ~2 mph: not yet
    self.assertEqual(run(w, 1, v_ego=1.5, driver_latched=False)[-1][0], "D")  # ~3.4 mph: on
    self.assertEqual(run(w, 5, v_ego=0.0, driver_latched=False)[-1][0], "D")  # stays at a stop until buckled

  def test_park_clears(self):
    w = sw.SeatbeltWatch()
    run(w, 1, driver_latched=False)
    self.assertEqual(run(w, 1, v_ego=0, driver_latched=False, parked=True)[-1], ("", False, False))


if __name__ == "__main__":
  unittest.main()
