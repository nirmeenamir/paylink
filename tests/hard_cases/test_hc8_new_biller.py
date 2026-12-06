"""HC8: A new biller must be added

Required outcome: Only a new adapter + configuration are added; existing modules are unchanged.

Mock behaviour: not needed
Code owner:     Sama (adapter + config only)
"""

import pytest

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]


class TestHC8:
    @pytest.mark.skip(reason="HC8: waiting for implementation (Sama (adapter + config only))")
    def test_hc8_new_biller(self, funded_wallet, billers, clock):
        # Given: TODO set up the situation described above
        # When:  TODO trigger it
        # Then:  TODO assert the required outcome
        raise NotImplementedError
