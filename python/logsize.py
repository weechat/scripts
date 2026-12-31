# -*- coding: utf-8 -*-
#
# SPDX-FileCopyrightText: 2012-2026 nils_2 <weechatter@arcor.de>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Display size of current logfile in item-bar
#
# 2026-12-29: nils_2 (libera.#weechat)
#       0.5 : fix high load with big logfiles: count each logfile only once with a single
#           : process, then read only new data; count words only if %W is used
#           : fix values of previous buffer displayed after buffer switch
#           : fix item with more than one window, filenames with spaces or quotes,
#           : variables like ${buffer.name} in option "display",
#           : option "file_not_found" and change of option "refresh"
#           : add command /logsize (help and refresh of item)
#           : add SPDX copyright and license tags, remove Python 2 support
# 2019-07-12: nils_2 (freenode.#weechat)
#       0.4 : option "display" is evaluated
#           : use hook_process("wc") to not stall weechat anymore
#           : new function: refresh only on buffer/window switch
#           : make script compatible with Python 3.x
# 2013-01-07: nils_2 (freenode.#weechat)
#       0.3 : missing logfile caused a crash (thanks swimmer)
#           : add support of more than one window
#           : two new options "log_disabled" and "file_not_found"
# 2012-11-22: nils_2 (freenode.#weechat)
#       0.2 : bug on first startup removed (thanks swimmer)
# 2012-01-14: nils_2 (freenode.#weechat)
#       0.1 : initial release
#
# How to use:
# add item "logsize" to option "weechat.bar.status.items"
#
# Development is currently hosted at
# https://github.com/weechatter/weechat-scripts

import_ok = True

try:
    import os
    import shutil
    import time
    import weechat
except Exception:
    print('This script must be run under WeeChat.')
    print('Get WeeChat now at: https://weechat.org/')
    import_ok = False

SCRIPT_NAME = 'logsize'
SCRIPT_AUTHOR = 'nils_2 <weechatter@arcor.de>'
SCRIPT_VERSION = '0.5'
SCRIPT_LICENSE = 'GPL-3.0-or-later'
SCRIPT_DESC = 'display size of current logfile in item-bar'

# option: (default value, description)
DEFAULTS = {
    'refresh': ('0', 'refresh timer (in seconds). 0 = refresh only on buffer or window switch. this is the default setting'),
    'size': ('KB', 'display length in KB/MB/GB/TB. Leave option empty for byte'),
    'display': ('%L', 'possible item: %W = words, %L = lines or %F = file length. (content is evaluated, e.g. you can use colors with format "${color:xxx}" or buffer variables like "${buffer.name}", see /help eval). %W is slow the first time with big logfiles'),
    'log_disabled': ('', 'displays a text in item, when logger is disabled for buffer'),
    'file_not_found': ('', "displays a text in item, when logfile wasn't found"),
}
OPTIONS = {option: value[0] for option, value in DEFAULTS.items()}

UNITS = {'kb': (1, 'K'), 'mb': (2, 'M'), 'gb': (3, 'G'), 'tb': (4, 'T')}

# small logfiles and new data are read by the script up to this size, otherwise with "wc"
MAX_READ = 1024 * 1024
# max duration of "wc" (milliseconds), and delay before a new try after an error (seconds)
PROCESS_TIMEOUT = 10 * 60 * 1000
RETRY_DELAY = 10 * 60

BUFFERS = {}    # buffer pointer: {'enabled', 'filename', 'size' (None = file not found)}
COUNTS = {}     # filename: {'id', 'offset', 'lines', 'words' (None = not counted)}
ERRORS = {}     # filename: time of last error
PROCESS = {}    # running process: {'hook', 'filename', 'id', 'words', 'out'}
TIMER = ''


# ================================[ count ]===============================
def eval_display(buffer, window=''):
    """Evaluate option "display" for the given buffer (and window), not for the current one."""
    pointers = {'buffer': buffer}
    if window:
        pointers['window'] = window
    return weechat.string_eval_expression(OPTIONS['display'], pointers, {}, {})


def read_new_data(filename, count, size):
    """Update count with data added to the logfile."""
    with open(filename, 'rb') as logfile:
        # read one more byte, to know if a word is continued
        start = max(count['offset'] - 1, 0)
        logfile.seek(start)
        data = logfile.read(size - start)
    previous, new = data[:count['offset'] - start], data[count['offset'] - start:]
    count['lines'] += new.count(b'\n')
    if count['words'] is not None:
        count['words'] += len(new.split())
        if previous and new and not previous.isspace() and not new[:1].isspace():
            count['words'] -= 1
    count['offset'] += len(new)


def start_process(filename, file_id, words):
    """Count lines (and words if needed) in background, only one process is running."""
    if PROCESS or time.time() - ERRORS.get(filename, 0) < RETRY_DELAY:
        return
    # low priority if possible; arguments are not split, so the filename can contain
    # spaces or quotes
    command, *args = ['wc', '-lwc' if words else '-lc', filename]
    if shutil.which('nice'):
        command, args = 'nice', ['-n', '19', command, *args]
    PROCESS.update(filename=filename, id=file_id, words=words, out='')
    PROCESS['hook'] = weechat.hook_process_hashtable(
        command, {f'arg{number}': arg for number, arg in enumerate(args, 1)},
        PROCESS_TIMEOUT, 'process_cb', '')
    if not PROCESS['hook']:
        PROCESS.clear()
        ERRORS[filename] = time.time()


def process_cb(data, command, return_code, out, err):
    if not PROCESS:
        return weechat.WEECHAT_RC_OK
    PROCESS['out'] += out
    if return_code == weechat.WEECHAT_HOOK_PROCESS_RUNNING:
        return weechat.WEECHAT_RC_OK

    process = dict(PROCESS)
    PROCESS.clear()
    try:
        if return_code != 0:
            raise ValueError
        # lines, words (optional), bytes, filename
        values = [int(value) for value in process['out'].split()[:3 if process['words'] else 2]]
        COUNTS[process['filename']] = {
            'id': process['id'],
            'lines': values[0],
            'words': values[1] if process['words'] else None,
            'offset': values[-1],
        }
        ERRORS.pop(process['filename'], None)
    except (ValueError, IndexError):
        ERRORS[process['filename']] = time.time()
        weechat.prnt('', f"{weechat.prefix('error')}{SCRIPT_NAME}: can't count lines of {process['filename']} {err.strip()}")
    # the current buffer may have changed since the start of process
    update()
    return weechat.WEECHAT_RC_OK


# ================================[ update ]===============================
def get_visible_buffers():
    buffers = []
    infolist = weechat.infolist_get('window', '', '')
    if infolist:
        while weechat.infolist_next(infolist):
            buffers.append(weechat.infolist_pointer(infolist, 'buffer'))
        weechat.infolist_free(infolist)
    return buffers


def is_loggable(buffer):
    """Buffers with free content (like /fset) or local variable "no_log" are never logged."""
    return (weechat.buffer_get_integer(buffer, 'type') == 0
            and not weechat.buffer_get_string(buffer, 'localvar_no_log'))


def get_logfiles(buffers):
    """Return dictionary with filename and state of logger for each buffer."""
    logfiles = {buffer: {'enabled': 0, 'filename': '', 'size': None} for buffer in buffers}
    infolist = weechat.infolist_get('logger_buffer', '', '')
    if infolist:
        while weechat.infolist_next(infolist):
            buffer = weechat.infolist_pointer(infolist, 'buffer')
            if buffer in logfiles and is_loggable(buffer):
                logfiles[buffer]['enabled'] = weechat.infolist_integer(infolist, 'log_enabled')
                logfiles[buffer]['filename'] = weechat.infolist_string(infolist, 'log_filename')
        weechat.infolist_free(infolist)
    return logfiles


def update_logfile(buffer, logfile):
    filename = logfile['filename']
    try:
        stat = os.stat(filename)
    except OSError:
        COUNTS.pop(filename, None)
        return
    logfile['size'] = stat.st_size

    display = eval_display(buffer)
    words = '%W' in display
    if not words and '%L' not in display:
        return

    file_id = (stat.st_dev, stat.st_ino)
    count = COUNTS.get(filename)
    if (not count or count['id'] != file_id or stat.st_size < count['offset']
            or (count['words'] is None and words)):
        # first time, or logfile has been replaced or truncated: count from start
        COUNTS.pop(filename, None)
        count = {'id': file_id, 'offset': 0, 'lines': 0, 'words': 0 if words else None}

    if stat.st_size - count['offset'] <= MAX_READ:
        try:
            read_new_data(filename, count, stat.st_size)
            COUNTS[filename] = count
            ERRORS.pop(filename, None)
        except OSError:
            ERRORS[filename] = time.time()
    else:
        COUNTS.pop(filename, None)
        start_process(filename, file_id, words)


def update():
    """Update data of buffers displayed in windows."""
    BUFFERS.clear()
    BUFFERS.update(get_logfiles(get_visible_buffers()))
    for buffer, logfile in BUFFERS.items():
        if logfile['enabled'] and logfile['filename']:
            update_logfile(buffer, logfile)
    weechat.bar_item_update(SCRIPT_NAME)


# ================================[ weechat item ]===============================
def format_size(size):
    power, unit = UNITS.get(OPTIONS['size'].strip().lower(), (0, 'b'))
    return f'{size / 1024 ** power:.2f}{unit}' if power else f'{size}{unit}'


def show_item_cb(data, item, window):
    window = window or weechat.current_window()
    buffer = weechat.window_get_pointer(window, 'buffer')
    logfile = BUFFERS.get(buffer)
    if not logfile:
        return ''
    if not logfile['enabled']:
        return OPTIONS['log_disabled']
    if logfile['size'] is None:
        return OPTIONS['file_not_found']

    unknown = '?' if logfile['filename'] in ERRORS else '...'
    count = COUNTS.get(logfile['filename'], {})
    text = eval_display(buffer, window)
    for tag, value in (('%L', count.get('lines')), ('%W', count.get('words'))):
        text = text.replace(tag, unknown if value is None else str(value))
    return text.replace('%F', format_size(logfile['size']))


# ================================[ weechat hook ]===============================
def switch_cb(data, signal, signal_data):
    update()
    return weechat.WEECHAT_RC_OK


def timer_cb(data, remaining_calls):
    update()
    return weechat.WEECHAT_RC_OK


def command_cb(data, buffer, args):
    if args.strip():
        return weechat.WEECHAT_RC_ERROR
    update()
    return weechat.WEECHAT_RC_OK


def set_timer():
    global TIMER
    if TIMER:
        weechat.unhook(TIMER)
        TIMER = ''
    refresh = OPTIONS['refresh'].strip()
    if refresh.isdecimal() and int(refresh) > 0:
        TIMER = weechat.hook_timer(int(refresh) * 1000, 0, 0, 'timer_cb', '')


# ================================[ weechat options and description ]===============================
def config_cb(data, name, value):
    option = name[len(f'plugins.var.python.{SCRIPT_NAME}.'):]
    if option in DEFAULTS:
        # option removed with /unset: use default value
        OPTIONS[option] = value if weechat.config_is_set_plugin(option) else DEFAULTS[option][0]
        if option == 'refresh':
            set_timer()
        update()
    return weechat.WEECHAT_RC_OK


def init_options():
    for option, (default, description) in DEFAULTS.items():
        if weechat.config_is_set_plugin(option):
            OPTIONS[option] = weechat.config_get_plugin(option)
        else:
            weechat.config_set_plugin(option, default)
            OPTIONS[option] = default
        weechat.config_set_desc_plugin(option, f'{description} (default: "{default}")')


# ================================[ main ]===============================
if __name__ == '__main__' and import_ok:
    if weechat.register(SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION, SCRIPT_LICENSE, SCRIPT_DESC, '', ''):
        init_options()
        weechat.bar_item_new(SCRIPT_NAME, 'show_item_cb', '')
        weechat.hook_command(
            SCRIPT_NAME,
            SCRIPT_DESC,
            '',
            'Without argument, this command refreshes the item.\n'
            '\n'
            f'Add item "{SCRIPT_NAME}" to a bar, for example the status bar:\n'
            f'  /eval /set weechat.bar.status.items "${{weechat.bar.status.items}},{SCRIPT_NAME}"\n'
            '\n'
            f'Configure script options with /set or /fset {SCRIPT_NAME}:\n'
            '  display        : content of item (evaluated, see /help eval):\n'
            '                   %L = lines, %W = words, %F = file length\n'
            '  size           : unit for %F: KB, MB, GB, TB (empty = bytes)\n'
            '  refresh        : refresh timer in seconds (0 = only on buffer or window switch)\n'
            '  log_disabled   : text displayed when logger is disabled for buffer\n'
            '  file_not_found : text displayed when logfile was not found\n'
            '\n'
            'Big logfiles are counted once in background: "..." is displayed until the result '
            'is available, "?" if it failed (new try after 10 minutes). Counting words (%W) '
            'is a lot slower than counting lines.\n'
            'WeeChat writes logfiles with a delay (see /help logger.file.flush_delay), '
            'use /logger flush to write them now.\n'
            '\n'
            'Examples:\n'
            '  lines and file length in MB:\n'
            f'    /set plugins.var.python.{SCRIPT_NAME}.size "MB"\n'
            f'    /set plugins.var.python.{SCRIPT_NAME}.display "%L lines, %F"\n'
            '  with color:\n'
            f'    /set plugins.var.python.{SCRIPT_NAME}.display "${{color:yellow}}%L"\n'
            '  words only in one buffer:\n'
            f'    /set plugins.var.python.{SCRIPT_NAME}.display '
            '"${if:${buffer.name}==libera.#weechat?%L/%W:%L}"\n'
            '  refresh every minute:\n'
            f'    /set plugins.var.python.{SCRIPT_NAME}.refresh 60',
            '', 'command_cb', '')
        weechat.hook_signal('buffer_switch', 'switch_cb', '')
        weechat.hook_signal('window_switch', 'switch_cb', '')
        weechat.hook_config(f'plugins.var.python.{SCRIPT_NAME}.*', 'config_cb', '')
        set_timer()
        update()
