"""Opt-in, HMAC-authenticated local-only receiver for My Radio snooze."""
import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import time
from pathlib import Path
from aiohttp.web import Request, Response
from homeassistant.components import webhook
from .model import AlarmError

_LOGGER = logging.getLogger(__name__)
_DOMAIN = b'household-alarm-snooze-v1/'
_HEX = re.compile('[0-9a-f]{64}', re.ASCII)
_PLAYER = re.compile(r'media_player\.[a-z0-9_]+', re.ASCII)


def _sign(key, kind, body):
    return hmac.new(key, _DOMAIN + kind + b'\0' + body, hashlib.sha256).hexdigest()


def _settings(path):
    try:
        c = Path(path).read_text(encoding='utf-8')
    except FileNotFoundError:
        return None
    v = json.loads(c)
    secret, source, mapping = v['key'], v['source'], v['speakers']
    if not isinstance(secret, str) or not _HEX.fullmatch(secret) or not isinstance(mapping, dict) or not mapping:
        raise ValueError('Invalid key or mapping')
    source = str(ipaddress.IPv4Address(source))
    if not all(_HEX.fullmatch(k) and isinstance(s, str) and _PLAYER.fullmatch(s) for k, s in mapping.items()):
        raise ValueError('Invalid speaker binding')
    return bytes.fromhex(secret), source, mapping


async def async_register_voice_snooze(hass, manager):
    try:
        settings = await hass.async_add_executor_job(_settings, hass.config.path('echo_snooze_private.json'))
        if settings is None:
            return None
        key, source, mapping = settings
        hook_id = 'household_alarm_snooze_' + _sign(key, b'path', b'')[:32]
    except (OSError, ValueError, TypeError, KeyError):
        _LOGGER.warning('Invalid optional Echo snooze configuration; voice snooze disabled')
        return None
    seen = {}

    async def receive(_hass, _hook, request):
        if not isinstance(request, Request) or request.remote != source or request.headers.get('X-Forwarded-For'):
            return Response(status=403)
        size = request.content_length
        if size is None or not 0 < size <= 512 or request.headers.get('Content-Encoding'):
            return Response(status=400)
        try:
            body = await asyncio.wait_for(request.content.readexactly(size), timeout=0.75)
        except (TimeoutError, asyncio.IncompleteReadError):
            return Response(status=400)
        proof = request.headers.get('X-Snooze-Signature', '')
        if not _HEX.fullmatch(proof) or not hmac.compare_digest(proof, _sign(key, b'req', body)):
            return Response(status=403)
        try:
            pairs = json.loads(body, object_pairs_hook=list)
            packet = dict(pairs)
            rid, origin, issued = (packet[k] for k in ('request', 'origin', 'time'))
            if not body.lstrip().startswith(b'{') or len(pairs) != 3 or len(packet) != 3 or type(issued) is not int:
                raise ValueError
            if not all(isinstance(x, str) and _HEX.fullmatch(x) for x in (rid, origin)) or not -2 <= time.time()-issued <= 15:
                raise ValueError
        except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
            return Response(status=400)
        now = time.monotonic()
        for old in [k for k, expiry in seen.items() if expiry < now]:
            del seen[old]
        if rid in seen or len(seen) >= 256:
            return Response(status=409)
        seen[rid] = now + 60
        try:
            accepted = bool(mapping.get(origin)) and await manager.async_snooze_speaker(mapping[origin]) is True
        except AlarmError:
            accepted = False
        result = json.dumps({'request': rid, 'accepted': accepted}, separators=(',', ':')).encode()
        return Response(body=result, content_type='application/json', headers={'X-Snooze-Signature': _sign(key, b'ack', result)})

    webhook.async_register(hass, 'household_alarms', 'My Radio alarm snooze', hook_id, receive,
                           local_only=True, allowed_methods=('POST',))
    manager.voice_snooze_speakers = frozenset(mapping.values())
    def unregister():
        manager.voice_snooze_speakers = frozenset()
        webhook.async_unregister(hass, hook_id)
    return unregister
