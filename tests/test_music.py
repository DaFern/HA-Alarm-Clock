"""Offline scheduled-music tests; no authenticated server or real speaker."""

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_alarms as fixture

music = fixture.load('music')


class MusicSettingsTests(unittest.TestCase):
    def test_ramp_is_opt_in_and_bounds_are_strict(self):
        legacy = fixture.config()
        for key in ('music_ramp_enabled', 'music_ramp_step', 'music_ramp_seconds'):
            legacy.pop(key)
        result = fixture.model.validate(legacy)
        self.assertFalse(result['music_ramp_enabled'])
        self.assertEqual(result['volume_step'], legacy['volume_step'])
        self.assertEqual(result['repeat_seconds'], legacy['repeat_seconds'])
        for fields in ({'music_ramp_enabled': 1}, {'music_ramp_step': True},
                {'music_ramp_step': 0}, {'music_ramp_step': 26},
                {'music_ramp_seconds': 29}, {'music_ramp_seconds': 301},
                {'music_ramp_seconds': 30.5}):
            with self.subTest(fields=fields), self.assertRaises(fixture.model.AlarmError):
                fixture.model.validate(fixture.config(**fields))

    def test_legacy_alarm_keeps_schedule_speaker_and_music_off(self):
        old = fixture.config()
        for key in ('music_enabled', 'music_track', 'music_track_name', 'music_server', 'music_gain', 'speech_delay'):
            old.pop(key)
        result = fixture.model.validate(old)
        self.assertFalse(result['music_enabled'])
        self.assertEqual(result['speaker'], old['speaker'])
        self.assertEqual(result['weekdays'], old['weekdays'])
        self.assertEqual(result['speech_delay'], 0)

    def test_settings_bounds_and_selected_song(self):
        for fields in ({'music_enabled': 'yes'}, {'music_enabled': True},
                {'music_track': 'https://example.invalid/song'}, {'music_track': 'library://track/١'},
                {'speech_delay': True}, {'speech_delay': 121}, {'speech_delay': -1},
                {'music_gain': 0}, {'music_gain': 31}, {'music_gain': float('nan')},
                {'music_track_name': 'x' * 301}):
            with self.subTest(fields=fields), self.assertRaises(fixture.model.AlarmError):
                fixture.model.validate(fixture.config(**fields))
        result = fixture.model.validate(fixture.config(music_enabled=True,
            music_track='library://track/42', music_server='ma-server', speech_delay=120))
        self.assertEqual(result['music_track'], 'library://track/42')


class VolumeRampTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.alarm = fixture.model.validate(fixture.config(music_ramp_enabled=True,
            music_ramp_step=5, music_ramp_seconds=30, start_volume=20, max_volume=32))
        self.now = 0
        self.level = 20
        self.calls = []
        self.state = 'playing'
        self.owned = True
        self.manual = False
        self.fail_write = False
        self.client = types.SimpleNamespace(send_command=self.command)
        self.ramp = music.MusicVolumeRamp(self.alarm, self.client, 'Kitchen', 'run', clock=lambda: self.now)

    async def command(self, name, **data):
        self.assertEqual(name, 'player_queues/alarm_volume')
        self.assertEqual(data['run_id'], 'run')
        self.calls.append(data)
        if 'volume_level' in data:
            if self.fail_write:
                raise TimeoutError('private audio URL')
            if self.owned and not self.manual:
                self.level = data['volume_level']
        return {'protocol': 2, 'owned': self.owned, 'state': self.state,
                'volume_level': self.level, 'suspended': self.manual}

    def writes(self):
        return [call['volume_level'] for call in self.calls if 'volume_level' in call]

    async def test_intervals_percentage_points_and_cap_without_media_calls(self):
        await self.ramp.tick()
        self.now = 29.99
        await self.ramp.tick()
        self.assertFalse(self.writes())
        for now, expected in ((30, [25]), (59, [25]), (60, [25, 30]),
                (90, [25, 30, 32]), (120, [25, 30, 32])):
            self.now = now
            self.assertIsNone(await self.ramp.tick())
            self.assertEqual(self.writes(), expected)

    async def test_delayed_tick_never_bursts_or_catches_up(self):
        self.now = 600
        await self.ramp.tick()
        await self.ramp.tick()
        self.assertEqual(self.writes(), [25])
        self.now = 629
        await self.ramp.tick()
        self.assertEqual(self.writes(), [25])
        self.now = 630
        await self.ramp.tick()
        self.assertEqual(self.writes(), [25, 30])

    async def test_reattach_starts_a_fresh_interval_at_current_volume(self):
        self.now, self.level = 600, 30
        self.ramp = music.MusicVolumeRamp(self.alarm, self.client, 'Kitchen', 'run', clock=lambda: self.now)
        await self.ramp.tick()
        self.assertFalse(self.writes())
        self.now = 630
        await self.ramp.tick()
        self.assertEqual(self.writes(), [32])

    async def test_manual_change_stops_increases_for_entire_ring(self):
        self.manual = True
        self.level = 12
        self.now = 30
        self.assertIn('paused', await self.ramp.tick())
        self.manual = False
        self.now = 120
        await self.ramp.tick()
        self.assertTrue(self.ramp.suspended)
        self.assertFalse(self.writes())

    async def test_unknown_or_foreign_playback_never_changes_volume(self):
        for level, owned in ((None, True), (True, True), (20, False)):
            self.ramp.suspended = False
            self.level, self.owned, self.now = level, owned, 30
            self.assertIsNotNone(await self.ramp.tick())
            self.assertFalse(self.writes())

    async def test_nonplaying_time_does_not_count_toward_next_increase(self):
        self.state, self.now = 'idle', 30
        await self.ramp.tick()
        self.state, self.now = 'playing', 31
        await self.ramp.tick()
        self.assertFalse(self.writes())
        self.now = 60
        await self.ramp.tick()
        self.assertEqual(self.writes(), [25])

    async def test_uncertain_write_suspends_without_retry_or_private_error(self):
        self.fail_write, self.now = True, 30
        warning = await self.ramp.tick()
        self.assertIn('not confirmed', warning)
        self.assertNotIn('private', warning)
        self.now = 60
        await self.ramp.tick()
        self.assertEqual(self.writes(), [25])

    async def test_persisted_suspension_does_not_resume_after_ha_restart(self):
        self.ramp = music.MusicVolumeRamp(self.alarm, self.client, 'Kitchen', 'run',
            clock=lambda: self.now, suspended=True)
        self.now = 90
        await self.ramp.tick()
        self.assertFalse(self.writes())

    async def test_disabled_ramp_never_calls_companion(self):
        self.alarm['music_ramp_enabled'] = False
        self.now = 60
        await self.ramp.tick()
        self.assertFalse(self.calls)

    async def test_cancellation_never_sends_later_increase(self):
        self.client.send_command = AsyncMock(side_effect=asyncio.CancelledError())
        with self.assertRaises(asyncio.CancelledError):
            await self.ramp.tick()
        self.assertEqual(self.client.send_command.await_count, 1)


class ScheduledMusicTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = fixture.FakeHass()
        self.manager = fixture.AlarmManager(self.hass)
        self.alarm = fixture.model.validate(fixture.config(music_enabled=True,
            music_track='library://track/42', music_server='ma-server', music_track_name='Selected song', speech_delay=7,
            assistant_id='assistant-test', briefing_enabled=True))
        self.manager.alarms[self.alarm['id']] = self.alarm
        self.run = fixture.run_at(datetime.now(timezone.utc))
        self.manager.runs[self.alarm['id']] = self.run
        self.calls = []
        self.search_responses = {}
        self.ready = True
        self.owned = True
        self.state = 'playing'
        self.start_error = False
        self.stop_error = False
        self.features = list(music.FEATURES)
        self.queue_modes = {
            'repeat_mode': 'all',
            'autoplay_override': None,
            'autoplay_enabled': True,
        }
        self.volume_level = 20
        self.manual_volume = False
        self.client = types.SimpleNamespace(send_command=self.command)
        self.resolver = lambda *args: (self.client, 'Kitchen')
        self.server_id = 'ma-server'
        self.server_resolver = lambda *args: self.server_id
        self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run, resolver=self.resolver, server_resolver=self.server_resolver)
        self.task = None

    async def asyncTearDown(self):
        self.stop_error = False
        if self.task and not self.task.done():
            self.task.cancel()
        if self.task:
            await asyncio.gather(self.task, return_exceptions=True)

    async def command(self, name, **kwargs):
        self.calls.append((name, deepcopy(kwargs)))
        if name.endswith('capabilities'):
            return {'protocol': 2, 'features': self.features, 'ready': self.ready,
                    'reasons': ['Queue is busy'] if not self.ready else [],
                    'queue_modes': deepcopy(self.queue_modes),
                    'engines': [{'entity_id': 'tts.piper', 'uid': 'ha/tts.piper'}]}
        if name.endswith('alarm_start'):
            self.assertEqual(self.manager.store.data['runs'][self.alarm['id']]['music_attempt'], kwargs['run_id'])
            self.assertEqual(self.manager.store.data['runs'][self.alarm['id']]['music_queue_modes'], self.queue_modes)
            self.assertEqual(kwargs['queue_modes'], self.queue_modes)
            self.assertTrue(self.manager.store.data['runs'][self.alarm['id']]['briefing_attempted'])
            if self.start_error:
                raise TimeoutError('private URL')
            self.volume_level = kwargs['volume_level']
            return {'protocol': 2, 'status': 'playing'}
        if name.endswith('alarm_volume'):
            self.volume_level = kwargs.get('volume_level', self.volume_level)
            return {'protocol': 2, 'owned': self.owned, 'state': self.state,
                    'suspended': self.manual_volume, 'volume_level': self.volume_level}
        if name.endswith('alarm_control'):
            if kwargs['action'] == 'stop' and self.stop_error:
                raise TimeoutError('private URL')
            if kwargs['action'] == 'restore_modes':
                return {'protocol': 2, 'owned': self.owned, 'restored_modes': not self.owned}
            if kwargs['action'] == 'restart':
                self.state = 'playing'
                self.volume_level = kwargs.get('volume_level', self.volume_level)
            return {'protocol': 2, 'owned': self.owned, 'state': self.state}
        if name == 'music/tracks/library_items':
            if kwargs['search'] in self.search_responses:
                return deepcopy(self.search_responses[kwargs['search']])
            return [{'uri': 'library://track/42', 'name': '<Song>', 'artists': [{'name': 'Artist'}], 'private': 'do not return'},
                    {'uri': 'https://example.invalid/song', 'name': 'Wrong'}]
        raise AssertionError(name)

    async def settle(self, condition):
        for _ in range(200):
            await asyncio.sleep(0)
            if condition():
                return
        self.fail('Worker did not settle')

    def count(self, suffix, action=None):
        return sum(name.endswith(suffix) and (action is None or args.get('action') == action)
                   for name, args in self.calls)

    async def start(self):
        self.task = asyncio.create_task(self.delivery.play())
        await self.settle(lambda: self.count('alarm_control', 'status') or self.task.done())

    async def test_selected_track_exact_voice_delay_and_persist_before_dispatch(self):
        await self.start()
        args = next(args for name, args in self.calls if name.endswith('alarm_start'))
        self.assertEqual(args['track_uri'], 'library://track/42')
        self.assertEqual(args['speech_delay'], 7)
        self.assertEqual(args['tts_engine'], 'ha/tts.piper')
        self.assertEqual(args['voice'], 'en_GB-alan-medium')
        self.assertEqual(args['music_gain'], .25)
        self.assertEqual(self.count('alarm_volume'), 0)

    def reject_starts(self, **overrides):
        self.hass.states.set(self.alarm['speaker'], volume_level=.2)

        async def reject(name, **data):
            result = await self.command(name, **data)
            if name.endswith('alarm_start'):
                return dict({'protocol': 2, 'status': 'not_started', 'released': True,
                             'reason': 'stream_unavailable', 'idle': True,
                             'run_id': data['run_id']}, **overrides)
            return result

        self.client.send_command = reject

    async def test_two_released_failures_switch_to_repeating_chime(self):
        self.reject_starts()
        self.manager.async_briefing = AsyncMock(return_value='Wake up')
        with patch.object(fixture.manager_module, 'AlarmMusic', return_value=self.delivery), \
                patch.object(self.manager, '_play_tone', new_callable=AsyncMock) as tone, \
                patch.object(music.asyncio, 'sleep', new_callable=AsyncMock) as delay:
            await self.manager._deliver(self.alarm['id'])
            await self.manager._deliver(self.alarm['id'])
        starts = [data for name, data in self.calls if name.endswith('alarm_start')]
        self.assertEqual(len(starts), 2)
        self.assertNotEqual(starts[0]['run_id'], starts[1]['run_id'])
        self.assertTrue(starts[1]['idle_only'])
        self.manager.async_briefing.assert_awaited_once()
        delay.assert_awaited_once_with(5)
        self.assertEqual([call.args[1] for call in tone.await_args_list], ['chime', 'chime'])
        self.assertEqual(self.run['cycles'], 2)
        self.assertIsNone(self.run['music_attempt'])
        self.assertFalse(self.count('alarm_control'))

    async def test_successful_retry_monitors_new_attempt_without_chime(self):
        self.reject_starts()
        sleep = asyncio.sleep
        async def resume(seconds):
            if seconds == 5:
                self.client.send_command = self.command
            await sleep(0)
        with patch.object(music.asyncio, 'sleep', resume):
            await self.start()
        self.assertEqual(self.count('alarm_start'), 2)
        self.assertEqual(self.run['cycles'], 1)
        self.assertFalse(self.run.get('music_fallback'))
        self.assertTrue(self.count('alarm_control', 'status'))

    async def test_wrong_release_id_never_authorizes_recovery(self):
        self.reject_starts(run_id='another-run')
        with self.assertRaises(fixture.model.AlarmError):
            await self.delivery.play()
        self.assertEqual(self.count('alarm_start'), 1)
        self.assertTrue(self.run['music_blocked'])
        self.assertFalse(self.run.get('music_fallback'))

    async def test_takeover_during_retry_delay_blocks_audio(self):
        self.reject_starts()
        async def takeover(seconds):
            self.hass.states.set(self.alarm['speaker'], 'playing')
        with patch.object(music.asyncio, 'sleep', takeover), self.assertRaises(fixture.model.AlarmError):
            await self.delivery.play()
        self.assertEqual(self.count('alarm_start'), 1)
        self.assertTrue(self.run['music_blocked'])
        self.assertFalse(self.run.get('music_fallback'))

    async def test_scheduled_repeated_snoozes_use_fresh_segments_and_optional_messages(self):
        for repeat in (False, True):
            with self.subTest(repeat=repeat):
                self.calls.clear()
                self.alarm['repeat_message_after_snooze'] = repeat
                self.run.clear()
                self.run.update(fixture.run_at(datetime.now(timezone.utc)))
                self.manager.async_briefing = AsyncMock(return_value='Configured morning message')
                for ordinal in range(3):
                    self.run.update(status='ringing', snoozes=ordinal)
                    self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
                        resolver=self.resolver, server_resolver=self.server_resolver)
                    await self.start()
                    self.assertEqual(self.count('alarm_start'), ordinal + 1)
                    self.run['status'] = 'snoozed'
                    self.task.cancel()
                    await asyncio.gather(self.task, return_exceptions=True)
                    self.assertIsNone(self.run.get('music_attempt'))
                starts = [args for name, args in self.calls if name.endswith('alarm_start')]
                self.assertEqual(len({s['run_id'] for s in starts}), 3)
                self.assertEqual([bool(s['message']) for s in starts],
                                 [True, repeat, repeat])
                self.assertEqual(self.count('alarm_control', 'snooze'), 3)
                self.assertEqual(self.manager.async_briefing.await_count, 3 if repeat else 1)

    async def test_sleep_switch_change_during_snooze_never_stops_restored_music(self):
        self.alarm.update(enabled=True, bedtime_entity='input_boolean.bedtime')
        self.run.update(status='snoozed', music_attempt=None)
        now = datetime.now(timezone.utc)
        self.run["next_ring"] = (now + timedelta(minutes=5)).isoformat()
        self.hass.states.set('input_boolean.bedtime', 'off', last_changed=now)
        before = list(self.calls)
        await self.manager._tick(now)
        self.assertEqual(self.run['status'], 'snoozed')
        self.assertEqual(self.calls, before)
        await self.manager._tick(now + timedelta(seconds=30))
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertEqual(self.calls, before)

    async def test_ramp_requires_feature_before_message_or_playback(self):
        self.alarm['music_ramp_enabled'] = True
        self.manager.async_briefing = AsyncMock()
        with self.assertRaisesRegex(fixture.model.AlarmError, 'Update Music Assistant'):
            await self.delivery.play()
        self.manager.async_briefing.assert_not_awaited()
        self.assertEqual(self.count('alarm_start'), 0)

    async def test_ramp_snooze_resume_uses_starting_volume_not_cycle_increment(self):
        self.alarm['music_ramp_enabled'] = True
        self.features.append('volume_ramp')
        self.run.update(cycles=3, briefing_attempted=True)
        await self.start()
        args = next(args for name, args in self.calls if name.endswith('alarm_start'))
        self.assertEqual(args['volume_level'], self.alarm['start_volume'])
        self.assertEqual(args['message'], '')

    async def test_ramp_deadline_still_starts_at_maximum(self):
        self.alarm['music_ramp_enabled'] = True
        self.features.append('volume_ramp')
        self.run['escalated'] = True
        await self.start()
        args = next(args for name, args in self.calls if name.endswith('alarm_start'))
        self.assertEqual(args['volume_level'], self.alarm['max_volume'])

    async def test_manual_ramp_suspension_is_persisted_without_stopping_song(self):
        self.alarm['music_ramp_enabled'] = True
        self.features.append('volume_ramp')
        self.manual_volume = True
        await self.start()
        await self.settle(lambda: self.run.get('music_ramp_suspended'))
        self.assertTrue(self.manager.store.data['runs'][self.alarm['id']]['music_ramp_suspended'])
        self.assertEqual(self.count('alarm_start'), 1)
        self.assertEqual(self.count('alarm_control', 'stop'), 0)
        self.assertIn('volume:' + self.alarm['id'], self.manager.warnings)

    async def test_saved_test_ramp_snooze_resets_start_and_timer_without_speech(self):
        tester = self.manager.music_tests
        tester.resolver = self.resolver
        self.alarm['music_ramp_enabled'] = True
        self.features.append('volume_ramp')
        self.manager.runs = {}
        now = [0]
        tester.clock = lambda: now[0]
        original_command = self.command
        async def test_command(name, **kwargs):
            if name.endswith('alarm_start'):
                self.calls.append((name, deepcopy(kwargs)))
                self.volume_level = kwargs['volume_level']
                return {'protocol': 2, 'status': 'playing'}
            return await original_command(name, **kwargs)
        self.client.send_command = test_command
        try:
            with patch.object(fixture.load('ma_audio'), 'resolve_server_id', self.server_resolver):
                await self.manager.async_test(self.alarm['id'], 'PLAY')
                await self.settle(lambda: tester.session['status'] == 'playing')
                now[0] = 30
                tester.event.set()
                await self.settle(lambda: any(name.endswith('alarm_volume') and 'volume_level' in args
                    for name, args in self.calls))
                self.assertEqual(self.volume_level, 25)
                await tester.async_action(tester.session['id'], 'snooze')
                await self.settle(lambda: tester.session['status'] == 'snoozed')
                before = len(self.calls)
                now[0] += tester.session['snooze_seconds']
                tester.event.set()
                await self.settle(lambda: tester.session['status'] == 'playing')
                restarted = next(args for name, args in self.calls[before:]
                    if name.endswith('alarm_start'))
                self.assertEqual(restarted['volume_level'], self.alarm['start_volume'])
                self.assertEqual(restarted['message'], '')
                starts = [args for name, args in self.calls if name.endswith('alarm_start')]
                self.assertNotEqual(starts[0]['run_id'], starts[1]['run_id'])
                self.assertEqual(self.count('alarm_start'), 2)
                self.assertEqual(self.volume_level, 20)
        finally:
            if tester.active:
                await tester.async_action(tester.session['id'], 'dismiss')
                await tester.task
        self.assertIsNone(self.manager.store.data)

    async def test_saved_test_repeated_snoozes_refresh_segments_and_message_setting(self):
        tester = self.manager.music_tests
        tester.resolver = self.resolver
        self.manager.runs = {}
        now = [0]
        tester.clock = lambda: now[0]
        original = self.command
        async def test_command(name, **kwargs):
            if name.endswith('alarm_start'):
                self.calls.append((name, deepcopy(kwargs)))
                return {'protocol': 2, 'status': 'playing'}
            return await original(name, **kwargs)
        self.client.send_command = test_command
        for repeat in (False, True):
            self.calls.clear()
            self.alarm['repeat_message_after_snooze'] = repeat
            self.manager.async_briefing = AsyncMock(return_value='Configured message')
            with patch.object(fixture.load('ma_audio'), 'resolve_server_id', self.server_resolver):
                try:
                    await tester.async_start_selected(self.alarm)
                    await self.settle(lambda: tester.session['status'] == 'playing')
                    for _ in range(2):
                        await tester.async_action(tester.session['id'], 'snooze')
                        await self.settle(lambda: tester.session['status'] == 'snoozed')
                        self.assertFalse(tester.submitted)
                        before = len(self.calls)
                        tester.event.set()
                        for _ in range(10):
                            await asyncio.sleep(0)
                        self.assertEqual(len(self.calls), before)
                        now[0] += tester.session['snooze_seconds']
                        tester.event.set()
                        await self.settle(lambda: tester.session['status'] == 'playing')
                    starts = [args for name, args in self.calls if name.endswith('alarm_start')]
                    self.assertEqual(len({s['run_id'] for s in starts}), 3)
                    self.assertEqual([bool(s['message']) for s in starts], [True, repeat, repeat])
                    self.assertEqual(self.count('alarm_control', 'restart'), 0)
                    # Dismiss while snoozed must not stop the resumed user music.
                    await tester.async_action(tester.session['id'], 'snooze')
                    await self.settle(lambda: tester.session['status'] == 'snoozed')
                    stops = self.count('alarm_control', 'stop')
                    await tester.async_action(tester.session['id'], 'dismiss')
                    await tester.task
                    self.assertEqual(self.count('alarm_control', 'stop'), stops)
                finally:
                    if tester.active:
                        await tester.async_action(tester.session['id'], 'dismiss')
                        await tester.task

    async def test_busy_queue_never_generates_or_dispatches(self):
        self.ready = False
        self.manager.async_briefing = AsyncMock()
        with self.assertRaises(fixture.model.AlarmError):
            await self.delivery.play()
        self.manager.async_briefing.assert_not_awaited()
        self.assertFalse(self.run.get('music_attempt'))
        self.assertEqual(self.count('alarm_start'), 0)

    async def test_cancel_stops_then_next_ring_starts_same_song_without_speech(self):
        await self.start()
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
        self.assertEqual(self.count('alarm_control', 'stop'), 1)
        self.assertIsNone(self.run['music_attempt'])
        self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run, resolver=self.resolver, server_resolver=self.server_resolver)
        await self.start()
        args = [args for name, args in self.calls if name.endswith('alarm_start')]
        self.assertEqual(args[0]['track_uri'], args[1]['track_uri'])
        self.assertEqual(args[1]['message'], '')
        self.assertNotEqual(args[0]['run_id'], args[1]['run_id'])

    async def test_persisted_attempt_only_reattaches_without_regeneration(self):
        self.run.update(music_attempt='previous-start', briefing_attempted=True)
        self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run, resolver=self.resolver, server_resolver=self.server_resolver)
        await self.start()
        self.assertEqual(self.count('alarm_start'), 0)
        self.assertFalse(any(domain == 'conversation' for domain, *_ in self.hass.services.calls))

    async def test_persisted_unowned_attempt_blocks_without_replacing_audio(self):
        self.run.update(music_attempt='previous-start', briefing_attempted=True)
        self.owned = False
        self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run, resolver=self.resolver, server_resolver=self.server_resolver)
        await self.delivery.play()
        self.assertTrue(self.run['music_blocked'])
        self.assertEqual(self.count('alarm_start'), 0)
        self.assertEqual(self.count('alarm_control', 'stop'), 0)
        self.assertEqual(self.count('alarm_control', 'restore_modes'), 1)
        self.assertFalse(self.run.get('music_queue_modes'))

    async def test_queue_preferences_are_persisted_before_alarm_dispatch(self):
        await self.start()
        start_args = next(args for name, args in self.calls if name.endswith('alarm_start'))
        self.assertEqual(start_args['queue_modes'], {
            'repeat_mode': 'all', 'autoplay_override': None, 'autoplay_enabled': True,
        })
        self.assertEqual(self.manager.store.data['runs'][self.alarm['id']]['music_queue_modes'],
                         start_args['queue_modes'])

    async def test_uncertain_start_never_retries_and_uses_guarded_stop(self):
        self.start_error = True
        with self.assertRaises(fixture.model.AlarmError):
            await self.delivery.play()
        self.assertEqual(self.count('alarm_start'), 1)
        self.assertEqual(self.count('alarm_control', 'stop'), 1)
        self.assertTrue(self.run['music_blocked'])

    async def test_phone_snooze_lost_reply_reconciles_once_and_rings_once(self):
        import test_ma_test_commands as companion_tests
        companion = companion_tests.MACommandTests()
        await companion.asyncSetUp()
        self.addCleanup(companion.doCleanups)
        prior = companion.prior_music()
        alarm_id = self.alarm['id']
        self.alarm.update(enabled=True, calendar_rule='none', phone_enabled=True,
                          phone_service='notify.mobile_app_phone', assistant_id='', briefing_enabled=False)
        self.hass.states.set(self.alarm['speaker'], 'playing')
        phone = self.manager.phone_notifications
        phone.schedule = lambda: None
        phone.targets = lambda hass: [{'service': self.alarm['phone_service'], 'android': True}]
        async def send(name, **kwargs):
            self.calls.append((name, deepcopy(kwargs)))
            result = await getattr(companion.host, name.split('/')[-1])(**kwargs)
            if kwargs.get('action') == 'snooze' and self.count('alarm_control', 'snooze') == 1:
                raise TimeoutError('private URL')
            return result
        self.client.send_command = send
        def session(*args):
            return music.AlarmMusic(*args, resolver=self.resolver, server_resolver=self.server_resolver)
        with patch.object(fixture.manager_module, 'AlarmMusic', side_effect=session):
            self.manager._spawn(self.manager.tasks, alarm_id, self.manager._deliver(alarm_id))
            self.task = self.manager.tasks[alarm_id]
            await self.settle(lambda: self.count('alarm_control', 'status'))
            await phone._sync(alarm_id)
            controls = [data for domain, _, data, _ in self.hass.services.calls
                        if domain == 'notify' and data.get('data', {}).get('actions')]
            action = next(a['action'] for a in controls[-1]['data']['actions'] if a['action'].endswith(':snooze'))
            event = types.SimpleNamespace(data={'action': action})
            await phone.async_event(event)
            await phone.async_event(event)
            self.assertEqual(self.run['snoozes'], 1)
            self.assertEqual(self.count('alarm_control', 'snooze'), 2)
            self.assertEqual(companion.calls.count('stop'), 1)
            self.assertIs(companion.queue.current_item, prior)
            self.assertFalse(self.run['music_blocked'])
            self.assertIsNone(self.run['music_attempt'])
            self.assertTrue(self.run['music_recovery_release'])
            self.assertEqual(self.run['error'], '')
            wake = datetime.fromisoformat(self.run['next_ring'])
            await self.manager._tick(wake - timedelta(seconds=1))
            self.assertEqual(self.count('alarm_start'), 1)
            await self.manager._tick(wake)
            await self.manager._tick(wake)
            self.task = self.manager.tasks[alarm_id]
            await self.settle(lambda: self.count('alarm_start') == 2 and self.run['cycles'] == 2)
            self.assertEqual(self.run['status'], 'ringing')
            self.assertEqual(self.count('alarm_start'), 2)
            await self.manager.async_action(alarm_id, 'dismiss')

    async def test_lost_connection_caps_snooze_and_blocks_overdue_delivery(self):
        self.alarm.update(enabled=True, calendar_rule='none')
        self.run.update(music_attempt='lost', music_queue_modes=self.queue_modes)
        self.delivery.attempt = 'lost'
        self.client.send_command = AsyncMock(side_effect=ConnectionError('private URL'))
        with patch.object(fixture.manager_module, 'AlarmMusic', return_value=self.delivery), \
                patch.object(music.asyncio, 'sleep', AsyncMock()):
            await self.manager.async_action(self.alarm['id'], 'snooze')
        self.assertEqual(self.client.send_command.await_count, 3)
        self.assertEqual(self.run['music_stop_reason'], 'connection lost')
        self.assertNotIn('private', self.run['error'])
        self.assertEqual(self.run['music_attempt'], 'lost')
        self.assertTrue(self.run['music_blocked'])
        await self.manager._tick(datetime.fromisoformat(self.run['next_ring']))
        self.assertFalse(self.manager.tasks)

    async def test_late_snooze_reply_cannot_unblock_replaced_attempt(self):
        self.run.update(status='snoozed', music_attempt='old', music_blocked=True, music_stop_pending=True)
        self.delivery.attempt = 'old'
        async def late(*args, **kwargs):
            self.run.update(status='dismissed', music_attempt='new')
            return {'protocol': 2, 'owned': True}
        self.client.send_command = late
        await self.delivery.stop()
        self.assertEqual(self.run['music_attempt'], 'new')
        self.assertTrue(self.run['music_blocked'])

    async def test_snooze_unowned_release_or_failed_restore_cannot_rearm(self):
        for result, reason in [({'owned': False, 'released': True}, 'ownership lost'),
                               ({'owned': True, 'restoration_failed': True}, 'restoration failed')]:
            self.run.update(status='snoozed', music_attempt='old', music_stop_pending=True)
            self.delivery.attempt = 'old'
            self.client.send_command = AsyncMock(return_value={'protocol': 2, **result})
            await self.delivery.stop()
            self.assertEqual(self.run['music_stop_reason'], reason)
            self.assertTrue(self.run['music_blocked'])
            self.assertFalse(self.run['music_stop_pending'])
            self.client.send_command.assert_awaited_once()

    async def test_uncertain_stop_keeps_persisted_identity_and_blocks_restart(self):
        await self.start()
        self.stop_error = True
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
        self.assertTrue(self.run['music_attempt'])
        self.assertTrue(self.run['music_blocked'])
        self.assertNotIn('private', self.run['error'])
        self.assertIsNotNone(self.run.get('music_queue_modes'))

    async def test_failed_persistence_prevents_dispatch(self):
        self.manager.store.fail = True
        with self.assertRaises(OSError):
            await self.delivery.play()
        self.assertEqual(self.count('alarm_start'), 0)
        self.assertNotIn('briefing_attempted', self.run)

    async def test_search_uses_speaker_library_and_returns_only_public_metadata(self):
        result = await music.search_tracks(self.hass, self.alarm['speaker'], 'Song', resolver=self.resolver, server_resolver=self.server_resolver)
        self.assertEqual(result, {'server_id': 'ma-server', 'tracks': [{'uri': 'library://track/42', 'name': '<Song> — Artist'}]})
        args = self.calls[-1][1]
        self.assertEqual(args['limit'], 20)
        self.assertEqual(args['search'], 'Song')
        self.assertEqual(self.count('alarm_start'), 0)

    async def test_multiword_search_falls_back_to_words_and_ranks_all_term_matches(self):
        song = {'uri': 'library://track/42', 'name': 'Call Me Little Sunshine', 'artists': [{'name': 'Ghost'}]}
        self.search_responses = {
            'Ghost little': [],
            'ghost': [song, {'uri': 'library://track/43', 'name': 'Ghost', 'artists': []}],
            'little': [song, {'uri': 'library://track/44', 'name': 'A Little Song', 'artists': []}],
        }
        result = await music.search_tracks(
            self.hass, self.alarm['speaker'], 'Ghost little',
            resolver=self.resolver, server_resolver=self.server_resolver,
        )
        uris = [track['uri'] for track in result['tracks']]
        self.assertEqual(uris[0], 'library://track/42')
        self.assertEqual(set(uris[1:]), {'library://track/43', 'library://track/44'})
        self.assertEqual(
            [args['search'] for name, args in self.calls if name == 'music/tracks/library_items'],
            ['Ghost little', 'ghost', 'little'],
        )

    async def test_old_test_protocol_rejected(self):
        self.client.send_command = AsyncMock(return_value={'protocol': 1, 'ready': True})
        with self.assertRaises(fixture.model.AlarmError):
            await self.delivery.play()
        self.assertFalse(self.run.get('music_attempt'))

    async def test_companion_without_queue_mode_lease_is_rejected_before_start(self):
        self.features.remove('queue_mode_lease')
        with self.assertRaisesRegex(fixture.model.AlarmError, 'Update Music Assistant'):
            await self.delivery.play()
        self.assertEqual(self.count('alarm_start'), 0)

    async def test_companion_without_stall_recovery_is_rejected_before_start(self):
        self.features.remove('stalled_playback_recovery')
        with self.assertRaisesRegex(fixture.model.AlarmError, 'Update Music Assistant'):
            await self.delivery.play()
        self.assertEqual(self.count('alarm_start'), 0)

    def recovery_run(self):
        self.run.update(music_attempt='existing', briefing_attempted=True)
        self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
            resolver=self.resolver, server_resolver=self.server_resolver)
        self.delivery.client, self.delivery.queue_id = self.client, 'Kitchen'

    async def test_stall_recovery_is_persisted_before_dispatch_and_not_repeated(self):
        self.recovery_run()
        original = self.command
        async def persisted(name, **kwargs):
            if kwargs.get('action') == 'recover':
                self.assertEqual(self.manager.store.data['runs'][self.alarm['id']]['music_recovery_attempt'],
                                 'existing')
            return await original(name, **kwargs)
        self.client.send_command = persisted
        await self.delivery._recover_stalled({'stalled': True})
        self.assertEqual(self.count('alarm_control', 'recover'), 1)
        self.assertEqual(self.count('alarm_start'), 0)
        with self.assertRaisesRegex(fixture.model.AlarmError, 'still stalled'):
            await self.delivery._recover_stalled({'stalled': True})
        self.assertEqual(self.count('alarm_control', 'recover'), 1)
        # HA restart retains the attempt; it cannot reset the recovery budget.
        self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
            resolver=self.resolver, server_resolver=self.server_resolver)
        with self.assertRaisesRegex(fixture.model.AlarmError, 'still stalled'):
            await self.delivery._recover_stalled({'stalled': True})
        self.assertEqual(self.count('alarm_control', 'recover'), 1)

    async def test_snooze_fresh_attempt_gets_new_recovery_budget(self):
        self.recovery_run()
        await self.delivery._recover_stalled({'stalled': True})
        self.run.update(music_attempt='after-snooze', snoozes=1)
        self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
            resolver=self.resolver, server_resolver=self.server_resolver)
        self.delivery.client, self.delivery.queue_id = self.client, 'Kitchen'
        await self.delivery._recover_stalled({'stalled': True})
        self.assertEqual(self.count('alarm_control', 'recover'), 2)
        self.assertEqual(self.run['music_recovery_attempt'], 'after-snooze')

    async def test_recovery_save_failure_prevents_dispatch_and_rolls_back_marker(self):
        self.recovery_run()
        self.manager.store.fail = True
        with self.assertRaises(OSError):
            await self.delivery._recover_stalled({'stalled': True})
        self.assertFalse(self.calls)
        self.assertNotIn('music_recovery_attempt', self.run)

    async def test_recovery_rechecks_run_status_and_connection_before_dispatch(self):
        self.recovery_run()
        for field, value in (('status', 'snoozed'), ('status', 'dismissed'),
                             ('music_attempt', 'new-attempt'), ('music_blocked', True)):
            before = deepcopy(self.run)
            self.run[field] = value
            await self.delivery._recover_stalled({'stalled': True})
            self.run.clear()
            self.run.update(before)
        self.manager.runs[self.alarm['id']] = dict(self.run)
        await self.delivery._recover_stalled({'stalled': True})
        self.manager.runs[self.alarm['id']] = self.run
        self.server_id = 'another-server'
        with self.assertRaisesRegex(fixture.model.AlarmError, 'connection changed'):
            await self.delivery._recover_stalled({'stalled': True})
        self.assertFalse(self.calls)

    async def test_recovery_waiting_for_local_lock_loses_to_snooze(self):
        self.recovery_run()
        async with self.manager.lock:
            task = asyncio.create_task(self.delivery._recover_stalled({'stalled': True}))
            await asyncio.sleep(0)
            self.run['status'] = 'snoozed'
        await task
        self.assertFalse(self.calls)

    async def test_recovery_server_exhaustion_and_uncertain_dispatch_never_retry(self):
        self.recovery_run()
        with self.assertRaisesRegex(fixture.model.AlarmError, 'still stalled'):
            await self.delivery._recover_stalled({'stalled': True, 'recovery_attempted': True})
        self.assertFalse(self.calls)
        self.client.send_command = AsyncMock(side_effect=TimeoutError('private URL'))
        with self.assertRaisesRegex(fixture.model.AlarmError, 'recovery was not confirmed') as error:
            await self.delivery._recover_stalled({'stalled': True})
        self.assertNotIn('private', str(error.exception))
        with self.assertRaisesRegex(fixture.model.AlarmError, 'still stalled'):
            await self.delivery._recover_stalled({'stalled': True})
        self.assertEqual(self.client.send_command.await_count, 1)

    async def test_generated_stalled_playback_recovers_once_then_reports_failure(self):
        import test_ma_test_commands as companion_tests
        companion = companion_tests.MACommandTests()
        await companion.asyncSetUp()
        self.recovery_run()
        self.hass.states.set(self.alarm['speaker'], 'playing', media_position=0)
        try:
            await companion.host.alarm_start('Kitchen', 'existing', 'library://track/42')
            commands = []
            async def send(name, **kwargs):
                commands.append(deepcopy(kwargs))
                return await getattr(companion.host, name.split('/')[-1])(**kwargs)
            self.client.send_command = send
            async def advance(_seconds):
                companion.now += 2
                companion.queue.elapsed_time_last_updated += 2
                companion.player.state.elapsed_time_last_updated += 2
                self.assertLessEqual(companion.now, 90, 'Fresh zero reports did not terminate the repeated-stall test')
            with patch.object(music.asyncio, 'sleep', advance), \
                    patch.object(fixture.manager_module, 'AlarmMusic', return_value=self.delivery):
                await self.manager._deliver(self.alarm['id'])
            self.assertEqual(sum(call.get('action') == 'recover' for call in commands), 1)
            self.assertEqual(len(companion.positions), 2)
            self.assertEqual(self.count('alarm_start'), 0)
            self.assertTrue(self.run['music_blocked'])
            self.assertIn('still stalled at zero', self.run['error'])
            self.assertIn('still stalled at zero',
                self.manager.store.data['runs'][self.alarm['id']]['error'])
            self.assertIsNone(self.run['music_attempt'])
            self.assertFalse(self.manager.owners)
        finally:
            companion.doCleanups()

    async def test_selected_saved_test_recovers_and_surfaces_repeat_stall_without_saving(self):
        import test_ma_test_commands as companion_tests
        for progresses in (True, False):
            with self.subTest(progresses=progresses):
                companion = companion_tests.MACommandTests()
                await companion.asyncSetUp()
                tester = self.manager.music_tests
                tester.resolver = self.resolver
                tester.clock = lambda: companion.now
                self.manager.runs = {}
                commands = []
                async def send(name, **kwargs):
                    commands.append(deepcopy(kwargs))
                    return await getattr(companion.host, name.split('/')[-1])(**kwargs)
                self.client.send_command = send
                def count(action):
                    return sum(call.get('action') == action for call in commands)
                try:
                    with patch.object(fixture.load('ma_audio'), 'resolve_server_id', self.server_resolver):
                        await tester.async_start_selected(self.alarm)
                        await self.settle(lambda: count('status') >= 1 or tester.task.done())
                        self.assertEqual(tester.session['status'], 'playing')
                        for _ in range(32):
                            before = count('status')
                            companion.now += 2
                            companion.queue.elapsed_time_last_updated += 2
                            companion.player.state.elapsed_time_last_updated += 2
                            if progresses and count('recover'):
                                companion.queue.elapsed_time += 2
                                companion.player.state.elapsed_time += 2
                            tester.event.set()
                            await self.settle(lambda: count('status') > before or tester.task.done())
                            if tester.task.done():
                                break
                        await self.settle(lambda: count('recover') or tester.task.done())
                        self.assertEqual(count('recover'), 1)
                        self.assertEqual(companion.calls.count('prepare'), 1)
                        self.assertEqual(len(companion.positions), 2)
                        if progresses:
                            self.assertEqual(tester.session['status'], 'playing')
                            self.assertFalse(tester.task.done())
                        else:
                            await self.settle(lambda: tester.task.done())
                            self.assertEqual(tester.session['status'], 'failed')
                            self.assertIn('still stalled at zero', tester.session['message'])
                        self.assertIsNone(self.manager.store.data)
                finally:
                    if tester.active:
                        await tester.async_action(tester.session['id'], 'dismiss')
                        await tester.task
                    companion.doCleanups()

    async def test_connection_replaced_under_same_entity_id_never_plays_wrong_song(self):
        self.server_id = 'another-server'
        with self.assertRaises(fixture.model.AlarmError):
            await self.delivery.play()
        self.assertTrue(self.run['music_blocked'])
        self.assertFalse(self.calls)

    async def test_connection_change_during_generation_cannot_dispatch_to_old_client(self):
        async def briefing(*args):
            self.server_id = 'another-server'
            return 'Good morning'
        self.manager.async_briefing = briefing
        with self.assertRaises(fixture.model.AlarmError):
            await self.delivery.play()
        self.assertEqual(self.count('alarm_start'), 0)

    async def test_natural_song_end_restarts_without_another_start_or_speech(self):
        self.state = 'idle'
        await self.start()
        self.assertEqual(self.count('alarm_control', 'restart'), 1)
        self.assertEqual(self.count('alarm_start'), 1)

    async def paused_delivery(self):
        self.state = 'paused'
        self.hass.states.set(self.alarm['speaker'], 'paused', volume_level=.2)
        with patch.object(fixture.manager_module, 'AlarmMusic', return_value=self.delivery):
            self.manager._spawn(self.manager.tasks, self.alarm['id'], self.manager._deliver(self.alarm['id']))
            self.task = self.manager.tasks[self.alarm['id']]
            await asyncio.wait_for(asyncio.shield(self.task), 1)

    async def test_confirmed_owned_pause_dismisses_without_self_cancel_or_replay(self):
        self.alarm['enabled'] = True
        self.run.update(error='Previous warning', phone_token='previous-token')
        self.hass.bus.async_fire = Mock()
        await self.paused_delivery()
        self.assertFalse(self.task.cancelled())
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertEqual(self.manager.store.data['runs'][self.alarm['id']]['status'], 'dismissed')
        self.assertEqual(self.run['error'], '')
        self.assertFalse(self.run['music_blocked'])
        self.assertIsNone(self.run['music_attempt'])
        self.assertNotEqual(self.run['phone_token'], 'previous-token')
        self.assertEqual(self.run['snoozes'], 0)
        self.assertEqual(self.count('alarm_control', 'stop'), 1)
        self.assertEqual(self.count('alarm_control', 'restart'), 0)
        self.assertFalse(self.manager.owners)
        self.hass.bus.async_fire.assert_any_call('household_alarms_dismiss',
            {'alarm_id': self.alarm['id'], 'person': self.alarm['person']})
        await self.manager._tick(datetime.now(timezone.utc))
        self.assertEqual(self.count('alarm_start'), 1)

    async def test_passive_voice_pause_waits_for_snooze_without_dismiss_or_replay(self):
        self.alarm['enabled'] = True
        self.manager.voice_snooze_speakers = frozenset({self.alarm['speaker']})
        self.state = 'paused'
        self.hass.states.set(self.alarm['speaker'], 'paused')
        await self.start()
        self.manager.tasks[self.alarm['id']] = self.task
        self.assertEqual(self.run['status'], 'ringing')
        self.assertFalse(self.task.done())
        self.assertEqual(self.count('alarm_control', 'replay'), 0)
        self.assertEqual(self.count('alarm_control', 'stop'), 0)
        await self.manager.async_snooze_speaker(self.alarm['speaker'])
        self.assertEqual(self.run['status'], 'snoozed')
        self.assertEqual(self.count('alarm_control', 'snooze'), 1)

    async def test_awake_pause_dismissal_preserves_other_alarms_and_never_changes_switch(self):
        other = fixture.model.validate(fixture.config(name='Other alarm'))
        self.manager.alarms[other['id']] = other
        other_run = fixture.run_at(datetime.now(timezone.utc))
        self.manager.runs[other['id']] = other_run
        self.features.append('sleep_aware_replay')
        self.alarm.update(bedtime_entity='input_boolean.bedtime')
        self.hass.states.set('input_boolean.bedtime', 'off')
        await self.paused_delivery()
        self.assertEqual(other_run['status'], 'ringing')
        self.assertFalse(any(domain == 'input_boolean' for domain, *_ in self.hass.services.calls))

    async def test_pause_dismissal_does_not_touch_sleep_switch_by_default(self):
        self.alarm['bedtime_entity'] = 'input_boolean.bedtime'
        self.features.append('sleep_aware_replay')
        self.hass.states.set('input_boolean.bedtime', 'off')
        await self.paused_delivery()
        self.assertFalse(any(domain == 'input_boolean' for domain, *_ in self.hass.services.calls))

    async def test_pause_dismissal_keeps_uncertain_cleanup_warning_without_retry(self):
        self.stop_error = True
        await self.paused_delivery()
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertTrue(self.run['music_blocked'])
        self.assertIsNotNone(self.run['music_attempt'])
        self.assertIn('could not confirm the stop', self.run['error'])
        self.assertEqual(self.count('alarm_control', 'stop'), 1)

    async def test_paused_takeover_is_not_dismissal_and_does_not_stop_other_audio(self):
        self.state, self.owned = 'paused', False
        self.hass.states.set(self.alarm['speaker'], 'paused')
        await self.delivery.play()
        self.assertEqual(self.run['status'], 'ringing')
        self.assertTrue(self.run['music_blocked'])
        self.assertEqual(self.count('alarm_control', 'stop'), 0)

    async def test_queue_pause_alone_never_dismisses_offline_idle_or_playing_speaker(self):
        self.state = 'paused'
        original = self.command
        for speaker_state in ('unavailable', 'unknown', 'idle', 'playing', None):
            with self.subTest(speaker_state=speaker_state):
                self.owned = True
                if speaker_state is None:
                    self.hass.states.states.pop(self.alarm['speaker'], None)
                else:
                    self.hass.states.set(self.alarm['speaker'], speaker_state)
                self.run.update(status='ringing', music_attempt='existing', music_blocked=False)
                self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
                    resolver=self.resolver, server_resolver=self.server_resolver)
                status_calls = 0
                async def status_then_takeover(name, **kwargs):
                    nonlocal status_calls
                    result = await original(name, **kwargs)
                    if name.endswith('alarm_control') and kwargs['action'] == 'status':
                        status_calls += 1
                        if status_calls > 1:
                            self.owned = False
                            result['owned'] = False
                    return result
                self.client.send_command = status_then_takeover
                with patch.object(music.asyncio, 'sleep', new=AsyncMock()):
                    await self.delivery.play()
                self.assertEqual(self.run['status'], 'ringing')
        self.assertEqual(self.count('alarm_control', 'stop'), 0)

    async def test_pause_from_changed_music_connection_never_dismisses(self):
        self.state = 'paused'
        self.hass.states.set(self.alarm['speaker'], 'paused')
        original = self.command
        async def changed_connection(name, **kwargs):
            result = await original(name, **kwargs)
            if name.endswith('alarm_control') and kwargs['action'] == 'status':
                self.server_id = 'replacement-server'
                result['owned'] = sum(n.endswith('alarm_control') and a['action'] == 'status'
                                      for n, a in self.calls) == 1
                self.owned = result['owned']
            return result
        self.client.send_command = changed_connection
        with patch.object(music.asyncio, 'sleep', new=AsyncMock()):
            await self.delivery.play()
        self.assertEqual(self.run['status'], 'ringing')
        self.assertEqual(self.count('alarm_control', 'stop'), 0)

    async def test_pause_dismiss_guard_rejects_stale_run_attempt_and_snooze(self):
        self.run['music_attempt'] = 'current'
        before = deepcopy(self.run)
        for expected in ((dict(self.run), 'current'), (self.run, 'old')):
            self.assertFalse(await self.manager.async_action(self.alarm['id'], 'dismiss',
                expected_music_run=expected))
            self.assertEqual(self.run, before)
        self.run['status'] = 'snoozed'
        self.assertFalse(await self.manager.async_action(self.alarm['id'], 'dismiss',
            expected_music_run=(self.run, 'current')))
        self.assertEqual(self.run['status'], 'snoozed')
        self.assertFalse(self.calls)

    async def test_pause_dismiss_guard_rechecks_snooze_after_waiting_for_lock(self):
        self.run['music_attempt'] = 'current'
        async with self.manager.lock:
            action = asyncio.create_task(self.manager.async_action(self.alarm['id'], 'dismiss',
                expected_music_run=(self.run, 'current')))
            await asyncio.sleep(0)
            self.run['status'] = 'snoozed'
        self.assertFalse(await action)
        self.assertEqual(self.run['status'], 'snoozed')
        self.assertFalse(self.calls)

    async def test_pause_dismiss_save_failure_never_dispatches_cleanup_or_sleep_change(self):
        self.run['music_attempt'] = 'current'
        self.alarm.update(bedtime_entity='input_boolean.bedtime')
        before = deepcopy(self.run)
        self.manager.store.fail = True
        with self.assertRaises(OSError):
            await self.manager.async_action(self.alarm['id'], 'dismiss',
                expected_music_run=(self.run, 'current'))
        self.assertEqual(self.manager.runs[self.alarm['id']], before)
        self.assertFalse(self.calls)
        self.assertFalse(self.hass.services.calls)

    async def test_confirmed_pause_dismisses_before_volume_ramp_can_increase(self):
        self.alarm['music_ramp_enabled'] = True
        self.features.append('volume_ramp')
        await self.paused_delivery()
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertEqual(self.count('alarm_volume'), 0)

    async def test_pause_dismissal_cleanup_rechecks_takeover_without_another_start(self):
        original = self.command
        async def takeover_during_stop(name, **kwargs):
            if name.endswith('alarm_control') and kwargs['action'] == 'stop':
                self.calls.append((name, deepcopy(kwargs)))
                # The companion released only its stale item; new audio is untouched.
                return {'protocol': 2, 'owned': False, 'released': True}
            return await original(name, **kwargs)
        self.client.send_command = takeover_during_stop
        await self.paused_delivery()
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertEqual(self.run['error'], '')
        self.assertIsNone(self.run['music_attempt'])
        self.assertEqual(self.count('alarm_control', 'stop'), 1)
        self.assertEqual(self.count('alarm_start'), 1)

    async def test_persisted_paused_alarm_dismisses_without_new_start_or_message(self):
        self.run.update(music_attempt='previous-start', briefing_attempted=True)
        self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
            resolver=self.resolver, server_resolver=self.server_resolver)
        await self.paused_delivery()
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertEqual(self.count('alarm_start'), 0)
        self.assertEqual(self.count('alarm_control', 'stop'), 1)

    async def test_generated_companion_pause_to_ha_dismissal_after_ownership_is_cleared(self):
        import test_ma_test_commands as companion_tests
        companion = companion_tests.MACommandTests()
        await companion.asyncSetUp()
        try:
            companion.install_generated_queue_controls()
            await companion.host.alarm_start('Kitchen', 'real-pause', 'library://track/42')
            await companion.host.pause('Kitchen')
            self.run.update(music_attempt='real-pause', briefing_attempted=True)
            async def send(name, **kwargs):
                return await getattr(companion.host, name.split('/')[-1])(**kwargs)
            self.client.send_command = send
            self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
                resolver=self.resolver, server_resolver=self.server_resolver)
            # MA's run-scoped intent works even if HA has already advanced to idle.
            self.hass.states.set(self.alarm['speaker'], 'idle')
            with patch.object(fixture.manager_module, 'AlarmMusic', return_value=self.delivery):
                self.manager._spawn(self.manager.tasks, self.alarm['id'], self.manager._deliver(self.alarm['id']))
                self.task = self.manager.tasks[self.alarm['id']]
                await asyncio.wait_for(asyncio.shield(self.task), 1)
            self.assertEqual(self.run['status'], 'dismissed')
            self.assertEqual(self.run['error'], '')
            self.assertIsNone(self.run['music_attempt'])
            self.assertFalse(self.manager.owners)
        finally:
            companion.doCleanups()

    async def test_asleep_requires_replay_capability_before_speech_or_playback(self):
        self.alarm['bedtime_entity'] = 'input_boolean.bedtime'
        self.hass.states.set('input_boolean.bedtime', 'on')
        self.manager.async_briefing = AsyncMock()
        with self.assertRaisesRegex(fixture.model.AlarmError, 'Update Music Assistant'):
            await self.delivery.play()
        self.manager.async_briefing.assert_not_awaited()
        self.assertEqual(self.count('alarm_start'), 0)

    async def test_generated_echo_stops_replay_while_asleep_then_dismiss_when_awake(self):
        import test_ma_test_commands as companion_tests
        for action in ('stop', 'pause'):
            with self.subTest(action=action):
                companion = companion_tests.MACommandTests()
                await companion.asyncSetUp()
                original_sleep = asyncio.sleep
                async def yield_time(*args):
                    await original_sleep(0)
                try:
                    companion.install_generated_queue_controls()
                    await companion.host.alarm_start('Kitchen', 'sleep-stop', 'library://track/42',
                        message='One briefing', tts_engine='ha/tts.piper')
                    await getattr(companion.host, action)('Kitchen')
                    self.alarm['bedtime_entity'] = 'input_boolean.bedtime'
                    self.manager.voice_snooze_speakers = frozenset({self.alarm['speaker']})
                    self.hass.states.set('input_boolean.bedtime', 'on')
                    self.run.clear()
                    self.run.update(fixture.run_at(datetime.now(timezone.utc)),
                        music_attempt='sleep-stop', briefing_attempted=True)
                    async def send(name, **kwargs):
                        self.calls.append((name, deepcopy(kwargs)))
                        if kwargs.get('action') == 'replay':
                            saved = self.manager.store.data['runs'][self.alarm['id']]
                            self.assertEqual(saved['music_replay_stop'], f"sleep-stop:{kwargs['stop_sequence']}")
                            self.assertEqual(saved['status'], 'ringing')
                        return await getattr(companion.host, name.split('/')[-1])(**kwargs)
                    self.client.send_command = send
                    self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
                        resolver=self.resolver, server_resolver=self.server_resolver)
                    with patch.object(music.asyncio, 'sleep', side_effect=yield_time):
                        await self.start()
                        await self.settle(lambda: len(companion.positions) >= 2 or self.task.done())
                        self.assertEqual(len(companion.positions), 2)
                        self.assertEqual(self.run['status'], 'ringing')
                        await getattr(companion.host, action)('Kitchen')
                        await self.settle(lambda: len(companion.positions) >= 3 or self.task.done())
                        self.assertEqual(len(companion.positions), 3)
                        self.assertEqual(self.run['status'], 'ringing')
                        self.hass.states.set('input_boolean.bedtime', 'off')
                        await getattr(companion.host, action)('Kitchen')
                        await asyncio.wait_for(self.task, 1)
                    self.assertEqual(self.run['status'], 'dismissed')
                    self.assertEqual(companion.calls.count('prepare'), 1)
                    self.assertEqual(companion.enqueues, 1)
                    self.assertFalse(any(domain == 'input_boolean' for domain, *_ in self.hass.services.calls))
                finally:
                    if self.task and not self.task.done():
                        self.task.cancel()
                        await asyncio.gather(self.task, return_exceptions=True)
                    companion.doCleanups()

    async def test_replay_guards_persistence_failure_duplicate_and_state_changes(self):
        self.alarm['bedtime_entity'] = 'input_boolean.bedtime'
        self.hass.states.set('input_boolean.bedtime', 'on')
        self.run['music_attempt'] = self.delivery.attempt = 'exact'
        self.delivery.client, self.delivery.queue_id = self.client, 'Kitchen'
        state = {'dismiss_requested': True, 'stop_sequence': 1}
        self.manager.store.fail = True
        with self.assertRaises(OSError):
            await self.delivery._replay_stopped(state)
        self.assertNotIn('music_replay_stop', self.run)
        self.assertFalse(self.calls)
        self.manager.store.fail = False
        original_save = self.manager.store.async_save
        async def snooze_during_save(data):
            await original_save(data)
            self.run['status'] = 'snoozed'
        with patch.object(self.manager.store, 'async_save', side_effect=snooze_during_save):
            self.assertFalse(await self.delivery._replay_stopped(state))
        self.assertFalse(self.calls)
        self.run['status'] = 'ringing'
        with self.assertRaisesRegex(fixture.model.AlarmError, 'will not be retried'):
            await self.delivery._replay_stopped(state)
        self.assertFalse(self.calls)

    async def test_replay_rechecks_awake_replaced_attempt_shutdown_and_server_after_save(self):
        for change in ('awake', 'replaced', 'attempt', 'closed', 'server', 'sleep_in'):
            with self.subTest(change=change):
                self.alarm['bedtime_entity'] = 'input_boolean.bedtime'
                self.hass.states.set('input_boolean.bedtime', 'on')
                self.manager.closed = False
                self.server_id = self.alarm['music_server']
                self.manager.runs[self.alarm['id']] = self.run
                self.run.update(status='ringing', music_attempt='exact')
                self.run.pop('music_replay_stop', None)
                self.delivery.attempt = 'exact'
                original_save = self.manager.store.async_save
                async def change_during_save(data):
                    await original_save(data)
                    if change == 'awake':
                        self.hass.states.set('input_boolean.bedtime', 'off')
                    elif change == 'replaced':
                        self.manager.runs[self.alarm['id']] = dict(self.run)
                    elif change == 'attempt':
                        self.run['music_attempt'] = 'new'
                    elif change == 'closed':
                        self.manager.closed = True
                    elif change == 'sleep_in':
                        self.run['status'] = 'sleeping_in'
                    else:
                        self.server_id = 'new-server'
                with patch.object(self.manager.store, 'async_save', side_effect=change_during_save):
                    if change == 'server':
                        with self.assertRaises(fixture.model.AlarmError):
                            await self.delivery._replay_stopped({'stop_sequence': 1})
                    else:
                        self.assertFalse(await self.delivery._replay_stopped({'stop_sequence': 1}))
                self.assertFalse(self.calls)
        self.manager.closed = False

    async def test_replay_dispatch_failure_and_restart_keep_consumed_stop_identity(self):
        self.alarm['bedtime_entity'] = 'input_boolean.bedtime'
        self.hass.states.set('input_boolean.bedtime', 'on')
        self.run['music_attempt'] = self.delivery.attempt = 'exact'
        self.delivery.client, self.delivery.queue_id = self.client, 'Kitchen'
        async def uncertain(name, **kwargs):
            self.calls.append((name, deepcopy(kwargs)))
            raise TimeoutError('private endpoint')
        self.client.send_command = uncertain
        with self.assertRaises(fixture.model.AlarmError):
            await self.delivery._replay_stopped({'stop_sequence': 1})
        self.assertEqual(self.count('alarm_control', 'replay'), 1)
        other = fixture.AlarmManager(self.hass)
        other.store.data = deepcopy(self.manager.store.data)
        await other.async_load()
        resumed = music.AlarmMusic(other, other.alarms[self.alarm['id']], other.runs[self.alarm['id']],
            resolver=self.resolver, server_resolver=self.server_resolver)
        with self.assertRaisesRegex(fixture.model.AlarmError, 'will not be retried'):
            await resumed._replay_stopped({'stop_sequence': 1})
        self.assertEqual(self.count('alarm_control', 'replay'), 1)
        self.assertNotIn('private', str(other.warnings))

    async def test_pending_external_command_waits_for_confirmation_instead_of_blocking(self):
        self.run.update(music_attempt='existing', briefing_attempted=True)
        self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
            resolver=self.resolver, server_resolver=self.server_resolver)
        original = self.command
        statuses = 0
        async def pending_then_confirmed(name, **kwargs):
            nonlocal statuses
            if name.endswith('alarm_control') and kwargs['action'] == 'status':
                statuses += 1
                return {'protocol': 2, 'owned': False,
                        'command_pending' if statuses == 1 else 'dismiss_requested': True}
            if name.endswith('alarm_control') and kwargs['action'] == 'stop':
                self.calls.append((name, deepcopy(kwargs)))
                return {'protocol': 2, 'owned': False, 'released': True}
            return await original(name, **kwargs)
        self.client.send_command = pending_then_confirmed
        self.hass.states.set(self.alarm['speaker'], 'idle')
        with patch.object(fixture.manager_module, 'AlarmMusic', return_value=self.delivery), \
                patch.object(music.asyncio, 'sleep', new=AsyncMock()):
            await self.delivery.play()
        self.assertEqual(statuses, 2)
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertFalse(self.run['music_blocked'])
        self.assertEqual(self.count('alarm_control', 'restore_modes'), 0)

    async def test_false_or_string_external_intent_does_not_dismiss_takeover(self):
        original = self.command
        for marker in (False, 'true', 1, None):
            self.run.update(status='ringing', music_attempt='existing', music_blocked=False)
            self.owned = False
            self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
                resolver=self.resolver, server_resolver=self.server_resolver)
            async def invalid_intent(name, **kwargs):
                result = await original(name, **kwargs)
                if kwargs.get('action') == 'status':
                    result['dismiss_requested'] = marker
                return result
            self.client.send_command = invalid_intent
            await self.delivery.play()
            self.assertEqual(self.run['status'], 'ringing')
        self.assertEqual(self.count('alarm_control', 'stop'), 0)

    async def test_explicit_dismiss_and_sleep_in_cancel_and_stop_scheduled_playback(self):
        for action, status in (('dismiss', 'dismissed'), ('sleep_in', 'sleeping_in')):
            self.alarm['allow_sleep_in'] = True
            self.run.update(status='ringing', music_attempt=None)
            self.run.pop('music_blocked', None)
            self.delivery = music.AlarmMusic(self.manager, self.alarm, self.run,
                resolver=self.resolver, server_resolver=self.server_resolver)
            with patch.object(fixture.manager_module, 'AlarmMusic', return_value=self.delivery):
                self.hass.states.set(self.alarm['speaker'], volume_level=.2)
                self.manager._spawn(self.manager.tasks, self.alarm['id'], self.manager._deliver(self.alarm['id']))
                self.task = self.manager.tasks[self.alarm['id']]
                before = self.count('alarm_control', 'status')
                await self.settle(lambda: self.count('alarm_control', 'status') > before)
                await self.manager.async_action(self.alarm['id'], action)
            self.assertEqual(self.run['status'], status)
            self.assertIsNone(self.run['music_attempt'])
            self.assertFalse(self.manager.owners)

    async def test_saved_test_uses_selected_song_delay_and_normal_snooze_without_saving(self):
        tester = self.manager.music_tests
        tester.resolver = self.resolver
        before = deepcopy(self.manager.alarms)
        self.manager.runs = {}
        # Selected tests are runtime-only, so command assertions for saved runs do
        # not apply to their start. Keep the protocol response realistic instead.
        original_command = self.command
        async def test_command(name, **kwargs):
            if name.endswith('alarm_start'):
                self.calls.append((name, deepcopy(kwargs)))
                return {'protocol': 2, 'status': 'playing'}
            return await original_command(name, **kwargs)
        self.client.send_command = test_command
        with patch.object(fixture.load('ma_audio'), 'resolve_server_id', self.server_resolver):
            await self.manager.async_test(self.alarm['id'], 'PLAY')
            await self.settle(lambda: tester.session['status'] == 'playing' or tester.task.done())
            self.assertEqual(tester.session['status'], 'playing')
            args = next(args for name, args in self.calls if name.endswith('alarm_start'))
            self.assertEqual(args['track_uri'], 'library://track/42')
            self.assertEqual(args['speech_delay'], 7)
            self.assertEqual(tester.session['snooze_seconds'], self.alarm['snooze_minutes'] * 60)
            await tester.async_action(tester.session['id'], 'dismiss')
            await tester.task
        self.assertEqual(self.manager.alarms, before)
        self.assertIsNone(self.manager.store.data)

    async def test_scheduler_delivery_selects_music_without_tone_or_direct_tts(self):
        with patch.object(fixture.manager_module, 'AlarmMusic') as cls:
            cls.return_value.play = AsyncMock()
            self.manager._play_tone = AsyncMock()
            self.manager._speak = AsyncMock()
            self.hass.states.set(self.alarm['speaker'], volume_level=.2)
            await self.manager._deliver(self.alarm['id'])
            cls.return_value.play.assert_awaited_once()
            self.manager._play_tone.assert_not_awaited()
            self.manager._speak.assert_not_awaited()
            self.assertFalse(self.manager.owners)


if __name__ == '__main__':
    unittest.main()
