"""Creatures that killed him one-on-one: not fought again until he levels up.

Live 20261221-043443: the same level 20 Dalaran Wizard killed him three
times in eight minutes (25m54, 29m31, 33m06), and level 19-20 Vile Fin
Oracles four times, each from full health and mana, one enemy at a time.
A fight he lost alone at full bars is lost again: after such a death that
creature (by entry) counts as too strong for the rest of the run at this
level. In memory only; a new level, or a new run, clears it.
"""
from __future__ import annotations

from time import monotonic

RECENT_SECONDS = 45.     # attackers verified this long before the death count
_RECENT = []             # (time, player guid, entry, level, creature guid) of verified attackers
_BEGAN = {}              # (player guid, entry) -> (last seen, his share of health when it began)
_PACKS = {}              # (player guid, player level) -> [creature guids that were on him together when he died]
_LOST = {}               # (player guid, player level) -> {entry: name}


FRESH_HEALTH = .7        # below this share of his health at the start, a lost fight says nothing about the enemy


def note_attacker(player_guid, entry, level, now=monotonic, guid=None, health=1.):
    """Called for every verified attacker (attacker_diagnostics) and every enemy seen on him."""
    t = now()
    _RECENT[:] = [r for r in _RECENT if t - r[0] <= RECENT_SECONDS]
    _RECENT.append((t, player_guid, entry, level, guid))
    seen, began = _BEGAN.get((player_guid, entry), (None, health))
    _BEGAN[player_guid, entry] = (t, began if seen is not None and t - seen <= RECENT_SECONDS else health)


def share(player):
    """His health as a share of the most he can have."""
    health, most = getattr(player, 'health', None), getattr(player, 'max_health', None)
    return health / most if isinstance(health, (int, float)) and isinstance(most, (int, float)) and most > 0 else 1.


def record_death(player_guid, player_level, log=lambda _: None, now=monotonic, names=None):
    """After a verified death: a single creature behind it is remembered as lost."""
    t = now()
    recent = [r for r in _RECENT if r[1] == player_guid and t - r[0] <= RECENT_SECONDS]
    _RECENT[:] = [r for r in _RECENT if r[1] != player_guid]
    entries = {r[2] for r in recent}
    # Two of a kind are not one either: live 20261227-002339, two Felmusk Satyrs.
    together = frozenset(r[4] for r in recent if r[4])
    if len(together) > 1:
        remember_pack(player_guid, player_level, together, log)
        return None
    # Only a creature at or above his level: losing to a weaker one means
    # something else went wrong (low health going in, an unseen attacker).
    if len(entries) != 1 or any(isinstance(r[3], int) and r[3] < player_level for r in recent):
        return None
    entry = entries.pop()
    # Live 20270101-045611: a Thunderhawk Hatchling joined when he had 71 of 302 health left from the fight
    # before. Called too strong, it then stopped a timed delivery three times and the quest was put off.
    if _BEGAN.get((player_guid, entry), (t, 1.))[1] < FRESH_HEALTH:
        log(f'Lost a fight to {(names or {}).get(entry, entry)}, but he was already hurt when it began; '
            'rested, he fights it again')
        return None
    lost = _LOST.setdefault((player_guid, player_level), {})
    if entry not in lost:
        lost[entry] = (names or {}).get(entry, str(entry))
        log(f'Lost a fight to {lost[entry]} (entry {entry}) one-on-one; not fighting it again '
            f'at level {player_level}')
    return entry


def remember_pack(player_guid, player_level, together, log):
    """Those who killed him together count as one pull from now on.

    Live 20261230-205519: the same Grimtotem Stomper pulled three times from the same spot as 'one in that
    fight'; two more came each time, and he died each time.
    """
    packs = _PACKS.setdefault((player_guid, player_level), [])
    joined = [p for p in packs if p & together]
    packs[:] = [p for p in packs if not p & together]+[together.union(*joined)]
    if not joined:
        log(f'Lost to {len(together)} enemies together; from now on they count as one pull while they stand together')


PACK_YARDS = 20.         # the farthest one came along from was 18 yards (live 20261230-222222)


def came_together(player, chosen, enemies):
    """Those now near this one that were on him together with it when he died at this level.

    Near: live 20261230-222222 two patrols counted with the three guards they had once passed, wherever they
    walked. All five were 'one pull', and he stood in front of them for three minutes.
    """
    packs = _PACKS.get((getattr(player, 'guid', None), getattr(player, 'level', None)), ())
    pack = next((p for p in packs if chosen.guid in p), frozenset())
    return [m for m in enemies if m.guid in pack and m.guid != chosen.guid
            and m.position.distance_to(chosen.position) <= PACK_YARDS]


TOO_FAR_ABOVE = 3        # levels: red, not a fair fight (elite_avoidance.unwinnable_enemy)


def worth_hunting(player, entries, log=lambda _: None):
    """The creatures of a quest he can beat; all of them when he can beat none.

    Live 20261223-190419: Gray Bear Tongues drop from level 21-26 bears. He
    climbed after a level 25 Elder Gray Bear, died, and set off for the same
    bear again, with level 21 bears around the same town.
    """
    from wotlkbuddy.navigation.crowd_model import GOLD_RANKS, load_crowd
    templates = load_crowd()[0]
    def fair(entry):
        t = templates.get(entry)
        return not lost_to(player, entry) and (t is None or (
            t.rank not in GOLD_RANKS and t.minlevel < player.level+TOO_FAR_ABOVE))
    kept = tuple(e for e in entries if fair(e))
    if kept and len(kept) < len(entries):
        said = _SAID.setdefault((player.guid, player.level), set())
        left = tuple(e for e in entries if e not in kept)
        if left not in said:
            said.add(left)
            log(f'Leaving out creatures {left}: too strong for level {player.level}; hunting {kept} for the same item')
    return kept or tuple(entries)


_SAID = {}


def lost_to(player, entry):
    """True when this creature beat him alone at his current level this run."""
    return entry in _LOST.get((getattr(player, 'guid', None), getattr(player, 'level', None)), {})
