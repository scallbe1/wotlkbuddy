"""One decision for every pull: take it, clear a guard first, rest, wait or avoid.

Too many separate checks were talking the bot out of its quests. Live
20261220-022244 shows why. Around Ivar the Foul three separate checks said
take the fight (a fair group, patience spent, a clearly weaker group of
three) and a fourth, the camp check, counted one more Ravenclaw Slave and
said no. The no won, Ivar was written off as a fight he could not win, and
he walked to The Dead Fields. Every check had its own idea of who would join,
how strong was too strong and how full his bars had to be.

This module is now the only place those questions are answered:

* who comes: `isolation.forecast` (the target, anything that answers its call
  for help, anything in aggro reach of where he stands, patrols walking in);
* too strong: an elite, rare or far-higher enemy, or an unknown level in a
  group, is avoided; an unclassified creature close by means look again;
* how many: two ordinary enemies at or below his level, three ordinary melee
  on average more than three levels below (`isolation.outclassed`),
  one when a member of a pair is above his level, never more than three;
* how tough: their health together and each one's against his;
* how full: one fixed table by group size and strength;
* too many: the enemy that can be fought alone from here is pulled first
  ('clear_first'), or, if a patrol is what spoils it, he waits for it;
  after waiting twice the patrol stops counting.

The verdict is logged once, in one line, with its reason.
"""
from dataclasses import dataclass

from wotlkbuddy.questing.isolation import (MAX_ENGAGED, WEAK_ENGAGED, WEAK_GAP, forecast, isolated_choice,
                                           is_patrol, may_come, note_positions, outclassed, remember_choice)

PREFIX = 'fight check: '
FULL_KIT_LEVEL = 26       # Counterspell, Frost Nova, Blizzard and Cone of Cold
FAR_BELOW = 8             # levels, on average
PATIENCE = 2              # waits on one target before a walking patrol stops counting
UNKNOWN_NEAR_YARDS = 16.  # an unclassified creature this close to the fight: look again


@dataclass(frozen=True)
class Verdict:
    kind: str                 # take | clear_first | rest | wait | avoid
    group: tuple
    reason: str
    first: object = None      # clear_first: the enemy to pull before the target

    def plan(self):
        from wotlkbuddy.questing.encounter import PullPlan
        reason = PREFIX + self.reason
        if self.kind == 'clear_first':
            reason = 'isolation: ' + reason      # the hunt pulls the named guard
        elif self.kind == 'rest':
            reason += ' (health or mana too low for a fresh pull)'
        elif self.kind == 'wait':
            reason += ' (independent pull window changed; reobserve)'
        return PullPlan(self.kind == 'take', tuple(self.group), reason)


def label(m):
    level = m.level if isinstance(getattr(m, 'level', None), int) else '?'
    return f'{getattr(m, "name", None) or m.entry} L{level}'


def with_gray_helpers(f, enemies, player):
    """A gray enemy does not notice him, but it does answer its friend's call.

    Live 20261215-160541: four gray Darkeye Bonecasters standing together were
    pulled one 'at a time' and all four came, casting; fourteen deaths.
    """
    from math import hypot
    from wotlkbuddy.navigation.assist import call_yards, helps
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.isolation import Forecast
    have = {f.chosen.guid, *(m.guid for m in f.joiners)}
    c = f.chosen.position
    extra = [m for m in enemies if m.guid not in have and gray_to(player, m) and helps(m.entry, f.chosen.entry)
             and abs(m.position.z - c.z) <= 4
             and hypot(m.position.x - c.x, m.position.y - c.y) <= call_yards(m.entry, f.chosen.entry)]
    if not extra:
        return f
    return Forecast(f.chosen, (*f.joiners, *extra),
                    (*f.reasons, *(f'{getattr(m, "name", None) or m.entry} (answers the call for help)'
                                   for m in extra)))


def strong_advantage(player, group):
    """Three at once: ordinary melee, one archer at most, on average more than three levels below him.

    Three Bristleback archers took him from 642 health to 212 (live 20261228-073358): they
    stand 26 yards off and shoot, out of reach of Frost Nova and Blizzard.
    Nor three with one among them that runs for help when it is hurt, unless they are
    down before that matters: three Grimtotem were seven after half a minute (live 20270102-000545).
    A creature whose rank the client did not report needs four levels (the
    Agamand crypt Ancestors report no rank and were taken at level 14).
    """
    from wotlkbuddy.combat.mob_roles import role_of
    from wotlkbuddy.navigation.assist import runs_at
    from wotlkbuddy.questing.encounter import gray_to
    return outclassed(player, group) and (len(group) < 3 or (
        sum(role_of(getattr(m, 'entry', 0)) == 'ranged' for m in group) <= 1
        and not (any(runs_at(getattr(m, 'entry', 0)) and not gray_to(player, m) for m in group)
                 and sum(getattr(m, 'health', 0) for m in group) > QUICK*getattr(player, 'max_health', 0)))) and all(
        m.classification == 'normal' or m.level <= player.level - 4 for m in group)


def far_below(player, group):
    """Ordinary, on average eight levels or more below him, and only one of them casts or shoots.

    Live 20261228-041649: at 27, rested, he stood in range of Captain Fairmount (20) and did
    not shoot, for the Marine (16) and the Preserver (16, a healer) beside him. He has
    Counterspell, Frost Nova and Blizzard for them. The four Bonecasters who killed him so
    often were all casters. Archers count too (strong_advantage).
    """
    from wotlkbuddy.combat.mob_roles import role_of
    return (player.level >= FULL_KIT_LEVEL
            and all(getattr(m, 'classification', 'normal') in ('normal', 'unknown') for m in group)
            and sum(player.level-m.level for m in group) >= FAR_BELOW*len(group)
            and sum(role_of(getattr(m, 'entry', 0)) in ('healer', 'caster', 'ranged') for m in group) <= 1)


def fight_limit(player, group):
    """How many of these he fights at once."""
    from wotlkbuddy.questing.encounter import gray_to
    if any(not isinstance(getattr(m, 'level', None), int) or m.level <= 0 for m in group):
        return 1
    if strong_advantage(player, group):
        return WEAK_ENGAGED
    if all(gray_to(player, m) for m in group):
        return WEAK_ENGAGED if far_below(player, group) else MAX_ENGAGED
    if any(m.level > player.level or getattr(m, 'classification', 'normal') not in ('normal', 'unknown')
           for m in group):
        return 1
    if len(group) == WEAK_ENGAGED and one_with_weak_pair(player, group):
        return WEAK_ENGAGED
    return MAX_ENGAGED


def healing_potions(state):
    """Healing potions in his bags; None when the bag read is incomplete."""
    from wotlkbuddy.questing.potion_procurement import inventory_counts
    try:
        counts = inventory_counts(state)
    except AttributeError:
        return None
    return None if counts is None else counts.get('health', 0)


def pair_needs_potion(state, player, group):
    """Two at once that are not a walkover, with no healing potion in the bags.

    The operator 20261221 (demo 20261221-125252): 'if I am fighting 2 at once then I
    need a potion or I'll die'. His three fights against two Rot Hides went to
    63 and 90 health, with a potion, and the third killed him.
    """
    return (needs_help(player, group) and not quick_pair(player, group) and healing_potions(state) == 0
            and not sheep_first(state, group))


def needs_help(player, group):
    """Two or more that are not a walkover: he needs a potion in the bags, or one of the two asleep."""
    from wotlkbuddy.questing.encounter import gray_to
    return not (len(group) < 2 or strong_advantage(player, group) or all(gray_to(player, m) for m in group))


QUICK = 2.                # times his own health: what two enemies have together and he still burns down in time


def quick_pair(player, group):
    """Two ordinary ones, neither above his level, that die before they hurt him much.

    The operator 20261230, two level 3 spiders (142 health together, he had 87 at level 4): 'we could pull 2 and
    win if we wanted'. The Rot Hides that nearly killed him had 2.4 times his health and more.
    """
    return len(group) == 2 and all(
        isinstance(getattr(m, 'level', None), int) and 0 < m.level <= player.level
        and getattr(m, 'classification', 'normal') in ('normal', 'unknown') and getattr(m, 'health', 0)
        for m in group) and sum(m.health for m in group) <= QUICK*getattr(player, 'max_health', 0)


def sheep_first(state, group):
    """No strong potion for these two, but one can be sheeped (encounter.open_with_control does it)."""
    from wotlkbuddy.combat.crowd_control import polymorph_ready, sheep_pair
    return (healing_potions(state) == 0 and needs_help(state.player, group) and polymorph_ready(state)
            and sheep_pair(state.player, group) is not None)


def bars(state, group):
    """needs(), and nearly full when the opening is a sheep: crowd_control asks for that much."""
    from wotlkbuddy.combat.crowd_control import is_healer, sheep_pair
    group = tuple(group)
    asleep = (sheep_first(state, group) or (any(map(is_healer, group)) and sheep_pair(state.player, group))
              or relies_on_sheep(state.player, group))
    return (.95, .90) if asleep and needs_help(state.player, group) else needs(state.player, group)


def limit_now(state, group):
    """fight_limit, or one when a pair needs a healing potion he does not have."""
    group = tuple(group)
    limit = fight_limit(state.player, group)
    if limit < WEAK_ENGAGED and relies_on_sheep(state.player, group) and ready_for_three(state):
        return WEAK_ENGAGED
    return 1 if limit > 1 and pair_needs_potion(state, state.player, group) else limit


def relies_on_sheep(player, group):
    """Three that are two, once the one caster among them sleeps: ordinary, all well below him.

    Live 20270102-045825, a cave of Goggers of level 16-17 at level 21: two and a caster stood in the only way on. They
    found him awake and he died; twice he took them opening with Polymorph, and lost 45 health. In between he
    stood before them for thirteen minutes. Only as a pull, never as company for walking by.
    """
    from wotlkbuddy.combat import mob_roles
    from wotlkbuddy.combat.crowd_control import SHEEPABLE, casts_at_range
    if len(group) != WEAK_ENGAGED or strong_advantage(player, group) or not all(
            type(getattr(m, 'level', None)) is int and 0 < m.level <= player.level-WEAK_GAP
            and getattr(m, 'classification', 'normal') in ('normal', 'unknown') for m in group):
        return False
    casters = [m for m in group if casts_at_range(m)]
    awake = [m for m in group if m not in casters]
    return (len(casters) == 1 and mob_roles.creature_type(casters[0].entry) in SHEEPABLE
            and not any(mob_roles.role_of(m.entry) == 'ranged' for m in awake)
            and sum(player.level-m.level for m in group) > WEAK_GAP*len(group)
            and sum(getattr(m, 'health', 0) or 0 for m in awake) <= QUICK*getattr(player, 'max_health', 0))


def ready_for_three(state):
    """Polymorph for the caster, Frost Nova for the other two, a potion if it goes wrong."""
    from wotlkbuddy.combat.crowd_control import polymorph_ready
    return polymorph_ready(state) and healing_potions(state) != 0 and any(
        a.name == 'Frost Nova' and a.cooldown_ms == 0 for a in getattr(state, 'action_spells', ()))


def want_potions(state, driver, group):
    """Note that only a missing potion stops him from fighting this group.

    The next errand check then buys some instead of trying the same pair
    again (live 20261221-224123: half an hour of 'no healing potion in the
    bags' at the keep gate and not one trip to buy any).
    """
    if not fits(state.player, group) or not pair_needs_potion(state, state.player, tuple(group)):
        return
    note_potion_need(state, driver)


def note_potion_need(state, driver):
    need = getattr(driver, 'potion_need', None)
    if isinstance(need, dict) and state.player.guid not in need:
        need[state.player.guid] = 0.      # when the last try to buy some ended


def potions_wanted(state, driver, *, now=None):
    """A pair was refused for want of a potion and a buying trip is due."""
    from time import monotonic
    need = getattr(driver, 'potion_need', None)
    if not isinstance(need, dict) or state.player.guid not in need:
        return False
    last = need[state.player.guid]
    return not last or (monotonic() if now is None else now) - last >= 900.


def one_with_weak_pair(player, group):
    """One enemy not above his level with two gray ones beside it.

    Captain Melrache (L12) and his two L8 Bodyguards against a level 14 mage:
    the gray pair die in a few spells each, so the fight is really one. Three
    ordinary Scarlets three levels below (the Melrache camp at level 13) and
    the Moonrage Glutton trios that killed him twice stay a pair-at-most fight.
    """
    from wotlkbuddy.questing.encounter import gray_to
    return sum(1 for m in group if not gray_to(player, m)) <= 1


def needs(player, group):
    """(health, mana) fractions to open on this group: the one table.

    Gray: 60/40. One ordinary enemy 3+ levels below: 60/30; two such, or such
    a group on average more than 3 below: 60/45 (live 20261219-013549 walked
    30-40 yards back to drink after every one-Ancestor fight). Three of them:
    75/65 (two deaths to Moonrage trios at full bars). Otherwise one 70/30
    (demo 20261221-125252), two 90/80, three 90/85.
    """
    from wotlkbuddy.questing.encounter import gray_to
    group = tuple(group)
    if group and all(gray_to(player, m) for m in group):
        return (.90, .80) if len(group) > MAX_ENGAGED else (.60, .40)
    known = all(isinstance(getattr(m, 'level', None), int) and m.level > 0 for m in group)
    weaker = known and group and (outclassed(player, group) or (
        len(group) <= 2 and all(m.level <= player.level - 3 and getattr(m, 'classification', 'normal')
                                in ('normal', 'unknown') for m in group)))
    if weaker:
        return (.75, .65) if len(group) >= 3 else (.60, .30) if len(group) == 1 else (.60, .45)
    # The operator's demo 20261221-125252 (level 19, Rot Hides 16-18): he pulls the
    # next one with as little as a quarter of his mana (three or four
    # Fireballs kill one) and eats only below about 70% health. One ordinary
    # enemy: 70/30. An enemy of unknown level keeps the old 80/65.
    return {1: (.70, .30) if known else (.80, .65), 2: (.90, .80)}.get(len(group), (.90, .85))


def too_much_health(player, group):
    """Too tough together: over 2.5x his health for a pair (3x when both are
    below his level), or for three over
    3.5x together or any one of them past 1.15x his own."""
    if len(group) < 2:
        return False
    total = sum(max(0, getattr(m, 'health', 0) or 0) for m in group)
    if len(group) == 2:
        # The operator 20261221: the two Rot Hide Savages (18, 834 health together)
        # at the keep gate, at 19 with 312 health, are a pull to make, not a
        # reason to look for other fights. A pair below his level gets 3x.
        below = all(isinstance(getattr(m, 'level', None), int) and m.level < player.level for m in group)
        return total > (3. if below else 2.5) * player.max_health
    return total > 3.5 * player.max_health or any((getattr(m, 'health', 0) or 0) > 1.15 * player.max_health for m in group)


def fits(player, group):
    """Strength and size only: the fight check would take these together."""
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    group = tuple(group)
    return bool(group) and not any(unwinnable_enemy(player, m) for m in group) and (
        len(group) <= fight_limit(player, group) and not too_much_health(player, group))


def rested_for(player, resources, group, bars=None):
    """Health and mana for this group, from the one table."""
    if resources is None:
        return False
    hp_need, mana_need = bars or needs(player, tuple(group))
    return (player.health >= hp_need * max(1, player.max_health)
            and resources.mana >= mana_need * max(1, resources.max_mana))


def takes(player, resources, group):
    """The fight check would take these now: strong enough, few enough, rested."""
    return fits(player, group) and rested_for(player, resources, group)


def waits(driver, chosen):
    memory = getattr(driver, 'patrol_window_memory', None)
    if not isinstance(memory, dict):
        memory = {}
        driver.patrol_window_memory = memory
    return memory, f'{chosen.guid}:verdict'


def decide(state, chosen, enemies, where, driver, *, unknown=(), log=lambda _: None):
    """The verdict for pulling `chosen` from `where` with `enemies` in view."""
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    player, resources = state.player, state.resources
    spot, map_id = where.position, getattr(where, 'map_id', None)
    note_positions(driver, enemies)   # who wanders, who patrols
    f = forecast(chosen, tuple(enemies), spot, player=player, driver=driver, map_id=map_id)
    f = with_gray_helpers(f, enemies, player)
    group = (f.chosen, *f.joiners)
    strong = [m for m in group if unwinnable_enemy(player, m)]
    if strong:
        return Verdict('avoid', group, f'{", ".join(map(label, strong))} is elite, rare or too strong')
    if map_id is not None:
        from wotlkbuddy.questing.elite_avoidance import patrol_description, patrol_path_clear, route_patrols
        zones = route_patrols(driver, map_id)
        if zones and any(not patrol_path_clear((spot, m.position), zones, level=player.level) for m in group):
            return Verdict('wait', group, 'an elite patrol walks through the line of fire'
                           + (f' ({patrol_description(spot, zones)})' if patrol_description(spot, zones) else ''))
    near = [u for u in unknown if getattr(u, 'position', None) is None
            or any(u.position.distance_to(m.position) <= UNKNOWN_NEAR_YARDS for m in group)]
    if near:
        return Verdict('wait', group, 'an unclassified creature is close to the fight: '
                       + ', '.join(str(getattr(u, 'entry', '?')) for u in near))
    memory, key = waits(driver, chosen)
    from wotlkbuddy.questing.loners import one_at_a_time
    single = one_at_a_time(driver, state, where, chosen.entry)

    def most(those):
        return 1 if single and needs_help(player, those) and not quick_pair(player, those) else limit_now(state, those)
    limit = most(group)
    if not single and len(group) > limit and memory.get(key, 0) >= PATIENCE:
        settled = (f.chosen, *(m for m, why in zip(f.joiners, f.reasons) if 'patrol' not in why))
        if len(settled) <= limit_now(state, settled):
            group, limit = settled, limit_now(state, settled)
            log(f'Fight check: waited {PATIENCE} times and the patrol has not moved off; '
                'it no longer counts')
    if len(group) <= limit and not too_much_health(player, group):
        memory.pop(key, None)
        maybe = may_come(f, enemies, player=player, driver=driver, map_id=map_id)
        hp_need, mana_need = bars(state, (*group, *maybe))
        hp = player.health / max(1, player.max_health)
        mana = resources.mana / max(1, resources.max_mana) if resources is not None else 0.
        who = ', '.join(map(label, group))
        if hp < hp_need or mana < mana_need:
            driver.pull_rest_goal = hp_need, mana_need     # hunt_telemetry.rest goes this far
            return Verdict('rest', group, f'{who}{f" and maybe {len(maybe)} more" if maybe else ""}: needs {hp_need:.0%} health and {mana_need:.0%} '
                           f'mana, has {hp:.0%} and {mana:.0%}')
        return Verdict('take', group, f'{who} ({len(group)} of at most {limit}) at {hp:.0%} health, '
                       f'{mana:.0%} mana')
    why = (f'{len(group)} would come (at most {limit}): {", ".join(f.reasons)}'
           if len(group) > limit else
           f'{", ".join(map(label, group))} have more health together than he can burn through')
    alternative = isolated_choice(tuple(enemies), spot, player=player, driver=driver, map_id=map_id,
                                  exclude=(chosen.guid,), limit=most)
    if alternative is not None:
        remember_choice(driver, alternative.chosen)
        pair = (alternative.chosen, *alternative.joiners)
        if not rested_for(player, resources, pair, bars(state, pair)):
            # Live 20261227-172153: a Shaman and a Pathfinder opened on at 87% health and 63% mana.
            driver.pull_rest_goal = bars(state, pair)
            return Verdict('rest', pair, f'{", ".join(map(label, pair))} first: needs {driver.pull_rest_goal[0]:.0%} '
                           f'health and {driver.pull_rest_goal[1]:.0%} mana')
        return Verdict('clear_first', group, f'{why}; clear {label(alternative.chosen)} first '
                       f'({alternative.count} in that fight)', first=alternative.chosen)
    want_potions(state, driver, group)
    if any(is_patrol(driver, map_id, m) for m in f.joiners):
        return Verdict('wait', group, f'{why}; waiting for the patrol '
                       f'({memory.get(key, 0) + 1}/{PATIENCE})')
    return Verdict('avoid', group, f'{why}; nothing here can be pulled on its own')


def note_wait(driver, chosen, verdict):
    """Count one wait on a patrol; after PATIENCE of them it stops counting."""
    if 'waiting for the patrol' in verdict.reason:
        memory, key = waits(driver, chosen)
        memory[key] = memory.get(key, 0) + 1
