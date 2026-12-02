# Taxi execution boundary

The guarded controller consumes a previously verified flightmaster visit and
live map observation. It checks the source position, exact current and
destination names, reachable row and fare on a second fresh frame. It sends
one TakeTaxiNode call, verifies UnitOnTaxi, then observes without movement
until a fresh landing position matches the expected map and node vicinity.

Startup defers other character actions when a flight is already in progress.
This controller still needs flightmaster visit and strategic planning wiring
before normal quest progression can choose and book flights automatically.
Live addon validation is required before enabling that integration.
