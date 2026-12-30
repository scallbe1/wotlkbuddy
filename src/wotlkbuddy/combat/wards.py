"""Short, GUID-checked diversion from a verified enemy to its combat-log ward."""
import re
from time import monotonic

from wotlkbuddy.live.world_position import WorldPositionError


def live(state):
    return (state.player.in_combat and not state.player.dead and not state.truncated
            and not getattr(state, 'spell_targeting', False))


def hostile(state, guid):
    t = state.combat_target
    return (live(state) and state.player.target_guid == guid and t and t.attackable
            and not t.dead and t.health > 0 and t.reaction in (1, 2, 3, 4)
            and t.entry_id == int(guid[6:12], 16))


def hover(state, owner, guid, driver, fresh):
    """Some clients skip totems during name targeting. Never steer or click blindly."""
    factory = getattr(driver, 'corpse_mouse', None)
    if not callable(factory) or state.mouse_world_dead is None:
        return state
    mouse = factory()
    for x, y in ((.50, .56), (.46, .56), (.54, .56), (.50, .49)):
        if not live(state) or state.player.target_guid != owner:
            break
        mouse.move(x, y)
        state = fresh(state)
        for sample in range(2):
            if (not live(state) or state.player.target_guid != owner
                    or state.mouse_world_guid != guid or state.mouse_world_dead is not False):
                break
            if sample == 0:
                state = fresh(state)
        else:
            mouse.left_click()
            return fresh(state)
    return state


SILENCE_SECONDS = 5.        # what is left of a 6 second silence once a cast has told him of it


class WardResponse:
    def __init__(self):
        self.attempts = {}
        self.heard = None       # the last client error he has dealt with
        self.silent_until = 0.

    def shoot_while_silenced(self, state, *, driver, fresh, log, now=monotonic):
        """The wand works through a silence; spells do not.

        Live 20261227-002339: two Felmusk Satyrs silenced him in turn, and he died
        after 26 seconds and eight Fireballs that never left his hand.
        """
        from wotlkbuddy.questing.defense import wand_equipped
        error = getattr(state, 'ui_error', None)
        count, _, message = error if isinstance(error, tuple) and len(error) == 3 else (0, '', '')
        before, self.heard = self.heard, count      # an error from before this fight says nothing
        if before not in (None, count) and 'while silenced' in str(message).lower():
            self.silent_until = now()+SILENCE_SECONDS
            shoot, target = getattr(driver, 'shoot_wand', None), state.combat_target
            if callable(shoot) and wand_equipped(state) and target and not target.dead:
                shoot()
                log('Silenced: shooting the wand until his spells are back')
        if now() >= self.silent_until:
            return state, False
        return fresh(state, .5), True

    def respond(self, state, *, driver, fresh, log):
        if live(state):
            state, silenced = self.shoot_while_silenced(state, driver=driver, fresh=fresh, log=log)
            if silenced:
                return state, True
        ward = getattr(state, 'target_ward', None)
        if not ward or not live(state):
            return state, False
        from wotlkbuddy.combat.crowd_control import others_on_him
        if others_on_him(state, driver):        # three seconds each while two and three of them beat him
            return state, False
        guid, name = ward
        owner = state.player.target_guid
        select = getattr(driver, 'target_objective_name', None)
        cast = getattr(driver, 'cast_action_spell', None)
        if (not callable(select) or not callable(cast) or owner == guid
                or self.attempts.get(guid, 0) >= 2 or sum(self.attempts.values()) >= 4
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 '()-]{0,49}", name)
                or state.current_cast_remaining_ms or state.fireball_cast_remaining_ms):
            return state, False
        self.attempts[guid] = self.attempts.get(guid, 0) + 1
        log(f'Enemy ward: {name} {guid} supporting {owner}; verifying target')
        if select(name):
            state = fresh(state, .22)
        if live(state) and state.player.target_guid == owner:
            state = hover(state, owner, guid, driver, fresh)
        if hostile(state, guid):
            face = getattr(driver, 'face_combat_target', None)
            if callable(face):
                try:
                    state = face(state)
                except WorldPositionError:      # it ran out or was destroyed just now
                    state = fresh(state, .1)
        fired = False
        for tick in range(3):
            if not hostile(state, guid):
                break
            action = next((a for spell in ('Fire Blast', 'Frostbolt', 'Fireball')
                           for a in state.action_spells if a.name == spell and a.usable
                           and a.in_range is True and a.cooldown_ms == 0), None)
            if action is None:
                if tick < 2:
                    state = fresh(state, .25)
                continue
            cast(state, action.spell_id)
            fired = True
            log(f'Enemy ward: cast {action.name} on {name} {guid}')
            state = fresh(state, .3)
            for _ in range(4):
                remaining = state.current_cast_remaining_ms or state.fireball_cast_remaining_ms or 0
                if not live(state) or remaining <= 0:
                    break
                state = fresh(state, min(2.5, remaining / 1000 + .1))
            break
        if not fired:
            log(f'Enemy ward: no verified shot at {guid}; resuming original fight')
            self.attempts[guid] = 2
        if live(state) and state.player.target_guid != owner:
            driver.chat('/targetlasttarget')
            state = fresh(state, .22)
        if live(state) and state.player.target_guid != owner:
            log(f'Enemy ward: original {owner} not restored; reacquiring through combat loop')
        # Always re-enter ordinary target authorization before the next cast.
        return state, True
