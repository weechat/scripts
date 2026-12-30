# SPDX-FileCopyrightText: 2010 David Rubin <drubin@smartcube.co.za>
# SPDX-FileCopyrightText: 2017-2023 Sébastien Helleu <flashcode@flashtux.org>
# SPDX-FileCopyrightText: 2026 Nils Görs <weechatter@arcor.de>
#
# SPDX-License-Identifier: GPL-3.0-or-later

# Allows you to visually see if there are updates to your WeeChat system.

# Versions:
# 0.9 nils_2    - fix empty bar item (broken in version 0.8)
#               - fix update of bar item, it always displayed the previous text
#               - display text of option "update_text_stable" (instead of
#                 "update_text") if a new stable version is available
#               - do not display a stable version which is already running
#               - option "uses_devel": compare version and commit with current
#                 devel version, instead of the next stable version
#               - options with a text are evaluated (example: ${color:blue})
#               - new option "update_with_countdown"
#               - allow on/off for options (true/false is still supported)
#               - run "git pull" even if option "uses_devel" is enabled
#               - command /upgrade_check displays the result
#               - run "git pull" in background, do not use a shell
#               - do not download infos again if an option is changed
#               - use hook_url with WeeChat >= 4.1.0
#               - add description of options, add SPDX copyright and license tags
# 0.8 nils_2    - fix errors, validate downloads and cache robustly, handle missing information safely
# 0.7 flashcode - fix error when next release is scheduled today
# 0.6 flashcode - add compatibility with WeeChat >= 3.2 (XDG directories)
# 0.5 flashcode - fix URL with infos, fix download of infos, fix PEP8 errors
#                 and refactor code
# 0.4 drubin    - changed default weechat hostname
# 0.3 nils_2    - third release.
#               - *fixed bug* every time the item_bar was updated, script did a
#                 read access to homepage
#               - get python 2.x binary for hook_process (fix problem when
#                 python 3.x is default python
#                 version, requires WeeChat >= 0.3.4)
#               - new option "git pull". executes "git pull" if "true" and a
#                 new git version is available
# 0.2 nils_2    - second release.
#               - countdown to next stable release added.
#               - now using hook_signal(day_changed) instead of hook_timer()
#               └-> option "update_interval" is obsolet now.
#               - hook_config() added.
#               - type missmatched removed if git_compile_location wasn't set
# 0.1 drubin   - First release.
#              - Basic functionality with url getting and compairing version.

"""Notify users of updates to WeeChat."""

import datetime
import os
import re
import subprocess

import_ok = True
try:
    import weechat
except ImportError:
    print("This script must be run under WeeChat.")
    print("Get WeeChat now at: https://weechat.org/")
    import_ok = False

SCRIPT_NAME = "update_notifier"
SCRIPT_AUTHOR = "drubin <drubin at smartcube.co.za>"
SCRIPT_VERSION = "0.9"
SCRIPT_LICENSE = "GPL-3.0-or-later"
SCRIPT_DESC = "Notify users of updates to WeeChat"

# script options: default value, description
settings = {
    "uses_git": (
        "off",
        "check for new commits, needs option git_compile_location (on/off)",
    ),
    "uses_devel": (
        "off",
        "check for new devel version; if a devel version built from git is "
        "running, check for new commits (on/off)",
    ),
    "git_pull": (
        "off",
        "run \"git pull\" if new commits are available, needs options "
        "uses_git and git_compile_location (on/off)",
    ),
    "git_compile_location": (
        "",
        "path to your local git repository of WeeChat",
    ),
    "update_text": (
        "New devel version available",
        "text displayed if a new devel version or new commits are available "
        "(note: content is evaluated, see /help eval)",
    ),
    "update_text_stable": (
        "New stable version %s available",
        "text displayed if a new stable version is available (%s = version; "
        "note: content is evaluated, see /help eval)",
    ),
    "start_counting": (
        "30",
        "display countdown to next stable version, if it is released in this "
        "number of days (empty = no countdown)",
    ),
    "start_countdown": (
        "10",
        "use color_countdown, if next stable version is released in this "
        "number of days",
    ),
    "next_stable_text": (
        "%d day(s) left to version %s",
        "text of countdown (%d = days, %s = version; "
        "note: content is evaluated, see /help eval)",
    ),
    "update_with_countdown": (
        "off",
        "display countdown after update_text too, if a new devel version or "
        "new commits are available (on/off)",
    ),
    "color_default": (
        "default",
        "color for days in countdown (default = same color as text)",
    ),
    "color_countdown": ("red", "color for days in last days of countdown"),
}

# Not a config because it should not change ever
URL_INFOS = "https://weechat.org/dev/info/all/"
INFOS_FILENAME = "infos.txt"
BAR_ITEM_NAME = "updnotf"

# How long to wait for download
TIMEOUT_DOWNLOAD = 60 * 1000

# Text of bar item
item_text = ""


def print_message(message, buffer="", prefix=""):
    """Display a message on a buffer (default is core buffer)."""
    if prefix:
        prefix = weechat.prefix(prefix)
    weechat.prnt(buffer, "%s%s: %s" % (prefix, SCRIPT_NAME, message))


def eval_text(text):
    """Evaluate a text, for example "${color:blue}text"."""
    return weechat.string_eval_expression(text, {}, {}, {})


def option_bool(option):
    """Return True if an option is enabled ("on", "true", "yes", "1")."""
    return bool(weechat.config_string_to_boolean(
        weechat.config_get_plugin(option).lower()))


def option_int(option):
    """Return value of an option as integer, or None if it's not valid."""
    try:
        return int(weechat.config_get_plugin(option))
    except ValueError:
        return None


def un_cache_dir():
    """Return the cache directory of script, create it if needed."""
    options = {
        "directory": "cache",
    }
    path = weechat.string_eval_path_home("%%h/%s" % SCRIPT_NAME,
                                         {}, {}, options)
    if not os.path.isdir(path):
        os.makedirs(path, mode=0o700)
    return path


def get_filename_infos():
    """Return the path to the file with infos."""
    return os.path.join(un_cache_dir(), INFOS_FILENAME)


def read_infos():
    """Return a dictionary with content of infos file."""
    infos = {}
    try:
        with open(get_filename_infos(), "r", encoding="utf-8") as infos_file:
            for line in infos_file:
                key, sep, value = line.strip().partition(":")
                if sep and value.strip():
                    infos[key] = value.strip()
    except (OSError, UnicodeError):
        pass
    return infos


def is_newer(number):
    """Return True if the version number is greater than the running one."""
    try:
        return int(number) > int(weechat.info_get("version_number", "") or 0)
    except (TypeError, ValueError):
        return False


def version_to_number(version):
    """Convert a version to number (example: "5.0.0-dev" => 0x05000000)."""
    match = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", version)
    if not match:
        return 0
    major, minor, patch = [int(value or 0) for value in match.groups()]
    return (major << 24) | (minor << 16) | (patch << 8)


def get_running_commit():
    """Return commit of running version, if it was built from git."""
    match = re.search(r"-g([0-9a-f]+)$", weechat.info_get("version_git", ""))
    return match.group(1) if match else ""


def is_new_devel(infos):
    """Return True if a devel version newer than the running one exists."""
    if is_newer(version_to_number(infos.get("devel", ""))):
        return True
    # a devel version has the same number until it is released: compare commit,
    # which is only known if WeeChat was built from git (5.0.0-dev-12-gabcdef0)
    running = get_running_commit()
    commit = infos.get("git", "")
    return bool(running and commit and not commit.startswith(running))


def get_days_left(infos):
    """Return days left to next stable version, or None if it's unknown."""
    match = re.match(r"(\d+)-(\d+)-(\d+)$", infos.get("next_stable_date", ""))
    if not match:
        return None
    try:
        date = datetime.date(*[int(value) for value in match.groups()])
    except ValueError:
        return None
    return (date - datetime.date.today()).days


def get_countdown_text(infos):
    """Return text with days left to next stable version."""
    start_counting = option_int("start_counting")
    days = get_days_left(infos)
    if start_counting is None or days is None:
        return ""
    if not 0 < days <= start_counting:
        return ""
    start_countdown = option_int("start_countdown")
    if start_countdown is not None and days <= start_countdown:
        color = weechat.config_get_plugin("color_countdown")
    else:
        color = weechat.config_get_plugin("color_default")
    text = (weechat.config_get_plugin("next_stable_text")
            or settings["next_stable_text"][0])
    if color not in ("", "default"):
        # use color of text again after the days
        text_colors = "".join(re.findall(r"\$\{color:[^{}]+\}",
                                         text.partition("%d")[0]))
        text = text.replace("%d", "${color:%s}%%d${color:reset}%s" % (
            color, text_colors))
    # infos are added after evaluation: content from server is not evaluated
    return eval_text(text).replace("%d", str(days)).replace(
        "%s", infos.get("next_stable", "?"))


def get_git_version(path):
    """Return the current commit of local git repository."""
    try:
        return subprocess.check_output(
            ["git", "-C", path, "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL, timeout=5).decode("utf-8").strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""


def un_git_pull_cb(data, command, return_code, out, err):
    """Callback for "git pull"."""
    if return_code == weechat.WEECHAT_HOOK_PROCESS_RUNNING:
        return weechat.WEECHAT_RC_OK
    if return_code != 0:
        print_message("git pull failed: %s" % (err.strip() or return_code),
                      prefix="error")
        return weechat.WEECHAT_RC_OK
    print_message(out.strip(), prefix="action")
    un_update_item()
    return weechat.WEECHAT_RC_OK


def do_git_pull(path):
    """Update local git repository, in background."""
    weechat.hook_process_hashtable(
        "git",
        {"arg1": "-C", "arg2": path, "arg3": "pull"},
        5 * 60 * 1000,
        "un_git_pull_cb", "")


def get_git_path():
    """Return path to local git repository."""
    return os.path.expanduser(
        weechat.config_get_plugin("git_compile_location"))


def is_devel_mode():
    """Return True if devel version or git commits are checked."""
    return option_bool("uses_devel") or option_bool("uses_git")


def check_git(infos):
    """Check if new commits for local git repository are available.

    Return a tuple: True/False and reason, if it was not possible to check.
    """
    path = get_git_path()
    if not path:
        return False, "option git_compile_location is not set"
    commit = get_git_version(path)
    if not commit:
        return False, "no commit found in git repository \"%s\"" % path
    return commit != infos.get("git", commit), ""


def check_update(infos):
    """Check if a new version is available.

    Return a tuple: text (empty = no new version) and reason, if it was not
    possible to check for a new version.
    """
    if option_bool("uses_devel"):
        if is_new_devel(infos):
            return eval_text(weechat.config_get_plugin("update_text")), ""
        if (weechat.info_get("version", "").endswith("-dev")
                and not get_running_commit()):
            return "", "commit of running devel version is unknown"
        return "", ""
    if option_bool("uses_git"):
        new_commits, reason = check_git(infos)
        if new_commits:
            return eval_text(weechat.config_get_plugin("update_text")), ""
        return "", reason
    if is_newer(infos.get("stable_number")):
        text = eval_text(weechat.config_get_plugin("update_text_stable"))
        return text.replace("%s", infos.get("stable", "?")), ""
    return "", ""


def un_update_item():
    """Build text of bar item with infos in cache, return check_update()."""
    global item_text
    infos = read_infos()
    text, reason = check_update(infos)
    countdown = get_countdown_text(infos)
    if (text and countdown and is_devel_mode()
            and option_bool("update_with_countdown")):
        item_text = "%s%s, %s" % (text, weechat.color("reset"), countdown)
    else:
        item_text = text or countdown
    weechat.bar_item_update(BAR_ITEM_NAME)
    return text, reason


def print_result(buffer, text, reason):
    """Display result of command /upgrade_check."""
    version = weechat.info_get("version", "")
    if reason:
        print_message("unable to check for a new version: %s" % reason,
                      buffer, "error")
    elif text:
        print_message("%s%s (running version: %s)" % (
            text, weechat.color("reset"), version), buffer)
    elif option_bool("uses_git") and not option_bool("uses_devel"):
        print_message("git repository is up to date (running version: %s)" % (
            version), buffer)
    else:
        print_message("WeeChat %s is up to date" % version, buffer)
    infos = read_infos()
    days = get_days_left(infos)
    if days is not None and days > 0:
        print_message("next stable version: %s, %s (%d day%s left)" % (
            infos.get("next_stable", "?"), infos["next_stable_date"],
            days, "" if days == 1 else "s"), buffer)


def download_finished(buffer_name, error):
    """Check the downloaded file and update bar item.

    buffer_name is the full name of the buffer where the command /upgrade_check
    was used (empty = automatic check, only errors are displayed).
    """
    # buffer could be closed in the meantime: use core buffer
    buffer = weechat.buffer_search("==", buffer_name) if buffer_name else ""
    if error:
        print_message("download failed: %s" % error, buffer, "error")
        return
    infos = read_infos()
    missing = [key for key in ("stable", "stable_number") if key not in infos]
    if missing:
        print_message("invalid infos from %s (missing: %s)" % (
            URL_INFOS, ", ".join(missing)), buffer, "error")
        return
    text, reason = un_update_item()
    if buffer_name:
        print_result(buffer, text, reason)
    if (option_bool("uses_git") and option_bool("git_pull")
            and check_git(infos)[0]):
        do_git_pull(get_git_path())


def un_url_cb(data, url, options, output):
    """Callback on download of URL (WeeChat >= 4.1.0)."""
    error = output.get("error", "")
    if not error and output.get("response_code", "200") != "200":
        error = "HTTP code %s" % output["response_code"]
    download_finished(data, error)
    return weechat.WEECHAT_RC_OK


def un_process_cb(data, command, return_code, out, err):
    """Callback on download of URL (WeeChat < 4.1.0)."""
    if return_code == weechat.WEECHAT_HOOK_PROCESS_RUNNING:
        return weechat.WEECHAT_RC_OK
    download_finished(
        data, "return code %s" % return_code if return_code else "")
    return weechat.WEECHAT_RC_OK


def un_update_cache(buffer_name=""):
    """Download infos."""
    options = {"file_out": get_filename_infos()}
    if int(weechat.info_get("version_number", "") or 0) >= 0x04010000:
        weechat.hook_url(URL_INFOS, options, TIMEOUT_DOWNLOAD,
                         "un_url_cb", buffer_name)
    else:
        weechat.hook_process_hashtable("url:%s" % URL_INFOS, options,
                                       TIMEOUT_DOWNLOAD,
                                       "un_process_cb", buffer_name)


def un_day_changed(data, signal, signal_data):
    """Callback for signal "day_changed"."""
    un_update_cache()
    return weechat.WEECHAT_RC_OK


def un_config_changed(data, option, value):
    """Callback for changes of options."""
    un_update_item()
    return weechat.WEECHAT_RC_OK


def up_item_cb(data, item, window):
    """Callback for bar item."""
    return item_text


def un_cmd(data, buffer, args):
    """Callback for command /upgrade_check."""
    un_update_cache(weechat.buffer_get_string(buffer, "full_name"))
    return weechat.WEECHAT_RC_OK


def main():
    """Main function."""
    if not weechat.register(SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION,
                            SCRIPT_LICENSE, SCRIPT_DESC, "", ""):
        return
    for option, (default_value, description) in settings.items():
        if not weechat.config_is_set_plugin(option):
            weechat.config_set_plugin(option, default_value)
        weechat.config_set_desc_plugin(option, "%s (default: \"%s\")" % (
            description, default_value))

    weechat.hook_command("upgrade_check",
                         "Check for a new version and display the result", "",
                         "The bar item is called \"%s\"." % BAR_ITEM_NAME,
                         "", "un_cmd", "")

    weechat.bar_item_new(BAR_ITEM_NAME, "up_item_cb", "")
    weechat.hook_signal("day_changed", "un_day_changed", "")
    weechat.hook_config("plugins.var.python." + SCRIPT_NAME + ".*",
                        "un_config_changed", "")

    # Update the cache when it starts up.
    un_update_cache()


if __name__ == "__main__" and import_ok:
    main()
