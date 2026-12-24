"""One verified visible-button edit at a time; preserve non-spell actions."""
from time import sleep as real_sleep
from wotlkbuddy.live.chat_sync import chat_back_in_step
from wotlkbuddy.live.control import LiveControlError

from wotlkbuddy.combat.blizzard import BAR_SLOT
from wotlkbuddy.combat.mage_profile import MAGE

MAGE_ACTIONS = MAGE.managed_actions
MAGE_MIN_LEVEL = dict(MAGE.minimum_levels)
ESSENTIAL_REQUIRED_LEVELS = dict(MAGE.essential_levels)
FROST_REQUIRED_LEVELS = {name:level for name,level in MAGE.essential_levels if name.startswith('Frost')}


def eligible_mage_actions(level):
    """Preserve priority order, probing only level-eligible managed spells."""
    return tuple(name for name in MAGE_ACTIONS if level >= MAGE_MIN_LEVEL[name])


def cleanup_plan(rows,bound):
    """Keep one bound copy of each used spell; remove confirmed unused spells."""
    keep={}
    for button,kind,spell_id,name in sorted(rows,key=lambda x:(x[0] not in bound,-x[2],x[0])):
        if kind!='spell' or name not in MAGE_ACTIONS or name in keep:
            continue
        keep[name]=button
    return [(b,sid,name) for b,kind,sid,name in rows
            if (kind=='spell' and (name not in MAGE_ACTIONS or
                (keep.get(name)!=b and keep.get(name) in bound))) or
                (kind=='fooddrink' and sid>0)]


def verified_empty(state,button):
    """An absent tooltip row is not proof; an explicit raw empty row is."""
    if state.actionbar_page!=1:
        return False
    visible=[r for r in state.visible_hotbar if r[0]==button]
    if visible:
        return visible==[(button,'empty',0,'')]
    raw=[r for r in state.raw_action_slots if r.view=='base' and r.button==button and r.action_index==button]
    return len(raw)==1 and raw[0].kind=='empty' and raw[0].action_id==0


def bar_text(state):
    """The whole main bar in one line, as the operator sees it.

    Only the 1-0 keys come with the spell ids the bot edits by; Attack and the
    slot Blizzard sits in (11 or 12) are reported separately by the addon.
    """
    names={a.slot:a.name for a in getattr(state,'action_spells',()) or ()}
    names.update({b:n or k for b,k,_,n in state.visible_hotbar or ()})
    if getattr(state,'blizzard_bar_slot',None):
        names[state.blizzard_bar_slot]='Blizzard'
    return ', '.join(f'{slot} {names[slot]}' for slot in sorted(names))


def ask_spellbook(name,state,*,capture,driver,fresh,log,sleep):
    """The frame that answers for this spell, or None; a chat box left open is closed first."""
    def answered(s):
        return s.actionbar_page==1 and name in (getattr(s.spellbook_probe,'name',None),
                                                getattr(s.spellbook_diagnostic,'name',None))
    driver.chat('/wbtability '+name)
    observed=fresh(state,answered)
    if observed is None and chat_back_in_step(driver,capture,log,unanswered=True,sleep=sleep):
        driver.chat('/wbtability '+name)
        observed=fresh(state,answered)
    return observed


def reconcile_mage_hotbar(*,capture,driver,log=lambda _:None,sleep=real_sleep):
    first=capture()
    driver.missing_frost_spells=set()
    driver.missing_essential_spells=set()
    guid=first.player.guid
    def check(s):
        if (s.truncated or s.player.guid!=guid or
                driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            raise LiveControlError('Mage hotbar maintenance interrupted by identity, telemetry, Escape or focus')
        if s.player.dead or s.player.in_combat:
            raise LiveControlError('Mage hotbar maintenance interrupted by verified death' if s.player.dead else
                                   'Mage hotbar maintenance interrupted by combat')
    def full(s):
        return s.actionbar_page==1 and {r.button for r in s.raw_action_slots if r.view=='base'}==set(range(1,11))
    def fresh(before,pred,attempts=12):
        for _ in range(attempts):
            sleep(.18)
            s=capture()
            check(s)
            if s.sequence!=before.sequence and pred(s):
                return s
        return None
    check(first)
    if not first.resources or first.resources.class_token.upper()!='MAGE':
        return ()
    driver.chat('/wbtbar inspect')
    state=fresh(first,lambda s:s.actionbar_page==1 and bool(s.visible_hotbar))
    if state is None:
        log('Hotbar: no verified visible slots on page 1; no edits')
        return ()
    stable=fresh(state,lambda s:s.actionbar_page==1 and s.visible_hotbar==state.visible_hotbar)
    if stable is None:
        log('Hotbar observations unstable; no changes sent')
        return ()
    state=stable
    changed=[]
    log('Action bar: '+bar_text(state))
    def bound(s):
        return {r.button for r in s.raw_action_slots if r.view=='base' and r.digit_bound}
    for _ in range(10):
        removals=cleanup_plan(state.visible_hotbar,bound(state))
        if not removals:
            break
        b,sid,name=removals[0]
        driver.chat(f'/wbtbar clear {b} {sid}')
        after=fresh(state,lambda s:verified_empty(s,b))
        if after is not None:
            after=fresh(after,lambda s:verified_empty(s,b))
        if after is None:
            log(f'Could not verify removal of {name} from button {b}; no further edits')
            return tuple(changed)
        changed.append('removed '+name)
        log(f'Hotbar: removed {name} from button {b}; empty slot confirmed in two frames')
        state=after
    for name in eligible_mage_actions(state.player.level):
        if name=='Blizzard' and getattr(state,'blizzard_bar_slot',None):
            BAR_SLOT[guid]=state.blizzard_bar_slot
            continue
        existing=next((r for r in state.visible_hotbar if r[1]=='spell' and r[3]==name and r[0] in bound(state)),None)
        empty=next((r[0] for r in state.visible_hotbar if r[1]=='empty' and r[0] in bound(state)),None)
        if name=='Blizzard' and existing is None and empty is None:
            state=place_blizzard_aux(state,driver,fresh,log,changed)
            BAR_SLOT[guid]=getattr(state,'blizzard_bar_slot',None)
            continue
        if existing is None and (not full(state) or empty is None) and name not in ESSENTIAL_REQUIRED_LEVELS:
            continue
        observed=ask_spellbook(name,state,capture=capture,driver=driver,fresh=fresh,log=log,sleep=sleep)
        if observed is None:
            log(f'Spellbook response unavailable for {name}; preserving bar')
            break
        state=observed
        probe=state.spellbook_probe
        if not probe or probe.name!=name:
            diagnostic=state.spellbook_diagnostic
            if (name in ESSENTIAL_REQUIRED_LEVELS and state.player.level>=ESSENTIAL_REQUIRED_LEVELS[name]
                    and diagnostic and diagnostic.name==name and diagnostic.status=='NO_MATCH'):
                driver.missing_essential_spells.add(name)
                if name in FROST_REQUIRED_LEVELS:
                    driver.missing_frost_spells.add(name)
                log(f'Combat readiness: {name} missing from learned spellbook; trainer needed')
            elif name in ('Polymorph','Frostbolt','Frost Nova'):
                log(f'Hotbar: {name} not confirmed learned: {diagnostic}')
            continue
        if name=='Polymorph':
            driver.verified_polymorph_id=probe.spell_id
            learned=getattr(driver,'learned_control',None)
            if isinstance(learned,dict):
                learned['Polymorph']=probe.spell_id
        if existing is not None:
            if existing[2]==probe.spell_id or existing not in state.visible_hotbar:
                continue
            driver.chat(f'/wbtbar upgrade {existing[0]} {existing[2]} {probe.spell_id}')
            after=fresh(state,lambda s:s.actionbar_page==1 and (existing[0],'spell',probe.spell_id,name) in s.visible_hotbar)
            if after is None:
                log(f'Upgrade of {name} not confirmed; preserving remaining buttons')
                continue
            state=after
            changed.append('upgraded '+name)
            log(f'Hotbar: upgraded {name} to spell {probe.spell_id} on button {existing[0]}')
            continue
        if not full(state) or not any(r[:3]==(empty,'empty',0) for r in state.visible_hotbar):
            log(f'Hotbar: {name} learned but no verified empty bound button; preserving bar')
            continue
        driver.chat(f'/wbtbar put {empty} {probe.spell_id}')
        after=fresh(state,lambda s:full(s) and
            (empty,'spell',probe.spell_id,name) in s.visible_hotbar)
        if after is None:
            log(f'Placement of {name} not verified on visible button {empty}; no retry')
            if name=='Polymorph':
                log('Polymorph learned and verified; enabling exact-target control fallback for this phase')
            return tuple(changed)
        log(f'Hotbar: assigned {name} to button {empty}')
        changed.append('added '+name)
        state=after
    return tuple(changed)


AUX_BLIZZARD_SLOTS=(11,12)


def place_blizzard_aux(state,driver,fresh,log,changed):
    """Put Blizzard on main-bar slot 11 or 12 when the 1-0 keys are all taken.

    The operator 20261221: at level 20 Blizzard was learned but never reached the
    bar; the ten digit buttons held Fireball, Frostbolt, Fire Blast, Frost
    Nova, Polymorph, Frost Armor, Arcane Intellect, Icy Veins, Blink and
    Attack. Blizzard is cast with /cast and needs no key, only a slot the
    addon reads (blizzard_bar_slot), so an empty 11 or 12 is enough.
    """
    driver.chat('/wbtability Blizzard')
    observed=fresh(state,lambda s:s.spellbook_probe is not None and s.spellbook_probe.name=='Blizzard')
    if observed is None:
        log('Hotbar: Blizzard not confirmed in the spellbook; preserving bar')
        return state
    spell_id=observed.spellbook_probe.spell_id
    for slot in AUX_BLIZZARD_SLOTS:
        try:
            driver.chat(f'/wbtbar aux {slot} {spell_id}')
        except ValueError as exc:    # a refused command must not end the run
            log(f'Hotbar: Blizzard placement refused ({exc}); preserving bar')
            return observed
        after=fresh(observed,lambda s:s.blizzard_bar_slot is not None)
        if after is not None:
            log(f'Hotbar: 1-0 are all taken; put Blizzard on action slot {after.blizzard_bar_slot} '
                '(cast by name, no key needed)')
            changed.append('added Blizzard')
            return after
    log('Hotbar: Blizzard learned but slots 11 and 12 are not empty; preserving bar')
    return observed


# Standard 3.3.5a damage rank chains, ordered by rank, NOT numeric spell ID.
# Realm trainer rows can corroborate additional ranks at higher levels.
DAMAGE_RANKS={
    'Fire Blast':((6,2136),(14,2137),(22,2138),(30,8412),(38,8413),(46,10197),(54,10199)),
    'Frostbolt':((4,116),(8,205),(14,837),(20,7322),(26,8406),(32,8407),
                 (38,8408),(44,10179),(50,10180),(56,10181)),
    'Fireball':((1,133),(6,143),(12,145),(18,3140),(24,8400),(30,8401),
                (36,8402),(42,10148),(48,10149),(54,10150),(60,10151)),
}


def outdated_damage_ranks(state):
    """A bound older rank is evidence of a gap, not proof the next rank is unlearned."""
    if getattr(state,'truncated',False):
        return {}
    result={}
    for name,chain in DAMAGE_RANKS.items():
        ids=[sid for _,sid in chain]
        observed=[ids.index(a.spell_id) for a in getattr(state,'action_spells',())
                  if a.name==name and a.spell_id in ids]
        # Unknown/newer rank IDs must not be treated as missing from this partial chain.
        if any(a.name==name and a.spell_id not in ids for a in getattr(state,'action_spells',())):
            continue
        if not observed:
            continue
        next_rank=max(observed)+1
        if next_rank<len(chain) and chain[next_rank][0]<=state.player.level:
            result[name]=(next_rank+1,chain[next_rank][1])
    return result
