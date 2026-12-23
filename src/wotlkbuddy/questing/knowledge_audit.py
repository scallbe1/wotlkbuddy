"""Startup knowledge audit: expected versus proven, with zero walks.

the operator's debrief ask (run 20261129-172314): before questing begins, state
whether the character holds the Mage and First Aid abilities it should at
this level, and whether every combat button is on the verified hotbar.
Deliberate limits: this audit never walks to a trainer and never casts.
It reports what live verified telemetry (the hotbar) and the durable
trainer/First-Aid audits already prove, and says UNCONFIRMED out loud for
anything they do not prove — an unproven ability is never assumed held
and never called missing from memory either.
"""
from wotlkbuddy.combat.mage_hotbar import bar_text, eligible_mage_actions
from wotlkbuddy.questing import first_aid, training_goals


def _hotbar_line(state) -> str:
    names = {name for row in (state.visible_hotbar or ())
             if len(row) == 4 and (name := row[3])}
    if getattr(state,'blizzard_bar_slot',None):
        names.add('Blizzard')
    expected = eligible_mage_actions(state.player.level)
    missing = [spell for spell in expected if spell not in names]
    held = len(expected) - len(missing)
    return (f'Startup audit (level {state.player.level}): hotbar {held}/'
            f'{len(expected)} combat spells on the bar: {bar_text(state)}'
            + ('' if not missing else f'; MISSING: {", ".join(missing)}'))


def _wand_line(state) -> str:
    """Shoot is cast by name when no spell is ready; it only needs a wand worn."""
    wand = next((item for item in getattr(state, 'equipped_armor', ()) or ()
                 if item.inventory_slot == 18), None)
    if wand is None:
        return 'Startup audit: Shoot unavailable, no wand equipped; he swings his weapon instead'
    return f'Startup audit: Shoot ready with {wand.name or "the equipped wand"} (cast by name, needs no button)'


def _first_aid_line(state, memory_root) -> str:
    memory = first_aid.load_memory(state.player.guid, state.player.name,
                                   memory_root)
    if memory is None:
        detail = 'no audit recorded; trainer visit runs when due'
    elif memory.known and (state.player.level - memory.level
                           < first_aid.FIRST_AID_RECHECK_LEVELS):
        detail = f'held per completed audit at level {memory.level}'
    elif memory.known:
        detail = (f'audit at level {memory.level} aged out; recheck due '
                  'at next town service')
    else:
        detail = 'unconfirmed; trainer visit runs when due'
    return f'Startup audit: First Aid {detail}'


def _trainer_line(state, memory_root) -> str:
    goal = training_goals.load_goal(state.player.guid, state.player.name,
                                    memory_root)
    from wotlkbuddy.combat.mage_hotbar import outdated_damage_ranks
    gaps=outdated_damage_ranks(state)
    if gaps:
        detail='outdated bound damage ranks; verify learned spellbook and train: '+', '.join(
            f'{name} Rank {rank} (spell {sid})' for name,(rank,sid) in gaps.items())
    elif goal is None:
        detail = 'no trainer audit recorded; even-level sync will run'
    elif goal.clean_audit_holds(state.player.level):
        detail = f'no ranks outstanding per level {goal.level} audit'
    elif not goal.pending:
        detail = (f'clean per level {goal.level} audit, aged out at level '
                  f'{state.player.level}; trainer visit runs when due')
    else:
        detail = (f'{len(goal.pending)} rank(s) outstanding since level '
                  f'{goal.level} audit: '
                  + ', '.join(f'{name} {rank}' for name, rank, _ in goal.pending))
    return f'Startup audit: mage trainer ranks {detail}'


def startup_audit(state, *, log, memory_root=None) -> None:
    """Log the three startup facts; never raise into the session."""
    try:
        log(_hotbar_line(state))
        log(_wand_line(state))
        log(_first_aid_line(state, memory_root))
        log(_trainer_line(state, memory_root))
    except Exception as exc:  # noqa: BLE001 - an audit must never block a run
        log(f'Startup audit skipped: {type(exc).__name__}: {exc}')
