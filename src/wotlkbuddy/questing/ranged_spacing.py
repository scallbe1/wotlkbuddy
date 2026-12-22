"""Position the mage before committing to a corridor pull."""
from math import cos, sin, isfinite
from time import sleep as real_sleep

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError


CLOSE_YARDS=15.


def firing_step(origin, facing, target, company):
    """One step back from an enemy close enough to be on him within a cast.

    From CLOSE_YARDS out he casts at once. Backing up to full range from 20
    yards cost 55 walks and several seconds each at the keep (live
    20261221-224123); the operator opens from where he stands (demo 20261221-182902).
    """
    distance=origin.distance_to(target)
    if not isfinite(facing) or not 8<=distance<CLOSE_YARDS or abs(origin.z-target.z)>3:
        return None
    dx,dy=cos(facing),sin(facing)
    if (target.x-origin.x)*dx+(target.y-origin.y)*dy<.9*distance:
        return None
    length=min(3.,CLOSE_YARDS+1.-distance)
    end=Vec3(origin.x-length*dx,origin.y-length*dy,origin.z)
    for other in company:
        before=origin.distance_to(other.position)
        after=end.distance_to(other.position)
        if after<before and after<26:
            return None
    return end


def make_range(state,driver,awareness,guid,entry,fresh,log,*,sleep=real_sleep):
    """Back up in measured steps. The normal pull assessment runs afterward."""
    from wotlkbuddy.combat.mage_tactics import backward_pulse
    from wotlkbuddy.questing.threat_scan import verified_ranged_target
    from wotlkbuddy.questing.elite_avoidance import route_patrols,patrol_path_clear
    locate=getattr(driver,'combat_position',None)
    clear=getattr(driver,'direct_path_clear',None)
    if (not callable(locate) or not callable(clear) or not awareness
            or getattr(driver,'forward_object_route',False) is not True
            or not getattr(driver,'keyboard',None) or getattr(driver,'linked_fight',None)
            or getattr(state.resources,'class_token',None)!='MAGE'):
        return state
    for _ in range(6):
        if state.player.in_combat:
            return state
        if state.player.target_guid!=guid or not verified_ranged_target(state.combat_target,entry):
            raise LiveControlError('Unsafe encounter: independent pull window changed; reobserve')
        if not any(a.name=='Frostbolt' and a.in_range is True for a in state.action_spells):
            break
        where=locate(state)
        start=where.position
        _,enemies,unknown=awareness.survey(state,where,probe=False)
        primary=next((m for m in enemies if m.guid==guid and m.entry==entry),None)
        if primary is None or unknown:
            break
        end=firing_step(start,where.facing_rad,primary.position,[m for m in enemies if m.guid!=guid])
        if end is None or not clear(start,end) or not clear(end,primary.position):
            break
        if not patrol_path_clear((start,end),route_patrols(driver,where.map_id),level=state.player.level):
            break
        backward_pulse(driver,sleep,start.distance_to(end)/4.5)
        state=fresh(state,.12)
        if state.player.in_combat:
            return state
        after=locate(state)
        if (after.map_id!=where.map_id or after.position.distance_to(end)>1.8 or
                abs(after.position.z-start.z)>1.2 or not clear(after.position,primary.position)):
            raise LiveControlError('Unsafe encounter: independent pull window changed; reobserve')
        distance=after.position.distance_to(primary.position)
        if distance<start.distance_to(primary.position)+.45:
            break
        log(f'Frostbolt positioning: backed up to {distance:.1f}y, checking patrols')
    return state
