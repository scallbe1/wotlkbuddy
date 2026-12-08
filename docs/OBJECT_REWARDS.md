# Experimental gameobject rewards

Object receivers are ordinary turn-ins: no switch is needed. Set
WOTLKBUDDY_OBJECT_REWARDS=0 to fall back to deferring them. They run only for
exact realm-confirmed gameobject relations with a source XYZ. The executor uses the established object navigation and hover
verification, not NPC targeting. Only an explicitly identified progress or
reward panel and server completion history authorize/confirm submission.
Nameless panels, ambiguous objects, missing telemetry and unconfirmed
rewards stop without another click. This initial implementation requires
journal completion and does not yet support unidentified reward panels or
objects with no source coordinates.
