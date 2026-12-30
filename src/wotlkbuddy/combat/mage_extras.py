"""The Mage spells without a button: Mana Shield, Evocation, a mana gem, Remove Curse, wards, Ice Block.

The operator 20261229: 'mana shield is a useful skill, so is conjure mana gem, evocation, remove
curse and so on'. He had bought them and never cast one. All twelve buttons are taken, so they are
cast by name. The addon reports no cooldown for them; the times are kept here.
"""
from time import monotonic

from wotlkbuddy.live.potion_telemetry import MANA_GEMS

# Spell -> (level it is taught at, seconds before he casts it again).
SPELLS = {'Remove Curse': (18, 8.), 'Mana Shield': (20, 8.), 'Evocation': (20, 481.), 'Fire Ward': (20, 31.),
          'Frost Ward': (22, 31.), 'Conjure Mana Gem': (28, 60.), 'Ice Armor': (30, 0.), 'Ice Block': (30, 301.)}
RETRY = 30.             # after one that did nothing
ASK_AGAIN = 1800.       # about a spell he did not know
GEM_SECONDS = 121.
SHIELD_BELOW, SHIELD_MANA = .60, .40    # his health; and mana, which pays for what it absorbs
GEM_BELOW = .50
EVOCATE_BELOW = .40     # it gives back about 60% of the bar in 8 seconds
ICE_BELOW = .20
FROZEN = frozenset({'Frost Nova', 'Frostbite'})
SCHOOLS = {'Fire Ward': ('fire', 'flame', 'scorch', 'immolat', 'pyro'), 'Frost Ward': ('frost', 'icicle', 'ice lance', 'blizzard')}

_asked = {}             # (character, spell) -> (known, when)
_next = {}              # spell or 'gem' -> when he may use it again


def knows(state, spell):
    return _asked.get((state.player.guid, spell), (False, 0.))[0]


def ready(state, spell, now):
    return knows(state, spell) and now >= _next.get(spell, 0.)


def ask_spellbook_once(*, capture, driver, log, sleep, now=monotonic):
    """Which of them he knows; those he does not are asked about again later, for the trainer teaches more."""
    state, new = capture(), []
    if getattr(state, 'player', None) is None or state.player.in_combat or state.player.dead or state.truncated:
        return
    for spell, (level, _) in SPELLS.items():
        known, when = _asked.get((state.player.guid, spell), (False, -1e9))
        if state.player.level < level or known or now()-when < ASK_AGAIN:
            continue
        driver.chat('/wbtability '+spell)
        for _ in range(8):
            sleep(.15)
            state = capture()
            answer = getattr(state, 'spellbook_diagnostic', None)
            if getattr(answer, 'name', None) == spell:
                _asked[state.player.guid, spell] = answer.status == 'OK', now()
                new += [spell] if answer.status == 'OK' else []
                break
        if state.player.in_combat:
            break
    if new:
        log('Also knows: '+', '.join(new))


def share(state):
    return state.resources.mana/max(1, state.resources.max_mana)


def cast(state, spell, *, driver, fresh, now, command=None):
    """(state, True) when mana was spent on it."""
    for _ in range(8):          # the global cooldown would swallow it
        if not any(a.name == 'Frostbolt' and a.cooldown_ms > 0 for a in getattr(state, 'action_spells', ()) or ()):
            break
        state = fresh(state, .15)
        if state.player.dead or state.resources is None:
            return state, False
    before = state.resources.mana
    driver.chat(command or '/cast '+spell)
    for _ in range(4):
        state = fresh(state, .15)
        if spell in state.player_auras or state.resources is not None and state.resources.mana < before-10:
            _next[spell] = now()+SPELLS[spell][1]
            return state, True
        if state.player.dead:
            break
    _next[spell] = now()+RETRY
    return state, False


def gem(state):
    """The ready mana gem in the bags, or None."""
    stacks = getattr(getattr(state, 'potion_inventory', None), 'stacks', ()) or ()
    return next((s for s in stacks if s.item in MANA_GEMS and s.quantity > 0 and s.ready
                 and s.level <= state.player.level), None)


def use_gem(state, *, driver, fresh, log, now):
    stone = gem(state)
    if stone is None or share(state) > GEM_BELOW or now() < _next.get('gem', 0.):
        return state, False
    before = state.resources.mana
    _next['gem'] = now()+GEM_SECONDS
    driver.chat(f'/use {stone.bag} {stone.slot}')
    state = fresh(state, .3)
    if state.resources is not None:
        log(f'Mana gem: mana {before} to {state.resources.mana}')
    return state, False         # it takes no time of its own: go on with this beat


def ice_block(state, *, driver, fresh, log, now):
    from wotlkbuddy.combat.consumables import potion_choice
    from wotlkbuddy.combat.mage_tactics import nova_ready
    target, choice = state.combat_target, potion_choice(state)
    if (state.player.health > ICE_BELOW*state.player.max_health or not ready(state, 'Ice Block', now())
            or choice is not None and choice[0] == 'health' or nova_ready(state, driver) is not None
            or target is None or target.dead or target.health <= .1*max(1, target.max_health)):
        return state, False
    state, done = cast(state, 'Ice Block', driver=driver, fresh=fresh, now=now)
    log(f'Ice Block at {state.player.health} health: nothing reaches him for 10 seconds, and Frost Nova comes back'
        if done else 'Ice Block did not go off')
    return (sit_in_ice(state, fresh=fresh), True) if done else (state, False)


def sit_in_ice(state, *, fresh):
    for _ in range(22):
        if 'Ice Block' not in state.player_auras or state.player.dead or not state.player.in_combat:
            break
        state = fresh(state, .5)
    return state


def remove_curse(state, *, driver, fresh, log, now):
    curse = getattr(state, 'player_curse', None)
    if (not curse or not ready(state, 'Remove Curse', now()) or share(state) < .1
            or state.player.in_combat and state.player.health < .35*state.player.max_health):
        return state, False
    state, done = cast(state, 'Remove Curse', driver=driver, fresh=fresh, now=now,
                       command='/cast [target=player] Remove Curse')
    log(f'Removed {curse}' if done else f'Remove Curse did not go off on {curse}')
    return state, done


def being_hit(state):
    target = state.combat_target
    return (target is not None and not target.dead and target.attacks_player is True
            and target.health > .25*max(1, target.max_health))


def mana_shield(state, *, driver, fresh, log, now):
    if ('Mana Shield' in state.player_auras or not ready(state, 'Mana Shield', now()) or not being_hit(state)
            or state.player.health > SHIELD_BELOW*state.player.max_health or share(state) < SHIELD_MANA
            or FROZEN.intersection(state.target_auras)):
        return state, False
    state, done = cast(state, 'Mana Shield', driver=driver, fresh=fresh, now=now)
    if done:
        log(f'Mana Shield at {state.player.health}/{state.player.max_health} health')
    return state, done


def ward(state, *, driver, fresh, log, now):
    """Against the spell his target is casting right now."""
    casting = getattr(state, 'target_cast', None)
    if not casting or not being_hit(state) or share(state) < .3:
        return state, False
    name = casting[0].lower()
    spell = next((w for w, words in SCHOOLS.items() if any(word in name for word in words)), None)
    if spell is None or spell in state.player_auras or not ready(state, spell, now()):
        return state, False
    state, done = cast(state, spell, driver=driver, fresh=fresh, now=now)
    if done:
        log(f'{spell} against {casting[0]}')
    return state, done


def evocate(state, *, driver, fresh, log, now, stop=lambda _: False):
    """Stand still for the 8 seconds of it, or as long as nothing comes in between."""
    first = best = state.resources.mana
    began = rose = now()
    driver.chat('/cast Evocation')
    while now()-began < 9. and now()-rose < 3.2 and share(state) < .98:
        state = fresh(state, .5)
        if state.player.dead or state.resources is None or stop(state):
            break
        if state.resources.mana > best+.05*state.resources.max_mana:
            best, rose = state.resources.mana, now()
    done = best > first+.1*max(1, getattr(state.resources, 'max_mana', 1) or 1)
    _next['Evocation'] = now()+(SPELLS['Evocation'][1] if done else RETRY)
    log(f'Evocation: mana {first} to {best}' if done else 'Evocation did not go off')
    return state, done


def evocate_behind_the_sheep(state, *, driver, fresh, log, now):
    from wotlkbuddy.combat.crowd_control import others_on_him
    if ('Polymorph' not in state.target_auras or share(state) > EVOCATE_BELOW
            or not ready(state, 'Evocation', now()) or others_on_him(state, driver, log)):
        return state, False
    return evocate(state, driver=driver, fresh=fresh, log=log, now=now,
                   stop=lambda s: 'Polymorph' not in s.target_auras)


def before_beat(state, *, driver, fresh=None, log=None, now=monotonic, **_):
    """At the start of every beat of a fight, before Nova, sheep and bolts: at most one of them."""
    if (not callable(fresh) or state.truncated or state.player.dead or not state.player.in_combat
            or state.resources is None or not callable(getattr(driver, 'chat', None))):
        return state
    if 'Ice Block' in state.player_auras:
        return sit_in_ice(state, fresh=fresh)
    if state.current_cast_remaining_ms or state.fireball_cast_remaining_ms:
        return state
    for use in (use_gem, ice_block, remove_curse, mana_shield, ward, evocate_behind_the_sheep):
        state, done = use(state, driver=driver, fresh=fresh, log=log, now=now)
        if done or state.player.dead or not state.player.in_combat or state.resources is None:
            break
    return state


def before_drinking(state, goal, *, driver, fresh, log, now=monotonic):
    """At rest: a curse off, and Evocation in place of half a minute with the water when he is nearly dry."""
    kw = dict(driver=driver, fresh=fresh, log=log, now=now)
    state = remove_curse(state, **kw)[0]
    if share(state) < min(goal, EVOCATE_BELOW) and ready(state, 'Evocation', now()) and not getattr(state, 'swimming', None):
        state = evocate(state, **kw)[0]
    return state


def make_gem(state, *, driver, fresh, log, now=monotonic):
    """A mana gem for the next hard fight, when there is none and water to drink after making it."""
    seen = getattr(state, 'potion_inventory', None)
    if (not ready(state, 'Conjure Mana Gem', now()) or seen is None or not seen.bag_complete
            or any(s.item in MANA_GEMS for s in seen.stacks) or state.resources.free_bag_slots < 3
            or share(state) < .6 or state.mage_supplies is None or state.mage_supplies.water_count < 1
            or getattr(state, 'swimming', None)):
        return state
    _next['Conjure Mana Gem'] = now()+ASK_AGAIN      # an addon that does not list gems never shows one
    driver.chat('/cast Conjure Mana Gem')
    for _ in range(9):
        state = fresh(state, .5)
        if any(s.item in MANA_GEMS for s in getattr(state.potion_inventory, 'stacks', ()) or ()):
            _next['Conjure Mana Gem'] = 0.
            log('Made a mana gem')
            return state
    log('No mana gem came of Conjure Mana Gem')
    return state
