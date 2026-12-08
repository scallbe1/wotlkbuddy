from types import SimpleNamespace as NS

from wotlkbuddy.horde.object_rewards import matching_panel,enabled,dispatch_object_delivery


def test_object_panel_requires_positive_exact_identity():
    step=NS(quest_id=42,name='Quest')
    def state(qid,title,kind='reward'):
        return NS(dialog=NS(quest_id=qid,title=title,kind=kind))
    assert matching_panel(state(42,''),step,'reward')
    assert matching_panel(state(0,'Quest'),step,'reward')
    assert not matching_panel(state(0,''),step,'reward')
    assert not matching_panel(state(43,'Quest'),step,'reward')
    assert not matching_panel(state(42,'Other'),step,'reward')
    assert not matching_panel(state(42,'Quest','progress'),step,'reward')


def test_object_rewards_are_on_without_being_switched_on(monkeypatch):
    monkeypatch.delenv('WOTLKBUDDY_OBJECT_REWARDS',raising=False)
    assert enabled()


def test_object_rewards_can_still_be_switched_off(monkeypatch):
    # The escape hatch stays: an object receiver that misbehaves live must be
    # retreatable without a code change.
    monkeypatch.setenv('WOTLKBUDDY_OBJECT_REWARDS','0')
    assert not enabled()
    wrapper=dispatch_object_delivery(lambda **kwargs:'ordinary')
    assert wrapper(profile=NS(steps=()),quest_id=42)=='ordinary'
