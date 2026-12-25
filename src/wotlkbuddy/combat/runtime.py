"""Live verified class-aware spell control, inspired by CopilotBuddy's
separation of quest bot, combat routine and character management.

No CopilotBuddy source or binaries are copied here. A routine selects one
observed action at a time; the input driver performs only exact keypresses.
"""
from __future__ import annotations


from wotlkbuddy.combat.rotation import (
    Ability, CombatContext, DEFAULT_ROTATIONS, Rotation, choose_ability)
from wotlkbuddy.combat.profiles import class_profile
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError


def selected_action(snapshot: ClientTelemetry, *, opening: bool = False, quest_entry: int | None = None, log=None, incoming: int = 0, defending: bool = False) -> Ability | None:
    """Select a ready, ranged, class-appropriate spell from live action slots."""
    if (snapshot.truncated or snapshot.player.dead or
            snapshot.resources is None or snapshot.combat_target is None):
        return None
    cls = snapshot.resources.class_token.upper()
    rotation = DEFAULT_ROTATIONS.get(cls)
    target = snapshot.combat_target
    if rotation is None or target.max_health <= 0:
        return None
    observed = tuple(Ability(
        spell_id=spell.spell_id, name=spell.name, key=spell.key,
        cooldown_ms=spell.cooldown_ms, usable=spell.usable,
        in_range=spell.in_range)
        for spell in snapshot.action_spells)
    if cls=='MAGE':
        observed=without_resisted_bolt(observed,getattr(target,'entry_id',None))
    from wotlkbuddy.questing.encounter import neutral_quest_target
    authorized_neutral=quest_entry is not None and neutral_quest_target(snapshot,(quest_entry,))
    ctx = CombatContext(
        class_token=cls,
        health_fraction=snapshot.player.health/max(1,snapshot.player.max_health),
        mana=snapshot.resources.mana,
        mana_fraction=snapshot.resources.mana/max(1,snapshot.resources.max_mana),
        target_health_fraction=target.health/max(1,target.max_health),
        # A yellow creature that is hitting him is a fight, not a bystander:
        # live 20261213-231930 two revealed Rift Spawns (faction 'Creature',
        # neutral) beat Tras to death while every spell stood ready unused.
        target_is_hostile=target.attackable and
            target.reaction is not None and (1 <= target.reaction <= 3 or authorized_neutral
                                             or (target.reaction == 4 and target.attacks_player is True)
                                             # Staying alive comes first: in a defensive fight
                                             # the attacker was already verified, whatever its colour.
                                             or (defending and target.reaction <= 4)),
        target_alive=not target.dead and target.health>0,
        player_alive=not snapshot.player.dead,
        is_casting=(snapshot.current_cast_remaining_ms is not None and
                    snapshot.current_cast_remaining_ms > 0),
        buffs=frozenset(snapshot.player_auras),
        target_debuffs=frozenset(snapshot.target_auras))
    if opening:
        rotation=class_profile(cls).opening
    if cls=='MAGE' and not opening:
        blast=next((a for a in sorted(observed,key=lambda a:a.spell_id,reverse=True)
                    if a.name=='Fire Blast' and a.available and a.in_range is True),None)
        limit,note=fire_blast_limit(snapshot,blast.spell_id) if blast else (None,'')
        weave=fire_blast_now(blast,ctx,target.health,snapshot,incoming=incoming,sure=limit)
        if weave is not None:
            if log is not None:
                log(weave)
            return blast
        finish=finishing_action(observed,ctx,target.health,blast_limit=limit)
        if finish is not None:
            if finish.name=='Fire Blast' and log is not None:
                log(f'Fire Blast execution: target HP {target.health}, damage threshold {limit}; {note}')
            return finish
        # Nearly dead but not a sure Fire Blast kill: the faster Frostbolt,
        # not a 3.5s Fireball, and never a Fire Blast that leaves it alive.
        # The same when it kills together with a ready Fire Blast, and before
        # an enemy that runs for help is hurt enough to run: chilled it is slow.
        frost=next((a for a in sorted(observed,key=lambda a:a.spell_id,reverse=True)
                    if a.name=='Frostbolt' and a.available and a.in_range is True
                    and a.mana_cost<=ctx.mana),None)
        if (frost is not None and not ctx.is_casting and ctx.player_alive
                and ctx.target_alive and ctx.target_is_hostile):
            why=quick_frostbolt(frost,observed,ctx,target,limit)
            if why:
                if log is not None:
                    log(why)
                return frost
        # A percentage alone cannot tell whether the instant will kill.
        # Preserve the fallback instant when other spells are unavailable.
        if limit is not None:
            rotation=Rotation(rotation.class_token,tuple(r for r in rotation.rules
                if not (r.spell_name=='Fire Blast' and r.max_target_health_fraction<1)))
    if cls=='MAGE':
        rotation=harder_bolt_first(rotation,observed,getattr(snapshot.player,'level',None))
    chosen=choose_ability(rotation,observed,ctx)
    if cls=='MAGE' and not opening and chosen and chosen.name=='Fire Blast' and log is not None:
        log(f'Fire Blast fallback: target HP {target.health}, damage threshold {limit}; {note or "no calibrated threshold"}')
    return chosen


def harder_bolt_first(rotation,observed,level):
    """Put Frostbolt ahead of Fireball when his ranks make it the harder hitter.

    The profile lists Fireball first (the operator's level 19 demo 20261221-125252);
    at level 20 Frostbolt rank 4 out-damages Fireball rank 4 per second of
    casting, and so on as the ranks leapfrog (combat/bolt_choice.py). The
    level 16 demo 20261219-222115 chained Frostbolt for the same reason.
    """
    from dataclasses import replace
    from wotlkbuddy.combat.bolt_choice import harder_bolt
    if not isinstance(level,int) or harder_bolt([a.spell_id for a in observed],level)!='Frostbolt':
        return rotation
    fire=min((r.priority for r in rotation.rules if r.spell_name=='Fireball'),default=None)
    if fire is None:
        return rotation
    rules=tuple(replace(r,priority=fire-.5,required_target_debuff_absent='')
                if r.spell_name=='Frostbolt' and r.max_target_health_fraction>=1 else r
                for r in rotation.rules)
    return Rotation(rotation.class_token,rules)


def without_resisted_bolt(observed,entry):
    """Leave out the bolt this creature wards or resists more (realm data).

    Out of the ready spells, not only the rotation: the finishing Frostbolt
    must not go into a frost ward either.
    """
    from wotlkbuddy.combat.resistances import resisted_bolt
    ready=[a.name for a in observed if a.available and a.in_range is True]
    skip=resisted_bolt(entry,ready) if entry else None
    return observed if skip is None else tuple(a for a in observed if a.name!=skip)


# Below this share of its health, one more spell ends the fight.
NEARLY_DEAD=.25


# WotLK 3.3.5a base damage ranges, excluding spell power, crit and resists.
FIRE_BLAST_BASE={2136:(24,32),2137:(57,67),2138:(77,91)}
# Fire Blast's spell power coefficient: 1.5s base cast over 3.5.
FIRE_BLAST_COEFFICIENT=1.5/3.5


# Fire Blast is cast only when it kills; anything else gets a Frostbolt.
# So the threshold is the lowest hit it can roll: the rank's minimum plus
# the fire spell power the client reports. Observed hits can only lower it
# (a resist or an unknown penalty), never raise it past that floor.
def fire_blast_limit(snapshot,spell_id):
    """Health at or below which this Fire Blast is sure to kill, or None."""
    row=next((r for r in getattr(snapshot,'fire_blast_samples',())
              if r[0]==spell_id and r[1]==snapshot.player.level),None)
    base=FIRE_BLAST_BASE.get(spell_id)
    if row:
        _,level,bonus,count,low,high=row
        note=(f'rank ID {spell_id}, level {level}, fire spell power {bonus}, '
              f'{count} observed noncritical hits ({low}-{high} HP)')
        if base is None:
            # Unknown rank: only enough real hits make the lowest one a floor.
            return (low if count>=3 else None),note
        return min(base[0]+int(FIRE_BLAST_COEFFICIENT*max(0,bonus)),low),note
    if base is None:
        return None,'unknown rank; no observed sample'
    return base[0],'rank minimum damage; no matching observed sample'


# Fire Blast is the finisher (the operator: "if Frostbolt hits properly I can
# just chain-cast Fire Blast instantly"). Weaving it in at 125-168 HP left
# targets alive (live 20261213-001917), so it is cast only to kill: on a
# likely kill, or straight after a Frostbolt/Fireball that is still in the
# air when that bolt's least damage plus Fire Blast's least damage kills.
SPELL_MIN_DAMAGE={116:18,205:31,837:51,7322:74,8406:101,8407:130,8408:165,
                  133:14,143:31,145:53,3140:84,8400:139,8401:199,8402:255}


def fire_blast_likely(snapshot,spell_id):
    """Health a normal Fire Blast hit usually removes: the highest observed hit."""
    row=next((r for r in getattr(snapshot,'fire_blast_samples',())
              if r[0]==spell_id and r[1]==snapshot.player.level),None)
    if row and row[3]>=3:
        return row[5]
    base=FIRE_BLAST_BASE.get(spell_id)
    bonus=row[2] if row else 0
    return base[1]+int(FIRE_BLAST_COEFFICIENT*max(0,bonus)) if base else None


def fire_blast_now(blast,ctx,health,snapshot,*,incoming=0,sure=None):
    """Why to cast Fire Blast right now (it kills), or None."""
    if (blast is None or blast.mana_cost>ctx.mana or ctx.is_casting or not ctx.player_alive
            or not ctx.target_alive or not ctx.target_is_hostile or health<=0):
        return None
    if incoming>0 and sure is not None and health-incoming<=sure:
        return (f'Fire Blast chained behind the bolt in flight: target HP {health}, '
                f'the bolt does at least {incoming} and Fire Blast at least {sure}')
    likely=fire_blast_likely(snapshot,blast.spell_id)
    if likely is not None and health<=likely:
        return f'Fire Blast to finish: target HP {health}, a normal hit does up to {likely}'
    return None


def quick_frostbolt(frost,observed,ctx,target,blast_limit):
    """Why the quick, slowing Frostbolt comes before the 3.5 second Fireball now, or ''."""
    from wotlkbuddy.combat.blink import FROZEN, SLOWED
    from wotlkbuddy.combat.bolt_choice import ranks
    from wotlkbuddy.navigation.assist import runs_at
    if ctx.target_health_fraction<=NEARLY_DEAD:
        return (f'Finishing Frostbolt: target HP {target.health} is above the sure '
                f'Fire Blast kill ({blast_limit})')
    least=SPELL_MIN_DAMAGE.get(frost.spell_id,0)
    if blast_limit is not None and target.health<=least+blast_limit:
        return f'Quick Frostbolt: with Fire Blast behind it it kills (target HP {target.health})'
    share=runs_at(getattr(target,'entry_id',None))
    if not share or (SLOWED|FROZEN)&ctx.target_debuffs:
        return ''
    fire=max((a.spell_id for a in observed if a.name=='Fireball' and a.spell_id in ranks()),
             key=lambda i:ranks()[i][1],default=None)
    if fire is not None and target.health-ranks()[fire][2]<=share*target.max_health:
        return (f'Frostbolt to slow it: at {share:.0%} health it runs for help '
                f'(target HP {target.health}/{target.max_health})')
    return ''


def finishing_action(abilities,ctx,health,*,blast_limit=None):
    if (not ctx.player_alive or ctx.is_casting or not ctx.target_alive
            or not ctx.target_is_hostile or health<=0):
        return None
    ready={a.name:a for a in sorted(abilities,key=lambda a:a.spell_id)
           if a.available and a.in_range is True and a.mana_cost<=ctx.mana}
    blast=ready.get('Fire Blast')
    default=FIRE_BLAST_BASE.get(blast.spell_id) if blast else None
    if blast and health<=(blast_limit if blast_limit is not None
                          else default[0] if default else 0):
        return blast
    # When Blast is unavailable, use the quick Frostbolt for a tiny
    # remaining health pool rather than starting a long Fireball.
    frost=ready.get('Frostbolt')
    if frost and health<={116:18,205:31,837:51}.get(frost.spell_id,0):
        return frost
    return None


def require_verified_combat_key(snapshot: ClientTelemetry) -> None:
    """Never silently revert to a typed /cast spell during quest combat."""
    if snapshot.truncated or snapshot.resources is None or snapshot.player.dead:
        raise LiveControlError('Character telemetry unavailable for combat hotbar preflight')
    cls = snapshot.resources.class_token.upper()
    rotation = DEFAULT_ROTATIONS.get(cls)
    if rotation is None:
        raise LiveControlError(f'No combat rotation registered for class {cls}')
    names = {r.spell_name for r in rotation.rules}
    if any(a.name in names for a in snapshot.action_spells):
        return
    existing = [a for a in snapshot.observed_bar_spells if a.name in names]
    if existing:
        locations = ', '.join(f'{a.name} (slot {a.slot})' for a in existing)
        raise LiveControlError(
            f'Class attack already on action bar: {locations}; none has '
            'a verified direct 1-0 binding. Correct the WoW key binding; '
            'no duplicate spell will be placed.')
    if cls == 'MAGE' and snapshot.fireball_key is not None and snapshot.fireball_key in '1234567890':
        return  # Legacy verified action binding is still a real digit key.
    raise LiveControlError(
        f'No verified {cls} damage spell on a 1-0 action button. '
        'Auto hotbar setup could not find a valid free slot or learned '
        'spellbook entry; free an action-button slot and verify its 1-0 '
        'key binding, then retry. Chat casting is disabled.')

