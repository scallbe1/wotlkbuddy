"""Build src/wotlkbuddy/combat/bolt_ranks.tsv from the realm's Spell.dbc.

One row per Fireball and Frostbolt rank in combat/mage_hotbar.DAMAGE_RANKS:
spell id, name, the level it is learned, direct damage min/max and base cast
time in milliseconds, all read from datadb/realm-source/dbc.tar.gz (never a
wiki). Spell.dbc 3.3.5a: CastingTimeIndex 28, Effect 71-73, EffectDieSides
74-76, EffectBasePoints 80-82; SPELL_EFFECT_SCHOOL_DAMAGE is 2.

  python3 tools/extract_bolt_ranks.py
"""
from __future__ import annotations

from pathlib import Path
import struct
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


def dbc(archive, name):
    with tarfile.open(archive) as tar:
        member = next(m for m in tar.getmembers() if m.name.endswith('/' + name) or m.name == name)
        data = tar.extractfile(member).read()
    count, fields, size, _ = struct.unpack_from('<4I', data, 4)
    return {row[0]: row for row in (struct.unpack_from(f'<{fields}i', data, 20 + i * size) for i in range(count))}


def main():
    from wotlkbuddy.combat.mage_hotbar import DAMAGE_RANKS
    archive = ROOT / 'datadb' / 'realm-source' / 'dbc.tar.gz'
    spells, casts = dbc(archive, 'Spell.dbc'), dbc(archive, 'SpellCastTimes.dbc')
    lines = ['spell_id\tname\tlevel\tmin\tmax\tcast_ms']
    for name in ('Fireball', 'Frostbolt'):
        for level, spell_id in DAMAGE_RANKS[name]:
            row = spells[spell_id]
            k = next(i for i in range(3) if row[71 + i] == 2)
            base, die = row[80 + k], row[74 + k]
            lines.append(f'{spell_id}\t{name}\t{level}\t{base + 1}\t{base + max(1, die)}\t{casts[row[28]][1]}')
    out = ROOT / 'src' / 'wotlkbuddy' / 'combat' / 'bolt_ranks.tsv'
    out.write_text('\n'.join(lines) + '\n')
    print(f'{out}: {len(lines) - 1} ranks')


if __name__ == '__main__':
    main()
