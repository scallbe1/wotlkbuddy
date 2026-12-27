"""Verified hunt telemetry, journal lookup and resource preparation."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from wotlkbuddy.live.codec import ClientTelemetry, QuestRecord
from wotlkbuddy.live.control import LiveControlError, SupplyInterrupted


class HuntSliceExpired(LiveControlError):
    """A bounded hunt yielded; carry live identity for safe session resumption."""

    def __init__(self, guid, quest_id, message):
        super().__init__(message)
        self.guid = guid
        self.quest_id = quest_id


class HandInHere(HuntSliceExpired):
    """The ride to an objective landed him next door to a hand-in; the next cycle makes it."""


@dataclass
class HuntTelemetry:
    capture: Callable[[], ClientTelemetry]
    driver: object
    guid: str
    quest_id: int
    started: float
    max_seconds: float
    now: Callable[[], float]
    sleep: Callable[[float], None]
    log: Callable[[str], None]
    tracker: object = None

    def guard(self, s: ClientTelemetry) -> None:
        if self.driver.emergency_stop_requested() or not self.driver.wow_is_foreground():
            raise LiveControlError('Escape pressed or WoW no longer has focus')
        if (s.truncated or s.player.guid != self.guid or s.player.dead or
                s.resources is None or s.combat_target is None or s.mage_buffs is None):
            raise LiveControlError('Character/telemetry changed or died during combat')
        if self.now() - self.started > self.max_seconds:
            raise HuntSliceExpired(self.guid, self.quest_id, 'Quest combat time budget exhausted')
        # Do not abandon an active fight at arbitrary HP. Rest gates new pulls.

    def fresh(self, before: ClientTelemetry, delay: float = 0.15) -> ClientTelemetry:
        self.guard(before)
        from wotlkbuddy.live.frame_stall import await_frame, tracker
        # Accept only a newer checksum-validated frame, including older addons.
        return await_frame(capture=self.capture, sequence=before.sequence,
                           guard=self.guard, tracker=self.tracker or tracker(),
                           message='Telemetry stream stalled after combat input',
                           sleep=self.sleep, first_wait=delay)

    def qlog(self, s: ClientTelemetry) -> QuestRecord:
        q = next((q for q in s.quests if q.quest_id == self.quest_id), None)
        if q is None:
            raise LiveControlError('Hunting quest disappeared from journal')
        return q

    def rest(self, s: ClientTelemetry, full=False) -> ClientTelemetry:
        if s.player.in_combat:
            return s
        # Conjure/use only verified supply IDs and exact observed bag slots.
        # Older addon versions fall back to natural regeneration below.
        from wotlkbuddy.questing.sustain import maintain_mage_supplies
        from wotlkbuddy.combat.encounter_reserve import reserve_for
        reserve=reserve_for(self.driver)
        # In the water he can neither eat nor drink: live 20261227-001248, half a
        # minute of waiting after every fight for the last tenth of his mana.
        full = full and getattr(s, 'swimming', None) is not True
        health_goal, mana_goal = (.98, .95) if full else (.70, .45)
        if reserve.pressure:
            mana_goal=max(mana_goal,reserve.mana_goal)
        # The pull he was sent back to rest for says how far. Live 20261223:
        # 'resting to 90%/80%' at 61% mana, and the ordinary 45% goal was met,
        # so he walked back unrested, twice, and gave the camp up.
        pull=getattr(self.driver,'pull_rest_goal',None)
        if isinstance(pull,tuple):
            self.driver.pull_rest_goal=None
            health_goal,mana_goal=max(health_goal,pull[0]),max(mana_goal,pull[1])
        s = maintain_mage_supplies(
            capture=self.capture, driver=self.driver, sleep=self.sleep, log=self.log,
            health_goal=health_goal, mana_goal=mana_goal)
        if s.resources is None:
            return s
        until = min(self.started + self.max_seconds, self.now() + 40)
        while not s.player.in_combat and self.now() < until and (
                s.player.health / s.player.max_health < health_goal or
                s.resources.mana / max(1, s.resources.max_mana) < mana_goal):
            self.log('Resting for natural health/mana regeneration')
            s = self.fresh(s, 3)
        if s.player.in_combat:
            return s
        if (s.player.health / s.player.max_health < .70 or
                s.resources.mana / max(1, s.resources.max_mana) < (reserve.mana_goal if reserve.pressure else .45)):
            raise SupplyInterrupted('Health/mana did not recover within 40 seconds')
        return s

    def buffs(self, s: ClientTelemetry) -> ClientTelemetry:
        from wotlkbuddy.questing.recovery_rest import maintain_travel_buffs
        return maintain_travel_buffs(state=s, capture=self.capture, driver=self.driver,
                                     log=self.log, sleep=self.sleep)
