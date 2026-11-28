"""Deterministic seasonal calendar. Windows are (month, day) ranges, valid for any year."""
from __future__ import annotations

from datetime import date, timedelta

# Festival periods: donation camps pause, regular donors travel.
FESTIVALS = [((3, 18), (3, 31)), ((10, 5), (11, 10)), ((12, 22), (1, 3))]
# Exam seasons: college donation camps (a big supply source) stop.
EXAMS = [((2, 15), (4, 15)), ((11, 20), (12, 15))]
# Monsoon: dengue / malaria and road accidents raise demand.
MONSOON = [((6, 15), (9, 30))]


def _in_window(d: date, windows) -> bool:
    md = (d.month, d.day)
    for start, end in windows:
        if start <= end:
            if start <= md <= end:
                return True
        elif md >= start or md <= end:  # wraps year end
            return True
    return False


def is_festival(d: date) -> bool:
    return _in_window(d, FESTIVALS)


def is_exam(d: date) -> bool:
    return _in_window(d, EXAMS)


def is_monsoon(d: date) -> bool:
    return _in_window(d, MONSOON)


def days_until(d: date, pred, horizon: int = 30) -> int:
    """Days until the next day where pred is true (0 if today), capped at horizon."""
    for k in range(horizon + 1):
        if pred(d + timedelta(days=k)):
            return k
    return horizon


def season(d: date) -> str:
    if is_monsoon(d):
        return "monsoon"
    if d.month in (3, 4, 5):
        return "summer"
    if d.month in (10, 11):
        return "post_monsoon"
    return "winter"
