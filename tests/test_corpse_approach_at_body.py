"""A ghost standing on its own body needs no approach route (tower terrain)."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import death_recovery


def test_route_failure_re_measures_and_skips_search_at_the_body(monkeypatch):
    corpse=Vec3(3000.0,-550.0,120.0)
    stale=Vec3(3060.0,-550.0,120.0)
    at_body=Vec3(3002.0,-551.0,120.5)
    positions=iter([stale,at_body,at_body])
    state=object()
    def observe():
        return state,NS(position=next(positions))
    def find_path(map_id,a,b):
        raise LiveControlError('Nav path unavailable near tower mesh gap')
    logs=[];slept=[]
    monkeypatch.setattr(death_recovery,'scout_reclaim_site',
                        lambda **kw:('chosen-site',False))
    chosen,fallback=death_recovery.approach_and_scout(
        observe=observe,walk=lambda *a,**k:True,corpse=corpse,corpse_map=0,
        nav=NS(find_path=find_path),read_hazards=None,read_spawn_hints=None,
        scout_surroundings=None,sleep=slept.append,now=lambda:0.,log=logs.append,
        breadcrumbs=(),work=lambda _:None)
    assert chosen=='chosen-site' and fallback is False
    assert any('skipping corpse route search' in line for line in logs)
    assert slept==[1.5]


def test_distant_route_failure_retries_once_after_a_fresh_measurement(monkeypatch):
    corpse=Vec3(3000.0,-550.0,120.0)
    positions=iter([Vec3(3400.0,-550.0,120.0),Vec3(3390.0,-550.0,120.0),
                    Vec3(3385.0,-550.0,120.0)])
    state=object()
    def observe():
        return state,NS(position=next(positions))
    attempts=[]
    def find_path(map_id,a,b):
        attempts.append(a)
        raise LiveControlError('Nav path unavailable')
    logs=[];slept=[]
    monkeypatch.setattr(death_recovery,'scout_reclaim_site',
                        lambda **kw:('chosen-site',False))
    import pytest
    with pytest.raises(LiveControlError):
        death_recovery.approach_and_scout(
            observe=observe,walk=lambda *a,**k:True,corpse=corpse,corpse_map=0,
            nav=NS(find_path=find_path,nearest_point=lambda m,p:p),
        read_hazards=None,read_spawn_hints=None,
        scout_surroundings=None,sleep=slept.append,now=lambda:0.,log=logs.append,
        breadcrumbs=(),work=lambda _:None)
    assert any('re-measuring position and retrying' in line for line in logs)
    assert slept==[1.5,2.0]
