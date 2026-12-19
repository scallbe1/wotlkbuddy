"""Live 20261219-200007: the frame froze and 62 cycles each drank and failed."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat.mage_supplies import SupplyFrameStalled, SupplySession
from wotlkbuddy.live.control import SupplyInterrupted
from wotlkbuddy.live.frame_stall import TelemetryStalled


def frozen_state():
    return NS(truncated=False,sequence=7,
              player=NS(guid='me',dead=False,in_combat=False),
              resources=NS(mana=731,max_mana=885),mage_supplies=NS())


def test_a_frame_that_never_advances_goes_to_the_supervisor_frame_hold():
    state=frozen_state()
    driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    session=SupplySession(capture=lambda:state,driver=driver,guid='me',
                          sleep=lambda _:None,log=lambda _:None)
    with pytest.raises(SupplyFrameStalled) as caught:
        session.fresh(state)
    assert isinstance(caught.value,TelemetryStalled)
    assert isinstance(caught.value,SupplyInterrupted)
