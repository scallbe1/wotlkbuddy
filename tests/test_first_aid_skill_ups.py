from types import SimpleNamespace as NS

from wotlkbuddy.questing import first_aid as fa


def supply(skill, linen_bandages=20, linen=10, rank=1, cap=75):
    totals = [0] * 14
    totals[0] = linen_bandages
    return NS(first_aid_skill=skill, first_aid_cap=cap, bandage_rank=rank,
              cloth_totals=(linen, 0, 0, 0, 0, 0, 0), bandage_totals=tuple(totals))


def test_a_full_stack_still_crafts_while_the_recipe_raises_skill():
    # Live Arlan: 20 Linen Bandages stopped crafting at First Aid 21/75.
    assert fa.raises_skill(supply(21), 1)
    assert fa.crafting_opportunity(supply(21))
    assert fa.cloth_needed(supply(21))[0] == 10  # keep the linen, don't sell it


def test_a_grey_recipe_or_capped_skill_stops_at_the_stack():
    assert not fa.raises_skill(supply(60), 1)
    assert not fa.crafting_opportunity(supply(60))
    assert not fa.raises_skill(supply(75, rank=2), 2)  # at the apprentice cap


def test_the_trainer_is_revisited_for_heavy_linen_and_journeyman():
    assert fa.trainer_has_more(21, 40)
    assert fa.trainer_has_more(45, 50)
    assert not fa.trainer_has_more(21, 39)


def test_standing_at_the_objective_a_level_up_keeps_the_goal():
    from wotlkbuddy.questing import goal_commitment as gc
    args = NS(_goal_memory={}, _quest_deferrals=None)
    quest = NS(quest_id=371, title='At War With The Scarlet Crusade')
    state = NS(player=NS(guid='g', level=11), quests=[quest])
    gc.remember_goal(args, state, 371, 'objective')
    gc.note_close_to_objective('g')
    state.player.level = 12
    assert gc.current_goal(args, state) is not None
    gc._close_to_objective.clear()
    state.player.level = 13
    assert gc.current_goal(args, state) is None
