"""HC5: SMS provider is down when a payment completes

Required outcome: Payment still completes; SMS retried 3 times and finally marked UNDELIVERED.

Mock behaviour: Nirmeen: SMS up/down switch
Code owner:     Sama (notifications retry)
"""

import pytest

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]


class TestHC5:
    @pytest.mark.skip(reason="HC5: waiting for implementation (Sama (notifications retry))")
    def test_hc5_sms_down(self, funded_wallet, billers, clock):
        # Given: TODO set up the situation described above
        # When:  TODO trigger it
        # Then:  TODO assert the required outcome
        raise NotImplementedError
