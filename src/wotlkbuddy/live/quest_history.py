"""Every quest the server ever said this character finished, kept between frames and runs.

The addon has room for about a hundred finished quests in one frame. Live
20261227-163625 the rest looked undone: he stopped a hand-in trip four times to
fetch The Ashenvale Hunt, Satyr Horns and Ashenvale Outrunners again.
"""
import json
import os
from dataclasses import is_dataclass, replace
from pathlib import Path

_known = {}         # (guid, name) -> quest IDs
_last = (None, None)


def history_path(key, root=None):
    from wotlkbuddy.questing.training_goals import goal_path
    return goal_path(*key, root if root is not None else Path.home()/'.wotlkbuddy'/'finished-quests')


def known(key, root=None):
    if key not in _known:
        try:
            _known[key] = {int(q) for q in json.loads(history_path(key, root).read_text(encoding='utf-8'))}
        except (OSError, ValueError, TypeError):
            _known[key] = set()
    return _known[key]


def finished(state, quest_ids, root=None):
    """Add these to the record of this character."""
    key = state.player.guid, state.player.name
    record = known(key, root)
    if set(quest_ids) <= record:
        return
    record.update(quest_ids)
    path = history_path(key, root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.with_suffix('.tmp').write_text(json.dumps(sorted(record)), encoding='utf-8')
        os.replace(path.with_suffix('.tmp'), path)
    except OSError:
        return      # kept for this run at least


def with_history(state, root=None):
    """The frame with every quest he is known to have finished, not only those it had room for."""
    global _last
    if _last[0] is state:
        return _last[1]
    player = getattr(state, 'player', None)
    if not is_dataclass(state) or state.truncated or not getattr(player, 'guid', None) or not player.name:
        return state
    seen = dict(state.quest_completions)
    finished(state, {q for q, done in seen.items() if done}, root)
    active = {q.quest_id for q in state.quests}         # taken again: a repeatable one
    for quest in known((player.guid, player.name), root)-active:
        seen[quest] = True
    out = state if len(seen) == len(state.quest_completions) else replace(
        state, quest_completions=tuple(sorted(seen.items())))
    _last = state, out
    return out
