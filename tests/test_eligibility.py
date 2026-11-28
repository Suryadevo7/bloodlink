import numpy as np
import pandas as pd

from bloodlink.compat import compatible_donor_groups
from bloodlink.donors import DonorState, eligible_mask


def _state():
    donors = pd.DataFrame({
        "donor_id": ["D1", "D2", "D3", "D4", "D5"],
        "blood_group": ["O-", "A+", "B+", "A-", "O+"],
        "lat": [17.40] * 5, "lon": [78.48] * 5, "age": [30] * 5,
        "n_donations": [3, 1, 0, 2, 1],
        "last_donation_day": [-200.0, -10.0, np.nan, -95.0, -89.0],
        "prior_contacts": [0] * 5, "prior_responses": [0] * 5,
        "last_contact_day": [np.nan] * 5,
    })
    donations = pd.DataFrame({"donor_id": ["D1"], "day": [5], "bank_id": ["B00"], "source": ["walk_in"]})
    contacts = pd.DataFrame(columns=["contact_id", "request_id", "day", "hour", "donor_id", "bank_id",
                                     "requested_group", "donor_group", "distance_km", "responded"])
    return DonorState(donors, donations, contacts)


def test_eligible_mask_90_days():
    last = np.array([np.nan, 0, 10, -80, -90])
    assert eligible_mask(last, 0).tolist() == [True, False, False, False, True]
    assert eligible_mask(np.array([0.0]), 90).tolist() == [True]
    assert eligible_mask(np.array([0.0]), 89).tolist() == [False]


def test_candidates_respect_compatibility_and_interval():
    s = _state()
    s.advance_to(0)
    ids = set(s.donors.donor_id.values[s.candidates(17.40, 78.48, "A+", 0)])
    # A+ can receive O-, O+, A-, A+. D2 donated 10 days ago, D5 89 days ago -> both ineligible.
    assert ids == {"D1", "D4"}
    for i in s.candidates(17.40, 78.48, "A+", 0):
        assert s.group[i] in compatible_donor_groups("A+")


def test_new_donation_makes_donor_ineligible():
    s = _state()
    s.advance_to(4)
    assert "D1" in set(s.donors.donor_id.values[s.candidates(17.40, 78.48, "O-", 4)])
    s.advance_to(5)  # D1 donates on day 5
    assert "D1" not in set(s.donors.donor_id.values[s.candidates(17.40, 78.48, "O-", 5)])
    assert "D1" in set(s.donors.donor_id.values[s.candidates(17.40, 78.48, "O-", 95)])


def test_o_neg_recipient_only_gets_o_neg():
    s = _state()
    s.advance_to(0)
    groups = set(s.group[s.candidates(17.40, 78.48, "O-", 0)])
    assert groups == {"O-"}
