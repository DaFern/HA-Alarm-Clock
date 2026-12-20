"""Selected-song alarms using a versioned, ownership-checked MA companion API."""

from __future__ import annotations

import asyncio
import re
import time
import uuid

from homeassistant.util import dt as dt_util

from .assistants import resolve_assistant
from .ma_audio import resolve_client, resolve_server_id
from .model import AlarmError, morning_message_due, volume

PROTOCOL = 2
FEATURES = {
    "selected_track", "speech_delay", "music_only", "preserve_queue",
    "restore_playback", "queue_mode_lease",
    "stalled_playback_recovery",
}
STALLED_ERROR = "Alarm playback is still stalled at zero after recovery. Check Music Assistant and the speaker; no further playback retries will be made for this ring."
RECOVERY_ERROR = "Alarm playback stalled at zero and recovery was not confirmed. Check Music Assistant and the speaker; no further playback retries will be made for this ring."


class CommandFailure(AlarmError):
    """Keep a safe category, never the upstream error text."""

    def __init__(self, reason):
        super().__init__("Music Assistant did not confirm the operation. Check Music Assistant and the speaker before trying playback again.")
        self.reason = reason


async def command(client, name, *, timeout=90, **data):
    """Never expose upstream exceptions containing credentials or private speech."""
    try:
        async with asyncio.timeout(timeout):
            return await client.send_command(name, **data)
    except asyncio.CancelledError:
        raise
    except TimeoutError:
        raise CommandFailure("timeout") from None
    except OSError:
        raise CommandFailure("connection lost") from None
    except Exception:
        raise CommandFailure("command failed") from None


async def capabilities(client, queue_id):
    result = await command(client, "player_queues/alarm_capabilities", queue_id=queue_id, timeout=15)
    if not isinstance(result, dict) or result.get("protocol") != PROTOCOL or not FEATURES <= set(result.get("features", [])):
        raise AlarmError("This version of Music Assistant does not support music alarms. Update Music Assistant.")
    modes = result.get("queue_modes")
    if (not isinstance(modes, dict)
            or not isinstance(modes.get("repeat_mode"), str)
            or (modes.get("autoplay_override") is not None
                and type(modes.get("autoplay_override")) is not bool)
            or type(modes.get("autoplay_enabled")) is not bool):
        raise AlarmError("Music Assistant could not confirm the queue's Repeat and Autoplay settings. Check Music Assistant before trying again.")
    return result


def require_ramp(alarm, ready):
    if alarm.get("music_ramp_enabled") and "volume_ramp" not in ready.get("features", []):
        raise AlarmError("This version of Music Assistant does not support timed volume increases. Update Music Assistant or turn off the volume ramp.")


def require_sleep_replay(alarm, ready):
    if alarm["bedtime_entity"] and "sleep_aware_replay" not in ready.get("features", []):
        raise AlarmError("Update Music Assistant to support speaker Stop replay for alarms with a sleep switch.")


class MusicVolumeRamp:
    """One ring's timer: no elapsed-time catch-up and no media commands.

    The companion checks the exact playback owner and detects manual volume
    changes before each write. A failed write suspends this ring, not its music.
    """

    def __init__(self, alarm, client, queue_id, run_id, *, clock=time.monotonic, suspended=False):
        self.alarm, self.client, self.queue_id, self.run_id = alarm, client, queue_id, run_id
        self.clock = clock
        self.suspended = suspended
        self.level = None
        self.next_at = clock() + alarm["music_ramp_seconds"]

    async def tick(self):
        if not self.alarm.get("music_ramp_enabled"):
            return None
        try:
            # Keep observing even after suspension, so further manual changes
            # remain authoritative across natural song repeats and cleanup.
            status = await command(self.client, "player_queues/alarm_volume",
                queue_id=self.queue_id, run_id=self.run_id, timeout=15)
            if not isinstance(status, dict) or status.get("protocol") != PROTOCOL or not status.get("owned"):
                raise AlarmError("Music volume ownership was not confirmed")
            level = status.get("volume_level")
            if type(status.get("suspended")) is not bool or status["suspended"] or type(level) is not int or not 0 <= level <= 100:
                self.suspended = True
                return "Music volume changed or is unavailable; automatic increases are paused for this ring."
            self.level = level
            if self.suspended:
                return None
            if status.get("state") != "playing":
                self.next_at = self.clock() + self.alarm["music_ramp_seconds"]
                return None
            now = self.clock()
            if now < self.next_at or level >= self.alarm["max_volume"]:
                return None
            target = min(self.alarm["max_volume"], level + self.alarm["music_ramp_step"])
            result = await command(self.client, "player_queues/alarm_volume", queue_id=self.queue_id,
                run_id=self.run_id, volume_level=target, timeout=15)
            if (not isinstance(result, dict) or result.get("protocol") != PROTOCOL or not result.get("owned")
                    or result.get("suspended") or result.get("volume_level") != target):
                raise AlarmError("Music volume increase was not confirmed")
            self.level = target
            self.next_at = self.clock() + self.alarm["music_ramp_seconds"]
        except asyncio.CancelledError:
            raise
        except Exception:
            self.suspended = True
            return "Music volume increase was not confirmed; further increases are paused for this ring. Music was not restarted."
        return None


async def search_tracks(hass, speaker, query, *, resolver=resolve_client, server_resolver=resolve_server_id):
    """Search the selected speaker's library; tolerate terms in any order."""
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 100:
        raise AlarmError("Enter between one and 100 characters to search for a song")
    client, queue_id = resolver(hass, speaker)
    server_id = server_resolver(hass, speaker)
    await capabilities(client, queue_id)
    query = query.strip()
    terms = list(dict.fromkeys(re.findall(r"[^\W_]+", query.casefold())))[:6]

    async def search_rows(search):
        rows = await command(
            client, "music/tracks/library_items",
            search=search, limit=20, offset=0, timeout=15,
        )
        if isinstance(rows, dict):
            rows = rows.get("items", [])
        if not isinstance(rows, list):
            raise AlarmError("Music Assistant returned an invalid song list")
        return rows[:20]

    rows = await search_rows(query)

    def row_terms(row):
        artists = row.get("artists", [])
        artist_names = [
            str(item.get("name", "")) for item in artists[:3]
            if isinstance(item, dict)
        ] if isinstance(artists, list) else []
        return set(re.findall(
            r"[^\W_]+", " ".join([str(row.get("name", "")), *artist_names]).casefold()
        ))

    # Some MA search providers treat a multi-word query like an exact phrase.
    # Only fan out when the phrase search did not return an all-term match.
    if terms and not any(all(term in row_terms(row) for term in terms) for row in rows if isinstance(row, dict)):
        token_rows = await asyncio.gather(*(search_rows(term) for term in terms))
        rows = [*rows, *(row for group in token_rows for row in group)]

    unique_rows = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        uri = str(row.get("uri", ""))
        if re.fullmatch(r"library://track/[0-9]{1,20}", uri):
            unique_rows.setdefault(uri, row)

    rows = sorted(
        unique_rows.values(),
        key=lambda row: (
            -sum(term in row_terms(row) for term in terms),
            str(row.get("name", "")).casefold(),
        ),
    )
    result = []
    for row in rows[:20]:
        artists_data = row.get("artists", [])
        artists = ", ".join(
            str(item.get("name", ""))[:100] for item in artists_data[:3]
            if isinstance(item, dict)
        ) if isinstance(artists_data, list) else ""
        name = str(row.get("name", "Song"))[:200]
        result.append({"uri": row["uri"], "name": (name + (" — " + artists if artists else ""))[:300]})
    if server_resolver(hass, speaker) != server_id:
        raise AlarmError("The Music Assistant connection changed while searching. Search again")
    return {"server_id": server_id, "tracks": result}


class AlarmMusic:
    """One persisted alarm delivery, held until cancellation or external takeover.

    The start id is saved before dispatch. Following an unclean restart it may
    only reattach to that exact owned session, never submit a replacement start.
    """

    def __init__(self, manager, alarm, run, *, resolver=resolve_client, server_resolver=resolve_server_id):
        self.manager = manager
        self.alarm = alarm
        self.run = run
        self.resolver = resolver
        self.server_resolver = server_resolver
        self.client = None
        self.queue_id = None
        self.attempt = run.get("music_attempt")
        self.submitted = bool(self.attempt)
        self.takeover = False

    async def control(self, action, **extra):
        result = await command(self.client, "player_queues/alarm_control", queue_id=self.queue_id,
                               run_id=self.attempt, action=action,
                               queue_modes=self.run.get("music_queue_modes"), timeout=15, **extra)
        if not isinstance(result, dict) or result.get("protocol") != PROTOCOL or type(result.get("owned")) is not bool:
            raise AlarmError("Music Assistant returned an incompatible alarm-control response")
        return result

    async def restore_queue_modes(self):
        """Restore settings after takeover without issuing any playback command."""
        result = await command(self.client, "player_queues/alarm_control", queue_id=self.queue_id,
            run_id=self.attempt, action="restore_modes",
            queue_modes=self.run.get("music_queue_modes"), timeout=15)
        if (not isinstance(result, dict) or result.get("protocol") != PROTOCOL
                or type(result.get("owned")) is not bool or result["owned"]):
            raise AlarmError("Music Assistant could not safely restore the alarm queue settings")

    async def _recover_stalled(self, state):
        """Persist one attempt per ring before sending an ownership-checked retry."""
        async with self.manager.lock:
            if (self.manager.closed or self.manager.runs.get(self.alarm["id"]) is not self.run
                    or self.run.get("status") != "ringing"
                    or self.run.get("music_attempt") != self.attempt
                    or self.run.get("music_blocked")):
                return
            if self.server_resolver(self.manager.hass, self.alarm["speaker"]) != self.alarm["music_server"]:
                raise AlarmError("The Music Assistant connection changed; alarm recovery was not attempted")
            if (state.get("recovery_attempted") is True
                    or self.run.get("music_recovery_attempt") == self.attempt):
                raise AlarmError(STALLED_ERROR)
            previous = dict(self.run)
            self.run["music_recovery_attempt"] = self.attempt
            try:
                await self.manager._save()
            except BaseException:
                self.run.clear()
                self.run.update(previous)
                raise
        # Snooze/Dismiss may have run during the save. No awaits separate this
        # final local guard and dispatch; MA rechecks run/session ownership too.
        if self.manager.closed or self.run.get("status") != "ringing":
            return
        if self.server_resolver(self.manager.hass, self.alarm["speaker"]) != self.alarm["music_server"]:
            raise AlarmError("The Music Assistant connection changed; alarm recovery was not attempted")
        try:
            await self.control("recover")
        except AlarmError:
            raise AlarmError(RECOVERY_ERROR) from None

    async def _persist(self, *, expected_stop=None, **fields):
        async with self.manager.lock:
            if expected_stop and (self.manager.runs.get(self.alarm["id"]) is not self.run
                    or (self.run.get("music_attempt"), self.run["status"]) != expected_stop):
                return False
            if self.manager.runs.get(self.alarm["id"]) is not self.run:
                raise AlarmError("This alarm run was replaced")
            previous = dict(self.run)
            self.run.update(fields)
            try:
                await self.manager._save()
            except BaseException:
                self.run.clear()
                self.run.update(previous)
                raise
            return True

    async def _replay_stopped(self, state):
        """One music-only dispatch per exact Stop; keep the occurrence and speech budget."""
        sequence = state.get("stop_sequence", 0)
        if type(sequence) is not int or sequence < 0:
            raise AlarmError("Music Assistant could not identify the speaker Stop; alarm replay was not attempted.")
        identity = f"{self.attempt}:{sequence}"
        async with self.manager.lock:
            if (self.manager.closed or self.manager.runs.get(self.alarm["id"]) is not self.run
                    or self.run.get("status") != "ringing"
                    or self.run.get("music_attempt") != self.attempt
                    or self.run.get("music_blocked") or not self.manager.asleep(self.alarm)):
                return False
            if self.server_resolver(self.manager.hass, self.alarm["speaker"]) != self.alarm["music_server"]:
                raise AlarmError("The Music Assistant connection changed; alarm replay was not attempted.")
            if self.run.get("music_replay_stop") == identity:
                raise AlarmError("Alarm replay after speaker Stop was not confirmed. Check the speaker; this Stop will not be retried.")
            previous = dict(self.run)
            self.run["music_replay_stop"] = identity
            try:
                await self.manager._save()
            except BaseException:
                self.run.clear()
                self.run.update(previous)
                raise
        if (self.manager.closed or self.manager.runs.get(self.alarm["id"]) is not self.run
                or self.run.get("status") != "ringing" or self.run.get("music_blocked")
                or self.run.get("music_attempt") != self.attempt or not self.manager.asleep(self.alarm)):
            return False
        if self.server_resolver(self.manager.hass, self.alarm["speaker"]) != self.alarm["music_server"]:
            raise AlarmError("The Music Assistant connection changed; alarm replay was not attempted.")
        result = await self.control("replay", stop_sequence=sequence)
        if not result["owned"] or result.get("replayed") is not True:
            raise AlarmError("Alarm replay after speaker Stop was not confirmed. Other playback was left alone; check the speaker.")
        return True

    def check_idle(self):
        """Guard recovery against changed routing and other playback."""
        speaker = self.alarm["speaker"]
        state = self.manager.hass.states.get(speaker)
        if (self.manager.closed or self.manager.runs.get(self.alarm["id"]) is not self.run
                or self.run["status"] != "ringing" or self.run.get("music_blocked")
                or not state or state.state != "idle"
                or set(state.attributes.get("group_members") or ()) - {speaker}
                or self.server_resolver(self.manager.hass, speaker) != self.alarm["music_server"]
                or self.resolver(self.manager.hass, speaker)[1] != self.queue_id):
            raise AlarmError("Alarm recovery needs an idle, unchanged speaker.")

    async def play(self):
        self.client, self.queue_id = self.resolver(self.manager.hass, self.alarm["speaker"])
        if self.server_resolver(self.manager.hass, self.alarm["speaker"]) != self.alarm["music_server"]:
            await self._persist(music_blocked=True)
            raise AlarmError("The Music Assistant connection changed. Reselect this alarm's song before enabling music")
        if self.run.get("music_blocked"):
            raise AlarmError("Music playback needs attention. Dismiss this run and check the speaker before trying again")
        try:
            if not self.submitted:
                ready = await capabilities(self.client, self.queue_id)
                recovery = self.run.get("music_recovery_release")
                if recovery and "guarded_snooze" not in ready["features"]:
                    await self._persist(music_blocked=True)
                    raise AlarmError("Music Assistant cannot verify playback after a snooze retry. Check the speaker.")
                require_ramp(self.alarm, ready)
                require_sleep_replay(self.alarm, ready)
                if ready.get("ready") is not True:
                    raise AlarmError("; ".join(ready.get("reasons", [])) or "The music speaker is not ready")
                await self._persist(music_queue_modes=ready["queue_modes"])
                message, engine, pipeline = "", "", None
                wants_speech = morning_message_due(self.alarm, self.run) and bool(
                    self.alarm["assistant_id"] or self.alarm["briefing_enabled"])
                if wants_speech:
                    # Save before generation too: cancellation/restart never repeats speech.
                    await self._persist(briefing_attempted=True, briefing_snooze=self.run.get("snoozes", 0))
                    try:
                        pipeline = resolve_assistant(self.manager.hass, self.alarm["assistant_id"], voice=True)
                        engines = [item for item in ready.get("engines", []) if item.get("entity_id") == pipeline.tts_engine]
                        if len(engines) != 1:
                            raise AlarmError("The assistant's exact HA voice is unavailable or ambiguous in Music Assistant")
                        engine = engines[0]["uid"]
                        try:
                            message = await self.manager.async_briefing(self.alarm, pipeline)
                        except Exception:
                            message = f"Good morning, {self.alarm['person'] or self.alarm['name']}. It is time to get up."
                    except AlarmError as err:
                        self.manager.warnings[f"assistant:{self.alarm['id']}"] = str(err)
                        pipeline = None
                self.attempt = str(uuid.uuid4())
                if (self.manager.closed or self.run["status"] != "ringing"
                        or self.manager.runs.get(self.alarm["id"]) is not self.run
                        or (recovery and self.run["date"] != dt_util.now().date().isoformat())):
                    return
                if self.server_resolver(self.manager.hass, self.alarm["speaker"]) != self.alarm["music_server"]:
                    await self._persist(music_blocked=True)
                    raise AlarmError("The Music Assistant connection changed during message preparation; playback was not started")
                await self._persist(music_attempt=self.attempt, music_recovery_release=None)
                if self.alarm.get("music_ramp_enabled"):
                    await self._persist(music_ramp_suspended=False)
                    self.manager.warnings.pop(f"volume:{self.alarm['id']}", None)
                # Once persisted, even a timeout/cancellation is an uncertain dispatch.
                if (self.manager.closed or self.run["status"] != "ringing"
                        or self.manager.runs.get(self.alarm["id"]) is not self.run
                        or self.run.get("music_attempt") != self.attempt):
                    return
                self.submitted = True
                request = dict(queue_id=self.queue_id, track_uri=self.alarm["music_track"], message=message,
                    tts_engine=engine, language=pipeline.tts_language if pipeline else None,
                    voice=pipeline.tts_voice if pipeline else None, music_gain=self.alarm["music_gain"] / 100,
                    speech_delay=self.alarm["speech_delay"],
                    queue_modes=self.run["music_queue_modes"],
                    volume_level=round(volume(self.alarm, 0 if self.alarm.get("music_ramp_enabled") else self.run["cycles"], self.run.get("escalated", False)) * 100))
                options = {"snooze_release": recovery} if recovery else {}
                for retry in (False, True):
                    result = await command(self.client, "player_queues/alarm_start",
                        run_id=self.attempt, **request, **options)
                    if not isinstance(result, dict) or result.get("protocol") != PROTOCOL:
                        raise AlarmError("Music Assistant did not confirm the alarm start")
                    if result.get("status") == "playing":
                        break
                    if (result.get("status") != "not_started" or result.get("run_id") != self.attempt
                            or result.get("released") is not True or result.get("idle") is not True
                            or result.get("reason") not in ("library_missing", "library_unavailable",
                                "item_unavailable", "source_denied", "stream_unavailable", "audio_error")):
                        raise AlarmError("Music Assistant did not confirm the alarm start")
                    self.check_idle()
                    if retry:
                        if not await self._persist(expected_stop=(self.attempt, "ringing"),
                                music_attempt=None, music_queue_modes=None, music_fallback=True,
                                music_failure=result["reason"], music_fallback_queue=self.queue_id, error=""):
                            return
                        self.submitted = False
                        self.manager.changed()
                        return
                    # Keep the released ID persisted during the delay. A crash can
                    # only reattach, never submit another unbudgeted start.
                    await asyncio.sleep(5)
                    self.check_idle()
                    fresh = str(uuid.uuid4())
                    if not await self._persist(expected_stop=(self.attempt, "ringing"),
                            music_attempt=fresh, music_failure=result["reason"]):
                        return
                    self.attempt = fresh
                    self.check_idle()
                    options = {"idle_only": True}
                await self._persist(error="", cycles=self.run["cycles"] + 1)
                self.manager.changed()
            elif self.alarm.get("music_ramp_enabled") or self.alarm["bedtime_entity"]:
                ready = await capabilities(self.client, self.queue_id)
                require_ramp(self.alarm, ready)
                require_sleep_replay(self.alarm, ready)
            ramp = MusicVolumeRamp(self.alarm, self.client, self.queue_id, self.attempt,
                suspended=self.run.get("music_ramp_suspended", False))
            while True:
                state = await self.control("status")
                if state.get("command_pending") is True:
                    # Stop/Pause is in flight after ownership was cleared. Do not
                    # turn that intermediate state into a permanent takeover block.
                    await asyncio.sleep(2)
                    continue
                speaker = self.manager.hass.states.get(self.alarm["speaker"])
                confirmed_pause = state["owned"] and state.get("state") == "paused" and speaker and speaker.state == "paused"
                passive_voice_pause = confirmed_pause and self.alarm["speaker"] in getattr(self.manager, "voice_snooze_speakers", ())
                if ((state.get("dismiss_requested") is True or (confirmed_pause and not passive_voice_pause))
                        and self.server_resolver(self.manager.hass, self.alarm["speaker"]) == self.alarm["music_server"]):
                    # Explicit run-scoped companion intent survives ownership
                    # release. The legacy pause path still requires ownership
                    # plus HA's paused state; idle/offline alone is never intent.
                    dismissed = await self.manager.async_action(self.alarm["id"], "dismiss",
                        expected_music_run=(self.run, self.attempt))
                    if dismissed:
                        # async_action already performed guarded stop/restoration.
                        # Even an uncertain stop must not be blindly retried here.
                        self.submitted = False
                        if not self.run.get("music_attempt"):
                            await self._persist(error="", music_blocked=False)
                        self.manager.changed()
                        return
                    if not await self._replay_stopped(state):
                        return
                    await asyncio.sleep(2)
                    continue
                if not state["owned"]:
                    self.takeover = True
                    await self._persist(music_blocked=True, error="Music playback changed elsewhere. Other audio was left alone; dismiss this alarm to finish.")
                    await self.restore_queue_modes()
                    return
                if passive_voice_pause:
                    await asyncio.sleep(2)
                    continue
                warning = await ramp.tick()
                if ramp.suspended and not self.run.get("music_ramp_suspended"):
                    await self._persist(music_ramp_suspended=True)
                if warning and self.manager.warnings.get(f"volume:{self.alarm['id']}") != warning:
                    self.manager.warnings[f"volume:{self.alarm['id']}"] = warning
                    self.manager.changed()
                if state.get("stalled") is True:
                    await self._recover_stalled(state)
                elif state.get("state") == "idle":
                    # MA checks ownership again under its queue lock. Speech is not rearmed.
                    restarted = await self.control("restart")
                    if not restarted["owned"]:
                        raise AlarmError("The alarm no longer owns the music queue")
                await asyncio.sleep(2)
        except asyncio.CancelledError:
            raise
        except Exception:
            if self.submitted:
                await self._persist(music_blocked=True)
            raise
        finally:
            if self.submitted and not self.takeover:
                await self.stop()

    async def stop(self):
        """Retry only this snooze's idempotent release, never a generic player stop."""
        phase = self.run["status"]
        expected = (self.attempt, phase)
        snooze = phase == "snoozed"
        if not self.attempt:
            return
        for index, delay in enumerate((0, 1, 3) if snooze else (0,)):
            if delay:
                await asyncio.sleep(delay)
            if (self.manager.runs.get(self.alarm["id"]) is not self.run
                    or (self.run.get("music_attempt"), self.run["status"]) != expected
                    or (index and (self.manager.closed or self.run["date"] != dt_util.now().date().isoformat()))):
                return
            retry = False
            try:
                if self.client is None or index:
                    client, queue = self.resolver(self.manager.hass, self.alarm["speaker"])
                    if self.queue_id is not None and self.queue_id != queue:
                        reason = "queue changed"
                        break
                    self.client, self.queue_id = client, queue
                if self.server_resolver(self.manager.hass, self.alarm["speaker"]) != self.alarm["music_server"]:
                    reason = "server changed"
                    break
            except Exception:
                reason, retry = "connection unavailable or changed", True
            else:
                try:
                    stopped = await self.control("snooze" if snooze else "stop")
                except CommandFailure as err:
                    reason, retry = err.reason, True
                except AlarmError:
                    reason = "invalid response"
                else:
                    if stopped.get("command_pending"):
                        reason, retry = "speaker command pending", True
                    elif stopped.get("restoration_failed"):
                        reason = "restoration failed"
                    elif not stopped["owned"] and (snooze or stopped.get("released") is not True):
                        reason = "ownership lost"
                    elif snooze and index and stopped.get("guarded_snooze") is not True:
                        reason = "safe re-ring unavailable"
                    else:
                        fields = {"music_attempt": None, "music_queue_modes": None}
                        if snooze and (not self.run.get("music_blocked") or self.run.get("music_stop_pending")):
                            fields.update(error="", music_stop_reason=None, music_blocked=False, music_stop_pending=False,
                                          music_stop_recovered_from=self.run.get("music_stop_reason"),
                                          music_recovery_release=self.attempt if index or stopped.get("paused_release") else None)
                        await self._persist(expected_stop=expected, **fields)
                        return
            if not retry or index == 2 or not snooze:
                break
            if not self.run.get("music_blocked") or self.run.get("music_stop_pending"):
                if not await self._persist(expected_stop=expected, music_blocked=True, music_stop_pending=True,
                                           music_stop_reason=reason, error="Checking whether Music Assistant stopped the alarm."):
                    return
                self.manager.changed()
        await self._persist(expected_stop=expected, music_blocked=True, music_stop_pending=False, music_stop_reason=reason,
            error=f"Music Assistant could not confirm the stop ({reason}). Check the speaker manually before relying on this alarm.")
