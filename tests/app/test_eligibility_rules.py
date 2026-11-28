from datetime import date

import pytest

from bloodapp.eligibility import age_on, check, compatible_groups

TODAY = date(2026, 6, 1)


@pytest.mark.parametrize("sex,last,ok", [
    ("male", date(2026, 3, 3), True),     # 90 days
    ("male", date(2026, 3, 4), False),    # 89 days
    ("female", date(2026, 2, 1), True),   # 120 days
    ("female", date(2026, 2, 2), False),  # 119 days
    ("female", None, True),
])
def test_donation_interval_by_sex(sex, last, ok):
    assert check(sex, date(1990, 1, 1), last, TODAY).eligible is ok


def test_age_limits():
    assert not check("male", date(2008, 6, 2), None, TODAY).eligible     # 17
    assert check("male", date(2008, 6, 1), None, TODAY).eligible         # 18 today
    assert check("male", date(1961, 1, 1), None, TODAY).eligible         # 65
    assert not check("male", date(1960, 5, 1), None, TODAY).eligible     # 66
    assert check("male", date(2008, 6, 2), None, TODAY).next_eligible_date == date(2026, 6, 2)


def test_leap_day_birthday():
    assert age_on(date(2008, 2, 29), date(2026, 2, 28)) == 17
    assert check("female", date(2008, 2, 29), None, date(2026, 1, 1)).next_eligible_date == date(2026, 2, 28)


def test_compatibility_reuses_abo_rh_table():
    assert compatible_groups("O-") == {"O-"}
    assert compatible_groups("AB+") >= {"O-", "A+", "B+", "AB+"}
