"""The Form Guide's pace map (query/pace_view). Reads only: the record every figure comes from
is fitted before dawn by jobs/fit_pace_view, and the shape model's settling positions are scored
with the card by jobs/project_card."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from hkrd.query import pace_view as pace_view_q

router = APIRouter()


@router.get("/api/pacemap/{date}/{race_no}")
def pace_map(date: str, race_no: int) -> dict:
    """Where each runner should settle, the chance of a Fast, Even or Slow race from the field on
    paper, and what each third of the field has done under each pace against the price."""
    out = pace_view_q.race_view(date, race_no)
    if out is None:
        raise HTTPException(404, f"no race {race_no} on {date}")
    return out
