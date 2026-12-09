from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.taxi_execution import book_and_ride,verified_offer
from wotlkbuddy.live.control import LiveControlError


def node(name,x):
    return NS(name=name,map_id=0,position=Vec3(x,0,0))


def frame(seq,riding=False,price=50,visible=True):
    rows=(NS(index=1,name='Here',kind='CURRENT',cost=-1),
          NS(index=2,name='There',kind='REACHABLE',cost=price))
    return NS(sequence=seq,truncated=False,player=NS(guid='owner',dead=False,in_combat=False),
              resources=NS(money_copper=100),
              taxi=NS(riding=riding,complete=visible,rows=rows if visible else ()))


def test_booking_and_verified_arrival_without_movement():
    source,destination=node('Here',0),node('There',500)
    frames=iter([frame(1),frame(2),frame(3,True,visible=False),
                 frame(4,True,visible=False),frame(5,visible=False)])
    commands=[]
    driver=NS(chat=commands.append,emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    def position(s):
        return 7,NS(map_id=0,position=destination.position if s.sequence==5 else source.position)
    state,where=book_and_ride(source=source,destination=destination,expected_guid='owner',
        capture=lambda:next(frames),driver=driver,world_position=position,
        log=lambda _:None,now=lambda:0,sleep=lambda _:None,reserve=25)
    assert commands==['/run TakeTaxiNode(2)']
    assert state.sequence==5 and where.position==destination.position


def test_changed_fare_or_unaffordable_never_books():
    source,destination=node('Here',0),node('There',500)
    assert verified_offer(frame(1,price=99),source,destination,reserve=10) is None
    frames=iter([frame(1),frame(2,price=60)])
    commands=[]
    driver=NS(chat=commands.append,emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    with pytest.raises(LiveControlError,match='changed'):
        book_and_ride(source=source,destination=destination,expected_guid='owner',
            capture=lambda:next(frames),driver=driver,world_position=lambda s:(7,source),
            log=lambda _:None,now=lambda:0,sleep=lambda _:None)
    assert commands==[]
