"""The one he escorts: whoever attacks him is an enemy, though it never touches the mage.

Live 20261227-183637, Freedom to Ruul: a Thistlefur Ursa went for Ruul. The first
Frostbolt put the mage in combat, the defence looks only for enemies whose
target is the mage, found none, and he stood still for half a minute while Ruul
was beaten. The game client says whom each creature is after; that decides here.
"""
from dataclasses import dataclass, field
from time import monotonic

CAST_YARDS = 28.
WATCH_SECONDS = 480.


@dataclass
class Ward:
    entry: int
    name: str
    guid: str = ''
    until: float = 0.
    attackers: set = field(default_factory=set)     # every one seen going for him


_ward = None


def watch_over(npc, name, now=monotonic):
    """He walks with this one now. Module-wide: the recovery after an interruption has its own driver."""
    global _ward
    guid = getattr(npc, 'guid', '') or ''
    if _ward is None or _ward.guid != guid:
        _ward = Ward(npc.entry, name, guid)
    _ward.until = now()+WATCH_SECONDS


def release():
    global _ward
    _ward = None


def current(now=monotonic):
    return _ward if _ward is not None and _ward.guid and now() < _ward.until else None


def goes_for_ward(guid):
    """True for one that was seen going for him: a fight of ours, whomever it hits this moment."""
    ward = current()
    return ward is not None and guid in ward.attackers


def attackers(rows):
    """Those among `rows` that are after him or after the mage."""
    ward = current()
    if ward is None:
        return []
    return [m for m in rows if m.guid != ward.guid and m.health
            and (getattr(m, 'target', None) == ward.guid or getattr(m, 'on_him', None) is True)]


def next_attacker(state, *, driver, fresh, log):
    """Select the next one to fight while he escorts. (state, False) when the ordinary search should."""
    from wotlkbuddy.combat.crowd_control import protected_control_target, select_exact
    from wotlkbuddy.live.world_position import WorldPositionError
    from wotlkbuddy.questing.encounter import Enemy
    ward, awareness = current(), getattr(driver, 'awareness', None)
    if ward is None or awareness is None or not callable(getattr(driver, 'combat_position', None)):
        return state, False
    try:
        here = driver.combat_position(state).position
        rows = awareness.read(state, here)
    except (WorldPositionError, OSError):
        return state, False
    if not any(m.guid == ward.guid for m in rows):
        return state, False
    found = attackers(rows)
    ward.attackers.update(m.guid for m in found)
    # On the mage first, then the weakest: one down at a time.
    found.sort(key=lambda m: (m.position.distance_to(here) > CAST_YARDS, m.on_him is not True, m.health))
    for mob in found:
        enemy = Enemy(mob.guid, mob.entry, awareness.names.get(mob.entry, ''), mob.position, mob.level, 'unknown', mob.health)
        state = select_exact(state, enemy, driver=driver, fresh=fresh)
        if state.player.target_guid == mob.guid and not protected_control_target(state, driver):
            log(f'Escort: {enemy.name or mob.entry} is after {"him" if mob.on_him else ward.name}; fighting it')
            return state, True
        if not state.player.in_combat or state.player.dead:
            return state, True
    # Nobody is at them this moment: no Tab onto a bystander.
    return (state, False) if found else (fresh(state), True)
