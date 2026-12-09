"""Regression for spellbook lookup acknowledgement on legacy 3.3.5a clients."""

import pytest

from wotlkbuddy.live.codec import (
    SpellBookDiagnostic, SpellBookProbe, TelemetryError, parse_payload)


PLAYER = (b'P\tAarr\t0x000000000000025F\t4\t87\t87\t0\t0\t'
          b'0.51\t0.52\t2\t12\tDeathknell\t\t\n')


def test_spell_probe_acknowledges_missing_legacy_spell_id():
    sample = parse_payload(PLAYER + b'SD\tFireball\tNO_ID\t2\n', 5)
    assert sample.spellbook_probe is None
    assert sample.spellbook_diagnostic == SpellBookDiagnostic(
        'Fireball', 'NO_ID', 2)


def test_acknowledgement_and_spell_identity_cannot_disagree():
    sample = parse_payload(PLAYER + (
        b'SD\tFireball\tOK\t1\nSF\t3\t133\tFireball\n'), 5)
    assert sample.spellbook_probe == SpellBookProbe(3, 133, 'Fireball')
    assert sample.spellbook_diagnostic.status == 'OK'
    for payload in (
        b'SD\tFireball\tOK\t1\n',
        b'SD\tFireball\tNO_MATCH\t0\nSF\t3\t133\tFireball\n',
        b'SD\tFrostbolt\tOK\t1\nSF\t3\t133\tFireball\n',
        b'SD\tFireball\tNO_MATCH\t3\n',
        b'SD\tFireball\tNO_ID\t0\n',
        b'SD\tFireball\tBAD_STATUS\t0\n',
        b'SD\tFireball\tNO_ID\t2\nSD\tFireball\tNO_ID\t2\n',
    ):
        with pytest.raises(TelemetryError):
            parse_payload(PLAYER + payload, 8)

