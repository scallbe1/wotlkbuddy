"""Quest objective tracking and inventory/journal evidence for a hunt."""
from __future__ import annotations

from dataclasses import dataclass, field

from wotlkbuddy.live.control import LiveControlError


def seed_objective_names(driver, spec, observed, allowed_sources, *, collect_items, log):
    """Names are selection hints only; the exact live GUID remains mandatory."""
    import re
    awareness=getattr(driver,'awareness',None)
    if not isinstance(getattr(awareness,'names',None),dict):
        return
    for source in getattr(spec,'sources',()):
        if source.kind=='mob' and source.entry in allowed_sources and source.name:
            awareness.names.setdefault(source.entry,source.name)
    if collect_items or len(allowed_sources)!=1:
        return
    # Kill objective text is already reconciled with the XML entry/order.
    # Never infer a creature name from a collection-item objective.
    match=re.fullmatch(r"([A-Za-z][A-Za-z0-9 '\-]{0,78}) slain:\s*\d+\s*/\s*\d+",observed.description)
    if match:
        entry=allowed_sources[0]
        name=match.group(1)
        if awareness.names.get(entry)!=name:
            awareness.names[entry]=name
            log(f'Objective targeting: {name} (entry {entry}) from verified live journal')


# (quest, item) pairs the journal has shown complete, for the whole process.
# Live 20261212-042019: A Recipe For Death's finished Grizzled Bear Hearts
# (bears 85y away) kept ranking it as nearby work over Ivar the Foul, whose
# house Tras had just cleared, and he walked off toward the spiders 650y out.
COMPLETED_COLLECT_ITEMS=set()


@dataclass
class HuntObjectiveState:
    active_tracked_item: int = 0
    collected_results: dict[int, tuple[int, int]] = field(default_factory=dict)
    known_item_names: dict[int, str] = field(default_factory=dict)
    logged_live_kill_totals: set[int] = field(default_factory=set)
    no_credit: int = 0
    last_description: str = ''

    def current(self, profile, s, quest_id, *, collect_items):
        from wotlkbuddy.questing.combat import next_collect_objective, next_kill_objective
        if not collect_items:
            return next_kill_objective(profile, s, quest_id)
        from wotlkbuddy.questing.quest_vendor import bought
        found = next_collect_objective(profile, s, quest_id, item_names=self.known_item_names)
        return None if found is not None and bought(found[0]) else found     # the rest is bought: this hunt is over

    def finalize(self, s, *, collect_items):
        """Verify final item inventory before reporting completion."""
        if collect_items and self.active_tracked_item:
            result = self.collected_results.get(self.active_tracked_item)
            if (result is None or
                    s.tracked_item_id != self.active_tracked_item or
                    s.tracked_item_count is None or
                    s.tracked_item_count < result[1]):
                raise LiveControlError(
                    'Journal completed quest but final tracked '
                    'quest-item inventory count cannot be confirmed')
            self.collected_results[self.active_tracked_item] = (
                s.tracked_item_count, result[1])
        return tuple((item_id, counts[0], counts[1])
                     for item_id, counts in self.collected_results.items())

    def prepare(self, s, current_objective, *, collect_items, profile, quest_id,
                driver, fresh, log):
        """Authorize sources and bind collection IDs to observed journal entries."""
        from wotlkbuddy.questing.combat import next_collect_objective, objective_progress
        spec, observed = current_objective
        allowed_sources = (
            tuple(dict.fromkeys(
                source.entry for source in getattr(spec, 'sources', ())
                if source.kind == 'mob' and 0 < source.entry < 2**24)))
        if not collect_items and not (allowed_sources and getattr(spec, 'realm_journal_name', '')):
            allowed_sources = (spec.entry,)     # several creatures count for one row only where the realm says so
        from_catalog = False
        if collect_items and not allowed_sources:
            # Same pinned catalog as the collect planner: candidate creature
            # sources, still verified live by entry/GUID and journal credit.
            from wotlkbuddy.questing.quest_loot import creature_sources_for_item
            allowed_sources = creature_sources_for_item(spec.entry)
            from_catalog = bool(allowed_sources)
            if from_catalog:
                log(f'CollectItem {spec.entry} has no Mob IDs in local Horde '
                    f'XML; using verified loot catalog sources {allowed_sources}')
        if collect_items and allowed_sources:
            from wotlkbuddy.questing.lost_fights import worth_hunting
            allowed_sources = worth_hunting(s.player, allowed_sources, log)
        from wotlkbuddy.questing.death_summons import summoners_of, with_summoners
        summoned = [e for e in allowed_sources if summoners_of(e)]
        allowed_sources = with_summoners(allowed_sources)
        if summoned:
            from wotlkbuddy.combat.mob_roles import realm_names
            name = lambda entries: ' and '.join(dict.fromkeys(realm_names().get(e, str(e)) for e in entries))
            log(f'{name(summoned)} only comes when another dies; killing '
                f'{name(e for e in allowed_sources if e not in summoned)} until then')
        driver.active_quest_entries = allowed_sources
        if not allowed_sources:
            raise LiveControlError(
                f'CollectItem {spec.entry} has no Mob source IDs in local '
                'profile XML; no creature is authorized for item farming')
        if collect_items and self.active_tracked_item != spec.entry:
            driver.chat(f'/wbttrack {spec.entry}')
            observed_tracker = fresh(s)
            if (observed_tracker.tracked_item_id != spec.entry or
                    observed_tracker.tracked_item_count is None):
                raise LiveControlError(
                    f'Cannot verify inventory count for item {spec.entry}; '
                    'reinstall updated WotLKBuddyTelemetry addon and /reload')
            for _ in range(5):
                if observed_tracker.tracked_item_name:
                    break
                observed_tracker = fresh(observed_tracker)
            if not observed_tracker.tracked_item_name:
                raise LiveControlError(
                    f'Item {spec.entry} name not cached by 3.3.5a client; '
                    'cannot bind item ID to quest journal safely')
            self.known_item_names[spec.entry] = observed_tracker.tracked_item_name
            self.active_tracked_item = spec.entry
            s = observed_tracker
            # A previously collected item can be complete before this run;
            # the next profile item then becomes the legitimate objective.
            verified_objective = next_collect_objective(
                profile, s, quest_id, item_names=self.known_item_names)
            if verified_objective is None:
                return None
            verified_spec, verified_journal = verified_objective
            if verified_spec.entry != spec.entry:
                COMPLETED_COLLECT_ITEMS.add((quest_id, spec.entry))
                log(f'Item {spec.entry} already completed; '
                    'switching to next source item')
                return None
            observed = verified_journal
            log(f'Collecting item {spec.entry} '
                f'({s.tracked_item_name}) from '
                f'{"loot catalog" if from_catalog else "profile"} Mob IDs '
                f'{allowed_sources}; inventory={s.tracked_item_count}, '
                f'journal={observed.description}')
        if collect_items and (
                s.tracked_item_id != spec.entry or
                s.tracked_item_count is None):
            raise LiveControlError(
                'Tracked item identity missing or changed during collection')
        if collect_items:
            parsed = objective_progress(observed.description)
            if parsed is None or s.tracked_item_count < parsed[0]:
                raise LiveControlError(
                    'Inventory count conflicts with live CollectItem journal')
            self.collected_results[spec.entry] = (s.tracked_item_count, spec.count)
        self.last_description = observed.description
        if not collect_items:
            # Server quest variants can demand a different number of kills
            # than the imported Honorbuddy XML. XML supplies the creature
            # entry and search hotspots; the live journal supplies the
            # required total and the done flag. Never stop at XML KillCount.
            live_credit = objective_progress(observed.description)
            if (live_credit is None or live_credit[1] <= 0 or
                    not 0 <= live_credit[0] < live_credit[1]):
                raise LiveControlError(
                    'Active kill objective has no valid unfinished live '
                    f'journal count: {observed.description!r}')
            said = observed.description.rpartition(':')[0].strip().removesuffix(' slain')
            if spec.entry not in self.logged_live_kill_totals:
                self.logged_live_kill_totals.add(spec.entry)
                if spec.count != live_credit[1]:
                    log(f'KillMob entry {spec.entry}: live journal requires '
                        f'{live_credit[1]} kills, while XML requests '
                        f'{spec.count}; honoring live quest journal')
                else:
                    log(f'KillMob entry {spec.entry} ({said}): live journal progress '
                        f'{live_credit[0]}/{live_credit[1]}')
        seed_objective_names(driver,spec,observed,allowed_sources,collect_items=collect_items,log=log)
        return s, spec, observed, allowed_sources

    def after_loot(self, s, *, qlog, collect_items, spec, observed, before_text, log):
        """Verify credit and apply the existing no-progress budget."""
        from wotlkbuddy.questing.combat import objective_progress
        latest = qlog(s)
        if collect_items:
            if (s.tracked_item_id != spec.entry or
                    s.tracked_item_count is None):
                raise LiveControlError(
                    'Item tracker lost during corpse looting')
            updated = next(
                (obj for obj in latest.objectives
                 if obj.index == observed.index), None)
            count = (objective_progress(updated.description)
                     if updated is not None else None)
            if count is None or count[0] > s.tracked_item_count:
                raise LiveControlError(
                    'Collected inventory item count does not '
                    'confirm live quest journal progress')
            self.collected_results[spec.entry] = (
                s.tracked_item_count, spec.count)
            log(f'CollectItem {spec.entry} ({updated.description.rpartition(":")[0].strip()}) inventory='
                f'{s.tracked_item_count}, journal={count[0]}/{count[1]}')
        after_text = tuple(o.description for o in latest.objectives)
        if latest.complete or after_text != before_text:
            self.no_credit = 0
            log('Quest journal objective progress changed')
        else:
            self.no_credit += 1
            if collect_items:
                log('No item-collection credit from this corpse; '
                    'checking another authorized source (bounded kill limit)')
            elif self.no_credit >= 2:
                raise LiveControlError('Two verified kills without quest progress; stop')
