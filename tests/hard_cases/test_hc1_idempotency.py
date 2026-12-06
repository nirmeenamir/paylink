"""HC1: Duplicate payment (same idempotency key sent twice)

Required outcome: One payment, one charge; the second request returns the first result.

Mock behaviour: any mock
Code owner:     Abdallah (idempotency)
"""

import pytest

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]


class TestHC1:
    @pytest.mark.skip(reason="HC1: waiting for implementation (Abdallah (idempotency))")
    def test_hc1_idempotency(self, funded_wallet, billers, clock):
        # Given: TODO set up the situation described above
        # When:  TODO trigger it
        # Then:  TODO assert the required outcome
        raise NotImplementedError
