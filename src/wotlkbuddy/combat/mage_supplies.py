"""Verified Mage food/water upkeep for attended Horde quest progression.

Only casts learned Conjure Food/Water spells. Uses exactly observed conjured
bag IDs/slots via secure /use commands; never a Lua item-use script. All
restoration is checked against fresh game telemetry, never a guessed item.
"""
from __future__ import annotations

from time import monotonic, sleep as real_sleep
from typing import Callable

from wotlkbuddy.questing.first_aid import bandage_if_hurt, craft_all_cloth

from wotlkbuddy.live.chat_sync import chat_back_in_step
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError, SupplyInterrupted
from wotlkbuddy.live.frame_stall import TelemetryStalled


class SupplyCombatInterrupted(LiveControlError):
    """Fresh same-character telemetry confirms combat during supply upkeep."""


# Default solo-fight water threshold. Recent multi-enemy outcomes raise it.
MANA_AFTER_COMBAT_FLOOR = .60
# A conjured portion heals over 24 seconds; the client rejects another portion
# while that aura runs. This slightly wider window keeps a re-entry observing
# instead of repeating an input the client would refuse.
SEATED_GOAL=.85          # once he sits down he fills up this far at least
MAX_PORTIONS=4
SIP_SECONDS=1.6
HEALING_WINDOW_SECONDS = 30.


def _no_hostile_threat(state: ClientTelemetry) -> bool:
    t = state.combat_target
    return (not state.player.in_combat and
            (t is None or t.dead or not t.attackable or
             not (1 <= (t.reaction or 0) <= 3)))


def _post_recovery_satisfied(state: ClientTelemetry, mana_goal=MANA_AFTER_COMBAT_FLOOR) -> bool:
    return (state.resources is not None and
            state.player.health / max(1, state.player.max_health) >= .70 and
            state.resources.mana / max(1, state.resources.max_mana)
            >= mana_goal)


class SupplyFrameStalled(TelemetryStalled, SupplyInterrupted):
    """The frame stopped advancing during a supply action: wait it out or stop the run."""


class SupplySession:
    """One verified character's bounded resource observations and actions."""
    def __init__(self,*,capture,driver,guid,sleep,log):
        self.capture=capture
        self.driver=driver
        self.guid=guid
        self.sleep=sleep
        self.log=log

    def guard(self, state: ClientTelemetry) -> None:
        if (state.truncated or state.player.guid != self.guid or
                state.player.dead or
                state.resources is None or state.mage_supplies is None or
                self.driver.emergency_stop_requested() or
                not self.driver.wow_is_foreground()):
            raise LiveControlError('Player identity, life state, focus or supply telemetry changed')
        if state.player.in_combat:
            raise SupplyCombatInterrupted('Supplies interrupted by verified combat')

    def fresh(self, previous: ClientTelemetry, delay: float = .6) -> ClientTelemetry:
        self.guard(previous)
        # Observe combat during long conjure/drink waits, not only at their end.
        remaining=delay
        while remaining>.5:
            self.sleep(.5)
            self.guard(self.capture())
            remaining-=.5
        self.sleep(remaining)
        for _ in range(6):
            state = self.capture()
            self.guard(state)
            if state.sequence != previous.sequence:
                return state
            self.sleep(.2)
        # Live 20261219-200007: the frame stopped advancing (HP 301/317,
        # mana 731/885 for eight minutes) and every cycle restarted, drank,
        # and failed here again -- 62 cycles until the run's limit. A stalled
        # frame is the supervisor's to wait out, and to stop the run on.
        raise SupplyFrameStalled('Mage supply telemetry did not advance')

    def restore_naturally(self, state: ClientTelemetry, *, threshold: float) -> ClientTelemetry:
        # Regeneration can be sufficient at very low levels even without water.
        for _ in range(16):
            if state.resources.mana >= threshold * max(1, state.resources.max_mana):
                return state
            state = self.fresh(state, 1.5)
        return state

    @staticmethod
    def supply_count(state,kind):
        supply=state.mage_supplies
        return supply.water_count if kind=='water' else supply.food_count

    @staticmethod
    def resource_ratio(state,kind):
        return (state.resources.mana/max(1,state.resources.max_mana)
                if kind=='water' else state.player.health/max(1,state.player.max_health))

    def confirm_consumption(self,state,kind,count,low_mark,last=True):
        """The state once it is used; None when it was not, and this was not the last try.

        Live 20261230-000749: eight sips in two hours did not go off, each cost him half a minute
        on his feet and an attempt at his quest. A second sip at worst wastes a water.
        """
        after=self.fresh(state,1.0)
        for _ in range(6):
            if self.supply_count(after,kind)<count or self.resource_ratio(after,kind)>=low_mark:
                return after
            after=self.fresh(after,.5)
        if not last:
            return None
        # A missed /use (e.g. a recent spell or inventory change) need not
        # invalidate the quest. Give natural regeneration a bounded chance
        # to meet readiness without repeating an unconfirmed input.
        self.log(f'{kind.title()} confirmation delayed; observing natural recovery without another /use')
        for _ in range(12):
            if self.supply_count(after,kind)<count or self.resource_ratio(after,kind)>=low_mark:
                return after
            after=self.fresh(after,1.5)
        if self.supply_count(after,kind)<count or self.resource_ratio(after,kind)>=low_mark:
            return after
        raise SupplyInterrupted('Conjured consumable did not leave verified bag after bounded observation; '
                               'refusing additional /use commands')

    def observe_healing(self,kind,state):
        """Live resource ratio, remembered for the second-portion gate."""
        ratio=self.resource_ratio(state,kind)
        record=(getattr(self.driver,'mage_supply_healing',None) or {}).get((self.guid,kind))
        if record is not None:
            record[2]=ratio
        return ratio

    def healing_in_progress(self,state,kind):
        """True while the last portion is still visibly restoring resources.

        The client refuses another portion while that aura runs, so a re-entry
        must watch the rise instead of sending a /use that cannot land and then
        timing out on it. Once the resource stops moving the meal is finished
        and another portion is legal.
        """
        record=(getattr(self.driver,'mage_supply_healing',None) or {}).get((self.guid,kind))
        if record is None or monotonic()-record[0]>HEALING_WINDOW_SECONDS:
            return False
        ratio=self.resource_ratio(state,kind)
        climbing=ratio>record[2]
        record[2]=ratio
        if climbing:
            self.log(f'{kind.title()} regeneration is running; not sending a second /use')
        return climbing

    def mark_healing(self,state,kind):
        memory=getattr(self.driver,'mage_supply_healing',None)
        if not isinstance(memory,dict):
            memory={}
            self.driver.mage_supply_healing=memory
        ratio=self.resource_ratio(state,kind)
        memory[(self.guid,kind)]=[monotonic(),ratio,ratio]

    def start_meal(self,state,health_goal,mana_goal):
        """Eat at once when both food and drink are needed: they run together.

        Waiting for the drink to finish before starting the food doubled the
        rest. The food portion starts here without waiting; the water pass
        then waits for both, and the food pass sees its meal already running.
        """
        supply=state.mage_supplies
        if swimming(state,self.log):
            return state
        if (supply is None or supply.food_count<1 or supply.water_count<1
                or self.resource_ratio(state,'food')>=health_goal
                or self.resource_ratio(state,'water')>=mana_goal
                or self.healing_in_progress(state,'food')
                or not (0<=supply.food_bag<=4 and 1<=supply.food_slot<=36 and supply.food_item_id>0)):
            return state
        self.log(f'Eating and drinking together: food item {supply.food_item_id} first')
        self.driver.chat(f'/use {supply.food_bag} {supply.food_slot}')
        self.mark_healing(state,'food')
        return self.fresh(state,.4)

    def stay_seated(self,state,kind,goal):
        """Sit until the goal is reached or this portion is used up; standing up ends it.

        The operator 20261227: 'he should be drinking or double drinking right now
        but is just standing still'. He got up after a fifth of his mana, made
        bandages, and stood for a minute with water still in his bags. A portion
        is used up when his bar rises at less than half its best pace.
        """
        rises,ratio,best=[],self.observe_healing(kind,state),0.
        while ratio<goal:
            state=self.fresh(state,SIP_SECONDS)
            now=self.observe_healing(kind,state)
            rises,ratio=[*rises[-2:],now-ratio],now
            best=max(best,sum(rises))
            if len(rises)==3 and sum(rises)<=best/2:
                break
        return state

    def consume(self,state,kind,low_mark):
        """Eat or drink to the mark, with as many portions as that takes."""
        goal=max(SEATED_GOAL,low_mark)
        for portion in range(MAX_PORTIONS):
            before=self.resource_ratio(state,kind)
            state=self.one_portion(state,kind,low_mark if portion==0 else goal,goal)
            ratio=self.resource_ratio(state,kind)
            if ratio>=goal or ratio<=before or self.supply_count(state,kind)<1:
                break
        return state

    def one_portion(self,state,kind,low_mark,goal):
        state = self.capture()
        self.guard(state)
        ratio = self.resource_ratio(state,kind)
        if ratio >= low_mark:
            return state
        if swimming(state,self.log):
            return state
        supply = state.mage_supplies
        count = supply.water_count if kind == 'water' else supply.food_count
        bag, slot, item = ((supply.water_bag,supply.water_slot,supply.water_item_id) if kind == 'water'
                           else (supply.food_bag,supply.food_slot,supply.food_item_id))
        if count == 0:
            self.log(f'No verified conjured {kind} for low resources; '
                'natural regeneration remains available')
            return state
        if self.healing_in_progress(state,kind):
            return self.stay_seated(state,kind,goal)
        if not (0 <= bag <= 4 and 1 <= slot <= 36 and item > 0):
            raise LiveControlError('Invalid exact conjured item bag identity')
        self.log(f'Using verified conjured {kind} item {item} from bag {bag} slot {slot}; '
            f'HP {state.player.health}/{state.player.max_health}, mana {state.resources.mana}/{state.resources.max_mana}')
        for left in (2,1,0):
            self.driver.chat(f'/use {bag} {slot}')
            self.mark_healing(state,kind)
            after = self.confirm_consumption(state,kind,count,low_mark,last=not left)
            if after is not None:
                break
            state = self.capture()
            self.guard(state)
            self.log(f'The {kind} was not used; trying again')
        if self.supply_count(after,kind)>=count:
            self.log(f'{kind.title()} consumption unconfirmed, but live resource goal recovered; no duplicate /use')
            return after
        after = self.stay_seated(after,kind,goal)
        self.log(f'Finished {kind} regeneration observation: HP {after.player.health}/{after.player.max_health}, '
            f'mana {after.resources.mana}/{after.resources.max_mana}')
        return after



def swimming(state,log):
    """Food and water cannot be used in deep water (live 20261213-060405:
    after resurrecting in a lake every /use failed, and the run stopped)."""
    if getattr(state,'swimming',None) is True:
        log('Swimming; deferring supplies until ashore')
        return True
    return False


def maintain_mage_supplies(
    *, capture: Callable[[], ClientTelemetry], driver,
    log: Callable[[str], None] = lambda _: None,
    sleep: Callable[[float], None] = real_sleep,
    reserve: int = 4, max_conjures: int = 2,
    health_goal: float = .70, mana_goal: float = .45,
    restock: bool = True,
) -> ClientTelemetry:
    """Restock and drink/eat with bounded input, after live identity checks.

    Missing new-addon supply telemetry never authorizes speculative item use.
    Conjuration may be unavailable to an untrained level-4 Mage; food starts
    at level 6. Falling back to natural regeneration remains safe.
    """
    if not 1 <= reserve <= 20 or not 0 <= max_conjures <= 5:
        raise ValueError('Invalid Mage supply budgets')
    first = capture()
    guid = first.player.guid
    if (first.truncated or not guid or first.resources is None or
            first.resources.class_token.upper() != 'MAGE' or
            first.player.dead or driver.emergency_stop_requested() or
            not driver.wow_is_foreground()):
        raise LiveControlError('Living out-of-combat Mage required for supplies')
    if first.player.in_combat:
        raise SupplyCombatInterrupted('Supplies interrupted by verified combat')
    if first.mage_supplies is None:
        log('Mage supplies telemetry unavailable; updated addon is required '
            'for verified conjuring and eating/drinking')
        return first

    from wotlkbuddy.questing.safe_rest import before_meal
    first = before_meal(first, driver, health_goal, mana_goal, capture)
    if first.player.in_combat or first.player.dead or first.player.guid != guid:
        raise SupplyCombatInterrupted('Supplies interrupted by verified combat')
    from wotlkbuddy.questing.activity_priority_hud import begin_resource_priority, restore_priority
    previous_priority = begin_resource_priority(driver, first, health_goal, mana_goal, restock, reserve, log)
    session=SupplySession(capture=capture,driver=driver,guid=guid,sleep=sleep,log=log)
    state=first
    session.guard(state)

    from wotlkbuddy.combat.mage_extras import before_drinking, make_gem
    extras=dict(driver=driver,fresh=session.fresh,log=log)
    state=before_drinking(state,mana_goal,**extras)
    state=session.start_meal(state,health_goal,mana_goal)
    for kind, goal in (('water', mana_goal), ('food', health_goal)):
        # Consume existing supplies first, then replenish only if necessary.
        state=session.consume(state,kind,goal)
        casts = 0
        while casts < max_conjures:
            supply = state.mage_supplies
            count = supply.water_count if kind == 'water' else supply.food_count
            learned = (supply.knows_conjure_water if kind == 'water'
                       else supply.knows_conjure_food)
            ratio=(state.resources.mana/max(1,state.resources.max_mana) if kind=='water'
                   else state.player.health/max(1,state.player.max_health))
            goal=mana_goal if kind=='water' else health_goal
            if not restock and (count>0 or ratio>=goal):
                break  # Drink/eat existing supplies before making more in exposed terrain.
            if count >= reserve or learned is not True:
                # Untrained spells are expected at low levels; avoid repeating
                # this non-action every time a spawn is checked.
                break
            if state.resources.free_bag_slots < 1:
                log('No free bag slots for conjured supplies; not casting')
                break
            if state.resources.mana < .45 * max(1, state.resources.max_mana):
                if kind=='food' and state.mage_supplies.water_count>0:
                    state=session.consume(state,'water',.85)
                if state.resources.mana < .45 * max(1, state.resources.max_mana):
                    log(f'Waiting for natural mana regeneration: {state.resources.mana}/{state.resources.max_mana}')
                    state = session.restore_naturally(state, threshold=.55)
            if state.resources.mana < .45 * max(1, state.resources.max_mana):
                log('Mana too low to safely attempt conjuration')
                break
            previous = count
            log(f'Conjuring {kind} (verified reserve {count}/{reserve})')
            driver.chat(f'/cast Conjure {kind.title()}')
            state = session.fresh(state, 4.0)
            newer = (state.mage_supplies.water_count if kind == 'water'
                     else state.mage_supplies.food_count)
            if newer <= previous and chat_back_in_step(driver,capture,log,sleep=sleep):
                state = capture()
                session.guard(state)
                continue
            if newer <= previous:
                raise SupplyInterrupted(
                    f'Conjure {kind.title()} cast produced no verified item '
                    'increase; stopping instead of spamming casts')
            log(f'Conjured {kind}: {previous}->{newer}')
            casts += 1
            # Newly created water must be used before considering food.
            state=session.consume(state,kind,goal)

    # Food conjuration spends mana after the water pass. Recheck the
    # requested mana goal using existing verified water, without restocking
    # again or exceeding the bounded consume observation.
    state = session.consume(make_gem(state,**extras) if restock else state, 'water', mana_goal)
    restore_priority(driver, previous_priority)
    return state



def enough_for_next_fight(state,reserve,log):
    """Skip the drink when mana already covers the next fight and health is fine."""
    from wotlkbuddy.combat.encounter_reserve import next_fight_mana
    need=next_fight_mana(state,reserve)
    if (need is None or state.resources is None
            or state.player.health<.70*max(1,state.player.max_health)
            or state.resources.mana<need):
        return False
    log(f'Mana {state.resources.mana} covers the next fight (needs about {need}); '
        'no drink, mana recovers while walking')
    return True


def renew_buffs(state, *, capture, driver, defend, log, sleep):
    """Put back an armor or Intellect that ran out; a fight that starts meanwhile is fought."""
    from wotlkbuddy.combat.mage_buffs import maintain_travel_buffs
    from wotlkbuddy.combat.mage_profile import MAGE
    buffs = getattr(state, 'mage_buffs', None)
    if (state.player.in_combat or state.player.dead or state.resources is None or buffs is None
            or not any(getattr(buffs, r.known_field, False) and not getattr(buffs, r.active_field, True)
                       for r in MAGE.buffs)):
        return state
    try:
        state = maintain_travel_buffs(state=state, capture=capture, driver=driver, log=log, sleep=sleep)
    except SupplyInterrupted as exc:
        log(f'{exc}; trying again after the next fight')
        state = capture()
    return defend(state) if state.player.in_combat else state


def recover_after_encounter(*, initial, capture, driver, defend, log=lambda _:None,
                            sleep=real_sleep, max_rounds=4, quick_clear=False):
    """Renew what ran out, then rest; a buff there was no mana for comes after the drink.

    Live 20261228-221810: armor and Intellect ran out after 30 minutes on the way
    through Windshear Crag. Only a hunt and a new start renewed them, so he fought
    one Digger after another without either.
    """
    buffs = dict(capture=capture, driver=driver, defend=defend, log=log, sleep=sleep)
    state = renew_buffs(initial, **buffs)
    state = _rest_after_encounter(initial=state, capture=capture, driver=driver, defend=defend, log=log,
                                  sleep=sleep, max_rounds=max_rounds, quick_clear=quick_clear)
    return renew_buffs(state, **buffs)


def _rest_after_encounter(*, initial, capture, driver, defend, log, sleep, max_rounds, quick_clear):
    """Finish interrupted rests without leaving a verified active encounter.

    Quick single kills can recover mana in transit at baseline pressure.
    Multi-enemy fights raise the reserve and override the quick-clear shortcut.
    """
    from wotlkbuddy.combat.encounter_reserve import reserve_for
    reserve=reserve_for(driver)
    guid=initial.player.guid
    def check(s):
        if (not guid or s.truncated or s.player.guid!=guid or s.player.dead or
                s.resources is None or s.resources.class_token.upper()!='MAGE' or
                driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            raise LiveControlError('Character, focus or life state changed during post-combat recovery')
        return s
    state=check(initial)
    for _ in range(max_rounds):
        state=check(capture())
        if state.player.in_combat:
            log('New aggro during resource recovery; defending before resuming rest')
            state=check(defend(state))
            continue
        mana_goal=reserve.mana_goal
        from wotlkbuddy.questing.safe_rest import camp_ready
        # 'No hostile in range' must mean the creatures around him, not just
        # the target frame: live 20261218-204542 skipped the drink at 54% mana
        # with a Friar 7 yards from the path, walked on and was face-pulled.
        ready=camp_ready(driver,state,log)
        if quick_clear and reserve.pressure==0 and _no_hostile_threat(state) and ready:
            if state.player.health/max(1,state.player.max_health)>=.70:
                log('Quick kill with no hostile in range; mana recovers in transit')
                return state
            log('Quick kill with no hostile in range; eating only')
            try:
                state=maintain_mage_supplies(capture=capture,driver=driver,log=log,
                    sleep=sleep,health_goal=.90,mana_goal=0.0,restock=False)
            except SupplyCombatInterrupted:
                state=check(capture())
                if state.player.in_combat:
                    state=check(defend(state))
            continue
        if not ready:
            mana_goal=max(mana_goal,.90)
        elif _post_recovery_satisfied(state,reserve.mana_goal):
            return state
        if ready and enough_for_next_fight(state,reserve,log):
            return state
        if getattr(state,'swimming',None) is True:
            # No food, water or sitting in the water (live 20261213-165915:
            # he trod water for half a minute after each fight). To land first,
            # and on with the trip when there is none near.
            from wotlkbuddy.questing.safe_rest import withdraw_now
            state=check(withdraw_now(state,driver,capture))
            if state.player.in_combat:
                continue
        if getattr(state,'swimming',None) is True:
            log('In the water after the fight: moving on to recover on land')
            return state
        state=bandage_if_hurt(state,driver=driver,log=log,
            fresh=lambda previous,delay=.6:(sleep(delay),check(capture()))[1])
        log('Combat cleared; restoring health and mana before movement')
        try:
            state=maintain_mage_supplies(capture=capture,driver=driver,log=log,
                sleep=sleep,health_goal=.90,mana_goal=mana_goal,restock=False)
            # Rest is also the safe window to convert linen cloth into the
            # bandage stack the low-health policy heals with. A rejected
            # craft command must never end the rest, let alone the run.
            try:
                state=craft_all_cloth(state,driver=driver,log=log,
                    fresh=lambda previous,delay=.6:(sleep(delay),check(capture()))[1],
                    guid=guid,name=initial.player.name)
            except ValueError as craft_error:
                log(f'First aid: cloth conversion skipped: {craft_error}')
        except SupplyCombatInterrupted:
            state=check(capture())
            if state.player.in_combat:
                log('Supply upkeep interrupted by verified aggro; defending')
                state=check(defend(state))
            continue
        for waited in range(30):
            state=check(state)
            if state.player.in_combat:
                log('New aggro during regeneration; defending')
                state=check(defend(state))
                break
            if _post_recovery_satisfied(state,mana_goal):
                return state
            if waited>=2 and state.mage_supplies is not None and state.mage_supplies.water_count>0:
                break       # there is water: sit down again instead of standing here
            sleep(2)
            state=capture()
    state=check(capture())
    if state.player.in_combat:
        raise SupplyCombatInterrupted('Supplies interrupted by verified combat')
    if _post_recovery_satisfied(state,reserve.mana_goal) or (quick_clear and reserve.pressure==0 and
            _no_hostile_threat(state) and
            state.player.health / max(1, state.player.max_health) >= .70):
        return state
    raise SupplyInterrupted('Combat survived but health/mana did not recover; holding position')

