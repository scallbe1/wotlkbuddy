"""Session-level bag, equipment, vendor and encounter-loot coordination."""
from __future__ import annotations

import sqlite3
import time


from dataclasses import asdict, dataclass, field

from wotlkbuddy.questing.bags import equip_bag_upgrades
from wotlkbuddy.questing.gear import equip_mage_upgrades
from wotlkbuddy.questing.merchant import free_bag_space
from wotlkbuddy.questing.encounter_loot import loot_encounter
from wotlkbuddy.questing.bag_pressure import BagSpaceBlocked, MIN_PULL_FREE_SLOTS
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.questing.activity_priority_hud import show_activity_priority


ROOM_FOR_A_TRIP = 10        # free slots; with less he sells to a merchant next door
SOLD_IN_PASSING = [-1e9]    # when
START_HEALING_POTIONS = 3  # enough to begin a run without a town trip


def enough_potions_to_start(state):
    from wotlkbuddy.questing.potion_procurement import inventory_counts
    counts = inventory_counts(state)
    return counts is not None and counts.get('health', 0) >= START_HEALING_POTIONS


HAND_IN_HERE_YARDS=15.


def ready_hand_in_here(state,profile,pid):
    """Title of a finished quest whose receiver is within 15 yards, or None."""
    from wotlkbuddy.live.control import LiveControlError
    from wotlkbuddy.live.world_position import verified_live_position
    from wotlkbuddy.questing.quest_batching import receiver_distance
    if profile is None or pid is None:
        return None
    try:
        _,coords=verified_live_position(state,pid=pid)
    except (LiveControlError,OSError,ValueError):
        return None
    return next((q.title for q in state.quests if q.complete
                 and receiver_distance(profile,q.quest_id,coords.position)<=HAND_IN_HERE_YARDS),None)


@dataclass
class SessionInventory:
    report: dict
    vendor_sales: list[dict] = field(default_factory=list)
    death_hazards: object = None

    def record_sale(self, sale):
        if sale is None:
            return None
        result = asdict(sale)
        self.vendor_sales.append(result)
        self.report['vendor_sales'] = self.vendor_sales
        return result

    def reconcile_upgrades(self, mode, *, cap, driver, log):
        """Equip newly looted bags before evaluating inventory pressure."""
        bag_upgrades = equip_bag_upgrades(capture=cap, driver=driver, log=log)
        if bag_upgrades:
            self.report['equipped_bag_ids'] = bag_upgrades
        if mode in ('objectives', 'collect', 'objects', 'turnin', 'vendor', 'train', 'quests'):
            state=cap()
            if not state.gear_scan_complete:
                log('Gear check deferred: '+(state.gear_problem or 'incomplete inventory scan at phase start'))
                return
            upgraded = equip_mage_upgrades(capture=cap, driver=driver, log=log)
            if upgraded:
                self.report['equipped_item_ids'] = upgraded

    def ensure_reward_space(self, *, quest_profile, profiles_root, pid, cap,
                            driver, nav, db, location, hud, set_native_status, log, force_sale=False):
        """Reserve bag space using the existing verified merchant policy."""
        state, _ = location()
        minimum = max(2, quest_profile.min_free_bag_slots + 1)
        if not force_sale and state.resources.free_bag_slots >= minimum:
            return None
        hud.set(goal='Free bag space for loot and quest rewards',
                action='Finding safe non-quest items to sell')
        set_native_status('vendor')
        show_activity_priority(driver, 'vendor',
                               detail=f'{state.resources.free_bag_slots} free slots, want {minimum}')
        try:
            sold = free_bag_space(
                profile=quest_profile, profiles_root=profiles_root,
                pid=pid, capture=cap, driver=driver, nav=nav, spawns=db,
                min_free_slots=minimum, force_sale=force_sale, log=log)
        except EncounterRouteUnavailable as exc:
            if state.resources.free_bag_slots < MIN_PULL_FREE_SLOTS:
                raise BagSpaceBlocked(str(exc)) from exc
            if force_sale:
                raise
            log(f'{exc}; {state.resources.free_bag_slots} free slots will do for now')
            return None
        result=self.record_sale(sold)
        if getattr(sold, 'after_free', minimum) < MIN_PULL_FREE_SLOTS:
            raise BagSpaceBlocked('Merchant could not restore minimum loot capacity')
        if sold is not None:
            self.discover_item_quests(cap=cap,driver=driver,profile=quest_profile,log=log)
        return result


    def sell_in_passing(self, *, profile, profiles_root, pid, cap, driver, nav, db, log, now=time.monotonic):
        """A merchant next door and the bags filling up: sell now, not from the far end of the next trip.

        Live 20261228-044200: he left Ratchet and Camp Taurajo with a handful of free slots, walked
        ten minutes to Stonetalon, filled the last ones with the first spider and used the
        Hearthstone to Ashenvale to sell. Half an hour later he was still on his way back.
        """
        from wotlkbuddy.questing.merchant import estimated_vendor_copper
        state=cap()
        if (state.truncated or state.player.dead or state.player.in_combat or state.resources is None
                or state.resources.free_bag_slots>=ROOM_FOR_A_TRIP or now()-SOLD_IN_PASSING[0]<300.
                or not estimated_vendor_copper(state,profile)):
            return None
        sale=free_bag_space(profile=profile,profiles_root=profiles_root,pid=pid,capture=cap,driver=driver,
            nav=nav,spawns=db,min_free_slots=1,force_sale=True,local_only=True,log=log)
        if sale is not None:
            SOLD_IN_PASSING[0]=now()        # what is left does not sell; not again every cycle
        return self.record_sale(sale)

    def liquidate_in_town(self, *, profile, profiles_root, pid, cap, driver, nav, db, log,
                          start=False):
        """A completed town errand authorizes a short local sale, not a return trip.

        The run-start visit is the exception: it may walk to the nearest
        merchant and potion supplier, because starting a run with full bags and
        a short potion stack is how the first hard fight goes wrong.
        """
        from wotlkbuddy.questing.merchant import estimated_vendor_copper
        state=cap()
        if (state.truncated or state.player.dead or state.player.in_combat
                or state.resources is None or state.trainer_open or state.merchant_open
                or state.loot_open or (state.dialog and state.dialog.kind!='none')
                or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            return None
        # Armor upgrades are worth the run-start walk on their own, even when
        # the potion stack is not (the operator: buying them protects him).
        armor_trip=start
        here=start and ready_hand_in_here(state,profile,pid)
        if here:
            # The operator 20261221: he fought to the top of Fenris Keep and stood at
            # the Dusty Shelf for the bot to hand The Hidden Niche in. A walk
            # to town from there throws the climb away: hand in first.
            log(f"Run start: {here!r} hands in right here; town errands wait until it is done")
            start=armor_trip=False
        elif start and enough_potions_to_start(state):
            # The operator: with three or more healing potions the run starts
            # where he stands; selling and topping up wait for the next time
            # questing brings him past a merchant (only one nearby is used now).
            log('Run start: healing potions on hand are enough; no trip to town '
                'to restock or sell, only a merchant close by')
            start=False
        sale=None
        worth=estimated_vendor_copper(state,profile)
        if worth is None:
            log(f'Nothing sold: the addon sent no list of what is in his bags '
                f'({state.resources.free_bag_slots} free slots)')
        elif worth>0:
            sale=free_bag_space(profile=profile,profiles_root=profiles_root,pid=pid,
                capture=cap,driver=driver,nav=nav,spawns=db,min_free_slots=1,
                force_sale=True,local_only=not start,log=log)
        self.replenish_potions(cap=cap,driver=driver,nav=nav,db=db,pid=pid,log=log,town=True,
                             profile=profile,start=start)
        self.replenish_armor(cap=cap,driver=driver,nav=nav,db=db,pid=pid,log=log,start=armor_trip,
                             profile=profile)
        return self.record_sale(sale)

    def replenish_potions(self,**kwargs):
        """Buy potions when short. An optional errand never ends the run."""
        from wotlkbuddy.questing.potion_procurement import replenish_local_potions
        log=kwargs.get('log') or (lambda message: None)
        kwargs.setdefault('death_hazards',self.death_hazards)
        try:
            spent=replenish_local_potions(**kwargs)
        except (ValueError,OSError,sqlite3.Error) as exc:
            log(f'Potion supplier search skipped: {exc}')
            return
        if spent:
            self.report['potion_purchase_copper']=self.report.get('potion_purchase_copper',0)+spent

    def potions_for_a_fight(self,*,cap,driver,log,**where):
        """The current goal is stuck behind a pair he will not fight without a potion.

        This errand is part of the goal, so it does not wait for it.
        """
        from wotlkbuddy.questing.fight_verdict import healing_potions,potions_wanted
        state=cap()
        if not potions_wanted(state,driver):
            return
        guid=state.player.guid
        if healing_potions(state)==0:
            log('Potions first: the way to the goal is held by two enemies at once, and he has no '
                'healing potion for that fight')
            self.replenish_potions(cap=cap,driver=driver,log=log,town=True,start=True,**where)
            if healing_potions(cap())==0:
                driver.potion_need[guid]=time.monotonic()
                log('Potions first: none bought (money, stock or the road there); trying again in 15 minutes')
                return
        driver.potion_need.pop(guid,None)

    def replenish_armor(self,**kwargs):
        """Buy cloth upgrades a vendor in reach sells. An optional errand never ends the run."""
        from wotlkbuddy.questing.gear_procurement import replenish_gear
        log=kwargs.get('log') or (lambda message: None)
        try:
            spent=replenish_gear(**kwargs)
        except (ValueError,OSError,sqlite3.Error) as exc:
            log(f'Armor vendor check skipped: {exc}')
            return
        if spent:
            self.report['armor_purchase_copper']=self.report.get('armor_purchase_copper',0)+spent

    def discover_item_quests(self, *, cap, driver, profile, log):
        from wotlkbuddy.questing.item_quests import accept_item_quests
        accepted=accept_item_quests(capture=cap,driver=driver,profile=profile,log=log)
        if accepted:
            self.report['item_accepted_quests']=tuple(dict.fromkeys(
                (*self.report.get('item_accepted_quests',()),*accepted)))

    @staticmethod
    def bind_bag_pressure_service(*, driver, cap, ensure_space, log):
        """Wire post-encounter vendoring for no-free-slot loot deferrals.

        A loot pass that deferred because the bags were full triggers a
        vendoring trip at the next safe post-combat boundary instead of waiting
        for the next phase edge. A visit that freed nothing earns a 10-minute
        cooldown so an all-protected bag cannot pull a vendor walk every kill.
        """
        def service_bag_pressure(state):
            if getattr(driver,'vendor_trip_active',False) is True:
                return state
            if time.monotonic() < getattr(driver, 'bag_pressure_until', 0.):
                return state
            driver.loot_no_space = 0
            before_frame = cap()
            before = (before_frame.resources.free_bag_slots
                      if before_frame.resources else 0)
            try:
                ensure_space(force_sale=True)
            except (EncounterRouteUnavailable, BagSpaceBlocked) as exc:
                log(f'Bag-pressure vendoring unavailable: {exc}')
            after = cap()
            after_slots = (after.resources.free_bag_slots
                           if after.resources else before)
            if after_slots <= before:
                driver.bag_pressure_until = time.monotonic() + 600.
                log('Bag-pressure vendoring freed no space; retrying in 10 minutes')
            return after
        driver.service_bag_pressure = service_bag_pressure

    def prepare_services(self, args, *, quest_profile, profiles_root, pid, cap,
                         driver, nav, db, location, hud, set_native_status, log):
        """Handle bag pressure and repairs before quest or trainer travel."""
        if args.only in ('all', 'vendor', 'objectives', 'collect', 'objects', 'turnin', 'quests', 'train'):
            self.ensure_reward_space(
                quest_profile=quest_profile, profiles_root=profiles_root,
                pid=pid, cap=cap, driver=driver, nav=nav, db=db,
                location=location, hud=hud, set_native_status=set_native_status,
                log=log, force_sale=args.only=='vendor')
            if args.only=='vendor':
                self.report['vendor']={'status':'bag space verified',
                                       'free_slots':cap().resources.free_bag_slots}
        self.discover_item_quests(cap=cap,driver=driver,profile=quest_profile,log=log)
        self.potions_for_a_fight(cap=cap,driver=driver,nav=nav,db=db,pid=pid,log=log,profile=quest_profile)
        from wotlkbuddy.questing.repair import maintain_equipment
        def repair():
            driver.repair_in_town=None      # not again on the way to the smith
            try:
                result=maintain_equipment(
                    profile=quest_profile, profiles_root=profiles_root, location=location,
                    cap=cap, driver=driver, pid=pid, nav=nav, db=db, hud=hud,
                    set_native_status=set_native_status, log=log,
                    memory=getattr(args,'_repair_route_memory',None))
            finally:
                driver.repair_in_town=repair    # questing.hearth_travel, when a ride ends in a town
            if result is not None:
                self.report['equipment_repair']=result
            return result
        result=repair()
        repaired=bool(result and result.get('status')!='deferred')
        # Broken gear loses fights, so a repair never waits for the quest in hand.
        from wotlkbuddy.questing.goal_commitment import errand_waits
        if errand_waits(args,cap(),'Potion restock',log) and not repaired:
            return
        # The run-start visit trains first and restocks after; a potion walk
        # here is where the first attempt met a fight and never trained.
        if getattr(args,'_town_start',False) is not True:
            self.replenish_potions(cap=cap,driver=driver,nav=nav,db=db,pid=pid,log=log,
                                  town=repaired,
                                  profile=quest_profile)
            self.replenish_armor(cap=cap,driver=driver,nav=nav,db=db,pid=pid,log=log,profile=quest_profile)


def bind_encounter_loot(*, cap, location, driver, nav, pid, log):
    """Attach verified corpse looting and post-loot bag upgrades to this driver."""
    from wotlkbuddy.live.world_position import observe_target_position
    from wotlkbuddy.game.win32 import ProcessMemory
    from wotlkbuddy.live.world_mouse import WorldObjectMouse
    driver.corpse_mouse=lambda:WorldObjectMouse(pid=pid)
    from wotlkbuddy.live.world_position import verified_nearby_creature_details, verified_nearby_creatures
    driver.loot_threats=lambda state,center,radius: verified_nearby_creatures(
        state,pid=pid,center=center,radius=radius)
    driver.creatures_near=lambda state,center,radius: verified_nearby_creature_details(
        state,pid=pid,center=center,radius=radius)

    def corpse_position(state, corpse_guid):
        with ProcessMemory(pid, writable=False) as memory:
            return observe_target_position(
                memory, player_guid=state.player.guid, target_guid=corpse_guid)

    from wotlkbuddy.questing.gear_review import review_change

    def drain_and_equip(state):
        before = state
        if getattr(getattr(driver,'hunt_terrain',None),'entrance',None) is not None and getattr(driver,'active_quest_entries',()) == (driver.hunt_terrain.entrance.entry,):
            return loot_nearby(state)
        state = loot_encounter(initial=state, sample=location, driver=driver, nav=nav,
                               corpse_position=corpse_position, log=log)
        if not state.player.in_combat and state.bag_candidates:
            equip_bag_upgrades(capture=cap, driver=driver, log=log)
            state = cap()
        state = review_change(before, state, capture=cap, driver=driver, log=log)[0]
        pick = vars(driver).get('pick_herbs')   # professions.gather, once a cycle
        return pick(state) if pick else state

    def loot_nearby(state):
        before = state
        state = loot_encounter(initial=state, sample=location, driver=driver, nav=nav,
                              corpse_position=corpse_position, log=log, nearby_only=True)
        return review_change(before, state, capture=cap, driver=driver, log=log)[0]

    driver.loot_nearby_corpses = loot_nearby
    driver.drain_encounter_loot = drain_and_equip
    from wotlkbuddy.questing.safe_rest import withdraw_to_rest
    driver.rest_threats = lambda state, center, radius: verified_nearby_creature_details(
        state, pid=pid, center=center, radius=radius)
    driver.rest_location = location
    driver.withdraw_before_rest = lambda state: withdraw_to_rest(
        state, location=location, driver=driver, nav=nav, log=log)
