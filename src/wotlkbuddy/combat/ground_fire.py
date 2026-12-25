"""React to confirmed player Flamestrike damage, including during a bolt cast."""
from math import cos, sin, hypot, isfinite
from time import monotonic

from wotlkbuddy.combat.counterspell import counter_heal
from wotlkbuddy.combat.keep_facing import keep_facing
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError, _MOVEMENT_SCANCODES


def escape_direction(where, nearby, target_guid, clear, patrols, level):
    from wotlkbuddy.questing.elite_avoidance import patrol_path_clear
    start = where.position
    if not isfinite(where.facing_rad):
        return None
    fx, fy = cos(where.facing_rad), sin(where.facing_rad)
    choices = []
    for key, x, y in (('strafe-left',-fy,fx), ('strafe-right',fy,-fx),
                      ('backward',-fx,-fy), ('forward',fx,fy)):
        end = Vec3(start.x+11*x, start.y+11*y, start.z)
        if not patrol_path_clear((start,end),patrols,level=level):
            continue
        gap = 30.
        for mob in nearby:
            p = mob.position
            if abs(p.z-start.z)>8:
                continue
            dx, dy = p.x-start.x, p.y-start.y
            along = min(11.,max(0.,dx*x+dy*y))
            closest = hypot(dx-along*x,dy-along*y)
            limit = 6. if mob.guid == target_guid else 22.
            if closest < min(limit,hypot(dx,dy))-.25:
                break
            if mob.guid != target_guid:
                gap = min(gap,hypot(p.x-end.x,p.y-end.y))
        else:
            choices.append((gap, key, x, y))
    for _, key, x, y in sorted(choices,key=lambda c:-c[0]):
        points = [Vec3(start.x+x*d,start.y+y*d,start.z) for d in (0,2,4,6,8,10,11)]
        if all(clear(a,b) for a,b in zip(points,points[1:])):
            return key
    return None


def new_hit(state, driver):
    event = getattr(state,'flamestrike_hit',None)
    return bool(event and event != getattr(driver,'last_flamestrike_hit',None)
                and not state.truncated and not state.player.dead)


def dodge(state, *, driver, fresh, log, now=monotonic):
    """Move once per hit. A later damage tick can trigger a second escape."""
    if not new_hit(state, driver):
        return state, False
    driver.last_flamestrike_hit = state.flamestrike_hit
    locate = getattr(driver,'combat_position',None)
    clear = getattr(driver,'direct_path_clear',None)
    awareness = getattr(driver,'awareness',None)
    if not callable(locate) or not callable(clear) or awareness is None:
        log('Flamestrike hit: movement geometry unavailable')
        return state, False
    from wotlkbuddy.questing.elite_avoidance import route_patrols
    where = locate(state)
    _, enemies, unknown = awareness.survey(state,where,probe=False)
    key = escape_direction(where, (*enemies,*unknown), state.player.target_guid,
                           clear, route_patrols(driver,where.map_id), state.player.level)
    if not key:
        log('Flamestrike hit: no clear exit without another pull')
        return state, False
    log(f'Flamestrike hit: moving {key} out of the fire')
    scan = _MOVEMENT_SCANCODES[key]
    owner = state.player.guid
    started = now()
    moved = 0.
    if driver.emergency_stop_requested() or not driver.wow_is_foreground():
        raise LiveControlError('Flamestrike escape interrupted')
    driver.keyboard.key_down(scan)
    try:
        for _ in range(24):
            state = fresh(state, .13)
            if (state.truncated or state.player.dead or state.player.guid != owner
                    or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
                raise LiveControlError('Flamestrike escape interrupted')
            pos = locate(state)
            if pos.map_id != where.map_id or abs(pos.position.z-where.position.z)>3:
                break
            moved = hypot(pos.position.x-where.position.x,pos.position.y-where.position.y)
            elapsed = now()-started
            if moved >= 9.5 or elapsed >= (2.4 if key=='backward' else 1.55):
                break
            if elapsed>.55 and moved<.5:
                break
    finally:
        driver.keyboard.key_up(scan)
    log(f'Flamestrike: moved {moved:.1f} yards; reassessing combat')
    return state, True


class FireHit(Exception):
    def __init__(self, state):
        self.state = state


BAR_SHOWS_WITHIN = 1.       # seconds after the key; no bar by then: the game refused it


def _casting(state):
    return bool(state.current_cast_remaining_ms or state.fireball_cast_remaining_ms)


def watch_cast(fresh, driver, log=lambda _: None):
    """Interrupt only the cast observation, never swallow control exceptions.

    'No cast bar yet' is not 'cast finished'. Live 20261224-015830: the bar came
    later than the first looks, 28 times this returned about half a second into a
    Frostbolt, and he turned and stepped on, counted it as a miss before it had
    left his hands, and dropped the fight after two of those.
    """
    def observe(state, delay=.15):
        if getattr(state,'flamestrike_hit',None) is None:
            return fresh(state,delay)
        started = monotonic()
        deadline = started+delay
        seen, said = _casting(state), getattr(state,'ui_error',None)
        while True:
            state = fresh(state,min(.20,delay))
            if _casting(state):
                keep_facing(state,driver)
            if new_hit(state,driver):
                raise FireHit(state)
            state, countered = counter_heal(state,driver=driver,fresh=fresh,log=log)
            if countered:
                raise FireHit(state)    # his own cast ended for it: the next decision starts anew
            delay = deadline-monotonic()
            if _casting(state):
                seen = True
            elif seen or getattr(state,'ui_error',None) != said or monotonic()-started > BAR_SHOWS_WITHIN:
                return state
            if delay<=.03 or not state.player.in_combat:
                return state
    return observe
