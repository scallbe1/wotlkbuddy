from types import SimpleNamespace as NS
import pytest

from wotlkbuddy.combat.crowd_control import describe_control_failure, describe_control_opening
from wotlkbuddy.live.codec import parse_payload, TelemetryError
from wotlkbuddy.game.types import Vec3

BASE=b'P\tTras\t0x000000000000025F\t12\t207\t207\t0\t0\t0.5\t0.6\t2\t12\tTirisfal\t\t\n'


def test_ui_error_row_is_optional_and_validated():
    assert parse_payload(BASE,1).ui_error is None
    assert parse_payload(BASE+b'UE\t0\t\t\n',2).ui_error==(0,'','')
    row=b'UE\t5\thealer\tTarget not in line of sight\n'
    assert parse_payload(BASE+row,3).ui_error==(5,'healer','Target not in line of sight')
    with pytest.raises(TelemetryError):
        parse_payload(BASE+row+row,4)


def test_control_failure_requires_fresh_same_target_error():
    logs=[]
    escort=NS(guid='healer')
    baseline=(4,'healer','old error')
    for row in (None,baseline,(5,'other','unrelated error')):
        describe_control_failure(NS(ui_error=row),baseline,escort,logs.append)
        assert 'cause of missing aura unverified' in logs[-1]
    describe_control_failure(NS(ui_error=(5,'healer','Target not in line of sight')),
                             baseline,escort,logs.append)
    assert logs[-1]=='Linked pull client error for healer: Target not in line of sight'


def test_control_opening_reports_both_enemies_and_measured_player_position():
    origin=Vec3(2,3,4)
    state=NS(ui_error=(0,'',''))
    primary=NS(entry=42,position=Vec3(20,3,4))
    escort=NS(entry=43,position=Vec3(25,3,4))
    driver=NS(combat_position=lambda _:NS(map_id=0,position=origin))
    logs=[]
    assert describe_control_opening(state,primary,escort,NS(spell='Polymorph'),
           driver,NS(in_range=True),logs.append)==state.ui_error
    assert 'caster XYZ (2.00,3.00,4.00)' in logs[-1]
    assert 'primary 42 XYZ' in logs[-1] and 'escort 43 XYZ' in logs[-1]
    assert 'spell LOS unverified' in logs[-1]
