import pytest

from bloodlink.compat import can_donate, compatible_donor_groups, is_eligible
from bloodlink.config import BLOOD_GROUPS, MIN_DONATION_GAP_DAYS


def test_universal_donor_and_recipient():
    assert all(can_donate("O-", r) for r in BLOOD_GROUPS)
    assert compatible_donor_groups("AB+") == frozenset(BLOOD_GROUPS)


def test_known_incompatibilities():
    assert not can_donate("A+", "O+")
    assert not can_donate("B+", "A+")
    assert not can_donate("O+", "O-")      # Rh+ to Rh- recipient
    assert not can_donate("AB-", "A-")
    assert compatible_donor_groups("O-") == {"O-"}


def test_full_table_matches_abo_rh_rules():
    def abo(g): return set(g.rstrip("+-").replace("O", ""))
    for d in BLOOD_GROUPS:
        for r in BLOOD_GROUPS:
            expected = abo(d) <= abo(r) and (d.endswith("-") or r.endswith("+"))
            assert can_donate(d, r) == expected, (d, r)


def test_unknown_group_rejected():
    with pytest.raises(ValueError):
        can_donate("C+", "A+")


@pytest.mark.parametrize("days,ok", [(None, True), (0, False), (89, False),
                                     (MIN_DONATION_GAP_DAYS, True), (400, True)])
def test_eligibility_90_days(days, ok):
    assert is_eligible(days) is ok
