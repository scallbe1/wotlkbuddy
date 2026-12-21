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
_RECENT = []             # (time, player guid, entry, level) of verified attackers
_LOST = {}               # (player guid, player level) -> {entry: name}


def note_attacker(player_guid, entry, level, now=monotonic):
    """Called for every verified attacker (attacker_diagnostics)."""
    t = now()
    _RECENT[:] = [r for r in _RECENT if t - r[0] <= RECENT_SECONDS]
    _RECENT.append((t, player_guid, entry, level))


def record_death(player_guid, player_level, log=lambda _: None, now=monotonic, names=None):
    """After a verified death: a single creature behind it is remembered as lost."""
    t = now()
    recent = [r for r in _RECENT if r[1] == player_guid and t - r[0] <= RECENT_SECONDS]
    _RECENT[:] = [r for r in _RECENT if r[1] != player_guid]
    entries = {r[2] for r in recent}
    # Only a creature at or above his level: losing to a weaker one means
    # something else went wrong (low health going in, an unseen attacker).
    if len(entries) != 1 or any(isinstance(r[3], int) and r[3] < player_level for r in recent):
        return None
    entry = entries.pop()
    lost = _LOST.setdefault((player_guid, player_level), {})
    if entry not in lost:
        lost[entry] = (names or {}).get(entry, str(entry))
        log(f'Lost a fight to {lost[entry]} (entry {entry}) one-on-one; not fighting it again '
            f'at level {player_level}')
    return entry


def lost_to(player, entry):
    """True when this creature beat him alone at his current level this run."""
    return entry in _LOST.get((getattr(player, 'guid', None), getattr(player, 'level', None)), {})
