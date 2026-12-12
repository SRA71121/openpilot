"""
Smart Eco fork: what trouble codes mean, for the Chevy Bolt EV / EUV.

Only meanings backed by a source go in here; a code that isn't listed shows "Not in the list yet" instead of a
guess. These are general descriptions, not a diagnosis. GM service information has the final word.

Format: "P0A7F": "Hybrid/EV battery pack deterioration",
"""
MEANINGS: dict = {}


def meaning(code: str) -> str:
  return MEANINGS.get((code or "").upper(), "")
