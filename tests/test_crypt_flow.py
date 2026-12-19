"""Live 20261219-013549: camera sweeps every step, rest walks after easy fights, stalls at an unseen pick."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.awareness import MISS_RETRY, note_miss, retry_due
from wotlkbuddy.questing.patrol_hold import camp_levels, require_camp_pull


def test_a_guid_that_could_not_be_selected_is_not_swept_again_for_a_while():
    logs = []
    aw = NS(log=logs.append)
    assert retry_due(aw, 'g', 0.)
    note_miss(aw, 'g', 0.)
    assert not retry_due(aw, 'g', 10.) and not retry_due(aw, 'g', 20.)
    assert len(logs) == 1 and 'no camera sweep or Tab' in logs[0]
    assert retry_due(aw, 'g', MISS_RETRY) and retry_due(aw, 'other', 10.)


def mob(level, entry=1534):
    return NS(level=level, entry=entry)


def test_rest_levels_follow_the_threat():
    me = NS(level=14)
    assert camp_levels(me, [mob(9), mob(10), mob(11)]) == (.60, .50)
    assert camp_levels(me, [mob(10), mob(12)]) == (.85, .75)          # one near his level
    assert camp_levels(me, [mob(10, entry=1538)]) == (.85, .75)       # a healer
    assert camp_levels(me, [mob(None)]) == (.85, .75)                 # unknown level
    assert camp_levels(me, []) == (.85, .75)


def enemy(x, z=84.):
    return NS(position=Vec3(x, 0., z))


def test_unopened_pick_takes_the_next_step_only_when_it_is_outside_every_reach():
    logs = []
    d = NS(camp_pull_pending='g', camp_pull_step=(Vec3(0., 0., 84.), (enemy(25.), enemy(30.))))
    state = NS(recent_kills=())
    assert require_camp_pull(d, state, logs.append) is state
    assert 'taking it to see them' in logs[-1]
    d = NS(camp_pull_pending='g', camp_pull_step=(Vec3(0., 0., 84.), (enemy(10.),)))
    with pytest.raises(LiveControlError, match='camp pull not made'):
        require_camp_pull(d, state, logs.append)
