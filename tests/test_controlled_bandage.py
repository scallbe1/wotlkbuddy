from types import SimpleNamespace as NS

from wotlkbuddy.combat.controlled_recovery import recover_controlled
from wotlkbuddy.combat.crowd_control import LinkedFight,protected_control_target
from wotlkbuddy.combat.mage_profile import POLYMORPH_RULE
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy


BEAR=Enemy('bear',1778,'Bear',Vec3(8,0,0),13,'normal',267)
PRIMARY=Enemy('primary',1769,'Whitescalp',Vec3(2,0,0),12,'normal',180)


def frame(hp=35,*,seq=1,aura=True,bandaged=False,qty=20):
    return NS(sequence=seq,truncated=False,player=NS(guid='tras',target_guid='bear',
        in_combat=True,dead=False,health=hp,max_health=222),
        combat_target=NS(entry_id=1778,attackable=True,dead=False,health=267,reaction=2),
        target_auras=('Polymorph',) if aura else (),recently_bandaged=bandaged,
        mage_supplies=NS(bandage_bag=0,bandage_slot=14,bandage_item_id=2581,bandage_quantity=qty))


def setup(extra=()):
    commands=[]
    fight=LinkedFight(PRIMARY,BEAR,POLYMORPH_RULE,22,primary_dead=True)
    driver=NS(linked_fight=fight,chat=commands.append,
        combat_position=lambda _:NS(map_id=0,position=Vec3(0,0,0)),
        awareness=NS(survey=lambda s,*a,**k:(s,(BEAR,*extra),())),
        emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    return driver,commands


def test_critical_health_bandages_without_breaking_sheep():
    driver,commands=setup((PRIMARY,))  # Nearby potential hostility must not veto First Aid.
    initial=frame()
    assert protected_control_target(initial,driver)
    frames=iter([frame(seq=2),frame(seq=3),*[frame(min(149,35+i*19),seq=i+4,
                      bandaged=True,qty=19) for i in range(1,17)]])
    result,handled=recover_controlled(initial,driver=driver,
        fresh=lambda *_:next(frames),log=lambda _:None,now=lambda:0)
    assert handled and result.player.health==149
    assert commands==['/stopattack','/use [target=player] 0 14']
    assert driver.linked_fight.bandage_attempted
    assert not protected_control_target(result,driver)


def test_recently_bandaged_or_short_window_waits_without_input():
    for blocked,expires in [(True,22),(False,5),(None,22)]:
        driver,commands=setup()
        driver.linked_fight.expires=expires
        result,handled=recover_controlled(frame(bandaged=blocked),driver=driver,
            fresh=lambda *_:frame(seq=2),log=lambda _:None,now=lambda:0)
        assert handled and not commands


def test_actual_incoming_damage_vetoes_bandage_and_lost_aura_stops_channel():
    driver,commands=setup((PRIMARY,))
    _,handled=recover_controlled(frame(hp=72),driver=driver,
        fresh=lambda *_:frame(hp=58,seq=2),log=lambda _:None,now=lambda:0)
    assert not handled and commands==['/stopattack']
    assert not driver.linked_fight.bandage_attempted
    driver,commands=setup()
    frames=iter([frame(seq=2),frame(seq=3),frame(seq=4,aura=False,bandaged=True,qty=19)])
    _,handled=recover_controlled(frame(),driver=driver,
        fresh=lambda *_:next(frames),log=lambda _:None,now=lambda:0)
    assert handled
    assert commands==['/stopattack','/use [target=player] 0 14','/stopcasting']


def test_silverpine_72_hp_with_nearby_hostiles_and_missing_bandage_status():
    driver,commands=setup((PRIMARY,))
    logs=[]
    _,held=recover_controlled(frame(hp=72,bandaged=None),driver=driver,
        fresh=lambda *_:frame(hp=72,seq=2,bandaged=None),log=logs.append,now=lambda:0)
    assert held and not commands
    assert any('telemetry missing' in line for line in logs)


def test_bandage_status_decoder():
    from dataclasses import dataclass
    import pytest
    from wotlkbuddy.live.bandage_telemetry import with_bandage_status
    from wotlkbuddy.live.codec import TelemetryError
    @dataclass
    class Frame:
        payload: bytes
        recently_bandaged: bool | None=None
        player_curse: object = None
        extra_spells: object = None
    decode=with_bandage_status(lambda data,sequence:Frame(data))
    assert decode(b'P\tdata\nBF\t0\n',1)==Frame(b'P\tdata\n',False)
    assert decode(b'BF\t1\n',1).recently_bandaged is True
    assert decode(b'P\tdata\n',1).recently_bandaged is None
    with pytest.raises(TelemetryError):
        decode(b'BF\t0\nBF\t1\n',1)


def test_controlled_bandage_commands_pass_real_keyboard_filter():
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    from unittest.mock import Mock
    import pytest
    keyboard=KeyboardQuestInput.__new__(KeyboardQuestInput)
    keyboard._tap=Mock()
    for command in ('/use [target=player] 0 14','/use [target=player] 4 36',
                    '/use 0 14','/stopcasting'):
        keyboard._tap.reset_mock()
        keyboard.chat(command)
        assert keyboard._tap.call_count==len(command)+2
    for command in ('/use [target=target] 0 14','/use [target=player] 5 14',
                    '/use [target=player] 0 37','/use [target=player] 0 0',
                    '/use [target=player] 0 14; /cast Fireball',
                    '/stopcasting extra'):
        keyboard._tap.reset_mock()
        with pytest.raises(ValueError,match='Only verified'):
            keyboard.chat(command)
        keyboard._tap.assert_not_called()


def test_controlled_recovery_reaches_keyboard_for_bandage_and_channel_cancel():
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    from unittest.mock import Mock
    keyboard=KeyboardQuestInput.__new__(KeyboardQuestInput)
    keyboard._tap=Mock()
    driver,_=setup()
    driver.chat=keyboard.chat
    frames=iter([frame(seq=2),frame(seq=3),frame(seq=4,aura=False,bandaged=True,qty=19)])
    result,handled=recover_controlled(frame(),driver=driver,
        fresh=lambda *_:next(frames),log=lambda _:None,now=lambda:0)
    assert handled and result.sequence==4 and driver.linked_fight.bandage_attempted
    assert keyboard._tap.call_count==sum(len(command)+2 for command in
        ('/stopattack','/use [target=player] 0 14','/stopcasting'))


def test_a_finished_bandage_may_be_channeled_again_in_the_same_fight():
    # The Recently Bandaged aura, not a per-encounter allowance, decides when
    # the next channel is legal. A second bandage was once refused at 17/317 HP
    # while the aura had expired and the bag still held stock.
    driver, commands = setup((PRIMARY,))
    driver.linked_fight.bandage_attempted = True
    frames = iter([frame(seq=2), frame(seq=3),
                   *[frame(min(149, 35 + i * 19), seq=i + 4, bandaged=True, qty=18)
                     for i in range(1, 17)]])
    result, handled = recover_controlled(frame(), driver=driver,
        fresh=lambda *_: next(frames), log=lambda _: None, now=lambda: 0)
    assert handled and '/use [target=player] 0 14' in commands


def test_part_channel_bandages_when_the_sheep_will_not_last_eight_seconds():
    # Live: 41% health, sheep 9s from breaking; the bot waited it out and was
    # hit again. A part channel still heals every second it runs.
    driver,commands=setup()
    driver.linked_fight.expires=9.
    clock=[0.]
    def fresh(previous,delay=.5):
        clock[0]+=delay
        return frame(min(200,previous.player.health+15),seq=previous.sequence+1,
                     bandaged=clock[0]>1.1,qty=19 if clock[0]>1.1 else 20)
    logs=[]
    result,handled=recover_controlled(frame(hp=90),driver=driver,fresh=fresh,
        log=logs.append,now=lambda:clock[0])
    assert handled and result.player.health>90
    assert commands==['/stopattack','/use [target=player] 0 14','/stopcasting']
    assert any('before Polymorph breaks' in line for line in logs)
    # The channel ends a second before the cage breaks (2s grace + 1s).
    assert clock[0]<=9.-2.-1.+.5


def test_too_little_cage_time_still_waits():
    driver,commands=setup()
    driver.linked_fight.expires=5.5
    logs=[]
    _,handled=recover_controlled(frame(hp=90),driver=driver,
        fresh=lambda *_:frame(hp=90,seq=2),log=logs.append,now=lambda:0)
    assert handled and not commands
    assert any('too little time to bandage' in line for line in logs)
