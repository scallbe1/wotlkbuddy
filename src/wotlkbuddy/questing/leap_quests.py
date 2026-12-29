"""Test of Faith: 'If you have faith, leap from the planks overlooking Thousand Needles.'

Dorn Plainstalker sends whoever takes the quest up to the planks. The place that counts hangs
in the air beside them. Live 20261229-024233: he took it for finished, asked for the reward on
the planks, left them by teleport, walked back and asked Dorn 250 times more.
"""
from functools import lru_cache
from math import cos, hypot, pi, sin
from pathlib import Path
from time import monotonic, sleep as real_sleep
from types import SimpleNamespace

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError

TABLE = Path(__file__).with_name('leap_quests.tsv')
ON_THE_LEDGE = 80.          # yards from the place, along the ground
SENT_UP = 90.               # seconds after he takes it; live 20261229-053000: between 30 and 36
STEP = .3                   # seconds forward between two looks at the journal
ABOVE_GROUND = 45.          # yards: a Blink here breaks the fall


@lru_cache(maxsize=1)
def leaps():
    """{quest id: its giver, with what escort.accept wants to know of one}"""
    rows = [r.split('\t') for r in TABLE.read_text('utf-8').splitlines() if r and r[0] != '#']
    return {int(q): SimpleNamespace(quest_id=int(q), npc_entry=int(entry), npc_name=name, title='',
                                    route=(Vec3(float(x), float(y), float(z)),)) for q, entry, name, x, y, z in rows}


def on_the_ledge(where, place):
    at, to = where.position, place.position
    return where.map_id == place.map_id and hypot(at.x-to.x, at.y-to.y) <= ON_THE_LEDGE and -10. < at.z-to.z < 40.


def starts_at(quest_id, place, where):
    """Where he has to walk for this place: to the giver, when it is a leap and he is not up there."""
    giver = leaps().get(quest_id)
    return place.position if giver is None or on_the_ledge(where, place) else giver.route[0]


def take_it_again(quest, place, *, position, profile, cap, driver, nav, db, pid, log, sleep=real_sleep, now=monotonic):
    """From the ledge there is only the giver's way: drop the quest, take it, and wait until he stands there."""
    from wotlkbuddy.professions.reach import walk_to
    from wotlkbuddy.questing import escort
    from wotlkbuddy.questing.npc_visit import visit_npc
    from wotlkbuddy.questing.quest_offers import accept_npc_offers
    giver = SimpleNamespace(**{**vars(leaps()[quest.quest_id]), 'title': quest.title})
    log(f'{quest.title!r}: {giver.npc_name} sends him up when he takes it; dropping it to take it again')
    if position(cap()).position.distance_to(giver.route[0]) > 100.:
        walk_to(giver.route[0], cap=cap, driver=driver, nav=nav, pid=pid, log=log)
    escort.abandon(giver, cap=cap, driver=driver, log=log)
    escort.accept(giver, profile=profile, cap=cap, driver=driver, nav=nav, db=db, pid=pid, log=log, take=accept_npc_offers,
                  visit=lambda _giver, profile: visit_npc(npc_name=giver.npc_name, npc_id=giver.npc_entry, pid=pid,
                                                          capture=cap, driver=driver, nav=nav, spawns=db, log=log))
    started = now()
    while now()-started < SENT_UP:
        sleep(1.)
        try:
            if on_the_ledge(position(cap()), place):
                return
        except (OSError, RuntimeError):         # the loading screen
            continue
    raise LiveControlError(f'{quest.title!r}: {giver.npc_name} did not send him up')


def lip(place, where, nav):
    """The ground up there nearest the place, that he can walk to; None when there is none."""
    for yards in range(8, 60, 4):
        for turn in range(16):
            x, y = place.position.x+yards*cos(turn*pi/8), place.position.y+yards*sin(turn*pi/8)
            for up in range(24, -1, -6):
                ground = nav.nearest_point(place.map_id, Vec3(x, y, place.position.z+up))
                if ground is None or hypot(ground.x-x, ground.y-y) > 2. or ground.z < place.position.z-5.:
                    continue
                way = nav.find_path(place.map_id, where.position, ground)
                if way and way[-1].distance_to(ground) <= 3.:
                    return ground
                break
    return None


def leap(quest, place, *, position, cap, driver, nav, log, face=None, sleep=real_sleep):
    """Forward toward the place until the journal says it is done. True when it does."""
    from wotlkbuddy.combat.blink import ready_blink
    from wotlkbuddy.combat.mage_tactics import backward_pulse
    from wotlkbuddy.live.face_point import face_point
    halted = lambda: driver.emergency_stop_requested() or not driver.wow_is_foreground()

    def done(state):
        return any(q.quest_id == quest.quest_id and q.complete for q in state.quests)
    log(f'{quest.title!r}: running off the ledge, as it asks')
    driver.chat('/cast Slow Fall')              # does nothing when he does not know it or has no feather
    sleep(1.6)
    state = (face or face_point)(place.position, capture=cap, keyboard=driver.keyboard, position=position,
                                 stop_requested=halted)
    ledge, blinked = position(state).position.z, False
    floor = next((g.z for d in range(40, 220, 12) if (g := nav.nearest_point(
        place.map_id, Vec3(place.position.x, place.position.y, ledge-d))) is not None and g.z < ledge-30), None)
    for _ in range(60):
        if state.player.dead:
            break
        at = position(state).position
        falling = at.z < ledge-8.
        if falling and not blinked and floor is not None and at.z <= floor+ABOVE_GROUND and ready_blink(state) is not None:
            driver.cast_blink(state)
            blinked = True
        elif done(state) and not falling:
            return True
        elif done(state) or floor is not None and at.z <= floor+3.:
            sleep(.1)                           # it counted; down he goes
            if floor is None or at.z <= floor+3.:
                break
        else:
            backward_pulse(driver, sleep, .08 if falling else STEP, 'forward')
        state = cap()
    log(f'{quest.title!r}: ' + ('the leap counted' if done(state) else 'the leap did not count'))
    return done(state)
