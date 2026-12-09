import pytest
from types import SimpleNamespace as NS

from wotlkbuddy.questing import first_aid, recovery_rest


def state():
    return NS(player=NS(guid='mage', name='Tras', in_combat=False, dead=False),
              mage_supplies=NS(knows_conjure_food=True, knows_conjure_water=True))


@pytest.fixture
def supplies(monkeypatch):
    calls = []
    monkeypatch.setattr(recovery_rest, 'maintain_mage_supplies',
                        lambda **kwargs: kwargs['capture']())
    monkeypatch.setattr(first_aid, 'craft_all_cloth',
                        lambda current, **kwargs: (calls.append(kwargs), current)[1])
    return calls


def run(current, *, short=True, log=lambda *_: None):
    return recovery_rest.round_of_supplies(
        current, 0, short=short, capture=lambda: current, driver=NS(), log=log,
        sleep=lambda *_: None, defend=lambda state: state)


def test_a_rest_window_converts_the_linen_it_is_carrying(supplies):
    _, rounds, used = run(state())
    assert rounds == 1 and used
    assert len(supplies) == 1
    assert supplies[0]['guid'] == 'mage' and supplies[0]['name'] == 'Tras'


def test_a_refused_craft_is_a_log_line_and_not_the_end_of_the_rest(supplies, monkeypatch):
    def refuse(current, **kwargs):
        supplies.append(kwargs)
        raise ValueError('Craft command not accepted')
    monkeypatch.setattr(first_aid, 'craft_all_cloth', refuse)
    messages = []
    _, _, used = run(state(), log=messages.append)
    assert used
    assert any('cloth conversion skipped' in line for line in messages)


def test_no_craft_happens_outside_a_rest_window(supplies):
    run(state(), short=False)
    assert supplies == []
