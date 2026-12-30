"""Mage-specific buff maintenance with live aura confirmation."""
from time import sleep as real_sleep
from wotlkbuddy.live.control import LiveControlError, SupplyInterrupted
from wotlkbuddy.combat.mage_profile import MAGE

def restore_self_buff(*,state,capture,driver,name,field,sleep=real_sleep,log=lambda _:None):
    """Use a fixed self-target cast, then confirm aura on advancing frames."""
    rule=next((r for r in MAGE.buffs if (r.name,r.active_field)==(name,field)),None)
    if rule is None:
        raise ValueError('Unsupported recovery buff')
    guid=state.player.guid
    def check(s):
        if (s.truncated or s.player.dead or s.player.guid!=guid or
                s.resources is None or s.mage_buffs is None or
                driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            raise LiveControlError('Self-buff verification interrupted')
        return s
    # A previous instant spell can still be on the global cooldown.
    sleep(1.6)
    state=check(capture())
    if state.player.in_combat or getattr(state.mage_buffs,field):
        return state
    from wotlkbuddy.combat.mage_extras import knows
    commands=(('/cast Ice Armor',) if name=='Frost Armor' and knows(state,'Ice Armor') else ())+rule.commands
    for command in commands:
        if rule.clear_target and state.player.target_guid:
            driver.chat('/cleartarget')
            for _ in range(12):
                sleep(.25)
                state=check(capture())
                if state.player.in_combat or getattr(state.mage_buffs,field):
                    return state
                if not state.player.target_guid:
                    break
            else:
                log('Cannot verify cleared target before self-buff; deferring')
                return state
        previous=state.sequence
        mana_before=state.resources.mana
        driver.chat(command)
        for _ in range(20):
            sleep(.25)
            state=check(capture())
            if state.player.in_combat:
                return state
            if state.sequence!=previous and getattr(state.mage_buffs,field):
                log(f'Confirmed {name} on player; mana {mana_before}->{state.resources.mana}')
                return state
        log(f'{name} not confirmed after {command}; mana {mana_before}->{state.resources.mana}, '
            f'target={state.player.target_guid or "none"}')
    return state

def maintain_travel_buffs(*,state,capture,driver,log=lambda _:None,sleep=real_sleep):
    """One bounded self-buff pass; intellect failure is not fatal to travel."""
    if state.player.in_combat or state.mage_buffs is None:
        return state
    for rule in MAGE.buffs:
        name,known,field=rule.name,rule.known_field,rule.active_field
        if state.player.in_combat or state.mage_buffs is None:
            break
        if not getattr(state.mage_buffs,known) or getattr(state.mage_buffs,field):
            continue
        if state.resources.mana/max(1,state.resources.max_mana)<.45:
            log(f'Deferring {name}: insufficient mana reserve')
            break
        log(f'Maintaining Mage buff: {name}')
        state=restore_self_buff(state=state,capture=capture,driver=driver,
                                name=name,field=field,sleep=sleep,log=log)
        if state.player.in_combat:
            break
        if not getattr(state.mage_buffs,field):
            if rule.required:
                raise SupplyInterrupted('Cannot confirm Frost Armor buff; stop before pulling')
            log('Arcane Intellect not verified after both cast methods; continue with verified resources, retry next phase')
    if not state.player.in_combat:
        from wotlkbuddy.questing.scrolls import read_scrolls
        state=read_scrolls(state,capture=capture,driver=driver,sleep=sleep,log=log)
    return state


