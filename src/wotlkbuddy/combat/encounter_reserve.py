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


# WotLK 3.3.5a base mana costs of the mage damage spells by spell ID.
SPELL_MANA={116:25,205:35,837:50,7322:65,8406:80,8407:95,8408:115,10179:130,
            133:30,143:45,145:65,3140:95,8400:115,8401:140,8402:170,
            2136:40,2137:75,2138:115,8412:140,8413:165,
            122:55,865:85,6131:115}
NEXT_FIGHT_CASTS=3        # casts a normal fight takes after the opener
NEXT_FIGHT_MARGIN=1.25


def next_fight_mana(state,reserve):
    """Mana the next ordinary fight needs, from the spells on the bar; or None.

    Three of the dearest damage casts, one Fire Blast and one Frost Nova, a
    quarter on top, and more after recent multi-enemy fights (the reserve).
    The operator: drink only when mana is below what the next pull needs.
    """
    costs={}
    for spell in getattr(state,'action_spells',()) or ():
        cost=SPELL_MANA.get(spell.spell_id)
        if cost:
            costs[spell.name]=max(cost,costs.get(spell.name,0))
    cast=max(costs.get('Frostbolt',0),costs.get('Fireball',0))
    if not cast:
        return None
    need=NEXT_FIGHT_CASTS*cast+costs.get('Fire Blast',0)+costs.get('Frost Nova',0)
    return int(need*NEXT_FIGHT_MARGIN*(1+reserve.pressure))
