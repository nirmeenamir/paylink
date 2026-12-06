"""HC4: Two payments from the same wallet at the same moment; balance covers only one

Required outcome: One succeeds, the other is Rejected; balance never goes negative.

Mock behaviour: not needed
Code owner:     Abdallah (row locking / atomic transaction)
"""

import pytest

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]


class TestHC4:
    @pytest.mark.skip(
        reason="HC4: waiting for implementation (Abdallah (row locking / atomic transaction))"
    )
    def test_hc4_concurrent_payments(self, funded_wallet, billers, clock):
        # Given: TODO set up the situation described above
        # When:  TODO trigger it
        # Then:  TODO assert the required outcome
        raise NotImplementedError
