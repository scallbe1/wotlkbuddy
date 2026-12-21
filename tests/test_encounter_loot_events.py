from wotlkbuddy.live.codec import parse_payload
from wotlkbuddy.questing.interaction import KeyboardQuestInput

def test_kill_event_survives_target_clear_and_deduplicates():
    payload=(b'P\tAarr\t0x000000000000025F\t5\t60\t60\t0\t0\t.2\t.3\t2\t12\tDeathknell\t\t\n'
             b'KD\t1\t0xF1300005E2028AF7\tScarlet Convert\n'
             b'KD\t2\t0xF130000683028B04\tScarlet Magus\nLK\t3\n')
    state=parse_payload(payload,1)
    d=KeyboardQuestInput.__new__(KeyboardQuestInput)
    d.defeated_corpses={}
    d.finished_corpses=set()
    d.seen_kill_events=set()
    d.sync_kills(state)
    assert len(d.defeated_corpses)==2
    g='0xF1300005E2028AF7'
    d.defeated_corpses.pop(g)
    d.finished_corpses.add(g)
    d.sync_kills(state)
    assert g not in d.defeated_corpses
    assert state.loot_sequence==3


def test_missing_corpse_retired_without_claiming_loot_and_new_kill_reopens():
    from wotlkbuddy.questing.encounter_loot import observed_corpse_point
    from types import SimpleNamespace as NS
    from unittest.mock import Mock
    g='0xF1300005E2028AF7'
    d=KeyboardQuestInput.__new__(KeyboardQuestInput)
    d.defeated_corpses={g:(1506,'Scarlet Convert')}
    d.finished_corpses=set()
    d.seen_kill_events={(1,g)}
    d.corpse_retry_after={}
    logs=[]
    missing=Mock(side_effect=RuntimeError('Addon-selected NPC GUID is not in WoW object manager'))
    for stamp in (100.,108.):
        assert observed_corpse_point(d,None,g,missing,d.corpse_retry_after,
                                     lambda:stamp,logs.append) is None
    assert g not in d.defeated_corpses and g in d.retired_corpses
    assert g not in d.finished_corpses and g not in d.corpse_retry_after
    assert len(logs)==1 and 'Loot expired' in logs[0]
    d.remember_defeated(NS(recent_kills=(),player=NS(target_guid=g,target_name='Scarlet Convert'),
                          combat_target=NS(entry_id=1506,dead=True)))
    assert g not in d.defeated_corpses
    d.sync_kills(NS(recent_kills=((2,g,'Scarlet Convert'),)))
    assert g in d.defeated_corpses and g not in d.retired_corpses


def test_transient_missing_corpse_reappears_before_retirement():
    from wotlkbuddy.questing.encounter_loot import observed_corpse_point
    from wotlkbuddy.game.types import Vec3
    from types import SimpleNamespace as NS
    g='corpse'
    d=NS(defeated_corpses={g:(1,'mob')})
    retry={}
    observed_corpse_point(d,None,g,lambda *_:None,retry,lambda:100.,lambda _:None)
    assert retry[g]==108.
    point=Vec3(1,2,3)
    assert observed_corpse_point(d,None,g,lambda *_:point,retry,lambda:109.,lambda _:None)==point
    assert g in d.defeated_corpses and not d.corpse_missing_since and not d.retired_corpses


def test_aggro_recovery_without_navigation_loots_only_nearby(monkeypatch):
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing import session_recovery,session_inventory
    from test_horde_combat_v019 import snap
    state=snap()
    events=[]
    driver=NS()
    def bind(**kwargs):
        assert kwargs['nav'] is None
        driver.loot_nearby_corpses=lambda s:events.append('nearby loot') or s
    monkeypatch.setattr(session_inventory,'bind_encounter_loot',bind)
    assert session_recovery.loot_after_settled_aggro(state,cap=lambda:state,
        driver=driver,pid=77,log=lambda _:None) is state
    assert events==['nearby loot']


def test_aggro_recovery_walks_to_corpses_when_the_run_has_navigation(monkeypatch,tmp_path):
    # Live 20261221-010933: a worg 7.6 yards away was left, 'no navigation available'.
    from types import SimpleNamespace as NS
    from unittest.mock import Mock
    from wotlkbuddy.questing import session_recovery,session_inventory
    from wotlkbuddy.navigation import proxy
    from test_horde_combat_v019 import snap
    state=snap()
    dll,python=tmp_path/'Navigation.dll',tmp_path/'python.exe'
    dll.touch()
    python.touch()
    nav=object()
    worker=Mock()
    worker.__enter__=Mock(return_value=nav)
    worker.__exit__=Mock(return_value=False)
    monkeypatch.setattr(proxy,'NavigationProxy',lambda *a:worker)
    seen=[]
    driver=NS()
    def bind(**kwargs):
        seen.append(kwargs['nav'])
        driver.loot_nearby_corpses=lambda s:s
    monkeypatch.setattr(session_inventory,'bind_encounter_loot',bind)
    session_recovery.loot_after_settled_aggro(state,cap=lambda:state,driver=driver,pid=77,
        log=lambda _:None,args=NS(nav_dll=dll,python32=python))
    assert seen==[nav]
    worker.__exit__.assert_called_once()


def test_extended_world_hover_record_preserves_legacy_and_exact_corpse_guid():
    from wotlkbuddy.live.codec import parse_payload
    base=b'P\tAarr\t0x000000000000025F\t5\t60\t60\t0\t0\t.2\t.3\t2\t12\tDeathknell\t\t\n'
    legacy=parse_payload(base+b'G\tDoom Weed\t0\n',1)
    assert legacy.mouse_world_name=='Doom Weed' and legacy.mouse_world_dead is None
    exact=parse_payload(base+b'G\tScarlet Convert\t0\t0xF1300005E2028AF7\t1\n',2)
    assert exact.mouse_world_dead and exact.mouse_world_guid=='0xF1300005E2028AF7'


def test_hover_select_requires_two_exact_dead_guid_frames():
    from types import SimpleNamespace as NS
    from unittest.mock import Mock
    from wotlkbuddy.questing.encounter_loot import hover_select_corpse
    guid='0xF1300005E2028AF7'
    def frame(g,dead=True,selected=False):
        return NS(mouse_world_guid=g,mouse_world_dead=dead,spell_targeting=False,
            player=NS(in_combat=False,target_guid=guid if selected else ''))
    mouse=Mock()
    driver=NS(corpse_mouse=lambda:mouse)
    # The first new frame after each move may predate it and is not judged:
    # a corpse seen only there must not count, and a miss there must not
    # move the probe on.
    frames=iter([frame(guid),frame('wrong'),           # point 1: stale hit, settled miss
                 frame(''),frame(guid),frame('wrong'),  # point 2: one exact frame only
                 frame('wrong'),frame(guid),frame(guid),frame(guid,selected=True)])
    result,_=hover_select_corpse(frame(''),None,guid,1506,driver=driver,
        fresh=lambda _: (next(frames),None),exact=lambda s,g,e:s.player.target_guid==g,log=Mock())
    assert result.player.target_guid==guid
    mouse.left_click.assert_called_once()


def test_ordinary_corpse_approach_tries_alternate_projected_slope():
    from types import SimpleNamespace as NS
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.encounter_loot import corpse_route,corpse_approach_limit
    origin=Vec3(0,0,0)
    body=Vec3(18,0,4.2)
    where=NS(position=origin,map_id=0)
    calls=[]
    def find(m,a,b):
        calls.append(b)
        return (a,a) if len(calls)==1 else (a,b)
    nav=NS(nearest_point=lambda m,p:p,find_path=find)
    path,dest=corpse_route(nav,where,body,radius=2.5,log=lambda _:None)
    assert len(calls)==2 and path[-1].distance_to(body)<=3.5
    assert corpse_approach_limit(NS(),1506,False)==40


class EmptyCorpseDriver:
    def __init__(self, corpse_guid):
        self.defeated_corpses = {corpse_guid: (1506, 'Vile Bat')}
        self.finished_corpses = set()
        self.corpse_retry_after = {}
        self.interacts = 0

    def sync_kills(self, state):
        pass

    def remember_defeated(self, state):
        pass

    def emergency_stop_requested(self):
        return False

    def wow_is_foreground(self):
        return True

    def interact(self):
        self.interacts += 1

    def chat(self, command):
        pass


def _empty_corpse_frames(driver, cg, *, open_after_second_interact=False):
    from dataclasses import replace
    from test_horde_combat_v019 import snap
    base = snap()
    player = replace(base.player, target_guid=cg)
    corpse_target = replace(base.combat_target, entry_id=1506, dead=True)
    counter = {'seq': 0}

    def sample():
        counter['seq'] += 1
        loot_open = open_after_second_interact and driver.interacts >= 2
        return (replace(base, sequence=counter['seq'], player=player,
                        combat_target=corpse_target, loot_open=loot_open,
                        loot_count=(2 if loot_open else 0)),
                _corpse_where())
    return sample


def _corpse_where():
    from wotlkbuddy.live.world_position import WorldPosition
    return WorldPosition('0x000000000000025F', 0, 0., 0., 0., 0., 1)


def test_exact_empty_corpse_retires_after_one_reinteract():
    from wotlkbuddy.questing.encounter_loot import loot_encounter
    cg = '0xF1300005F60004E4'
    driver = EmptyCorpseDriver(cg)
    sample = _empty_corpse_frames(driver, cg)
    logs = []
    loot_encounter(initial=sample()[0], sample=sample, driver=driver, nav=None,
                   corpse_position=lambda s, g: __import__(
                       'wotlkbuddy.game.types', fromlist=['Vec3']).Vec3(2., 0., 0.),
                   log=logs.append, sleep=lambda _s: None, now=lambda: 0.)
    assert cg in driver.finished_corpses
    assert cg not in driver.defeated_corpses
    assert cg not in driver.corpse_retry_after
    assert driver.interacts == 2
    assert any('retiring as empty' in m for m in logs)
    assert not any('corpse remains pending' in m for m in logs)


def test_corpse_opening_only_on_reinteract_stays_pending_not_empty():
    from wotlkbuddy.questing.encounter_loot import loot_encounter
    from wotlkbuddy.game.types import Vec3
    cg = '0xF1300005F60004E4'
    driver = EmptyCorpseDriver(cg)
    sample = _empty_corpse_frames(driver, cg, open_after_second_interact=True)
    logs = []
    loot_encounter(initial=sample()[0], sample=sample, driver=driver, nav=None,
                   corpse_position=lambda s, g: Vec3(2., 0., 0.),
                   log=logs.append, sleep=lambda _s: None, now=lambda: 0.)
    assert cg not in driver.finished_corpses
    assert cg in driver.defeated_corpses
    assert not any('retiring as empty' in m for m in logs)
    assert any('corpse remains pending' in m for m in logs)


def test_hover_select_reports_probe_miss_without_clicking():
    from types import SimpleNamespace as NS
    from unittest.mock import Mock
    from wotlkbuddy.questing.encounter_loot import hover_select_corpse
    guid = '0xF1300005E2028AF7'
    other = '0xF1300005E2099999'

    def frame():
        return NS(mouse_world_guid=other, mouse_world_dead=True,
                  spell_targeting=False,
                  player=NS(in_combat=False, target_guid=''))
    mouse = Mock()
    driver = NS(corpse_mouse=lambda: mouse)
    logs = []
    result, _ = hover_select_corpse(frame(), None, guid, 1506, driver=driver,
        fresh=lambda _s: (frame(), None),
        exact=lambda *_: False, log=logs.append)
    mouse.left_click.assert_not_called()
    assert not result.player.target_guid
    assert logs and 'did not hold' in logs[0] and guid in logs[0]


def test_hover_select_reports_missing_bind_only_once():
    from types import SimpleNamespace as NS
    from unittest.mock import Mock
    from wotlkbuddy.questing.encounter_loot import hover_select_corpse
    driver = NS()
    state = NS(player=NS(in_combat=False))
    logs = []
    hover_select_corpse(state, None, 'cg', 1, driver=driver,
                        fresh=Mock(), exact=Mock(), log=logs.append)
    hover_select_corpse(state, None, 'cg', 1, driver=driver,
                        fresh=Mock(), exact=Mock(), log=logs.append)
    assert len(logs) == 1 and 'hover-select unavailable' in logs[0]


def test_no_space_deferral_counts_toward_bag_pressure():
    from dataclasses import replace as dreplace
    from wotlkbuddy.questing.encounter_loot import loot_encounter
    from wotlkbuddy.game.types import Vec3
    from test_horde_combat_v019 import snap
    cg = '0xF1300005F60004E4'
    driver = EmptyCorpseDriver(cg)
    base = snap()
    full = dreplace(base, resources=dreplace(base.resources, free_bag_slots=0),
                    sequence=1)

    def sample():
        return full, _corpse_where()
    logs = []
    loot_encounter(initial=full, sample=sample, driver=driver, nav=None,
                   corpse_position=lambda s, g: Vec3(2., 0., 0.),
                   log=logs.append, sleep=lambda _s: None, now=lambda: 0.)
    assert driver.loot_no_space == 1
    assert driver.interacts == 0
    assert any('no free bag slots' in m for m in logs)


def test_bag_pressure_service_binds_on_the_inventory_instance():
    # The live wiring in cli.py calls this through the SessionInventory
    # instance; a signature that only works when called as a plain function
    # crashed the first continuous run (TypeError on self).
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.session_inventory import SessionInventory
    driver = NS(loot_no_space=1)
    frames = [NS(resources=NS(free_bag_slots=0)), NS(resources=NS(free_bag_slots=3))]
    calls = []
    logs = []
    SessionInventory({}).bind_bag_pressure_service(
        driver=driver, cap=lambda: frames.pop(0),
        ensure_space=lambda **kw: calls.append(kw), log=logs.append)
    state = driver.service_bag_pressure(None)
    assert state.resources.free_bag_slots == 3
    assert calls == [{'force_sale': True}]
    assert getattr(driver, 'bag_pressure_until', 0.) == 0.
    assert logs == []


def test_a_sheep_is_not_cast_for_a_first_kill_beyond_fireball_range():
    from types import SimpleNamespace as NS
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.combat.crowd_control import cast_control
    me=NS(position=Vec3(-216.44,1181.33,63.46))
    protector=NS(entry=1912,guid='p',name='Dalaran Protector',position=Vec3(-229.91,1136.23,58.75))
    apprentice=NS(entry=1867,guid='a',name='Dalaran Apprentice',position=Vec3(-222.29,1160.31,60.32))
    state=NS(player=NS(in_combat=False,dead=False,target_guid='a'),
             combat_target=NS(entry_id=1867,attackable=True,dead=False,health=241,reaction=2))
    casts,logs=[],[]
    driver=NS(combat_position=lambda s:me,cast_action_spell=lambda *a:casts.append(a),
              chat=lambda c:casts.append(c))
    denied=NS(allowed=False)
    state,plan=cast_control(state,protector,apprentice,NS(spell='Polymorph'),NS(enemies=(protector,apprentice)),
                            denied,driver=driver,fresh=lambda s:s,log=logs.append)
    assert not casts and plan.allowed and plan.enemies==(apprentice,)
    assert any('47 yards' in line for line in logs)
