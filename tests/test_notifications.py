"""Offline lock-screen control tests; no real phone, push or screen commands."""

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import types
import unittest
from unittest.mock import AsyncMock, patch

import test_alarms as fixture

notifications = fixture.load('notifications')


class PhoneSettingsTests(unittest.TestCase):
    def test_defaults_off_independent_from_help_alerts(self):
        alarm = fixture.model.validate(fixture.config(notify_enabled=True))
        self.assertFalse(alarm['phone_enabled'])
        self.assertEqual(alarm['phone_service'], '')
        for fields in ({'phone_enabled': 'yes'}, {'phone_wake_screen': 1},
                       {'phone_enabled': True}, {'phone_service': 'notify.adults'},
                       {'phone_service': 'script.anything'}):
            with self.subTest(fields=fields), self.assertRaises(fixture.model.AlarmError):
                fixture.model.validate(fixture.config(**fields))

    def test_discovery_only_returns_services_and_android_capability(self):
        hass = fixture.FakeHass()
        hass.services.async_services = lambda: {'notify': {'adults': {}, 'mobile_app_android_phone': {}, 'mobile_app_iphone': {}}}
        hass.config_entries = types.SimpleNamespace(async_entries=lambda domain: [types.SimpleNamespace(
            data={'device_name': 'Android Phone', 'os_name': 'Android', 'webhook_id': 'private-not-returned'})])
        self.assertEqual(notifications.phone_targets(hass), [
            {'service': 'notify.mobile_app_android_phone', 'android': True},
            {'service': 'notify.mobile_app_iphone', 'android': False}])


    def test_ambiguous_registration_never_authorizes_android_screen_command(self):
        hass = fixture.FakeHass()
        hass.services.async_services = lambda: {'notify': {'mobile_app_shared_name': {}}}
        hass.config_entries = types.SimpleNamespace(async_entries=lambda domain: [
            types.SimpleNamespace(data={'device_name': 'Shared Name', 'os_name': platform})
            for platform in ('Android', 'iOS')])
        self.assertEqual(notifications.phone_targets(hass), [{'service': 'notify.mobile_app_shared_name', 'android': False}])


class PhoneControlTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = fixture.FakeHass()
        self.manager = fixture.AlarmManager(self.hass)
        self.alarm = fixture.model.validate(fixture.config(phone_enabled=True,
            phone_service='notify.mobile_app_phone', notify_enabled=False, allow_sleep_in=True))
        self.manager.alarms[self.alarm['id']] = self.alarm
        self.run = fixture.run_at(datetime.now(timezone.utc))
        self.manager.runs[self.alarm['id']] = self.run
        self.phone = self.manager.phone_notifications
        self.clear_now = 1000.0
        self.phone.cleanup.clock = lambda: self.clear_now
        self.android = True
        self.phone.targets = lambda hass: [{'service': self.alarm['phone_service'], 'android': self.android}]
        self.phone.schedule = lambda: None  # Drive updates deterministically except worker tests.

    async def asyncTearDown(self):
        self.manager.closed = True
        await self.phone.async_shutdown()
        for task in self.manager.tasks.values():
            task.cancel()
        await asyncio.gather(*self.manager.tasks.values(), return_exceptions=True)

    async def sync(self):
        await self.phone._sync(self.alarm['id'])

    def messages(self):
        return [data for domain, service, data, kwargs in self.hass.services.calls if domain == 'notify']

    def controls(self):
        return [data for data in self.messages() if isinstance(data.get('data', {}).get('actions'), list)]

    def clears(self):
        return [data for data in self.messages() if data.get('message') == 'clear_notification']

    def action(self, kind):
        return next(row['action'] for row in self.controls()[-1]['data']['actions'] if row['action'].endswith(':' + kind))

    async def press(self, action):
        await self.phone.async_event(types.SimpleNamespace(data={'action': action}))

    async def test_first_ring_persists_nonce_before_pushing_and_requests_screen_on(self):
        async def handler(domain, service, data):
            self.assertTrue(self.manager.store.data['runs'][self.alarm['id']]['phone_token'])
        self.hass.services.handler = handler
        await self.sync()
        data = self.controls()[0]['data']
        self.assertEqual([row['title'] for row in data['actions']], ['Dismiss', 'Snooze 5 min', 'Sleep in'])
        self.assertTrue(all(not row['authenticationRequired'] for row in data['actions']))
        self.assertEqual(data['visibility'], 'public')
        self.assertEqual(data['priority'], 'high')
        self.assertEqual(data['ttl'], 0)
        self.assertTrue(data['persistent'])
        self.assertEqual(self.messages()[-1]['message'], 'command_screen_on')

    async def test_fallback_updates_existing_card_and_preserves_snooze(self):
        await self.sync()
        tag = self.controls()[-1]['data']['tag']
        self.run.update(music_fallback=True)
        await self.sync()
        self.assertEqual(self.controls()[-1]['data']['tag'], tag)
        self.assertIn('fallback chime', self.controls()[-1]['message'])
        self.assertTrue(self.action('snooze'))
        self.run.update(status='snoozed')
        await self.sync()
        self.assertIn('Snoozed until', self.controls()[-1]['message'])

    async def test_repeats_do_not_spam_push_or_screen_wake(self):
        await self.sync()
        before = len(self.messages())
        self.run['cycles'] += 3
        await self.sync()
        self.assertEqual(len(self.messages()), before)

    async def test_playback_failure_replaces_ringing_without_changing_controls_or_waking_again(self):
        await self.sync()
        tag = self.controls()[-1]['data']['tag']
        dismiss, sleep_in = self.action('dismiss'), self.action('sleep_in')
        wakes = sum(row['message'] == 'command_screen_on' for row in self.messages())
        self.run.update(error='Playback stalled; private diagnostic detail', music_blocked=True)
        await self.sync()
        self.assertEqual(len(self.controls()), 2)
        self.assertEqual(self.controls()[-1]['message'], self.alarm['name'] + ' — Playback failed')
        self.assertEqual(self.controls()[-1]['data']['tag'], tag)
        self.assertEqual(self.action('dismiss'), dismiss)
        self.assertEqual(self.action('sleep_in'), sleep_in)
        self.assertEqual([row['title'] for row in self.controls()[-1]['data']['actions']],
                         ['Dismiss', 'Snooze 5 min', 'Sleep in'])
        self.assertEqual(sum(row['message'] == 'command_screen_on' for row in self.messages()), wakes)
        self.assertNotIn('private diagnostic', str(self.messages()))
        self.assertEqual(self.run['status'], 'ringing')
        self.assertFalse(any(domain == 'media_player' for domain, *_ in self.hass.services.calls))
        before = len(self.messages())
        self.run['cycles'] += 1
        self.run['error'] = 'Different private diagnostic detail'
        await self.sync()
        self.assertEqual(len(self.messages()), before)
        await self.press(dismiss)
        await self.sync()
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertEqual(self.messages()[-1]['message'], 'clear_notification')

    async def test_error_or_blocked_flag_alone_shows_failure_and_clearing_both_republishes(self):
        for fields in ({'error': 'Playback failed', 'music_blocked': False},
                       {'error': '', 'music_blocked': True}):
            with self.subTest(fields=fields):
                self.run.update(fields)
                await self.sync()
                self.assertIn('Playback failed', self.controls()[-1]['message'])
                self.run.update(error='', music_blocked=False)
                await self.sync()
                self.assertIn('Alarm ringing', self.controls()[-1]['message'])

    async def test_snoozed_phase_takes_precedence_over_old_playback_failure(self):
        self.run.update(error='Old playback error', music_blocked=False)
        await self.sync()
        self.assertEqual(len(self.messages()), 1)  # No screen wake for failed playback.
        await self.press(self.action('snooze'))
        await self.sync()
        self.assertEqual(self.run['status'], 'snoozed')
        self.assertIn('Snoozed until', self.controls()[-1]['message'])
        self.assertNotIn('Playback failed', self.controls()[-1]['message'])
        self.assertEqual([row['title'] for row in self.controls()[-1]['data']['actions']],
                         ['Dismiss', 'Sleep in'])

    async def test_unconfirmed_snooze_replaces_same_phone_tag_without_sensitive_error(self):
        await self.sync()
        tag = self.controls()[-1]['data']['tag']
        self.run.update(status='snoozed', music_blocked=True, music_stop_pending=True)
        await self.sync()
        self.assertIn('Checking alarm stop', self.controls()[-1]['message'])
        self.run.update(music_stop_pending=False, error='private details')
        await self.sync()
        message = self.controls()[-1]
        self.assertEqual(message['data']['tag'], tag)
        self.assertIn('Snooze failed', message['message'])
        self.assertNotIn('private', message['message'])
        self.assertNotIn('Snoozed until', message['message'])

    async def test_failure_change_during_token_persistence_cannot_publish_a_stale_label(self):
        original = self.phone._persist
        for initial, after in (('', 'New failure'), ('Old failure', '')):
            with self.subTest(initial=initial, after=after):
                self.run['error'] = initial
                self.phone.last.clear()
                self.phone.dirty = False
                before = len(self.messages())
                async def persist(*args, **kwargs):
                    result = await original(*args, **kwargs)
                    self.run['error'] = after
                    return result
                with patch.object(self.phone, '_persist', side_effect=persist):
                    await self.sync()
                self.assertEqual(len(self.messages()), before)
                self.assertTrue(self.phone.dirty)
                await self.sync()
                expected = 'Playback failed' if after else 'Alarm ringing'
                self.assertIn(expected, self.controls()[-1]['message'])

    async def test_disabled_option_sends_nothing_even_with_help_alerts_enabled(self):
        self.alarm.update(phone_enabled=False, notify_enabled=True)
        await self.sync()
        self.assertFalse(self.messages())
        self.assertIsNone(self.manager.store.data)

    async def test_no_notification_for_saved_alarm_without_active_run(self):
        self.manager.runs.clear()
        await self.sync()
        self.assertFalse(self.messages())

    async def test_snooze_consumes_old_actions_updates_tag_and_does_not_wake_again(self):
        await self.sync()
        old_action = self.action('snooze')
        original_token = self.run['phone_token']
        old_tag = self.controls()[-1]['data']['tag']
        await self.press(old_action)
        self.assertEqual(self.run['status'], 'snoozed')
        self.assertNotEqual(self.run['phone_token'], original_token)
        await self.press(old_action)
        self.assertEqual(self.run['snoozes'], 1)
        await self.sync()
        self.assertEqual([row['title'] for row in self.controls()[-1]['data']['actions']], ['Dismiss', 'Sleep in'])
        self.assertEqual(self.controls()[-1]['data']['tag'], old_tag)
        self.assertIn('Snoozed', self.controls()[-1]['message'])
        self.assertEqual(sum(row['message'] == 'command_screen_on' for row in self.messages()), 1)

    async def test_dismiss_from_lock_screen_clears_notification_and_run(self):
        await self.sync()
        dismiss = self.action('dismiss')
        await self.press(dismiss)
        await self.sync()
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertEqual(self.messages()[-1]['message'], 'clear_notification')
        self.assertEqual(sum(row['message'] == 'clear_notification' for row in self.messages()), 1)
        self.assertFalse(self.run['phone_token'])
        await self.press(dismiss)
        self.assertEqual(self.run['status'], 'dismissed')

    async def test_sleep_in_and_sleep_switch_dismissal_also_clear(self):
        for index, status in enumerate(('sleeping_in', 'dismissed', 'missed')):
            self.run['started'] = (datetime.now(timezone.utc) + timedelta(days=index)).isoformat()
            self.run.update(status='ringing', phone_token='', phone_target='')
            self.phone.last.clear()
            await self.sync()
            self.run['status'] = status
            await self.sync()
            self.assertEqual(self.messages()[-1]['message'], 'clear_notification')

    async def test_snooze_limit_disabled_and_deadline_hide_button_and_reject_forgery(self):
        for fields in ({'snooze_enabled': False}, {'max_snoozes': 0}):
            self.alarm.update(fields)
            self.phone.last.clear()
            await self.sync()
            self.assertEqual([row['title'] for row in self.controls()[-1]['data']['actions']], ['Dismiss', 'Sleep in'])
            await self.press(self.action('dismiss').replace(':dismiss', ':snooze'))
            self.assertEqual(self.run['snoozes'], 0)
        self.alarm.update(snooze_enabled=True, max_snoozes=3, time='07:00', deadline='07:30')
        now = datetime.now(timezone.utc).replace(hour=7, minute=31)
        self.run.update(started=now.replace(hour=7, minute=0).isoformat())
        with patch.object(notifications.dt_util, 'now', return_value=now):
            self.phone.last.clear()
            await self.sync()
            self.assertEqual([row['title'] for row in self.controls()[-1]['data']['actions']], ['Dismiss', 'Sleep in'])

    async def test_old_occurrence_and_wrong_alarm_tokens_are_rejected(self):
        await self.sync()
        old = self.action('dismiss')
        replacement = fixture.run_at(datetime.now(timezone.utc) + timedelta(days=1))
        self.manager.runs[self.alarm['id']] = replacement
        await self.press(old)
        self.assertEqual(replacement['status'], 'ringing')
        await self.press(old.replace(self.alarm['id'], 'different-alarm'))
        self.assertEqual(replacement['status'], 'ringing')

    async def test_restart_republishes_snooze_nonce_but_keeps_occurrence_dismiss(self):
        await self.sync()
        old = self.action('dismiss')
        old_snooze = self.action('snooze')
        previous = self.run['phone_token']
        restarted = notifications.AlarmNotifications(self.manager, targets=self.phone.targets)
        await restarted._sync(self.alarm['id'])
        self.assertNotEqual(self.run['phone_token'], previous)
        await self.press(old_snooze)
        self.assertEqual(self.run['status'], 'ringing')
        await self.press(old)
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertFalse(any(domain == 'media_player' for domain, *_ in self.hass.services.calls))

    async def test_unknown_or_ios_target_gets_controls_but_never_android_command(self):
        self.android = False
        await self.sync()
        self.assertEqual(len(self.controls()), 1)
        self.assertFalse(any(row['message'] == 'command_screen_on' for row in self.messages()))
        self.assertIn('Android', self.manager.warnings['phone:' + self.alarm['id']])

    async def test_wake_option_can_be_disabled(self):
        self.alarm['phone_wake_screen'] = False
        await self.sync()
        self.assertEqual(len(self.messages()), 1)

    async def test_persistence_failure_prevents_any_push(self):
        self.manager.store.fail = True
        with self.assertRaises(OSError):
            await self.sync()
        self.assertFalse(self.messages())
        self.assertNotIn('phone_token', self.run)

    async def test_push_failure_is_bounded_and_never_blocks_alarm_task(self):
        async def fail(*args):
            raise OSError('private endpoint and token')
        self.hass.services.handler = fail
        self.phone.dirty = True
        await self.phone._work()
        self.assertIn('phone:' + self.alarm['id'], self.manager.warnings)
        self.assertNotIn('private', self.manager.warnings['phone:' + self.alarm['id']])
        self.assertEqual(self.run['status'], 'ringing')
        before = len(self.messages())
        self.phone.dirty = True
        await self.phone._work()
        self.assertEqual(len(self.messages()), before)

    async def test_tokens_not_exposed_in_card_snapshot(self):
        await self.sync()
        snapshot = self.manager.snapshot()
        self.assertNotIn('phone_token', snapshot['alarms'][0]['run'])
        self.assertNotIn('phone_dismiss_token', snapshot['alarms'][0]['run'])
        self.assertNotIn('phone_sleep_in_token', snapshot['alarms'][0]['run'])
        self.assertNotIn(self.run['phone_token'], str(snapshot))
        self.assertNotIn(self.run['phone_dismiss_token'], str(snapshot))
        self.assertNotIn(self.run['phone_sleep_in_token'], str(snapshot))

    async def test_malformed_foreign_and_missing_actions_are_ignored(self):
        await self.sync()
        for action in (None, {}, 'SNOOZE', 'HOUSEHOLD_ALARM:bad:x:dismiss', 'x' * 1000):
            await self.press(action)
        self.assertEqual(self.run['status'], 'ringing')

    async def test_deleted_alarm_clears_only_its_own_tag(self):
        await self.sync()
        tag = self.controls()[0]['data']['tag']
        self.manager.alarms.clear()
        self.manager.runs.clear()
        await self.sync()
        self.assertEqual(self.messages()[-1], {'message': 'clear_notification',
                                             'data': {'tag': tag, 'priority': 'high', 'ttl': 0}})

    async def test_identity_and_attempt_are_saved_before_urgent_clear_dispatch(self):
        async def handler(domain, service, data):
            records = self.manager.store.data['phone_notifications']
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]['target'], self.alarm['phone_service'])
            self.assertEqual(records[0]['tag'], data['data']['tag'])
            if data['message'] == 'clear_notification':
                self.assertEqual(records[0]['attempts'], 1)
                self.assertEqual(data['data']['priority'], 'high')
                self.assertEqual(data['data']['ttl'], 0)
        self.alarm['phone_wake_screen'] = False
        self.hass.services.handler = handler
        await self.sync()
        await self.press(self.action('dismiss'))
        await self.sync()
        self.assertEqual(len(self.clears()), 1)
        self.assertEqual(len(self.manager.store.data['phone_notifications']), 1)
        self.assertFalse(self.run['phone_target'])

    async def test_accepted_clear_keeps_bounded_retry_budget_without_spamming(self):
        await self.sync()
        await self.press(self.action('dismiss'))
        await self.sync()
        original = deepcopy(self.clears()[0])
        for now, expected in ((1029, 1), (1030, 2), (1149, 2), (1150, 3),
                              (1151, 3), (1599, 3), (1600, 3), (1800, 3)):
            self.clear_now = now
            await self.phone.cleanup.retry()
            self.assertEqual(len(self.clears()), expected, now)
            self.assertTrue(all(row == original for row in self.clears()))
        self.assertFalse(self.phone.cleanup.records)
        self.assertFalse(self.manager.store.data['phone_notifications'])
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertFalse(any(domain == 'media_player' for domain, *_ in self.hass.services.calls))

    async def test_offline_clear_is_retried_but_not_indefinitely_or_with_private_errors(self):
        await self.sync()
        async def offline(domain, service, data):
            if data['message'] == 'clear_notification':
                raise OSError('private endpoint and token')
        self.hass.services.handler = offline
        await self.press(self.action('dismiss'))
        await self.sync()
        for now in (1030, 1150, 1151, 1200):
            self.clear_now = now
            await self.phone.cleanup.retry()
        self.assertEqual(len(self.clears()), 3)
        self.assertEqual(self.phone.cleanup.records[0]['attempts'], 3)
        self.assertTrue(any('retries have ended' in text for text in self.manager.warnings.values()))
        self.assertNotIn('private', str(self.manager.warnings))
        self.assertFalse(self.run['phone_token'])
        self.assertEqual(self.run['status'], 'dismissed')

    async def test_storage_failure_prevents_clear_and_rolls_back_budget(self):
        await self.sync()
        self.run['status'] = 'dismissed'
        self.manager.store.fail = True
        with self.assertRaises(OSError):
            await self.sync()
        self.assertFalse(self.clears())
        self.assertEqual(self.phone.cleanup.records[0]['attempts'], 0)
        self.assertEqual(self.phone.cleanup.records[0]['expires'], 0)
        self.assertTrue(self.run['phone_target'])
        self.manager.store.fail = False
        await self.sync()
        self.assertEqual(len(self.clears()), 1)

    async def test_restart_preserves_retry_budget_and_deadline_after_accepted_clear(self):
        await self.sync()
        await self.press(self.action('dismiss'))
        await self.sync()
        saved = deepcopy(self.manager.store.data)
        other = fixture.AlarmManager(self.hass)
        other.store.data = saved
        await other.async_load()
        phone = other.phone_notifications
        phone.schedule = lambda: None
        phone.cleanup.clock = lambda: self.clear_now
        self.assertEqual(phone.cleanup.records[0]['attempts'], 1)
        await phone.cleanup.retry()
        self.assertEqual(len(self.clears()), 1)
        self.clear_now = 1030
        await phone.cleanup.retry()
        self.clear_now = 1150
        await phone.cleanup.retry()
        self.assertEqual(len(self.clears()), 3)
        self.assertEqual(phone.cleanup.records[0]['attempts'], 3)
        self.assertEqual(phone.cleanup.records[0]['expires'], 1600)

    async def test_crash_after_terminal_save_before_clear_still_retains_identity(self):
        await self.sync()
        tag = self.controls()[0]['data']['tag']
        await self.press(self.action('dismiss'))  # Worker has not run yet.
        other = fixture.AlarmManager(self.hass)
        other.store.data = deepcopy(self.manager.store.data)
        await other.async_load()
        other.phone_notifications.schedule = lambda: None
        other.phone_notifications.cleanup.clock = lambda: self.clear_now
        other.phone_notifications.dirty = True
        await other.phone_notifications._work()
        self.assertEqual(len(self.clears()), 1)
        self.assertEqual(self.clears()[0]['data']['tag'], tag)

    async def test_deleted_alarm_and_empty_registry_do_not_drop_pending_cleanup(self):
        await self.sync()
        tag = self.controls()[0]['data']['tag']
        await self.press(self.action('dismiss'))
        await self.manager.async_delete(self.alarm['id'], self.manager.revision)
        other = fixture.AlarmManager(self.hass)
        other.store.data = deepcopy(self.manager.store.data)
        await other.async_load()
        phone = other.phone_notifications
        phone.cleanup.clock = lambda: self.clear_now
        self.assertFalse(other.alarms)
        self.assertFalse(other.runs)
        phone.schedule()
        await phone.task
        self.assertEqual(len(self.clears()), 1)
        self.assertEqual(self.clears()[0]['data']['tag'], tag)
        self.assertTrue(phone.cleanup.records)

    async def test_new_occurrence_is_never_cleared_by_old_retry(self):
        await self.sync()
        old_tag = self.controls()[0]['data']['tag']
        await self.press(self.action('dismiss'))
        await self.sync()
        self.manager.runs[self.alarm['id']] = fixture.run_at(datetime.now(timezone.utc) + timedelta(days=1))
        await self.sync()
        new_tag = self.controls()[-1]['data']['tag']
        self.assertNotEqual(old_tag, new_tag)
        self.clear_now = 1030
        await self.phone.cleanup.retry()
        self.assertEqual(len(self.clears()), 2)
        self.assertTrue(all(row['data']['tag'] == old_tag for row in self.clears()))
        self.assertEqual(self.manager.runs[self.alarm['id']]['status'], 'ringing')

    async def test_old_phone_retry_never_targets_replacement_phone(self):
        await self.sync()
        self.alarm['phone_service'] = 'notify.mobile_app_replacement'
        await self.sync()
        self.clear_now = 1030
        await self.phone.cleanup.retry()
        clears = [(service, data) for domain, service, data, kwargs in self.hass.services.calls
                  if data.get('message') == 'clear_notification']
        self.assertEqual(len(clears), 2)
        self.assertTrue(all(service == 'mobile_app_phone' for service, _ in clears))
        self.assertEqual(self.run['phone_target'], 'notify.mobile_app_replacement')

    async def test_reactivated_same_phone_identity_suppresses_pending_clear(self):
        await self.sync()
        self.alarm['phone_service'] = 'notify.mobile_app_replacement'
        await self.sync()
        self.alarm['phone_service'] = 'notify.mobile_app_phone'
        await self.sync()
        before = sum(service == 'mobile_app_phone' and data.get('message') == 'clear_notification'
                     for domain, service, data, kwargs in self.hass.services.calls)
        self.clear_now = 1030
        await self.phone.cleanup.retry()
        after = sum(service == 'mobile_app_phone' and data.get('message') == 'clear_notification'
                    for domain, service, data, kwargs in self.hass.services.calls)
        self.assertEqual(after, before)

    async def test_clear_guard_is_rechecked_after_persistence_await(self):
        await self.sync()
        self.run['status'] = 'dismissed'
        original = self.manager.store.async_save
        async def reactivate(data):
            await original(data)
            self.run['status'] = 'ringing'
        with patch.object(self.manager.store, 'async_save', side_effect=reactivate):
            await self.sync()
        self.assertFalse(self.clears())
        self.assertTrue(self.run['phone_target'])
        self.assertTrue(self.run['phone_dismiss_token'])

    async def test_cancelled_uncertain_clear_keeps_persisted_attempt_without_burst_retry(self):
        await self.sync()
        await self.press(self.action('dismiss'))
        entered = asyncio.Event()
        async def pending(domain, service, data):
            if data['message'] == 'clear_notification':
                entered.set()
                await asyncio.Event().wait()
        self.hass.services.handler = pending
        task = asyncio.create_task(self.sync())
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(self.manager.store.data['phone_notifications'][0]['attempts'], 1)
        self.hass.services.handler = None
        await self.sync()
        self.assertEqual(len(self.clears()), 1)
        self.clear_now = 1030
        await self.phone.cleanup.retry()
        self.assertEqual(len(self.clears()), 2)

    async def test_delayed_tick_does_not_catch_up_multiple_clear_attempts(self):
        await self.sync()
        await self.press(self.action('dismiss'))
        await self.sync()
        self.clear_now = 1400
        await self.phone.cleanup.retry()
        await self.phone.cleanup.retry()
        self.assertEqual(len(self.clears()), 2)
        self.assertEqual(self.phone.cleanup.records[0]['next_at'], 1520)
        self.clear_now = 1700
        await self.phone.cleanup.retry()
        self.assertEqual(len(self.clears()), 2)  # Expired instead of another late send.

    async def test_cleanup_records_are_private_and_legacy_data_loads_without_rewrite(self):
        await self.sync()
        self.assertNotIn('phone_notifications', self.manager.snapshot())
        saved = deepcopy(self.manager.store.data)
        saved.pop('phone_notifications')
        other = fixture.AlarmManager(self.hass)
        other.store.data = deepcopy(saved)
        await other.async_load()
        self.assertFalse(other.phone_notifications.cleanup.records)
        self.assertEqual(other.store.data, saved)
        other.phone_notifications.schedule = lambda: None
        other.phone_notifications.cleanup.clock = lambda: self.clear_now
        other.runs[self.alarm['id']]['status'] = 'dismissed'
        await other.phone_notifications._sync(self.alarm['id'])
        self.assertEqual(len(self.clears()), 1)

    async def test_invalid_cleanup_storage_is_rejected_without_overwriting(self):
        await self.sync()
        saved = deepcopy(self.manager.store.data)
        record = saved['phone_notifications'][0]
        bad = [None, {}, [record, record], [{**record, 'attempts': True}],
               [{**record, 'attempts': 4}], [{**record, 'next_at': float('nan')}],
               [{**record, 'target': 'notify.everyone'}], [{**record, 'tag': 'wrong-tag'}],
               [{**record, 'alarm_id': 'not-an-alarm'}], [{**record, 'alarm_id': []}],
               [{**record, 'extra': 'unexpected'}], [record] * 401]
        for records in bad:
            with self.subTest(records=records):
                other = fixture.AlarmManager(self.hass)
                other.store.data = {**deepcopy(saved), 'phone_notifications': records}
                before = deepcopy(other.store.data)
                with self.assertRaises(fixture.HAError):
                    await other.async_load()
                self.assertEqual(other.store.data, before)

    async def test_publication_failure_rolls_back_identity_ledger_too(self):
        self.manager.store.fail = True
        with self.assertRaises(OSError):
            await self.sync()
        self.assertFalse(self.phone.cleanup.records)
        self.assertFalse(self.messages())

    async def test_clock_rollback_and_shutdown_do_not_spend_extra_clear_attempts(self):
        await self.sync()
        await self.press(self.action('dismiss'))
        await self.sync()
        self.clear_now = 900
        await self.phone.cleanup.retry()
        self.assertEqual(len(self.clears()), 1)
        self.manager.closed = True
        self.clear_now = 1030
        await self.phone.cleanup.retry()
        self.assertEqual(len(self.clears()), 1)
        self.assertEqual(self.phone.cleanup.records[0]['attempts'], 1)

    async def test_identity_capacity_refuses_publication_without_evicting_other_records(self):
        cleanup_module = fixture.load('notification_cleanup')
        with patch.object(cleanup_module, 'MAX_RECORDS', 0):
            with self.assertRaises(fixture.model.AlarmError):
                await self.sync()
        self.assertFalse(self.messages())
        self.assertFalse(self.phone.cleanup.records)
        self.assertNotIn('phone_token', self.run)

    async def test_uncertain_initial_push_keeps_identity_for_terminal_cleanup(self):
        async def uncertain(domain, service, data):
            raise OSError('push accepted but reply lost')
        self.hass.services.handler = uncertain
        with self.assertRaises(OSError):
            await self.sync()
        tag = self.controls()[0]['data']['tag']
        self.assertTrue(self.run['phone_target'])
        self.assertEqual(len(self.phone.cleanup.records), 1)
        self.run['status'] = 'dismissed'
        self.hass.services.handler = None
        await self.sync()
        self.assertEqual(self.clears()[0]['data']['tag'], tag)

    async def test_repeated_clear_calls_do_not_reset_exhausted_occurrence_budget(self):
        await self.sync()
        tag = self.controls()[0]['data']['tag']
        await self.press(self.action('dismiss'))
        await self.sync()
        for now in (1030, 1150):
            self.clear_now = now
            await self.phone.cleanup.retry()
        for _ in range(4):
            await self.phone._clear(self.alarm['id'], self.alarm['phone_service'], tag)
        self.assertEqual(len(self.clears()), 3)
        self.assertEqual(self.phone.cleanup.records[0]['attempts'], 3)

    async def test_expired_failed_cleanup_releases_record_and_its_warning_without_sending(self):
        await self.sync()
        async def offline(domain, service, data):
            raise OSError('offline')
        self.hass.services.handler = offline
        self.run['status'] = 'dismissed'
        await self.sync()
        self.assertTrue(any(key.startswith('phone_clear:') for key in self.manager.warnings))
        self.clear_now = 1600
        await self.phone.cleanup.retry()
        self.assertEqual(len(self.clears()), 1)
        self.assertFalse(self.phone.cleanup.records)
        self.assertFalse(any(key.startswith('phone_clear:') for key in self.manager.warnings))

    async def test_simultaneous_duplicate_snooze_actions_only_apply_once(self):
        await self.sync()
        action = self.action('snooze')
        await asyncio.gather(self.press(action), self.press(action))
        self.assertEqual(self.run['snoozes'], 1)
        self.assertEqual(self.run['status'], 'snoozed')

    async def test_phone_action_storage_failure_keeps_alarm_active_and_surfaces_warning(self):
        await self.sync()
        self.manager.store.fail = True
        await self.press(self.action('dismiss'))
        self.assertEqual(self.manager.runs[self.alarm['id']]['status'], 'ringing')
        self.assertIn('not confirmed', self.manager.warnings['phone:' + self.alarm['id']])

    async def test_screen_wake_failure_does_not_remove_submitted_controls_or_retry_audio(self):
        async def handler(domain, service, data):
            if data['message'] == 'command_screen_on':
                raise OSError('private screen transport')
        self.hass.services.handler = handler
        await self.sync()
        self.assertEqual(len(self.controls()), 1)
        self.assertIn('screen wake', self.manager.warnings['phone:' + self.alarm['id']])
        self.assertNotIn('private', str(self.manager.warnings))
        before = len(self.messages())
        await self.sync()
        self.assertEqual(len(self.messages()), before)

    async def test_scheduler_resume_rotates_snooze_token_but_old_dismiss_still_works(self):
        self.run['status'] = 'snoozed'
        await self.sync()
        previous = self.run['phone_token']
        old = self.action('dismiss')
        now = datetime.now(timezone.utc)
        self.run['next_ring'] = (now - timedelta(seconds=1)).isoformat()
        self.alarm['enabled'] = True
        self.manager._deliver = AsyncMock()
        await self.manager._tick(now)
        self.assertEqual(self.run['status'], 'ringing')
        self.assertNotEqual(self.run['phone_token'], previous)
        await self.press(old)
        self.assertEqual(self.run['status'], 'dismissed')

    async def test_initial_dismiss_survives_snooze_and_resume_even_if_push_update_is_lost(self):
        await self.sync()
        original_dismiss = self.action('dismiss')
        original_snooze = self.action('snooze')
        await self.press(original_snooze)
        await self.sync()
        self.assertEqual(self.action('dismiss'), original_dismiss)
        now = datetime.now(timezone.utc)
        self.run['next_ring'] = (now - timedelta(seconds=1)).isoformat()
        self.alarm['enabled'] = True
        self.manager._deliver = AsyncMock()
        await self.manager._tick(now)
        # The phone still displays the first notification, not the new phase.
        await self.press(original_dismiss)
        self.assertEqual(self.run['status'], 'dismissed')
        await self.press(original_snooze)
        self.assertEqual(self.run['snoozes'], 1)

    async def test_old_dismiss_also_works_while_snoozed_and_duplicate_is_harmless(self):
        await self.sync()
        dismiss = self.action('dismiss')
        await self.press(self.action('snooze'))
        await asyncio.gather(self.press(dismiss), self.press(dismiss))
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertEqual(self.run['snoozes'], 1)

    async def test_dismiss_token_cannot_be_reused_to_snooze_or_snooze_token_to_dismiss(self):
        await self.sync()
        await self.press(self.action('dismiss').replace(':dismiss', ':snooze'))
        await self.press(self.action('snooze').replace(':snooze', ':dismiss'))
        self.assertEqual(self.run['status'], 'ringing')
        self.assertEqual(self.run['snoozes'], 0)

    async def test_phone_target_change_invalidates_old_dismiss(self):
        await self.sync()
        old = self.action('dismiss')
        self.alarm['phone_service'] = 'notify.mobile_app_other_phone'
        await self.sync()
        new = self.action('dismiss')
        self.assertNotEqual(old, new)
        await self.press(old)
        self.assertEqual(self.run['status'], 'ringing')
        await self.press(new)
        self.assertEqual(self.run['status'], 'dismissed')

    async def test_failed_phase_notification_update_does_not_revoke_occurrence_dismiss(self):
        await self.sync()
        old = self.action('dismiss')
        await self.press(self.action('snooze'))
        self.hass.services.handler = AsyncMock(side_effect=OSError('push unavailable'))
        with self.assertRaises(OSError):
            await self.sync()
        self.hass.services.handler = None
        await self.press(old)
        self.assertEqual(self.run['status'], 'dismissed')

    async def test_sleep_in_button_stays_during_snooze_and_clears_without_sleep_switch_change(self):
        self.alarm.update(bedtime_entity='input_boolean.bedtime')
        self.hass.states.set('input_boolean.bedtime', 'on')
        await self.sync()
        sleep_in = self.action('sleep_in')
        await self.press(self.action('snooze'))
        await self.sync()
        self.assertEqual(self.action('sleep_in'), sleep_in)
        self.assertFalse(any(row['action'].endswith(':snooze') for row in self.controls()[-1]['data']['actions']))
        await self.press(sleep_in)
        await self.sync()
        self.assertEqual(self.run['status'], 'sleeping_in')
        self.assertTrue(self.alarm['allow_sleep_in'])
        self.assertFalse(self.run['phone_sleep_in_token'])
        self.assertEqual(self.messages()[-1]['message'], 'clear_notification')
        self.assertFalse(any(domain == 'input_boolean' for domain, *_ in self.hass.services.calls))
        await self.press(sleep_in)
        self.assertEqual(self.run['status'], 'sleeping_in')

    async def test_asleep_hides_dismiss_but_keeps_only_permitted_snooze_and_sleep_in(self):
        self.alarm['bedtime_entity'] = 'input_boolean.bedtime'
        self.hass.states.set('input_boolean.bedtime', 'on')
        await self.sync()
        self.assertEqual([row['title'] for row in self.controls()[-1]['data']['actions']],
                         ['Snooze 5 min', 'Sleep in'])
        self.assertIn('Still asleep', self.controls()[-1]['message'])
        self.alarm['allow_sleep_in'] = False
        await self.sync()
        self.assertEqual([row['title'] for row in self.controls()[-1]['data']['actions']],
                         ['Snooze 5 min'])
        self.alarm['snooze_enabled'] = False
        await self.sync()
        self.assertEqual(self.controls()[-1]['data']['actions'], [])
        self.assertNotIn('choose Sleep in', self.controls()[-1]['message'])
        self.assertEqual(self.run['status'], 'ringing')
        self.assertFalse(self.clears())

    async def test_stale_dismiss_button_cannot_bypass_live_asleep_state_or_clear_notification(self):
        self.alarm['bedtime_entity'] = 'input_boolean.bedtime'
        self.hass.states.set('input_boolean.bedtime', 'off')
        await self.sync()
        old_dismiss = self.action('dismiss')
        for status in ('ringing', 'snoozed'):
            self.run['status'] = status
            self.hass.states.set('input_boolean.bedtime', 'on')
            before = deepcopy(self.run)
            await self.press(old_dismiss)
            self.assertEqual(self.run, before)
            await self.sync()
            self.assertFalse(any(row['action'].endswith(':dismiss')
                                 for row in self.controls()[-1]['data']['actions']))
        self.assertFalse(self.clears())
        self.hass.states.set('input_boolean.bedtime', 'off')
        await self.press(old_dismiss)
        self.assertEqual(self.run['status'], 'dismissed')
        await self.sync()
        self.assertTrue(self.clears())

    async def test_sleep_change_updates_same_occurrence_without_repeat_push_spam(self):
        self.alarm['bedtime_entity'] = 'input_boolean.bedtime'
        self.hass.states.set('input_boolean.bedtime', 'on')
        await self.sync()
        first = self.controls()[-1]['data']['tag']
        await self.sync()
        self.assertEqual(len(self.controls()), 1)
        self.hass.states.set('input_boolean.bedtime', 'off')
        await self.sync()
        self.assertEqual(len(self.controls()), 2)
        self.assertEqual(self.controls()[-1]['data']['tag'], first)
        self.assertEqual(self.action('dismiss').split(':')[-1], 'dismiss')
        self.assertNotIn('Still asleep', self.controls()[-1]['message'])
        self.assertFalse(self.clears())

    async def test_sleep_state_change_during_save_does_not_publish_stale_dismiss_button(self):
        self.alarm['bedtime_entity'] = 'input_boolean.bedtime'
        self.hass.states.set('input_boolean.bedtime', 'off')
        original = self.manager.store.async_save
        async def asleep_during_save(data):
            await original(data)
            self.hass.states.set('input_boolean.bedtime', 'on')
        with patch.object(self.manager.store, 'async_save', side_effect=asleep_during_save):
            await self.sync()
        self.assertFalse(self.controls())
        self.assertTrue(self.phone.dirty)
        await self.sync()
        self.assertFalse(any(row['action'].endswith(':dismiss')
                             for row in self.controls()[-1]['data']['actions']))

    async def test_awake_glitch_does_not_clear_phone_notification_before_stable_auto_dismiss(self):
        self.alarm.update(enabled=True, bedtime_entity='input_boolean.bedtime')
        now = datetime.now(timezone.utc)
        self.run['next_ring'] = (now + timedelta(hours=1)).isoformat()
        self.hass.states.set('input_boolean.bedtime', 'on', last_changed=now - timedelta(hours=1))
        await self.sync()
        tag = self.controls()[-1]['data']['tag']
        self.hass.states.set('input_boolean.bedtime', 'off', last_changed=now)
        await self.manager._tick(now + timedelta(seconds=.2))
        await self.sync()
        self.hass.states.set('input_boolean.bedtime', 'on', last_changed=now + timedelta(seconds=.34))
        await self.manager._tick(now + timedelta(seconds=10))
        await self.sync()
        self.assertEqual(self.run['status'], 'ringing')
        self.assertFalse(self.clears())
        self.assertEqual(self.controls()[-1]['data']['tag'], tag)
        self.hass.states.set('input_boolean.bedtime', 'off', last_changed=now + timedelta(seconds=20))
        await self.manager._tick(now + timedelta(seconds=49))
        await self.sync()
        self.assertFalse(self.clears())
        await self.manager._tick(now + timedelta(seconds=50))
        await self.sync()
        self.assertEqual(self.run['status'], 'dismissed')
        self.assertEqual(self.clears()[0]['data']['tag'], tag)

    async def test_sleep_in_hidden_and_old_action_rejected_when_permission_is_removed(self):
        await self.sync()
        old = self.action('sleep_in')
        self.alarm['allow_sleep_in'] = False
        await self.press(old)
        self.assertEqual(self.run['status'], 'ringing')
        await self.sync()
        self.assertFalse(self.run['phone_sleep_in_token'])
        self.assertEqual([row['title'] for row in self.controls()[-1]['data']['actions']], ['Dismiss', 'Snooze 5 min'])

    async def test_school_mode_hides_and_rejects_sleep_in_even_with_old_permission_and_token(self):
        await self.sync()
        old = self.action('sleep_in')
        self.alarm['mode'] = 'school'
        await self.press(old)
        self.assertEqual(self.run['status'], 'ringing')
        await self.sync()
        self.assertFalse(any(row['action'].endswith(':sleep_in') for row in self.controls()[-1]['data']['actions']))

    async def test_sleep_in_token_is_separate_from_dismiss_and_snooze_tokens(self):
        await self.sync()
        sleep_in, dismiss, snooze = self.action('sleep_in'), self.action('dismiss'), self.action('snooze')
        self.assertEqual(len({value.split(':')[2] for value in (sleep_in, dismiss, snooze)}), 3)
        for action in (sleep_in.replace(':sleep_in', ':dismiss'), sleep_in.replace(':sleep_in', ':snooze'),
                       dismiss.replace(':dismiss', ':sleep_in'), snooze.replace(':snooze', ':sleep_in')):
            await self.press(action)
            self.assertEqual(self.run['status'], 'ringing')

    async def test_sleep_in_survives_resume_and_same_occurrence_restart(self):
        await self.sync()
        old = self.action('sleep_in')
        await self.press(self.action('snooze'))
        await self.sync()
        now = datetime.now(timezone.utc)
        self.run['next_ring'] = (now - timedelta(seconds=1)).isoformat()
        self.alarm['enabled'] = True
        self.manager._deliver = AsyncMock()
        await self.manager._tick(now)
        restarted = notifications.AlarmNotifications(self.manager, targets=self.phone.targets)
        await restarted._sync(self.alarm['id'])
        self.assertEqual(self.action('sleep_in'), old)
        await self.press(old)
        self.assertEqual(self.run['status'], 'sleeping_in')

    async def test_old_occurrence_and_changed_phone_target_sleep_in_are_rejected(self):
        await self.sync()
        old = self.action('sleep_in')
        self.alarm['phone_service'] = 'notify.mobile_app_other'
        await self.sync()
        await self.press(old)
        self.assertEqual(self.run['status'], 'ringing')
        current = self.action('sleep_in')
        self.manager.runs[self.alarm['id']] = fixture.run_at(datetime.now(timezone.utc) + timedelta(days=1))
        await self.press(current)
        self.assertEqual(self.manager.runs[self.alarm['id']]['status'], 'ringing')

    async def test_worker_is_background_and_shutdown_cancels_pending_push(self):
        gate = asyncio.Event()
        async def handler(*args):
            await gate.wait()
        self.hass.services.handler = handler
        self.phone.schedule = types.MethodType(notifications.AlarmNotifications.schedule, self.phone)
        self.phone.schedule()
        for _ in range(50):
            await asyncio.sleep(0)
            if self.messages():
                break
        self.assertTrue(self.messages())
        self.assertFalse(self.phone.task.done())
        self.manager.closed = True
        await self.phone.async_shutdown()
        self.assertTrue(self.phone.task.cancelled())


if __name__ == '__main__':
    unittest.main()
