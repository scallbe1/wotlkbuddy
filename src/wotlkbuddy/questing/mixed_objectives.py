"""Conservative stage ordering for mixed profile objectives."""
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable


class UnsupportedMixedObjective(EncounterRouteUnavailable):
    """Defer the affected quest instead of terminating continuous progression."""


def collection_stage_allowed(definition,journal,other_specs,other_rows):
    if all(spec.kind=='KillMob' for spec in other_specs):
        return all(row.done and row.kind.lower() in ('monster','killmob','kill','')
                   for row in other_rows)
    # Only explicit, unambiguous collect-then-object sequences are supported.
    # Keep the normal item-name binding in the collection executor.
    seen_object=False
    for spec,row in zip(definition.objectives,journal.objectives):
        if spec.kind=='UseObject':
            seen_object=True
            if row.kind.lower() not in ('object','event'):
                return False
        elif spec.kind=='CollectItem':
            if seen_object or row.kind.lower()!='item':
                return False
        elif spec.kind=='KillMob':
            if not row.done or row.kind.lower() not in ('monster','killmob','kill',''):
                return False
        else:
            return False
    return seen_object
