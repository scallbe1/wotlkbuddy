from dataclasses import replace
from unittest.mock import Mock

import pytest

from wotlkbuddy.questing.bag_pressure import BagSpaceRequired, recover_hunt_bag_space
from test_gameobject_quests_v032 import Game


class GatheringGame(Game):
    def __init__(self, slots):
        super().__init__()
        self.slots=slots
        self.probes=0

    def capture(self):
        state=super().capture()
        return replace(state,resources=replace(state.resources,free_bag_slots=self.slots))

    def move(self,x,y):
        self.probes+=1
        super().move(x,y)

    def right_click(self):
        super().right_click()
        self.slots-=1


@pytest.mark.parametrize('slots',[0,1])
def test_gathering_without_reserve_does_not_probe_or_click(slots):
    game=GatheringGame(slots)
    with pytest.raises(BagSpaceRequired,match='ground-object work'):
        game.run()
    assert game.clicks==game.probes==0


def test_gather_yields_to_vendor_after_first_item_consumes_reserve():
    game=GatheringGame(2)
    report={}
    def vendor():
        game.slots=8
    with recover_hunt_bag_space(ensure_space=vendor,cap=game.capture,report=report,log=Mock()):
        game.run()
        pytest.fail('gathering must yield before another interaction')
    assert game.clicks==1
    assert report['bag_space_recovery']==dict(status='recovered',before_free=1,after_free=8)
    assert game.run().objectives_complete
    assert game.clicks==2
