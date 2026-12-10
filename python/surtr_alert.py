# -*- coding: utf-8 -*-
#
# surtr_alert.py - Notification plugin for WeeChat on Linux
# Version: 3.0.1
# Author: SrMetus
# SPDX-FileCopyrightText: 2026 SrMetus <srmetusdev@gmail.com>
# SPDX-License-Identifier: MIT
#
# Description:
#   Notify for mentions, private messages, notices and friend presence.
#   Uses native WeeChat configuration.
#

import weechat
import shlex
import shutil
import os
import re
import time
import json
import platform
from pathlib import Path

# ------------------------------------------------------------
# CONSTANTS
# ------------------------------------------------------------

SCRIPT_NAME = "surtr_alert"
SCRIPT_AUTHOR = "SrMetus"
SCRIPT_VERSION = "3.0.1"
SCRIPT_LICENSE = "MIT"
SCRIPT_DESC = "Smart IRC notifications"

# Options stored in native WeeChat configuration
OPTIONS = {
    # Notifications
    "notify.mention": "on",
    "notify.pv": "on",
    "notify.notice": "on",
    "notify.join": "on",
    "notify.quit": "off",
    "dnd.enabled": "off",
    "dnd.until": "0",
    "privacy.enabled": "off",
    "notification.timeout": "5000",  # Desktop expiration in milliseconds
    "focus.suppress": "on",
    "focus.window_title": "weechat",
    "antispam.enabled": "on",
    "antispam.cooldown": "5",

    # Delivery methods
    "method.primary": "notify-send",  # terminal, notify-send, zenity, log
    "method.fallback": "terminal",

    # Sound
    "sound.enabled": "on",
    "sound.cmd": "",  # Auto-detect when empty
    "sound.file": "",  # Optional custom sound file path

    "sound.pv": "",
    "sound.mention": "",
    "sound.notice": "",
    "sound.join": "",
    "sound.quit": "",

    # Friend lists are configured only through friends.list.<server>.
    "presence.method": "auto",
    "presence.poll_interval": "30",

    # Filters
    "filters.channels": "",  # Monitored channels (empty = all)
    "filters.ignore_nicks": "NickServ,ChanServ,MemoServ",

    # General
    "debug": "off",
}

# Global variables
ignore_nicks = set()
monitored_channels = set()
my_nick = ""
debug = False

# Cache both available and missing executables until the script is reloaded.
program_cache = {}
pending_processes = {}
process_sequence = 0
PROCESS_TIMEOUT = 2000
SOUND_TIMEOUT = 30000
FOCUS_TIMEOUT = 500
SMART_CACHE_LIMIT = 1024
cooldown_cache = {}
focus_pending = None
focus_retry_after = 0.0

# ------------------------------------------------------------
# UTILITY FUNCTIONS
# ------------------------------------------------------------

def get_config(key, default=None):
    """Read a WeeChat configuration option."""
    option = f"plugins.var.python.{SCRIPT_NAME}.{key}"
    value = weechat.config_get(option)
    if value:
        return weechat.config_string(value)
    return default

def set_config(key, value):
    """Set a WeeChat plugin option."""
    option = f"plugins.var.python.{SCRIPT_NAME}.{key}"
    weechat.config_set_plugin(key, value)


# Exact obsolete keys only: never remove options using a prefix or wildcard.
OBSOLETE_KEYWORD_OPTIONS = ("notify.keyword", "keywords.list", "sound.keyword")


def initialize_configuration():
    """Migrate before adding defaults, retaining unrecognized legacy values."""
    if weechat.config_is_set_plugin("notify.private"):
        legacy = get_config("notify.private", "")
        if not weechat.config_is_set_plugin("notify.pv"):
            if legacy.strip().lower() in ("on", "off"):
                set_config("notify.pv", legacy.strip().lower())
        if legacy.strip().lower() in ("on", "off"):
            # Confirm the destination exists before removing the old key.
            if weechat.config_is_set_plugin("notify.pv"):
                weechat.config_unset_plugin("notify.private")
    for key in OBSOLETE_KEYWORD_OPTIONS:
        if weechat.config_is_set_plugin(key):
            weechat.config_unset_plugin(key)
    for key, default in OPTIONS.items():
        if not weechat.config_is_set_plugin(key):
            set_config(key, default)
    if get_config("friends.list", "").strip():
        ui_message(
            "Legacy friends.list is preserved but inactive. Copy selected "
            "friends manually with /alert friend add <nick> -server <server> "
            "or /set plugins.var.python.surtr_alert.friends.list.<server> "
            "<nick1,nick2>. Merge with existing server lists; unset the legacy "
            "option only after checking every intended server.", "yellow"
        )


def dnd_status():
    """Describe the effective mode with a local, human-readable deadline."""
    if not dnd_active():
        return "off"
    value = get_config("dnd.until", "0").strip()
    if not re.fullmatch(r"[0-9]{1,12}", value):
        return "on (indefinite; invalid expiration setting)"
    if not int(value):
        return "on (indefinite)"
    try:
        expiration = time.strftime(
            "%Y-%m-%d %H:%M:%S %Z", time.localtime(int(value))
        )
    except (ValueError, OverflowError, OSError):
        return "on (expiration cannot be displayed in local time)"
    return f"on (until {expiration})"


def ui_text(value, color=""):
    """Use native foreground colors and always restore the terminal theme."""
    return (weechat.color(color) + str(value) + weechat.color("reset")
            if color else str(value))


UI_SECTION_ICONS = {
    "SERVER": "🌐", "NOTIFICATIONS": "🔔", "DELIVERY": "📡",
    "SOUND": "🔊", "FRIENDS": "👥", "FILTERS": "🔎",
    "SMART SETTINGS": "⚙", "PRIVACY": "🔒", "COMMANDS": "📖",
    "DEBUGGING": "🐛", "CONFIGURATION": "⚙", "ENVIRONMENT": "🩺",
}


def ui_heading(title):
    section = title.split(" — ", 1)[0]
    icon = UI_SECTION_ICONS.get(section, "🔔")
    return ui_text(f"{icon} {title}", "bold")


def ui_separator():
    return ui_text("━" * 30, "cyan")


def ui_notification_title(event, title):
    """Decorate notification titles without terminal formatting codes."""
    icon = {"pv": "💬", "mention": "🔔", "notice": "📣",
            "join": "🟢", "quit": "🔴", "test": "🔔"}[event]
    return f"{icon} {title}"


def ui_brand():
    return ui_heading(f"SURTR ALERT {SCRIPT_VERSION}")


def ui_message(message, color=""):
    weechat.prnt("", ui_text(message, color))


def ui_state(value):
    """Color states without changing their effective meaning or stored value."""
    word = value.split(" ", 1)[0].lower()
    color = {"on": "green", "online": "green", "off": "red",
             "offline": "red", "unknown": "yellow"}.get(word, "yellow")
    if "invalid" in value or "cannot" in value:
        color = "yellow"
    return ui_text(value, color)


def ui_row(label, value):
    # Bound padding so long configuration keys cannot widen every other row.
    if len(label) > 18:
        ui_message(f"  {label}:")
        ui_message(f"    {value}")
    else:
        ui_message(f"  {label + ':':<19} {value}")


COMMAND_HELP = """COMMANDS
/alert - Current server summary
/alert doctor - Environment and backend diagnostics
/alert config - Detailed plugin settings for this buffer
/alert help - Command reference (also /help alert)

NOTIFICATIONS
/alert on|off - Enable/disable all notification events
/alert method terminal|notify-send|zenity|log - Primary delivery method
/set plugins.var.python.surtr_alert.notify.pv off
  Event keys: pv, mention, notice, join (online), quit (offline).

FRIENDS
/alert friend add|del <nick> [-server <server>] - Edit this server's list
/alert friend list|status [-server <server>] - Presence and counts
  Server defaults to the current buffer; outside IRC, -server is required.
  Lists are independent. Legacy friends.list is inactive.

SOUND
/alert sound on|off - Enable/disable all sounds
/alert soundfile <path|clear> - Set/clear the global sound file
/set plugins.var.python.surtr_alert.sound.cmd paplay /path/default.oga
/set plugins.var.python.surtr_alert.sound.pv /path/private.oga
  sound.<event>: pv, mention, notice, join, quit; empty uses global sound.
  Usable event files override sound.cmd and sound.file.

FILTERS
/alert ignore add|del <nick> - Edit ignored nicknames
/alert ignore list - Show ignored nicknames
/alert channel add|del <channel> - Edit monitored channels
/alert channel list - Show monitored channels
/alert channel clear - Monitor all channels

PRIVACY
/alert privacy on|off|status - Hide message content
/alert dnd on|off|<minutes>|status - Suppress delivery; 1..10080 minutes
  Timed DND shows local expiration; on without a duration is indefinite.

DEBUGGING
/alert debug on|off - Diagnostic messages without message content
/alert test - Test delivery (respects DND)"""


def command_help():
    """Share the same categorized help in both WeeChat entry points."""
    lines = [ui_brand(), ui_separator()]
    lines.extend(ui_heading(line) if line.isupper() else line
                 for line in COMMAND_HELP.splitlines() if line)
    return "\n".join(lines)


def display_status(buffer):
    """Show a compact summary; /alert config provides additional details."""
    ui_message(ui_brand())
    ui_message(ui_separator())
    server = weechat.buffer_get_string(buffer, "localvar_server") or ""
    ui_message(ui_heading("SERVER"))
    if server and valid_server(server):
        ui_row("Network", server)
        nick = get_current_nick(server)
        ui_row("Nickname", nick or ui_text(
            "unavailable (disconnected)", "yellow"))
        tracker = FriendPresence(server)
        ui_row("Tracked friends", len(tracker.names))
    else:
        ui_row("Network", ui_text("no IRC server context", "yellow"))
        ui_row("Tracked friends", "not applicable")
    ui_message(ui_heading("NOTIFICATIONS"))
    for event, label in (("pv", "Private messages"), ("mention", "Mentions"),
                         ("notice", "Notices"), ("join", "Friend online"),
                         ("quit", "Friend offline")):
        value = get_config("notify." + event, OPTIONS["notify." + event])
        ui_row(label, ui_state("on" if value == "on" else "off"))
    ui_message(ui_heading("DELIVERY"))
    ui_row("Primary method", get_config("method.primary", "notify-send"))
    ui_row("Sound", ui_state(
        "on" if get_config("sound.enabled", "on") == "on" else "off"))
    ui_row("Timeout", f"{notification_timeout()} ms")
    ui_message(ui_heading("SMART SETTINGS"))
    ui_row("Focus suppression", ui_state(
        "on" if smart_enabled("focus.suppress") else "off"))
    ui_row("Anti-spam", ui_state(
        "on" if smart_enabled("antispam.enabled") else "off"))
    ui_row("Cooldown", f"{cooldown_seconds()} seconds")
    ui_row("Do not disturb", ui_state(dnd_status()))
    ui_row("Privacy", ui_state("on" if privacy_enabled() else "off"))
    ui_row("Debug", ui_state("on" if debug else "off"))


def ui_duration(milliseconds):
    """Format a duration for display without changing configuration values."""
    parts = []
    for size, unit in ((3600000, "hour"), (60000, "minute"),
                       (1000, "second"), (1, "millisecond")):
        count, milliseconds = divmod(milliseconds, size)
        if count:
            parts.append(f"{count} {unit}{'s' if count != 1 else ''}")
    return " ".join(parts) or "0 seconds"


def ui_sound_file(key, default):
    """Show a filename only; native /set retains access to the full path."""
    value = get_config(key, "").strip()
    return os.path.basename(value) or default


def display_configuration(buffer):
    """Present known settings with readable labels and explicit scope."""
    ui_message(ui_brand())
    ui_message(ui_separator())
    ui_message(ui_heading("CONFIGURATION — Global settings"))
    ui_message(ui_heading("NOTIFICATIONS"))
    events = (("pv", "Private messages"), ("mention", "Mentions"),
              ("notice", "Notices"), ("join", "Friend online"),
              ("quit", "Friend offline"))
    for event, label in events:
        value = get_config("notify." + event, OPTIONS["notify." + event])
        ui_row(label, ui_state("on" if value == "on" else "off"))
    ui_message(ui_heading("DELIVERY"))
    ui_row("Primary method", get_config("method.primary", "notify-send")
           or "No method selected")
    ui_row("Fallback method", get_config("method.fallback", "terminal")
           or "No fallback selected")
    ui_row("Timeout", ui_duration(notification_timeout()))
    ui_message(ui_heading("SOUND"))
    ui_row("Sound", ui_state(
        "on" if get_config("sound.enabled", "on") == "on" else "off"))
    ui_row("Player", "Custom command (see /set)"
           if get_config("sound.cmd", "").strip() else "Automatic")
    ui_row("Default sound", ui_sound_file("sound.file", "Automatic"))
    for event, label in events:
        ui_row(label, ui_sound_file("sound." + event, "Default"))
    ui_message(ui_heading("FILTERS"))
    ui_row("Ignored nicknames", get_config("filters.ignore_nicks", "").strip()
           or "None")
    ui_row("Monitored channels", get_config("filters.channels", "").strip()
           or "All channels")
    ui_message(ui_heading("SMART SETTINGS"))
    ui_row("Focus suppression", ui_state(
        "on" if smart_enabled("focus.suppress") else "off"))
    ui_row("Window title", focus_title())
    ui_row("Anti-spam", ui_state(
        "on" if smart_enabled("antispam.enabled") else "off"))
    ui_row("Cooldown", ui_duration(cooldown_seconds() * 1000))
    ui_row("Do not disturb", ui_state(dnd_status()))
    ui_row("Privacy", ui_state("on" if privacy_enabled() else "off"))
    ui_row("Debug", ui_state("on" if debug else "off"))
    ui_message(ui_heading("FRIENDS"))
    method = get_config("presence.method", "auto")
    methods = {"auto": "Automatic", "monitor": "MONITOR", "ison": "ISON"}
    ui_row("Global method", methods.get(method, "Automatic (default)"))
    interval = get_config("presence.poll_interval", "30")
    seconds = (int(interval) if re.fullmatch(r"[0-9]{1,5}", interval)
               and 1 <= int(interval) <= 86400 else 30)
    ui_row("Global interval", ui_duration(seconds * 1000))
    server = weechat.buffer_get_string(buffer, "localvar_server") or ""
    if server and valid_server(server):
        ui_row("Server", server)
        method = presence_option(server, "presence.method", "auto")
        method_label = methods.get(method, "Automatic (default)")
        if get_config(f"presence.method.{server}") is None:
            method_label += " (global)"
        ui_row("Server method", method_label)
        interval_label = ui_duration(presence_interval(server) * 1000)
        if get_config(f"presence.poll_interval.{server}") is None:
            interval_label += " (global)"
        ui_row("Server interval", interval_label)
        ui_row("Tracked friends", len(FriendPresence(server).names))
        ui_message("Friend lists are server-specific: /alert friend list")
    else:
        ui_message("Select an IRC buffer for server presence settings.", "yellow")
    ui_message("Raw settings: /set plugins.var.python.surtr_alert.*")


def debug_log(msg):
    """Print diagnostic messages when debugging is enabled."""
    if debug:
        weechat.prnt("", f"[Surtr Alert debug] {msg}")

def get_current_nick(server=""):
    """Return the current nick for the event's server, without a fallback."""
    global my_nick
    nick = weechat.info_get("irc_nick", server) or ""
    if not server:
        my_nick = nick
    return nick

def find_program(name):
    """Resolve an executable without spawning a process; cache misses too."""
    if name not in program_cache:
        program_cache[name] = shutil.which(os.path.expanduser(name))
    return program_cache[name]


def read_system_file(filename):
    """Read bounded system metadata; absent optional files are normal."""
    try:
        with open(filename, encoding="utf-8", errors="replace") as stream:
            return stream.read(8192)
    except OSError:
        return ""


def environment_info():
    """Describe evidence, never infer working services from environment hints."""
    kernel = platform.release().lower()
    wsl = ("microsoft" in kernel or "wsl" in kernel
           or bool(os.environ.get("WSL_INTEROP")))
    wslg = wsl and os.path.isdir("/mnt/wslg")
    release = read_system_file("/etc/os-release")
    if not release:
        release = read_system_file("/usr/lib/os-release")
    distro = "Unknown Linux distribution"
    for line in release.splitlines():
        if line.startswith("PRETTY_NAME="):
            distro = line.partition("=")[2].strip().strip('\"\'')
            break
    wayland = (bool(os.environ.get("WAYLAND_DISPLAY"))
               or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland")
    x11 = bool(os.environ.get("DISPLAY"))
    display = ("Wayland + X11 hints" if wayland and x11 else
               "Wayland hints" if wayland else "X11 hints" if x11 else
               "Headless (no display hints)")
    audio = []
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    if os.environ.get("PULSE_SERVER") or os.path.exists("/mnt/wslg/PulseServer"):
        audio.append("PulseAudio endpoint hint")
    if runtime and os.path.exists(os.path.join(runtime, "pulse/native")):
        audio.append("PulseAudio socket hint")
    if runtime and os.path.exists(os.path.join(runtime, "pipewire-0")):
        audio.append("PipeWire socket hint (Pulse compatibility unverified)")
    if os.path.isdir("/dev/snd"):
        audio.append("ALSA device hint")
    return {"distribution": distro,
            "platform": "WSL + WSLg hints" if wslg else "WSL" if wsl else
            "Native Linux" if platform.system() == "Linux" else platform.system(),
            "display": display, "audio": "; ".join(audio) or "No audio hints"}


def focus_capability():
    """Only query a potentially usable X11 session; never query Windows focus."""
    if os.environ.get("WT_SESSION"):
        return "Unsupported", "Windows Terminal focus is not X11"
    if (os.environ.get("WAYLAND_DISPLAY") or
            os.environ.get("XDG_SESSION_TYPE", "").lower() not in ("", "x11")):
        return "Unsupported", "Native Wayland/other session; focus fails open"
    if not os.environ.get("DISPLAY"):
        return "Unsupported", "No X11 display; focus fails open"
    if not find_program("xprop"):
        return "Missing", "Install xprop for X11 focus detection"
    if time.monotonic() < focus_retry_after:
        return "Unverified", "X11 query failed; retry after 60 seconds"
    return "Unverified", "X11 candidate; active-window validation required"


def diagnostic_row(label, state, detail):
    color = {"Available": "green", "Missing": "red"}.get(state, "yellow")
    # Metadata/configuration must not inject terminal controls or extra lines.
    detail = "".join(c for c in str(detail) if c.isprintable())[:240]
    ui_row(label, ui_text(f"● {state}", color) + " — " + detail)


def display_doctor():
    """Read-only diagnostics: queries never notify, play audio or start daemons."""
    program_cache.clear()
    info = environment_info()
    ui_message(ui_brand())
    ui_message(ui_separator())
    ui_message(ui_heading("ENVIRONMENT"))
    for label, detail in (("Distribution", info["distribution"]),
                          ("Platform", info["platform"]),
                          ("WeeChat", weechat.info_get("version", "") or "Unknown"),
                          ("Python", platform.python_version())):
        state = "Unverified" if detail.startswith("Unknown") else "Available"
        diagnostic_row(label, state, detail)
    diagnostic_row("Display", "Unverified", info["display"])
    ui_message(ui_heading("DELIVERY"))
    for name in ("notify-send", "zenity"):
        diagnostic_row(name, "Available" if find_program(name) else "Missing",
                       "Executable only; backend unverified" if find_program(name)
                       else "Optional; use terminal/log or install this utility")
    for key in ("primary", "fallback"):
        method = get_config("method." + key, "")
        state = ("Unsupported" if method not in ("notify-send", "zenity", "terminal", "log")
                 else "Missing" if method in ("notify-send", "zenity") and not find_program(method)
                 else "Available" if method in ("terminal", "log") else "Unverified")
        diagnostic_row(key.title(), state, method or "Empty method; configure terminal/log")
    ui_message(ui_heading("SOUND"))
    players = [p for p in AUDIO_PLAYERS if find_program(p)]
    diagnostic_row("Audio players", "Available" if players else "Missing",
                   ", ".join(players) or "Install an optional player or disable sound")
    diagnostic_row("Audio environment", "Unverified", info["audio"])
    sound = get_sound_command()
    usable = bool(sound and find_program(sound[0]))
    diagnostic_row(
        "Sound selection", "Unverified" if usable else "Missing",
        "Player found; file decoding and playback unverified" if usable else
        "Set a readable sound.file and install its player",
    )
    diagnostic_row("Sound enabled", "Available",
                   get_config("sound.enabled", "on"))
    diagnostic_row("Focus", *focus_capability())
    ui_message(ui_separator())
    # Use the bus daemon itself: a failed connection cannot prove service absence.
    if find_program("gdbus"):
        def service_result(code, output):
            value = output.strip()
            state = ("Available" if code == 0 and value == "(true,)" else
                     "Missing" if code == 0 and value == "(false,)" else "Unverified")
            diagnostic_row("🔔 Service", state,
                           "Notification bus owner present; rendering unverified" if state == "Available" else
                           "No notification bus owner; check desktop service or use fallback" if state == "Missing" else
                           "Session bus query failed/timed out; check your desktop session")
        start_process(["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus",
                       "--object-path", "/org/freedesktop/DBus", "--method",
                       "org.freedesktop.DBus.NameHasOwner", "org.freedesktop.Notifications"],
                      PROCESS_TIMEOUT, service_result, capture_output=True)
    else:
        diagnostic_row("🔔 Service", "Unverified", "Optional gdbus missing; delivery still attempts configured backend")
    if find_program("pactl"):
        start_process(["pactl", "info"], PROCESS_TIMEOUT,
                      lambda code, output: diagnostic_row(
                          "🔊 Pulse service", "Available" if code == 0 else "Unverified",
                          "Pulse protocol responds (PulseAudio/PipeWire); playback unverified" if code == 0 else
                          "Connection failed/timed out; check audio session or WSLg"))
    else:
        diagnostic_row("🔊 Pulse service", "Unverified", "Optional pactl missing; ALSA/player delivery remains available")


AUDIO_PLAYERS = ("paplay", "aplay", "canberra-gtk-play", "ffplay")


def default_sound_command():
    """Try existing theme files; never play noise or a nonexistent placeholder."""
    roots = [os.path.expanduser("~/.local/share"), "/usr/local/share", "/usr/share"]
    for root in roots:
        for name in ("message", "message-new-instant", "complete", "bell"):
            for extension in ("oga", "ogg", "wav"):
                filename = os.path.join(root, "sounds", "freedesktop", "stereo",
                                        name + "." + extension)
                if not os.path.isfile(filename) or not os.access(filename, os.R_OK):
                    continue
                for player in AUDIO_PLAYERS:
                    if player == "aplay" and extension != "wav":
                        continue
                    if find_program(player):
                        flags = {"canberra-gtk-play": ["-f"],
                                 "ffplay": ["-nodisp", "-autoexit", "-loglevel", "quiet"]}.get(player, [])
                        return [player, *flags, filename]
    if find_program("canberra-gtk-play"):
        return ["canberra-gtk-play", "-i", "message", "-d", "weechat"]
    return []


def detect_sound_system():
    """Select an installed audio player without executing detection commands."""
    for program in AUDIO_PLAYERS:
        if find_program(program):
            return program
    return None


def privacy_enabled():
    """Fail closed for malformed privacy settings."""
    return get_config("privacy.enabled", "off").strip().lower() != "off"


def private_body(message, sender="", event_type=""):
    """Keep metadata separate from untrusted content on every delivery path."""
    if privacy_enabled() and event_type not in ("join", "quit"):
        return f"{sender}: [content hidden]" if sender else "[content hidden]"
    return message


def cancel_notifications():
    """Discard focus and delivery work without changing friend presence."""
    global focus_pending
    focus_pending = None
    jobs = list(pending_processes.values())
    pending_processes.clear()
    for job in jobs:
        if job.get("hook"):
            weechat.unhook(job["hook"])


def dnd_active():
    """Read persisted wall-clock expiration; malformed settings fail closed."""
    if get_config("dnd.enabled", "off").strip().lower() == "off":
        return False
    value = get_config("dnd.until", "0").strip()
    if not re.fullmatch(r"[0-9]{1,12}", value):
        return True
    deadline = int(value)
    if deadline and time.time() >= deadline:
        set_config("dnd.enabled", "off")
        set_config("dnd.until", "0")
        return False
    return True


def customization_config_cb(data, option, value):
    """Cancel queued work even when modes are changed directly with /set."""
    key = option.removeprefix(f"plugins.var.python.{SCRIPT_NAME}.")
    if ((key in ("dnd.enabled", "dnd.until") and dnd_active())
            or (key == "privacy.enabled" and privacy_enabled())):
        cancel_notifications()
    return weechat.WEECHAT_RC_OK


def customization_timer_cb(data, remaining_calls):
    """Expire timed DND without blocking or disturbing presence polling."""
    if dnd_active():
        cancel_notifications()
    return weechat.WEECHAT_RC_OK


def customization_command(parts):
    """Validate mode commands before changing any persisted setting."""
    mode = parts[0].lower()
    action = parts[1].lower() if len(parts) == 2 else ""
    minutes = (int(action) if re.fullmatch(r"[0-9]{1,5}", action)
               else 0)
    if action not in ("on", "off", "status") and not (
            mode == "dnd" and 1 <= minutes <= 10080):
        usage = "on|off|1..10080|status" if mode == "dnd" else "on|off|status"
        ui_message(f"Usage: /alert {mode} {usage}", "red")
        return
    if action != "status":
        if mode == "dnd":
            deadline = str(int(time.time()) + minutes * 60) if minutes else "0"
            set_config("dnd.until", deadline)
        set_config(f"{mode}.enabled", "off" if action == "off" else "on")
        if action != "off":
            cancel_notifications()
    enabled = dnd_active() if mode == "dnd" else privacy_enabled()
    status = dnd_status() if mode == "dnd" else ("on" if enabled else "off")
    ui_row("🌙 Do not disturb" if mode == "dnd" else "🔒 Privacy",
           ui_state(status))


def sound_file_command(value):
    """Validate a regular readable file and pass its absolute path literally."""
    if not value or any(ord(char) < 32 for char in value):
        return []
    try:
        filename = os.path.abspath(os.path.expanduser(value))
        if not os.path.isfile(filename) or not os.access(filename, os.R_OK):
            return []
    except (OSError, ValueError):
        return []
    for player, flags in (
        ("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet"]),
        ("paplay", []), ("aplay", []), ("canberra-gtk-play", ["-f"]),
    ):
        if player == "aplay" and Path(filename).suffix.lower() != ".wav":
            continue
        if find_program(player):
            return [player, *flags, filename]
    return []


def get_sound_command(event_type=""):
    """Return an argument list; custom commands never receive shell expansion."""
    if event_type in ("pv", "mention", "notice", "join", "quit"):
        arguments = sound_file_command(
            get_config(f"sound.{event_type}", "").strip()
        )
        if arguments:
            return arguments
    sound_cmd = get_config("sound.cmd", "")
    if sound_cmd:
        try:
            arguments = shlex.split(sound_cmd)
        except ValueError:
            debug_log("Invalid sound.cmd quoting")
            return []
        # Direct shell invocations are not supported either.
        shells = {"sh", "bash", "dash", "zsh", "fish", "ksh", "csh", "tcsh"}
        if not arguments or Path(arguments[0]).name in shells:
            debug_log("sound.cmd must name an audio executable")
            return []
        return arguments

    arguments = sound_file_command(get_config("sound.file", "").strip())
    if arguments:
        return arguments

    return default_sound_command()


def notification_timeout():
    """Accept positive decimal milliseconds up to one day; otherwise use 5000."""
    value = get_config("notification.timeout", "5000").strip()
    if re.fullmatch(r"[0-9]{1,8}", value):
        duration = int(value)
        if 1 <= duration <= 86400000:
            return duration
    debug_log("Invalid notification.timeout; using 5000 ms")
    return 5000


def start_process(arguments, timeout, completion, log_entry=None,
                  capture_output=False):
    """Start one native async job and retain state until its final callback."""
    global process_sequence
    process_sequence += 1
    token = str(process_sequence)
    pending_processes[token] = {
        "completion": completion, "log_entry": log_entry, "output": "",
        "capture_output": capture_output,
    }
    try:
        if log_entry is not None:
            hook = weechat.hook_process(
                "func:write_notification_log", timeout, "process_cb", token
            )
        else:
            program = find_program(arguments[0])
            if not program:
                raise FileNotFoundError
            options = {
                f"arg{index}": value
                for index, value in enumerate(arguments[1:], start=1)
            }
            # Without argN, WeeChat splits command; quote a path with spaces.
            command = program if options else shlex.quote(program)
            hook = weechat.hook_process_hashtable(
                command, options, timeout, "process_cb", token
            )
        if not hook:
            raise RuntimeError("Process hook unavailable")
        if token in pending_processes:
            pending_processes[token]["hook"] = hook
    except Exception:
        job = pending_processes.pop(token, None)
        if job is not None:
            job["completion"](weechat.WEECHAT_HOOK_PROCESS_ERROR, "")


def process_cb(data, command, return_code, out, err):
    """Ignore partial results and consume each final result exactly once."""
    job = pending_processes.get(data)
    if job is None:
        return weechat.WEECHAT_RC_OK
    if job["log_entry"] is not None or job["capture_output"]:
        # Capture only explicit query output or the log worker's short status.
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
        limit = 16384 if job["capture_output"] else 16
        job["output"] = (job["output"] + out)[:limit]
    if return_code == weechat.WEECHAT_HOOK_PROCESS_RUNNING:
        return weechat.WEECHAT_RC_OK
    pending_processes.pop(data)
    job["completion"](return_code, job["output"])
    return weechat.WEECHAT_RC_OK


def write_notification_log(data):
    """Run file I/O in WeeChat's child process, returning a status string."""
    try:
        title, message = pending_processes[data]["log_entry"]
        log_dir = Path.home() / ".weechat" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / "surtr_alert.log").open("a", encoding="utf-8") as stream:
            timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
            stream.write(f"{timestamp} [{title}] {message}\n")
        return "ok"
    except Exception:
        return "error"


def sound_finished(return_code, output):
    """Report audio failures without retrying or exposing process output."""
    if return_code != 0:
        debug_log("Sound process failed or timed out")


def play_notification_sound(event_type=""):
    """Play configured audio asynchronously, without invoking a shell."""
    if dnd_active() or get_config("sound.enabled", "on") != "on":
        return
    arguments = get_sound_command(event_type)
    if arguments:
        start_process(arguments, SOUND_TIMEOUT, sound_finished)


def finish_notification(state):
    """Play sound once, even if all configured visual delivery methods fail."""
    if not state["finished"]:
        state["finished"] = True
        if not dnd_active():
            if state["event_type"]:
                play_notification_sound(state["event_type"])
            else:
                play_notification_sound()


def delivery_finished(state, method, return_code, output):
    """Advance to fallback only after a final delivery failure."""
    if state["finished"] or dnd_active():
        state["finished"] = True
        return
    success = return_code == 0
    if method == "zenity":
        # Closing the displayed dialog or its configured expiration is normal.
        success = return_code in (0, 1, 5)
    elif method == "log":
        success = success and output == "ok"
    if success:
        finish_notification(state)
    else:
        debug_log("Notification method failed or timed out")
        deliver_next(state)


def deliver_next(state):
    """Try each distinct configured method at most once."""
    if state["finished"] or dnd_active():
        state["finished"] = True
        return
    state["message"] = private_body(
        state["message"], state["sender"], state["event_type"]
    )
    if not state["methods"]:
        finish_notification(state)
        return
    method = state["methods"].pop(0)
    title, message = state["title"], state["message"]
    completion = lambda code, output: delivery_finished(
        state, method, code, output
    )
    if method == "terminal":
        try:
            weechat.prnt("", f"{title}: {message}")
        except Exception:
            completion(weechat.WEECHAT_HOOK_PROCESS_ERROR, "")
        else:
            completion(0, "")
    elif method == "log":
        start_process([], PROCESS_TIMEOUT, completion, (title, message))
    elif method == "notify-send":
        start_process(
            [method, "-u", state["urgency"], "-t", str(state["duration"]),
             "-a", "WeeChat", "--", title, message],
            PROCESS_TIMEOUT, completion,
        )
    elif method == "zenity":
        seconds = (state["duration"] + 999) // 1000
        start_process(
            [method, "--info", "--no-markup", f"--title={title}",
             f"--text={message}", f"--timeout={seconds}"],
            seconds * 1000 + PROCESS_TIMEOUT, completion,
        )
    else:
        completion(weechat.WEECHAT_HOOK_PROCESS_ERROR, "")


def send_notification(title, message, urgency="normal", event_type="",
                      sender=""):
    """Deliver asynchronously with one fallback and one sound per event."""
    if dnd_active():
        return
    message = private_body(message, sender, event_type)
    methods = list(dict.fromkeys([
        get_config("method.primary", "notify-send"),
        get_config("method.fallback", "terminal"),
    ]))
    state = {
        "title": title, "message": message, "methods": methods,
        "event_type": event_type, "sender": sender,
        "urgency": urgency if urgency in ("low", "normal", "critical") else "normal",
        "duration": notification_timeout(), "finished": False,
    }
    deliver_next(state)


def smart_enabled(key):
    """Validate new boolean options without overwriting user settings."""
    value = get_config(key, "on").strip().lower()
    if value not in ("on", "off"):
        debug_log(f"Invalid {key}; using on")
    return value != "off"


def focus_title():
    """Use an exact, case-sensitive title; reject empty/control-filled values."""
    value = get_config("focus.window_title", "weechat")
    if (not value.strip() or len(value) > 1024
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        debug_log("Invalid focus.window_title; using weechat")
        return "weechat"
    return value


def cooldown_seconds():
    """Accept whole seconds from 1 to 86400, defaulting to five."""
    value = get_config("antispam.cooldown", "5").strip()
    if re.fullmatch(r"[0-9]{1,5}", value) and 1 <= int(value) <= 86400:
        return int(value)
    debug_log("Invalid antispam.cooldown; using 5 seconds")
    return 5


def release_notification(event):
    """Reserve the cooldown before starting any asynchronous delivery."""
    if dnd_active():
        return
    key, title, message, urgency, sender = event
    if smart_enabled("antispam.enabled"):
        now = time.monotonic()
        duration = cooldown_seconds()
        for cached_key, timestamp in list(cooldown_cache.items()):
            if now - timestamp >= duration:
                del cooldown_cache[cached_key]
        if key in cooldown_cache:
            return
        if len(cooldown_cache) >= SMART_CACHE_LIMIT:
            del cooldown_cache[next(iter(cooldown_cache))]
        cooldown_cache[key] = now
    else:
        cooldown_cache.clear()
    send_notification(title, message, urgency, event_type=key[2], sender=sender)


def active_window(output):
    """Accept only a native xprop window-id response, never arbitrary input."""
    match = re.fullmatch(
        r"\s*_NET_ACTIVE_WINDOW\(WINDOW\): window id # (0x[0-9a-fA-F]+)(?:,\s*0x0)*\s*",
        output,
    )
    if match and int(match[1], 16):
        return match[1].lower()
    return None


def window_title(output):
    """Prefer the EWMH title, falling back to the legacy WM_NAME property."""
    for name in ("_NET_WM_NAME", "WM_NAME"):
        match = re.search(
            rf'^{name}\([^\n)]+\) = ("(?:[^"\\\n]|\\.)*")$',
            output, re.MULTILINE,
        )
        if match:
            try:
                return json.loads(match[1])
            except ValueError:
                return None
    return None


def finish_focus(batch, focused):
    """Release each waiting event once; configuration may change mid-query."""
    global focus_pending
    if focus_pending is not batch:
        return
    focus_pending = None
    suppress = (focused and smart_enabled("focus.suppress")
                and focus_title() == batch["title"])
    if not suppress:
        for event in batch["events"]:
            release_notification(event)


def query_focus(batch):
    """Read active window, its title, then confirm the window is still active."""
    def confirmed(code, output):
        # A changed window makes this snapshot uncertain: fail open.
        finish_focus(batch, code == 0 and active_window(output) == batch["id"])

    def titled(code, output):
        if code != 0 or window_title(output) != batch["title"]:
            finish_focus(batch, False)
            return
        start_process(
            ["xprop", "-root", "_NET_ACTIVE_WINDOW"], FOCUS_TIMEOUT,
            confirmed, capture_output=True,
        )

    def selected(code, output):
        global focus_retry_after
        window = active_window(output) if code == 0 else None
        if window is None:
            focus_retry_after = time.monotonic() + 60
            finish_focus(batch, False)
            return
        batch["id"] = window
        start_process(
            ["xprop", "-id", window, "_NET_WM_NAME", "WM_NAME"],
            FOCUS_TIMEOUT, titled, capture_output=True,
        )

    start_process(
        ["xprop", "-root", "_NET_ACTIVE_WINDOW"], FOCUS_TIMEOUT,
        selected, capture_output=True,
    )


def notify_event(server, sender, event_type, title, message, urgency="normal"):
    """Apply shared focus detection and per-server/sender/event throttling."""
    global focus_pending
    if dnd_active():
        return
    message = private_body(message, sender, event_type)
    event = ((server, sender.lower(), event_type), title, message, urgency, sender)
    capability, _ = focus_capability()
    if (not smart_enabled("focus.suppress")
            or capability != "Unverified"
            or time.monotonic() < focus_retry_after):
        release_notification(event)
        return
    if focus_pending is not None:
        if len(focus_pending["events"]) < SMART_CACHE_LIMIT:
            focus_pending["events"].append(event)
        else:
            # Under overload, unavailable focus information must fail open.
            release_notification(event)
        return
    focus_pending = {"title": focus_title(), "events": [event]}
    query_focus(focus_pending)

# ------------------------------------------------------------
# MENTION DETECTION
# ------------------------------------------------------------

def is_mention(msg, server=""):
    """Detect mentions of the current nick on the event's server."""
    nick = get_current_nick(server)

    if not nick:
        return False

    nick_length = len(nick)
    nick = re.escape(nick)
    # Preserve the existing mention patterns, treating nicknames literally.
    patterns = [
        rf'(?i)@{nick}\b',           # @nick
        rf'(?i){nick}[:,!]\s*',      # nick: or nick, or nick!
        rf'(?i)\b{nick}\b',          # A complete nickname word
    ]

    # Avoid false positives for short nicknames.
    if nick_length <= 2:
        patterns = patterns[:2]  # Only @nick and nick: / nick,

    for pattern in patterns:
        if re.search(pattern, msg, re.IGNORECASE):
            return True

    return False

def is_ignored(nick):
    """Check whether a nickname is ignored."""
    global ignore_nicks
    return nick.lower() in ignore_nicks

def is_monitored_channel(channel):
    """Check whether a channel is monitored."""
    global monitored_channels
    if not monitored_channels:
        return True  # Monitor all channels when no filter is set
    return channel.lower() in monitored_channels

# ------------------------------------------------------------
# EVENT HOOKS
# ------------------------------------------------------------

def parse_event(signal, message, command):
    """Parse a server-qualified signal using WeeChat's IRC parser."""
    server, separator, event = signal.partition(",")
    if not separator or not server or event.lower() != f"irc_in_{command.lower()}":
        return "", {}
    parsed = weechat.info_get_hashtable(
        "irc_message_parse", {"message": message, "server": server}
    )
    if not parsed or parsed.get("command", "").upper() != command or not parsed.get("nick"):
        return server, {}
    return server, parsed


def message_parameters(parsed):
    """Read target and body, including on WeeChat versions before paramN."""
    if "param1" in parsed:
        return parsed["param1"], parsed.get("param2", "")
    # Only split the parser's arguments, never the raw IRC prefix or tags.
    parts = parsed.get("arguments", "").split(" ", 1)
    target = parts[0]
    body = parts[1].lstrip(" ") if len(parts) > 1 else ""
    if body.startswith(":"):
        body = body[1:]
    return target, body


def on_privmsg(data, signal, msg):
    """Route each PRIVMSG to exactly one notification type."""
    try:
        server, parsed = parse_event(signal, msg, "PRIVMSG")
        if not parsed:
            return weechat.WEECHAT_RC_OK
        sender = parsed["nick"]
        target, message = message_parameters(parsed)
        nick = get_current_nick(server)
        if not target or not message or is_ignored(sender):
            return weechat.WEECHAT_RC_OK
        if sender.lower() == nick.lower():
            return weechat.WEECHAT_RC_OK

        if weechat.info_get("irc_is_channel", f"{server},{target}") == "1":
            if not is_monitored_channel(target):
                return weechat.WEECHAT_RC_OK
            if (get_config("notify.mention", "on") == "on"
                    and is_mention(message, server)):
                title = ui_notification_title("mention", f"Mention in {target}")
                event_type = "mention"
            else:
                return weechat.WEECHAT_RC_OK
            urgency = "normal"
        else:
            # Only messages addressed to this server's nick are private.
            if (not nick or target.lower() != nick.lower()
                    or get_config("notify.pv", "on") != "on"):
                return weechat.WEECHAT_RC_OK
            title = ui_notification_title("pv", "Private message")
            event_type = "pv"
            urgency = "normal"

        notify_event(
            server, sender, event_type,
            title,
            f"{sender}: {message[:80]}{'...' if len(message) > 80 else ''}",
            urgency,
        )
    except Exception:
        # Parser/API exceptions may contain private message text.
        debug_log("Unable to process PRIVMSG event")
    return weechat.WEECHAT_RC_OK


def on_notice(data, signal, msg):
    """Notify for a parsed NOTICE, preserving service nick filtering."""
    if get_config("notify.notice", "on") != "on":
        return weechat.WEECHAT_RC_OK
    try:
        server, parsed = parse_event(signal, msg, "NOTICE")
        if not parsed or is_ignored(parsed["nick"]):
            return weechat.WEECHAT_RC_OK
        target, message = message_parameters(parsed)
        if not target or not message:
            return weechat.WEECHAT_RC_OK
        sender = parsed["nick"]
        notify_event(
            server, sender, "notice",
            ui_notification_title(
                "notice",
                f"Notice in {target}" if privacy_enabled()
                and weechat.info_get("irc_is_channel", f"{server},{target}") == "1"
                else "Notice",
            ),
            f"{sender}: {message[:80]}{'...' if len(message) > 80 else ''}",
            "low",
        )
    except Exception:
        debug_log("Unable to process NOTICE event")
    return weechat.WEECHAT_RC_OK


# ------------------------------------------------------------
# PER-SERVER FRIEND PRESENCE
# ------------------------------------------------------------

presence_servers = {}
presence_requests = {}
presence_sequence = 0
presence_session = str(time.time_ns())
PRESENCE_TIMEOUT = 15


def valid_server(server):
    """Allow only safe, configured WeeChat server identifiers."""
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", server)
                and weechat.info_get("irc_ptr_server", server))


def valid_friend(server, nick):
    """Bound wire size and reject separators before native nick validation."""
    pattern = r"[A-Za-z\[\]\\`_^{|}][A-Za-z0-9\[\]\\`_^{|}-]{0,63}"
    return bool(re.fullmatch(pattern, nick)
                and weechat.info_get("irc_is_nick", f"{server},{nick}") == "1")


def presence_option(server, key, default):
    """Friend lists are isolated; presence tuning may inherit defaults."""
    if key == "friends.list":
        return get_config(f"{key}.{server}", "")
    return get_config(f"{key}.{server}", get_config(key, default))


def presence_interval(server):
    value = presence_option(server, "presence.poll_interval", "30")
    if re.fullmatch(r"[0-9]{1,5}", value) and 1 <= int(value) <= 86400:
        return int(value)
    return 30


def irc_parameters(parsed):
    """Preserve an empty trailing parameter and support older native parsers."""
    arguments = parsed.get("arguments", "")
    result = []
    while arguments:
        if arguments.startswith(":"):
            result.append(arguments[1:])
            break
        word, _, arguments = arguments.partition(" ")
        result.append(word)
        arguments = arguments.lstrip(" ")
    return result


def presence_batches(nicks, separator=" "):
    """Reserve room for numeric prefixes as well as the 512-byte IRC limit."""
    batch = []
    for nick in nicks:
        if batch and len(separator.join(batch + [nick]).encode("utf-8")) > 300:
            yield batch
            batch = []
        batch.append(nick)
    if batch:
        yield batch


class FriendPresence:
    """Keep nickname observations independent of channel membership."""

    def __init__(self, server):
        self.server = server
        self.mapping = ""
        self.method = ""
        self.names = {}
        self.states = {}
        self.revisions = {}
        self.serial = 0
        self.pending = None
        self.queue = []
        self.next_poll = 0
        self.monitor_due = 0
        self.monitor_members = set()
        self.monitor_failed = False
        self.ison_failed = False
        self.refresh()

    def fold(self, nick):
        value = nick.lower()
        if self.mapping in ("rfc1459", "strict-rfc1459"):
            value = value.translate(str.maketrans("[]\\", "{}|"))
        if self.mapping == "rfc1459":
            value = value.replace("^", "~")
        return value

    def refresh(self):
        mapping = weechat.info_get(
            "irc_server_isupport_value", f"{self.server},CASEMAPPING"
        ) or "rfc1459"
        method = presence_option(self.server, "presence.method", "auto")
        if method not in ("auto", "monitor", "ison"):
            method = "auto"
        if mapping != self.mapping or method != self.method:
            self.states.clear()
            self.revisions.clear()
            self.queue.clear()
            self.monitor_members.clear()
            self.monitor_due = self.next_poll = 0
        self.mapping, self.method = mapping, method
        names = {}
        for nick in presence_option(self.server, "friends.list", "").split(","):
            nick = nick.strip()
            if valid_friend(self.server, nick):
                names[self.fold(nick)] = nick
        for key in self.names.keys() - names.keys():
            self.states.pop(key, None)
            self.revisions.pop(key, None)
        for key in names.keys() - self.names.keys():
            self.states[key] = "unknown"
            self.serial += 1
            self.revisions[key] = self.serial
            self.next_poll = self.monitor_due = 0
        self.names = names
        for key in names:
            self.states.setdefault(key, "unknown")
            self.revisions.setdefault(key, 0)

    def observe(self, nick, status):
        key = self.fold(nick)
        if key not in self.names:
            return
        previous = self.states[key]
        self.states[key] = status
        self.serial += 1
        self.revisions[key] = self.serial
        if previous == "unknown" or previous == status:
            return
        online = status == "online"
        option = "notify.join" if online else "notify.quit"
        if get_config(option, "on" if online else "off") != "on":
            return
        name = self.names[key]
        notify_event(
            self.server, key, "join" if online else "quit",
            ui_notification_title(
                "join" if online else "quit",
                "Friend online" if online else "Friend offline"),
            f"{name} is {status} on {self.server}",
            "normal" if online else "low",
        )

    def monitor_supported(self):
        return (self.method != "ison" and not self.monitor_failed
                and weechat.info_get(
                    "irc_server_isupport", f"{self.server},MONITOR"
                ) == "1")

    def send(self, command):
        # All variable command arguments originate in validated names.
        weechat.hook_signal_send(
            "irc_input_send", weechat.WEECHAT_HOOK_SIGNAL_STRING,
            f"{self.server};;priority_low;;/quote {command}",
        )

    def request(self, kind, nicks=()):
        global presence_sequence
        presence_sequence += 1
        token = f"{SCRIPT_NAME}_{presence_session}_{presence_sequence}"
        pattern = "ison" if kind == "ison" else "surtr_monitor_list"
        if kind == "monitor":
            weechat.hook_hsignal_send("irc_redirect_pattern", {
                "pattern": pattern, "timeout": str(PRESENCE_TIMEOUT),
                "cmd_start": "732", "cmd_stop": "733",
            })
        command = "ISON " + " ".join(nicks) if kind == "ison" else "MONITOR L"
        request = {
            "owner": self, "kind": kind, "nicks": list(nicks),
            "revisions": dict(self.revisions), "method": self.method,
            "mapping": self.mapping, "started": time.monotonic(),
            "command": command,
        }
        self.pending = token
        presence_requests[token] = request
        weechat.hook_hsignal_send("irc_redirect_command", {
            "server": self.server, "pattern": pattern, "signal": token,
            "timeout": str(PRESENCE_TIMEOUT),
        })
        self.send(command)

    def tick(self, now):
        self.refresh()
        if self.pending:
            request = presence_requests.get(self.pending)
            if request and now - request["started"] > PRESENCE_TIMEOUT + 5:
                presence_requests.pop(self.pending, None)
                self.failed(request["kind"])
                self.pending = None
            return
        if not self.names:
            return
        if (self.method == "monitor" and not self.monitor_failed
                and not self.monitor_supported()):
            return
        if self.queue and not self.ison_failed:
            batch = self.queue.pop(0)
            batch = [nick for nick in batch if self.fold(nick) in self.names]
            if batch:
                self.request("ison", batch)
                return
        if self.monitor_supported() and now >= self.monitor_due:
            self.monitor_due = now + max(30, presence_interval(self.server))
            self.request("monitor")
        elif now >= self.next_poll and not self.ison_failed:
            self.next_poll = now + presence_interval(self.server)
            self.queue = list(presence_batches(self.names.values()))
            self.request("ison", self.queue.pop(0))

    def failed(self, kind):
        # Untagged late replies cannot be correlated safely after a timeout.
        if kind == "ison":
            self.ison_failed = True
            self.queue.clear()
        else:
            self.monitor_failed = True
        ui_message(f"Surtr Alert: {self.server} {kind} unavailable; "
                   "presence retained, reconnect to retry.", "yellow")

    def accept_list(self, members):
        self.monitor_members = {self.fold(nick) for nick in members}
        limit = weechat.info_get(
            "irc_server_isupport_value", f"{self.server},MONITOR"
        )
        capacity = len(self.names)
        if limit.isdigit():
            capacity = max(0, int(limit) - len(self.monitor_members))
        missing = [nick for key, nick in self.names.items()
                   if key not in self.monitor_members][:capacity]
        for batch in presence_batches(missing, ","):
            self.send("MONITOR + " + ",".join(batch))
        # Never remove entries: IRC provides no subscription ownership.


def presence_reply_cb(data, signal, result):
    token = result.get("signal", "")
    request = presence_requests.pop(token, None)
    if request is None:
        return weechat.WEECHAT_RC_OK
    tracker = request["owner"]
    if (presence_servers.get(tracker.server) is not tracker
            or tracker.pending != token):
        return weechat.WEECHAT_RC_OK
    tracker.pending = None
    if result.get("server") != tracker.server or result.get("error"):
        tracker.failed(request["kind"])
        return weechat.WEECHAT_RC_OK
    tracker.refresh()
    if (request["mapping"] != tracker.mapping
            or request["method"] != tracker.method):
        return weechat.WEECHAT_RC_OK
    rows = []
    for line in result.get("output", "").splitlines():
        parsed = weechat.info_get_hashtable(
            "irc_message_parse", {"message": line, "server": tracker.server}
        )
        rows.append((parsed.get("command", "").upper(), irc_parameters(parsed)))
    if request["kind"] == "ison":
        # A complete ISON response is exactly one 303, including an empty list.
        if len(rows) != 1 or rows[0][0] != "303" or len(rows[0][1]) != 2:
            tracker.failed("ison")
            return weechat.WEECHAT_RC_OK
        target, body = rows[0][1]
        requested = {tracker.fold(nick) for nick in request["nicks"]}
        online = body.split()
        if (tracker.fold(target) != tracker.fold(get_current_nick(tracker.server))
                or any(not valid_friend(tracker.server, nick) for nick in online)
                or not {tracker.fold(nick) for nick in online} <= requested):
            tracker.failed("ison")
            return weechat.WEECHAT_RC_OK
        online = {tracker.fold(nick) for nick in online}
        for nick in request["nicks"]:
            key = tracker.fold(nick)
            # QUIT/NICK or a new MONITOR event supersedes an older poll.
            if tracker.revisions.get(key) == request["revisions"].get(key):
                tracker.observe(nick, "online" if key in online else "offline")
    else:
        recipient = tracker.fold(get_current_nick(tracker.server))
        if (not rows or rows[-1][0] != "733"
                or any(len(params) != 2 or tracker.fold(params[0]) != recipient
                       for _, params in rows)
                or any(code != "732" for code, _ in rows[:-1])):
            tracker.failed("monitor")
            return weechat.WEECHAT_RC_OK
        members = [nick for _, params in rows[:-1]
                   for nick in params[1].split(",")]
        if all(valid_friend(tracker.server, nick) for nick in members):
            tracker.accept_list(members)
        else:
            tracker.failed("monitor")
    return weechat.WEECHAT_RC_OK


def presence_signal_cb(data, signal, message):
    server, _, event = signal.partition(",")
    tracker = presence_servers.get(server)
    if tracker is None:
        return weechat.WEECHAT_RC_OK
    command = event.rsplit("_", 1)[-1].upper()
    if command not in ("730", "731", "734", "QUIT", "NICK", "005"):
        return weechat.WEECHAT_RC_OK
    if command == "005":
        tracker.refresh()
        return weechat.WEECHAT_RC_OK
    parsed = weechat.info_get_hashtable(
        "irc_message_parse", {"message": message, "server": server}
    )
    if parsed.get("command", "").upper() != command:
        return weechat.WEECHAT_RC_OK
    params = irc_parameters(parsed)
    if command in ("730", "731") and tracker.monitor_supported():
        if (len(params) == 2
                and tracker.fold(params[0]) == tracker.fold(get_current_nick(server))):
            for entry in params[1].split(","):
                nick = entry.split("!", 1)[0]
                if (not valid_friend(server, nick)
                        or tracker.fold(nick) not in tracker.names):
                    continue
                if command == "730":
                    tracker.observe(nick, "online")
                else:
                    # Some networks report false MONITOR offline results.
                    tracker.next_poll = 0
    elif command == "734" and tracker.monitor_supported():
        # A full shared list is not evidence of any friend's presence.
        tracker.monitor_failed = True
        tracker.next_poll = 0
    elif command == "QUIT":
        nick = parsed.get("nick", "")
        if valid_friend(server, nick):
            if tracker.fold(nick) == tracker.fold(get_current_nick(server)):
                presence_connection_cb("", "irc_server_disconnected", server)
            else:
                tracker.observe(nick, "offline")
    elif command == "NICK" and len(params) == 1:
        old, new = parsed.get("nick", ""), params[0]
        if valid_friend(server, old) and valid_friend(server, new):
            if tracker.fold(old) != tracker.fold(new):
                tracker.observe(old, "offline")
                tracker.observe(new, "online")
    return weechat.WEECHAT_RC_OK


def presence_connection_cb(data, signal, server):
    previous = presence_servers.pop(server, None)
    if previous and previous.pending:
        presence_requests.pop(previous.pending, None)
    for key in list(cooldown_cache):
        if key[0] == server and key[2] in ("join", "quit"):
            cooldown_cache.pop(key, None)
    if focus_pending:
        focus_pending["events"][:] = [
            event for event in focus_pending["events"]
            if not (event[0][0] == server and event[0][2] in ("join", "quit"))
        ]
    if signal == "irc_server_connected" and valid_server(server):
        presence_servers[server] = FriendPresence(server)
    return weechat.WEECHAT_RC_OK


def presence_timer_cb(data, remaining_calls):
    # Discover already connected servers on reload without retaining snapshots.
    servers = weechat.infolist_get("irc_server", "", "")
    if servers:
        try:
            while weechat.infolist_next(servers):
                server = weechat.infolist_string(servers, "name")
                if (weechat.infolist_integer(servers, "is_connected")
                        and server not in presence_servers and valid_server(server)):
                    presence_servers[server] = FriendPresence(server)
        finally:
            weechat.infolist_free(servers)
    for tracker in list(presence_servers.values()):
        tracker.tick(time.monotonic())
    return weechat.WEECHAT_RC_OK


def friend_command(buffer, arguments):
    """Select an explicit server or the current buffer's IRC server."""
    parts = arguments.split()
    action = parts.pop(0).lower() if parts else "list"
    server = weechat.buffer_get_string(buffer, "localvar_server") or ""
    if "-server" in parts:
        index = parts.index("-server")
        if index + 1 >= len(parts):
            ui_message("Usage: /alert friend add|del <nick> [-server <server>]", "red")
            return
        server = parts[index + 1]
        del parts[index:index + 2]
    if ((server and not valid_server(server))
            or action not in ("add", "del", "list", "status")):
        ui_message("Invalid server or friend action", "red")
        return
    if not server:
        ui_message("No IRC server context; use -server <server>.", "yellow")
        return
    key = f"friends.list.{server}"
    tracker = presence_servers.get(server)
    if tracker:
        tracker.refresh()
    # Disconnected servers still use their last advertised CASEMAPPING.
    comparison = tracker or FriendPresence(server)
    fold = comparison.fold
    value = get_config(key, "")
    names = {fold(nick.strip()): nick.strip()
             for nick in value.split(",") if nick.strip()}
    if action in ("list", "status") and not parts:
        ui_message(ui_heading(f"FRIENDS — {server}"))
        ui_message(ui_separator())
        counts = {"online": 0, "offline": 0, "unknown": 0}
        width = min(16, max((len(nick) for nick in names.values()), default=0))
        for nick in sorted(names.values(), key=fold):
            status = (tracker.states.get(fold(nick), "unknown")
                      if tracker else "unknown")
            counts[status] += 1
            color = {"online": "green", "offline": "red",
                     "unknown": "yellow"}[status]
            dot = ui_text("●", color)
            label = ui_state(status.capitalize())
            if len(nick) > 16:
                ui_message(f"{dot} {nick}")
                ui_message(f"    {label}")
            else:
                ui_message(f"{dot} {nick:<{width}}  {label}")
        if not names:
            ui_message("No friends configured for this server.", "yellow")
        ui_message(ui_separator())
        ui_row("Total", len(names))
        colors = {"online": "green", "offline": "red", "unknown": "yellow"}
        for status, count in counts.items():
            ui_row(status.capitalize(), ui_text(count, colors[status]))
    elif (action in ("add", "del") and len(parts) == 1
          and valid_friend(server, parts[0])):
        nick = parts[0]
        if action == "add":
            names[fold(nick)] = nick
        else:
            names.pop(fold(nick), None)
        set_config(key, ",".join(sorted(names.values())))
        if tracker:
            tracker.refresh()
        weechat.prnt("", f"👥 Friends updated: {server}")
    else:
        ui_message("Usage: /alert friend add|del <nick> [-server <server>] "
                   "or /alert friend list|status [-server <server>]", "red")


# ------------------------------------------------------------
# COMMANDS
# ------------------------------------------------------------

def cmd_alert(data, buffer, args):
    """Manage the plugin through /alert."""
    global ignore_nicks, monitored_channels, debug

    if not args:
        display_status(buffer)
        return weechat.WEECHAT_RC_OK

    args_parts = args.split(" ", 2)
    cmd = args_parts[0].lower()

    if cmd == "doctor":
        display_doctor()
        return weechat.WEECHAT_RC_OK

    if cmd == "config":
        display_configuration(buffer)
        return weechat.WEECHAT_RC_OK

    if cmd in ("dnd", "privacy"):
        customization_command(args.split())
        return weechat.WEECHAT_RC_OK

    # Command: /alert debug on|off
    if cmd == "debug":
        if len(args_parts) > 1:
            debug = args_parts[1].lower() == "on"
            set_config("debug", "on" if debug else "off")
            ui_row("🐛 Debug", ui_state("on" if debug else "off"))
        return weechat.WEECHAT_RC_OK

    if cmd == "friend":
        friend_command(buffer, args.partition(" ")[2])
        return weechat.WEECHAT_RC_OK

    # Command: /alert ignore add|del|list
    if cmd == "ignore":
        if len(args_parts) < 3:
            ui_row("Ignored nicknames", ", ".join(sorted(ignore_nicks)) or "(none)")
            return weechat.WEECHAT_RC_OK

        action = args_parts[1].lower()
        nick_ignore = args_parts[2].lower()

        if action == "add":
            ignore_nicks.add(nick_ignore)
            set_config("filters.ignore_nicks", ",".join(ignore_nicks))
            weechat.prnt("", f"🔎 Ignored nickname added: {nick_ignore}")
        elif action == "del":
            if nick_ignore in ignore_nicks:
                ignore_nicks.remove(nick_ignore)
                set_config("filters.ignore_nicks", ",".join(ignore_nicks))
                weechat.prnt("", f"🔎 Ignored nickname removed: {nick_ignore}")
            else:
                ui_message(f"{nick_ignore} is not in the ignored list", "yellow")
        return weechat.WEECHAT_RC_OK

    # Command: /alert channel add|del|list
    if cmd == "channel":
        if args.split()[1:] == ["clear"]:
            monitored_channels.clear()
            set_config("filters.channels", "")
            weechat.prnt("", "🔎 All channel filters cleared")
            return weechat.WEECHAT_RC_OK
        if len(args_parts) < 3:
            ui_row("Monitored channels", ", ".join(sorted(monitored_channels)) or "(all)")
            return weechat.WEECHAT_RC_OK

        action = args_parts[1].lower()
        channel = args_parts[2].lower()
        if not channel.startswith("#"):
            channel = "#" + channel

        if action == "add":
            monitored_channels.add(channel)
            set_config("filters.channels", ",".join(monitored_channels))
            weechat.prnt("", f"🔎 Monitored channel added: {channel}")
        elif action == "del":
            if channel in monitored_channels:
                monitored_channels.remove(channel)
                set_config("filters.channels", ",".join(monitored_channels))
                weechat.prnt("", f"🔎 Monitored channel removed: {channel}")
            else:
                ui_message(f"{channel} is not in the monitored list", "yellow")
        elif action == "clear":
            monitored_channels.clear()
            set_config("filters.channels", "")
            weechat.prnt("", "🔎 All channel filters cleared")
        return weechat.WEECHAT_RC_OK

    # Command: /alert method <method>
    if cmd == "method":
        if len(args_parts) > 1:
            method = args_parts[1].lower()
            valid_methods = ["terminal", "notify-send", "zenity", "log"]
            if method in valid_methods:
                set_config("method.primary", method)
                weechat.prnt("", f"📡 Primary method: {method}")
            else:
                ui_message(f"Valid methods: {', '.join(valid_methods)}", "red")
        return weechat.WEECHAT_RC_OK

    # Command: /alert sound on|off
    if cmd == "sound":
        if len(args_parts) > 1:
            state = args_parts[1].lower()
            if state in ["on", "off"]:
                set_config("sound.enabled", state)
                ui_row("🔊 Sound", ui_state(state))
            else:
                ui_message("Use 'on' or 'off'", "red")
        return weechat.WEECHAT_RC_OK

    # Command: /alert soundfile <path|clear>
    if cmd == "soundfile":
        if len(args_parts) > 1:
            value = args.partition(" ")[2].strip()
            if value.lower() == "clear":
                value = ""
            set_config("sound.file", value)
            weechat.prnt(
                "",
                f"🔊 Sound file: {value if value else '(automatic)'}"
            )
        else:
            current = get_config("sound.file", "")
            weechat.prnt(
                "",
                f"🔊 Sound file: {current if current else '(automatic)'}"
            )
        return weechat.WEECHAT_RC_OK

    # Command: /alert on|off (all)
    if cmd == "on" or cmd == "off":
        state = "on" if cmd == "on" else "off"
        for opt in ["notify.mention", "notify.pv", "notify.notice", "notify.join", "notify.quit"]:
            set_config(opt, state)
        ui_row("🔔 Notifications", ui_state(state))
        return weechat.WEECHAT_RC_OK
    if cmd == "test":
        send_notification(
            ui_notification_title("test", "Surtr Alert test"),
            "Notification delivery test",
            "normal"
        )
        return weechat.WEECHAT_RC_OK

    if cmd != "help":
        ui_message("Unknown command. Use /alert help.", "red")
        return weechat.WEECHAT_RC_OK
    for line in command_help().splitlines():
        weechat.prnt("", line)

    return weechat.WEECHAT_RC_OK

# ------------------------------------------------------------
# INITIALIZATION
# ------------------------------------------------------------

def init_plugin():
    """Initialize the plugin."""
    global ignore_nicks, monitored_channels, debug

    # Register the plugin
    if not weechat.register(SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION,
                            SCRIPT_LICENSE, SCRIPT_DESC, "", ""):
        return weechat.WEECHAT_RC_ERROR

    initialize_configuration()

    # Load runtime settings.
    # Load configuration
    debug = get_config("debug", "off") == "on"

    # Load ignored nicknames
    ignore_str = get_config("filters.ignore_nicks", "NickServ,ChanServ,MemoServ")
    ignore_nicks = set([n.strip().lower() for n in ignore_str.split(",") if n.strip()])

    # Load monitored channels
    channels_str = get_config("filters.channels", "")
    monitored_channels = set([n.strip().lower() for n in channels_str.split(",") if n.strip()])

    # Register hooks
    weechat.hook_signal("*,irc_in_PRIVMSG", "on_privmsg", "")
    weechat.hook_signal("*,irc_in_NOTICE", "on_notice", "")
    for command in ("730", "731", "734", "QUIT", "NICK"):
        weechat.hook_signal(f"*,irc_in_{command}", "presence_signal_cb", "")
    weechat.hook_signal("*,irc_in2_005", "presence_signal_cb", "")
    for signal in ("irc_server_connected", "irc_server_disconnected",
                   "irc_server_connecting"):
        weechat.hook_signal(signal, "presence_connection_cb", "")
    weechat.hook_hsignal(
        f"irc_redirection_{SCRIPT_NAME}_{presence_session}_*",
        "presence_reply_cb", "",
    )
    weechat.hook_timer(1000, 0, 0, "presence_timer_cb", "")
    weechat.hook_timer(1000, 0, 0, "customization_timer_cb", "")
    weechat.hook_config(
        f"plugins.var.python.{SCRIPT_NAME}.*", "customization_config_cb", ""
    )

    # Register command
    weechat.hook_command(
        "alert",
        "Surtr Alert - IRC notifications",
        "[help|config|doctor|on|off|debug|method|sound|soundfile|friend|ignore|channel|test|dnd|privacy]",
        command_help(),
        "",
        "cmd_alert",
        ""
    )

    # Detect audio player
    sound_system = detect_sound_system()
    ui_message(ui_brand())
    ui_message(ui_separator())
    ui_message("✓ Successfully loaded", "green")
    ui_message(f"🔊 Audio player: {sound_system or 'None detected'}")
    ui_message("📖 Commands: /alert help")
    ui_message("🩺 Diagnostics: /alert doctor")
    ui_message(ui_separator())
    if sound_system:
        debug_log(f"Audio player detected: {sound_system}")
    else:
        debug_log("No audio player detected")

    return weechat.WEECHAT_RC_OK

# ------------------------------------------------------------
# ENTRY POINT
# ------------------------------------------------------------

if __name__ == "__main__":
    init_plugin()
