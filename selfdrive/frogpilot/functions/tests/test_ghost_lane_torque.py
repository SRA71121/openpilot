"""Ghost Lane: the real torque controller must not react to the camera's plan while the limit is on."""
import sys
import types
import unittest
from unittest import mock


class _Params:
  def __init__(self, *a):
    pass

  def get_float(self, key):
    return 2.0


def load():
  """the real LatControlTorque, with only the compiled params module and the car interface stood in for"""
  params = types.ModuleType("openpilot.common.params")
  params.Params = _Params
  iface = types.ModuleType("openpilot.selfdrive.car.interfaces")

  class LatControlInputs:
    def __init__(self, lateral_acceleration, roll_compensation, vego, aego):
      self.lateral_acceleration = lateral_acceleration

  iface.LatControlInputs = LatControlInputs
  realtime = types.ModuleType("openpilot.common.realtime")
  realtime.DT_CTRL, realtime.DT_MDL = 0.01, 0.05
  names = ("openpilot.selfdrive.controls.lib.latcontrol_torque", "openpilot.selfdrive.controls.lib.drive_helpers")
  with mock.patch.dict(sys.modules, {"openpilot.common.params": params, "openpilot.selfdrive.car.interfaces": iface,
                                     "openpilot.common.realtime": realtime}):
    for n in names:
      sys.modules.pop(n, None)
    from openpilot.selfdrive.controls.lib import latcontrol_torque
  return latcontrol_torque


NS = types.SimpleNamespace


class TestGhostLaneTorque(unittest.TestCase):
  def setUp(self):
    try:
      self.lt = load()
    except ImportError as e:
      self.skipTest(f"needs the comma's own modules: {e}")

  def controller(self):
    torque = NS(friction=0.14, kp=1.0, ki=0.1, kf=1.0, useSteeringAngle=False, steeringAngleDeadzoneDeg=0.0, latAccelFactor=1.4, latAccelOffset=0.0)
    CP = NS(steerLimitTimer=0.4, steerActuatorDelay=0.2, lateralTuning=NS(torque=torque))

    def from_accel(inp, tp, err, dz, friction_compensation, gravity_adjusted):
      push = max(min(err / 0.3, 1.0), -1.0) * tp.friction if friction_compensation else 0.0
      return inp.lateral_acceleration / tp.latAccelFactor + push

    CI = NS(torque_from_lateral_accel=lambda: from_accel, has_lateral_torque_nn=False, use_lateral_jerk=True)
    return self.lt.LatControlTorque(CP, CI)

  def drive(self, plan_accel, ignore):
    c = self.controller()
    c.ignore_plan = ignore
    CS = NS(vEgo=10.0, aEgo=0.0, steeringAngleDeg=0.0, steeringRateDeg=0.0, steeringPressed=False)
    VM = NS(calc_curvature=lambda *a: 0.0)
    lp = NS(angleOffsetDeg=0.0, roll=0.0)
    llk = NS(angularVelocityCalibrated=NS(value=[0.0, 0.0, 0.0]))
    model = NS(acceleration=NS(y=plan_accel), orientation=NS(x=[]))
    out = 0.0
    for _ in range(50):
      out, _, _ = c.update(True, CS, VM, lp, False, 0.002, llk, model_data=model)
    return out

  def test_plan_cannot_reach_the_wheel(self):
    t = self.lt.ModelConstants.T_IDXS
    flat, left, right = [0.0] * len(t), [-1.5 * x for x in t], [1.5 * x for x in t]
    self.assertNotEqual(self.drive(left, False), self.drive(right, False))   # normally it does look ahead
    self.assertEqual(self.drive(left, True), self.drive(flat, True))
    self.assertEqual(self.drive(right, True), self.drive(flat, True))


if __name__ == "__main__":
  unittest.main()
