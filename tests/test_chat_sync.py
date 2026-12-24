"""Live 20261224-152543: one lost Enter, and no typed command worked again."""
from types import SimpleNamespace as NS

from wotlkbuddy.live.chat_sync import chat_back_in_step


class Wow:
    """A chat box as WoW has it: Enter opens it, or sends what is in it and closes it."""
    def __init__(self, *, open_=False, deaf=False):
        self.open, self.deaf, self.text, self.heard, self.shown = open_, deaf, '', [], None

    def press_enter(self):
        if self.open and self.text and not self.deaf:
            self.heard.append(self.text)
            if self.text.startswith('/wbtability '):
                self.shown = self.text.split(' ', 1)[1]
        self.open, self.text = not self.open, ''

    def chat(self, command):
        self.press_enter()
        if self.open:
            self.text += command
        self.press_enter()

    def capture(self):
        return NS(spellbook_probe=NS(name=self.shown) if self.shown else None, spellbook_diagnostic=None)


def settle(wow, **k):
    said = []
    return chat_back_in_step(wow, wow.capture, said.append, sleep=lambda _: None, **k), said


def test_a_box_left_open_is_closed_and_commands_work_again():
    for known in (True, False):
        wow = Wow(open_=True)
        wow.chat('/cast Conjure Water')
        assert not wow.heard and wow.open           # backwards, and stays backwards
        fixed, said = settle(wow, unanswered=known)
        assert fixed and not wow.open and 'left open' in said[0]
        wow.chat('/cast Conjure Water')
        assert wow.heard[-1] == '/cast Conjure Water'


def test_when_typing_works_nothing_is_touched():
    wow = Wow()
    fixed, said = settle(wow)
    assert not fixed and not said and not wow.open


def test_when_enter_is_not_the_trouble_the_box_is_left_as_it_was():
    wow = Wow(deaf=True)
    fixed, said = settle(wow)
    assert not fixed and not wow.open and 'press Esc' in said[0]
