"""HC7: Nightly settlement file lists a payment PayLink has as Failed

Required outcome: Difference is flagged in the reconciliation report for support; status is NOT changed automatically.

Mock behaviour: Nirmeen: settlement file generator
Code owner:     Sama (reconciliation)
"""

import pytest

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]


class TestHC7:
    @pytest.mark.skip(reason="HC7: waiting for implementation (Sama (reconciliation))")
    def test_hc7_settlement_mismatch(self, funded_wallet, billers, clock):
        # Given: TODO set up the situation described above
        # When:  TODO trigger it
        # Then:  TODO assert the required outcome
        raise NotImplementedError
