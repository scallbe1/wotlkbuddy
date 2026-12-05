"""Adaptive post-combat mana reserve from verified encounter outcomes."""
from dataclasses import dataclass


@dataclass
class EncounterReserve:
    pressure: int = 0
    easy_streak: int = 0
    completed: int = 0

    @property
    def mana_goal(self):
        return (.60,.80,.90,.95)[self.pressure]

    def record(self,count):
        if count<1:
            return
        self.completed+=1
        if count>=2:
            self.pressure=max(self.pressure,min(3,count))
            self.easy_streak=0
        elif self.pressure:
            self.easy_streak+=1
            if self.easy_streak>=2:
                self.pressure-=1
                self.easy_streak=0


def reserve_for(driver):
    value=getattr(driver,'encounter_reserve',None)
    if not isinstance(value,EncounterReserve):
        value=EncounterReserve()
        driver.encounter_reserve=value
    return value


def new_kill_guids(before,after):
    old=set(getattr(before,'recent_kills',()) or ())
    return {guid for event in getattr(after,'recent_kills',()) or ()
            for _,guid,_ in (event,) if guid and event not in old}


def record_completed(driver,before,after,attackers=(),log=lambda _:None):
    if (after.player.in_combat or after.player.dead or
            getattr(after,'truncated',False) or before.player.guid!=after.player.guid):
        return
    observed=set(attackers)|new_kill_guids(before,after)
    if not observed:
        return
    reserve=reserve_for(driver)
    old=reserve.mana_goal
    reserve.record(len(observed))
    if reserve.mana_goal!=old or len(observed)>=2:
        log(f'Encounter readiness: {len(observed)} verified enemies; '
            f'post-combat mana target {reserve.mana_goal:.0%}')
