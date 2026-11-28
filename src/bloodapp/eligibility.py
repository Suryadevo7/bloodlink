"""Donor eligibility rules for whole-blood donation in India.

Defaults follow the national donor-selection guidelines: age 18-65, and a minimum
interval since the last whole-blood donation of 90 days for men and 120 days for
women. All values are configurable because rules can change; a blood bank's
medical officer always makes the final decision at the donation site.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from bloodlink.compat import compatible_donor_groups

MIN_AGE = 18
MAX_AGE = 65
INTERVAL_DAYS = {"male": 90, "female": 120, "other": 120}  # 'other': the more conservative interval
BLOOD_GROUPS = ["O+", "O-", "A+", "A-", "B+", "B-", "AB+", "AB-"]


def _birthday(dob: date, year: int) -> date:
    try:
        return dob.replace(year=year)
    except ValueError:  # 29 Feb in a non-leap year
        return date(year, 2, 28)


def age_on(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


@dataclass
class Eligibility:
    eligible: bool
    reason: str | None
    next_eligible_date: date | None


def check(sex: str, dob: date, last_donation: date | None, today: date) -> Eligibility:
    age = age_on(dob, today)
    if age < MIN_AGE:
        return Eligibility(False, f"donors must be at least {MIN_AGE}", _birthday(dob, dob.year + MIN_AGE))
    if age > MAX_AGE:
        return Eligibility(False, f"donors must be {MAX_AGE} or younger", None)
    if last_donation is not None:
        gap = INTERVAL_DAYS[sex]
        waited = (today - last_donation).days
        if waited < gap:
            return Eligibility(False, f"{gap} days must pass between whole-blood donations",
                               last_donation + timedelta(days=gap))
    return Eligibility(True, None, None)


def compatible_groups(recipient_group: str) -> frozenset[str]:
    return compatible_donor_groups(recipient_group)
