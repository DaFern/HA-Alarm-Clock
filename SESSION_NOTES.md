# Session notes

## 2026-11-18
- Prepared the 0.7.0b1 candidate with saved song selection, MA-connection guards, voice delay, scheduled music and normal Test controls.
- Prepared a digest-pinned MA local-app recipe and verified its generated build context. Ran 225 Python tests, including five real FFmpeg tests, and 80 Chromium checks at each of two widths.
- Posted implementation evidence to upstream discussion 998 and documented the morning deployment handoff in `docs/DEPLOYMENT_HANDOFF.md`.
- Left the deployed 0.6.0 integration, stable MA, DEV and their data unchanged. No image build, installation, deployment, new backup, restart or stable release occurred. Left live acceptance, DEV retirement and the unreproduced restart bug pending.

## 2026-11-18 — protocol-2 DEV follow-up
- The user disabled stable MA Start on boot and approved keeping DEV temporarily. Published and pushed the compatible MA fork commit `7aab695417cea5d0fdf926620724cfd873ef1c22` and updated issue #2.
- Verified the published helper/queue methods against the project AST; 225 Python tests, targeted mypy and Ruff checks passed.
- Created and verified HA+DEV partial backup `a4c89d7b` (not password-protected); the service timed out initially, but the Supervisor job completed successfully without a retry. DEV still needed a supported UI edit of `server_repo`; no explicit DEV/Core restart or HA candidate deployment occurred.

## 2026-11-18 — approved candidate deployment
- The user updated/restarted DEV on fork `7aab695417cea5d0fdf926620724cfd873ef1c22`; verified its HA library response and idle, empty Kitchen queue.
- Backed up runtime files at `/data/v2/cache/opencode/household_alarms-before-0.7.0b1-20261118T012905Z`, deployed 0.7.0b1, verified 19 source hashes and passed configuration validation.
- Performed the approved Core restart without retrying its 502, waited 65 seconds and verified the integration loaded, zero enabled/active alarms, idle Kitchen speaker, and live card rendering at phone/desktop widths.
- Left saved settings and speakers unchanged and played no audio. Left card-driven protocol-2 song search, audible/scheduled acceptance, packaged-app migration and stable release pending; retained DEV and the known restart limitation.

## 2026-11-18 — project-only UI and phone controls
- The user confirmed song search worked with the correct MA entity and approved clearer selection/inline feedback plus optional lock-screen controls.
- Prepared 0.7.0b2 with highlighted song selection/Change song, inline search loading/errors, speaker entity IDs, and opt-in phone Dismiss/Snooze with guarded state-scoped actions and an Android screen-wake option.
- Passed 250 Python tests (including five real MA-helper/FFmpeg tests) and 92 Chromium checks at each width; visually reviewed the offline music/phone panels. Updated behavior, privacy, permissions and acceptance documentation.
- Left this follow-up uncommitted, unpushed and undeployed. Live remained 0.7.0b1; no feature-test phone commands, audio, MA changes or restart occurred. Physical lock-screen behavior and deployment required separate approval.

## 2026-11-18 — approved 0.7.0b2 deployment
- Backed up 0.7.0b1 runtime files at `/data/v2/cache/opencode/household_alarms-before-0.7.0b2-20261118T021342Z`, deployed eight changed files and verified all 20 candidate files matched. No YAML changed; configuration validation passed.
- Performed the approved Core restart without retrying its 502 disconnect, waited 65 seconds, and verified the integration loaded, zero enabled/active alarms, idle DEV Kitchen speaker, and live dashboard rendering at both widths.
- Left saved settings and MA unchanged, left phone controls off by default, and sent no audio or notification-feature test. Retained physical lock-screen acceptance as pending. The b2 source remained uncommitted/unpushed; no stable release was published.

## 2026-11-18 — 0.7.0b2 publication review
- Reviewed the deployed phone-control and song-picker follow-up for the requested commit/push and refreshed its publication handoff. Excluded the unrelated `archive/services.yaml.bak` and runtime/cache artifacts.
- Kept physical lock-screen/audio acceptance and the known Echo restart issue pending. No live changes, restart or stable release accompanied this publication task.

## 2026-11-18 — same-day scheduling fix and Kitchen acceptance
- Diagnosed same-day rescheduling suppression after a dismissed run; added explicit future-time re-arming with atomic rollback and cleanup/uncertain-stop protection. All 258 Python tests passed, including eight new scheduler regressions and five real MA-helper/FFmpeg tests.
- Deployed only the tested `manager.py`, without a new backup at the user's request. Configuration validation passed; completed the approved Core restart, waited 65 seconds and verified integration loading with no active alarms.
- The user confirmed the saved-alarm Test with Cenotaph/Jarvis, then successful scheduled Kitchen playback, notification Snooze with music-only resume, Dismiss and notification cleanup after dismissal elsewhere.
- Updated project/deployment documentation for publication. Left earlier connection resets unexplained, lock-screen/screen-wake and broader reliability checks pending, MA migration unstarted, the Echo restart unfixed and issue #3 deferred. Left the unrelated archive file excluded.

## 2026-11-18 — project-only timed music-volume ramp
- Implemented the approved opt-in step/interval/cap ramp with distinct tone-repeat labels, shared scheduled/Test logic, Snooze reset, manual override, persisted suspension and no downtime catch-up bursts. Added ownership-checked companion volume controls; the current published DEV pin did not include them.
- Passed 282 Python tests (including five real MA-helper/FFmpeg tests), 100 Chromium checks at each width and targeted generated-companion Ruff/mypy checks. Visually reviewed offline mobile/desktop ramp controls and updated behaviour/deployment/package documentation.
- Left these changes uncommitted, unpushed and undeployed; made no live settings changes, playback attempt, backup, restart or MA publication/migration. Left physical ramp acceptance and issue #3 open, and the unrelated archive file untouched.

## 2026-11-19 — issue #4 follow-up and fork preparation
- Published timezone-aware Next labels and queue-preserving companion changes in project `79ac934` and existing server fork `46b4183`. Passed 291 Python tests including native FFmpeg tests, browser checks at four widths, Ruff and targeted companion mypy.
- Created HA+DEV backup `ffa20773`, updated DEV's exact source pin and deployed matching HA 0.7.0b5 after the active test alarm cleared. Verified deployed hashes, configuration validation, recovery and live phone/desktop card rendering; played no new test audio.
- Created and verified `DaFern/music-assistant-alarm-clock-app`; verified `DaFern/music-assistant-alarm-clock-server` was already an upstream fork. Left app installation/migration and physical queue acceptance pending; retained earlier Plex/playback errors for follow-up.

## 2026-11-19 — source-only alarm restoration lifecycle
- Implemented per-ring interrupted-track/position capture, unique-item cleanup and guarded Snooze/Dismiss restoration. Snooze wake-ups captured current music afresh; queue edits/copies and playback takeover were preserved.
- Added default-off repeat-message-after-snooze across settings, UI, scheduled alarms and saved Tests, with once-per-snooze attempt persistence. Retained sleep-switch dismissal behavior without adding control of restored music.
- Passed 309 MA-native Python tests with no skips; system Python passed 303 with 6 skips. Browser checks passed 157/157/156/156 at 320/390/620/1280px; companion Ruff/mypy and generated/published AST checks passed. Published companion `aabb3e2` and documented the matching 0.7.0b6 deployment steps. Left deployment, restarts, configured source pins and physical acceptance unchanged.

## 2026-11-30 — source-only stalled playback recovery
- Confirmed the reported alarm snoozed at 07:02 and resumed at 07:07, while MA reported playing at zero and the Alexa entity reported idle. Detailed MA log discovery was unauthorized; the underlying playback failure remained unconfirmed.
- Added the approved 30-second fresh-zero watchdog and one guarded music-only recovery per ring to the project integration and generated companion, including saved-alarm Tests. Kept speech single-use, queue/restoration/manual-volume protections and Snooze/Dismiss/takeover guards; required the new companion capability.
- Passed 392 MA-native Python tests with zero skips, including five real FFmpeg tests and generated installation checks. Found no new Ruff diagnostic categories/functions against baseline; existing lint warnings remained.
- Preserved earlier uncommitted notification/UI work. Left all changes uncommitted/unpushed and undeployed; performed no live playback, backup, app update or restart. Matching companion/HA deployment and physical speaker acceptance remained pending.

## 2026-12-01 — player freshness and failure-status deployment
- Reproduced queue-refresh false stalls and misleading Ringing labels; published HA `9afed6a`, app `.4` `59056e3` and matching server `c0a56af` on `main`. Passed 400 project tests, four-width browser checks, 620 server queue tests and native amd64/arm64 app CI `46626186422`.
- Verified HA+app backup `c957c25c` and two-file rollback copy `/data/v2/cache/opencode/household_alarms-before-9afed6a-20261201T102643Z`. The user updated MA after the tool's store refresh was unauthorized; verified `.4` running and made no extra MA restart.
- Deployed only notification/card code, verified 18 runtime code/manifest files and passed configuration validation. Issued one approved Core restart, did not retry its 502, and verified RUNNING/integration load after 70 seconds with two enabled alarms, none active and Bedroom Speaker idle.
- Visually checked the live card at phone/desktop widths. Preserved historical error details, left unrelated startup/Plex warnings alone and played no test audio; Alexa silence and audible recovery acceptance remained unresolved.

## 2026-12-02 — audible diagnostics and source-only phone cleanup
- Confirmed another silent-ringing report with one song stream ending at 07:04:47 and stale MA playing state. Dismissed only Dan work with approval; the user heard both the direct Alexa spoken test and one MA announcement chime requested at 30%. Initial scheduled-song audibility remained uncertain.
- Confirmed zero active alarms while the phone retained stale Ringing controls. Added a private persisted occurrence/phone cleanup ledger, urgent clears and three bounded attempts with expiry, restart/deletion safety and pre-dispatch active-identity guards.
- Passed 421 native-environment project tests with zero skips and 210/210/209/209 browser checks. Left the cleanup source uncommitted/unpushed and undeployed; sent no further audio or clear commands and made no live file changes, updates or restarts during source preparation. The original scheduled playback fault remained unresolved.

## 2026-12-02 — approved phone-cleanup publication and deployment
- Committed/pushed cleanup `ed687a6` on `main`, reran 421 tests and lint, and verified completed HA backup `9a84c74e` plus rollback copy `/data/v2/cache/opencode/household_alarms-before-phone-cleanup-20261202T110228Z`.
- Deployed the three HA Python files, verified all 19 runtime code/manifest files and valid configuration, then issued one approved Core restart without retrying its 502. Verified RUNNING and fresh alarm-sensor load after 70 seconds with two enabled alarms and none active.
- Left MA `.4` and its pins unchanged; its HA provider reconnected. Made no volume/playback/test-notification commands. Phone removal remained unverified, and MA playing/Alexa idle plus the original scheduled-audio fault remained unresolved.

## 2026-12-07 — source-only sleep-aware dismissal and Echo Stop replay
- Retired Turn off on dismissal with legacy-value compatibility. Blocked shared dismissal while the linked sleep switch was on, disabled card Stop, omitted notification Dismiss and retained opt-in Sleep in and existing Snooze limits.
- Prepared matching companion/HA music-only replay for distinct speaker Stop/Pause commands while asleep, with persisted sequence consumption, takeover/race safeguards and unchanged speech, recovery, restoration and manual-volume budgets.
- Passed 442 native-environment Python tests without skips and 219/219/218/218 browser checks; visually reviewed offline mobile/desktop captures. Left all changes uncommitted/unpushed and undeployed, with no restart or live feature-test/audio commands.
- Found and preserved live-only voice-snooze changes in runtime init/manager/music; left their reconciliation and physical Echo/phone acceptance pending before any deployment.

## 2026-12-09 — source-only stable-awake dismissal
- Traced the morning alarm stopping to a 0.34-second off/on sleep-helper interval triggered by the phone charging-state automation; the scheduler sampled off and ended the run.
- Required 30 seconds continuously off using the helper's actual state-transition timestamp before automatic dismissal. Preserved explicit controls, normal repeats/snooze wake-ups, initial awake skips and all earlier uncommitted work; changed no live files or sleep-detection automation.
- Passed 456 native-environment Python tests without skips, targeted lint and 219/219/218/218 browser checks. Left changes uncommitted/unpushed and undeployed, with no live feature tests, audio, reload or restart. Retained the live-only voice-snooze reconciliation and matching-companion deployment prerequisites.

## 2026-12-09 — approved source publication review
- Reviewed all 14 changed files for the approved combined commit/push on `main`, preserving the existing phone-cleanup commit and history.
- Reran all 456 Python tests without skips and 219/219/218/218 browser checks; found no new lint findings or whitespace errors. Kept deployment, live voice-snooze reconciliation, companion/app updates and physical acceptance pending; changed no live files or device behavior.

## 2026-12-09 — approved install preparation, waiting for store refresh
- Published matching MA `.10` as app `1648785`/`d5ead72`, preserving every `.9` overlay; native amd64/arm64 CI `48261125966` passed after exact `.9` test-fixture alignment.
- Reconciled live voice-snooze code into source without reading its private configuration; passed all 465 project tests and focused lint. Verified completed HA+MA backup `41279b7a` and code-only rollback copy `/data/v2/cache/opencode/household_alarms-before-sleep-aware-20261209T082554Z`.
- The supported app-store refresh was unauthorized, so left MA `.9` running and live HA files untouched. Left manual store refresh, the approved `.10` update/app restart and HA staging pending; issued no Core restart or live feature test.

## 2026-12-09 — MA updated and HA staged for the user's restart
- Installed the approved MA `.10` update once after the user's manual store refresh; verified Supervisor reported started/.10 and the bedroom MA entity reconnected idle. Did not retry the missing update-progress job or stale HA update metadata.
- Preserved the live webhook dependency as source `5159a26`; passed 466 tests. Staged the five changed HA files and verified all 20 runtime code/manifest files against source, with voice snooze preserved, successful compilation/JSON checks and valid HA configuration.
- Left Core restart to the user, with new HA runtime activation/visual and physical acceptance pending. Changed no alarm settings/YAML/private snooze config and triggered no audio or notification-feature test; left unrelated Plex Connect startup errors alone.
