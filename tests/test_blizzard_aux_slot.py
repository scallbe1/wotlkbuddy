"""The operator 20261221: at level 20 Blizzard never reached the bar (1-0 all taken)."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat.mage_hotbar import place_blizzard_aux


def test_blizzard_goes_on_slot_eleven_or_twelve():
    said, logs, changed = [], [], []
    driver = NS(chat=said.append)
    probe = NS(spellbook_probe=NS(name='Blizzard', spell_id=10), blizzard_bar_slot=None)
    placed = NS(spellbook_probe=probe.spellbook_probe, blizzard_bar_slot=12)
    answers = iter([probe, None, placed])          # slot 11 occupied, 12 takes it

    def fresh(before, pred):
        s = next(answers)
        return s if s is not None and pred(s) else None
    after = place_blizzard_aux(NS(), driver, fresh, logs.append, changed)
    assert said == ['/wbtability Blizzard', '/wbtbar aux 11 10', '/wbtbar aux 12 10']
    assert after.blizzard_bar_slot == 12 and changed == ['added Blizzard']
    assert 'action slot 12' in logs[-1]


def test_unlearned_blizzard_leaves_the_bar_alone():
    said, logs = [], []
    after = place_blizzard_aux('state', NS(chat=said.append), lambda b, p: None, logs.append, [])
    assert after == 'state' and said == ['/wbtability Blizzard']


def test_the_aux_command_passes_the_chat_allowlist():
    # Live 20261221-223402: 'Only verified quest-targeting and fixed quest API
    # commands are allowed' refused '/wbtbar aux' and stopped the run.
    import re
    from pathlib import Path
    import wotlkbuddy.questing.interaction as interaction
    source = Path(interaction.__file__).read_text()
    pattern = re.search(r"re\.fullmatch\(r'(/wbtbar aux [^']+)'", source).group(1)
    assert re.fullmatch(pattern, '/wbtbar aux 11 10')
    assert re.fullmatch(pattern, '/wbtbar aux 12 10')
    assert not re.fullmatch(pattern, '/wbtbar aux 13 10')
    assert not re.fullmatch(pattern, '/wbtbar aux 11 10;/run X()')
