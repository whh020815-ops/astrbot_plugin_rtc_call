# -*- coding: utf-8 -*-
"""大肥鱼 群语音通话指令插件。

指令（仅管理员、且在白名单群）：
  @机器人 发起通话 -> 在该群发起群语音通话并邀请管理员
  @机器人 结束通话 -> 挂断/退出当前通话（会暂停自动加入 10 分钟，避免马上又加回去）

带自动清理：若检测到上次通话残留（QQ 原生清理未确认），先尝试退出残留通话再重试。
"""
import asyncio
import json
import os
import time
import uuid

import aiohttp

from astrbot import logger
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register

CONTROL_URL = 'http://127.0.0.1:6110'
TOKEN_FILE = r'D:\DFY\rtc\RTCQQ\runtime\control.token'
SUPPRESS_FILE = r'D:\DFY\rtc\no_autojoin.json'
TRIGGER_START = '发起通话'
TRIGGER_STOP = '结束通话'
SUPPRESS_SECONDS = 600


def read_control_token():
    try:
        with open(TOKEN_FILE, 'r', encoding='utf-8') as f:
            return f.read().strip()
    except OSError:
        return ''


def write_suppress(group_id, seconds=SUPPRESS_SECONDS):
    try:
        with open(SUPPRESS_FILE, 'w', encoding='utf-8') as f:
            json.dump({'groupId': str(group_id), 'until': time.time() + seconds}, f)
    except OSError as e:
        logger.warning('[rtc_call] 写暂停文件失败: %s' % e)


def clear_suppress():
    try:
        if os.path.exists(SUPPRESS_FILE):
            os.remove(SUPPRESS_FILE)
    except OSError:
        pass


@register("astrbot_plugin_rtc_call", "dafeiyu", "群语音通话指令（发起/结束）", "1.2.0")
class RtcCallPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        logger.info('[rtc_call] 插件已加载 v1.2')

    # ---------- 控制桥 HTTP ----------
    def _headers(self):
        return {'Authorization': 'Bearer ' + read_control_token()}

    async def _get(self, path):
        try:
            timeout = aiohttp.ClientTimeout(total=15)
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.get(CONTROL_URL + path, headers=self._headers()) as r:
                    return await r.json(content_type=None)
        except Exception as e:
            logger.warning('[rtc_call] GET %s 失败: %s' % (path, e))
            return None

    async def _post(self, path, body):
        try:
            timeout = aiohttp.ClientTimeout(total=20)
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.post(CONTROL_URL + path, json=body, headers=self._headers()) as r:
                    data = await r.json(content_type=None)
                    return r.status, data
        except Exception as e:
            return 0, {'error': {'message': str(e)}}

    async def _current_call(self):
        data = await self._get('/v1/calls/current')
        if not data:
            return None
        call = data.get('data')
        if not call or call.get('phase') in ('ended', 'failed', 'error'):
            return None
        return call

    async def _cleanup_stale_call(self):
        call = await self._current_call()
        if not call:
            return True
        call_id = str(call.get('id') or '')
        kind = call.get('kind')
        logger.info('[rtc_call] 清理残留通话 kind=%s phase=%s' % (kind, call.get('phase')))
        if call_id:
            if kind == 'group':
                await self._post('/v1/groups/leave', {
                    'requestId': 'cleanup-' + uuid.uuid4().hex,
                    'callId': call_id,
                    'groupId': call.get('groupId'),
                })
            else:
                await self._post('/v1/calls/hangup', {
                    'requestId': 'cleanup-' + uuid.uuid4().hex,
                    'callId': call_id,
                })
        await asyncio.sleep(4)
        return (await self._current_call()) is None

    async def _start_call(self, group_id, admin_qq):
        clear_suppress()
        body = {
            'requestId': 'rtccall-' + uuid.uuid4().hex,
            'groupId': str(group_id),
            'inviteeIds': [str(admin_qq)],
        }
        status, data = await self._post('/v1/groups/start', body)
        if status == 200:
            return True, ''
        msg = ((data.get('error') or {}).get('message') or 'HTTP %s' % status) if isinstance(data, dict) else str(data)
        low = str(msg).lower()
        if 'already active' in low or 'teardown' in low or 'conflict' in low:
            logger.info('[rtc_call] 检测到残留通话，尝试自动清理 ...')
            if await self._cleanup_stale_call():
                body['requestId'] = 'rtccall-' + uuid.uuid4().hex
                status, data = await self._post('/v1/groups/start', body)
                if status == 200:
                    return True, ''
                msg = ((data.get('error') or {}).get('message') or 'HTTP %s' % status)
                return False, str(msg) + '（已清理一次残留，仍失败，请稍后再说一次）'
            return False, '上次通话残留没清干净，请稍等十几秒再说一次，或重启机器人'
        return False, msg

    async def _end_call(self, group_id):
        call = await self._current_call()
        if not call:
            return False, '现在没有进行中的通话'
        call_id = str(call.get('id') or '')
        kind = call.get('kind')
        if kind == 'group':
            status, data = await self._post('/v1/groups/leave', {
                'requestId': 'rtcleave-' + uuid.uuid4().hex,
                'callId': call_id,
                'groupId': call.get('groupId') or group_id,
            })
        else:
            status, data = await self._post('/v1/calls/hangup', {
                'requestId': 'rtchangup-' + uuid.uuid4().hex,
                'callId': call_id,
            })
        if status == 200:
            write_suppress(group_id)
            return True, ''
        msg = ((data.get('error') or {}).get('message') or 'HTTP %s' % status) if isinstance(data, dict) else str(data)
        return False, msg

    def _in_whitelist(self, group_id):
        try:
            cfg = self.context.get_config()
            ps = cfg.get('platform_settings') or {}
            wl = ps.get('id_whitelist') or []
            for item in wl:
                if str(item).endswith(':' + str(group_id)):
                    return True
        except Exception as e:
            logger.warning('[rtc_call] 读取白名单失败: %s' % e)
        return False

    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    async def on_group_message(self, event: AstrMessageEvent):
        text = (event.message_str or '').strip()
        if not text:
            return
        action = None
        if TRIGGER_START in text:
            action = 'start'
        elif TRIGGER_STOP in text:
            action = 'stop'
        if not action:
            return
        if not event.is_admin():
            yield event.plain_result('只有管理员才能操作群语音哦')
            event.stop_event()
            return
        group_id = event.get_group_id()
        if not group_id:
            return
        if not self._in_whitelist(group_id):
            yield event.plain_result('这个群不在白名单里，不能操作通话')
            event.stop_event()
            return
        sender = event.get_sender_id()
        logger.info('[rtc_call] 管理员 %s 在群 %s 执行 %s' % (sender, group_id, action))
        if action == 'start':
            ok, err = await self._start_call(group_id, sender)
            if ok:
                yield event.plain_result('收到～正在发起群语音通话，手机接一下邀请就能进来')
            else:
                yield event.plain_result('发起失败了：' + str(err)[:120])
        else:
            ok, err = await self._end_call(group_id)
            if ok:
                yield event.plain_result('好，已经挂了，自动加入暂停 10 分钟')
            else:
                yield event.plain_result('结束失败了：' + str(err)[:120])
        event.stop_event()
