"""Log actual attacker identity, live strength, and sourced capability hints.

No targeting, additional captures or movement: diagnostics observe the same
verified frames as defense. Nearby unverified mobs are not called attackers.
"""
from wotlkbuddy.combat.mob_roles import known_capabilities
from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy


def known(value):
    return 'unknown' if value is None or value=='' else str(value)


def attacker_description(state):
    player,target=state.player,state.combat_target
    name=getattr(player,'target_name','') or f'entry {target.entry_id}'
    level=getattr(target,'level',None)
    classification=getattr(target,'classification','')
    maximum=getattr(target,'max_health',None)
    capability=known_capabilities(target.entry_id)
    if capability is None:
        # The runtime treats an absent roster entry as melee at 20 yards, so say
        # that: 'unknown' read as 'no idea', when the risk is the assumption.
        role, detection='melee (assumed)','20y (default)'
        abilities='unknown (not in realm roster)'
    else:
        role, radius, spells=capability
        detection=f'{radius:g}y'
        abilities=spells or 'none listed (not proof of no abilities)'
    risk=('OVERMATCHED' if unwinnable_enemy(player,target) else 'not strength-gated') if isinstance(getattr(player,'level',None),int) else 'unknown'
    mana=getattr(state,'resources',None)
    resources=f"{known(getattr(mana,'mana',None))}/{known(getattr(mana,'max_mana',None))}"
    return (f'Attacker verified: {name} (entry {target.entry_id}, GUID {player.target_guid}); '
            f'level={known(level)}, HP={target.health}/{known(maximum)}, '
            f'rank={known(classification)}, type={known(getattr(target,"creature_type",None))}, '
            f'role={role}, realm detection={detection}, realm abilities={abilities}; '
            f'risk={risk}; player level={known(getattr(player,"level",None))}, '
            f'HP={player.health}/{player.max_health}, mana={resources}')


def observe_attacker_frames(fresh,initial,log,*,encounter_attackers=None,seen_attackers=None):
    """Emit once per verified GUID, including an attacker acquired during escape."""
    from wotlkbuddy.questing.defense import verified_attacker
    seen=set()
    def observe(state):
        if (not state.truncated and not state.player.dead and state.player.in_combat
                and verified_attacker(state) and state.player.target_guid not in seen):
            seen.add(state.player.target_guid)
            if isinstance(encounter_attackers,set):
                encounter_attackers.add(state.player.target_guid)
            if isinstance(seen_attackers,set):
                seen_attackers.add(state.player.target_guid)
            log(attacker_description(state))
            from wotlkbuddy.questing.lost_fights import note_attacker, share
            note_attacker(state.player.guid, state.combat_target.entry_id,
                          getattr(state.combat_target, 'level', None), guid=state.player.target_guid,
                          health=share(state.player))
    observe(initial)
    def wrapped(*args,**kwargs):
        state=fresh(*args,**kwargs)
        observe(state)
        return state
    return wrapped
