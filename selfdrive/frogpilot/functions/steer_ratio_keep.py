"""
Smart Eco fork: keep the driver's own Steer Ratio through a factory reset.

paramsd resets SteerRatio to the car's stock value whenever the saved "stock" record doesn't match (that's how it
notices a different car). After a factory reset the record is simply missing (0), so a custom ratio (Stephen's 17.8)
was being thrown away for stock 16.8. Missing record + a sane custom value = keep it. A real car change still resets.
"""


def keep_custom_steer_ratio(saved_stock: float, current: float, car_stock: float) -> bool:
  return saved_stock == 0.0 and 0.5 * car_stock <= current <= 2.0 * car_stock
