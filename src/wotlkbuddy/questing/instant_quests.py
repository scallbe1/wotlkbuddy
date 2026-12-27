"""Quests that are taken and handed in at the same window, for an item he carries.

The giver opens the 'progress' window straight away ('bring me one of these').
Live 20261227-163625: Pixel (Warsong Saw Blades) and the Warsong Scout (Warsong
Scout Update) opened it, and both visits ended as an unexpected window. The game
itself says whether he has what is asked; Complete is pressed only then.
"""
from functools import lru_cache
from importlib import resources

COMPLETE_IF_READY = '/run if IsQuestCompletable() then CompleteQuest() end'
WAIT_SECONDS = 4.


@lru_cache(maxsize=1)
def repeatable_quests():
    """Those of them the server never lists as finished (repeatable_instant_quests.tsv)."""
    text = resources.files('wotlkbuddy.questing').joinpath('repeatable_instant_quests.tsv').read_text('utf-8')
    return frozenset(int(line) for line in text.splitlines() if line and not line.startswith('#'))


def past_progress(state, *, driver, fresh, now, log):
    """The reward window behind the progress window, or the frame as it is."""
    ui = state.dialog
    if ui is None or ui.kind != 'progress' or not ui.title or any(q.title == ui.title for q in state.quests):
        return state
    log(f'{ui.title!r} is handed in on the spot; pressing Complete if he has what it asks for')
    driver.chat(COMPLETE_IF_READY)
    deadline, last = now()+WAIT_SECONDS, state
    while now() < deadline:
        last = fresh(last)
        if last.dialog is not None and last.dialog.kind == 'reward':
            return last
    log(f'{ui.title!r}: he does not have what it asks for yet')
    driver.last_offer_panel_checked = True
    return last
