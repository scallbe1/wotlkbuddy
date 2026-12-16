# Record manual play

Stop any active bot session. Install the updated telemetry addon, reload the WoW UI
and keep the telemetry block visible with `/wbt show`. From the checkout in PowerShell:

```powershell
py -3.12 -m wotlkbuddy record-demo
```

Switch to the game within five seconds. Play normally, starting before the first
pull and continuing through looting, recovery and quest interaction. To finish,
return to PowerShell and press Ctrl+C once. Leave the console open while it packages
the recording. The default is 60 minutes. Options include `--minutes 20`,
`--countdown 10`, `--monitor 1`, `--pid 1234` and `--output-dir .\my-demos`.

The command uses the existing read-only Mage position check, the visible addon
and nearby creature census. It sends no input and requires no navigation DLL.
It saves no screenshots, chat, mouse input or keystrokes. Local game data includes
quest details, NPC GUIDs, movement, targets, spells, combat and health. No upload
is automatic. The recorder stops on character change, addon restart or twelve
seconds without usable samples. Keep WoW visible. The raw JSONL is flushed every
sample. On a normal stop or Ctrl+C a ZIP containing samples.jsonl and review.json
is saved next to it under logs/demos. Share the ZIP for review.

## Review offline

```powershell
$demo = Get-ChildItem .\logs\demos\*.zip | Sort-Object LastWriteTime -Descending | Select-Object -First 1
py -3.12 -m wotlkbuddy analyze-demo $demo.FullName
```

The same command accepts the raw JSONL. Each line is a timed sample. Track an NPC
by GUID across frames to distinguish a patrol from another spawn. Facing is in radians
and XYZ is in world yards. The addon retains up to 24 recent events for three seconds
subject to available telemetry space. Check events_lost and gaps before drawing
conclusions. Times are estimates relative to recording start. Health changes
and combat log amounts may differ due to overkill or overhealing.

The review groups observations by combat state and counts distinct damaging NPCs.
Opening range is a sampled estimate from the first observed hostile cast within
four seconds before combat or the first combat frame. Nearby hostility is a faction
hint. Nova displacement measures player movement over the next five seconds within
the fight. A quest leaving the journal alone does not prove a hand-in.
Use the evidence to compare tactics across multiple fights. The commands do not
replay input, train a model or change live combat policy.
