from types import SimpleNamespace as NS
from wotlkbuddy.questing.session_training import training_priority
from wotlkbuddy.questing.training_goals import TrainingGoal


def goal_at(level, pending=()):
    """A real audit record, so the travel rule is tested against the real one."""
    return TrainingGoal(level, 1000, 5, tuple(pending), 'Trainer', 1, 0,
                        (0.0, 0.0, 0.0), 0.0)


def test_odd_level_does_not_require_round_trip_after_completed_even_level(monkeypatch):
    state=NS(player=NS(guid='player',name='Aarr',level=9),
             resources=NS(money_copper=1000,free_bag_slots=5))
    monkeypatch.setattr('wotlkbuddy.questing.session_training.load_goal',
                        lambda *_: goal_at(8))
    monkeypatch.setattr('wotlkbuddy.questing.session_training.estimated_vendor_copper',lambda *_:0)
    args=NS(_continuous_training_check=True)
    def priority():
        return training_priority(args,cap=lambda:state,quest_profile=None,log=lambda _:None)[2]
    assert not priority()
    state.player.level=10
    assert priority()
    # A recorded outstanding rank is a reason to go back at any level.
    monkeypatch.setattr('wotlkbuddy.questing.session_training.load_goal',
                        lambda *_: goal_at(8, (('Fireball','Rank 2',100),)))
    state.player.level=9
    assert priority()
