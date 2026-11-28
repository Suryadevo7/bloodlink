"""Red-cell (packed RBC / whole blood) ABO-RhD compatibility and donor eligibility rules."""
from __future__ import annotations

from .config import BLOOD_GROUPS, MIN_DONATION_GAP_DAYS

# recipient -> donor groups whose red cells the recipient can safely receive
RECIPIENT_CAN_RECEIVE: dict[str, frozenset[str]] = {
    "O-": frozenset({"O-"}),
    "O+": frozenset({"O-", "O+"}),
    "A-": frozenset({"O-", "A-"}),
    "A+": frozenset({"O-", "O+", "A-", "A+"}),
    "B-": frozenset({"O-", "B-"}),
    "B+": frozenset({"O-", "O+", "B-", "B+"}),
    "AB-": frozenset({"O-", "A-", "B-", "AB-"}),
    "AB+": frozenset(BLOOD_GROUPS),
}


def can_donate(donor_group: str, recipient_group: str) -> bool:
    if donor_group not in RECIPIENT_CAN_RECEIVE or recipient_group not in RECIPIENT_CAN_RECEIVE:
        raise ValueError(f"unknown blood group: {donor_group!r} / {recipient_group!r}")
    return donor_group in RECIPIENT_CAN_RECEIVE[recipient_group]


def compatible_donor_groups(recipient_group: str) -> frozenset[str]:
    if recipient_group not in RECIPIENT_CAN_RECEIVE:
        raise ValueError(f"unknown blood group: {recipient_group!r}")
    return RECIPIENT_CAN_RECEIVE[recipient_group]


def is_eligible(days_since_last_donation: float | None) -> bool:
    """Whole-blood donors must wait at least MIN_DONATION_GAP_DAYS. None = never donated."""
    if days_since_last_donation is None:
        return True
    return days_since_last_donation >= MIN_DONATION_GAP_DAYS
