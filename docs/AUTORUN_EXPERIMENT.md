# Autorun readiness

The normal WoW binding for Toggle Autorun is Num Lock. That key is a toggle, not a held movement key. The Windows Num Lock indicator does not establish WoW's movement state. The current runtime releases W at every interruption; blindly toggling Num Lock would remove that guarantee.

The new `AutorunLease` is an experimental backend contract. A future client adapter must independently verify the binding, active state, and idempotent cancellation, including lost focus and failed start acknowledgement. It must never stop user-owned autorun. Test those conditions on the actual client before enabling autorun for route execution. No live Num Lock events are sent by this PR.
