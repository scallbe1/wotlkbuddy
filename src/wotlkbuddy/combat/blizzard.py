"""Blizzard on two or more enemies that Frost Nova holds close together.

Rank 1 (Spell.dbc 10/42208): 36 damage a second for 8 seconds to everything
within 8 yards, about 290 each; Frostbolt does about 345 to one in that time.
It never hurts the caster, so he may stand in it. The first version asked for
exactly two enemies within 5 yards of each other, 9 to 18 yards off, and
stopped at the first scratch: not one cast in any log since he learned it.
"""
from math import atan2,cos,sin
from time import monotonic

from wotlkbuddy.live.control import LiveControlError


TOTEM_HEALTH=10     # a ward or totem is not one more enemy
BAR_SLOT={}         # player guid -> action slot; the addon reports it only out of combat
TOGETHER=7.         # yards from his target: inside the 8-yard circle put on it
WOULD_WAKE=10.      # an enemy not fighting him this close to the circle's middle: no Blizzard
STOP_BELOW=.35      # of his health: the channel ends and he defends himself
FIRST_TICKS=2.2     # seconds; by then the circle has hurt two of them, or it lies wrong
CURSOR=((.50,.50),(.50,.46),(.50,.42),(.50,.55),(.47,.47),(.53,.47),(.50,.38),(.44,.44),(.56,.44))
DOWN=.02            # of the screen: one step from its body toward its feet
GROUND=(.50,.47)    # when none of them comes under the cursor: just ahead of him, where they
AHEAD=(7.,13.)      # stand at this distance (live 20261228-221810 at 9.5 yards: two of three dead)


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


def blizzard_group(state,driver):
    """(the enemies one Blizzard on his target would hit, None), or ((), why not)."""
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    from wotlkbuddy.questing.encounter import gray_to
    if not state.combat_target or state.combat_target.attacks_player is not True:
        return (),'his target is not on him'
    where=driver.combat_position(state)
    _,enemies,unknown=driver.awareness.survey(state,where,probe=False)
    primary=next((m for m in enemies if m.guid==state.player.target_guid),None)
    if primary is None or primary.entry!=state.combat_target.entry_id:
        return (),'his target is not in the scan'
    gap=lambda m:m.position.distance_to(primary.position)
    # The scan reads whom each enemy targets; unread, only those at its side count.
    on_him=lambda m:getattr(m,'on_him',None) is True or getattr(m,'on_him',None) is None and gap(m)<=5
    group=tuple(m for m in enemies if m is primary or gap(m)<=TOGETHER and on_him(m))
    if len(group)<2:
        return (),'only one of them stands there'
    fight=getattr(driver,'linked_fight',None)
    sheep=getattr(getattr(fight,'secondary',None),'guid',None)
    taken={m.guid for m in group}
    if sheep is not None and (sheep in taken or any(m.guid==sheep and gap(m)<=WOULD_WAKE for m in enemies)):
        return (),'it would wake the sheep'
    idle=next((m for m in (*enemies,*unknown) if m.guid not in taken and gap(m)<=WOULD_WAKE
               and not on_him(m) and not gray_to(state.player,m)
               and getattr(m,'health',99)>TOTEM_HEALTH),None)     # a ward or totem
    if idle is not None:
        return (),f'{getattr(idle,"name",None) or idle.entry} beside them is not in the fight yet'
    if any(unwinnable_enemy(state.player,m) or abs(m.position.z-where.position.z)>3 for m in group):
        return (),'one is too strong or on other ground'
    if primary.position.distance_to(where.position)>28:
        return (),'out of its range'
    return group,None


def straight_ahead(state,driver):
    """His target stands before him at the distance the middle of the screen shows."""
    where=driver.combat_position(state)
    _,enemies,_=driver.awareness.survey(state,where,probe=False)
    at=next((m.position for m in enemies if m.guid==state.player.target_guid),None)
    if at is None or not AHEAD[0]<=at.distance_to(where.position)<=AHEAD[1]:
        return False
    turn=atan2(at.y-where.position.y,at.x-where.position.x)-where.facing_rad
    return abs(atan2(sin(turn),cos(turn)))<=.35


def to_the_feet(state,mouse,x,y,guids,fresh):
    """Down its body to where it stands: the circle lies on the ground the cursor points at, and
    behind a chest that is the floor yards farther back. Live 20261229-004432: on two rooted
    ones 9 yards before him, 'it hits nobody'.
    """
    for _ in range(8):
        mouse.move(x,y+DOWN)
        lower=fresh(state,.1)
        if lower.blizzard_observation not in guids:
            mouse.move(x,y)
            return fresh(lower,.05)
        state,y=lower,y+DOWN
    return state


def put_it_down(state,driver,action,group,fresh,mouse):
    """Hover one of them, press Blizzard, click. (the state after the click, why it was not put down or None)

    Live 20261228: three of four never started. The circle was given a third of a second to
    appear, and one press; a press that falls into a busy moment of the client is lost.
    """
    guids,target={m.guid for m in group},state.player.target_guid
    for x,y in CURSOR:
        mouse.move(x,y)
        state=fresh(state,.12)
        if state.player.target_guid!=target or not ready_blizzard(state):
            return state,'the root ended first'
        if state.blizzard_observation in guids:
            state=to_the_feet(state,mouse,x,y,guids,fresh)
            break
    else:
        if not straight_ahead(state,driver):
            return state,'none of them came under the cursor'
        mouse.move(*GROUND)
    for _ in range(2):
        action=ready_blizzard(state)
        if not action:
            return state,'the root ended first'
        driver.aim_blizzard(state,action)
        for _ in range(6):
            state=fresh(state,.12)
            if state.spell_targeting:
                break
        if state.spell_targeting:
            break
    if not state.spell_targeting:
        return state,'the game did not show its circle'
    if (state.player.target_guid==target and state.player.in_combat and not state.truncated
            and not state.player.dead and blizzard_group(state,driver)[0]):
        mouse.left_click()
        state=fresh(state,.25)
    if state.spell_targeting:
        driver.chat('/stopspelltarget')
        state=fresh(state,.25)
        if state.spell_targeting:
            raise LiveControlError('Blizzard targeting cursor did not clear')
        return state,'no ground under the cursor'
    return state,None if state.blizzard_observation=='channel' else 'it was interrupted'


def try_blizzard(state,driver,fresh,log,*,now=monotonic):
    from wotlkbuddy.combat.crowd_control import say_once
    # Nova can still hold the global cooldown after a short retreat.
    for _ in range(4):
        if (ready_blizzard(state) or not state.player.in_combat or state.player.dead or state.truncated
                or not any(a.name=='Frostbolt' and 0<a.cooldown_ms<=700 for a in state.action_spells)):
            break
        state=fresh(state,.15)
    face=getattr(driver,'face_combat_target',None)
    if ready_blizzard(state) and callable(face):
        state=face(state)
    action,factory=ready_blizzard(state),getattr(driver,'corpse_mouse',None)
    if not action or not callable(factory) or not callable(getattr(driver,'aim_blizzard',None)):
        say_once(driver,'blizzard-not-ready',log,'Blizzard not cast: '+(
            'below 45% health' if state.player.health<.45*state.player.max_health else
            'not enough mana, still cooling down, or his target is not rooted'))
        return state
    group,why=blizzard_group(state,driver)
    if not group:
        say_once(driver,f'blizzard-{why}',log,f'Blizzard not cast: {why}')
        return state
    log(f'Blizzard on {len(group)} rooted attackers: '+', '.join(str(getattr(m,'name',None) or m.entry) for m in group))
    state,why=put_it_down(state,driver,action,group,fresh,factory())
    if why:
        log(f'Blizzard did not start: {why}')
        return state
    before,started,hurt={m.guid:m.health for m in group},now(),False
    for _ in range(60):
        state=fresh(state,.2)
        if state.blizzard_observation!='channel' or not state.player.in_combat or state.player.dead:
            break
        _,enemies,_=driver.awareness.survey(state,driver.combat_position(state),probe=False)
        left=[m for m in enemies if m.guid in before and m.health>0]
        # Two of them: one alone may be the work of somebody he guards.
        hurt=hurt or len(before)-len(left)+sum(m.health<before[m.guid] for m in left)>=2
        reason=('it hits nobody' if not hurt and now()-started>FIRST_TICKS else
                'health is low' if state.player.health<STOP_BELOW*state.player.max_health else
                'one is left' if len(left)<2 else None)
        if reason:
            log(f'Blizzard stopped after {now()-started:.0f}s: {reason}')
            driver.chat('/stopcasting')
            return fresh(state,.2)
    log(f'Blizzard: {now()-started:.0f}s')
    return state
