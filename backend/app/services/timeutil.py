"""Media time → wall-clock time, honouring approved timestamp corrections (ADR-008).

reported time  = recording.reported_start + media_t          (what the camera clock said)
effective time = reported time + active correction offset    (investigator-approved best estimate)

If a recording has no reported start, wall-clock times are unknown and are returned as None —
the system never invents a timestamp.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.models import Recording


def aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def active_offset(rec: Recording) -> tuple[float, object | None]:
    approved = [c for c in rec.corrections if c.status == "approved"]
    if not approved:
        return 0.0, None
    latest = max(approved, key=lambda c: aware(c.created_at))
    return float(latest.offset_seconds), latest


@dataclass
class TimeInfo:
    media_t: float | None
    reported: datetime | None
    effective: datetime | None
    offset_s: float
    corrected: bool
    time_known: bool

    def to_dict(self) -> dict:
        return {"media_t": self.media_t,
                "reported_time": self.reported.isoformat() if self.reported else None,
                "effective_time": self.effective.isoformat() if self.effective else None,
                "clock_offset_s": self.offset_s, "clock_corrected": self.corrected, "time_known": self.time_known}


def time_info(rec: Recording | None, media_t: float | None) -> TimeInfo:
    if rec is None or media_t is None:
        return TimeInfo(media_t, None, None, 0.0, False, False)
    offset, corr = active_offset(rec)
    start = aware(rec.reported_start)
    if start is None:
        return TimeInfo(media_t, None, None, offset, corr is not None, False)
    reported = start + timedelta(seconds=media_t)
    return TimeInfo(media_t, reported, reported + timedelta(seconds=offset), offset, corr is not None, True)


def media_t_for(rec: Recording, effective: datetime) -> float | None:
    start = aware(rec.reported_start)
    if start is None:
        return None
    offset, _ = active_offset(rec)
    return (aware(effective) - start).total_seconds() - offset


def fmt(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S") if dt else "time unknown"
