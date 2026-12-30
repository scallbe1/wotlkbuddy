"""Live 20261230-000749: '/use 0 11' arrived as '/use 0 1' and he drank nothing, eight times."""
from wotlkbuddy.questing import interaction


def test_a_key_typed_twice_gets_a_pause_in_between(monkeypatch):
    done = []
    driver = interaction.KeyboardQuestInput.__new__(interaction.KeyboardQuestInput)
    monkeypatch.setattr(interaction, 'real_sleep', lambda s: done.append(('wait', s)))
    monkeypatch.setattr(driver, '_tap', lambda code, **_: done.append(('key', code)), raising=False)
    driver.chat('/use 0 11')
    one = interaction._DIGITS['1']
    assert done[-4:-1] == [('key', one), ('wait', interaction.SAME_KEY_AGAIN), ('key', one)]
    assert sum(kind == 'wait' for kind, _ in done) == 1
