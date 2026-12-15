# SPDX-FileCopyrightText: 2026 nils_2 <weechatter@arcor.de>
# SPDX-License-Identifier: GPL-3.0-or-later

# weemory.py - memory game for WeeChat: repeat the sequence of colors
#
# Four colored fields light up in a sequence that gets one step longer every
# round. Repeat it with the arrow keys or the mouse.
#
#   * solo: endless - nobody ever beats weemory, but your highscore is saved
#   * race (IRC): both players get the same sequence, who gets further wins
#   * build (IRC): players take turns: repeat the sequence and add one color
#   * IRC games use private CTCP messages "WEEMORY" (not displayed); if the
#     invited nick does not answer, a short message explains how to install it
#   * playback, timeouts and the optional sound (external program via
#     hook_process) never block WeeChat

from __future__ import print_function

import fnmatch
import random
import re
import time

try:
    import weechat
    IMPORT_OK = True
except ImportError:
    print("This script must be run under WeeChat: https://weechat.org/")
    IMPORT_OK = False

SCRIPT_NAME = "weemory"
SCRIPT_AUTHOR = "nils_2 <weechatter@arcor.de>"
SCRIPT_VERSION = "0.3"
SCRIPT_LICENSE = "GPL3"
SCRIPT_DESC = "Memory game: repeat the sequence of colors (solo or against IRC users)"

PROTOCOL = "WEEMORY"
PROTOCOL_VERSION = "1"
CAPABILITIES = ["race", "build", "chat"]
ID_RE = re.compile(r"^[A-Za-z0-9]{1,16}$")
MODES = ("race", "build")
MAX_CHAT = 300

# fields: 1 = top left, 2 = top right, 3 = bottom left, 4 = bottom right
FIELD_NAMES = {1: "green", 2: "red", 3: "yellow", 4: "blue"}
FIELD_KEYS = {1: "↑", 2: "→", 3: "←", 4: "↓"}    # arrows
# classic tones (E4, A4, C#4, E3) and a dissonant tone for errors; the option
# "pitch" raises them (default one octave: laptop speakers can't play ~165 Hz)
TONES = {1: 329.63, 2: 440.0, 3: 277.18, 4: 164.81}
ERROR_TONE = 116.54

SETTINGS = {
    "color_green": ("green", "color of the green field (off)"),
    "color_green_lit": ("lightgreen", "color of the green field (lit)"),
    "color_red": ("red", "color of the red field (off)"),
    "color_red_lit": ("lightred", "color of the red field (lit)"),
    "color_yellow": ("brown", "color of the yellow field (off)"),
    "color_yellow_lit": ("yellow", "color of the yellow field (lit)"),
    "color_blue": ("blue", "color of the blue field (off)"),
    "color_blue_lit": ("lightblue", "color of the blue field (lit)"),
    "color_header": ("lightcyan", "color of the header"),
    "color_status": ("yellow", "color of the status line"),
    "color_hint": ("darkgray", "color of the key hints in the buffer"),
    "color_chat_time": ("darkgray", "color of the time of chat lines"),
    "color_chat_text": ("default", "color of the text of chat lines"),
    "char_off": ("░", "character for a field that is off"),
    "char_lit": ("█", "character for a lit field"),
    "size": ("2", "display size: 1, 2, 3, 4 or auto (biggest size that fits the "
             "window; with relay clients like weechat-android use a fixed size)"),
    "speed": ("100", "speed of the playback in percent (higher = faster)"),
    "input_timeout": ("5", "seconds for each press before you lose (0 = no limit)"),
    "sound": ("off", "play tones with the external program of option sound_command"),
    "pitch": ("200", "pitch of the tones in percent: 100 = original tones (blue: "
              "165 Hz, too low for most laptop speakers), 200 = one octave higher"),
    "sound_command": ("play -q -n synth ${duration} sine ${freq}",
                      "command for a tone (evaluated, variables: ${freq} in Hz, "
                      "${duration} in seconds); default needs sox"),
    "highscore": ("0", "your best solo result (rounds)"),
    "chat_lines": ("5", "number of chat lines shown below the fields (0 = none)"),
    "invite_timeout": ("300", "seconds after which an unanswered invitation "
                       "is cancelled"),
    "hint_delay": ("20", "seconds to wait for an answer of the invited nick "
                   "before sending the install hint (0 = never send it)"),
    "hint_message": ("${me} invites you to play weemory (a memory game) in WeeChat. "
                     "To play, install the script: /script install weemory.py "
                     "-- then: /weemory accept ${me}",
                     "message sent once to an invited nick who does not have the "
                     "script (evaluated, variables: ${me}, ${nick}, ${server})"),
    "allow_invites": ("*", "who may invite you: \"*\" = everybody, empty = nobody "
                      "(invitations are ignored without an answer), or a comma separated "
                      "list of nicks, wildcard * allowed"),
    "invite_limit": ("5", "max invitations per minute from all nicks together; more are "
                     "ignored (protection against invitation floods)"),
    "auto_accept": ("", "accept invitations automatically: empty = never, \"*\" = "
                    "from everybody, or a comma separated list of nicks, wildcard * "
                    "allowed; careful: with \"*\" everybody can start a game "
                    "with you at any time, better use a list of nicks"),
    "auto_accept_switch": ("on", "switch to the game buffer when an invitation was "
                           "accepted automatically"),
}

KEYS_NEW = {"up": "/weemory press 1", "right": "/weemory press 2",
            "left": "/weemory press 3", "down": "/weemory press 4",
            "meta-r": "/weemory rematch"}
KEYS_OLD = {"meta2-A": "/weemory press 1", "meta2-C": "/weemory press 2",
            "meta2-D": "/weemory press 3", "meta2-B": "/weemory press 4",
            "meta-r": "/weemory rematch"}
MOUSE_KEY = "@chat(python.weemory.*):button1"
MOUSE_CMD = "hsignal:weemory_mouse"

TITLE_KEYS = ("up=green, right=red, left=yellow, down=blue, click=press field, "
              "alt+r=rematch, a/d+enter=accept/decline, +/-+enter=size, "
              "q+enter=close, /weemory say text=chat, /help weemory=help")

GAME_OVER = [
    "weemory wins. As always.",
    "Nobody beats weemory. Nobody.",
    "Your brain: 0, weemory: 1.",
    "weemory never forgets. You do.",
    "Game over - weemory is still undefeated.",
]

MARGIN = 2
MAX_DISPLAY = 4

games = {}          # buffer name -> Game
hinted = set()      # (server, nick) that already got the install hint


# --- protection against floods of unsolicited messages ----------------------
MAX_PENDING_INVITES = 5     # unanswered invitations at the same time
MAX_INVITES_PER_NICK = 3    # invitations per nick and minute
CHAT_LIMIT = (5, 10)        # chat: at most 5 messages in 10 seconds per opponent
invite_log = []             # (time, server, nick) of accepted invitations


def clean_token(value, maxlen=16):
    """Version, protocol or capability from the network: only safe characters."""
    return re.sub(r"[^A-Za-z0-9._-]", "", value or "")[:maxlen]


def nick_matches(nick, option):
    """True if nick matches the comma separated masks of an option ("*" = all)."""
    masks = [m.strip().lower() for m in opt(option).split(",") if m.strip()]
    return any(fnmatch.fnmatchcase(nick.lower(), mask) for mask in masks)


def invite_allowed(server, nick):
    """
    Allow list and rate limit for incoming invitations. An invitation that is
    not allowed is ignored silently: no game buffer, no message, no answer.
    """
    if not nick_matches(nick, "allow_invites"):
        return False
    now = time.time()
    invite_log[:] = [entry for entry in invite_log if now - entry[0] < 60]
    if len(invite_log) >= max(1, int_opt("invite_limit", 5)):
        return False
    if sum(1 for entry in invite_log
           if entry[1] == server and same_nick(entry[2], nick)) >= MAX_INVITES_PER_NICK:
        return False
    pending = sum(1 for game in games.values() if game.state == "invited")
    if irc_game(server, nick) is None and pending >= MAX_PENDING_INVITES:
        return False
    invite_log.append((now, server, nick))
    return True


def chat_allowed(game):
    """Rate limit for chat messages of the opponent."""
    now = time.time()
    game.chat_times = [t for t in getattr(game, "chat_times", []) if now - t < CHAT_LIMIT[1]]
    if len(game.chat_times) >= CHAT_LIMIT[0]:
        return False
    game.chat_times.append(now)
    return True


runtime = {"unloading": False}


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------

def version():
    try:
        return int(weechat.info_get("version_number", "") or 0)
    except ValueError:
        return 0


def opt(name):
    return weechat.config_get_plugin(name)


def opt_on(name):
    return weechat.config_string_to_boolean(opt(name)) == 1


def int_opt(name, default):
    try:
        return int(opt(name))
    except ValueError:
        return default


def color(option):
    return weechat.color(opt(option))


def error(msg, buffer=""):
    weechat.prnt(buffer, "%s%s: %s" % (weechat.prefix("error"), SCRIPT_NAME, msg))


def info(msg, buffer=""):
    weechat.prnt(buffer, "%s: %s" % (SCRIPT_NAME, msg))


def new_id():
    return "".join(random.choice("abcdefghijklmnopqrstuvwxyz0123456789")
                   for _ in range(10))


def buffer_alive(buf):
    return bool(buf) and weechat.buffer_get_string(buf, "full_name") != ""


def own_nick(server):
    return weechat.info_get("irc_nick", server)


def same_nick(a, b):
    return a.lower() == b.lower()


def server_buffer(server):
    return weechat.buffer_search("irc", "server." + server)


def send_ctcp(server, nick, *args):
    """Send a CTCP request (not displayed locally, therefore /quote)."""
    payload = " ".join([PROTOCOL] + [str(a) for a in args])
    weechat.command("", "/quote -server %s PRIVMSG %s :\x01%s\x01" % (server, nick, payload))


def clean_text(text):
    return "".join(c for c in text if c >= " ")[:MAX_CHAT]


def play_tone(field, duration=0.25):
    """Play a tone with an external program (never blocks WeeChat)."""
    if not opt_on("sound") or not opt("sound_command"):
        return
    pitch = max(int_opt("pitch", 200), 10) / 100.0
    freq = TONES.get(field, ERROR_TONE) * pitch
    command = weechat.string_eval_expression(
        opt("sound_command"), {}, {"freq": "%.2f" % freq, "duration": "%.2f" % duration}, {})
    weechat.hook_process(command, 5000, "sound_cb", "")


def sound_cb(data, command, rc, out, err):
    return weechat.WEECHAT_RC_OK


def notice(server, nick, text, exclude=""):
    """Print a message in the query with nick and in the current buffer."""
    targets = []
    query = weechat.buffer_search("irc", "%s.%s" % (server, nick))
    if query:
        targets.append(query)
    current = weechat.current_buffer()
    if current and current != exclude and current not in targets and \
            weechat.buffer_get_integer(current, "type") == 0:     # formatted buffer
        targets.append(current)
    if not targets:
        targets.append(server_buffer(server) or "")
    for buffer in targets:
        weechat.prnt_date_tags(buffer, 0, "notify_private,no_log",
                               "%s%s\t%s%s" % (color("color_status"), SCRIPT_NAME,
                                               color("color_status"), text))


def parse_caps(value):
    return [c for c in (clean_token(c, 32) for c in (value or "").split(",")[:16]) if c]


def version_info(script_version, protocol):
    return "weemory %s (protocol %s)" % (script_version or "?", protocol or "?")


def auto_accept_nick(nick):
    masks = [m.strip().lower() for m in opt("auto_accept").split(",") if m.strip()]
    return any(fnmatch.fnmatchcase(nick.lower(), mask) for mask in masks)


# ----------------------------------------------------------------------------
# Game
# ----------------------------------------------------------------------------

class Game(object):
    """
    One game buffer: "solo" (endless, against weemory) or "irc" (mode "race"
    or "build" against a nick).
    phase: show (sequence is played), input (repeat it), add (build: add a
    color), wait (waiting for the opponent), over.
    """

    def __init__(self, kind, server="", nick="", mode="solo"):
        self.kind = kind
        self.server = server
        self.nick = nick
        self.mode = mode
        self.buffer = ""
        self.drawn = 0
        self.last_size = 2
        self.score = {"me": 0, "opponent": 0, "draw": 0}
        self.chat = []
        self.peer_has_script = False
        self.peer_version = ""
        self.peer_protocol = ""
        self.peer_caps = None
        self.incoming = None        # (id, mode, seed, inviter_starts) of an invitation
        self.timers = {}
        self.token = 0              # invalidates old playback/flash timers
        self.confirm_quit = False
        self.reset(new_id(), "playing")

    def reset(self, game_id, state, seed=None, me_starts=True):
        self.id = game_id
        self.state = state          # inviting, invited, playing, over
        self.phase = "idle"
        self.seq = []
        self.pos = 0
        self.lit = 0
        self.message = ""
        self.result = ""
        self.my_result = None       # race: rounds reached when I failed
        self.opp_result = None      # race: final rounds of the opponent
        self.opp_round = 0          # race: rounds completed by the opponent
        self.seed = seed if seed is not None else random.randrange(1, 10 ** 9)
        self.rng = random.Random(self.seed)
        self.me_starts = me_starts  # build: who adds the first color

    # --- buffer ---

    def buffer_name(self):
        if self.kind == "irc":
            return "%s.%s.%s" % (SCRIPT_NAME, self.server, self.nick.lower())
        return "%s.solo" % SCRIPT_NAME

    def open(self, switch=True):
        if not buffer_alive(self.buffer):
            name = self.buffer_name()
            self.buffer = weechat.buffer_search("python", name) or \
                weechat.buffer_new(name, "buffer_input_cb", "", "buffer_close_cb", "")
            weechat.buffer_set(self.buffer, "type", "free")
            weechat.buffer_set(self.buffer, "short_name",
                               "memory:" + (self.nick if self.kind == "irc" else "solo"))
            weechat.buffer_set(self.buffer, "localvar_set_type", "weemory")
            weechat.buffer_set(self.buffer, "localvar_set_no_log", "1")
            keys = KEYS_NEW if version() >= 0x04000000 else KEYS_OLD
            for key, command in keys.items():
                weechat.buffer_set(self.buffer, "key_bind_" + key, command)
            games[name] = self
        self.draw()
        if switch:
            weechat.buffer_set(self.buffer, "display", "1")

    def notify(self, priority="2"):
        if buffer_alive(self.buffer):
            weechat.buffer_set(self.buffer, "hotlist", priority)

    # --- layout and drawing ---

    def display_size(self):
        value = opt("size")
        if value != "auto":
            try:
                return max(1, min(MAX_DISPLAY, int(value)))
            except ValueError:
                return 2
        window = weechat.window_search_with_buffer(self.buffer) if self.buffer else ""
        if not window:
            return self.last_size
        chat_width = weechat.window_get_integer(window, "win_chat_width")
        chat_height = weechat.window_get_integer(window, "win_chat_height")
        for size in range(MAX_DISPLAY, 0, -1):
            width, height = self.field_size(size)
            if MARGIN + 2 * width + 2 <= chat_width and 2 * height + 9 <= chat_height:
                self.last_size = size
                return size
        self.last_size = 1
        return 1

    @staticmethod
    def field_size(size):
        """Width and height of one field for a display size."""
        return 8 * size, 2 * size

    def field_lines(self, field, width, height):
        name = FIELD_NAMES[field]
        lit = self.lit == field
        col = color("color_%s_lit" % name if lit else "color_%s" % name)
        char = opt("char_lit") if lit else opt("char_off")
        reset = weechat.color("reset")
        lines = []
        for row in range(height):
            if row == height // 2 and width >= 3:
                # key label in the middle of the field
                half = (width - 1) // 2
                line = char * half + FIELD_KEYS[field] + char * (width - half - 1)
            else:
                line = char * width
            lines.append(col + line + reset)
        return lines

    def draw(self):
        if not buffer_alive(self.buffer):
            return
        buf = self.buffer
        reset = weechat.color("reset")
        width, height = self.field_size(self.display_size())
        weechat.prnt_y(buf, 0, self.header())
        weechat.prnt_y(buf, 1, " ")
        y = 2
        for top, bottom in ((1, 2), (3, 4)):
            left = self.field_lines(top, width, height)
            right = self.field_lines(bottom, width, height)
            for row in range(height):
                weechat.prnt_y(buf, y, " " * MARGIN + left[row] + "  " + right[row])
                y += 1
            if top == 1:
                weechat.prnt_y(buf, y, " ")
                y += 1
        weechat.prnt_y(buf, y, " ")
        weechat.prnt_y(buf, y + 1,
                       "%s%s%s" % (color("color_status"), self.status() or " ", reset))
        weechat.prnt_y(buf, y + 2, "%s%s%s" % (color("color_hint"), self.hint() or " ", reset))
        last = y + 2
        chat_lines = max(0, int_opt("chat_lines", 5))
        if chat_lines and self.chat and self.kind == "irc":
            weechat.prnt_y(buf, last + 1, " ")
            for i, (when, mine, name, text) in enumerate(self.chat[-chat_lines:]):
                nick_color = color("color_header") if mine else color("color_status")
                weechat.prnt_y(buf, last + 2 + i, "%s%s %s<%s%s%s> %s%s%s" % (
                    " " * MARGIN, color("color_chat_time") + when, reset,
                    nick_color, name, reset, color("color_chat_text"), text, reset))
            last = last + 1 + len(self.chat[-chat_lines:])
        for y_old in range(self.drawn - 1, last, -1):
            weechat.prnt_y(buf, y_old, "")
        self.drawn = last + 1
        self.update_title()

    def field_at(self, x, y):
        """Field (1-4) at a position in the buffer, or 0."""
        width, height = self.field_size(self.display_size())
        if MARGIN <= x < MARGIN + width:
            col = 0
        elif MARGIN + width + 2 <= x < MARGIN + 2 * width + 2:
            col = 1
        else:
            return 0
        if 2 <= y < 2 + height:
            row = 0
        elif 3 + height <= y < 3 + 2 * height:
            row = 1
        else:
            return 0
        return 1 + col + 2 * row

    def rounds(self):
        """Rounds completed so far."""
        if self.phase in ("show", "input"):
            return max(0, len(self.seq) - 1)
        return len(self.seq)

    def header(self):
        c_head = color("color_header")
        reset = weechat.color("reset")
        if self.kind == "solo":
            text = "weemory solo   round %d   highscore %d" % (
                max(1, len(self.seq)), int_opt("highscore", 0))
        else:
            text = "weemory %s: you vs %s   score %d:%d" % (
                self.mode, self.nick, self.score["me"], self.score["opponent"])
            if self.mode == "race" and self.state == "playing":
                text += "   you: round %d, %s: round %d%s" % (
                    max(1, len(self.seq)), self.nick, self.opp_round + 1,
                    " (out)" if self.opp_result is not None else "")
            elif self.mode == "build" and self.state == "playing":
                text += "   sequence length %d" % len(self.seq)
        return "%s%s%s%s" % (" " * MARGIN, c_head, text, reset)

    def status(self):
        if self.message:
            return self.message
        if self.state == "inviting":
            return "Waiting for %s to accept the invitation (%s)..." % (self.nick, self.mode)
        if self.state == "invited":
            mode = self.incoming[1] if self.incoming else self.mode
            return "%s invites you to play (%s)! Accept: a + Enter, decline: d + Enter" % (
                self.nick, mode)
        if self.state == "over":
            if self.incoming:
                return "%s  --  %s wants a rematch! Accept: alt+r, decline: d + Enter" % (
                    self.result, self.nick)
            return self.result
        if self.phase == "show":
            return "Watch carefully..."
        if self.phase == "input":
            return "Your turn: repeat the sequence (%d/%d)" % (self.pos, len(self.seq))
        if self.phase == "add":
            return "Well done! Now ADD one color for %s" % self.nick
        if self.phase == "wait":
            if self.mode == "race":
                return "You reached round %d. Waiting for %s..." % (
                    self.my_result or 0, self.nick)
            return "%s is repeating your sequence..." % self.nick
        return " "

    def hint(self):
        if self.state == "playing":
            return "up: green  right: red  left: yellow  down: blue  (or click)   q + Enter: close"
        if self.state == "over":
            return "New game: alt+r (or r + Enter)   close: q + Enter"
        return " "

    def update_title(self):
        if not buffer_alive(self.buffer):
            return
        if self.kind == "irc":
            version_text = ", weemory %s" % self.peer_version if self.peer_version else ""
            who = "%s vs %s (%s%s)" % (self.mode, self.nick, self.server, version_text)
        else:
            who = "solo (highscore %d)" % int_opt("highscore", 0)
        weechat.buffer_set(self.buffer, "title", "weemory %s | Key(input): %s" % (
            who, TITLE_KEYS))

    # --- timers ---

    def set_timer(self, name, ms, callback, data=""):
        self.cancel_timer(name)
        self.timers[name] = weechat.hook_timer(
            max(1, int(ms)), 0, 1, callback, "%s|%s|%s" % (self.buffer_name(), self.id, data))

    def cancel_timer(self, name):
        hook = self.timers.pop(name, None)
        if hook:
            weechat.unhook(hook)

    def cleanup(self):
        for name in list(self.timers):
            self.cancel_timer(name)
        self.token += 1
        self.lit = 0

    # --- playback ---

    def speed_ms(self):
        """Time a field is lit and the pause between two fields (ms)."""
        factor = max(int_opt("speed", 100), 10) / 100.0
        length = len(self.seq)
        on = max(180, 600 - 25 * length) / factor
        off = max(80, 200 - 8 * length) / factor
        return on, off

    def show_sequence(self, sequence, then):
        """Play a sequence, then switch to phase "then"."""
        self.cancel_timer("input")
        self.phase = "show"
        self.show_list = list(sequence)
        self.show_index = 0
        self.show_then = then
        self.lit = 0
        self.message = ""
        self.token += 1
        self.draw()
        self.set_timer("show", 700, "show_timer_cb", str(self.token))

    def show_step(self):
        on, off = self.speed_ms()
        if self.lit:
            # field off, then pause
            self.lit = 0
            self.draw()
            self.set_timer("show", off, "show_timer_cb", str(self.token))
            return
        if self.show_index >= len(self.show_list):
            self.phase = self.show_then
            self.pos = 0
            self.draw()
            self.start_input_timer()
            return
        self.lit = self.show_list[self.show_index]
        self.show_index += 1
        play_tone(self.lit, on / 1000.0)
        self.draw()
        self.set_timer("show", on, "show_timer_cb", str(self.token))

    def flash(self, field):
        """Short feedback when the player presses a field."""
        self.lit = field
        self.token += 1
        play_tone(field, 0.15)
        self.draw()
        self.set_timer("flash", 150, "flash_timer_cb", str(self.token))

    def start_input_timer(self):
        seconds = int_opt("input_timeout", 5)
        if seconds > 0 and self.phase in ("input", "add"):
            self.set_timer("input", seconds * 1000, "input_timeout_cb", str(len(self.seq)))
        else:
            self.cancel_timer("input")

    # --- game flow ---

    def start(self):
        """Start the game (solo, race: first round; build: first player adds)."""
        self.state = "playing"
        self.seq = []
        if self.mode == "build":
            if self.me_starts:
                self.phase = "add"
                self.message = "You start: press any color"
                self.start_input_timer()
            else:
                self.phase = "wait"
            self.draw()
            return
        self.next_round()

    def next_round(self):
        self.seq.append(self.rng.randint(1, 4))
        self.show_sequence(self.seq, "input")

    def press(self, field):
        if self.state != "playing" or self.phase not in ("input", "add"):
            return
        self.flash(field)
        self.message = ""
        if self.phase == "add":
            self.cancel_timer("input")
            self.seq.append(field)
            self.phase = "wait"
            send_ctcp(self.server, self.nick, "TURN", self.id,
                      "".join(str(f) for f in self.seq))
            self.draw()
            return
        if field != self.seq[self.pos]:
            self.fail("wrong color: %s instead of %s" % (FIELD_NAMES[field],
                                                         FIELD_NAMES[self.seq[self.pos]]))
            return
        self.pos += 1
        if self.pos < len(self.seq):
            self.start_input_timer()
            self.draw()
            return
        # sequence complete
        self.cancel_timer("input")
        if self.mode == "build":
            self.phase = "add"
            self.start_input_timer()
            self.draw()
            return
        completed = len(self.seq)
        if self.mode == "race":
            send_ctcp(self.server, self.nick, "PROGRESS", self.id, completed)
            if self.opp_result is not None and completed > self.opp_result:
                send_ctcp(self.server, self.nick, "RESULT", self.id, completed)
                self.finish("me", "You win! %d rounds - %s made %d" % (
                    completed, self.nick, self.opp_result))
                return
        self.phase = "pause"
        self.message = "Correct! Round %d" % (completed + 1)
        self.draw()
        self.set_timer("show", 800, "next_round_cb", str(self.token))

    def fail(self, reason):
        self.cleanup()
        play_tone(0, 0.6)
        completed = max(0, len(self.seq) - 1) if self.mode != "build" else len(self.seq)
        if self.mode == "solo":
            best = int_opt("highscore", 0)
            text = "%s (%s) You made %d round(s)." % (
                random.choice(GAME_OVER), reason, completed)
            if completed > best:
                weechat.config_set_plugin("highscore", str(completed))
                text += " NEW HIGHSCORE!"
            self.state, self.phase, self.result = "over", "over", text
        elif self.mode == "race":
            self.my_result = completed
            send_ctcp(self.server, self.nick, "RESULT", self.id, completed)
            if self.state == "over":
                pass            # decided while sending (answer already processed)
            elif self.opp_result is not None:
                self.decide_race()
            elif self.opp_round > completed:
                self.finish("opponent", "%s wins - you made %d round(s) (%s)" % (
                    self.nick, completed, reason))
            else:
                self.phase = "wait"
                self.message = "Out after %d round(s) (%s). Waiting for %s..." % (
                    completed, reason, self.nick)
        else:
            send_ctcp(self.server, self.nick, "LOST", self.id, len(self.seq))
            self.finish("opponent", "%s wins - you failed at length %d (%s)" % (
                self.nick, len(self.seq), reason))
        self.draw()

    def decide_race(self):
        mine, theirs = self.my_result, self.opp_result
        if mine > theirs:
            self.finish("me", "You win! %d rounds - %s made %d" % (mine, self.nick, theirs))
        elif mine < theirs:
            self.finish("opponent", "%s wins with %d rounds - you made %d" % (
                self.nick, theirs, mine))
        else:
            self.finish("draw", "Draw - both made %d rounds" % mine)

    def finish(self, winner, text):
        if self.state == "over":
            return              # already decided (e.g. RESULT crossed our own RESULT)
        self.cleanup()
        self.state, self.phase, self.result = "over", "over", text
        self.message = ""
        self.score[winner] += 1
        self.draw()
        self.notify()

    def start_round(self, game_id, state, seed=None, me_starts=True):
        self.cleanup()
        self.reset(game_id, state, seed, me_starts)
        self.incoming = None
        if state == "playing":
            self.start()
        else:
            self.draw()


def find_game(name):
    return games.get(name)


def game_by_buffer(buffer):
    for game in games.values():
        if game.buffer == buffer:
            return game
    return None


def irc_game(server, nick):
    for game in games.values():
        if game.kind == "irc" and game.server == server and same_nick(game.nick, nick):
            return game
    return None


def timer_game(data):
    name, game_id, extra = data.split("|", 2)
    game = find_game(name)
    if game and game.id == game_id:
        return game, extra
    return None, extra


# ----------------------------------------------------------------------------
# IRC protocol (private CTCP "WEEMORY ..."):
#   INVITE <id> <mode> <protocol> <seed> <inviter_starts 0|1> <version> <caps>
#   HELLO <id> <protocol> <version> <caps>     automatic answer: script installed
#   ACCEPT <id> / DECLINE <id> [busy|version] / CANCEL <id> / RESIGN <id>
#   race:  PROGRESS <id> <rounds>  RESULT <id> <rounds>
#   build: TURN <id> <sequence of digits 1-4>  LOST <id> <length>
#   SAY <id> <text>                            chat (only in the game buffer)
# ----------------------------------------------------------------------------

def invite(server, nick, mode, rematch_game=None):
    game = rematch_game or irc_game(server, nick)
    if game and game.state in ("playing", "inviting"):
        error("there is already a game with %s" % nick)
        if game.buffer:
            weechat.buffer_set(game.buffer, "display", "1")
        return
    if game is None:
        game = Game("irc", server, nick, mode)
    game.mode = mode
    # build: the player who did not start last time starts now
    me_starts = True if rematch_game is None else not game.me_starts
    game.start_round(new_id(), "inviting", me_starts=me_starts)
    game.open()
    send_ctcp(server, nick, "INVITE", game.id, mode, PROTOCOL_VERSION, game.seed,
              1 if me_starts else 0, SCRIPT_VERSION, ",".join(CAPABILITIES))
    game.set_timer("invite", int_opt("invite_timeout", 300) * 1000, "invite_timeout_cb")
    if not game.peer_has_script and int_opt("hint_delay", 20) > 0:
        game.set_timer("hint", int_opt("hint_delay", 20) * 1000, "hint_timer_cb")


def accept(game):
    if not game.incoming:
        error("no invitation from %s" % game.nick, game.buffer)
        return
    game_id, mode, seed, inviter_starts = game.incoming
    game.mode = mode
    send_ctcp(game.server, game.nick, "ACCEPT", game_id)
    game.start_round(game_id, "playing", seed, me_starts=not inviter_starts)


def decline(game):
    if game.incoming:
        send_ctcp(game.server, game.nick, "DECLINE", game.incoming[0])
        game.incoming = None
    if game.state == "invited":
        game.state = "over"
        game.result = "You declined the invitation of %s" % game.nick
    game.draw()


def handle_ctcp(server, nick, words):
    cmd = words[0].upper() if words else ""
    if len(words) < 2 or not ID_RE.match(words[1]):
        return
    game_id = words[1]
    game = irc_game(server, nick)

    if cmd == "INVITE":
        if not invite_allowed(server, nick):
            return          # not allowed / flood: ignore silently, no answer
        send_ctcp(server, nick, "HELLO", game_id, PROTOCOL_VERSION, SCRIPT_VERSION,
                  ",".join(CAPABILITIES))
        mode = words[2] if len(words) > 2 else ""
        protocol = clean_token(words[3]) if len(words) > 3 else ""
        peer_version = clean_token(words[6]) if len(words) > 6 else ""
        if protocol != PROTOCOL_VERSION:
            send_ctcp(server, nick, "DECLINE", game_id, "version")
            notice(server, nick,
                   "%s invited you to weemory, but uses %s - incompatible with your %s. "
                   "Both players need the same protocol: /script update"
                   % (nick, version_info(peer_version, protocol),
                      version_info(SCRIPT_VERSION, PROTOCOL_VERSION)))
            return
        try:
            seed = int(words[4])
            inviter_starts = words[5] == "1"
        except (IndexError, ValueError):
            return
        if mode not in MODES:
            return
        if game and game.state in ("playing", "inviting"):
            if game.state == "inviting":
                game.cleanup()          # crossed invitations
            else:
                send_ctcp(server, nick, "DECLINE", game_id, "busy")
                return
        if game is None:
            game = Game("irc", server, nick, mode)
            game.state = "invited"
            game.open(switch=False)
        elif game.state != "over":
            game.state = "invited"
        rematch_offer = game.state == "over"
        game.peer_has_script = True
        game.peer_version = peer_version
        game.peer_protocol = protocol
        game.peer_caps = parse_caps(words[7]) if len(words) > 7 else []
        game.incoming = (game_id, mode, seed, inviter_starts)
        if auto_accept_nick(nick):
            accept(game)
            game.open(switch=opt_on("auto_accept_switch"))
            game.notify("3")
            return
        game.message = ""
        game.draw()
        game.notify("3")
        notice(server, nick, "%s %s (weemory, mode %s): /weemory accept %s  "
               "(or: /weemory decline %s)" % (
                   nick, "wants a rematch" if rematch_offer else "invites you to play",
                   mode, nick, nick), exclude=game.buffer)
        return

    if game is None:
        return
    if cmd == "HELLO":
        game.peer_has_script = True
        game.peer_protocol = clean_token(words[2]) if len(words) > 2 else ""
        game.peer_version = clean_token(words[3]) if len(words) > 3 else ""
        game.peer_caps = parse_caps(words[4]) if len(words) > 4 else []
        game.cancel_timer("hint")
        game.update_title()
        return
    if cmd == "SAY" and len(words) > 2:
        if not chat_allowed(game):
            return          # chat flood: drop
        if buffer_alive(game.buffer):
            game.chat.append((time.strftime("%H:%M"), False, nick, clean_text(" ".join(words[2:]))))
            del game.chat[:-50]
            game.draw()
            game.notify()
        return
    if cmd == "CANCEL":
        if game.incoming and game.incoming[0] == game_id:
            game.incoming = None
            if game.state == "invited":
                game.state = "over"
                game.result = "%s cancelled the invitation" % nick
            game.draw()
        return
    if game_id != game.id:
        return
    if cmd == "ACCEPT" and game.state == "inviting":
        game.cancel_timer("invite")
        game.cancel_timer("hint")
        game.peer_has_script = True
        game.start()
        game.notify()
    elif cmd == "DECLINE" and game.state == "inviting":
        game.cleanup()
        game.state = "over"
        reason = words[2] if len(words) > 2 else ""
        if reason == "version":
            game.result = ("%s uses %s - incompatible with your %s. Both players need "
                           "the same protocol version: /script update" % (
                               nick, version_info(game.peer_version, game.peer_protocol),
                               version_info(SCRIPT_VERSION, PROTOCOL_VERSION)))
        else:
            game.result = "%s declined the invitation%s" % (
                nick, " (already playing)" if reason == "busy" else "")
        game.draw()
        game.notify()
    elif cmd == "RESIGN" and game.state == "playing":
        game.finish("me", "%s resigned - you win!" % nick)
    elif game.state != "playing":
        return
    elif cmd == "PROGRESS" and game.mode == "race" and len(words) > 2:
        try:
            game.opp_round = int(words[2])
        except ValueError:
            return
        if game.my_result is not None and game.opp_round > game.my_result:
            game.finish("opponent", "%s wins - %s passed your %d round(s)" % (
                nick, nick, game.my_result))
        else:
            game.draw()
    elif cmd == "RESULT" and game.mode == "race" and len(words) > 2:
        try:
            game.opp_result = int(words[2])
        except ValueError:
            return
        if game.my_result is not None:
            game.decide_race()
        else:
            if game.rounds() > game.opp_result:
                send_ctcp(game.server, game.nick, "RESULT", game.id, game.rounds())
                game.finish("me", "You win! %s is out after %d round(s)" % (
                    nick, game.opp_result))
            else:
                game.message = "%s is out after %d round(s) - beat it!" % (
                    nick, game.opp_result)
                game.draw()
                game.notify()
    elif cmd == "LOST" and game.mode == "build":
        length = words[2] if len(words) > 2 else "?"
        game.finish("me", "You win! %s failed at length %s" % (nick, length))
    elif cmd == "TURN" and game.mode == "build" and len(words) > 2:
        sequence = words[2]
        if not re.match(r"^[1-4]+$", sequence) or len(sequence) != len(game.seq) + 1 or \
                not sequence.startswith("".join(str(f) for f in game.seq)) or \
                game.phase != "wait":
            game.message = "Invalid turn received from %s" % nick
            game.draw()
            return
        game.seq = [int(c) for c in sequence]
        game.notify()
        # replay what the opponent entered, then it's my turn
        game.show_sequence(game.seq, "input")


def privmsg_modifier_cb(data, modifier, modifier_data, string):
    """Catch our CTCP messages (and hide them from WeeChat)."""
    if "\x01%s " % PROTOCOL not in string:
        return string
    server = modifier_data
    parsed = weechat.info_get_hashtable("irc_message_parse",
                                        {"message": string, "server": server})
    text = parsed.get("text")
    if text is None:
        arguments = parsed.get("arguments", "")
        text = arguments.split(" :", 1)[1] if " :" in arguments else ""
    target, nick = parsed.get("channel", ""), parsed.get("nick", "")
    if not (text.startswith("\x01%s " % PROTOCOL) and text.endswith("\x01")):
        return string
    if not nick or not same_nick(target, own_nick(server)):
        return ""
    handle_ctcp(server, nick, text[1:-1].split()[1:])
    return ""


def nick_signal_cb(data, signal, signal_data):
    server = signal.split(",")[0]
    parsed = weechat.info_get_hashtable("irc_message_parse",
                                        {"message": signal_data, "server": server})
    old = parsed.get("nick", "")
    new = (parsed.get("text") or parsed.get("arguments", "")).lstrip(":")
    game = irc_game(server, old) if old and new else None
    if game:
        game.nick = new
        game.update_title()
    return weechat.WEECHAT_RC_OK


def quit_signal_cb(data, signal, signal_data):
    server = signal.split(",")[0]
    parsed = weechat.info_get_hashtable("irc_message_parse",
                                        {"message": signal_data, "server": server})
    game = irc_game(server, parsed.get("nick", ""))
    if game and game.state == "playing":
        game.finish("me", "%s has quit IRC - you win" % game.nick)
    elif game and game.state == "inviting":
        game.cleanup()
        game.state, game.phase = "over", "over"
        game.result = "%s has quit IRC - invitation cancelled" % game.nick
        game.draw()
    return weechat.WEECHAT_RC_OK


# ----------------------------------------------------------------------------
# timer callbacks
# ----------------------------------------------------------------------------

def show_timer_cb(data, remaining_calls):
    game, token = timer_game(data)
    if game:
        game.timers.pop("show", None)
        if str(game.token) == token and game.phase == "show":
            game.show_step()
    return weechat.WEECHAT_RC_OK


def next_round_cb(data, remaining_calls):
    game, token = timer_game(data)
    if game:
        game.timers.pop("show", None)
        if str(game.token) == token and game.phase == "pause" and game.state == "playing":
            game.next_round()
    return weechat.WEECHAT_RC_OK


def flash_timer_cb(data, remaining_calls):
    game, token = timer_game(data)
    if game:
        game.timers.pop("flash", None)
        if str(game.token) == token and game.phase != "show":
            game.lit = 0
            game.draw()
    return weechat.WEECHAT_RC_OK


def input_timeout_cb(data, remaining_calls):
    game, length = timer_game(data)
    if game:
        game.timers.pop("input", None)
        if game.state == "playing" and game.phase in ("input", "add") and \
                str(len(game.seq)) == length:
            game.fail("too slow")
    return weechat.WEECHAT_RC_OK


def hint_timer_cb(data, remaining_calls):
    game, _ = timer_game(data)
    if game:
        game.timers.pop("hint", None)
    if game and game.state == "inviting" and not game.peer_has_script:
        key = (game.server, game.nick.lower())
        if key not in hinted:
            hinted.add(key)
            text = weechat.string_eval_expression(
                opt("hint_message"), {},
                {"me": own_nick(game.server), "nick": game.nick, "server": game.server}, {})
            weechat.command(server_buffer(game.server) or "",
                            "/msg -server %s %s %s" % (game.server, game.nick, text))
            game.message = "No answer from %s - sent a hint how to install weemory" % game.nick
            game.draw()
    return weechat.WEECHAT_RC_OK


def invite_timeout_cb(data, remaining_calls):
    game, _ = timer_game(data)
    if game:
        game.timers.pop("invite", None)
    if game and game.state == "inviting":
        send_ctcp(game.server, game.nick, "CANCEL", game.id)
        game.cleanup()
        game.state = "over"
        game.result = "%s did not answer - invitation cancelled" % game.nick
        game.draw()
    return weechat.WEECHAT_RC_OK


# ----------------------------------------------------------------------------
# buffer callbacks
# ----------------------------------------------------------------------------

def change_size(value, game=None):
    value = value.strip().lower()
    if value in ("+", "-"):
        if opt("size") == "auto":
            current = game.last_size if game else 2
        else:
            try:
                current = max(1, min(MAX_DISPLAY, int(opt("size"))))
            except ValueError:
                current = 2
        value = str(max(1, min(MAX_DISPLAY, current + (1 if value == "+" else -1))))
    if value not in [str(n) for n in range(1, MAX_DISPLAY + 1)] + ["auto"]:
        return False
    weechat.config_set_plugin("size", value)
    for g in games.values():
        g.draw()
    return True


def rematch(game):
    if game.state in ("playing", "inviting"):
        game.message = "The game is still running"
        game.draw()
        return
    if game.kind == "irc":
        if game.incoming:
            accept(game)
        else:
            invite(game.server, game.nick, game.mode, rematch_game=game)
    else:
        game.start_round(new_id(), "playing")


def resign(game):
    if game.state != "playing":
        return
    if game.kind == "irc":
        send_ctcp(game.server, game.nick, "RESIGN", game.id)
        game.finish("opponent", "You resigned")
    else:
        game.fail("resigned")


def say(game, text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    text = clean_text(text)
    if not text:
        return
    if game.kind != "irc":
        game.message = "weemory does not chat. weemory only remembers."
        game.draw()
        return
    if game.peer_caps is not None and "chat" not in game.peer_caps:
        game.message = "%s's version does not support chat" % game.nick
        game.draw()
        return
    send_ctcp(game.server, game.nick, "SAY", game.id, text)
    game.chat.append((time.strftime("%H:%M"), True, own_nick(game.server), text))
    del game.chat[:-50]
    game.draw()


def buffer_input_cb(data, buffer, input_data):
    game = game_by_buffer(buffer)
    if game is None:
        return weechat.WEECHAT_RC_OK
    text = input_data.strip().lower()
    if text not in ("q", "quit", "close"):
        game.confirm_quit = False
    if text in ("1", "2", "3", "4"):
        game.press(int(text))
    elif text in ("r", "rematch"):
        rematch(game)
    elif text in ("a", "accept") and game.kind == "irc":
        accept(game)
    elif text in ("d", "decline") and game.kind == "irc":
        decline(game)
    elif text == "resign":
        resign(game)
    elif text in ("+", "-") or text.startswith("s ") or text.startswith("size "):
        value = text if text in ("+", "-") else text.split(None, 1)[1]
        if not change_size(value, game):
            game.message = "Display size: 1, 2, 3, 4, auto, + or -"
            game.draw()
    elif text in ("q", "quit", "close"):
        if game.kind == "irc" and game.state == "playing" and not game.confirm_quit:
            game.confirm_quit = True
            game.message = "The game is running: q + Enter again resigns and closes the buffer"
            game.draw()
        else:
            weechat.buffer_close(buffer)
    else:
        game.message = "Unknown input - use the arrow keys; chat: /weemory say <text>"
        game.draw()
    return weechat.WEECHAT_RC_OK


def buffer_close_cb(data, buffer):
    game = game_by_buffer(buffer)
    if game:
        if game.kind == "irc" and not runtime["unloading"]:
            if game.state == "playing":
                send_ctcp(game.server, game.nick, "RESIGN", game.id)
            elif game.state == "inviting":
                send_ctcp(game.server, game.nick, "CANCEL", game.id)
            if game.incoming:
                send_ctcp(game.server, game.nick, "DECLINE", game.incoming[0])
        game.cleanup()
        games.pop(game.buffer_name(), None)
    return weechat.WEECHAT_RC_OK


def mouse_cb(data, signal, hashtable):
    game = game_by_buffer(hashtable.get("_buffer", ""))
    if game is None:
        return weechat.WEECHAT_RC_OK
    try:
        field = game.field_at(int(hashtable.get("_chat_line_x", "-1")),
                              int(hashtable.get("_chat_line_y", "-1")))
    except ValueError:
        return weechat.WEECHAT_RC_OK
    if field:
        game.press(field)
    return weechat.WEECHAT_RC_OK


def redraw_signal_cb(data, signal, signal_data):
    if opt("size") == "auto":
        for game in games.values():
            game.draw()
    return weechat.WEECHAT_RC_OK


def config_cb(data, option, value):
    for game in games.values():
        game.draw()
    return weechat.WEECHAT_RC_OK


def unload_cb():
    for game in list(games.values()):
        if game.kind == "irc" and game.state == "playing":
            send_ctcp(game.server, game.nick, "RESIGN", game.id)
        elif game.kind == "irc" and game.state == "inviting":
            send_ctcp(game.server, game.nick, "CANCEL", game.id)
    runtime["unloading"] = True
    weechat.key_unbind("mouse", MOUSE_KEY)
    return weechat.WEECHAT_RC_OK


# ----------------------------------------------------------------------------
# command
# ----------------------------------------------------------------------------

def cmd_weemory(data, buffer, args):
    argv = args.split()
    sub = argv[0].lower() if argv else "solo"
    game = game_by_buffer(buffer)

    if sub == "solo":
        solo = games.get("%s.solo" % SCRIPT_NAME)
        if solo and buffer_alive(solo.buffer):
            if solo.state != "playing":
                solo.start_round(new_id(), "playing")
            solo.open()
        else:
            solo = Game("solo")
            solo.open()
            solo.start_round(new_id(), "playing")
    elif sub == "invite":
        nick = argv[1] if len(argv) > 1 else ""
        mode = next((a.lower() for a in argv[2:] if a.lower() in MODES), "race")
        server = weechat.buffer_get_string(buffer, "localvar_server")
        if "-server" in argv:
            index = argv.index("-server")
            server = argv[index + 1] if index + 1 < len(argv) else ""
        if not nick or nick.startswith("-"):
            error("/weemory invite <nick> [race|build] [-server <server>]")
            return weechat.WEECHAT_RC_ERROR
        if not server or not own_nick(server):
            error("not connected to an IRC server (use -server <server>)")
            return weechat.WEECHAT_RC_ERROR
        if same_nick(nick, own_nick(server)):
            error("you cannot play against yourself - try /weemory solo")
            return weechat.WEECHAT_RC_ERROR
        invite(server, nick, mode)
    elif sub in ("accept", "decline"):
        target = game
        if len(argv) > 1:
            target = next((g for g in games.values() if g.kind == "irc" and
                           same_nick(g.nick, argv[1])), None)
        if target is None:
            target = next((g for g in games.values() if g.incoming), None)
        if target is None or not target.incoming:
            error("no invitation found")
            return weechat.WEECHAT_RC_ERROR
        if sub == "accept":
            accept(target)
            target.open()
        else:
            decline(target)
    elif sub == "size":
        if len(argv) < 2 or not change_size(argv[1], game):
            error("/weemory size <1|2|3|4|auto|+|->")
            return weechat.WEECHAT_RC_ERROR
    elif sub == "list":
        if not games:
            info("no games")
        for name, g in sorted(games.items()):
            info("%s: %s, %s, score %d:%d" % (name, g.mode, g.state, g.score["me"],
                                              g.score["opponent"]))
    elif sub in ("press", "rematch", "resign", "say"):
        if game is None:
            error("/weemory %s must be used in a game buffer" % sub)
            return weechat.WEECHAT_RC_ERROR
        if sub == "press":
            if len(argv) > 1 and argv[1] in ("1", "2", "3", "4"):
                game.press(int(argv[1]))
        elif sub == "rematch":
            rematch(game)
        elif sub == "resign":
            resign(game)
        else:
            say(game, args.split(None, 1)[1] if len(argv) > 1 else "")
    else:
        weechat.command(buffer, "/help %s" % SCRIPT_NAME)
    return weechat.WEECHAT_RC_OK


HELP = """\
    solo: play alone - endless, nobody ever beats weemory (default)
  invite: invite a nick: race (default) or build
          race: both players get the same sequence; who gets further wins
          build: take turns: repeat the sequence and add one color; who fails
                 loses
          if the nick does not answer within hint_delay seconds (script not
          installed), a short message explains how to install weemory
  accept: accept an invitation (in the game buffer: a + Enter)
 decline: decline an invitation (in the game buffer: d + Enter)
   press: press a field (1-4, for key bindings)
 rematch: new game against the same opponent (alt+r)
  resign: give up the current game
     say: send a chat message to the opponent (only shown in the game buffers)
    size: display size: 1, 2, 3, 4, auto, + (bigger), - (smaller)
    list: list games

Keys in the game buffer:
  up / right / left / down    green / red / yellow / blue
                              (the arrows are shown in the fields)
  mouse click                 press the clicked field
  alt+r                       new game / rematch
  a / d + Enter               accept / decline an invitation
  + / - + Enter               bigger / smaller display
  q + Enter                   close the buffer (during an IRC game: asks first)

Every press must be made within input_timeout seconds. The sequence gets
faster every round (option speed changes the base speed). Tones are played
with an external program if option sound is on (default command needs sox).

Protection: invitations are only taken from nicks in option allow_invites
("*" = everybody, empty = nobody), at most invite_limit per minute, 3 per
nick and 5 unanswered at the same time; anything more is ignored without an
answer. Chat messages of an opponent are limited to 5 in 10 seconds.

Examples:
  play alone:
    /weemory
  race against FlashCode (same sequence, who gets further wins):
    /weemory invite FlashCode
  build a sequence together, turn by turn:
    /weemory invite FlashCode build
  play with sound (needs sox) and a bit faster:
    /set plugins.var.python.weemory.sound on
    /set plugins.var.python.weemory.speed 130
  more time for each press:
    /set plugins.var.python.weemory.input_timeout 10
  chat with the opponent:
    /weemory say good luck!
"""


if __name__ == "__main__" and IMPORT_OK:
    if weechat.register(SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION, SCRIPT_LICENSE,
                        SCRIPT_DESC, "unload_cb", ""):
        for option, (default, desc) in SETTINGS.items():
            if not weechat.config_is_set_plugin(option):
                weechat.config_set_plugin(option, default)
            weechat.config_set_desc_plugin(option, "%s (default: \"%s\")" % (desc, default))
        weechat.hook_command(
            SCRIPT_NAME, SCRIPT_DESC,
            "[solo] || invite <nick> [race|build] [-server <server>]"
            " || accept [<nick>] || decline [<nick>] || press <1-4>"
            " || rematch || resign || say <text> || size 1|2|3|4|auto|+|- || list",
            HELP,
            "solo || invite %(nicks) race|build -server %(irc_servers)"
            " || accept || decline || press 1|2|3|4 || rematch || resign || say"
            " || size 1|2|3|4|auto|+|- || list",
            "cmd_weemory", "")
        weechat.hook_modifier("irc_in2_privmsg", "privmsg_modifier_cb", "")
        weechat.hook_signal("*,irc_in2_nick", "nick_signal_cb", "")
        weechat.hook_signal("*,irc_in2_quit", "quit_signal_cb", "")
        weechat.hook_signal("signal_sigwinch", "redraw_signal_cb", "")
        weechat.hook_signal("buffer_switch", "redraw_signal_cb", "")
        weechat.hook_hsignal("weemory_mouse", "mouse_cb", "")
        weechat.hook_config("plugins.var.python.%s.*" % SCRIPT_NAME, "config_cb", "")
        weechat.key_bind("mouse", {MOUSE_KEY: MOUSE_CMD})
