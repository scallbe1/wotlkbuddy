"""A short, verified two-attacker Blizzard opportunity after Frost Nova."""
from wotlkbuddy.live.control import LiveControlError


BAR_SLOT={}     # player guid -> action slot; the addon reports it only out of combat


def ready_blizzard(state):
    if (not getattr(state,'blizzard_observation',None) or state.blizzard_observation=='channel'
            or state.spell_targeting is not False or state.truncated or state.player.dead
            or not state.player.in_combat or state.player.health<.45*state.player.max_health
            or state.actionbar_page!=1 or state.current_cast_remaining_ms
            or 'Frost Nova' not in state.target_auras):
        return None
    # BZ outside targeting mode requires an exact spellbook match, usable
    # mana and a finished cooldown. Preserve an occupied tenth button.
    if not any(a.name=='Blizzard' for a in state.action_spells):
        return 'spellbook'
    return next((a for a in state.action_spells if a.name=='Blizzard' and a.usable
                 and a.spell_id>0 and a.cooldown_ms==0 and a.in_range is not False),None)


def second_attacker(state,driver):
    """Both must be clear of melee and close enough to share one ground effect."""
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    if (getattr(driver,'linked_fight',None) or not state.combat_target
            or state.combat_target.attacks_player is not True):
        return None
    where=driver.combat_position(state)
    _,enemies,unknown=driver.awareness.survey(state,where,probe=False)
    # The successful tower pull had 37 creatures in view but only two
    # clustered at the aim point. Check both the player and the blast area.
    primary=next((m for m in enemies if m.guid==state.player.target_guid),None)
    if primary is None:
        return None
    partners=[m for m in enemies if m.guid!=primary.guid and
              m.position.distance_to(primary.position)<=5]
    if len(partners)!=1:
        return None
    other=partners[0]
    bystanders=[m for m in enemies if m.guid not in (primary.guid,other.guid)]
    if any(m.position.distance_to(where.position)<=10 or
           min(m.position.distance_to(p.position) for p in (primary,other))<=12
           for m in (*bystanders,*unknown)):
        return None
    if (primary.guid!=state.player.target_guid or primary.entry!=state.combat_target.entry_id
            or primary.guid==other.guid or primary.position.distance_to(other.position)>5
            or any(unwinnable_enemy(state.player,m) or abs(m.position.z-where.position.z)>2
                   or not 9<=m.position.distance_to(where.position)<=18 for m in (primary,other))):
        return None
    return other.guid


def try_blizzard(state,driver,fresh,log):
    # Nova can still hold the global cooldown after a short retreat.
    for _ in range(3):
        if ready_blizzard(state) or not second_attacker(state,driver):
            break
        nova_guid=state.player.target_guid
        if (not state.player.in_combat or state.player.dead or state.truncated or
                'Frost Nova' not in state.target_auras or not any(
                    a.name=='Frostbolt' and 0<a.cooldown_ms<=500 for a in state.action_spells)):
            return state
        state=fresh(state,.15)
        if state.player.target_guid!=nova_guid:
            return state
    action=ready_blizzard(state)
    factory=getattr(driver,'corpse_mouse',None)
    if not action or not callable(factory) or not callable(getattr(driver,'aim_blizzard',None)):
        return state
    other=second_attacker(state,driver)
    if not other:
        return state
    mouse=factory()
    target=state.player.target_guid
    for x,y in ((.50,.54),(.50,.62),(.46,.56),(.54,.56),(.50,.46)):
        mouse.move(x,y)
        state=fresh(state,.16)
        if state.player.target_guid!=target or ready_blizzard(state)!=action:
            return state
        if state.blizzard_observation==other:
            break
    else:
        return state
    if second_attacker(state,driver)!=other:
        return state
    driver.aim_blizzard(state,action)
    for _ in range(3):
        state=fresh(state,.16)
        if state.spell_targeting:
            break
    if state.spell_targeting:
        if (state.blizzard_observation==other and state.player.target_guid==target
                and state.player.in_combat and not state.truncated and not state.player.dead
                and second_attacker(state,driver)==other):
            mouse.left_click()
            state=fresh(state,.25)
        if state.spell_targeting:
            driver.chat('/stopspelltarget')
            state=fresh(state,.25)
            if state.spell_targeting:
                raise LiveControlError('Blizzard targeting cursor did not clear')
            return state
    if state.blizzard_observation!='channel':
        return state
    log('Blizzard channel confirmed on two rooted attackers')
    health=state.player.health
    for _ in range(48):
        state=fresh(state,.32)
        if state.blizzard_observation!='channel':
            break
        if (state.player.health<health or not state.player.in_combat or
                state.player.target_guid!=target or second_attacker(state,driver)!=other):
            driver.chat('/stopcasting')
            return fresh(state,.2)
    return state
