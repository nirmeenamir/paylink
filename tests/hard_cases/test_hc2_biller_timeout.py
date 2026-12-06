"""HC2: ElectroCo answers after 12 seconds

Required outcome: Payment becomes Unknown, customer is told it is being processed, money stays HELD.

Mock behaviour: Nirmeen: ElectroCo delay control (12 s)
Code owner:     Sama (10 s timeout) + Abdallah (Unknown state)
"""

import pytest

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]


class TestHC2:
    @pytest.mark.skip(
        reason="HC2: waiting for implementation (Sama (10 s timeout) + Abdallah (Unknown state))"
    )
    def test_hc2_biller_timeout(self, funded_wallet, billers, clock):
        # Given: TODO set up the situation described above
        # When:  TODO trigger it
        # Then:  TODO assert the required outcome
        raise NotImplementedError
