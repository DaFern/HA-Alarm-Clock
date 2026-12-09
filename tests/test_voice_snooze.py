"""Preserve the live-only speaker snooze adapter without webhooks or credentials."""

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import patch

import test_alarms as fixture


class SpeakerSnoozeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = fixture.FakeHass()
        self.manager = fixture.AlarmManager(self.hass)
        self.now = datetime(2026, 12, 9, 7, tzinfo=timezone.utc)
        self.clock = patch.object(fixture.manager_module.dt_util, "now", return_value=self.now)
        self.clock.start()
        self.alarm = fixture.model.validate(fixture.config(enabled=True, snooze_minutes=2,
            bedtime_entity="input_boolean.sleep", notify_enabled=False))
        self.manager.alarms[self.alarm["id"]] = self.alarm
        self.run = fixture.run_at(self.now)
        self.run["next_ring"] = (self.now + timedelta(seconds=60)).isoformat()
        self.manager.runs[self.alarm["id"]] = self.run
        self.hass.states.set("input_boolean.sleep", "on")

    async def asyncTearDown(self):
        self.manager.store.fail = False
        self.clock.stop()
        await self.manager.async_shutdown()

    async def test_voice_snooze_keeps_five_minutes_and_does_not_change_sleep_helper(self):
        self.assertTrue(await self.manager.async_snooze_speaker(self.alarm["speaker"]))
        self.assertEqual(self.run["status"], "snoozed")
        self.assertEqual(datetime.fromisoformat(self.run["next_ring"]), self.now + timedelta(minutes=5))
        self.assertEqual(self.run["snoozes"], 1)
        self.assertEqual(self.hass.states.get("input_boolean.sleep").state, "on")
        self.assertFalse(self.hass.services.calls)

    async def test_invalid_speaker_or_no_ringing_match_does_not_change_a_run(self):
        before = deepcopy(self.run)
        for speaker in (None, "Bedroom Speaker", "switch.sleep", "media_player.other"):
            with self.subTest(speaker=speaker), self.assertRaises(fixture.model.AlarmError):
                await self.manager.async_snooze_speaker(speaker)
        self.assertEqual(self.run, before)
        self.assertIsNone(self.manager.store.data)

    async def test_ambiguous_speaker_runs_are_rejected_not_guessed(self):
        other = fixture.model.validate(fixture.config(enabled=True, name="Other"))
        self.manager.alarms[other["id"]] = other
        self.manager.runs[other["id"]] = fixture.run_at(self.now)
        before = deepcopy(self.manager.runs)
        with self.assertRaisesRegex(fixture.model.AlarmError, "Exactly one"):
            await self.manager.async_snooze_speaker(self.alarm["speaker"])
        self.assertEqual(self.manager.runs, before)

    async def test_disabled_stale_blocked_escalated_or_exhausted_runs_cannot_voice_snooze(self):
        cases = (
            ({"enabled": False}, {}),
            ({"snooze_enabled": False}, {}),
            ({}, {"started": (self.now - timedelta(days=1)).isoformat()}),
            ({}, {"music_blocked": True}),
            ({}, {"escalated": True}),
            ({}, {"snoozes": self.alarm["max_snoozes"]}),
            ({}, {"next_ring": (self.now - timedelta(seconds=61)).isoformat()}),
        )
        original_alarm, original_run = deepcopy(self.alarm), deepcopy(self.run)
        for alarm_fields, run_fields in cases:
            self.alarm.clear()
            self.alarm.update(original_alarm, **alarm_fields)
            self.run.clear()
            self.run.update(original_run, **run_fields)
            before = deepcopy(self.run)
            with self.subTest(alarm=alarm_fields, run=run_fields), self.assertRaises(fixture.model.AlarmError):
                await self.manager.async_snooze_speaker(self.alarm["speaker"])
            self.assertEqual(self.run, before)
        self.assertFalse(self.hass.services.calls)

    async def test_voice_snooze_keeps_the_saved_get_up_deadline(self):
        self.alarm["deadline"] = "07:03"
        await self.manager.async_snooze_speaker(self.alarm["speaker"])
        self.assertEqual(datetime.fromisoformat(self.run["next_ring"]), self.now.replace(minute=3))

    async def test_voice_snooze_selects_again_after_waiting_for_manager_lock(self):
        async with self.manager.lock:
            task = asyncio.create_task(self.manager.async_snooze_speaker(self.alarm["speaker"]))
            await asyncio.sleep(0)
            self.run["status"] = "snoozed"
        with self.assertRaises(fixture.model.AlarmError):
            await task
        self.assertEqual(self.run["snoozes"], 0)
        self.assertFalse(self.hass.services.calls)

    async def test_voice_snooze_storage_failure_rolls_back_before_any_device_action(self):
        before = deepcopy(self.run)
        self.manager.store.fail = True
        with self.assertRaises(OSError):
            await self.manager.async_snooze_speaker(self.alarm["speaker"])
        self.assertEqual(self.manager.runs[self.alarm["id"]], before)
        self.assertFalse(self.hass.services.calls)

    async def test_voice_speaker_argument_cannot_be_reused_as_a_dismiss_bypass(self):
        before = deepcopy(self.run)
        with self.assertRaises(fixture.model.AlarmError):
            await self.manager.async_action(None, "dismiss", voice_speaker=self.alarm["speaker"])
        self.assertEqual(self.run, before)

    async def test_voice_receiver_keeps_its_explicit_webhook_dependency(self):
        manifest = json.loads((fixture.ROOT / "manifest.json").read_text())
        self.assertIn("webhook", manifest["dependencies"])


if __name__ == "__main__":
    unittest.main()
