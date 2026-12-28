"""Live 20261227-183637, Freedom to Ruul: he hit the Ursa on Ruul, found nobody on himself, and left him to it."""
from types import SimpleNamespace as NS

import pytest
from test_escort import Clock, ROUTES, ERLAND_XML, erland, quest, state

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import CombatInterrupted
from wotlkbuddy.live.world_position import NearbyCreature
from wotlkbuddy.questing import defense, escort as E, ward

RUUL, URSA, TOTEMIC, GUARD = ('0xF130003212000001', '0xF130000F51030E25', '0xF130000F52030E26', '0xF130000F51000009')
HERE = Vec3(0., 0., 0.)


@pytest.fixture(autouse=True)
def nobody_escorted():
    ward.release()
    yield
    ward.release()


def creature(guid, x, target='', health=600, on_him=False):
    return NearbyCreature(guid, (int(guid, 16) >> 24) & 0xFFFFFF, Vec3(x, 0., 0.), health, 83, 23, on_him=on_him, target=target)


class Fight:
    """The game: names select the nearest of that name, Tab the next one round."""
    def __init__(self, *rows):
        self.rows, self.target, self.sequence, self.said = [creature(RUUL, 4.), *rows], '', 0, []
        self.names = {3921: 'Thistlefur Ursa', 3922: 'Thistlefur Totemic'}
        self.driver = NS(awareness=NS(read=lambda s, c: tuple(self.rows), names=self.names),
                         combat_position=lambda s: NS(position=HERE), target_objective_name=self.select, chat=self.chat)

    def select(self, name):
        near = [m for m in self.rows if self.names.get(m.entry) == name]
        self.target = min(near, key=lambda m: m.position.x).guid
        return True

    def chat(self, text):
        self.said.append(text)
        hostile = [m.guid for m in self.rows[1:]]
        self.target = hostile[(hostile.index(self.target)+1) % len(hostile)] if self.target in hostile else hostile[0]

    def frame(self, _=None, delay=0):
        self.sequence += 1
        mob = next((m for m in self.rows if m.guid == self.target), None)
        shown = mob and NS(entry_id=mob.entry, attackable=True, dead=False, health=mob.health, reaction=2,
                           attacks_player=mob.on_him, level=23)
        return NS(player=NS(guid='me', in_combat=True, dead=False, target_guid=self.target, health=582, max_health=582),
                  combat_target=shown, sequence=self.sequence, target_auras=(), recent_kills=())

    def focus(self):
        return defense.acquire_defensive_focus(self.frame(), driver=self.driver, fresh=self.frame, log=self.said.append,
                                               max_acquire=8, target_guid=None, target_entry=None)


@pytest.fixture
def plain_fight(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.combat.controlled_recovery.recover_controlled', lambda s, **k: (s, False))
    monkeypatch.setattr('wotlkbuddy.questing.emergency_disengage.disengage_if_overmatched', lambda s, **k: (s, False))


def test_he_fights_who_is_after_the_one_he_escorts(plain_fight):
    fight = Fight(creature(GUARD, 3.), creature(URSA, 6., target=RUUL))     # a camp guard of the same name is nearer
    with pytest.raises(CombatInterrupted):
        fight.focus()                                                       # as it was
    ward.watch_over(fight.rows[0], 'Ruul Snowhoof')
    fight.target = ''
    now, authorized = fight.focus()
    assert authorized and now.player.target_guid == URSA
    assert defense.still_authorized(now, URSA, 3921, fight.driver) and not ward.goes_for_ward(GUARD)


def test_the_one_on_himself_comes_first(plain_fight):
    fight = Fight(creature(URSA, 6., target=RUUL, health=100), creature(TOTEMIC, 9., target='me', on_him=True))
    ward.watch_over(fight.rows[0], 'Ruul Snowhoof')
    assert fight.focus()[0].player.target_guid == TOTEMIC


def test_with_nobody_after_them_no_bystander_is_picked(plain_fight):
    fight = Fight(creature(GUARD, 3.))
    ward.watch_over(fight.rows[0], 'Ruul Snowhoof')
    with pytest.raises(CombatInterrupted):
        fight.focus()
    assert '/targetenemy' not in fight.said and fight.target == ''


def test_the_ordinary_search_is_back_when_he_is_gone():
    fight = Fight(creature(URSA, 6., target=RUUL))
    ward.watch_over(fight.rows[0], 'Ruul Snowhoof')
    del fight.rows[0]
    assert ward.next_attacker(fight.frame(), driver=fight.driver, fresh=fight.frame, log=print)[1] is False


def test_a_camp_guard_who_has_not_noticed_them_is_no_threat():
    ward.watch_over(creature(RUUL, 0.), 'Ruul Snowhoof')
    guard, ursa = creature(GUARD, 3.), creature(URSA, 20., target=RUUL)
    assert E.threat_to(HERE, [guard]) is None and E.threat_to(HERE, [guard, ursa]) is ursa
    unread = NS(guid='x', health=5, position=Vec3(3., 0., 0.))
    assert E.threat_to(HERE, [unread]) is unread


def test_a_fight_that_lost_its_target_does_not_end_the_escort():
    clock, logs = Clock(), []
    frames = iter([state([quest()], combat=True), state([quest()], combat=True), state([quest(complete=True)])])

    def defend(_):
        raise CombatInterrupted('Aggro persists but no exact living attacker could be verified')
    done = E.follow(erland(), cap=lambda: next(frames), position=lambda s: NS(position=HERE, map_id=0),
                    census=lambda s, w: [NS(entry=1978, guid=RUUL, position=HERE, health=100)], enemies=None, walk=None,
                    engage=None, defend=defend, log=logs.append, sleep=clock.sleep, now=clock)
    assert done.quests[0].complete and sum('staying with' in line for line in logs) == 2


def test_an_absent_escort_is_not_a_failed_try_and_is_looked_for_later(monkeypatch):
    from xml.etree import ElementTree as ET
    from wotlkbuddy.questing.npc_visit import NpcTargetUnavailable
    from wotlkbuddy.questing.quest_offers import ACCEPTED_AT
    ACCEPTED_AT.pop(435, None)
    clock, args, journal = Clock(), NS(), [quest()]
    clock.t = 1000.
    monkeypatch.setattr(E, 'monotonic', clock)

    def visit(*a, **k):
        raise NpcTargetUnavailable('not there')
    with pytest.raises(NpcTargetUnavailable):
        E.run_escort(erland(), args=args, profile=None, cap=lambda: state(journal), log=lambda _: None,
                     driver=NS(chat=lambda c: journal.clear()), nav=None, db=None, pid=1, visit=visit, take=None,
                     follow_kwargs={}, sleep=clock.sleep, now=clock)
    memory, catalog = args._escort_memory, NS(records={435: ET.fromstring(ERLAND_XML)})
    assert memory[('me', 435)] == 0
    look = lambda: E.pending_escort(state([quest()]), NS(position=HERE), catalog, memory, routes=ROUTES)
    assert look() is None
    clock.t += 301
    assert look() is not None


@pytest.mark.parametrize('mana,visits', [(1070, 2), (1750, 1)])
def test_he_rests_beside_an_escort_before_taking_it(monkeypatch, mana, visits):
    from wotlkbuddy.questing import escort_session as S
    seen, rests = [], []
    monkeypatch.setattr('wotlkbuddy.questing.escort_sweep.clear_the_way_for', lambda *a, **k: False)
    here = NS(player=NS(health=582, max_health=582), resources=NS(mana=mana, max_mana=1755))
    monkeypatch.setattr('wotlkbuddy.questing.npc_visit.visit_npc', lambda **k: seen.append(k['npc_id']) or here)
    monkeypatch.setattr('wotlkbuddy.combat.mage_supplies.maintain_mage_supplies', lambda **k: rests.append(k['mana_goal']))
    assert S.visit_rested(npc_id=12818, npc_name='Ruul Snowhoof', capture=None, driver=None) is here
    assert len(seen) == visits and len(rests) == visits-1
    S.visit_rested(npc_id=12724, npc_name='Pixel', capture=None, driver=None)
    assert len(rests) == visits-1
