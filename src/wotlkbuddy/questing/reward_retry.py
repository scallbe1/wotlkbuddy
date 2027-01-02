"""The reward panel was open and the reward asked for, and the quest is still in the log: look, and press the button itself.

Live 20270102-021945: Ziz Fizziks, one yard away, twice. Each time he gave up after ten seconds without a word about what
was on the screen, and walked 3,250 yards to another hand-in and back.
"""
BUTTON = '/click QuestFrameCompleteQuestButton'
CLOSE = '/click QuestFrameCloseButton'


def seen(state):
    """What the client shows now, for the log."""
    d, error, bags = state.dialog, getattr(state, 'ui_error', None), getattr(getattr(state, 'resources', None), 'free_bag_slots', None)
    shown = 'no panel' if d is None or d.kind == 'none' else (
        f'{d.kind} panel, quest {d.quest_id} {d.title!r}, {d.reward_choices} choices, asks for {d.required_money} copper')
    return shown+(f'; the game said {error[2]!r}' if error else '')+(f'; {bags} bag slots free' if bags is not None else '')


def again(done, *, last, wait_for, dialog_ok, active, driver, choice, notify):
    """The frame in which `done` holds after another try, or None. last() -> the newest frame."""
    state = last()
    notify(f'Hand-in: {"still in the log" if active(state) else "gone from the log, not confirmed"} after asking for the reward; {seen(state)}')
    if not active(state):
        return None
    if choice == 0 and dialog_ok(state, 'reward'):
        notify('Hand-in: pressing the button of the reward panel')
        driver.chat(BUTTON)
        found = wait_for(done)
        if found is not None or not active(last()):
            return found
        notify(f'Hand-in: no answer to that either; {seen(last())}')
    # A panel that no longer answers: open it anew.
    if last().dialog is not None and last().dialog.kind != 'none':
        driver.chat(CLOSE)
        wait_for(lambda s: s.dialog is not None and s.dialog.kind == 'none')
    notify('Hand-in: opening his quest window again')
    driver.interact()
    if (up := wait_for(lambda s: dialog_ok(s, 'progress') or dialog_ok(s, 'reward'))) is not None and dialog_ok(up, 'progress'):
        driver.chat('/run CompleteQuest()')
    if wait_for(lambda s: dialog_ok(s, 'reward')) is None:
        notify(f'Hand-in: the reward did not come up again; {seen(last())}')
        return None
    driver.chat(f'/run GetQuestReward({choice})')
    found = wait_for(done)
    if found is None:
        notify(f'Hand-in: refused again; {seen(last())}')
    return found
