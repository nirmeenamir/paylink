"""HC6: TopUpNet calls the callback twice with 'success'

Required outcome: Payment completes once; the second callback is ignored and logged.

Mock behaviour: Nirmeen: duplicate-callback option
Code owner:     Sama (ignore duplicate) + Abdallah (state)
"""

import pytest

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]


class TestHC6:
    @pytest.mark.skip(
        reason="HC6: waiting for implementation (Sama (ignore duplicate) + Abdallah (state))"
    )
    def test_hc6_duplicate_callback(self, funded_wallet, billers, clock):
        # Given: TODO set up the situation described above
        # When:  TODO trigger it
        # Then:  TODO assert the required outcome
        raise NotImplementedError
