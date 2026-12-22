"""Build src/wotlkbuddy/combat/mob_roles.tsv from the live realm.

Data sources, all realm-owned (never third-party wikis):
  1. creature spawns + creature_template.name/detection_range
  2. smart_scripts casts (source_type=0, action_type=11) -- what the mob casts,
     and target_type -- who it casts it on
  3. the deployed client's Spell.dbc (field 136 = spell name in this HD build)

Every creature the realm spawns gets a row, on every continent, so a bot that
walks into a new zone never fights a mob whose behaviour it has to guess.  The
first roster was built from one hand-written Tirisfal coordinate box and left
every mob outside it -- the whole of Silverpine -- to the runtime default of
"melee, 20 yards", which is how a Frostbolt caster got Frost Nova'd.

Role rule, in order:
  healer  casts a heal (a heal is a heal wherever it lands)
  ranged  casts a shot/throw/net on something other than itself -- a Fire Shot
          is a shot first, so a hunter stays a hunter and not a caster
  caster  casts other hostile magic (name parts below) on a living enemy
  melee   everything else, including a mob whose only casts are self-buffs,
          stances, auras and melee procs -- a Frost Armor is not a caster

smart_scripts target_type 1 means the creature itself and 0 means none; every
other code selects an enemy: 2 top aggro, 5 and 6 threat, 7 victim, 9 attacker.
Self-cast buffs therefore never earn caster credit, which is what keeps the
human warriors casting Defensive Stance and Shield Bash classified as melee.

Usage, from a machine with realm DB and client-data access:

  python3 tools/build_mob_roles.py CASTS.tsv Spell.dbc mob_roles.tsv [OLD.tsv]

OLD.tsv, if given, is the roster being replaced: the build reports which
entries changed role and which no longer spawn, so a rebuild is reviewed.
CASTS.tsv is five tab-separated columns -- entry, name, detection_range,
spell_id, target_type -- with the last two NULL for a mob that casts nothing:

  printf "SELECT DISTINCT ct.entry, ct.name, ct.detection_range, \\
      ss.action_param1, ss.target_type \\
    FROM creature_template ct \\
    JOIN creature c ON c.id = ct.entry \\
    LEFT JOIN smart_scripts ss ON ss.source_type = 0 \\
         AND ss.entryorguid = ct.entry AND ss.action_type = 11 \\
         AND ss.action_param1 > 0 ORDER BY ct.entry;" \\
  | ssh <realm-host> 'sudo docker exec -i ac-database sh -c \\
      "mysql -Nuroot -p\\"$MYSQL_ROOT_PASSWORD\\" acore_world"' > casts.tsv

The query carries no coordinate filter on purpose: covering every zone is the
point of the file.  Spell.dbc comes from the deployed client's DBC archive.
"""
from __future__ import annotations

import struct
import sys

HEAL_PARTS = (
    'heal', 'renew', 'regrowth', 'rejuvenat', 'holy light', 'flash of light',
    'lay on hands', 'prayer of', 'mend', 'cure', 'salve', 'bandage',
    'first aid', 'restoration', 'purify', 'remove curse', 'remove disease',
    'remove magic',
)
MAGIC_PARTS = (
    'bolt', 'nova', 'ball', 'scorch', 'flame', 'flaming', 'fire', 'frost',
    'frozen', 'arcane', 'lightnin', 'thunder', 'storm', 'shadow',
    'void', 'nether', 'immolate', 'corruption', 'curse', 'blight',
    'drain', 'siphon', 'explos', 'blast', 'missile', 'magic',
    'smite', 'starfall', 'moonfire', 'wrath', 'blizzard', 'shock', 'chaos',
    'warp', 'sear', 'combust', 'plague', 'venom', 'acid', 'spit', 'breath',
    'burn', 'freez', 'chill',
)
RANGED_PARTS = (
    'shoot', 'shot', 'throw', 'sling', 'boulder', 'rock throw',
)
MAGIC_WORDS = ('ice', 'fel', 'seed', 'torch')
RANGED_WORDS = ('net',)
HEAL_WORDS = ()
# Words short enough to hide inside unrelated spell names must stand alone:
# Hammer of JUSTICE is a stun, not frost, and MAGNET is not a thrown net.
# 'volley' is left out of ranged on purpose -- Fireball Volley is a mage, and
# no hunter in the realm casts Volley without also casting a shot.
# A creature casting these codes targets itself, so the spell is not a threat.
SELF_TARGET_CODES = frozenset({0, 1})
CASTER, HEALER, MELEE, RANGED = 'caster', 'healer', 'melee', 'ranged'
ROLES = (HEALER, CASTER, RANGED, MELEE)
HEADER = (
    '# Mob roles compiled from the live realm by tools/build_mob_roles.py for'
    ' every creature the realm spawns, on every continent. Columns: entry, name,'
    ' role, detection_range, casts. Role "healer" casts a heal; "caster" casts'
    ' hostile magic on something other than itself; "ranged" shoots or throws;'
    ' "melee" casts only stances, auras, self-buffs and melee procs.'
    ' Entries absent here are treated as melee at runtime.')


def spell_names(path: str) -> dict[int, str]:
    data = open(path, 'rb').read()
    magic, rows, fields, recsize, strsize = struct.unpack_from('<5I', data, 0)
    base = 20
    strtab = base + rows * recsize
    out: dict[int, str] = {}
    for r in range(rows):
        row = base + r * recsize
        sid = struct.unpack_from('<i', data, row)[0]
        name_off = struct.unpack_from('<i', data, row + 4 * 136)[0]
        end = data.index(b'\x00', strtab + name_off)
        out[sid] = data[strtab + name_off:end].decode('utf-8', 'replace')
    return out


def tokens_of(name: str) -> set[str]:
    return set(name.replace('-', ' ').split())


def recognised(name: str, parts: tuple[str, ...], words: tuple[str, ...]) -> bool:
    """A listed spell word: inside a compound, or standing alone."""
    if any(part in name for part in parts):
        return True
    return bool(words) and bool(tokens_of(name) & set(words))


def classify(spell_name: str, target_type: int) -> str:
    """The role evidence one cast spell gives about its caster."""
    name = spell_name.lower()
    if recognised(name, HEAL_PARTS, HEAL_WORDS):
        return HEALER
    if target_type in SELF_TARGET_CODES:
        return MELEE
    if recognised(name, RANGED_PARTS, RANGED_WORDS):
        return RANGED
    if recognised(name, MAGIC_PARTS, MAGIC_WORDS):
        return CASTER
    return MELEE


def combine(evidence: list[str]) -> str:
    if HEALER in evidence:
        return HEALER
    if RANGED in evidence:
        return RANGED
    if CASTER in evidence:
        return CASTER
    return MELEE


def roster(casts_tsv: str, names: dict[int, str]) -> dict[int, dict]:
    by_entry: dict[int, dict] = {}
    for line in open(casts_tsv, encoding='utf-8'):
        parts = line.rstrip('\n').split('\t')
        if len(parts) < 3:
            continue
        record = by_entry.setdefault(int(parts[0]), {
            'name': parts[1], 'detection': float(parts[2]),
            'evidence': [], 'casts': []})
        if len(parts) < 4 or parts[3] in ('NULL', ''):
            continue
        spell_id = int(parts[3])
        target = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 1
        name = names.get(spell_id, f'spell {spell_id}')
        record['evidence'].append(classify(name, target))
        record['casts'].append((spell_id, name))
    return by_entry


def main(casts_tsv: str, spell_dbc: str, out_tsv: str, previous: str = '') -> int:
    by_entry = roster(casts_tsv, spell_names(spell_dbc))
    rows: list[str] = []
    counts: dict[str, int] = dict.fromkeys(ROLES, 0)
    for entry in sorted(by_entry):
        record = by_entry[entry]
        role = combine(record['evidence'])
        counts[role] += 1
        rows.append('\t'.join((
            str(entry), record['name'], role, f'{record["detection"]:g}',
            '; '.join(f'{sid}:{name}' for sid, name in record['casts']),
        )))
    with open(out_tsv, 'w', encoding='utf-8') as handle:
        handle.write(HEADER + '\n' + '\n'.join(rows) + '\n')
    print(f'wrote {len(rows)} entries ({counts}) to {out_tsv}')
    if previous:
        audit(previous, by_entry)
    return 0


def audit(previous: str, by_entry: dict[int, dict]) -> None:
    """Report what the rebuild changed against the roster being replaced."""
    changed = kept = missing = 0
    for line in open(previous, encoding='utf-8'):
        if line.startswith('#') or not line.strip():
            continue
        parts = line.rstrip('\n').split('\t')
        entry, old_role = int(parts[0]), parts[2]
        record = by_entry.get(entry)
        if record is None:
            missing += 1
            continue
        new_role = combine(record['evidence'])
        if new_role == old_role:
            kept += 1
            continue
        changed += 1
        print(f'  changed {entry} {parts[1]}: {old_role} -> {new_role}'
              f' {record["casts"][:3]}')
    print(f'audit of {previous}: kept={kept} changed={changed}'
          f' no_longer_spawn={missing}')


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
