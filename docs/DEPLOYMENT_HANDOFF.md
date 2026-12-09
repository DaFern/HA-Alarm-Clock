# Morning handoff — 2026-11-18

## 2026-12-09 — MA .10 installed; HA saved pending manual Core restart

- After the user refreshed the store, its update entity advertised `.10`.
  Confirmed zero active alarms and no MA entities reporting Playing, then
  submitted the approved dedicated-app update once. Reused completed backup
  `41279b7a`; did not request a duplicate backup or restart Core.
- The update-progress lookup for job `c8ebe7fba27a4da59f8481d67bdd4134` returned
  404. Inspected state instead of retrying: Supervisor reported
  `2.10.14-alarmclock.10`, started, with unchanged visible options; the Bedroom
  MA entity was available/idle after reconnection. HA's update entity still
  displayed the older installed version at the last check, so its stale
  metadata was not treated as a reason to submit another update.
- The MA startup log window contained Plex Connect duplicate-port/runner
  errors. Left those unrelated provider errors alone; app started is not a
  claim of clean readiness of every Plex instance. The native build/source
  verification evidence remains CI `48261125966` at app commit `d5ead72`.
- Preserved the live manifest's explicit `webhook` dependency in source
  `5159a26` and added a regression. The merged source passed all 466 tests
  without skips in the isolated MA-native environment. The receiver and
  registration remained byte-identical to their saved live originals; private
  snooze settings/keys were not read or changed.
- Rechecked the original code rollback hashes before installation, then saved
  exactly five live files: `manager.py`, `model.py`, `music.py`,
  `notifications.py` and `frontend/household-alarms-card.js`. All 20 runtime
  Python/JavaScript/manifest files matched committed source `5159a26` afterward.
  Python compilation, JSON parsing and full HA configuration validation passed.
  Alarm settings, YAML automations, storage and other projects were untouched.
- **Saved, pending manual Core restart.** No Core restart/reload was issued.
  Runtime loading of the new HA Python logic and live visual/behavioral
  acceptance have not yet been verified. The user should restart Core, then
  refresh the HA app/dashboard. Allow at least 60 seconds after their restart
  before recovery checks. No alarm, audio or notification-feature test was
  triggered; the earlier scheduled-audio fault is not claimed resolved.

## 2026-12-09 — installation preparation; manual store refresh pending

- The user approved staging the HA changes for their own Core restart, then
  approved publishing/installing the required MA update and its app restart.
  Core restart remains the user's action; none was issued here.
- The running app was `.9`, not `.4`. Its public build inputs lacked
  `sleep_aware_replay`. Published app `.10` in
  `DaFern/music-assistant-alarm-clock-app` as `1648785`, followed by test-fixture
  alignment `d5ead72`. Added one complete-input/output-hash-guarded final build
  step after every `.9` overlay rather than replacing chapter/verified-stop,
  Autoplay, lost-flow or Plex/Alexa changes. The immutable base, slug, options
  and data layout stayed unchanged. The final controller hash is
  `54cfb163d048775e1f4b965dd6f84fe21ba3d0f93d457cd5c8996dc3b9008c60`.
- Native CI `48261125966` passed amd64 and arm64 builds, installer/source proofs,
  chapter tests, alarm regressions, recovery coexistence and strict installed
  alarm-template parity against HA source `a04addd`. The first run
  `48260669913` built successfully but exposed stale `.9` coexistence fixtures;
  the follow-up recorded deferred verification without timers and applied the
  exact reviewed `.9` mapper edits to the expected fixture, retaining all checks.
- Reconciled the existing live voice-snooze adapter into project source.
  `__init__.py` and `voice_snooze.py` remained byte-identical to their live
  versions; the manager's trusted-speaker routing/five-minute snooze and the
  music worker's passive voice-pause guard were preserved around the new sleep
  controls. Read no private snooze configuration or key. All 465 project tests
  passed without skips in the isolated MA-native environment; focused lint
  passed, including nine new preservation regressions.
- HA+dedicated-MA backup `41279b7a` completed successfully after its service
  response timed out; no duplicate backup was submitted. It is not password
  protected. Code-only rollback copies and source hashes are at
  `/data/v2/cache/opencode/household_alarms-before-sleep-aware-20261209T082554Z`.
- The supported `hab app refresh` returned `unauthorized`. Do not bypass this
  through shell credentials or raw Supervisor APIs. A manual Apps store refresh
  is required so `.10` becomes available; then install the approved dedicated
  app update, inspect its actual outcome and readiness, and only afterward
  deploy the merged HA manager/music/model/notification/card files.
  No live HA files were changed, no app update/restart was submitted and no
  physical playback/notification feature test was performed during this step.
  `.9` was still started at the last inspection.

## 2026-12-09 — stable-awake automatic dismissal (source only)

- Investigated the reported self-stopping Dan work alarm read-only. The alarm
  became active at 07:00:09.318 and inactive at 07:00:29.315. The phone charging
  entity reported off at 07:00:29.119; the recorded trace of
  `automation.whether_dan_is_in_bed_or_awake` confirmed it turned
  `input_boolean.dan_is_asleep` off at 07:00:29.125. The helper returned on at
  07:00:29.467, after the alarm scheduler had sampled the brief awake interval.
  A further off transition occurred at 07:00:56.548. The running scheduler
  immediately dismisses active alarms when their linked sleep helper is off.
- Added a 30-second continuous-off requirement only to automatic dismissal of
  active ringing/snoozed alarms in project `manager.py`. It reads the helper's
  timezone-aware `last_changed`, so intervening state transitions reset the
  window even if the scheduler never sampled them. Attribute-only updates do
  not restart it. No new persisted fields, timers, listeners or service calls
  were added. The ten-second scheduler can dismiss at its first check after
  30 seconds; it does not guarantee an exactly 30-second stop.
- Preserved explicit Dismiss/Sleep in rules, asleep protection, normal repeats,
  snooze wake-ups, the initial skip-if-awake rule, phone cleanup and music
  restoration safeguards. Missing/unknown/unavailable helpers cannot prove
  continuous wakefulness; fresh restored states wait again after restart.
  This does not change the separate phone charging/sleep-detection automation.
- Passed all 456 Python tests with zero skips in the isolated MA-native
  environment, including 14 additional regressions for threshold boundaries,
  the morning subsecond glitch, between-tick flickers, helper disappearance,
  attribute updates, restart, bad timestamps, DST, cancellation, storage failure,
  per-alarm isolation, unchanged explicit controls and phone cleanup timing.
  The restored-music snooze test now covers both the waiting and dismissal
  phases. Targeted Ruff and diff checks passed. Chromium passed
  219/219/218/218 checks at 320/390/620/1280px.
- Preserved the earlier uncommitted sleep-aware UI/notification/Echo replay work.
  This debounce follow-up changed only project manager/tests/documentation.
  Nothing was committed/pushed or deployed; no live configuration, automation,
  app, speaker, notification-feature test, reload or restart changed. Live-only
  voice-snooze reconciliation and matching companion deployment remain pending
  as described below; physical acceptance and earlier audio faults are not
  claimed resolved.

## 2026-12-07 — sleep-aware dismissal and Echo Stop replay (source only)

- Removed the conflicting `clear_sleep_on_dismiss` setting and card control.
  Legacy values remain readable but are ignored, without rewriting on load.
  No alarm action turns off the sleep helper.
- A linked sleep helper explicitly `on` blocks Dismiss for ringing/snoozed runs
  in the shared manager, including phone tokens, WebSockets and service/person
  actions. Stop is disabled in the card with a reason; Dismiss is omitted from
  the tagged phone notification. Current sleep state is rechecked before
  publishing controls, and stale Dismiss buttons cannot bypass the manager.
  Awake/unlinked alarms still dismiss normally. Missing/unknown/unavailable
  helpers do not prove sleep and retain the existing ability to dismiss.
- Sleep in remains a separate, explicitly enabled action, hidden/rejected when
  disallowed and always disallowed in school mode. Snooze limits stay intact.
  Saved-alarm controls and runtime-only sound-test controls remain separate.
- Prepared `sleep_aware_replay` in the companion template and the matching HA
  music worker. Each captured Stop/Pause has an exact run/session/item identity
  and sequence. While asleep, HA persists that sequence before requesting one
  music-only replay; the companion consumes it before dispatch too. Repeated
  distinct Stops replay while asleep; awake Stop still dismisses. Lost replies,
  failures and cancellation do not authorize duplicate dispatch for one Stop.
- Preserved source/session/group/item ownership guards, queue-restoration
  snapshots, manual volume, the existing speech-attempt budget and one stalled
  recovery per ring. Passive idle/offline is not Stop intent. Explicit Stop
  intent tolerates lagging playback-state reports, but never a new session or
  source. HA rechecks sleep, run, phase, shutdown and server after saving.
- A future deployment must include matching HA Python/card code and the updated
  companion/app. The installed `.4` is not claimed to support this capability;
  linked-sleep music alarms reject old companions before new speech/playback.
  No source pins, installed templates or live HA files were changed; no commit,
  push, deployment, restart, notification-feature test or audio was performed.
  Physical Echo/phone acceptance and the earlier scheduled-audio fault remain
  unresolved.
- Passed all 442 Python tests with zero skips in the isolated MA-native
  environment, including real FFmpeg and generated-installer regressions.
  Chromium passed 219/219/218/218 checks at 320/390/620/1280px. Visually reviewed
  offline mobile/desktop captures of disabled Stop and enabled Sleep in.
  Touched Python files introduced no new Ruff findings; the test-command module
  retained its pre-existing unused `Path` import warning. No live feature tests
  accompanied these results.
- A read-only runtime comparison found pre-existing live-only voice-snooze
  changes in `__init__.py`, `manager.py` and `music.py` that are not in repository
  HEAD. These include speaker-scoped five-minute voice snoozing and suppression
  of passive pause dismissal on voice-snooze speakers. They were not overwritten
  or imported into this change. Reconcile and test them before a future
  deployment; do not copy this source tree over the live files wholesale.

## 2026-12-02 — approved phone-cleanup deployment

- Committed and pushed the cleanup source to `main` as
  `ed687a62febf1ef7d107d6bbcc6a86e9c00d8818`. Reran all 421 Python tests
  with zero skips and targeted lint successfully before deployment.
- Created HA-only partial backup `9a84c74e` (not password-protected).
  The service response timed out, but Supervisor subsequently confirmed
  successful completion; no duplicate backup was submitted. Retained the
  hash-verified rollback copy at
  `/data/v2/cache/opencode/household_alarms-before-phone-cleanup-20261202T110228Z`,
  including a manifest recording that the new module was previously absent.
- Deployed exactly `manager.py`, `notifications.py` and the new
  `notification_cleanup.py`. Verified all 19 runtime Python/JavaScript/manifest
  files against the published source, compiled the Python without cache writes,
  and passed full HA configuration validation. No YAML, alarm settings,
  companion templates, MA source/image pins or app options changed.
- Issued the approved Core restart once. Its request disconnected with HTTP
  502 and was not retried. After the scheduled 70-second startup grace period,
  Core reported `RUNNING`; the alarm sensor was freshly loaded with two enabled
  alarms and none active. The bounded Core startup log window showed other
  integrations' warnings but no alarm cleanup/load/storage-validation error.
- Music Assistant stayed started on `2.10.14-alarmclock.4`, without another
  app update/restart. Its HA provider reconnected after the Core interruption.
  A transient MA volume report of zero corrected to 70%, matching the Alexa
  entity, without a volume command. MA still reported playing while Alexa
  reported idle; this existing playback-state problem was not treated as
  evidence of audible output or modified by the cleanup change.
- No feature-test alarm, notification, clear command or audio was triggered.
  The private ledger/retry behavior was tested offline, not through a live
  phone receipt/removal acknowledgement. An old stale notification whose
  identity was already discarded may still need manual removal. The original
  scheduled-audio fault remains unresolved despite the earlier audible Alexa
  speech and MA announcement tests.

## 2026-12-02 — urgent, bounded phone cleanup (source only)

- The user confirmed direct Alexa speech and one MA announcement chime were
  audible. The scheduled song may have been silent from the beginning; its
  initial audibility remains uncertain. No queued-music/mixed-alarm acceptance
  or end-of-song fix was established by those announcement tests.
- HA had zero active alarms after the approved dismissal at 07:50, but the
  phone still displayed the earlier Ringing controls. A later Core local-push
  connection error was observed, without enough evidence to associate it with
  this particular notification-clear request.
- Added `notification_cleanup.py` and minimal manager/notification wiring.
  Every exact phone/occurrence-tag identity is saved before publication in an
  additive private `phone_notifications` ledger, separate from replaceable runs.
  This retains cleanup across restart, deletion, new runs and uncertain push
  responses. Legacy data loads without being rewritten during the read.
- Clear requests now carry `priority: high` and `ttl: 0`. HA service acceptance
  does not discard the cleanup record or imply phone removal. Each identity has
  at most three persisted attempts: immediate, then with 30- and 120-second
  spacing, driven by the existing scheduler with no catch-up bursts. The
  window expires ten minutes after its first attempt. Exhausted identities
  retain their budget tombstone until expiry; expired unreferenced records
  and their transient warnings are pruned. The ledger is capped at 400 records.
- The current phone/tag identity is checked under the manager lock and again
  after the persistence await. An active occurrence is not cleared, an old tag
  does not target a new occurrence, and a changed phone does not redirect old
  retries. The budget is saved before dispatch, including uncertain/cancelled
  sends. Persistence failures prevent dispatch. No alarm, speech, playback,
  ownership, Snooze/Dismiss or volume behavior was changed.
- Passed all 421 project Python tests with zero skips in the isolated native MA
  environment, including five synthetic FFmpeg tests. The 21 new cleanup cases
  cover accepted/offline clears, persistence failures, restarts/deletion,
  occurrence/phone changes, active-identity races, cancellation, retry/expiry
  limits, storage validation/capacity and private snapshots. Chromium passed
  210/210/209/209 checks at 320/390/620/1280px.
- This follow-up remains uncommitted, unpushed and undeployed. No live files,
  actual notification clears, further audio, app updates or restarts accompanied
  source preparation. A future deployment needs all three changed HA Python
  files and an approved Core restart, not another MA image. This cannot recover
  identities already forgotten by the old code, and bounded best-effort retries
  still do not provide a delivery/removal acknowledgement from the phone.

## 2026-12-01 — approved deployment and verified Core recovery

- Published HA source `9afed6a`, matching app `.4` wrapper `59056e3` and
  parity-preserving server source `c0a56af` on their existing `main` branches.
  App CI [46626186422](https://github.com/DaFern/music-assistant-alarm-clock-app/actions/runs/46626186422)
  passed native amd64/arm64 builds, actual-runtime regressions and installed
  template checks. Server validation passed 620 queue-controller tests and
  companion AST/mixer parity plus targeted lint, formatting and type checks.
- Created and verified completed HA+dedicated-app backup `c957c25c` (not
  password-protected). The backup service timed out, but Supervisor reported
  success; it was not submitted again. Retained a hash-verified two-file
  rollback copy at
  `/data/v2/cache/opencode/household_alarms-before-9afed6a-20261201T102643Z`.
- The attempted dismissal found the run already inactive; the service returned
  an error and read-back confirmed zero active alarms. No dismissal was retried.
  App-store refresh was unauthorized through HAB. The user manually updated
  the dedicated app; version `2.10.14-alarmclock.4` was verified started with
  no update in progress. Its update already restarted MA, so no extra MA
  restart was issued.
- Deployed only `notifications.py` and `frontend/household-alarms-card.js`.
  All 18 installed Python/JavaScript/manifest files matched the published
  source; Python compilation and HA configuration validation passed.
  No YAML, alarm settings, provider options, app identity or immutable base
  image digest changed.
- Issued the approved Core restart once. The call disconnected with HTTP 502
  and was not retried. After a scheduled 70-second grace period, Core reported
  `RUNNING`, `household_alarms` and its sensor were loaded, two alarms remained
  enabled, no alarms were active, the bedroom MA speaker was idle and the
  `.4` app remained started. The bounded Core log window contained other
  integrations' startup errors/warnings but no alarm-load error.
- Visually checked `/smart-home/Settings` at 390px and 1280px. Both alarms
  rendered with their schedules and normal inactive controls, no active
  Ringing badge, and the completed run's historical playback-error details
  remained available. The new active-failure badge/control behavior was
  verified offline, not by starting a new live alarm. Existing open phone
  sessions may require a full refresh to load the changed JavaScript.
- No test audio, feature-test notification or scheduled-alarm trigger was
  sent. Alexa's underlying silence and physical recovery acceptance remain
  unresolved. MA startup logs also showed Plex Connect duplicate-port/unload
  errors; they were left untouched as outside this change.

## 2026-12-01 — player-report freshness and failure status (source only)

- Reproduced the queue-refresh false positive: an unchanged player position
  anchor could be treated as repeated fresh zeros because only the queue's
  locally derived timestamp advanced. The watchdog now observes the player's
  `elapsed_time_last_updated`, rejecting missing/invalid anchors and resetting
  observation on rollback. The 30-second window, report-gap limit, one-attempt
  budget, ownership, queue restoration and speech safeguards are unchanged.
- A ringing run with `error` or `music_blocked` displays **Playback failed** on
  the card and phone without changing its internal lifecycle or action rules.
  The phone fingerprint tracks the visible failure state, including changes
  during token persistence. Occurrence-scoped Dismiss/Sleep in remain valid;
  failure updates neither disclose diagnostic text nor request another screen
  wake. Snoozed runs retain their snoozed label.
- Added regressions for stale/missing/invalid player reports, queue-only
  refreshes, player reports independent of queue timestamps, clock rollback,
  phone failure transitions/races and retained card controls. Updated scheduled
  and saved-Test integration fixtures to supply explicit player-report anchors.
- All 400 Python tests passed with zero skips in the isolated MA-native
  environment, including five synthetic FFmpeg tests and generated installation
  checks. Chromium passed 210/210/209/209 checks at 320/390/620/1280px.
- Only this project source was changed. No live integration files, app/server
  checkout, image pins, deployed services, alarms or speakers were modified.
  No commit, push, deployment, restart or physical playback test was performed.
- The 1 December speaker silence remains unexplained. A provider without fresh
  position reports cannot authorize automatic stall recovery; it must not be
  treated as healthy or audible. Source preparation does not settle Alexa
  handoff/stream delivery or confirm that music reached the speaker.

## 2026-11-30 — stalled-at-zero recovery (source only)

- Added a 30-second continuous-zero watchdog to the generated companion's
  ownership-checked alarm status/control path. It requires repeated fresh
  position reports, not an extrapolated UI clock or one stale zero.
- Added one music-only `recover` attempt per ring, tombstoned before dispatch.
  It retains the unique item, queue/restoration data, background gain and manual
  volume. It never re-arms speech. Local and companion guards preserve
  Snooze/Dismiss/external commands/takeover; a second stall or uncertain recovery
  produces the existing visible playback-error/blocked-run handling.
- Applied the same recovery to confirmed saved-alarm Tests. HA requires the new
  `stalled_playback_recovery` capability; deploy the matching companion before HA.
- Left existing uncommitted notification/UI changes intact. No live files,
  installed app, source pin, playback state or restart was changed.
- Passed 392 MA-native Python tests with zero skips, including five real FFmpeg
  tests and the generated full-source installer check. Ruff found no new
  diagnostic categories/functions against the pre-change baseline; existing
  companion complexity/docstring and test unused-import warnings remained.
- Deployment and physical scheduled/Snooze speaker acceptance remain separate,
  pending approval. Do not infer a live fix from the source-only implementation.

## Current source-only candidate: 0.7.0b6 queue lifecycle

Companion source is published on `ha-alarmclock-2.10.12` in
`DaFern/music-assistant-alarm-clock-server` at
`aabb3e2af2e6c0a3e27b6af8dd1cc4b3c18c660d`.
The matching integration is 0.7.0b6 and requires protocol 2 with
`restore_playback`, so old companions are rejected before alarm playback.
No deployment, service restart or configured source-pin change was performed.

Each ring segment captures the currently playing item and position. Snooze and
Dismiss remove only its unique alarm item and resume its interrupted music if
still present. Every snooze wake-up captures current playback afresh. Queue
edits/copies survive; stopped/paused queues are not started, deleted interrupted
items are not recreated, and user takeover prevents stale stop/restoration.
A safe stale alarm item can be removed without stopping the user's playback;
an item now used by current/buffered playback is left alone.
Duplicate stop responses cannot stop restored music; uncertain restoration
dispatches are not retried. Natural song loops remain message-free.
The default-off **Repeat morning message after snooze** option permits one new
configured-message attempt per snooze ordinal, including saved-alarm Tests.
Changing the sleep entity does not stop restored music. Optional turn-sleep-
switch-off-on-dismissal remains intact.

Exact verification:

- MA-native Python 3.14: **309 tests, all passed, zero skipped**, including the
  real MA-helper/FFmpeg and complete generated-package checks.
- System Python: **309 discovered, 303 passed, 6 environment-gated skips**.
- Chromium at 320/390/620/1280px: **157/157/156/156 passed**.
- Companion Ruff and targeted mypy: passed for the generated queue controller
  and one-shot helper (2 source files). All 4 generated/published source ASTs
  matched. JavaScript syntax, manifest JSON and Git diff checks passed.
- Negative-case tests intentionally logged simulated alarm failures; no
  physical speaker or authenticated playback acceptance test was run.

Next deployment step, **not performed**:

1. Obtain deployment consent and choose a window with no active alarm. Back up
   HA+DEV and the existing runtime files; retain current pins/data for rollback.
2. Install the exact companion revision above using the supported DEV/app route,
   then verify startup and protocol-2 `restore_playback` readiness before HA.
3. Deploy matching 0.7.0b6 integration files, validate configuration, restart Core
   only with approval, and wait at least 60 seconds before recovery verification.
4. Test empty, paused/stopped and active queues, interrupted positions, repeated
   snoozes with changed music, Dismiss ringing/snoozed, queue edits/same-song
   copies, takeover, message repeat off/on, and sleep-entity independence.
   Offline checks are not physical acceptance. Do not retire DEV/stable or their data.

Older sections below are deployment history; the lifecycle above supersedes
their music-only-snooze and queue-cleanup assumptions.

## Project-only follow-up: timed music-volume ramp (issue #3)

The user approved the implementation scope, not live activation. The working tree
now includes an opt-in timed music-volume ramp, separate step/interval settings,
clear tone-repeat labels, and shared logic for saved-alarm Tests and scheduled
music. Existing alarms default off and keep their prior behaviour. Snooze resets
starting volume/timer; manual changes suspend that ring's ramp; natural loops
preserve the current level; deadline escalation stays at the maximum. Unknown
volume/uncertain writes suspend increases without media restart or blind retry.
Persisted suspension survives HA reattachment, and downtime never produces a
catch-up burst. Provider volume reporting still needs physical validation.

Safe volume changes require the **new project companion extension**, advertising
`volume_ramp` and exposing `player_queues/alarm_volume`. It checks exact
run/session/item/source/group ownership under the queue lock, preserves manual
levels and uses the native volume command without media dispatch. Protocol 2
remains backward compatible for ramp-off clients; enabling the ramp against the
currently deployed `7aab695...` fork is rejected before message/playback dispatch.
The pinned image recipe includes the new templates when regenerated, but existing
generated build contexts and the published DEV fork do not gain them automatically.

Validation: **282 Python tests passed**, including real MA-helper/FFmpeg tests;
**100 Chromium checks passed at each of 390/1280px**; offline ramp screenshots
were visually reviewed; targeted Ruff/mypy checks passed on the complete generated
companion controller/helper in a disposable source copy. No authenticated test of
the new command, physical ramp, live change, restart, MA publication or migration
occurred. The prior successful Kitchen acceptance below did not test this ramp.

Next: review the project diff, then separately approve publication of both project
and updated MA fork (or an image build), live HA/MA updates and required restarts.
Only then opt a test alarm into the ramp and verify timing/cap, manual override,
Snooze/reset, Dismiss, takeover and deadline behaviour audibly. Keep issue #3 open.

## Latest: same-day rescheduling deployed and Kitchen alarm cycle passed

This section supersedes the older acceptance-pending statements below, which
remain as deployment history. Live is 0.7.0b2 plus the scheduler fix on the same
pinned DEV companion; no MA migration or stable release has occurred.

- Previously, today's completed/dismissed run suppressed a new scheduled firing
  even after the user changed its time. Saving a different future time now clears
  that completed run and its stale error atomically with the settings save.
- Unchanged saves, enable toggles and normal Snooze/Dismiss do not re-arm the
  alarm. Active alarms, pending delivery cleanup and unconfirmed music stops
  remain protected. Save failure restores settings, run and revision.
- All **258 Python tests passed**, including five real MA-helper/FFmpeg tests
  and eight new scheduler regression tests. Browser checks were not rerun for
  this Python-only fix; the earlier b2 checks remain historical evidence.
- Only live `manager.py` changed; its hash matched the tested project source.
  HA configuration validation passed without errors or warnings. The approved
  Core restart was followed by a 65-second wait and verified integration loading
  with no active alarms. **No new backup was created**, at the user's request.
- Before the scheduled retest, the user confirmed the saved-alarm Test played
  Cenotaph and the Jarvis voice over the music on Kitchen. After deployment,
  the user confirmed same-day rescheduling and a successful scheduled alarm,
  actionable-notification Snooze with music-only resume, Dismiss stopping the
  alarm, and notification cleanup after dismissal through another route.

Earlier silent attempts/connection resets remain unexplained and are **not**
fixed by clearing the same-day scheduling guard. The completed Kitchen cycle is
one successful acceptance test, not proof of long-term reliability. Still pending:
physical screen wake/lock-screen visibility, full-song completion in this scheduled
flow, Sleep in, deadline escalation, busy-queue/takeover and restart-recovery checks.
The intermittent Echo restart remains deferred/unfixed. Issue #3 tracks the
separate, unimplemented timed music-volume ramp and sound-label changes.

The successful pre-migration test requested by the user has passed. Migration
still needs its own approval, build/install access and rollback plan; retain DEV,
stable MA and their data. Keep issues #1/#2 open for the remaining acceptance gates.

## Deployed follow-up: song-picker feedback and phone controls

The user confirmed search worked after selecting the correct MA speaker, but
reported off-screen error feedback and unclear song-selection state. The
approved follow-up adds inline loading/errors, a highlighted selected-song
summary with Change song, unambiguous speaker entity IDs, and optional per-alarm
lock-screen Dismiss/Snooze controls with an Android screen-wake option.

The user approved deployment. Live is now **0.7.0b2** on the same protocol-2 DEV
fork. Eight runtime files changed; all 20 files matched the candidate. No YAML
changed. Previous runtime files and a deployment hash receipt were saved at
`/data/v2/cache/opencode/household_alarms-before-0.7.0b2-20261118T021342Z`.
Configuration validation passed without errors/warnings. Core was restarted once
(its disconnect returned 502, not retried); after a 65-second wait the integration
was loaded, zero alarms were enabled/active, Kitchen was idle, and the dashboard
rendered at 390 and 1280 pixels. No saved settings, phone commands, audio or MA
updates were performed. Phone controls stay off by default. Physical-phone
acceptance remains pending; see the integration README for permissions and
lock-screen privacy/connectivity limits. Source publication is tracked separately
in the Git history and issue #2; deployment/publication is not a stable release
or completion of physical-phone acceptance.

## Current status: 0.7.0b1 deployed; live acceptance pending

This supersedes the older stop-point statements below. The user updated and
restarted DEV on fork `7aab695417cea5d0fdf926620724cfd873ef1c22`, then explicitly
approved HA-AlarmClock deployment and Core restart. DEV startup logged that
exact commit; its HA library query succeeded and Kitchen was idle with an empty
queue. Stable MA remained untouched.

Nine integration source/documentation files were deployed, including the new
`music.py`; all 19 installed files matched the project. No YAML changed. The
previous runtime was backed up with verified hashes at:

```text
/data/v2/cache/opencode/household_alarms-before-0.7.0b1-20261118T012905Z
```

The backup contains `runtime/` and `deployment.json`. The separate Supervisor
HA+DEV backup `a4c89d7b` also remains available. Configuration validation passed
without errors or warnings. The approved Core restart call returned 502 as the
connection went away; it was not retried. After waiting 65 seconds, the
integration reported **loaded**, the alarm sensor showed zero enabled/active
alarms, and Kitchen was idle. The live card rendered at both 390 and 1280 pixels
without the experimental test panel.

No saved settings, speaker selections or sleep switches were changed, no alarm
was enabled, and no audio was played. This is a deployed **beta candidate**, not
a published or fully accepted stable release. The local-app image remains
unbuilt/uninstalled and the intermittent song/chapter restart remains unfixed.

### Next: non-playing protocol-2 check

The exposed tools cannot directly invoke custom HA WebSocket commands or click
the card editor, so runtime protocol-2 capabilities/song search remain pending.

1. Open **Jarvis Alarm → Edit**, leaving the saved alarm **off**.
2. Enable Music in the unsaved draft and search for a song using the DEV MA
   speaker. **Search songs** checks protocol 2 before reading library metadata;
   it does not play audio or save anything.
3. Report song results or the exact error; cancel the draft if not continuing.
   An ordinary MA library service query is not this protocol-2 check.
4. With explicit consent, save song/gain/delay while leaving the alarm off, then
   use **Test**. Verify exact assistant voice, delay, full song, Snooze restoration,
   Dismiss and Sleep in. Scheduled firing, deadline escalation, takeover and
   restart recovery still need acceptance testing.

Keep issue #2 open and keep an independent alarm for essential wake-ups.

## Approved follow-up: temporarily keep MA DEV

After the original handoff, the user disabled **Start on boot** for stable MA
and approved retaining DEV while moving it to the compatible protocol-2 patch.
The separately packaged app remains an eventual migration route, not a
prerequisite for trying this candidate on the existing DEV connection.

The updated MA patch was committed and successfully pushed to the fork:
`7aab695417cea5d0fdf926620724cfd873ef1c22`, branch `ha-alarmclock-2.10.12`.
DEV must use this exact `server_repo` value:

```text
DaFern/music-assistant-alarm-clock-server@7aab695417cea5d0fdf926620724cfd873ef1c22
```

The published helper and seven relevant queue methods match the tested project
templates by AST. All 225 Python tests passed again; targeted mypy and Ruff
checks passed on the two changed MA files. This is not live-server verification.

The exposed MCP tools can back up and restart DEV, but cannot edit its app
options. After confirming the HA+DEV backup has completed, use DEV's supported
**Configuration** tab to change only `server_repo`; preserve every other option.
Saving may prompt for an app restart. Restarting DEV interrupts MA playback;
obtain confirmation before doing so. Leave stable MA stopped and DEV installed.

The pre-change HA+DEV partial backup completed successfully: slug `a4c89d7b`,
created at `2026-11-18T01:18:59.686112+00:00`. Supervisor reported HA and one app
included. It is not password-protected; retain it on trusted backup storage and
do not publish or copy its contents into the project. The earlier protected full
backup `60787622` also remains available.

Then verify DEV startup, HA connection, the Kitchen speaker and protocol-2
capabilities without playing audio. Do not deploy the integration candidate
until this succeeds. Integration deployment still needs a runtime-file backup,
configuration validation, explicit Core-restart approval and post-restart
verification after at least 60 seconds. No saved alarm should be silently
enabled or switched to music, and no audio test should start without consent.

Tracking: https://github.com/DaFern/HA-Alarm-Clock/issues/2

The original stop-point and local-package instructions below remain useful
historical context; this temporary DEV route supersedes their installation order.

## Where we stopped

HA-AlarmClock **0.7.0b1** was prepared as a source release candidate. It includes
the per-alarm song picker, saved MA-connection identity, music gain, voice delay,
scheduled music delivery and the normal saved-alarm Test controls. The pinned
MA companion source/build recipe lives in `packaging/music_assistant/`.

The PC was switched off and deployment was deferred until the morning. No more
work on the running system is needed overnight.

## Live setup — left unchanged

- The deployed HA integration remained **0.6.0**, not this candidate.
- The working MA DEV instance was not stopped, removed or changed by this work.
- The original stable MA app/integration and their data were left intact.
- No candidate MA image was built, installed or started. No Core restart or
  stable GitHub release was performed for this candidate.
- The user previously verified simultaneous music/briefing, Dismiss, music-only
  Snooze and a complete song on the earlier DEV prototype. Sleep in and the new
  scheduled protocol-2 flow still need live acceptance tests.
- The intermittent song/chapter restart remains **unreproduced and unfixed**.
  Charlotte's audiobook setup was not changed.

## Why installation is pending

This agent environment has no Docker/Podman builder or enabled local-app folder
access. Editing the official app's container would be temporary and can be lost
when Supervisor recreates it, even with automatic updates off. Rebuilding the
official app alone would not include these project patches.

The prepared package is a **separate local app**, not an edit to the existing
official app. Supervisor can build it once its self-contained source directory
has been transferred to the host's local-app folder.

## Next session: smallest safe sequence

1. Read this handoff and the package README. Confirm which transfer tool is
   available: Terminal & SSH, Studio Code Server, or Samba share. Verify that
   tool's actual local-app mount before providing copy commands; current HA docs
   call it `local_apps`, while older installations/tools use `addons`.
2. Recreate the self-contained package from the repository on an accessible
   machine or approved host environment:

   ```sh
   python3 packaging/music_assistant/prepare.py /path/to/new/music_assistant_alarmclock
   ```

   The destination must not already exist. Transfer the **whole generated
   directory**, including `config.json`, `Dockerfile`, `patches/` and its hash
   manifest. Copying only `packaging/music_assistant/` is not sufficient: its
   preparer collects the reviewed patch templates from `prototypes/ma_one_shot/`.
   Obtain approval before exporting/copying into any live host directory.
3. In HA's App store, use **Check for updates**, refresh if needed, then find
   **Music Assistant — HA-AlarmClock pinned** under **Local apps**. With approval,
   install/build it. Do **not** start it yet. A separate Docker CLI is unnecessary
   when Supervisor performs the build. Read build errors rather than bypassing
   source/hash checks.
4. Back up HA and the working MA apps. Agree on the migration/test window. Disable
   the companion's Supervisor automatic updates; the manifest cannot enforce it.
5. With approval, stop DEV/stable before starting the companion: they share
   default ports. The companion has private data and needs provider setup;
   do not copy cookies or incompatible databases, or attempt a schema downgrade.
6. Connect HA through the supported MA integration flow. Preserve rollback
   entries. Reselect the intended MA speaker **and song**: selections are bound
   to the exact HA MA config entry, and library IDs are server-local.
7. Separately approve integration-file deployment and Core restart. Back up the
   installed files, validate, restart, wait **at least 60 seconds**, then verify
   loading and the actual dashboard at phone/desktop widths.
8. Verify scheduled firing, selected song, exact assistant voice, voice delay,
   complete playback, Snooze/Dismiss restoration, Sleep in, deadline escalation,
   active/stopped queues, takeover and once-per-snooze message behavior. Keep an independent
   alarm for essential wake-ups.
9. Only after verification and separate approval, disable/remove DEV. Its removal
   can delete data; do not uninstall it merely to free a port. Retain rollback
   backups and do not publish a stable release until acceptance tests pass.

## Evidence and reproducibility

- **225 Python tests passed** using the isolated Python 3.14.10 MA helper
  environment, including **five real MA-helper/FFmpeg synthetic-audio tests**.
- **80 Chromium checks passed at each width**, 390 and 1280 pixels. The new music
  panel was also visually reviewed in an offline phone-width fixture.
- The build-time installer was tested against all eleven pristine MA source
  hashes; generated candidates parsed under Python 3.14, matching the base image.
- These are not an authenticated MA-server boot, Docker build, Supervisor
  installation, physical-speaker test, or production deployment.
- System Python 3.13 passes the ordinary offline suite, with the five native
  audio tests and Python-3.14-only full-source installer test explicitly skipped.
- A verified generated context also existed at
  `/data/v2/cache/opencode/ma-alarmclock-package-0.7.0b1`, but that cache is not
  the durable source of truth. Regenerate from the repository if unavailable.

Native test invocation used in this environment:

```sh
MA_NATIVE_SOURCE=/data/v2/cache/opencode/ma-native-runtime/server PATH=/data/v2/cache/opencode/ma-native-runtime:$PATH /data/v2/cache/opencode/ma-native-runtime/venv/bin/python -B -m unittest discover -s tests -p 'test_*.py' -q
python3 -B tests/run_browser.py
```

The upstream implementation evidence was posted on the existing feature request:
https://github.com/music-assistant/support/discussions/998#discussioncomment-19695063

GitHub issue #1 remains relevant to assistant voice/preview/dismissal work.
The deployment follow-up issue should remain open until the checks above pass.
## 2026-11-19: issue #4 queue-preservation candidate

The regenerated companion was published to the existing upstream fork at
`DaFern/music-assistant-alarm-clock-server@46b4183f2ddba04082fdad322ce685ff5aff18a3`; its AST matched the
project generator. Ruff and targeted mypy passed. HA+DEV partial backup
`ffa20773` completed before the DEV change. DEV's source-pin syntax is
`DaFern/music-assistant-alarm-clock-server@<commit>` (not a full URL). DEV started on the new source, but
Plex queue-sync errors and an `alarm_start` connection failure were observed.
An active Test alarm initially blocked HA deployment. After it cleared, the user
approved proceeding despite those earlier playback errors. Integration 0.7.0b5
was deployed from project commit `79ac934`; four runtime hashes matched and HA
configuration validation passed. Core recovered after the restart/grace period,
with one enabled alarm and none active. The card rendered at 390/1280px with
Tomorrow/Not scheduled labels and retained playback-error details. No new audio
test was performed, so physical queue-state acceptance remains pending.
Runtime rollback files are at
`/data/v2/cache/opencode/household_alarms-before-0.7.0b5-20261119T115306Z`.
The server repository is already a genuine fork of `music-assistant/server`;
`DaFern/music-assistant-alarm-clock-app` was created and verified as a genuine fork of
`music-assistant/home-assistant-addon`. No app from that new fork was installed.

Integration 0.7.0b5 requires `preserve_queue` on the protocol-2 companion.
The updated source also includes the earlier volume-ramp extension. The old
`7aab695...` DEV build is incompatible with the new scheduled-music contract.
Do not deploy the new HA runtime until the updated companion is installed and
its capability response is verified. Keep DEV/stable data and rollback copies.
The new app fork is source-only; no packaged-app migration was performed.

The card's Next label uses HA-local Today/Tomorrow/calendar dates, refreshes
across midnight, and uses dd/mm/yy plus 24-hour time for later dates.
Queue tests must cover empty, stopped with existing tracks, and active music:
immediate alarm playback, retained tracks, default-once/opted-in snooze speech,
Snooze/Dismiss removing only the alarm item and restoring interrupted music, duplicate/lost-response safety, and later
user playback not stopped by stale controls. Offline checks do not close these
live acceptance gates.
