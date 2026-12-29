"""Teleport: Orgrimmar and Undercity: learned and stocked in passing, cast when that is quicker."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.capture import TransientFrameUnavailable
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.professions.catalog import Professions
from wotlkbuddy.questing import crossing, stuck_exit, teleport as tp
from wotlkbuddy.questing.interaction import KeyboardQuestInput
from wotlkbuddy.questing.merchant import safe_sale_candidates

ORGRIMMAR, UNDERCITY = tp.teleports()
NEAR_THUUL = Vec3(1431., -4383., 25.)
FAR = Vec3(2094., -3520., 65.)


def state(known=0, runes=0, *, money=101058, level=25, cooldown=900, combat=False, casting=None):
    return NS(player=NS(guid='me', level=level, dead=False, in_combat=combat), truncated=False,
              resources=NS(race_token='Scourge', class_token='MAGE', money_copper=money),
              professions=Professions(0, 0, 0, 0, 0, False, -1, {tp.RUNE: runes}, known),
              hearth=NS(cooldown_remaining=cooldown, bind_name='Tarren Mill', bind_map_id=None), current_cast_name=casting)


class Spawns:
    AT = {5958: NEAR_THUUL, 3323: Vec3(1745., -4318., 34.), 2492: UNDERCITY.landing}

    def find(self, entry, map_id, limit):
        there = 0 if entry == 2492 else 1
        return (NS(position=self.AT[entry]),) if entry in self.AT and map_id == there else ()


class Client:
    """Casting takes ten seconds; then a loading screen; then he stands at the landing."""
    def __init__(self, st, world, *, works=True):
        self.st, self.world, self.t, self.works, self.sent, self.at = st, world, 0., works, [], None
        self.hearth_memory = {}

    emergency_stop_requested = staticmethod(lambda: False)
    wow_is_foreground = staticmethod(lambda: True)
    def now(self): return self.t
    def sleep(self, s): self.t += s

    def chat(self, text):
        self.sent.append(text)
        self.at = self.t if self.works else None

    def capture(self):
        since = None if self.at is None else self.t-self.at
        if since is not None and since > 10:
            if since < 13:
                raise TransientFrameUnavailable('loading')
            spell = next(t for t in tp.teleports() if t.name == self.sent[-1][6:])
            self.world = NS(map_id=spell.map_id, position=spell.landing)
        self.st.current_cast_name = self.sent[-1][6:] if since is not None and since <= 10 else None
        return self.st

    def position(self, _):
        return 1, self.world

    def io(self):
        return dict(capture=self.capture, driver=self, log=lambda _: None, now=self.now, sleep=self.sleep)


def test_he_arrives_through_the_loading_screen():
    c = Client(state(1, 2), NS(map_id=1, position=FAR))
    _, where = tp.cast(ORGRIMMAR, position=c.position, **c.io())
    assert c.sent == ['/cast Teleport: Orgrimmar'] and where.position == ORGRIMMAR.landing


def test_a_refused_cast_is_given_up_quickly_and_not_repeated():
    c = Client(state(2, 2), NS(map_id=1, position=FAR), works=False)
    assert not tp.to_map(c.st, 0, position=c.position, **c.io()) and c.t < 6
    assert not tp.to_map(c.st, 0, position=c.position, **c.io()) and len(c.sent) == 1
    with pytest.raises(LiveControlError):
        tp.cast(UNDERCITY, position=c.position, **{**c.io(), 'capture': lambda: state(2, 0)})


def test_only_with_the_spell_and_a_rune():
    assert tp.castable(state(1, 1)) == (ORGRIMMAR,) and tp.castable(state(3, 1)) == (ORGRIMMAR, UNDERCITY)
    assert not tp.castable(state(1, 0)) and not tp.castable(state(0, 5)) and not tp.castable(state(-1, 5))
    assert not tp.castable(NS(player=None)) and not tp.castable(state(1, 1, combat=True))


@pytest.fixture
def straight(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.hearth_travel.walking_cost', lambda nav, m, a, b, danger=None: a.distance_to(b))


def test_it_goes_when_that_saves_time_and_not_otherwise(straight):
    for goal, went in ((Vec3(1500., -4300., 30.), True), (Vec3(2094., -3300., 65.), False), (Vec3(2500., -2500., 90.), False)):
        c = Client(state(1, 2), NS(map_id=1, position=FAR))
        got = tp.quicker(c.st, c.world, goal, nav=None, world_position=c.position, **c.io())
        assert bool(got) is went and bool(c.sent) is went


def test_a_ready_hearthstone_that_is_as_good_comes_first(straight, monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.hearth_travel.bound_anchor', lambda *a: (6929, ORGRIMMAR.landing))
    for cooldown, went in ((0, False), (900, True)):
        c = Client(state(1, 2, cooldown=cooldown), NS(map_id=1, position=FAR))
        assert bool(tp.quicker(c.st, c.world, NEAR_THUUL, nav=None, world_position=c.position, **c.io())) is went


def test_stuck_with_no_hearthstone_he_leaves_by_teleport_once_every_half_hour(monkeypatch):
    monkeypatch.setattr(stuck_exit, 'start_over_from_the_inn', lambda *a, **k: False)
    for t in range(2):
        c = Client(state(1, 3), NS(map_id=1, position=FAR))
        c.hearth_memory['stuck_cycles'] = 4
        goal = Vec3(2310., -2554., 102.)
        assert tp.quicker(c.st, c.world, goal, nav=None, world_position=c.position, **c.io()) is None  # a new goal
        c.hearth_memory['stuck_cycles'] = 5
        first = tp.quicker(c.st, c.world, goal, nav=None, world_position=c.position, **c.io())
        assert first[1].position == ORGRIMMAR.landing and c.hearth_memory['stuck_cycles'] == 0
        c.hearth_memory['stuck_cycles'] = 4
        assert tp.leave_stuck_place(c.st, NS(map_id=1, position=FAR), position=c.position, **c.io()) is None


def test_the_teleport_replaces_the_zeppelin(monkeypatch):
    there = next(c for c in crossing.crossings() if c.to_map == 0)
    monkeypatch.setattr(crossing, 'due', lambda *a: there)
    monkeypatch.setattr(tp, 'to_map', lambda state, map_id, **k: map_id == 0)
    report = {}
    assert crossing.change_continent(profile=None, profiles_root=None, location=lambda: (state(2, 1), NS(map_id=1)), cap=None,
                                     driver=None, nav=None, db=None, pid=1, report=report, log=lambda _: None, riding=None)
    assert report['crossing'] == {'from_map': 1, 'to_map': 0}


def test_in_the_city_he_learns_it_and_then_buys_runes(straight):
    st, calls = state(), []
    c = Client(st, NS(map_id=1, position=ORGRIMMAR.landing))

    def visit(*, npc_name, service, **_):
        calls.append(npc_name)
        service('there')

    def train(*, name_filter, **_):
        assert name_filter('Teleport: Orgrimmar', '') and not name_filter('Portal: Orgrimmar', '')
        st.professions = st.professions._replace(teleports=1)

    def buy(packs, seller, **_):
        calls.append((packs, seller.entry))
        st.professions = st.professions._replace(held=dict(packs))
    kw = dict(cap=lambda: st, driver=c, location=lambda: (st, c.world), pid=1, nav=None, db=Spawns(),
              log=lambda _: None, visit=visit, train=train, buy=buy)
    assert tp.in_the_city(**kw) and calls == ['Thuul', 'Horthus', ({tp.RUNE: 5}, 3323)]
    assert not tp.in_the_city(**kw)


@pytest.mark.parametrize('st, at', [
    (state(level=19), ORGRIMMAR.landing), (state(money=3000), ORGRIMMAR.landing),
    (state(-1), ORGRIMMAR.landing), (state(), Vec3(-430., -2600., 96.)), (state(1, 2), ORGRIMMAR.landing)])
def test_no_business_there(straight, st, at):
    """Too low, too poor, an older addon, another town, or runes enough."""
    assert tp.errand(st, NS(map_id=1, position=at), nav=None, spawns=Spawns()) is None


def test_the_commands_are_allowed_and_a_rune_is_not_sold():
    typed = []
    kb = KeyboardQuestInput.__new__(KeyboardQuestInput)
    for text in ('/cast Teleport: Undercity', '/wbtbuyvials 17031 3323 5'):
        try:
            kb.chat(text)
        except ValueError:
            raise
        except AttributeError:
            typed.append(text)      # past the allow-list, to the keyboard this test has not got
    assert len(typed) == 2
    with pytest.raises(ValueError):
        kb.chat('/cast Portal: Orgrimmar')
    rune = NS(vendor_price=250, item_id=tp.RUNE, quest_flag=0, locked=False, quality=1, equip_loc='VENDOR_JUNK')
    other = NS(**{**vars(rune), 'item_id': 4461})
    st = NS(inventory_sale_scan=True, equipped_armor=(), bag_armor=(), merchant_items=(rune, other), gear_scan_complete=True,
            merchant_open=True, merchant_scan_complete=True, resources=NS(), truncated=False)
    assert safe_sale_candidates(st, protected_item_ids=frozenset()) == (other,)
