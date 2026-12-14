"""Review observed equipment changes only at safe breaks in questing."""
from time import sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.gear import best_cloth_upgrade, equip_mage_upgrades


def signature(state):
    return (state.player.guid, state.player.level, state.bag_armor,
            state.equipped_armor, state.weapon_swap_safe)


def ready(state, owner, driver):
    if state.player.guid != owner or not owner:
        raise LiveControlError('Character changed during inventory update')
    if driver.emergency_stop_requested() or not driver.wow_is_foreground():
        raise LiveControlError('Gear review interrupted by Escape or focus loss')
    return not (state.truncated or state.player.dead or state.player.in_combat or
                state.loot_open or state.merchant_open or
                (state.dialog and state.dialog.kind != 'none'))


def review_change(before, state, *, capture, driver, log, reward=False, sleep=real_sleep):
    """Wait briefly for asynchronous reward/loot updates. Return fresh state and equipped IDs."""
    if getattr(getattr(state,'resources',None),'class_token',None) != 'MAGE':
        return state, ()
    owner = before.player.guid
    previous = getattr(driver,'_reviewed_gear',None)
    looted = state.loot_sequence != before.loot_sequence
    if (not reward and not looted and state.gear_scan_complete
            and previous == signature(state)):
        return state, ()
    for attempt in range(9):
        if not ready(state,owner,driver):
            log('Gear check deferred until safe and out of combat with panels closed')
            return state, ()
        if state.gear_scan_complete:
            changed = not before.gear_scan_complete or signature(before) != signature(state)
            if changed or not (reward or looted) or attempt >= (4 if reward else 1):
                break
        if attempt < 8:
            sleep(.2)
            state = capture()
    if not state.gear_scan_complete:
        log('Gear check deferred: incomplete bag or equipment scan after retries')
        return state, ()
    if not state.bag_armor or previous == signature(state):
        driver._reviewed_gear = signature(state)
        return state, ()
    # Start from the checked snapshot, then require fresh slot evidence before input.
    last = state
    first = iter((state,))
    def observe():
        nonlocal last
        snapshot = next(first, None)
        if snapshot is None:
            snapshot = capture()
        if snapshot.player.guid != owner:
            raise LiveControlError('Character changed during gear review')
        last = snapshot
        return snapshot
    equipped = equip_mage_upgrades(capture=observe,driver=driver,log=log,sleep=sleep)
    state = last
    if state.gear_scan_complete and best_cloth_upgrade(state) is None:
        driver._reviewed_gear = signature(state)
    else:
        driver._reviewed_gear = None
    return state, equipped


def review_reward(title, *, capture, driver, log, hud, report):
    hud.set(goal=f'Equip rewards from {title}', action='Checking Mage gear')
    state = capture()
    _, upgraded = review_change(state,state,capture=capture,driver=driver,log=log,reward=True)
    if upgraded:
        report['equipped_item_ids'] = tuple(upgraded)
