from types import SimpleNamespace as NS

from wotlkbuddy.questing import defense


def test_fire_blast_is_chained_while_the_bolt_is_still_in_the_air(monkeypatch):
    blast = NS(name='Fire Blast', spell_id=2136, key=6)

    def pick(state, *, incoming, defending, log):
        assert incoming == 53  # Fireball rank 3 least damage
        log('Fire Blast chained behind the bolt in flight: target HP 70, ...')
        return blast
    monkeypatch.setattr('wotlkbuddy.combat.runtime.selected_action', pick)
    state = NS(combat_target=NS(health=70), player=NS(in_combat=True, dead=False, target_guid='g'))
    notes = []
    assert defense.chain_behind_bolt(state, NS(spell_id=145), 70, 'g', log=notes.append) is blast
    assert notes


def test_no_chain_once_the_bolt_has_landed(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.combat.runtime.selected_action',
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError('not asked')))
    state = NS(combat_target=NS(health=17), player=NS(in_combat=True, dead=False, target_guid='g'))
    assert defense.chain_behind_bolt(state, NS(spell_id=145), 70, 'g', log=lambda _: None) is None
