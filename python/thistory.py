# -*- coding: utf-8 -*-
#
# SPDX-FileCopyrightText: 2001-2002 Teemu Hjelt <temex@iki.fi>
# SPDX-FileCopyrightText: 2026 nils_2 <weechatter@arcor.de>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# thistory.py - topic history for WeeChat
#
# Based on the irssi script thistory.pl v1.05 by Teemu Hjelt (GPLv2 or later)
#
# Keeps information about the most recent topics of the channels you are on.
#
# The topic that is already set when you join a channel or load the script is
# stored as well (unless it is empty), and the history is kept in thistory.json
# in the WeeChat data directory.
#
# Usage:
#   /thistory [channel]                    show the last topics
#   /thistory -restore <number> [channel]  set a topic of the history again
#   /thistory -add <topic>                 store a template (not sent to channel)
#   /thistory -last [number]               show the latest changes of all channels
#   /thistory -search <text>               search the topics of all channels
#   /thistory -del <number> [channel]      delete a single topic or template
#   /thistory -clear [channel]             delete the history of a channel
#   /tinfo [channel]                       show the most recent topic
#
#   /topichistory and /topicinfo are aliases of these commands. A channel of
#   another server can be given as server.#channel.
#
# Options:
#   plugins.var.python.thistory.amount   number of topics stored per channel
#   plugins.var.python.thistory.format   format of a line; variables:
#       %topic %nick %address %channel %tag (server)
#       %mday %mon %year %hour %min %sec
#   plugins.var.python.thistory.color_diff
#       color of the words that differ from the previous topic (empty = off)
#   plugins.var.python.thistory.color_buffer_number
#       color of the buffer number, for example "(#3)" (empty = no color)

import calendar
import difflib
import json
import os
import re
import time

import weechat

SCRIPT_NAME = "thistory"
SCRIPT_AUTHOR = "nils_2 <weechatter@arcor.de>"
SCRIPT_VERSION = "1.1"
SCRIPT_LICENSE = "GPL-3.0-or-later"
SCRIPT_DESC = "Keeps information about the most recent topics of the channels you are on"

DEFAULTS = {
    "amount": ("10", "number of topics stored per channel (at least 1)"),
    "format": (
        '"%topic" %nick (%address) [%mday.%mon.%year %hour:%min:%sec]',
        "format of a line; variables: %topic, %nick, %address, %channel, "
        "%tag (server), %mday, %mon, %year, %hour, %min, %sec",
    ),
    "color_diff": (
        "yellow",
        "color of the words that differ from the previous topic (empty = off)",
    ),
    "color_buffer_number": (
        "lightgreen",
        "color of the buffer number, for example \"(#3)\" (empty = no color)",
    ),
}

REQUEST_INTERVAL = 3  # seconds between two requests for missing authors
LAST_CHANGES = 5      # default number of changes for /thistory -last
SAVE_INTERVAL = 60  # seconds between two writes, if something has changed
PLAYBACK_AGE = 60   # messages older than this (seconds) are bouncer playback
CLOCK_TOLERANCE = 300  # allowed clock difference of bouncer and server (seconds)
MIN_SIMILARITY = 0.5  # do not highlight differences of unrelated topics

IRC_CODES = re.compile(r"\x03(?:[0-9]{1,2}(?:,[0-9]{1,2})?)?"
                       r"|\x04(?:[0-9a-fA-F]{6}(?:,[0-9a-fA-F]{6})?)?"
                       r"|[\x02\x0f\x11\x16\x1d\x1e\x1f]")

# {server: {channel: [newest, ..., oldest]}}, names in lower case; an entry is
# {"channel", "topic", "nick", "address", "time"}, where "time" is None as long
# as the author and date of the topic are unknown; templates are at the end of
# the list, they have "template": True and do not count for the option "amount"
topics = {}
changed = False
requests = []  # [(server, channel)]: ask the server for author and date


def history_file():
    # weechat_data_dir exists since WeeChat 3.2
    directory = (weechat.info_get("weechat_data_dir", "")
                 or weechat.info_get("weechat_dir", ""))
    return os.path.join(directory, SCRIPT_NAME + ".json")


def print_error(text):
    weechat.prnt("", "%s%s: %s" % (weechat.prefix("error"), SCRIPT_NAME, text))


def is_template(entry):
    return entry.get("template", False)


def trim(entries):
    """Delete the oldest topics above the limit, but no templates."""
    history = [entry for entry in entries if not is_template(entry)]
    del entries[max_topics():len(history)]


def check_entry(entry):
    """Raise ValueError if an entry of the history file is not valid."""
    if not isinstance(entry, dict):
        raise ValueError("entry is not an object")
    for field in ("channel", "topic", "nick", "address"):
        if not isinstance(entry.get(field), str):
            raise ValueError("field \"%s\" is missing or not a string" % field)
    if not isinstance(entry.get("template", False), bool):
        raise ValueError("field \"template\" is not true or false")
    timestamp = entry.get("time")
    if timestamp is not None:
        if isinstance(timestamp, bool) or not isinstance(timestamp, int):
            raise ValueError("field \"time\" is not an integer")
        try:
            time.localtime(timestamp)
        except (OverflowError, OSError) as error:
            raise ValueError("field \"time\" is out of range") from error


def normalize_history(loaded):
    """Check the content of the history file, return it with lower case keys."""
    if not isinstance(loaded, dict):
        raise ValueError("no object with servers found")
    result = {}
    for server, channels in loaded.items():
        if not isinstance(channels, dict):
            raise ValueError("server %s: no object with channels found" % server)
        for channel, entries in channels.items():
            if not isinstance(entries, list):
                raise ValueError("%s/%s: no list of topics found" % (server, channel))
            for entry in entries:
                try:
                    check_entry(entry)
                except ValueError as error:
                    raise ValueError("%s/%s: %s" % (server, channel, error)) from error
            if not entries:
                continue
            known = result.setdefault(server.lower(), {}).setdefault(channel.lower(), [])
            merge = bool(known)
            known.extend(entry for entry in entries if entry not in known)
            if merge:
                # keys which only differ in upper/lower case: newest topic first
                known.sort(key=lambda entry: float("inf") if entry["time"] is None
                           else entry["time"], reverse=True)
            known.sort(key=is_template)  # stable, templates to the end
    return result


def load_history():
    global topics, changed
    path = history_file()
    if not os.path.exists(path):
        return
    try:
        with open(path, encoding="utf-8") as history:
            loaded = json.load(history)
        topics = normalize_history(loaded)
        for channels in topics.values():
            for entries in channels.values():
                trim(entries)
        changed = topics != loaded
    except (OSError, ValueError) as error:
        print_error("cannot read %s: %s" % (path, error))
        try:
            os.replace(path, path + ".broken")
            print_error("file kept as %s.broken" % path)
        except OSError:
            pass


def save_history():
    global changed
    if not changed:
        return
    path = history_file()
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as history:
            json.dump(topics, history, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)
        changed = False
    except (OSError, ValueError) as error:
        print_error("cannot write %s: %s" % (path, error))


def timer_save(data, remaining_calls):
    save_history()
    return weechat.WEECHAT_RC_OK


def shutdown():
    save_history()
    return weechat.WEECHAT_RC_OK


def get_entries(server, channel):
    """Topics and templates of a channel, in the order of their numbers."""
    # Older entries above the limit are only hidden here, so that a typo in the
    # option "amount" does not delete them. They are deleted with the next topic
    # of the channel or when the script is loaded.
    entries = list(topics.get(server.lower(), {}).get(channel.lower(), []))
    trim(entries)
    return entries


def get_history(server, channel):
    """Topics of a channel without templates."""
    return [entry for entry in get_entries(server, channel) if not is_template(entry)]


def add_entry(server, channel, topic, nick="", address="", timestamp=None):
    global changed
    entries = topics.setdefault(server.lower(), {}).setdefault(channel.lower(), [])
    entries.insert(0, {"channel": channel, "topic": topic, "nick": nick,
                       "address": address, "time": timestamp})
    trim(entries)
    changed = True


def add_timed_entry(server, channel, topic, nick, address, timestamp):
    """Add a topic change with server time, which may be sent again by a bouncer."""
    global changed
    entries = topics.setdefault(server.lower(), {}).setdefault(channel.lower(), [])
    playback = time.time() - timestamp > PLAYBACK_AGE
    history = [entry for entry in entries if not is_template(entry)]

    # the same message again
    for entry in history:
        if (entry["topic"] == topic and entry["time"] is not None and abs(entry["time"] - timestamp) <= 2
                and (playback or entry["nick"] == nick)):
            return
    # The missing author of a topic we already have. This is only possible if no
    # other topic was set in between, otherwise the old topic was set again.
    for entry in history:
        if entry["time"] is None:
            if entry["topic"] == topic:
                entry.update(nick=nick, address=address, time=timestamp)
                changed = True
                return
        elif entry["time"] <= timestamp:
            break
        if not playback:
            break  # a new message can only belong to the most recent topic
    if not playback:
        add_entry(server, channel, topic, nick, address, timestamp)
        return

    position = len(history)
    for index, entry in enumerate(history):
        if entry["time"] is not None and entry["time"] <= timestamp:
            position = index
            break
    # The clocks of bouncer and server may differ (message 333 has the time of
    # the server). The same topic twice in a row is no change, so be tolerant.
    for entry in history[max(position - 1, 0):position + 1]:
        if (entry["topic"] == topic and entry["time"] is not None
                and abs(entry["time"] - timestamp) <= CLOCK_TOLERANCE):
            return
    entries.insert(position, {"channel": channel, "topic": topic, "nick": nick,
                              "address": address, "time": timestamp})
    trim(entries)
    changed = True


def decode_colors(topic):
    """Convert IRC colors to WeeChat colors."""
    return weechat.hook_modifier_exec("irc_color_decode", "1", topic) if topic else ""


def strip_colors(topic):
    return IRC_CODES.sub("", topic)


def highlight_changes(topic, previous):
    """Return the decoded topic, words not in the previous topic are colored."""
    color = weechat.config_get_plugin("color_diff")
    if not color:
        return decode_colors(topic)

    # words with their trailing spaces, compared without colors and spaces
    words = re.findall(r"[^ ]+ *| +", topic)
    new = [strip_colors(word).strip(" ") for word in words]
    old = [strip_colors(word).strip(" ") for word in re.findall(r"[^ ]+ *| +", previous)]
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    if matcher.ratio() < MIN_SIMILARITY:
        return decode_colors(topic)

    result = ""
    codes = ""  # all IRC codes up to the current position
    for operation, _, _, start, end in matcher.get_opcodes():
        part = "".join(words[start:end])
        if not part:
            continue
        result += weechat.color("reset")
        if operation == "equal":
            result += decode_colors(codes + part)
        else:
            result += weechat.color(color) + strip_colors(part)
        codes += "".join(IRC_CODES.findall(part))
    return result


def format_entry(server, entry, previous=None):
    if is_template(entry):
        return "\"%s%s\" [template]" % (decode_colors(entry["topic"]), weechat.color("reset"))
    if not entry["topic"]:
        topic = "(no topic)"
    elif previous and previous["topic"]:
        topic = highlight_changes(entry["topic"], previous["topic"]) + weechat.color("reset")
    else:
        topic = decode_colors(entry["topic"]) + weechat.color("reset")

    values = {
        "nick": entry["nick"] or "?",
        "address": entry["address"] or "?",
        "channel": entry["channel"],
        "tag": server,
        "topic": topic,
    }
    date = None if entry["time"] is None else time.localtime(entry["time"])
    for name, code in (("sec", "%S"), ("min", "%M"), ("hour", "%H"),
                       ("mday", "%d"), ("mon", "%m"), ("year", "%Y")):
        values[name] = time.strftime(code, date) if date else "?"
    return re.sub(r"%(\w+)",
                  lambda match: values.get(match.group(1), match.group(0)),
                  weechat.config_get_plugin("format"))


def max_topics():
    try:
        amount = int(weechat.config_get_plugin("amount"))
    except ValueError:
        amount = 0
    return amount if amount > 0 else int(DEFAULTS["amount"][0])


def bold(text):
    return weechat.color("bold") + text + weechat.color("-bold")


def infolist_rows(name, arguments, fields):
    """Return the string fields of all items of an infolist."""
    rows = []
    infolist = weechat.infolist_get(name, "", arguments)
    if infolist:
        while weechat.infolist_next(infolist):
            rows.append([weechat.infolist_string(infolist, field) for field in fields])
        weechat.infolist_free(infolist)
    return rows


def find_server(name):
    """Return the exact name of a server in WeeChat, or None."""
    for (server,) in infolist_rows("irc_server", "", ["name"]):
        if server.lower() == name.lower():
            return server
    return None


def find_target(buffer, args, usage):
    """Return (server, channel), or None after printing an error."""
    server = weechat.buffer_get_string(buffer, "localvar_server")
    channel = args.strip()

    # "server.#channel" like the buffer names of WeeChat; the server name may
    # contain dots, and "#a.#b" is a channel
    match = re.match(r"(.+?)\.([#&+!].*)$", channel)
    if match and not weechat.info_get("irc_is_channel", "%s,%s" % (server, channel)):
        name, rest = match.groups()
        other = find_server(name)
        if other is None and name.lower() in topics:
            other = name  # server was deleted, but there is still a history
        if other is None:
            weechat.prnt(buffer, "%s%s: server %s not found"
                         % (weechat.prefix("error"), SCRIPT_NAME, name))
            return None
        return other, rest

    if not server:
        weechat.prnt(buffer, "%s%s: use this command in an IRC buffer "
                     "or give the channel as server.#channel"
                     % (weechat.prefix("error"), SCRIPT_NAME))
        return None
    if not channel and weechat.buffer_get_string(buffer, "localvar_type") == "channel":
        channel = weechat.buffer_get_string(buffer, "localvar_channel")
    if not channel:
        weechat.prnt(buffer, "Usage: %s <channel>" % usage)
        return None
    return server, channel


def cmd_topicinfo(data, buffer, args):
    target = find_target(buffer, args, "/tinfo")
    if target:
        server, channel = target
        entries = get_history(server, channel)
        if entries:
            weechat.prnt(buffer, "%s: %s" % (bold(channel), format_entry(server, entries[0])))
        else:
            weechat.prnt(buffer, "No topic information for %s" % bold(channel))
    return weechat.WEECHAT_RC_OK


def buffer_number(server, channel, current=""):
    """Return " (#<number>)", or "" without open buffer or for the current one."""
    pointer = weechat.buffer_search("irc", "(?i)%s.%s" % (server, channel))
    if not pointer or pointer == current:
        return ""
    number = "(#%d)" % weechat.buffer_get_integer(pointer, "number")
    color = weechat.config_get_plugin("color_buffer_number")
    if color:
        number = weechat.color(color) + number + weechat.color("reset")
    return " " + number


def show_history(buffer, args):
    target = find_target(buffer, args, "/thistory")
    if not target:
        return
    server, channel = target
    entries = get_entries(server, channel)
    if not entries:
        weechat.prnt(buffer, "No topic history for %s" % bold(channel))
        return
    weechat.prnt(buffer, "Topic history for %s%s:"
                 % (bold(channel), buffer_number(server, channel, buffer)))
    width = len(str(len(entries)))
    for number, entry in enumerate(entries, 1):
        # the previous topic is the next one in the list
        previous = entries[number] if number < len(entries) else None
        if previous and is_template(previous):
            previous = None
        weechat.prnt(buffer, "%*d. %s"
                     % (width, number, format_entry(server, entry, previous)))


def find_entry(buffer, args, usage):
    """Return (server, channel, number, entry) for "<number> [channel]", or None."""
    number, _, channel = args.partition(" ")
    if not re.match(r"[0-9]+$", number):
        weechat.prnt(buffer, "Usage: %s <number> [channel]" % usage)
        return None
    target = find_target(buffer, channel, usage + " <number>")
    if not target:
        return None
    server, channel = target
    entries = get_entries(server, channel)
    if not 1 <= int(number) <= len(entries):
        weechat.prnt(buffer, "%sNo topic number %s for %s"
                     % (weechat.prefix("error"), number, bold(channel)))
        return None
    return server, channel, number, entries[int(number) - 1]


def restore_topic(buffer, args):
    found = find_entry(buffer, args, "/thistory -restore")
    if not found:
        return
    server, channel, number, entry = found
    # /quote needs the exact name of the server, upper/lower case matters
    server_name = find_server(server)
    if server_name is None:
        weechat.prnt(buffer, "%s%s: server %s not found"
                     % (weechat.prefix("error"), SCRIPT_NAME, server))
        return
    # The history file may have been edited: a line break would start another
    # IRC command, a space in the channel would shift the parameters.
    if re.search(r"[\s,\x00\x07]", channel):
        weechat.prnt(buffer, "%s%s: invalid channel name"
                     % (weechat.prefix("error"), SCRIPT_NAME))
        return
    topic = re.sub(r"[\r\n\x00]+", " ", entry["topic"])
    if not topic:
        weechat.prnt(buffer, "%sTopic number %s for %s is empty"
                     % (weechat.prefix("error"), number, bold(channel)))
        return
    # raw topic, so that colors are kept
    weechat.command(buffer, "/quote -server %s TOPIC %s :%s"
                    % (server_name, channel, topic))


def add_template(buffer, topic):
    global changed
    if not topic:
        weechat.prnt(buffer, "Usage: /thistory -add <topic>")
        return
    if weechat.buffer_get_string(buffer, "localvar_type") != "channel":
        weechat.prnt(buffer, "%s%s: -add must be used in a channel buffer"
                     % (weechat.prefix("error"), SCRIPT_NAME))
        return
    server = weechat.buffer_get_string(buffer, "localvar_server")
    channel = weechat.buffer_get_string(buffer, "localvar_channel")
    entries = topics.setdefault(server.lower(), {}).setdefault(channel.lower(), [])
    if any(is_template(entry) and entry["topic"] == topic for entry in entries):
        weechat.prnt(buffer, "This template already exists for %s" % bold(channel))
        return
    entries.append({"channel": channel, "topic": topic, "nick": "", "address": "",
                    "time": None, "template": True})
    changed = True
    weechat.prnt(buffer, "Template added for %s, number %d"
                 % (bold(channel), len(get_entries(server, channel))))


def set_entries(server, channel, entries):
    """Replace all entries of a channel, remove empty channels and servers."""
    global changed
    if entries:
        topics[server.lower()][channel.lower()] = entries
    else:
        del topics[server.lower()][channel.lower()]
        if not topics[server.lower()]:
            del topics[server.lower()]
    changed = True


def delete_topic(buffer, args):
    found = find_entry(buffer, args, "/thistory -del")
    if not found:
        return
    server, channel, number, deleted = found
    entries = topics[server.lower()][channel.lower()]
    set_entries(server, channel, [entry for entry in entries if entry is not deleted])
    weechat.prnt(buffer, "Number %s for %s deleted: %s"
                 % (number, bold(channel), format_entry(server, deleted)))


def show_last(buffer, args):
    """Show the most recent topic changes of all servers and channels."""
    number = args or str(LAST_CHANGES)
    if not re.match(r"[0-9]+$", number) or int(number) < 1:
        weechat.prnt(buffer, "Usage: /thistory -last [number]")
        return
    changes = []
    for server, channels in topics.items():
        for channel in channels:
            history = get_history(server, channel)
            for entry, previous in zip(history, history[1:] + [None]):
                if entry["time"] is not None:
                    changes.append((server, entry, previous))
    if not changes:
        weechat.prnt(buffer, "No topic changes with a known date")
        return
    changes.sort(key=lambda change: change[1]["time"], reverse=True)
    weechat.prnt(buffer, "Latest topic changes:")
    for server, entry, previous in changes[:int(number)]:
        name = "%s.%s" % (find_server(server) or server, entry["channel"])
        weechat.prnt(buffer, "%s%s: %s" % (bold(name), buffer_number(server, entry["channel"]),
                                           format_entry(server, entry, previous)))


def search_topics(buffer, text):
    if not text:
        weechat.prnt(buffer, "Usage: /thistory -search <text>")
        return
    found = False
    for server, channels in sorted(topics.items()):
        for channel in sorted(channels):
            entries = get_entries(server, channel)
            matches = [(number, entry) for number, entry in enumerate(entries, 1)
                       if text.lower() in strip_colors(entry["topic"]).lower()]
            if matches:
                found = True
                name = "%s.%s" % (find_server(server) or server, entries[0]["channel"])
                weechat.prnt(buffer, "%s%s:" % (
                    bold(name), buffer_number(server, channel)))
            for number, entry in matches:
                weechat.prnt(buffer, "%*d. %s" % (len(str(len(entries))), number,
                                                  format_entry(server, entry)))
    if not found:
        weechat.prnt(buffer, "No topic found with \"%s\"" % text)


def clear_history(buffer, args):
    target = find_target(buffer, args, "/thistory -clear")
    if not target:
        return
    server, channel = target
    if not get_history(server, channel):
        weechat.prnt(buffer, "No topic history for %s" % bold(channel))
        return
    entries = topics[server.lower()][channel.lower()]
    templates = [entry for entry in entries if is_template(entry)]
    set_entries(server, channel, templates)
    weechat.prnt(buffer, "Topic history for %s deleted (%d)%s"
                 % (bold(channel), len(entries) - len(templates),
                    ", templates kept (%d)" % len(templates) if templates else ""))


def add_completion(completion, word, where):
    # completion_list_add exists since WeeChat 2.9
    add = getattr(weechat, "completion_list_add", None) or weechat.hook_completion_list_add
    add(completion, word, 0, where)


def complete_channels(data, item, buffer, completion):
    """Channels with a history, on other servers as server.#channel."""
    current = weechat.buffer_get_string(buffer, "localvar_server").lower()
    get_string = (getattr(weechat, "completion_get_string", None)
                  or weechat.hook_completion_get_string)
    typed = get_string(completion, "base_word")
    for server, channels in topics.items():
        prefix = (find_server(server) or server) + "."
        for entries in channels.values():
            word = prefix + entries[0]["channel"]
            matches = word.lower().startswith(typed.lower())
            # current server: short name, unless the server name is being typed
            if server == current and not (typed and matches):
                word = entries[0]["channel"]
                matches = word.lower().startswith(typed.lower())
            # WeeChat compares case sensitive, but "lib" should find "Libera"
            if matches:
                word = typed + word[len(typed):]
            add_completion(completion, word, weechat.WEECHAT_LIST_POS_SORT)
    return weechat.WEECHAT_RC_OK


def complete_numbers(data, item, buffer, completion):
    """Numbers of the stored topics of the current channel."""
    entries = get_entries(weechat.buffer_get_string(buffer, "localvar_server"),
                          weechat.buffer_get_string(buffer, "localvar_channel"))
    for number in range(1, len(entries) + 1):
        add_completion(completion, str(number), weechat.WEECHAT_LIST_POS_END)
    return weechat.WEECHAT_RC_OK


def cmd_topichistory(data, buffer, args):
    # only strip spaces: strip() would remove IRC formatting codes, too
    option, _, rest = args.strip(" ").partition(" ")
    actions = {"-restore": restore_topic, "-add": add_template,
               "-last": show_last, "-search": search_topics, "-del": delete_topic,
               "-clear": clear_history}
    if option in actions:
        actions[option](buffer, rest.strip(" "))
    elif option.startswith("-"):
        weechat.prnt(buffer, "%s%s: unknown option %s, see /help thistory"
                     % (weechat.prefix("error"), SCRIPT_NAME, option))
    else:
        show_history(buffer, args)
    return weechat.WEECHAT_RC_OK


def add_current_topics():
    """Store the current topic of open channels which have no history yet."""
    for (server,) in infolist_rows("irc_server", "", ["name"]):
        for channel, topic in infolist_rows("irc_channel", server, ["name", "topic"]):
            if not topic or not weechat.info_get("irc_is_channel",
                                                 "%s,%s" % (server, channel)):
                continue
            if not get_history(server, channel):
                add_entry(server, channel, topic)
            # WeeChat does not know author and date, only the server does
            if get_history(server, channel)[0]["time"] is None:
                requests.append((server, channel))
    if requests:
        weechat.hook_timer(REQUEST_INTERVAL * 1000, 0, len(requests), "timer_request", "")


def timer_request(data, remaining_calls):
    """Request one topic, the answer is redirected and not displayed."""
    server, channel = requests.pop(0)
    history = get_history(server, channel)
    # nothing to do if not connected, or if the author is known in the meantime
    if (not weechat.info_get("irc_nick", server) or not history
            or history[0]["time"] is not None):
        return weechat.WEECHAT_RC_OK
    weechat.hook_hsignal_send("irc_redirect_command", {
        "server": server, "pattern": "topic", "signal": SCRIPT_NAME})
    weechat.hook_signal_send("irc_input_send", weechat.WEECHAT_HOOK_SIGNAL_STRING,
                             "%s;;;;/quote TOPIC %s" % (server, channel))
    return weechat.WEECHAT_RC_OK


def event_requested_topic(data, signal, hashtable):
    """Answer to timer_request: messages 332 and 333."""
    for message in hashtable.get("output", "").split("\n"):
        command = weechat.info_get_hashtable("irc_message_parse",
                                             {"message": message}).get("command")
        signal_name = "%s,irc_in2_%s" % (hashtable["server"], command)
        if command == "332":
            event_current_topic("", signal_name, message)
        elif command == "333":
            event_topic_author("", signal_name, message)
    return weechat.WEECHAT_RC_OK


def parse_message(signal, message):
    """Return (server, parsed message); signal is "<server>,irc_in2_<command>"."""
    return (signal.rsplit(",", 1)[0],
            weechat.info_get_hashtable("irc_message_parse", {"message": message}))


def strip_colon(text):
    return text[1:] if text.startswith(":") else text


def server_time(msg):
    """Return the time sent by the server (IRCv3 server-time), or None."""
    match = re.search(r"(?:^|;)time=([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})",
                      msg.get("tags", ""))
    if not match:
        return None
    try:
        return calendar.timegm(time.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def event_topic(data, signal, message):
    """Topic changed: "TOPIC #channel :topic"."""
    server, msg = parse_message(signal, message)
    channel, _, topic = msg.get("arguments", "").partition(" ")
    if channel:
        topic = strip_colon(topic)
        nick = msg.get("nick", "")
        # "nick!user@host" -> "user@host"; servers and services may have no address
        address = msg.get("host", "").partition("!")[2]
        timestamp = server_time(msg)
        if timestamp is None:
            add_entry(server, channel, topic, nick, address, int(time.time()))
        else:
            add_timed_entry(server, channel, topic, nick, address, timestamp)
    return weechat.WEECHAT_RC_OK


def event_current_topic(data, signal, message):
    """Topic on join or /topic: "332 mynick #channel :topic"."""
    server, msg = parse_message(signal, message)
    args = msg.get("arguments", "").split(" ", 2)
    if len(args) == 3:
        channel, topic = args[1], strip_colon(args[2])
        entries = get_history(server, channel)
        # skip empty topics and known ones, e.g. after a reconnect
        if topic and (not entries or entries[0]["topic"] != topic):
            add_entry(server, channel, topic)
    return weechat.WEECHAT_RC_OK


def event_topic_author(data, signal, message):
    """Follows 332: "333 mynick #channel nick[!user@host] timestamp"."""
    global changed
    server, msg = parse_message(signal, message)
    args = msg.get("arguments", "").split()
    if len(args) >= 4:
        entries = get_history(server, args[1])
        timestamp = strip_colon(args[3])
        if entries and entries[0]["time"] is None and re.match(r"[0-9]{1,11}$", timestamp):
            nick, _, address = args[2].partition("!")
            entries[0].update(nick=nick, address=address, time=int(timestamp))
            changed = True
    return weechat.WEECHAT_RC_OK


if __name__ == "__main__" and weechat.register(
        SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION, SCRIPT_LICENSE,
        SCRIPT_DESC, "shutdown", ""):

    for option, (value, description) in DEFAULTS.items():
        if not weechat.config_is_set_plugin(option):
            weechat.config_set_plugin(option, value)
        weechat.config_set_desc_plugin(
            option, "%s (default: %s)" % (description, value))

    weechat.hook_completion("thistory_channels", "channels with a topic history",
                            "complete_channels", "")
    weechat.hook_completion("thistory_numbers", "topic numbers of the current channel",
                            "complete_numbers", "")
    for command in ("thistory", "topichistory"):
        weechat.hook_command(
            command, "show and manage the most recent topics of a channel",
            "[<channel>] || -restore <number> [<channel>] || -add <topic>"
            " || -last [<number>] || -search <text> || -del <number> [<channel>] || -clear [<channel>]",
            " channel: channel name (default: current channel), "
            "or server.#channel for another server\n"
            "-restore: set the topic with this number again\n"
            "    -add: store a topic as template for the current channel, "
            "without setting it\n"
            "   -last: show the latest topic changes of all channels (default: 5)\n"
            " -search: search the stored topics of all channels, "
            "(#3) is the number of the buffer\n"
            "    -del: delete a single topic or template\n"
            "  -clear: delete the stored topics of a channel, templates are kept\n"
            "\n"
            "The number of a topic is shown by \"/thistory\" and "
            "\"/thistory -search\", number 1 is the most recent topic. "
            "Templates are at the end of the list and are not removed by the option "
            "\"amount\".\n"
            "\n"
            "Topic changes are stored automatically. If the current topic or its author "
            "is missing, use the command \"/topic\" (without arguments) in the channel: "
            "the server sends the topic again and it is stored.\n"
            "\n"
            "Examples:\n"
            "  show the topics of the current channel:\n"
            "    /%(cmd)s\n"
            "  show the topics of channel #weechat on server libera:\n"
            "    /%(cmd)s libera.#weechat\n"
            "  set topic number 2 again in the current channel:\n"
            "    /%(cmd)s -restore 2\n"
            "  set topic number 3 again in channel #weechat:\n"
            "    /%(cmd)s -restore 3 #weechat\n"
            "  store a template and set it later (number as shown by /%(cmd)s):\n"
            "    /%(cmd)s -add Welcome | next meeting: friday\n"
            "    /%(cmd)s -restore 4\n"
            "  show the latest 10 topic changes of all channels:\n"
            "    /%(cmd)s -last 10\n"
            "  search \"release party\" in all stored topics:\n"
            "    /%(cmd)s -search release party\n"
            "  delete topic number 3 of the current channel:\n"
            "    /%(cmd)s -del 3\n"
            "  delete the history of channel #weechat on server libera:\n"
            "    /%(cmd)s -clear libera.#weechat\n"
            "  store 20 topics per channel:\n"
            "    /set plugins.var.python.thistory.amount 20" % {"cmd": command},
            "%(thistory_channels)"
            " || -restore %(thistory_numbers) %(thistory_channels)"
            " || -add %(irc_channel_topic)"
            " || -last %-"
            " || -search %-"
            " || -del %(thistory_numbers) %(thistory_channels)"
            " || -clear %(thistory_channels)",
            "cmd_topichistory", "")
    for command in ("tinfo", "topicinfo"):
        weechat.hook_command(
            command, "show the latest topic change of a channel", "[<channel>]",
            "channel: channel name (default: current channel), "
            "or server.#channel for another server\n"
            "\n"
            "Examples:\n"
            "  show the latest topic change of the current channel:\n"
            "    /%(cmd)s\n"
            "  show the latest topic change of channel #weechat on server libera:\n"
            "    /%(cmd)s libera.#weechat" % {"cmd": command},
            "%(thistory_channels)", "cmd_topicinfo", "")

    load_history()
    weechat.hook_hsignal("irc_redirection_%s_topic" % SCRIPT_NAME,
                         "event_requested_topic", "")
    add_current_topics()

    weechat.hook_signal("*,irc_in2_TOPIC", "event_topic", "")
    weechat.hook_signal("*,irc_in2_332", "event_current_topic", "")
    weechat.hook_signal("*,irc_in2_333", "event_topic_author", "")
    weechat.hook_timer(SAVE_INTERVAL * 1000, 0, 0, "timer_save", "")
