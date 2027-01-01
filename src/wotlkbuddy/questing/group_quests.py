"""Quests marked Group, Dungeon, Raid, Heroic or PvP, and battleground quests, are never taken or worked.

Nor are those the operator does not want (skipped_quests.tsv), or his leveling plan leaves out.

A solo character cannot finish them (the operator's rule). Arugal's Folly and
Pyrewood Ambush are Group quests and were accepted and worked anyway.
Data: tools/extract_group_quests.py from AzerothCore quest_template.QuestInfoID.
"""
from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=1)
def group_quest_ids():
    data = resources.files('wotlkbuddy.questing')
    return frozenset(int(line.split('\t')[0]) for name in ('group_quests.tsv', 'skipped_quests.tsv')
                     for line in data.joinpath(name).read_text('utf-8').splitlines()
                     if line and not line.startswith('#'))


def is_group_quest(quest_id):
    from wotlkbuddy.questing.leveling_plan import left_out
    return isinstance(quest_id, int) and (quest_id in group_quest_ids() or left_out(quest_id))


@lru_cache(maxsize=1)
def quest_levels():
    """Quest id -> the level he starts working it at (quest_levels.tsv, the operator's call)."""
    text = resources.files('wotlkbuddy.questing').joinpath('quest_levels.tsv').read_text('utf-8')
    return {int(line.split('\t')[0]): int(line.split('\t')[1]) for line in text.splitlines()
            if line and not line.startswith('#')}


def held_until(quest_id):
    """The level written down for this quest, or 0."""
    from wotlkbuddy.questing.leveling_plan import waits_until
    return max(quest_levels().get(quest_id, 0), waits_until(quest_id))


def waits_for_level(quest_id, level):
    """The level he has to reach before he works this quest, or None."""
    from wotlkbuddy.questing.pace import level_for
    needed = max(held_until(quest_id), level_for(quest_id))
    return needed if needed and isinstance(level, int) and level < needed else None


def not_for_him(quest_id, level):
    return is_group_quest(quest_id) or waits_for_level(quest_id, level) is not None


def takes(quest_id, level, record=None):
    """Whether he accepts it from somebody beside him: to work on now, or some levels later.

    record: the quest's row of the realm catalog. An escort begins when it is accepted, so that one not early."""
    from wotlkbuddy.questing.escort import escort_definition
    from wotlkbuddy.questing.pace import soon
    from wotlkbuddy.questing.timed_quests import must_wait
    return not must_wait(quest_id) and (not not_for_him(quest_id, level) or (
        not is_group_quest(quest_id) and held_until(quest_id) <= level and soon(quest_id, level)
        and (record is None or escort_definition(record) is None)))


def solo_profile(profile, level=None):
    """The profile without quests that need a group, or a higher level."""
    from dataclasses import replace
    quests = getattr(profile, 'quests', None)
    if not quests or not any(not_for_him(q.quest_id, level) for q in quests):
        return profile
    return replace(profile, quests=tuple(q for q in quests if not not_for_him(q.quest_id, level)))
