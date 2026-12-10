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


def selected_action(snapshot: ClientTelemetry, *, opening: bool = False, quest_entry: int | None = None, log=None) -> Ability | None:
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
    from wotlkbuddy.questing.encounter import neutral_quest_target
    authorized_neutral=quest_entry is not None and neutral_quest_target(snapshot,(quest_entry,))
    ctx = CombatContext(
        class_token=cls,
        health_fraction=snapshot.player.health/max(1,snapshot.player.max_health),
        mana=snapshot.resources.mana,
        mana_fraction=snapshot.resources.mana/max(1,snapshot.resources.max_mana),
        target_health_fraction=target.health/max(1,target.max_health),
        target_is_hostile=target.attackable and
            target.reaction is not None and (1 <= target.reaction <= 3 or authorized_neutral),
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
        finish=finishing_action(observed,ctx,target.health,blast_limit=limit)
        if finish is not None:
            if finish.name=='Fire Blast' and log is not None:
                log(f'Fire Blast execution: target HP {target.health}, damage threshold {limit}; {note}')
            return finish
        window=fire_blast_window(snapshot) if blast is not None else None
        if (window is not None and blast.mana_cost<=ctx.mana and not ctx.is_casting
                and ctx.player_alive and ctx.target_alive and ctx.target_is_hostile):
            if log is not None:
                log(f'Fire Blast instant: {window}; target HP {target.health}')
            return blast
        # A percentage alone cannot tell whether the instant will kill.
        # Preserve the fallback instant when other spells are unavailable.
        if limit is not None:
            rotation=Rotation(rotation.class_token,tuple(r for r in rotation.rules
                if not (r.spell_name=='Fire Blast' and r.max_target_health_fraction<1)))
    chosen=choose_ability(rotation,observed,ctx)
    if cls=='MAGE' and not opening and chosen and chosen.name=='Fire Blast' and log is not None:
        log(f'Fire Blast fallback: target HP {target.health}, damage threshold {limit}; {note or "no calibrated threshold"}')
    return chosen


# WotLK 3.3.5a base damage ranges, excluding spell power, crit and resists.
FIRE_BLAST_BASE={2136:(24,32),2137:(57,67),2138:(77,91)}


def typical_hit(low,high):
    return (low+high)//2


# The execute threshold is a typical hit, not the lowest roll. Waiting for the
# lowest roll cast another 2.5-3.5s spell at a mob on 58-67 HP; a low Fire
# Blast roll that leaves a few HP costs one more instant, not a full cast.
def fire_blast_limit(snapshot,spell_id):
    """Execute threshold from real hits at this level/rank/power, else the rank's typical hit."""
    row=next((r for r in getattr(snapshot,'fire_blast_samples',())
              if r[0]==spell_id and r[1]==snapshot.player.level),None)
    base=FIRE_BLAST_BASE.get(spell_id)
    if row:
        _,level,bonus,count,low,high=row
        observed=typical_hit(low,high)
        # A couple of hits can be an unlucky pair; trust the rank's own range
        # until there are three.
        limit=observed if count>=3 or base is None else min(typical_hit(*base),observed)
        return limit,f'rank ID {spell_id}, level {level}, fire spell power {bonus}, {count} observed noncritical hits ({low}-{high} HP)'
    if base is None:
        return None,'unknown rank; no observed sample'
    return typical_hit(*base),'typical rank damage; no matching observed sample'


def fire_blast_window(snapshot):
    """Why an instant Fire Blast beats starting a cast right now, or None.

    While Frost Nova holds the target, the instant lands before the root
    breaks. At critical health, every instant shortens the fight.
    """
    if 'Frost Nova' in getattr(snapshot,'target_auras',()):
        return 'target rooted by Frost Nova'
    from wotlkbuddy.combat import survival
    if survival.critical(snapshot):
        return 'critical health; instant damage first'
    return None


def finishing_action(abilities,ctx,health,*,blast_limit=None):
    if (not ctx.player_alive or ctx.is_casting or not ctx.target_alive
            or not ctx.target_is_hostile or health<=0):
        return None
    ready={a.name:a for a in sorted(abilities,key=lambda a:a.spell_id)
           if a.available and a.in_range is True and a.mana_cost<=ctx.mana}
    blast=ready.get('Fire Blast')
    default=FIRE_BLAST_BASE.get(blast.spell_id) if blast else None
    if blast and health<=(blast_limit if blast_limit is not None
                          else typical_hit(*default) if default else 0):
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

