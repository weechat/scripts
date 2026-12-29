# -*- coding: utf-8 -*-
#
# SPDX-FileCopyrightText: 2011-2026 nils_2 <weechatter@arcor.de>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# This script deletes weechatlog-files by age or size
# YOU ARE USING THIS SCRIPT AT YOUR OWN RISK!
#
# Usage:
#
# It is recommended to use this script with cron.py script:
# following command will check on the first day of each month (at midnight) for logfiles
# older than 100 days and delete them
# /cron add 0 0 1 * * * core.weechat command /purgelogs age 100 delete
#
# Options:
# do not delete #weechat, all channels of server oftc and nils_2 (query) logfiles
# /set plugins.var.python.purgelogs.blacklist "#weechat,oftc.*,nils_2"
#
# History:
# 2026-12-29: nils_2, (libera.#weechat)
#       0.6 : fix blacklist with default filenames (irc.libera.#weechat.weechatlog)
#           : fix delete of files with a wrong argument after a previous "delete"
#           : delete only logfiles, no other files in the directory; ignore symbolic links
#           : refuse negative values, plugin logger is not unloaded any more
#           : allow wildcard "*" in blacklist, display deleted files
#           : delete directories which are empty after delete of logfiles
#           : fix example for cron.py, add SPDX copyright and license tags, code cleanup
# 2021-05-05: Sébastien Helleu <flashcode@flashtux.org>
#       0.5 : add compatibility with XDG directories (WeeChat >= 3.2)
# 2013-01-25: nils_2, (freenode.#weechat)
#       0.4 : make script compatible with Python 3.x
# 2011-09-18: nils_2, (freenode.#weechat)
#     0.3.1 : code optimization
# 2011-09-17: nils_2, (freenode.#weechat)
#       0.3 : added: search for log-files smaller than age/size (new functions: age_ls and size_ls)
# 2011-03-11: nils_2, (freenode.#weechat)
#       0.2 : added blacklist option
# 2011-02-18: nils_2, (freenode.#weechat)
#       0.1 : initial release
#
# Development is currently hosted at
# https://github.com/weechatter/weechat-scripts

import_ok = True

try:
    import os
    import re
    import stat
    from datetime import date
    import weechat
except Exception:
    print('This script must be run under WeeChat.')
    print('Get WeeChat now at: https://weechat.org/')
    import_ok = False

SCRIPT_NAME = 'purgelogs'
SCRIPT_AUTHOR = 'nils_2 <weechatter@arcor.de>'
SCRIPT_VERSION = '0.6'
SCRIPT_LICENSE = 'GPL-3.0-or-later'
SCRIPT_DESC = 'delete weechatlog-files by age or size (YOU ARE USING THIS SCRIPT AT YOUR OWN RISK!)'

# option: (default value, description)
DEFAULTS = {
    'blacklist': ('', 'comma separated list of buffers, their logfiles are never deleted, for example: "#weechat,libera.#python,oftc.*" (wildcard "*" is allowed, case is ignored)'),
}

# argument: function to select a logfile, with age (days), size (bytes) and value of user
MODES = {
    'age': lambda age, size, value: age > value,
    'age_ls': lambda age, size, value: age < value,
    'size': lambda age, size, value: size >= value * 1024,
    'size_ls': lambda age, size, value: size <= value * 1024,
}
MAX_AGE = 9999

# date specifiers allowed after extension in masks of logger (see man strftime): only digits,
# others (like name of month) would match too many files
DATE_REGEX = {'Y': r'\d{4}', 'F': r'\d{4}-\d{2}-\d{2}', 'j': r'\d{3}'}
DATE_REGEX.update(dict.fromkeys('ymdHMSVUW', r'\d{2}'))


def error(message):
    weechat.prnt('', f"{weechat.prefix('error')}{SCRIPT_NAME}: {message}")


# ================================[ logger ]===============================
def get_log_directory():
    """Return directory with logfiles, without parts depending on date ("%Y")."""
    path = weechat.string_eval_path_home(
        weechat.config_string(weechat.config_get('logger.file.path')),
        {}, {}, {'directory': 'data'})
    if not path:
        return ''
    parts = []
    for part in os.path.abspath(path).split(os.sep):
        if '%' in part:
            break
        parts.append(part)
    return os.sep.join(parts)


def get_mask_regex(mask):
    """Return regex for end of mask: extension, with optional date after it (".log.%Y-%m").

    Return an empty string if the mask has no fixed extension ("$name" or "$name.%Y") or
    another date after it: too many files could match, it would be dangerous to delete them.
    """
    match = re.search(rf"(\.[a-zA-Z]\w*)((?:[._-]?%[{''.join(DATE_REGEX)}])*)$", os.path.basename(mask))
    if not match:
        return ''
    dates = re.sub(r'%([a-zA-Z])', lambda code: DATE_REGEX[code.group(1)],
                   match.group(2).replace('.', r'\.'))
    return re.escape(match.group(1)) + dates


def get_masks():
    """Return masks used by logger for filenames."""
    masks = {weechat.config_string(weechat.config_get('logger.file.mask'))}
    infolist = weechat.infolist_get('option', '', 'logger.mask.*')
    if infolist:
        while weechat.infolist_next(infolist):
            masks.add(weechat.infolist_string(infolist, 'value'))
        weechat.infolist_free(infolist)
    return sorted(mask for mask in masks if mask)


def get_log_regex(masks):
    """Return regex matching end of logfiles, with rotated files."""
    regexes = {r'\.weechatlog'}
    for mask in masks:
        regex = get_mask_regex(mask)
        if regex:
            regexes.add(regex)
        else:
            error(f'log-files with mask "{mask}" are ignored (no extension like ".weechatlog" or unsupported date)')
    return re.compile(rf"(?:{'|'.join(sorted(regexes))})(?:\.\d+(?:\.(?:gz|zst))?)?$")


# ================================[ blacklist ]===============================
def get_blacklist():
    replacement = weechat.config_string(weechat.config_get('logger.file.replacement_char')) or '_'
    names = [name.strip() for name in weechat.config_get_plugin('blacklist').split(',')]
    # directory separator in name of buffer is replaced by logger in filenames, but it can
    # also be used in blacklist for logfiles in sub-directories: check both
    return {mask for name in names if name for mask in (name, name.replace(os.sep, replacement))}


def get_separators(masks):
    """Return chars used next to a variable in masks: "-" for "$server-$channel.weechatlog"."""
    separators = {'.', os.sep}
    for mask in masks:
        for before, after in re.findall(r'(?=(^|.)\$\{?\w+\}?(.|$))', mask):
            separators.update(char for char in before + after if not char.isalnum() and char not in '$%#')
    return separators


def is_blacklisted(name, blacklist, separators):
    """Check name of logfile (relative to directory, without extension).

    All parts between separators are checked, for example with
    "irc.libera.#weechat": "irc", "libera", "#weechat", "irc.libera", "libera.#weechat"
    and "irc.libera.#weechat". They are also checked with dots instead of separators, so
    that name of buffer "libera.#weechat" can always be used. If in doubt, the logfile is kept.
    """
    if not blacklist:
        return False
    # odd items are the separators
    parts = re.split(f"([{re.escape(''.join(sorted(separators)))}])", name)
    candidates = set()
    for start in range(0, len(parts), 2):
        for end in range(start, len(parts), 2):
            candidates.add(''.join(parts[start:end + 1]))
            candidates.add('.'.join(parts[start:end + 1:2]))
    return any(weechat.string_match(candidate, mask, 0)
               for candidate in candidates if candidate for mask in blacklist)


# ================================[ logfiles ]===============================
def find_logfiles(directory, mode, value):
    """Return list of (filename, size, blacklisted) for logfiles selected by mode and value."""
    masks = get_masks()
    regex = get_log_regex(masks)
    separators = get_separators(masks)
    blacklist = get_blacklist()
    today = date.today()
    logfiles = []
    for root, dirs, files in os.walk(directory):
        dirs.sort()
        for file in sorted(files):
            match = regex.search(file)
            if not match:
                continue
            filename = os.path.join(root, file)
            try:
                info = os.lstat(filename)
                age = (today - date.fromtimestamp(info.st_mtime)).days
            except (OSError, OverflowError, ValueError) as err:
                error(f'{filename}: {err}')
                continue
            if stat.S_ISREG(info.st_mode) and MODES[mode](age, info.st_size, value):
                name = os.path.relpath(os.path.join(root, file[:match.start()]), directory)
                logfiles.append((filename, info.st_size, is_blacklisted(name, blacklist, separators)))
    return logfiles


def get_used_directories():
    """Return directories of logfiles currently used by logger, with all parents."""
    directories = set()
    infolist = weechat.infolist_get('logger_buffer', '', '')
    if infolist:
        while weechat.infolist_next(infolist):
            path = os.path.realpath(weechat.infolist_string(infolist, 'log_filename') or os.sep)
            while path != os.path.dirname(path):
                path = os.path.dirname(path)
                directories.add(path)
        weechat.infolist_free(infolist)
    return directories


def remove_empty_directories(filenames, directory):
    """Remove directories which are empty after delete of logfiles.

    The log directory and directories used by opened buffers are kept: logger creates a
    deleted logfile again, but not its directory.
    """
    count = 0
    used = get_used_directories()
    for path in {os.path.dirname(filename) for filename in filenames}:
        while path.startswith(directory + os.sep) and os.path.realpath(path) not in used:
            try:
                # fails if directory is not empty
                os.rmdir(path)
            except OSError:
                break
            count += 1
            path = os.path.dirname(path)
    return count


def print_logfile(number, filename, size, blacklisted):
    delimiters = weechat.color('chat_delimiters')
    chat = weechat.color('chat')
    text = f'  {delimiters}[{chat}{number:03d}{delimiters}]{chat} {filename} ({size / 1024:.1f} KiB)'
    if blacklisted:
        text += f" {delimiters}[{weechat.color('chat_channel')}blacklisted{delimiters}]"
    weechat.prnt('', text)


def purge(directory, mode, value, delete):
    logfiles = find_logfiles(directory, mode, value)
    if not logfiles:
        weechat.prnt('', f'{SCRIPT_NAME}: no log-files matched.')
        return

    weechat.prnt('', f"{SCRIPT_NAME}: {'deleted log-files' if delete else 'log-files matched'}:")
    count, total, kept = 0, 0, 0
    deleted = []
    for filename, size, blacklisted in logfiles:
        if blacklisted:
            kept += 1
            if delete:
                continue
        elif delete:
            try:
                os.remove(filename)
            except OSError as err:
                error(f'{filename}: {err}')
                continue
            deleted.append(filename)
        if not blacklisted:
            count += 1
            total += size
        print_logfile(count + (0 if delete else kept), filename, size, blacklisted)
    weechat.prnt('', f"{SCRIPT_NAME}: {count} log-files {'deleted' if delete else 'would be deleted'} "
                     f'({total / 1024 / 1024:.2f} MiB), {kept} blacklisted')
    directories = remove_empty_directories(deleted, directory)
    if directories:
        weechat.prnt('', f'{SCRIPT_NAME}: {directories} empty directories deleted')


# ================================[ command ]===============================
def purgelogs_cb(data, buffer, args):
    argv = args.split()
    if not argv:
        weechat.command('', f'/help {SCRIPT_NAME}')
        return weechat.WEECHAT_RC_OK

    # nothing is done if one argument is wrong
    if argv[0] not in MODES:
        error(f'unknown keyword "{argv[0]}"')
        return weechat.WEECHAT_RC_OK
    if len(argv) < 2:
        error('no value given')
        return weechat.WEECHAT_RC_OK
    mode = argv[0]
    value = int(argv[1]) if re.fullmatch('[0-9]{1,15}', argv[1]) else 0
    if value < 1 or (mode.startswith('age') and value > MAX_AGE):
        error(f'wrong value "{argv[1]}"')
        return weechat.WEECHAT_RC_OK
    if argv[2:] not in ([], ['delete']):
        error(f"wrong argument \"{' '.join(argv[2:])}\"")
        return weechat.WEECHAT_RC_OK

    directory = get_log_directory()
    if not directory or not os.path.isdir(directory):
        error('directory with log-files not found (is plugin "logger" loaded?)')
        return weechat.WEECHAT_RC_OK

    # write pending lines, so that age and size of current logfiles are right
    weechat.command('', '/mute /logger flush')
    purge(directory, mode, value, bool(argv[2:]))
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
            'delete weechatlog-files by age or size',
            'age|age_ls <days> [delete] || size|size_ls <KiB> [delete]',
            '    age: log-files older than <days> (maximum value: 9999)\n'
            ' age_ls: log-files younger than <days>\n'
            '   size: log-files with at least <KiB>\n'
            'size_ls: log-files with at most <KiB>\n'
            ' delete: delete the log-files; without this argument they are only displayed\n'
            '\n'
            'Only log-files are deleted (extension of logger.file.mask and logger.mask.*, '
            'with date and rotated files), other files and symbolic links are ignored. '
            'Directories which are empty after that are deleted too, except if they are used by an '
            'opened buffer.\n'
            '\n'
            'Log-files of buffers in option "blacklist" are never deleted. The name can be a '
            'part of the filename: "#weechat", "libera.#weechat" or "libera.*". The filename is split '
            'on dots, directories and separators used in masks of logger (for example "-" with '
            '"$server-$channel.weechatlog"). With such a separator, "#weechat" can also keep log-files of "#weechat-fr". '
            'If the mask was changed, use wildcards for older log-files: "*#weechat*".\n'
            'Use this command without "delete" to check the blacklist.\n'
            f'  /set plugins.var.python.{SCRIPT_NAME}.blacklist "#weechat,oftc.*,nils_2"\n'
            '\n'
            'Examples:\n'
            '  show log-files older than 100 days\n'
            f'    /{SCRIPT_NAME} age 100\n'
            '  purge log-files older than 100 days\n'
            f'    /{SCRIPT_NAME} age 100 delete\n'
            '  show log-files younger than 10 days\n'
            f'    /{SCRIPT_NAME} age_ls 10\n'
            '  purge log-files with at least 100 KiB\n'
            f'    /{SCRIPT_NAME} size 100 delete\n'
            '  purge log-files older than 100 days, on the first day of each month (with script cron.py)\n'
            f'    /cron add 0 0 1 * * * core.weechat command /{SCRIPT_NAME} age 100 delete',
            'age|age_ls|size|size_ls %- delete %-',
            'purgelogs_cb', '')
