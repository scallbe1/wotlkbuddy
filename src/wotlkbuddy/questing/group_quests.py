"""Quests marked Group, Dungeon, Raid or Heroic are never taken or worked.

A solo character cannot finish them (the operator's rule). Arugal's Folly and
Pyrewood Ambush are Group quests and were accepted and worked anyway.
Data: tools/extract_group_quests.py from AzerothCore quest_template.QuestInfoID.
"""
from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=1)
def group_quest_ids():
    text = resources.files('wotlkbuddy.questing').joinpath('group_quests.tsv').read_text('utf-8')
    return frozenset(int(line.split('\t')[0]) for line in text.splitlines()
                     if line and not line.startswith('#'))


def is_group_quest(quest_id):
    return isinstance(quest_id, int) and quest_id in group_quest_ids()


def solo_profile(profile):
    """The profile without quests that need a group."""
    from dataclasses import replace
    quests = getattr(profile, 'quests', None)
    if not quests or not any(is_group_quest(q.quest_id) for q in quests):
        return profile
    return replace(profile, quests=tuple(q for q in quests if not is_group_quest(q.quest_id)))
