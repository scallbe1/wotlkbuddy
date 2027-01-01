"""The operator 20261231: 'if we are going to accept timed quests we should be ready to commit to it immediately'."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import goal_commitment, group_quests, pace, quest_batching as qb, timed_quests as tq
from wotlkbuddy.questing.profile import OrderStep, QuestingProfile

ZAMAH, HARPIES = 853, 867


def quest(quest_id, title, *, complete=False, failed=False, level=15):
    return NS(quest_id=quest_id, title=title, level=level, complete=complete, failed=failed, objectives=())


def mage(*quests):
    return NS(player=NS(level=16, guid='g', dead=False, in_combat=False), truncated=False, quests=quests,
              quest_completions=(), resources=NS(free_bag_slots=9, race_token='Scourge', class_token='MAGE'))


@pytest.fixture(autouse=True)
def _clean():
    pace.reset()
    yield
    pace.reset()


def asks():
    return NS(_continuous_training_check=True, only='objectives', _goal_memory={}, _quest_deferrals={}, _delivery_deferrals={})


def test_it_is_not_taken_while_he_has_others_to_finish(monkeypatch):
    assert tq.limits()[ZAMAH] == 2700 and HARPIES not in tq.limits()
    monkeypatch.setattr(pace, 'finishing', lambda: True)
    assert not group_quests.takes(ZAMAH, 20) and group_quests.takes(HARPIES, 20)
    monkeypatch.setattr(pace, 'finishing', lambda: False)
    assert group_quests.takes(ZAMAH, 20)


def test_once_taken_it_comes_before_everything(monkeypatch):
    """Live 20261231-235121: 3,000 yards away, it waited behind Harpy Raiders and then Centaur Bracers."""
    steps = tuple(OrderStep('turnin', quest_id=i, name=n, entry=e, npc_name=f'N{e}', world_position=Vec3(x, 0., 0.), supported=True)
                  for i, n, e, x in ((ZAMAH, 'Apothecary Zamah', 3419, 3000.), (HARPIES, 'Harpy Raiders', 3449, 20.)))
    profile = QuestingProfile('Barrens', 'x', (), (), steps, .2, 2, ())
    monkeypatch.setattr('wotlkbuddy.questing.escort.running_escort', lambda *a: None)
    him, args, logs = mage(quest(ZAMAH, 'Apothecary Zamah', complete=True), quest(HARPIES, 'Harpy Raiders', complete=True)), asks(), []
    here = NS(map_id=1, position=Vec3(0., 0., 0.))
    assert qb.choose_ready_turnin(args, profile, him, here, log=logs.append).quest_id == ZAMAH
    assert 'time limit' in logs[0]
    assert goal_commitment.errand_waits(args, him, 'Potion restock')
    rank = tq.first(args, him, lambda c: (c.quest_id,))
    assert rank(NS(quest_id=ZAMAH)) < rank(NS(quest_id=1))
    # Not when it is set aside: its way is blocked.
    args._delivery_deferrals['g', ZAMAH] = 1e12
    assert tq.in_hand(args, him) is None


def test_one_he_ran_out_of_time_on_is_dropped_so_that_he_can_take_it_again():
    frames = [mage(quest(ZAMAH, 'Apothecary Zamah', failed=True), quest(HARPIES, 'Harpy Raiders', failed=True))]
    said = []

    def chat(words):
        said.append(words)
        frames[0] = mage(frames[0].quests[1])
    for _ in range(2):
        tq.drop_failed(cap=lambda: frames[0], driver=NS(chat=chat), log=lambda _: None, sleep=lambda _: None)
    assert said == [f'/wbtabandon {ZAMAH}']     # and an ordinary quest that failed is left alone
    assert tq.running(mage(quest(ZAMAH, 'x', failed=True))) is None


def test_the_short_log_says_so():
    from wotlkbuddy.live.plain_log import PlainLog
    line = "'Apothecary Zamah' has a time limit: it comes before everything else"
    assert PlainLog().words(line) == line
