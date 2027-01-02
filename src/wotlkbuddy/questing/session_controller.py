"""Application controller for bounded continuous quest progression."""
from __future__ import annotations

import argparse
import json
import time
from itertools import count
from wotlkbuddy.live.console_log import log_console
from dataclasses import dataclass, field
from typing import Callable

from wotlkbuddy.live.control import LiveControlError, WindowsKeyboard
from wotlkbuddy.live import self_update
from wotlkbuddy.live.capture import capture_monitor, TransientFrameUnavailable
from wotlkbuddy.live.world_position import WorldPositionError
from wotlkbuddy.live.xp_log import XP
from wotlkbuddy.questing.session_supervisor import (
    SessionIdentityChanged, SupervisedInterruption, observe_owner, recovery_action,
    RecoveryAction, supervise_interruption, explicit_stop, finish_active_combat,
    SessionFocusLost)
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable, recoverable_hunt_failure
from wotlkbuddy.questing.aggro_recovery import NpcInteractionInterrupted
from wotlkbuddy.questing.session_activity import Activity, ActivityGate
from wotlkbuddy.questing.bag_pressure import BagSpaceBlocked
from wotlkbuddy.questing.hunt_telemetry import HuntSliceExpired
from wotlkbuddy.questing.death_hazards import DeathHazards


# Consecutive identical local-route refusals before the session stops re-queueing
# the same walk: the geometry behind the verdict has not changed between cycles,
# so neither has the verdict. Two levels, so one transient refusal stays cheap.
LOCAL_RETRY_GIVEUP=3
QUICK_CYCLE_SECONDS=15.


@dataclass
class QuestSession:
    args: argparse.Namespace
    progress: Callable
    recover: Callable
    start: float
    steps: list[dict] = field(default_factory=list)
    quest_ids: list[int] = field(default_factory=list)
    accepted_ids: list[int] = field(default_factory=list)
    reason: str = 'cycle_limit'
    train_level: int = -1
    recoveries: int = 0
    aggro_recoveries: int = 0
    activity: ActivityGate = field(default_factory=ActivityGate)
    hunt_memory: dict = field(default_factory=dict)
    hearth_memory: dict = field(default_factory=dict)
    local_offer_memory: dict = field(default_factory=dict)
    recovery_offer_memory: dict = field(default_factory=dict)
    training_route_memory: dict = field(default_factory=dict)
    repair_route_memory: dict = field(default_factory=dict)
    quest_deferrals: dict = field(default_factory=dict)
    delivery_deferrals: dict = field(default_factory=dict)
    delivery_resume: dict = field(default_factory=dict)
    goal_memory: dict = field(default_factory=dict)
    escort_memory: dict = field(default_factory=dict)
    summon_memory: dict = field(default_factory=dict)
    death_hazards: DeathHazards = field(default_factory=DeathHazards)
    identity: dict = field(default_factory=dict)
    newer_version: self_update.Watch = field(default_factory=self_update.Watch)
    quick_cycles: int = 0
    cycle_mark: tuple | None = None

    def time_expired(self) -> bool:
        return time.monotonic() - self.start >= self.args.auto_minutes * 60

    def phase(self, mode: str) -> dict:
        from wotlkbuddy.questing import threat_scan
        threat_scan.FIGHT_GRAY = getattr(self.args, 'fight_gray', False) is True
        self.args._death_hazards = self.death_hazards
        self.args._session_identity = self.identity
        self.args._hunt_memory = self.hunt_memory
        self.args._hearth_memory = self.hearth_memory
        # The recovery-offer memo (per-giver walk cooldowns) must survive
        # across phases; a child-namespace dict would reset every cycle and
        # re-walk a giver that just declined.
        self.args._recovery_offer_memory = self.recovery_offer_memory
        for counts in ('_errand_tries', '_scout_tries', '_told_ready'):
            self.args.__dict__.setdefault(counts, {})
        child = argparse.Namespace(**vars(self.args))
        child.only = mode
        child._continuous_training_check = mode == 'objectives'
        child._last_training_level = self.train_level
        child._hunt_memory = self.hunt_memory
        child._hearth_memory = self.hearth_memory
        child._local_offer_memory = self.local_offer_memory
        child._training_route_memory = self.training_route_memory
        child._repair_route_memory = self.repair_route_memory
        child._quest_deferrals = self.quest_deferrals
        child._delivery_deferrals = self.delivery_deferrals
        child._delivery_resume = self.delivery_resume
        child._goal_memory = self.goal_memory
        # Attempt counts and a running escort must survive the per-phase copy.
        child._escort_memory = self.escort_memory
        child._summon_memory = self.summon_memory
        child._goal_memory = self.goal_memory
        owner = {'objectives': Activity.OBJECTIVES, 'quests': Activity.OFFERS,
                 'train': Activity.TRAINING}[mode]
        try:
            with self.activity.claim(owner):
                return self.progress(child, _skip_countdown=True, _emit_report=False)
        finally:
            from wotlkbuddy.questing.session_checkpoint import checkpoint_completed_phase
            checkpoint_completed_phase(child,lambda:capture_monitor(self.args.monitor),log_console)

    def retry_blocked_route(self, exc, cycle: int) -> None:
        log_console(f'Route temporarily unavailable: {exc}; refreshing after patrol wait')
        keyboard = WindowsKeyboard()
        initial = capture_monitor(self.args.monitor)
        if initial.truncated or not initial.player.guid:
            raise LiveControlError('Player telemetry lost during route retry') from exc
        for _ in range(10):
            if keyboard.emergency_stop_requested() or not keyboard.wow_is_foreground():
                raise LiveControlError('Escape pressed or WoW lost focus during route retry') from exc
            if self.time_expired():
                break
            state = capture_monitor(self.args.monitor)
            if state.truncated or state.player.guid != initial.player.guid:
                raise LiveControlError('Player identity changed during route retry') from exc
            if state.player.dead or state.player.in_combat:
                break
            time.sleep(1.)
        self.steps.append({'cycle': cycle, 'action': 'retry_blocked_route', 'reason': str(exc)})

    def recover_phase(self, exc: LiveControlError, cycle: int) -> None:
        with self.activity.claim(Activity.RECOVERY):
            recovery = self.recover_with_redeath(exc,cycle)
        if recovery.get('status') == 'ghost_wait':
            action = 'ghost_wait'
        elif recovery.get('status') == 'combat_cleared':
            self.aggro_recoveries += 1
            action = 'aggro_recovery'
        else:
            self.recoveries += 1
            self.aggro_recoveries = 0
            action = 'death_recovery'
        self.steps.append({'cycle': cycle, 'action': action, 'recovery': recovery})

    def recover_with_redeath(self, exc, cycle):
        """A second verified death is a new recovery, not a fatal nested exception."""
        owner=self.identity.get('guid')
        for _ in range(3):
            before=capture_monitor(self.args.monitor)
            if self.time_expired() and not (self.identity and getattr(before.player,'in_combat',False) and not before.player.dead):
                return {'status':'ghost_wait','character_guid':owner}
            if owner and before.player.guid!=owner and not before.truncated:
                raise SessionIdentityChanged('Continuous session character GUID changed during recovery')
            if before.truncated or not before.player.guid:
                raise exc
            owner=before.player.guid
            try:
                return self.recover(self.args,original_error=exc)
            except LiveControlError as error:
                if 'no safe reclaim site found' in str(error) or 'Reclaim window changed' in str(error) or 'Final reclaim check failed' in str(error):
                    keyboard=WindowsKeyboard()
                    state=capture_monitor(self.args.monitor)
                    if (not keyboard.emergency_stop_requested() and keyboard.wow_is_foreground() and
                            not state.truncated and state.player.guid==owner and state.player.dead and
                            state.death_state and state.death_state.ghost):
                        log_console('No safe resurrection yet; remaining ghost and retrying next cycle')
                        return {'status':'ghost_wait','character_guid':owner}
                    raise
                if not any(marker in str(error) for marker in (
                        'character died again','Post-resurrection recovery did not restore',
                        'Defense lost player identity')):
                    raise
                keyboard=WindowsKeyboard()
                if keyboard.emergency_stop_requested() or not keyboard.wow_is_foreground():
                    raise
                state=capture_monitor(self.args.monitor)
                if state.truncated or not state.player.dead or state.player.guid!=owner:
                    raise
                self.recoveries+=1
                self.steps.append({'cycle':cycle,'action':'redeath','reason':str(error)})
                log_console('Verified repeat death; restarting corpse recovery with fresh live coordinates')
                exc=error
        return {'status':'ghost_wait','character_guid':owner}

    def guarded_phase(self, mode: str, cycle: int) -> dict | None:
        if self.identity:
            return self.supervised_phase(mode,cycle)
        try:
            return self.phase(mode)
        except BagSpaceBlocked as exc:
            log_console(f'Inventory priority blocked: {exc}; no further questing until bags are cleared')
            return {'bag_space_recovery': {'status': 'blocked', 'reason': str(exc)}}
        except NpcInteractionInterrupted as exc:
            if self.identity:
                return self.interrupted(exc,cycle)
            self.steps.append({'cycle':cycle,'action':'interaction_combat_cleared','reason':str(exc)})
        except EncounterRouteUnavailable as exc:
            if self.identity:
                return self.interrupted(exc,cycle)
            with self.activity.claim(Activity.ROUTE_WAIT):
                self.retry_blocked_route(exc, cycle)
        except HuntSliceExpired as exc:
            if self.identity:
                return self.interrupted(exc,cycle)
            if mode != 'objectives':
                raise
            keyboard = WindowsKeyboard()
            state = capture_monitor(self.args.monitor)
            if (keyboard.emergency_stop_requested() or not keyboard.wow_is_foreground()
                    or state.truncated or not exc.guid or state.player.guid != exc.guid):
                raise LiveControlError('Unsafe live state at hunt slice boundary') from exc
            if state.player.dead or state.player.in_combat:
                self.recover_phase(exc, cycle)
                return None
            log_console(f'Quest {exc.quest_id}: hunt time slice ended; refreshing journal and resuming next cycle')
            return {'hunt_slice_yield': {'quest_id': exc.quest_id, 'reason': str(exc)}}
        except (LiveControlError,TransientFrameUnavailable,WorldPositionError) as exc:
            if isinstance(exc,SessionIdentityChanged):
                raise
            if self.identity:
                return self.interrupted(exc,cycle)
            # A route the navmesh cannot finish is a blocked route, not a
            # death: wait out patrols instead of burning the recovery budget.
            if recoverable_hunt_failure(exc):
                self.retry_blocked_route(exc, cycle)
            else:
                self.recover_phase(exc, cycle)
        return None

    def interrupted(self,exc,cycle):
        log_console(f'Session supervising interruption: {exc}')
        return supervise_interruption(self,exc,cycle,
            capture=lambda:capture_monitor(self.args.monitor),
            keyboard=WindowsKeyboard(),sleep=time.sleep)

    def supervised_phase(self,mode,cycle):
        keyboard=WindowsKeyboard()
        state=self.wait_for_character(keyboard)
        if state is None:
            return None
        action=recovery_action(state)
        if action is not RecoveryAction.RETRY:
            return self.interrupted(SupervisedInterruption(action.value),cycle)
        try:
            return self.phase(mode)
        except BagSpaceBlocked as exc:
            self.interrupted(exc,cycle)
            return {'bag_space_recovery':{'status':'blocked','reason':str(exc)}}
        except (SessionIdentityChanged,SessionFocusLost):
            raise
        except (LiveControlError,TransientFrameUnavailable,WorldPositionError) as exc:
            result=self.interrupted(exc,cycle)
            from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable,recoverable_hunt_failure
            if mode=='objectives' and (isinstance(exc,EncounterRouteUnavailable) or recoverable_hunt_failure(exc)):
                # A quest problem, not a lost window: work on it again at once.
                return {'active_objective':{'status':'local_retry','reason':str(exc)}}
            return result

    def wait_for_character(self,keyboard):
        """His state, once there is one; None when the run's time is up.

        Live 20261224-214306: out of the game for 55 minutes, he spent 29 of
        the run's 80 cycles on it, and the log said only 'wait'.
        """
        started=told=time.monotonic()
        while True:
            state=observe_owner(identity=self.identity,capture=lambda:capture_monitor(self.args.monitor),
                                keyboard=keyboard,expired=self.time_expired,sleep=time.sleep,stop_on_focus_loss=True)
            now=time.monotonic()
            if state is not None or self.time_expired():
                if told>started:
                    log_console(f'Back in the game after {(now-started)/60:.0f} min; carrying on')
                return state
            if told==started or now-told>=300:
                told=now
                log_console(f'No character on the screen for {now-started:.0f}s: WoW is disconnected, logged out or '
                            'covered. Log him back in and the run carries on by itself')

    def continue_after_idle(self,cycle):
        if not self.identity or self.time_expired():
            return False
        reason=self.reason
        if reason=='no_supported_objectives_or_reachable_quest_offers' and self.quick_cycles:
            from wotlkbuddy.questing import pace
            pace.nothing_came_of_it(self.quest_deferrals,log_console)
        self.interrupted(SupervisedInterruption(reason),cycle)
        self.reason='cycle_limit'
        return True

    def train(self, cycle: int, level: int, *, resumed: bool = False) -> None:
        self.train_level = level
        message = ('checking trainer after resumed follow-up' if resumed
                   else 'checking verified Mage trainer')
        log_console(f'Level {level}: {message}')
        try:
            training = self.guarded_phase('train',cycle) if self.identity else self.phase('train')
            if training is None:
                return
            self.steps.append({'cycle': cycle, 'action': 'train',
                               'trained_spells': training.get('trained_spells', ())})
        except LiveControlError as exc:
            if self.identity and (explicit_stop(exc) or WindowsKeyboard().emergency_stop_requested()):
                raise
            log_console(f'Mage training unavailable this cycle: {exc}')

    def record_local_offers(self,report,cycle):
        ids=sorted({qid for ids in report.get('local_accepted_quests',{}).values()
                    for qid in ids if isinstance(qid,int) and qid>0 and qid not in self.accepted_ids})
        if ids:
            self.accepted_ids.extend(ids)
            self.steps.append({'cycle':cycle,'action':'local_pickup','quest_ids':ids})

    def record_item_offers(self,report,cycle):
        ids=[qid for qid in report.get('item_accepted_quests',())
             if isinstance(qid,int) and qid>0 and qid not in self.accepted_ids]
        if ids:
            self.accepted_ids.extend(ids)
            self.steps.append({'cycle':cycle,'action':'item_pickup','quest_ids':ids})

    def handle_objectives(self, report: dict, cycle: int) -> bool:
        """Return whether quest offers should be checked in this cycle."""
        self.aggro_recoveries = 0
        accepted_before = len(self.accepted_ids)
        self.record_local_offers(report,cycle)
        self.record_item_offers(report,cycle)
        newly_accepted = len(self.accepted_ids) > accepted_before
        checked = report.get('training_checked_level')
        if isinstance(checked, int):
            self.train_level = checked
            self.steps.append({'cycle': cycle, 'action': 'training_check', 'level': checked,
                               'trained_spells': report.get('trained_spells', ())})
        completion = report.get('quest_turnin', {})
        chained = tuple(report.get('chained_quests', ())) + tuple(completion.get('followup_quest_ids', ()))
        if chained:
            new_ids = [qid for qid in chained if qid not in self.accepted_ids]
            self.accepted_ids.extend(new_ids)
            self.steps.append({'cycle': cycle, 'action': 'chained_pickup', 'quest_ids': new_ids})
        level = report.get('character_level_after', 0)
        if report.get('resumed_open_offer') and chained and not completion:
            if level >= 4 and level % 2 == 0 and level != self.train_level:
                self.train(cycle, level, resumed=True)
            return False
        if completion.get('status') in ('turned_in', 'already_turned_in'):
            quest_id = completion.get('quest_id')
            if not isinstance(quest_id, int) or quest_id <= 0:
                if self.identity:
                    self.steps.append({'cycle':cycle,'action':'reconcile_turnin','reason':'missing verified quest ID'})
                    return False
                raise LiveControlError('Turn-in result missing verified quest ID')
            if quest_id in self.quest_ids:
                if self.identity:
                    self.steps.append({'cycle':cycle,'action':'reconcile_turnin','quest_id':quest_id})
                    return False
                raise LiveControlError('Continuous loop repeated the same quest turn-in')
            self.quest_ids.append(quest_id)
            self.steps.append({'cycle': cycle, 'action': 'turnin', 'quest_id': quest_id})
            if report.get('levels_gained_this_run', 0) and level != self.train_level:
                self.train(cycle, level)
            return False
        if report.get('hunt_slice_yield'):
            self.steps.append({'cycle': cycle, 'action': 'hunt_slice_yield',
                               **report['hunt_slice_yield']})
            return False
        if report.get('objective_stage_complete'):
            self.steps.append({'cycle':cycle,'action':'objective_stage_complete',
                               **report['objective_stage_complete']})
            return False
        if report.get('deferred_turnin'):
            self.steps.append({'cycle':cycle,'action':'deferred_turnin',
                               **report['deferred_turnin']})
            return False
        if report.get('elevator_ride'):
            self.steps.append({'cycle':cycle,'action':'elevator_ride',**report['elevator_ride']})
            return False
        if report.get('quest_vendor_purchase'):
            self.steps.append({'cycle':cycle,'action':'quest_vendor_purchase',
                               **report['quest_vendor_purchase']})
            return False
        if report.get('bag_space_recovery'):
            self.record_bag_recovery(report, cycle)
            return False
        milestone=report.get('level_milestone')
        if milestone:
            self.steps.append({'cycle':cycle,'action':'level_milestone',**milestone})
            # On verified XP progress, refresh training/readiness next cycle.
            # If deferred, seek another available quest rather than skipping the gate.
            return milestone.get('status')!='progress'
        objective = report.get('active_objective', {})
        status = objective.get('status')
        if status=='local_retry':
            self.steps.append({'cycle':cycle,'action':'local_objective_retry',**objective})
            reason=str(objective.get('reason') or '')
            previous=getattr(self,'retry_reason','')
            streak=getattr(self,'retry_streak',0)+1 if reason and reason==previous else 1
            self.retry_reason, self.retry_streak = reason, streak
            # Waiting on a patrol is not a geometry refusal: the window
            # changes every time, and quest strikes set the quest aside after
            # five failed tries. Three of these walked him away from Ivar the
            # Foul 27 yards off for a pickup 227 yards away.
            if streak>=LOCAL_RETRY_GIVEUP and 'pull window changed' not in reason:
                # The same refusal means the same geometry: live
                # Arlan 20261216-234838 retried one Undercity leg 154 times over
                # 80 cycles ('Route requires unverified vertical transport at
                # leg 64') while productive work sat unranked. Fall through and
                # let other work be chosen; the route is replanned later rather
                # than re-verified twice a second.
                self.steps.append({'cycle':cycle,'action':'local_retry_giving_up',
                                   'reason':reason[:140],'streak':streak})
                self.retry_reason, self.retry_streak = '', 0
                self.reason='local_route_geometry_blocked'
                return True
            return False  # rank fresh objectives; do not launch an offer journey
        if status not in ('no_supported_objective', None):
            self.reason = ('unresolved_active_objectives'
                           if status == 'unresolved_active_objectives'
                           else 'unsupported_objective:' + str(status))
            self.steps.append({
                'cycle': cycle, 'action': 'defer_objective' if self.identity else 'stop', 'status': status,
                'unresolved_profile_objectives': objective.get('unresolved_profile_objectives', [])})
            if self.identity:
                self.reason='cycle_limit'
                return True
            return False
        if newly_accepted:
            log_console('New quest accepted; refreshing journal before checking further offers')
            return False
        return True

    def record_bag_recovery(self, report, cycle):
        result = report['bag_space_recovery']
        self.steps.append({'cycle': cycle, 'action': 'bag_space_recovery', **result})
        if result['status'] != 'recovered':
            self.reason = 'bag_space_blocked'

    def handle_offers(self, offers: dict, cycle: int) -> None:
        if offers.get('bag_space_recovery'):
            self.record_bag_recovery(offers, cycle)
            return
        if offers.get('crossing'):
            self.steps.append({'cycle': cycle, 'action': 'crossing', **offers['crossing']})
            return
        self.record_item_offers(offers,cycle)
        if isinstance(offers.get('training_checked_level'), int):
            self.train_level = offers['training_checked_level']
        newly_accepted = sorted({
            qid for ids in offers.get('accepted_quests', {}).values()
            for qid in ids if isinstance(qid, int) and qid > 0
        })
        if not newly_accepted:
            if offers.get('item_accepted_quests'):
                return
            milestone=offers.get('level_milestone')
            if milestone:
                self.steps.append({'cycle':cycle,'action':'level_milestone',**milestone})
                if milestone.get('status')=='progress':
                    return
                self.reason='level_milestone_deferred'
                return
            self.reason = 'no_supported_objectives_or_reachable_quest_offers'
            return
        if any(qid in self.accepted_ids for qid in newly_accepted):
            if not self.identity:
                raise LiveControlError('Quest pickup repeated an already accepted quest')
            newly_accepted=[qid for qid in newly_accepted if qid not in self.accepted_ids]
        self.accepted_ids.extend(newly_accepted)
        self.steps.append({'cycle': cycle, 'action': 'pickup', 'quest_ids': newly_accepted})

    def run(self) -> dict:
        try:
            report=self._run_cycles()
            if self.identity:
                finish_active_combat(self,capture=lambda:capture_monitor(self.args.monitor),
                                     keyboard=WindowsKeyboard(),sleep=time.sleep)
                report['steps']=self.steps
                report['cycles']=len(self.steps)
            return report
        finally:
            self.activity.finish()

    TOWN_START_ATTEMPTS = 3

    def town_start(self) -> bool:
        """Train, sell and restock before questing. Return whether it finished.

        A fight on the way is not a reason to skip the trainer: the caller
        retries at the start of the next cycles until the visit completes.
        """
        self.town_start_attempts = getattr(self, 'town_start_attempts', 0) + 1
        log_console('Run start: a look at what he needs from a town before questing'
                    f' (attempt {self.town_start_attempts}/{self.TOWN_START_ATTEMPTS})')
        self.args._town_start = True
        try:
            report = self.phase('train')
        except (SessionIdentityChanged, SessionFocusLost):
            raise
        except (LiveControlError, TransientFrameUnavailable, WorldPositionError) as exc:
            if explicit_stop(exc) or (self.identity and WindowsKeyboard().emergency_stop_requested()):
                raise
            # The same route failure again will not change on a third try
            # (live 20261213-235319: the potion trip twice planned past the
            # Undercity elevator and was refused both times; ~45s gone before
            # questing). Quest now; town errands come back during the run.
            repeated = str(exc) == getattr(self, 'town_start_last_error', None)
            self.town_start_last_error = str(exc)
            if repeated:
                self.town_start_attempts = self.TOWN_START_ATTEMPTS
                log_console(f'Run-start town visit failed the same way twice ({exc}); questing now')
            else:
                log_console(f'Run-start town visit interrupted: {exc}; settling it, then retrying')
            if self.identity:
                # The same supervisor that settles a fight between cycles:
                # defend, or recover the corpse, before the next attempt.
                self.interrupted(exc, 0)
            return False
        finally:
            self.args._town_start = False
        self.steps.append({'cycle': 0, 'action': 'town_start',
                           'trained_spells': report.get('trained_spells', ()),
                           'potion_purchase_copper': report.get('potion_purchase_copper', 0)})
        return True

    def town_start_pending(self) -> bool:
        return (getattr(self.args, 'town_start', False) is True
                and not getattr(self, 'town_start_done', False)
                and getattr(self, 'town_start_attempts', 0) < self.TOWN_START_ATTEMPTS)

    def pause_after_empty_cycles(self):
        """Several cycles that ended at once: give what blocks him time to change.

        Live 20261225 two runs burned 65 and 72 cycles in eight minutes on full
        bags and ended hours early; the Hearthstone that would have solved the
        second one was ready 19 minutes later.
        """
        now, done = time.monotonic(), (len(self.quest_ids), len(self.accepted_ids))
        before, self.cycle_mark = self.cycle_mark, (now, done)
        if before is None or now-before[0] >= QUICK_CYCLE_SECONDS or done != before[1]:
            self.quick_cycles = 0
            self.hearth_memory.pop('stuck_cycles', None)
            return
        self.quick_cycles += 1
        self.hearth_memory['stuck_cycles'] = self.quick_cycles   # hearth_travel leaves by the stone
        if self.quick_cycles < 3 or self.quick_cycles >= self.args.max_cycles:
            return
        pause = min(60, 10*(self.quick_cycles-2))
        log_console(f'{self.quick_cycles} cycles in a row ended at once; looking again in {pause}s')
        keyboard = WindowsKeyboard()
        for _ in range(pause):
            time.sleep(1.)
            try:
                state = capture_monitor(self.args.monitor)
            except (LiveControlError, TransientFrameUnavailable):
                break   # the next cycle knows how to handle that
            if (self.time_expired() or keyboard.emergency_stop_requested() or not keyboard.wow_is_foreground()
                    or state.truncated or state.player.dead or state.player.in_combat):
                break
        self.cycle_mark = (time.monotonic(), done)

    def newer_version_out(self) -> bool:
        from wotlkbuddy.questing.escort import under_way
        if under_way(self.escort_memory):
            return False        # he would walk on alone while the bot starts again
        newer = self.newer_version.due(lambda: capture_monitor(self.args.monitor))
        if newer:
            log_console('A newer version is out; restarting with it')
        return newer

    def revive_addon(self) -> None:
        from wotlkbuddy.live import self_update
        from wotlkbuddy.live.frame_stall import revive_addon
        revive_addon(capture=lambda: capture_monitor(self.args.monitor), log=log_console,
                     reload=lambda: self_update.reload_interface(sleep=time.sleep),
                     front=lambda: WindowsKeyboard().wow_is_foreground())

    def begin(self) -> None:
        """Who and where he is in one line, and up from the dead before anything else."""
        state = self.wait_for_character(WindowsKeyboard())
        if state is None:
            return
        so_far = (f', {state.player_xp:,} of {state.player_xp_max:,} XP'
                  if state.player_xp is not None and state.player_xp_max else '')
        log_console(f'{state.player.name}, level {state.player.level}{so_far}')
        if state.player.dead:
            self.interrupted(SupervisedInterruption(recovery_action(state).value), 0)

    def _run_cycles(self) -> dict:
        while self.town_start_pending() and not self.time_expired():
            self.town_start_done = self.town_start()
        for cycle in count(1):
            if self.time_expired():
                self.reason = 'time_limit'
                break
            if self.newer_version_out():
                self.reason = 'newer_version'
                break
            self.revive_addon()
            XP.report(log_console)
            self.pause_after_empty_cycles()
            if self.quick_cycles >= self.args.max_cycles:
                break       # so many in a row that got nothing done; one that does starts the count again
            log_console(f'Continuous quest cycle {cycle}: refreshing journal and objectives')
            report = self.guarded_phase('objectives', cycle)
            if report is None:
                # The hunt declined this cycle (blocked route, deferred
                # objective).  Staying idle while the journal could still
                # gain an unaccepted profile quest is how a stalled camp
                # transit starves the rest of the zone; give catch-up the
                # cycle instead.  The 120s deferral keeps the blocked
                # objective from hogging every later cycle.
                offers = self.guarded_phase('quests', cycle)
                if offers is not None:
                    self.handle_offers(offers, cycle)
                # An interrupted objective phase never proved the journal
                # exhausted. An empty catch-up sweep is not a terminal result.
                if self.reason == 'no_supported_objectives_or_reachable_quest_offers':
                    log_console('No new quest offers after interrupted objective; refreshing active journal next cycle')
                    self.reason = 'cycle_limit'
                if self.reason != 'cycle_limit' and not self.continue_after_idle(cycle):
                    break
                continue
            if self.handle_objectives(report, cycle):
                offers = self.guarded_phase('quests', cycle)
                if offers is not None:
                    self.handle_offers(offers, cycle)
            if self.reason != 'cycle_limit' and not self.continue_after_idle(cycle):
                break
        return {
            'status': self.reason, 'cycles': len(self.steps),
            'quest_ids_turned_in': self.quest_ids,
            'quest_ids_accepted': self.accepted_ids,
            'steps': self.steps,
        }


def run_continuous(args: argparse.Namespace, *, progress: Callable, recover: Callable) -> dict:
    """Run existing guarded one-shot stages with explicit per-session state."""
    if not args.enable_input or not 2 <= args.countdown <= 20:
        raise ValueError('Continuous questing needs armed input and 2..20s countdown')
    if not 1 <= args.max_cycles <= 250 or not args.auto_minutes >= 5:
        raise ValueError('Invalid continuous progression budgets')
    from pathlib import Path
    from wotlkbuddy import __version__
    from wotlkbuddy.live.console_log import start_run_log
    log_path = start_run_log(Path.cwd() / 'logs', version=__version__)
    if log_path is not None:
        log_console(f'Run log file: {log_path}')
    self_update.ready_wow(log_console, countdown=args.countdown)
    from wotlkbuddy.live.capture import screen_digest
    from wotlkbuddy.live.frame_stall import tracker
    tracker().attach_screen_probe(lambda: screen_digest(getattr(args, 'monitor', 0)))
    session = QuestSession(args, progress, recover, time.monotonic())
    from wotlkbuddy.live import screen_lock
    screen_lock.report(log_console)
    from wotlkbuddy.live.stay_awake import screen_kept_on
    with screen_kept_on(log_console), screen_lock.saver_off(log_console):
        XP.start()
        try:
            session.begin()
            result = {'continuous': session.run()}
        except ValueError as exc:           # before the run that is a wrong setting; from here on a fault
            raise self_update.BotFault(str(exc)) from exc
        finally:
            XP.report(log_console, final=True)
    if session.reason == 'newer_version':
        raise SystemExit(self_update.RESTART)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return result
