# -*- coding: utf-8 -*-
#
# SPDX-FileCopyrightText: 2019-2026 nils_2 <weechatter@arcor.de>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# last written: provide item to keep track of last buffer you wrote something
#
# 2026-12-29: nils_2, (libera.#weechat)
#       0.2 : ignore empty input and commands (new option "ignore_commands"),
#             follow renamed buffers and forget closed buffers,
#             use own messages sent by other clients (new option "self_messages"),
#             add arguments for infos (full_name, short_name, number, msgid),
#             add command to jump to buffer, add SPDX copyright and license tags
# 2019-06-02: nils_2, (freenode.#weechat)
#       0.1 : initial release
#
# Development is currently hosted at
# https://github.com/weechatter/weechat-scripts

import_ok = True

try:
    import time
    import weechat
except Exception:
    print('This script must be run under WeeChat.')
    print('Get WeeChat now at: https://weechat.org/')
    import_ok = False

SCRIPT_NAME = 'last_written'
SCRIPT_AUTHOR = 'nils_2 <weechatter@arcor.de>'
SCRIPT_VERSION = '0.2'
SCRIPT_LICENSE = 'GPL-3.0-or-later'
SCRIPT_DESC = 'keep track of last buffer you wrote something'

# option: (default value, description)
DEFAULTS = {
    'ignore_commands': ('on', 'ignore commands, use only text sent to the buffer (on/off)'),
    'self_messages': ('on', 'use your own IRC messages displayed in channels and private buffers for "last_sent": messages sent with /me or /msg, by a relay client, or by another client on the same bouncer (capability "echo-message" or similar feature in bouncer) (on/off)'),
}

# name of bar item and info: buffer pointer, date and id of message
STATE = {
    'last_written': {'buffer': '', 'date': 0, 'msgid': ''},
    'last_sent': {'buffer': '', 'date': 0, 'msgid': ''},
}

MSGID_TAG = 'irc_tag_msgid='


def option_is_on(option):
    return weechat.config_get_plugin(option).strip().lower() in ('on', 'true', '1', 'yes')


# ==============================[ functions ]============================
def set_buffer(name, buffer, date=None, msgid=''):
    state = STATE[name]
    changed = state['buffer'] != buffer
    state.update(buffer=buffer, date=int(time.time()) if date is None else date, msgid=msgid)
    if changed:
        weechat.bar_item_update(name)


def get_info(name, argument):
    state = STATE[name]
    if not state['buffer']:
        return ''
    argument = argument.strip() or 'name'
    if argument in ('name', 'full_name', 'short_name'):
        return weechat.buffer_get_string(state['buffer'], argument)
    if argument == 'number':
        return str(weechat.buffer_get_integer(state['buffer'], 'number'))
    if argument == 'msgid':
        return state['msgid']
    return ''


def is_text(buffer):
    """Return True if input of buffer has text (and not a command, if they are ignored)."""
    text = weechat.buffer_get_string(buffer, 'input')
    if not text.strip():
        return False
    return not option_is_on('ignore_commands') or bool(weechat.string_input_for_buffer(text))


# ==============================[ callbacks ]============================
def input_text_changed_cb(data, signal, buffer):
    if is_text(buffer):
        set_buffer('last_written', buffer)
    return weechat.WEECHAT_RC_OK


def input_return_cb(data, buffer, command):
    if is_text(buffer):
        set_buffer('last_sent', buffer)
    return weechat.WEECHAT_RC_OK


def self_msg_cb(data, buffer, date, tags, displayed, highlight, prefix, message):
    if not option_is_on('self_messages'):
        return weechat.WEECHAT_RC_OK

    tags = tags.split(',') if isinstance(tags, str) else tags
    # notices and CTCP are often automatic replies
    if 'irc_notice' in tags or 'irc_ctcp' in tags:
        return weechat.WEECHAT_RC_OK
    if weechat.buffer_get_string(buffer, 'localvar_type') not in ('channel', 'private'):
        return weechat.WEECHAT_RC_OK

    # history sent by server or bouncer: use only messages newer than the last one
    date = min(int(date), int(time.time()))
    if date >= STATE['last_sent']['date']:
        msgid = next((tag[len(MSGID_TAG):] for tag in tags if tag.startswith(MSGID_TAG)), '')
        set_buffer('last_sent', buffer, date, msgid)
    return weechat.WEECHAT_RC_OK


def buffer_renamed_cb(data, signal, buffer):
    for name, state in STATE.items():
        if state['buffer'] == buffer:
            weechat.bar_item_update(name)
    return weechat.WEECHAT_RC_OK


def buffer_closing_cb(data, signal, buffer):
    for name, state in STATE.items():
        if state['buffer'] == buffer:
            set_buffer(name, '', 0)
    return weechat.WEECHAT_RC_OK


def bar_item_cb(data, item, window):
    return get_info(data, 'name')


def info_cb(data, info_name, arguments):
    return get_info(data, arguments)


def command_cb(data, buffer, args):
    name = args.strip()
    if name not in STATE:
        return weechat.WEECHAT_RC_ERROR
    if STATE[name]['buffer']:
        weechat.buffer_set(STATE[name]['buffer'], 'display', '1')
    return weechat.WEECHAT_RC_OK


# ================================[ main ]===============================
if __name__ == '__main__' and import_ok:
    if weechat.register(SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION, SCRIPT_LICENSE, SCRIPT_DESC, '', ''):
        for option, (default, description) in DEFAULTS.items():
            if not weechat.config_is_set_plugin(option):
                weechat.config_set_plugin(option, default)
            weechat.config_set_desc_plugin(option, f'{description} (default: "{default}")')

        weechat.hook_command(
            SCRIPT_NAME,
            SCRIPT_DESC,
            'last_written || last_sent',
            'last_written: jump to last buffer you typed text\n'
            '   last_sent: jump to last buffer you sent text\n'
            '\n'
            'Script provides two bar items and infos:\n'
            '  "last_written": name of buffer you typed text last time\n'
            '  "last_sent": name of buffer you sent text last time\n'
            '\n'
            'You can use both infos with /eval or in /key, with an optional argument:\n'
            '  ${info:last_sent}            : name of buffer\n'
            '  ${info:last_sent,full_name}  : full name of buffer\n'
            '  ${info:last_sent,short_name} : short name of buffer\n'
            '  ${info:last_sent,number}     : number of buffer\n'
            '  ${info:last_sent,msgid}      : id of last IRC message sent (needs capabilities '
            '"message-tags" and "echo-message" on server)\n'
            '\n'
            'Examples:\n'
            '  bind key to jump to last buffer you sent text:\n'
            '    /key bind meta-# /last_written last_sent\n'
            '  create an item for text_item.py script (item name "ti_last_written"):\n'
            '    /set plugins.var.python.text_item.ti_last_written "all|input_text_changed '
            '${info:last_written} ${info:last_sent}"',
            'last_written || last_sent',
            'command_cb', '')

        for name, text in (('last_written', 'written'), ('last_sent', 'sent')):
            weechat.bar_item_new(name, 'bar_item_cb', name)
            weechat.hook_info(name, f'Return name of last buffer text was {text}',
                              'name, full_name, short_name, number or msgid (optional, default: name)',
                              'info_cb', name)

        weechat.hook_command_run('/input return', 'input_return_cb', '')
        weechat.hook_signal('input_text_changed', 'input_text_changed_cb', '')
        weechat.hook_signal('buffer_renamed', 'buffer_renamed_cb', '')
        weechat.hook_signal('buffer_closing', 'buffer_closing_cb', '')
        weechat.hook_print('', 'self_msg', '', 1, 'self_msg_cb', '')
