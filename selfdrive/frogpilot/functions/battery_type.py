"""
Smart Eco fork: 12V Battery Type switch (Dec 25 2026, Stephen's idea). Pure logic, no openpilot imports.

The two chemistries rest at different voltages, so one set of numbers can't judge both. The switch in Settings, Service picks
the low warning, the "getting urgent" point and what counts as charging. Picking the wrong type is caught by a rested reading
that can't belong to it ("Check Battery Type").

Lead-acid (flooded or AGM): ~12.7-12.9 V full, ~12.2 V half.
LiFePO4: ~13.3-13.4 V nearly full and nearly flat to ~13.0 V at 30%, then it falls quickly. The voltage says "getting low",
not how healthy the battery is.
"""
from collections import namedtuple
from typing import Optional

LEAD, LITHIUM = 0, 1

# warn: default for "12V Low Warning Below". critical_below: this far under the warning = test weekly.
# charge_v: a 20 s average this high (after climbing from rest) = charging.
# fits: rested 4-hour readings outside this range don't look like this type.
Spec = namedtuple("Spec", "name warn critical_below charge_v fits_min fits_max")
SPECS = {
  LEAD: Spec("Lead-acid", 12.2, 0.30, 13.2, 0.0, 13.15),
  LITHIUM: Spec("LiFePO4", 13.0, 0.20, 13.8, 12.95, 99.0),
}
UNDO_S = 10 * 60.0   # switched back within this long = a slip of the finger: put everything back


def parse(raw) -> int:
  try:
    return LITHIUM if int(raw) == LITHIUM else LEAD
  except (TypeError, ValueError):
    return LEAD


def from_label(label: str) -> Optional[int]:
  """The type picked under "New 12V Battery Installed". None for Other: leave the switch alone."""
  s = (label or "").lower()
  if "lifepo4" in s or "lithium" in s:
    return LITHIUM
  if "lead" in s or "agm" in s:
    return LEAD
  return None


def fits(kind: int, rested_v: float) -> bool:
  return SPECS[kind].fits_min <= rested_v <= SPECS[kind].fits_max


def mismatch_text(kind: int, rested_v: float) -> str:
  if kind == LITHIUM:
    return (f"It rested at {rested_v:.2f} V, which looks like a lead-acid battery, but Battery Type is set to LiFePO4. Check the label on "
            "the battery and fix the setting. If it really is LiFePO4, it's nearly empty: charge it, then run the test again.")
  return (f"It rested at {rested_v:.2f} V, which is too high for a lead-acid battery and looks like LiFePO4, but Battery Type is set to "
          "Lead-acid. Check the label on the battery, fix the setting, then run the test again.")
