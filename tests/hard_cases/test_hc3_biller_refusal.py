"""HC3: AquaCo refuses with an error code

Required outcome: Payment becomes Failed, hold is released (once), customer gets an SMS with a clear reason.

Mock behaviour: Nirmeen: AquaCo reject-with-code control
Code owner:     Sama (error mapping + SMS) + Abdallah (release)
"""

import pytest

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]


class TestHC3:
    @pytest.mark.skip(
        reason="HC3: waiting for implementation (Sama (error mapping + SMS) + Abdallah (release))"
    )
    def test_hc3_biller_refusal(self, funded_wallet, billers, clock):
        # Given: TODO set up the situation described above
        # When:  TODO trigger it
        # Then:  TODO assert the required outcome
        raise NotImplementedError
