"""Notice when the chat box is open while the bot thinks it is closed.

A command is Enter, the text, Enter. When one Enter is lost, or somebody opens
the chat box, every later command goes in backwards: its first Enter closes the
box, the letters land on the game's own keys, and its last Enter opens the box
again. Live 20261224-152543: five spellbook questions were answered, the sixth
was not, and from there he neither cast nor moved until the run was stopped.
"""
from time import sleep as real_sleep

QUESTIONS = ('Frostbolt', 'Fireball')


def _shown(state):
    row = getattr(state, 'spellbook_probe', None) or getattr(state, 'spellbook_diagnostic', None)
    return getattr(row, 'name', None)


def _answered(driver, capture, sleep):
    """Ask the addon something harmless and see whether it heard."""
    ask = next(name for name in QUESTIONS if name != _shown(capture()))
    driver.chat('/wbtability ' + ask)
    for _ in range(10):
        sleep(.15)
        if _shown(capture()) == ask:
            return True
    return False


def say_again(driver, capture, command, log=lambda _: None, *, sleep=real_sleep):
    """A typed command nobody saw the effect of, once more, with the chat box in order first.

    Live 20261230-022238: beside Keldran, a finished quest in hand, one '/targetexact' did
    not get him as his target, and he left for a merchant with the quest still in his journal.
    """
    chat_back_in_step(driver, capture, log, sleep=sleep)
    driver.chat(command)


def chat_back_in_step(driver, capture, log=lambda _: None, *, unanswered=False, sleep=real_sleep):
    """True when typed commands had stopped working and one more Enter fixed it.

    unanswered: the caller has just asked the addon something and got nothing.
    """
    press_enter = getattr(driver, 'press_enter', None)
    if not callable(press_enter) or (not unanswered and _answered(driver, capture, sleep)):
        return False
    press_enter()
    if _answered(driver, capture, sleep):
        log('The chat box had been left open, so nothing he typed worked; closed it and carrying on')
        return True
    press_enter()       # that was not it: leave the box as it was
    if _answered(driver, capture, sleep):
        log('WoW missed a typed command; it answers again')
        return True
    log('WoW does not answer typed commands. Stop the run, press Esc in WoW until the chat box and '
        'menus are closed, and start again; if that does not help, restart WoW')
    return False
