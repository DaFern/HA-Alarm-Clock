"""Persist exact phone/tag identities and bounded, best-effort clear requests."""

from __future__ import annotations

import asyncio
from copy import deepcopy
import hashlib
import math
import re
from time import time
import uuid

from .const import MAX_ALARMS
from .model import AlarmError

CLEAR_DELAYS = (0, 30, 120)
CLEAR_LIFETIME = 600
MAX_RECORDS = MAX_ALARMS * 4


def tag_for(alarm_id, run):
    occurrence = hashlib.sha256(run["started"].encode()).hexdigest()[:16]
    return f"household_alarms:{alarm_id}:{occurrence}"


class NotificationCleanup:
    """Track identities before publication; service acceptance is not delivery."""

    def __init__(self, manager, sender, *, clock=time):
        self.manager = manager
        self.sender = sender
        self.clock = clock
        self.records = []

    def restore(self, records):
        """Validate optional additive storage without rewriting legacy data."""
        if not isinstance(records, list) or len(records) > MAX_RECORDS:
            raise ValueError("Invalid phone cleanup records")
        seen = set()
        for record in records:
            if not isinstance(record, dict) or set(record) != {
                    "alarm_id", "target", "tag", "attempts", "next_at", "expires"}:
                raise ValueError("Invalid phone cleanup record")
            alarm_id = record["alarm_id"]
            if not isinstance(alarm_id, str) or str(uuid.UUID(alarm_id)) != alarm_id:
                raise ValueError("Invalid phone cleanup alarm")
            if (not isinstance(record["target"], str) or len(record["target"]) > 255
                    or not re.fullmatch(r"notify\.mobile_app_[a-z0-9_]+", record["target"])
                    or not isinstance(record["tag"], str)
                    or not re.fullmatch(r"household_alarms:" + re.escape(alarm_id) + r":[0-9a-f]{16}", record["tag"])
                    or type(record["attempts"]) is not int
                    or not 0 <= record["attempts"] <= len(CLEAR_DELAYS)):
                raise ValueError("Invalid phone cleanup identity or budget")
            for field in ("next_at", "expires"):
                value = record[field]
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ValueError("Invalid phone cleanup deadline")
            if not record["expires"] and (record["attempts"] or record["next_at"]):
                raise ValueError("Invalid phone cleanup phase")
            key = (record["target"], record["tag"])
            if key in seen:
                raise ValueError("Duplicate phone cleanup identity")
            seen.add(key)
        self.records = deepcopy(records)

    def remember(self, alarm_id, target, tag):
        """Call under the manager lock, atomically with the publication save."""
        if (not isinstance(target, str) or len(target) > 255
                or not re.fullmatch(r"notify\.mobile_app_[a-z0-9_]+", target)):
            raise AlarmError("Select one Companion app phone for alarm controls")
        for record in self.records:
            if (record["target"], record["tag"]) == (target, tag):
                return record
        if len(self.records) >= MAX_RECORDS:
            raise AlarmError("Phone notification cleanup is full; check the phone before trying again")
        record = {"alarm_id": alarm_id, "target": target, "tag": tag,
                  "attempts": 0, "next_at": 0, "expires": 0}
        self.records.append(record)
        return record

    def _current(self, record):
        alarm = self.manager.alarms.get(record["alarm_id"])
        run = self.manager.runs.get(record["alarm_id"])
        return bool(alarm and run and alarm.get("phone_enabled")
                    and run["status"] in {"ringing", "snoozed"}
                    and alarm["phone_service"] == record["target"]
                    and tag_for(record["alarm_id"], run) == record["tag"])

    def _referenced(self, record):
        run = self.manager.runs.get(record["alarm_id"])
        shown = self.manager.phone_notifications.shown.get(record["alarm_id"])
        return (shown == (record["target"], record["tag"])
                or bool(run and run.get("phone_target") == record["target"]
                        and tag_for(record["alarm_id"], run) == record["tag"]))

    async def clear(self, alarm_id, target, tag):
        async with self.manager.lock:
            previous = deepcopy(self.records)
            record = self.remember(alarm_id, target, tag)
            if self.records != previous:
                try:
                    await self.manager._save()
                except BaseException:
                    self.records = previous
                    raise
        await self._attempt(record)

    async def retry(self):
        """Driven by the existing scheduler, including after all alarms are deleted."""
        for record in tuple(self.records):
            await self._attempt(record)

    async def _attempt(self, record):
        async with self.manager.lock:
            if (self.manager.closed or not any(row is record for row in self.records)
                    or self._current(record)):
                return
            now = self.clock()
            previous = deepcopy(self.records)
            expired = record["expires"] and now >= record["expires"]
            if expired:
                # Do not discard a budget tombstone while legacy references remain.
                if self._referenced(record):
                    return
                self.records.remove(record)
            elif record["attempts"] >= len(CLEAR_DELAYS) or now < record["next_at"]:
                return
            else:
                if not record["expires"]:
                    record["expires"] = now + CLEAR_LIFETIME
                record["attempts"] += 1
                record["next_at"] = (now + CLEAR_DELAYS[record["attempts"]]
                                     if record["attempts"] < len(CLEAR_DELAYS)
                                     else record["expires"])
            try:
                await self.manager._save()
            except BaseException:
                self.records = previous
                raise
        warning_key = "phone_clear:" + record["tag"] + ":" + record["target"]
        if expired:
            if self.manager.warnings.pop(warning_key, None) is not None:
                self.manager.changed()
            return
        if self.manager.closed or self._current(record):
            return
        # No await separates the final active-identity guard from dispatch.
        try:
            await self.sender(record["target"], {"message": "clear_notification",
                "data": {"tag": record["tag"], "priority": "high", "ttl": 0}})
        except asyncio.CancelledError:
            raise
        except Exception:
            warning = ("Phone alarm notification removal could not be sent; automatic retries have ended. Remove the stale notification on the phone."
                       if record["attempts"] >= len(CLEAR_DELAYS)
                       else "Phone alarm notification removal could not be sent; limited retries are pending. Speaker playback is unchanged.")
            if self.manager.warnings.get(warning_key) != warning:
                self.manager.warnings[warning_key] = warning
                self.manager.changed()
        else:
            if self.manager.warnings.pop(warning_key, None) is not None:
                self.manager.changed()
