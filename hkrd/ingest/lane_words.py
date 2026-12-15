"""Lane words in HKJC's prose that do not say where a horse travelled.

"Taken back from a wide draw", "from the outside barrier", "faded inside final
200M": the words of a lane, used for the gate and for a distance to the post.
Read as a lane, the first is a wide trip on a horse that raced on the rail and
the second puts a horse on the inside that was anywhere. Both texts say these
things -- the Comments on Running and the stewards' report -- so every reader
of either blanks them out with this one pattern before it looks for a lane.

It was `derive/lateral._STRIP`, the trip table's parser, and moved here
unchanged (15 Dec 2026) so the tag readers could use it too: `derive/tags`
for the stewards' `wide` and `ingest/corunning.extract_lane_notes` for the
`lane:` tags. Before that, measured on Fly's copy of 7 Dec, 3,282 of the
31,962 runs the model counted as wide (10.3%) said "wide" only about the gate
or in "to avoid being caught wide", and 3,814 of 10,785 `lane:inside` tags
said "inside" only about a distance or the gate.

It lives in ingest/ because ingest/ cannot import derive/, and both need it.
Pure: text in, text out.
"""
from __future__ import annotations

import re

__all__ = ["NOT_LANE", "strip"]

# Phrases that use lane words without describing the lane: the gate, "inside
# 200M", and "to avoid being caught wide" (it was not), plus "taken wider" and
# the like, which say a horse moved out and not which lane it was in.
NOT_LANE = re.compile(r"\b(wide|widest|wider|outside|inside|outer|inner|good|bad|awkward|middle)(st)? "
                      r"(draw|gate|barrier|alley|stall|marble)s?\b|\b(draw|gate|barrier) \d+\b"
                      r"|\binside (of )?(the )?(final |last )?\d{2,4} ?(m|metres|meters)\b|\binside (the )?(final|last)\b"
                      r"|\b(to )?avoid(ing)? (being )?(caught |trapped |posted |left )?(wide|three wide|3 wide|out wide)\b"
                      r"|\b(forced|forcing|taken|carried|pushed|shifted|bumped|ran|race|raced) (\w+ ){0,2}wider\b", re.I)


def strip(text: str) -> str:
    """`text` with every lane word that is not about the lane blanked out."""
    return NOT_LANE.sub(" ", text)
