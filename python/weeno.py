# SPDX-FileCopyrightText: 2026 nils_2 <weechatter@arcor.de>
# SPDX-License-Identifier: GPL-3.0-or-later

# weeno.py - card game for WeeChat (rules like the classic "crazy eights" /
# "mau-mau" family: match the color or the value, skip, reverse, draw two,
# wild and wild draw four; say "weeno!" before your last card)
#
#   * solo: play against 1-5 computer players
#   * multiplayer: up to 6 players on IRC (computer players can join, too);
#     the inviting player is the host: his script shuffles, deals and checks
#     every move; the other players get their cards privately
#   * IRC messages are private CTCP "WEENO" messages (not displayed); the
#     public state is sent with one message to several players, so the game
#     stays fast despite the anti-flood of WeeChat
#   * if an invited nick does not answer, a short message explains how to
#     install the script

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

SCRIPT_NAME = "weeno"
SCRIPT_AUTHOR = "nils_2 <weechatter@arcor.de>"
SCRIPT_VERSION = "1.3"
SCRIPT_LICENSE = "GPL3"
SCRIPT_DESC = "Card game: solo against the computer or up to 6 players on IRC"

PROTOCOL = "WEENO"
PROTOCOL_VERSION = "1"
CAPABILITIES = ["chat", "stack"]
MAX_PLAYERS = 6
HAND_SIZE = 7
MAX_CHAT = 300
CHAT_LIMIT = (5, 10)            # chat: at most 5 messages in 10 seconds per player
MSG_LIMIT = (40, 10)            # at most 40 game messages in 10 seconds per nick
RESYNC_INTERVAL = 2             # host: at most one resync per player in 2 seconds
MAX_CHAT_LINES = 50
MAX_INVITES_PER_NICK = 3
ID_RE = re.compile(r"^[A-Za-z0-9]{1,16}$")
CARD_RE = re.compile(r"^(?:[rygb][0-9SRD]|w[WF])$")
NAME_RE = re.compile(r"^[A-Za-z0-9_\-\[\]\\`^{}|:]{1,32}$")

COLORS = ("r", "y", "g", "b")    # a tuple: "in" must not match "" or "yg"
COLOR_NAMES = {"r": "red", "y": "yellow", "g": "green", "b": "blue", "w": "wild"}
VALUE_NAMES = {"S": "skip", "R": "reverse", "D": "+2", "W": "wild", "F": "wild +4"}
DRAW_RULES = {"drawn": "d", "any": "a", "until": "u"}     # rule: code
STACK_MODES = {"off": "0", "plus2": "p", "same": "s", "all": "a"}   # mode: code
BOT_NAMES = ["Mia", "Nils", "Yvonne", "Vivien", "Lukas", "Tim"]
SPARE_BOT_NAMES = ["Lea", "Max", "Ella", "Ben", "Emma", "Paul"]   # if a name is taken
OLD_BOT_NAMES = "Mia,Karl,Ada,Bob,Zoe,Tux"                        # default up to 0.9
SIZES = {"small": (5, 3), "medium": (7, 5), "large": (9, 7)}     # width, height
SIZE_ORDER = ["small", "medium", "large", "auto"]
DEFAULT_LABELS = "\u2298 \u21c4 +2 \u2605 +4"

SETTINGS = {
    "bots": ("3", "number of computer players in a solo game (1-5)"),
    "player_name": ("", "your name in solo games (empty = your IRC nick of the buffer "
                    "where you start the game, else of the first connected server, else "
                    "\"you\"); in IRC games your nick is always used"),
    "bot_names": (",".join(BOT_NAMES), "names of the computer players, separated by "
                  "commas, used in this order (letters, digits and _-[]{}|^` only, "
                  "max. 16 characters; names of human players, missing or invalid names "
                  "are replaced by other names)"),
    "target_score": ("500", "points to win a game (0 = every round is a game)"),
    "stack_draws": ("plus2", "stacking of +2/+4 (the next player can answer with a "
                    "draw card, the first one who can not draws the sum): off = no "
                    "stacking (official rule), plus2 = +2 on +2, same = +2 on +2 and +4 "
                    "on +4, all = +2 and +4 on each other (host decides)"),
    "draw_rule": ("any", "after drawing a card: any = you can play any matching card "
                  "of your hand, drawn = only the drawn card (official rule), until = "
                  "draw until a card matches, then you can play it (host decides)"),
    "call_grace": ("on", "a player who forgot to say \"weeno!\" (alt+w) before playing "
                   "his second-to-last card may still say it until the next player "
                   "moves; off = the 2 penalty cards come at once (host decides)"),
    "turn_timeout": ("60", "seconds for a move in games with IRC players; then the "
                     "player draws automatically (0 = no limit; host decides)"),
    "round_pause": ("8", "seconds between two rounds (0 = the host starts the next "
                    "round with alt+n)"),
    "bot_delay": ("1.2", "seconds a computer player waits before its move"),
    "color_red": ("lightred", "color of red cards"),
    "color_yellow": ("yellow", "color of yellow cards"),
    "color_green": ("lightgreen", "color of green cards"),
    "color_blue": ("lightblue", "color of blue cards"),
    "color_wild": ("lightmagenta", "color of wild cards"),
    "color_inactive": ("darkgray", "color of the frame of cards that can not be played "
                       "now"),
    "color_card_text": ("black", "color of the text on filled cards (card_style filled)"),
    "color_wild_background": ("black", "background of filled wild cards"),
    "card_size": ("auto", "size of the cards: small (5x3), medium (7x5), large (9x7) or "
                  "auto (the largest that fits into the window); in the buffer: + and -"),
    "card_style": ("filled", "look of the cards: filled (background in the color of the "
                   "card) or frame (only a colored frame)"),
    "show_selection": ("on", "show the color and value of the selected card in words "
                       "below the cards (helps if colors are hard to tell apart)"),
    "card_labels": (DEFAULT_LABELS, "symbols for skip, reverse, +2, wild and wild +4, "
                    "separated by spaces (1-2 characters each; plain ASCII: \"S R +2 W +4\")"),
    "color_header": ("lightcyan", "color of the header"),
    "color_turn": ("yellow", "color of the player whose turn it is"),
    "color_status": ("yellow", "color of the status line"),
    "color_hint": ("darkgray", "color of the key hints"),
    "allow_invites": ("*", "who may invite you: \"*\" = everybody, empty = nobody "
                      "(invitations are ignored without an answer), or a comma "
                      "separated list of nicks, wildcard * allowed"),
    "invite_limit": ("5", "max invitations per minute from all nicks together; more "
                     "are ignored (protection against invitation floods)"),
    "invite_timeout": ("300", "seconds after which unanswered invitations are "
                       "cancelled"),
    "hint_delay": ("20", "seconds to wait for an answer of an invited nick before "
                   "sending the install hint (0 = never send it)"),
    "hint_message": ("${me} invites you to a game of weeno (cards) in WeeChat. To "
                     "play, install the script: /script install weeno.py -- then: "
                     "/weeno accept ${me}",
                     "message sent once to an invited nick who does not have the "
                     "script (evaluated, variables: ${me}, ${nick}, ${server})"),
}

KEYS_NEW = {"left": "/weeno left", "right": "/weeno right", "up": "/weeno play",
            "down": "/weeno draw", "meta-w": "/weeno call", "meta-p": "/weeno pass",
            "meta-n": "/weeno next"}
KEYS_OLD = {"meta2-D": "/weeno left", "meta2-C": "/weeno right", "meta2-A": "/weeno play",
            "meta2-B": "/weeno draw", "meta-w": "/weeno call", "meta-p": "/weeno pass",
            "meta-n": "/weeno next"}
MOUSE_KEY = "@chat(python.weeno):button1"
MOUSE_CMD = "hsignal:weeno_mouse"

TITLE_KEYS = ("left/right=choose card, up=play, down=draw, alt+p=pass, "
              "alt+w=call \"weeno!\" (before your last card), alt+n=next round, "
              "click=play card, 1-99+enter=play card number, q+enter=leave, +/-=card size, "
              "/weeno say text=chat, /help weeno=help")

MARGIN = 2

game = None             # the current Game (one at a time)
invite_log = []         # (time, server, nick) of accepted invitations
hinted = set()          # (server, nick) that already got the install hint
last_sent = {}          # server -> time of the last CTCP (anti-flood)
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


def float_opt(name, default):
    try:
        return float(opt(name))
    except ValueError:
        return default


def color(option):
    return weechat.color(opt(option))


def error(msg, buffer=""):
    weechat.prnt(buffer, "%s%s: %s" % (weechat.prefix("error"), SCRIPT_NAME, msg))


def new_id():
    return "".join(random.choice("abcdefghijklmnopqrstuvwxyz0123456789")
                   for _ in range(10))


def buffer_alive(buf):
    return bool(buf) and weechat.buffer_get_string(buf, "full_name") != ""


def own_nick(server):
    return weechat.info_get("irc_nick", server)


def same_nick(a, b):
    return a.lower() == b.lower()


def clean_token(value, maxlen=16):
    """Version, protocol or capability from the network: only safe characters."""
    return re.sub(r"[^A-Za-z0-9._-]", "", value or "")[:maxlen]


def clean_text(text):
    """Text from the network: no control characters (colors, CTCP), limited length."""
    return "".join(c for c in text if c >= " ")[:MAX_CHAT]


def parse_caps(value):
    caps = (clean_token(c, 32) for c in (value or "").split(",")[:16])
    return [c for c in caps if c]


def nick_matches(nick, option):
    masks = [m.strip().lower() for m in opt(option).split(",") if m.strip()]
    return any(fnmatch.fnmatchcase(nick.lower(), mask) for mask in masks)


def server_buffer(server):
    return weechat.buffer_search("irc", "server." + server)


def player_name(buffer=""):
    """Name of the local player in a solo game."""
    candidates = [opt("player_name").strip()]
    if buffer:
        candidates.append(weechat.buffer_get_string(buffer, "localvar_nick"))
    infolist = weechat.infolist_get("irc_server", "", "")
    if infolist:
        while weechat.infolist_next(infolist):
            if weechat.infolist_integer(infolist, "is_connected"):
                candidates.append(weechat.infolist_string(infolist, "nick"))
        weechat.infolist_free(infolist)
    for name in candidates:
        if name and NAME_RE.match(name) and ":" not in name:
            return name
    return "you"


def name_core(name):
    """Name without digits and special characters: "nils_2", "[Nils]" -> "nils"."""
    return re.sub(r"[^a-z]", "", name.lower()) or name.lower()


def bot_names(count, taken=()):
    """
    Names for count computer players (option bot_names): a name is skipped if a
    player has the same or a similar name ("Nils" is taken by "nils_2").
    """
    used = set(name.lower() for name in taken)
    cores = set(name_core(name) for name in taken)
    names = []
    fallback = ["Bot%d" % i for i in range(1, MAX_PLAYERS + 1)]
    for name in [n.strip() for n in opt("bot_names").split(",")] + BOT_NAMES + \
            SPARE_BOT_NAMES + fallback:
        if len(names) >= count:
            break
        if not name or len(name) > 16 or not NAME_RE.match(name) or ":" in name \
                or name.lower() in used:
            continue
        if name not in fallback and name_core(name) in cores:
            continue
        names.append(name)
        used.add(name.lower())
        cores.add(name_core(name))
    return names


def anti_flood_ms(server):
    """Delay (ms) between two messages of WeeChat's anti-flood for a server."""
    names = ("irc.server.%s.anti_flood" % server, "irc.server_default.anti_flood")
    for name in names:
        option = weechat.config_get(name)
        if option and not weechat.config_option_is_null(option):
            return weechat.config_integer(option)
    for name in names:          # older WeeChat: in seconds
        option = weechat.config_get(name + "_prio_high")
        if option and not weechat.config_option_is_null(option):
            return weechat.config_integer(option) * 1000
    return 2000


def max_targets(server):
    """How many nicks one PRIVMSG may have (ISUPPORT TARGMAX / MAXTARGETS)."""
    targmax = weechat.info_get("irc_server_isupport_value", "%s,TARGMAX" % server)
    for item in (targmax or "").split(","):
        name, _, value = item.partition(":")
        if name.upper() == "PRIVMSG":
            return max(1, min(MAX_PLAYERS, int(value))) if value.isdigit() else MAX_PLAYERS
    maxtargets = weechat.info_get("irc_server_isupport_value", "%s,MAXTARGETS" % server)
    if maxtargets and maxtargets.isdigit():
        return max(1, min(MAX_PLAYERS, int(maxtargets)))
    return 1


def send_ctcp(server, nicks, *args):
    """
    Send a CTCP request to one or more nicks (several nicks in one PRIVMSG if
    the server allows it: one message instead of many for the anti-flood).
    """
    if isinstance(nicks, str):
        nicks = [nicks]
    if not nicks:
        return
    payload = " ".join([PROTOCOL] + [str(a) for a in args])
    step = max_targets(server)
    for i in range(0, len(nicks), step):
        weechat.command("", "/quote -server %s PRIVMSG %s :\x01%s\x01"
                        % (server, ",".join(nicks[i:i + step]), payload))
        last_sent[server] = time.time()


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
    for buf in targets:
        weechat.prnt_date_tags(buf, 0, "notify_private,no_log", "%s%s\t%s%s" % (
            color("color_status"), SCRIPT_NAME, color("color_status"), text))


def invite_allowed(server, nick):
    """Allow list and rate limit for incoming invitations (else: ignore silently)."""
    if not nick_matches(nick, "allow_invites"):
        return False
    now = time.time()
    invite_log[:] = [entry for entry in invite_log if now - entry[0] < 60]
    if len(invite_log) >= max(1, int_opt("invite_limit", 5)):
        return False
    if sum(1 for e in invite_log if e[1] == server and same_nick(e[2], nick)) \
            >= MAX_INVITES_PER_NICK:
        return False
    invite_log.append((now, server, nick))
    return True


# ----------------------------------------------------------------------------
# cards
# ----------------------------------------------------------------------------

def build_deck():
    """108 cards: per color one 0, two of 1-9, skip, reverse, +2; 4 wild, 4 wild +4."""
    deck = []
    for c in COLORS:
        deck.append(c + "0")
        for value in "123456789SRD":
            deck += [c + value, c + value]
    deck += ["wW"] * 4 + ["wF"] * 4
    return deck


def card_points(card):
    if card[1].isdigit():
        return int(card[1])
    return 50 if card[0] == "w" else 20


def card_name(card, chosen=""):
    """Readable name: "red 7", "blue skip", "wild +4 (green)"."""
    value = VALUE_NAMES.get(card[1], card[1])
    if card[0] == "w":
        return value + (" (%s)" % COLOR_NAMES[chosen] if chosen in COLORS else "")
    return "%s %s" % (COLOR_NAMES[card[0]], value)


def card_labels():
    """Labels of skip, reverse, +2, wild, wild +4 (option card_labels)."""
    labels = opt("card_labels").split()
    if len(labels) != 5 or any(len(label) > 2 for label in labels):
        labels = DEFAULT_LABELS.split()
    return dict(zip("SRDWF", labels))


def bare_color(value):
    """A color option without attributes and background (to use it as background)."""
    return re.sub(r"^[*!/_|%.]+", "", value).split(",")[0] or "default"


def card_lines(card, active, chosen, size):
    """
    The lines of a card in a size (small, medium, large): a rounded frame,
    the value in the corners and in the middle; wild cards show the four
    colors. Playable cards are filled (option card_style), the others only
    get a gray frame.
    """
    width, height = SIZES[size]
    inner = width - 2
    reset = weechat.color("reset")
    label = card_labels().get(card[1], card[1])
    wild = card[0] == "w"
    name = "wild" if wild else COLOR_NAMES[card[0]]
    frame = color("color_" + name) if active else color("color_inactive")
    background = ""
    if active and opt("card_style") == "filled":
        background = bare_color(opt("color_wild_background" if wild else "color_" + name))
        if wild:
            fg = opt("color_" + COLOR_NAMES[chosen]) if chosen in COLORS else opt("color_wild")
        else:
            fg = opt("color_card_text")
        text_col = weechat.color("%s,%s" % (bare_color(fg), background))
    else:
        text_col = color("color_" + (COLOR_NAMES[chosen] if wild and chosen in COLORS
                                     else name))

    def block_color(c):
        option = opt("color_" + COLOR_NAMES[c])
        if background:
            return weechat.color("%s,%s" % (bare_color(option), background))
        return weechat.color(option)

    def blocks(colors, char):
        """Colored blocks of a wild card, centered."""
        used = len(colors) * len(char)
        left = (inner - used) // 2
        return (text_col + " " * left
                + "".join(block_color(c) + char for c in colors)
                + text_col + " " * (inner - left - used))

    def text(value, align):
        if align == "left":
            return text_col + value.ljust(inner)
        if align == "right":
            return text_col + value.rjust(inner)
        return text_col + value.center(inner)

    if size == "small":
        rows = [text(label, "center")]
    elif size == "medium":
        middle = blocks(COLORS, "\u25a0") if wild else text(label, "center")
        rows = [text(label, "left"), middle, text(label, "right")]
    elif wild:
        rows = [text(label, "left"), blocks("ry", "\u2584\u2584"), text(label, "center"),
                blocks("gb", "\u2580\u2580"), text(label, "right")]
    else:
        rows = [text(label, "left"), text("", "center"), text(label, "center"),
                text("", "center"), text(label, "right")]
    lines = [frame + "\u256d" + "\u2500" * inner + "\u256e" + reset]
    for row in rows:
        lines.append(frame + "\u2502" + row + reset + frame + "\u2502" + reset)
    lines.append(frame + "\u2570" + "\u2500" * inner + "\u256f" + reset)
    return lines


def draw_rule():
    """Option draw_rule: any, drawn or until."""
    rule = opt("draw_rule").lower()
    return rule if rule in DRAW_RULES else "any"


def stack_mode():
    """Option stack_draws: off, plus2, same or all."""
    mode = opt("stack_draws").lower()
    return mode if mode in STACK_MODES else "off"


def stack_cards(pending_type, stack):
    """Values (D = +2, F = +4) that can be put on a pending +2/+4."""
    if stack == "plus2":
        return "D" if pending_type == "D" else ""
    if stack == "same":
        return pending_type
    if stack == "all":
        return "DF"
    return ""


def can_play(card, top, current_color, pending, pending_type, stack):
    """True if card may be played on top (current_color: color in play)."""
    if pending:
        return card[1] in stack_cards(pending_type, stack)
    if card[0] == "w":
        return True
    return card[0] == current_color or card[1] == top[1]


def encode_hand(hand):
    return "".join(hand) or "-"


def decode_hand(text):
    if text == "-":
        return []
    cards = [text[i:i + 2] for i in range(0, len(text), 2)]
    if len(text) % 2 or len(cards) > 108 or not all(CARD_RE.match(c) for c in cards):
        return None
    return cards


# ----------------------------------------------------------------------------
# Table: the full game state, only on the host (solo: the local script)
# ----------------------------------------------------------------------------

class Table(object):

    def __init__(self, players, target, stack, grace=True, rule="any"):
        """players: list of dict(name, kind = local / bot / remote, nick)."""
        self.players = players
        for player in players:
            player.update(hand=[], score=0, called=False, active=True)
        self.target = target
        self.stack = stack
        self.grace = grace          # "weeno!" may be said until the next move
        self.rule = rule            # after drawing: any, drawn, until
        self.uncalled = None        # player with 1 card who has not said "weeno!" yet
        self.rng = random.Random()
        self.round = 0
        self.seq = 0
        self.phase = "playing"
        self.event = ""
        self.winner = -1
        self.deck, self.discard = [], []
        self.color, self.direction, self.turn = "r", 1, 0
        self.pending, self.pending_type, self.drawn = 0, "", None

    @property
    def top(self):
        return self.discard[-1]

    def names(self):
        return [p["name"] for p in self.players]

    def active(self):
        return [i for i, p in enumerate(self.players) if p["active"]]

    def start_round(self):
        """Shuffle, deal 7 cards, flip the first card (a number card)."""
        self.round += 1
        deck = build_deck()
        self.rng.shuffle(deck)
        for player in self.players:
            player["hand"], player["called"] = [], False
        for _ in range(HAND_SIZE):
            for i in self.active():
                self.players[i]["hand"].append(deck.pop())
        while not deck[-1][1].isdigit():
            deck.insert(0, deck.pop())
        self.discard = [deck.pop()]
        self.deck = deck
        self.color = self.top[0]
        self.direction = 1
        active = self.active()
        self.turn = active[(self.round - 1) % len(active)]
        self.pending, self.pending_type, self.drawn = 0, "", None
        self.uncalled = None
        self.phase, self.winner = "playing", -1
        self.event = "Round %d - %s starts" % (self.round, self.players[self.turn]["name"])
        self.seq += 1

    def next_index(self, steps=1):
        index = self.turn
        for _ in range(steps):
            index = (index + self.direction) % len(self.players)
            while not self.players[index]["active"]:
                index = (index + self.direction) % len(self.players)
        return index

    def take_cards(self, index, count):
        """Player draws count cards (the discard pile is reshuffled if needed)."""
        cards = []
        for _ in range(count):
            if not self.deck and len(self.discard) > 1:
                self.deck = self.discard[:-1]
                self.discard = self.discard[-1:]
                self.rng.shuffle(self.deck)
            if not self.deck:
                break
            cards.append(self.deck.pop())
        self.players[index]["hand"] += cards
        if len(self.players[index]["hand"]) > 1:
            self.players[index]["called"] = False
        return cards

    def playable(self, card):
        return can_play(card, self.top, self.color, self.pending, self.pending_type,
                        self.stack)

    def settle_call(self):
        """The next move begins: who did not say "weeno!" in time draws 2 cards."""
        index, self.uncalled = self.uncalled, None
        if index is None or not self.players[index]["active"] or \
                self.players[index]["called"] or len(self.players[index]["hand"]) != 1:
            return [], set()
        self.take_cards(index, 2)
        return ["%s forgot to say weeno! (+2)" % self.players[index]["name"]], {index}

    def play(self, index, card, chosen="", call=False):
        """Play a card: return (ok, error, players whose hand grew)."""
        player = self.players[index]
        if self.phase != "playing" or index != self.turn:
            return False, "It is not your turn", set()
        if card not in player["hand"]:
            return False, "You do not have this card", set()
        if self.drawn is not None and card != self.drawn and self.rule != "any":
            return False, "After drawing, only the drawn card may be played", set()
        if not self.playable(card):
            return False, "This card does not match", set()
        if card[0] == "w" and chosen not in COLORS:
            return False, "Choose a color for the wild card", set()
        events, grown = self.settle_call()
        name = player["name"]
        if call and len(player["hand"]) == 2:
            player["called"] = True
        player["hand"].remove(card)
        self.discard.append(card)
        self.color = chosen if card[0] == "w" else card[0]
        self.drawn = None
        events.append("%s plays %s" % (name, card_name(card, self.color)))
        if len(player["hand"]) == 1 and not player["called"] and self.grace:
            self.uncalled = index       # may still say it until the next move
        elif len(player["hand"]) == 1 and not player["called"]:
            self.take_cards(index, 2)
            grown.add(index)
            events.append("%s forgot to say weeno! (+2)" % name)
        elif len(player["hand"]) == 1:
            events.append("%s: weeno!" % name)
        value = card[1]
        steps = 1
        if value == "S":
            steps = 2
            events.append("%s is skipped" % self.players[self.next_index()]["name"])
        elif value == "R":
            self.direction = -self.direction
            if len(self.active()) == 2:
                steps = 2
            events.append("direction reversed")
        elif value in "DF":
            amount = 2 if value == "D" else 4
            if self.stack != "off":
                self.pending += amount
                self.pending_type = value
            else:
                victim = self.next_index()
                self.take_cards(victim, amount)
                grown.add(victim)
                steps = 2
                events.append("%s draws %d and is skipped"
                              % (self.players[victim]["name"], amount))
        if not player["hand"]:
            self.end_round(index, events)
        else:
            self.turn = self.next_index(steps)
        self.event = ", ".join(events)
        self.seq += 1
        return True, "", grown

    def draw(self, index):
        """Draw a card (or the pending +2/+4 cards): return (ok, error, grown)."""
        player = self.players[index]
        if self.phase != "playing" or index != self.turn:
            return False, "It is not your turn", set()
        if self.drawn is not None and not self.pending:
            return False, "You have already drawn a card: play it or pass", set()
        events, grown = self.settle_call()
        grown.add(index)
        if self.pending:
            cards = self.take_cards(index, self.pending)
            events.append("%s draws %d" % (player["name"], len(cards)))
            self.pending, self.pending_type = 0, ""
            self.turn = self.next_index()
        else:
            cards = self.take_cards(index, 1)
            while self.rule == "until" and cards and not self.playable(cards[-1]) and \
                    len(cards) < 108:
                more = self.take_cards(index, 1)
                if not more:
                    break
                cards += more
            text = "%s draws %s" % (player["name"], "a card" if len(cards) == 1
                                    else "%d cards" % len(cards))
            if self.rule == "any":
                can_go = any(self.playable(c) for c in player["hand"])
            else:
                can_go = bool(cards) and self.playable(cards[-1])
            if can_go:
                self.drawn = cards[-1]
                events.append(text)
            else:
                self.turn = self.next_index()
                events.append(text + " and passes")
        self.event = ", ".join(events)
        self.seq += 1
        return True, "", grown

    def pass_turn(self, index):
        if self.phase != "playing" or index != self.turn:
            return False, "It is not your turn", set()
        if self.drawn is None:
            return False, "Draw a card first", set()
        events, grown = self.settle_call()
        self.drawn = None
        events.append("%s passes" % self.players[index]["name"])
        self.event = ", ".join(events)
        self.turn = self.next_index()
        self.seq += 1
        return True, "", grown

    def call(self, index):
        player = self.players[index]
        late = self.uncalled == index and len(player["hand"]) == 1
        if self.phase == "playing" and not player["called"] and \
                (late or (len(player["hand"]) == 2 and index == self.turn)):
            player["called"] = True
            if late:
                self.uncalled = None
            self.event = "%s: weeno!%s" % (player["name"], " (just in time)" if late else "")
            self.seq += 1
            return True, "", set()
        return False, "Say weeno! when you have 2 cards, before playing one", set()

    def end_round(self, winner, events):
        points = sum(card_points(c) for i, p in enumerate(self.players)
                     for c in p["hand"] if i != winner)
        self.players[winner]["score"] += points
        self.winner = winner
        events.append("%s wins the round (+%d points)"
                      % (self.players[winner]["name"], points))
        if not self.target or self.players[winner]["score"] >= self.target:
            self.phase = "game_over"
            events.append("%s WINS THE GAME!" % self.players[winner]["name"])
        else:
            self.phase = "round_over"

    def leave(self, index):
        """A player leaves: his cards go back into the deck."""
        player = self.players[index]
        if not player["active"]:
            return
        player["active"] = False
        if self.uncalled == index:
            self.uncalled = None
        self.deck = player["hand"] + self.deck
        player["hand"] = []
        self.event = "%s has left the game" % player["name"]
        active = self.active()
        if self.phase == "playing" and len(active) < 2:
            self.winner = active[0] if active else -1
            self.phase = "game_over"
            if active:
                self.event += ", %s wins!" % self.players[active[0]]["name"]
        elif self.phase == "playing" and self.turn == index:
            self.drawn = None
            self.turn = self.next_index()
        self.seq += 1

    def public_state(self):
        """Public part of the state (the same for all players)."""
        return {
            "seq": self.seq, "round": self.round, "turn": self.turn,
            "dir": self.direction, "color": self.color, "top": self.top,
            "deck": len(self.deck), "pending": self.pending,
            "pending_type": self.pending_type, "phase": self.phase,
            "winner": self.winner, "event": self.event,
            "counts": [len(p["hand"]) for p in self.players],
            "scores": [p["score"] for p in self.players],
            "flags": [bool(p["called"] and 1 <= len(p["hand"]) <= 2) for p in self.players],
            "active": [p["active"] for p in self.players],
            "stack": self.stack, "grace": self.grace, "rule": self.rule,
        }

    def bot_move(self, index):
        """Choose the move of a computer player: (action, card, color, call)."""
        hand = self.players[index]["hand"]
        candidates = [c for c in hand if self.playable(c)]
        if self.drawn is not None and self.rule != "any":
            candidates = [self.drawn] if self.drawn in candidates else []
        if not candidates:
            return ("pass" if self.drawn is not None else "draw"), None, "", False
        next_player = self.players[self.next_index()]
        danger = len(next_player["hand"]) <= 2

        def score(card):
            if danger and card[1] in "SRDF":
                return 100 + card_points(card)
            if card[0] == "w":
                return -50 - card_points(card)      # keep wild cards for later
            same_color = sum(1 for c in hand if c[0] == card[0])
            return same_color * 10 + card_points(card)
        card = max(candidates, key=score)
        counts = {}
        for c in hand:
            if c[0] in COLORS and c != card:
                counts[c[0]] = counts.get(c[0], 0) + 1
        chosen = max(counts, key=counts.get) if counts else self.rng.choice(COLORS)
        call = len(hand) == 2 and self.rng.random() < 0.9     # sometimes forget it
        return "play", card, chosen, call


# ----------------------------------------------------------------------------
# Game: one game buffer; role "host" (has the Table) or "client"
# ----------------------------------------------------------------------------

class Game(object):

    def __init__(self, role, server="", host_nick=""):
        self.role = role
        self.server = server
        self.host_nick = host_nick      # client: the host
        self.id = new_id()
        self.buffer = ""
        self.state = ""                 # lobby, invited, joined, playing
        self.table = None               # host only
        self.player_name = ""           # host: my name in a solo game
        self.official = False           # host: official rules (/weeno official)
        self.keys = {}                  # host: nick -> secret key of the player
        self.key = ""                   # client: my secret key (for nick changes)
        self.resync_times = {}          # host: nick -> time of the last resync
        self.invites = {}               # host: nick -> invited/accepted/declined
        self.bots = 0                   # host: computer players in the game
        self.seats = []                 # names of the players (seat order)
        self.kinds = []                 # host: local / bot / remote per seat
        self.me = 0                     # my seat
        self.view = None                # public state as I see it
        self.hand = []
        self.drawn = None
        self.cursor = 0
        self.choosing = None            # card index waiting for a color
        self.hand_layout = []           # (line, first card, cards, size) per row
        self.choose_cursor = 0
        self.call_next = False          # "weeno!" pressed before playing
        self.waiting = False            # client: action sent, waiting for the host
        self.message = ""
        self.events = []
        self.chat = []
        self.chat_times = {}
        self.timers = {}
        self.drawn_lines = 0
        self.peer_caps = {}             # nick -> capabilities
        self.peer_version = {}          # nick -> version
        self.peer_has_script = set()

    # --- buffer ---

    def open(self, switch=True):
        if not buffer_alive(self.buffer):
            self.buffer = weechat.buffer_search("python", SCRIPT_NAME) or \
                weechat.buffer_new(SCRIPT_NAME, "buffer_input_cb", "", "buffer_close_cb", "")
            weechat.buffer_set(self.buffer, "type", "free")
            weechat.buffer_set(self.buffer, "short_name", "weeno")
            weechat.buffer_set(self.buffer, "localvar_set_type", "weeno")
            weechat.buffer_set(self.buffer, "localvar_set_no_log", "1")
            keys = KEYS_NEW if version() >= 0x04000000 else KEYS_OLD
            for key, command in keys.items():
                weechat.buffer_set(self.buffer, "key_bind_" + key, command)
            self.drawn_lines = 0
        self.draw()
        if switch:
            weechat.buffer_set(self.buffer, "display", "1")

    def notify(self, priority="2"):
        if buffer_alive(self.buffer):
            weechat.buffer_set(self.buffer, "hotlist", priority)

    def set_message(self, text):
        self.message = text
        self.draw()

    def add_chat(self, name, text):
        self.chat.append((time.strftime("%H:%M"), name, text))
        del self.chat[:-MAX_CHAT_LINES]

    def add_event(self, text):
        if text and (not self.events or self.events[-1] != text):
            self.events.append(text)
            del self.events[:-20]

    # --- timers ---

    def set_timer(self, name, seconds, callback):
        self.cancel_timer(name)
        if seconds > 0:
            self.timers[name] = weechat.hook_timer(int(seconds * 1000), 0, 1, callback,
                                                   self.id)

    def cancel_timer(self, name=None):
        for key in [name] if name else list(self.timers):
            hook = self.timers.pop(key, None)
            if hook:
                weechat.unhook(hook)

    # --- my turn, my cards ---

    def my_turn(self):
        return bool(self.view) and self.view["phase"] == "playing" and \
            self.view["turn"] == self.me and not self.waiting

    def playable(self, card):
        if not self.my_turn():
            return False
        if self.drawn is not None and self.view.get("rule", "drawn") != "any" \
                and card != self.drawn:
            return False
        view = self.view
        return can_play(card, view["top"], view["color"], view["pending"],
                        view["pending_type"], view["stack"])

    # --- drawing ---

    def draw(self):
        if not buffer_alive(self.buffer):
            return
        lines = self.render()
        for y, line in enumerate(lines):
            weechat.prnt_y(self.buffer, y, line or " ")
        for y in range(self.drawn_lines - 1, len(lines) - 1, -1):
            weechat.prnt_y(self.buffer, y, "")
        self.drawn_lines = len(lines)
        self.update_title()

    def render(self):
        reset = weechat.color("reset")
        pad = " " * MARGIN
        lines = []
        view = self.view
        if not view:
            lines.append(pad + color("color_header") + "weeno" + reset)
            lines.append(" ")
            lines += self.render_lobby()
            lines.append(" ")
            lines.append(pad + color("color_status") + (self.message or self.status())
                         + reset)
            lines.append(pad + color("color_hint") + self.hint() + reset)
            lines += self.render_chat()
            return lines
        direction = "↻ clockwise" if view["dir"] > 0 else "↺ counter-clockwise"
        target = view.get("target", 0)
        lines.append(pad + color("color_header") + "weeno   round %d   %s   %s%s" % (
            view["round"], "target %d points" % target if target else "single round",
            direction, "   official rules" if view.get("official") else "") + reset)
        lines.append(" ")
        for i, name in enumerate(self.seats):
            turn = i == view["turn"] and view["phase"] == "playing"
            mark = "▶ " if turn else "  "
            who = name + (" (you)" if i == self.me else "")
            if not view["active"][i]:
                who += " (left)"
            text = "%s%-24s %2d card%s  %4d points" % (
                mark, who[:24], view["counts"][i], " " if view["counts"][i] == 1 else "s",
                view["scores"][i])
            if view["flags"][i]:
                text += "   WEENO!"
            lines.append(pad + (color("color_turn") if turn else "") + text + reset)
        lines.append(" ")
        size = self.card_size()
        top = card_lines(view["top"], True, view["color"], size)
        info = ["Deck: %d" % view["deck"],
                "Color: %s%s%s" % (color("color_" + COLOR_NAMES[view["color"]]),
                                   COLOR_NAMES[view["color"]], reset),
                ""]
        if view["pending"]:
            info[2] = "%s+%d to draw!%s" % (color("color_status"), view["pending"], reset)
        offset = (len(top) - len(info)) // 2
        for i, line in enumerate(top):
            text = info[i - offset] if 0 <= i - offset < len(info) else ""
            lines.append(pad + line + "   " + text)
        lines.append(" ")
        lines += self.render_hand(size, len(lines))
        lines.append(" ")
        lines.append(pad + color("color_status") + (self.message or self.status()) + reset)
        lines.append(pad + color("color_hint") + self.hint() + reset)
        for event in self.events[-3:]:
            lines.append(pad + color("color_hint") + "• " + reset + event)
        lines += self.render_chat()
        return lines

    def chat_size(self):
        """Width and height of the chat area of the window with the buffer."""
        window = weechat.window_search_with_buffer(self.buffer) if self.buffer else ""
        if not window:
            return 0, 0
        return (weechat.window_get_integer(window, "win_chat_width"),
                weechat.window_get_integer(window, "win_chat_height"))

    def per_row(self, size, width=None):
        if width is None:
            width = self.chat_size()[0]
        if width <= 0:
            width = 80
        return max(1, (width - MARGIN) // (SIZES[size][0] + 1))

    def card_size(self):
        """Size of the cards: option card_size, "auto" = the largest that fits."""
        size = opt("card_size")
        if size in SIZES:
            return size
        width, height = self.chat_size()
        cards = max(1, len(self.hand))
        for size in ("large", "medium", "small"):
            card_height = SIZES[size][1]
            rows = -(-cards // self.per_row(size, width))
            if height > 0:
                needed = (2 + len(self.seats) + 1 + card_height + 1 + rows * (card_height + 2)
                          + (2 if self.choosing is not None else 0) + 6
                          + (1 if opt_on("show_selection") else 0))
                if needed <= height:
                    return size
            elif rows <= 2:
                return size
        return "small"

    def render_hand(self, size, first_line):
        """The cards of the player (first_line: line of the buffer where it starts)."""
        reset = weechat.color("reset")
        pad = " " * MARGIN
        lines = []
        self.hand_layout = []
        if not self.hand:
            return [pad + "(no cards)"]
        if self.choosing is not None:
            boxes = []
            for i, c in enumerate(COLORS):
                mark = "\u25bc" if i == self.choose_cursor else " "
                boxes.append("%s %s%-7s%s" % (mark, color("color_" + COLOR_NAMES[c]),
                                              COLOR_NAMES[c], reset))
            lines.append(pad + "Choose a color:  " + "  ".join(boxes))
            lines.append(" ")
        width, height = SIZES[size]
        per_row = self.per_row(size)
        self.cursor = max(0, min(self.cursor, len(self.hand) - 1))
        for start in range(0, len(self.hand), per_row):
            row = self.hand[start:start + per_row]
            if self.my_turn():
                marker = " ".join(("\u25bc" if start + i == self.cursor else " ").center(width)
                                  for i in range(len(row)))
                lines.append(pad + color("color_turn") + marker.rstrip() + reset)
            else:
                lines.append(" ")
            self.hand_layout.append((first_line + len(lines), start, len(row), size))
            boxes = [card_lines(card, self.playable(card), "", size) for card in row]
            for sub in range(height):
                lines.append(pad + " ".join(box[sub] for box in boxes))
            numbers = " ".join(str(start + i + 1).center(width) for i in range(len(row)))
            lines.append(pad + color("color_hint") + numbers.rstrip() + reset)
        if opt_on("show_selection"):
            card = self.hand[self.cursor]
            name = "wild" if card[0] == "w" else COLOR_NAMES[card[0]]
            text = card_name(card)
            state = "" if self.playable(card) or not self.my_turn() else "  (can not be played now)"
            lines.append(pad + "\u25b2 %d: %s%s%s%s" % (
                self.cursor + 1, color("color_" + name), text, reset, state))
        return lines

    def render_lobby(self):
        pad = " " * MARGIN
        lines = []
        if self.role == "host":
            lines.append(pad + "Players:")
            lines.append(pad + "  %s (you, host)" % own_nick(self.server))
            for nick, status in self.invites.items():
                lines.append(pad + "  %s: %s" % (nick, status))
            taken = [own_nick(self.server)] + list(self.invites)
            for name in bot_names(self.bots, taken):
                lines.append(pad + "  %s (computer)" % name)
        elif self.seats:
            lines.append(pad + "Players: " + ", ".join(self.seats))
        return lines

    def render_chat(self):
        reset = weechat.color("reset")
        lines = []
        for when, name, text in self.chat[-3:]:
            lines.append("%s%s%s %s<%s>%s %s" % (" " * MARGIN, color("color_hint"), when,
                                                 color("color_header"), name, reset,
                                                 text))
        return lines

    def status(self):
        if self.state == "lobby":
            accepted = sum(1 for s in self.invites.values() if s == "accepted")
            return "Waiting for the players... (%d accepted) - s + Enter starts the game" \
                % accepted
        if self.state == "invited":
            return "%s invites you to play weeno! a + Enter = accept, d + Enter = decline" \
                % self.host_nick
        if self.state == "joined" and not self.view:
            return "Waiting for %s to start the game..." % self.host_nick
        view = self.view
        if not view:
            return ""
        if view["phase"] == "round_over":
            return "%s - next round soon%s" % (
                view["event"].split(", ")[-1],
                " (alt+n: now)" if self.role == "host" else "")
        if view["phase"] == "game_over":
            return "Game over - %s%s" % (
                self.seats[view["winner"]] + " wins!" if view["winner"] >= 0 else "",
                "  alt+n: new game" if self.role == "host" else "")
        if self.waiting:
            return "..."
        if self.late_call_possible():
            return "One card left: say weeno! now (alt+w), before the next move!"
        if self.choosing is not None:
            return "Choose a color: left/right + up (or r/y/g/b + Enter)"
        if self.my_turn():
            if view["pending"]:
                allowed = " or ".join("+2" if v == "D" else "+4" for v in
                                      stack_cards(view["pending_type"], view["stack"]))
                return "Your turn: play a %s or draw %d cards (down)" % (
                    allowed, view["pending"])
            if self.drawn is not None and self.view.get("rule") == "any":
                return "You have drawn: play a matching card (up) or pass (alt+p)"
            if self.drawn is not None:
                return "Play the drawn card (up) or pass (alt+p)"
            text = "Your turn"
            if len(self.hand) == 2 and self.view["flags"][self.me]:
                text += " - weeno! said, now play your card"
            elif len(self.hand) == 2:
                text += " - say weeno! (alt+w) before you play your next card!"
            return text
        return "%s is thinking..." % self.seats[view["turn"]]

    def hint(self):
        if self.view and self.view["phase"] == "playing":
            return ("left/right: card   up: play   down: draw   alt+p: pass   "
                    "alt+w: weeno!   q + Enter: leave")
        return "q + Enter: leave"

    def update_title(self):
        if not buffer_alive(self.buffer):
            return
        if self.role == "host" and any(k == "remote" for k in self.kinds):
            who = "host of %d players on %s" % (len(self.seats), self.server)
        elif self.role == "client":
            who = "game of %s on %s" % (self.host_nick, self.server)
        else:
            who = "solo"
        weechat.buffer_set(self.buffer, "title", "weeno %s | Key(input): %s" % (
            who, TITLE_KEYS))

    # --- actions of the local player ---

    def do_play(self, index=None, chosen="", call=None):
        if index is None:
            index = self.cursor
        if not self.view or not 0 <= index < len(self.hand):
            return
        if not self.my_turn():
            self.set_message("It is not your turn")
            return
        card = self.hand[index]
        if not self.playable(card):
            self.set_message("This card can not be played now")
            return
        if card[0] == "w" and chosen not in COLORS:
            self.choosing = index
            self.choose_cursor = 0
            self.message = ""
            self.draw()
            return
        self.choosing = None
        call = self.call_next if call is None else call
        self.call_next = False
        self.message = ""
        self.local_action("play", card, chosen, call)

    def do_draw(self):
        if self.my_turn():
            self.choosing = None
            self.local_action("draw")

    def do_pass(self):
        if self.my_turn():
            self.local_action("pass")

    def late_call_possible(self):
        """One card left, "weeno!" not said yet: may still say it (call_grace)."""
        view = self.view
        return bool(view) and view["phase"] == "playing" and len(self.hand) == 1 and \
            not view["flags"][self.me] and view.get("grace", True)

    def do_call(self):
        if self.my_turn() and len(self.hand) == 2:
            self.call_next = True
            self.local_action("call")
        elif self.late_call_possible():
            self.local_action("call")
        else:
            self.set_message("Say weeno! when you have 2 cards, before you play one")

    def local_action(self, action, card=None, chosen="", call=False):
        if self.role == "host":
            host_action(self.me, action, card, chosen, call)
            return
        # client: send to the host, update the hand at once
        args = [action.upper(), self.id, self.view["seq"]]
        if action == "play":
            args += [card, chosen or "-", 1 if call else 0]
            if card in self.hand:
                self.hand.remove(card)
            self.drawn = None
        if action != "call":
            self.waiting = True         # until the answer of the host
        send_ctcp(self.server, self.host_nick, *args)
        self.draw()


def get_game():
    return game


# ----------------------------------------------------------------------------
# host: actions, broadcast, computer players, timeouts
# ----------------------------------------------------------------------------

def remote_nicks(g):
    return [g.seats[i] for i, kind in enumerate(g.kinds)
            if kind == "remote" and g.table.players[i]["active"]]


def remote_index(g, nick):
    """Seat of an IRC player (never a computer player with the same name)."""
    for i, (name, kind) in enumerate(zip(g.seats, g.kinds)):
        if kind == "remote" and same_nick(name, nick):
            return i
    return -1


def invite_name(g, nick):
    """The nick as written in the invitations (or "" if not invited)."""
    return next((n for n in g.invites if same_nick(n, nick)), "")


msg_log = {}    # (server, nick) -> times of the last game messages


def message_allowed(server, nick):
    """Flood protection: at most MSG_LIMIT game messages per nick."""
    now = time.time()
    key = (server, nick.lower())
    times = [t for t in msg_log.get(key, []) if now - t < MSG_LIMIT[1]]
    if len(times) >= MSG_LIMIT[0]:
        msg_log[key] = times
        return False
    msg_log[key] = times + [now]
    if len(msg_log) > 200:
        for old in [k for k, v in msg_log.items() if not v or now - v[-1] > MSG_LIMIT[1]]:
            del msg_log[old]
    return True


def resync(g, index):
    """Send hand and state again to a player (at most every RESYNC_INTERVAL seconds)."""
    nick = g.seats[index]
    now = time.time()
    if now - g.resync_times.get(nick.lower(), 0) < RESYNC_INTERVAL:
        return False
    g.resync_times[nick.lower()] = now
    send_hand(g, index)
    send_ctcp(g.server, nick, *state_args(g))
    return True


def rename_remote(g, old, new):
    """Host: an IRC player has a new nick."""
    name = invite_name(g, old)
    if not name or not NAME_RE.match(new) or ":" in new:
        return
    g.invites = dict((new if n == name else n, s) for n, s in g.invites.items())
    if name in g.keys:
        g.keys[new] = g.keys.pop(name)
    for collection in (g.peer_has_script,):
        if name in collection:
            collection.discard(name)
            collection.add(new)
    g.add_event("%s is now known as %s" % (name, new))
    index = remote_index(g, name) if g.table else -1
    if index >= 0:
        g.seats[index] = new
        g.table.players[index]["name"] = new
        send_ctcp(g.server, [n for n in remote_nicks(g)], "RENAME", g.id, index, new)
        g.resync_times.pop(new.lower(), None)
        resync(g, index)
    g.draw()


def rename_host(g, new):
    """Host: my own nick has changed: tell the players (with their secret key)."""
    if g.table:
        g.seats[g.me] = new
        g.table.players[g.me]["name"] = new
    for nick, key in g.keys.items():
        if g.invites.get(nick) == "accepted":
            send_ctcp(g.server, nick, "RENAME", g.id, g.me, new, key)
    g.draw()


def nick_signal_cb(data, signal, signal_data):
    """Somebody changed his nick: the host, a player, or me."""
    server = signal.split(",")[0]
    g = game
    if not g or g.server != server or not g.state:
        return weechat.WEECHAT_RC_OK
    parsed = weechat.info_get_hashtable("irc_message_parse",
                                        {"message": signal_data, "server": server})
    old = parsed.get("nick", "")
    new = signal_data.split(" ")[-1].lstrip(":").strip()
    if not old or not new or not NAME_RE.match(new) or ":" in new:
        return weechat.WEECHAT_RC_OK
    me = own_nick(server)       # usually still the old nick (signal before the update)
    mine = same_nick(old, me) or same_nick(new, me)
    if g.role == "host":
        if mine:
            rename_host(g, new)
        else:
            rename_remote(g, old, new)
    elif mine:
        if g.key and g.state in ("joined", "playing"):
            send_ctcp(server, g.host_nick, "RENAME", g.id, old, g.key)
        if g.seats and 0 <= g.me < len(g.seats):
            g.seats[g.me] = new
        g.draw()
    elif same_nick(old, g.host_nick):
        g.host_nick = new
        g.seats = [new if same_nick(n, old) else n for n in g.seats]
        g.draw()
    return weechat.WEECHAT_RC_OK


def host_view(g):
    """The view of the host (seat 0) from the table."""
    view = g.table.public_state()
    view["target"] = g.table.target
    view["official"] = g.official
    g.view = view
    g.hand = list(g.table.players[g.me]["hand"])
    g.drawn = g.table.drawn if g.table.turn == g.me else None


def state_args(g):
    v = g.table.public_state()
    return ["STATE", g.id, v["seq"], v["round"], v["turn"], v["dir"], v["color"], v["top"],
            v["deck"], "%d%s" % (v["pending"], v["pending_type"]), v["phase"][0],
            v["winner"], g.table.target,
            STACK_MODES[g.table.stack] + ("g" if g.table.grace else "n")
            + DRAW_RULES[g.table.rule],
            ",".join(str(c) for c in v["counts"]), ",".join(str(s) for s in v["scores"]),
            "".join("1" if f else "0" for f in v["flags"]),
            "".join("1" if a else "0" for a in v["active"]), v["event"]]


def host_sync(g, grown=(), full=False):
    """After a change: show it, send it to the IRC players, plan the next move."""
    host_view(g)
    g.add_event(g.table.event)
    remote = remote_nicks(g)
    if remote:
        send_ctcp(g.server, remote, *state_args(g))
        for i, kind in enumerate(g.kinds):
            if kind == "remote" and g.table.players[i]["active"] and (full or i in grown):
                send_hand(g, i)
    g.draw()
    host_schedule(g)


def send_hand(g, index):
    table = g.table
    drawn = table.drawn if table.turn == index and table.drawn else "-"
    send_ctcp(g.server, g.seats[index], "HAND", g.id, table.seq,
              encode_hand(table.players[index]["hand"]), drawn)


def host_action(index, action, card=None, chosen="", call=False):
    """Run an action of a player on the table (host)."""
    g = game
    table = g.table
    if action == "play":
        ok, err, grown = table.play(index, card, chosen, call)
    elif action == "draw":
        ok, err, grown = table.draw(index)
    elif action == "pass":
        ok, err, grown = table.pass_turn(index)
    else:
        ok, err, grown = table.call(index)
    if not ok:
        if g.kinds[index] == "local":
            g.set_message(err)
        elif g.kinds[index] == "remote" and resync(g, index):
            send_ctcp(g.server, g.seats[index], "ERR", g.id, err)
        return False
    if g.kinds[index] == "local":
        g.message = ""
    host_sync(g, grown)
    return True


def host_schedule(g):
    """Plan the next automatic step: computer move, timeout, next round."""
    g.cancel_timer("bot")
    g.cancel_timer("turn")
    table = g.table
    if table.phase == "round_over":
        if float_opt("round_pause", 8) > 0:
            g.set_timer("round", float_opt("round_pause", 8), "next_round_cb")
        return
    if table.phase != "playing":
        return
    kind = g.kinds[table.turn]
    if kind == "bot":
        delay = max(0.3, float_opt("bot_delay", 1.2))
        remote = remote_nicks(g)
        if remote:
            # do not send faster than the anti-flood of WeeChat sends
            per_move = -(-len(remote) // max_targets(g.server)) + 1
            delay = max(delay, per_move * anti_flood_ms(g.server) / 1000.0)
        g.set_timer("bot", delay, "bot_timer_cb")
    elif remote_nicks(g) and int_opt("turn_timeout", 60) > 0:
        g.set_timer("turn", int_opt("turn_timeout", 60), "turn_timeout_cb")


OFFICIAL_RULES = (500, "off", True, "drawn")    # target, stacking, grace, draw rule


def table_rules(g):
    """Rules for a new table: the options, or the official rules (/weeno official)."""
    if g.official:
        return OFFICIAL_RULES
    return (max(0, int_opt("target_score", 500)), stack_mode(), opt_on("call_grace"),
            draw_rule())


def set_official(g, on, buffer=""):
    """/weeno official: official rules for this game (until the buffer is closed)."""
    if g.role != "host":
        error("only the host (%s) can change the rules" % g.host_nick, buffer)
        return
    g.official = on
    if g.table:
        t = g.table
        t.target, t.stack, t.grace, t.rule = table_rules(g)
        if t.drawn is not None and t.rule != "any" and t.phase == "playing" and \
                not t.playable(t.drawn):
            t.drawn = None                  # drawn card does not match: turn over
            t.turn = t.next_index()
        t.event = ("Official rules for this game: no stacking, after drawing only the "
                   "drawn card, 500 points" if on else
                   "House rules of the options for this game")
        t.seq += 1
        host_sync(g, full=True)
    else:
        g.set_message("Official rules: %s" % ("on" if on else "off"))


def host_start_game(g):
    """Seat the players and start the first round."""
    g.cancel_timer()
    name = own_nick(g.server) if g.server else ""
    players = [{"name": name or g.player_name or player_name(), "kind": "local"}]
    for nick, status in g.invites.items():
        if status == "accepted":
            players.append({"name": nick, "kind": "remote"})
    for name in bot_names(g.bots, [p["name"] for p in players]):
        players.append({"name": name, "kind": "bot"})
    players = players[:MAX_PLAYERS]
    if len(players) < 2:
        g.set_message("At least 2 players are needed")
        return
    declined = [n for n, s in g.invites.items() if s != "accepted"]
    if declined:
        send_ctcp(g.server, declined, "CANCEL", g.id)
    g.seats = [p["name"] for p in players]
    g.kinds = [p["kind"] for p in players]
    g.me = 0
    g.table = Table(players, *table_rules(g))
    g.state = "playing"
    g.events = []
    remote = remote_nicks(g)
    if remote:
        send_ctcp(g.server, remote, "START", g.id, len(g.seats),
                  *[("bot:" if k == "bot" else "") + n for n, k in zip(g.seats, g.kinds)])
    g.table.start_round()
    host_sync(g, full=True)


def next_round_cb(data, remaining_calls):
    g = game
    if g and g.id == data and g.role == "host" and g.table:
        g.timers.pop("round", None)
        if g.table.phase == "round_over":
            g.table.start_round()
            host_sync(g, full=True)
    return weechat.WEECHAT_RC_OK


def bot_timer_cb(data, remaining_calls):
    g = game
    if not (g and g.id == data and g.role == "host" and g.table):
        return weechat.WEECHAT_RC_OK
    g.timers.pop("bot", None)
    table = g.table
    if table.phase != "playing" or g.kinds[table.turn] != "bot":
        return weechat.WEECHAT_RC_OK
    action, card, chosen, call = table.bot_move(table.turn)
    host_action(table.turn, action, card, chosen, call)
    return weechat.WEECHAT_RC_OK


def turn_timeout_cb(data, remaining_calls):
    """A human player did not move: draw (or pass) for him."""
    g = game
    if not (g and g.id == data and g.role == "host" and g.table):
        return weechat.WEECHAT_RC_OK
    g.timers.pop("turn", None)
    table = g.table
    if table.phase != "playing":
        return weechat.WEECHAT_RC_OK
    index = table.turn
    name = table.players[index]["name"]
    if table.drawn is not None:
        host_action(index, "pass")
    else:
        host_action(index, "draw")
        if table.turn == index and table.drawn is not None:
            host_action(index, "pass")
    g.add_event("%s was too slow" % name)
    g.draw()
    return weechat.WEECHAT_RC_OK


def start_solo(bots, buffer=""):
    global game
    if game and game.state:
        leave_game()
    game = Game("host")
    game.player_name = player_name(buffer)
    game.bots = max(1, min(MAX_PLAYERS - 1, bots))
    game.open()
    host_start_game(game)


def leave_game():
    """The local player leaves the game (or closes the buffer)."""
    global game
    g = game
    if not g:
        return
    if g.role == "host":
        if g.table and remote_nicks(g):
            send_ctcp(g.server, remote_nicks(g), "END", g.id, "host left the game")
        elif g.state == "lobby":
            invited = [n for n, s in g.invites.items() if s in ("invited", "accepted")]
            send_ctcp(g.server, invited, "CANCEL", g.id)
    else:
        if g.state == "invited":
            send_ctcp(g.server, g.host_nick, "DECLINE", g.id)
        elif g.state in ("joined", "playing"):
            send_ctcp(g.server, g.host_nick, "LEAVE", g.id)
    g.cancel_timer()
    g.state = ""
    game = None


# ----------------------------------------------------------------------------
# IRC protocol (private CTCP "WEENO ...")
#   host -> nick:  INVITE <id> <protocol> <version> <caps>
#   nick -> host:  HELLO <id> <protocol> <version> <caps> (automatic answer)
#                  ACCEPT <id> / DECLINE <id> [busy|version]
#   host -> all:   LOBBY <id> <nick:status>... / CANCEL <id> / END <id> <reason>
#                  START <id> <n> <name>... (computer players: "bot:<name>")
#                  STATE <id> <seq> <round> <turn> <dir> <color> <top> <deck>
#                        <pending><type> <phase> <winner> <target> <stack>
#                        <counts> <scores> <flags> <active> <event text>
#                  CHAT <id> <seat> <text>
#                  RENAME <id> <seat> <new nick>
#   host -> one:   HAND <id> <seq> <cards> <drawn card>  (only his own cards)
#                  ERR <id> <text> / KEY <id> <key> (after ACCEPT, secret)
#                  RENAME <id> <seat> <new nick> <key> (the host has a new nick)
#   player -> host: PLAY <id> <seq> <card> <color> <call> / DRAW <id> <seq>
#                  PASS <id> <seq> / CALL <id> <seq> / SAY <id> <text> / LEAVE <id>
#                  RENAME <id> <old nick> <key> (I have a new nick)
# The public STATE goes with one PRIVMSG to several players (TARGMAX); a HAND
# only when cards were added to a hand (the player removes played cards himself).
# ----------------------------------------------------------------------------

def host_invite(server, nicks, bots):
    global game
    if game and game.role == "client" and game.state in ("joined", "playing"):
        error("you are playing in the game of %s" % game.host_nick)
        return
    if not (game and game.role == "host" and game.state == "lobby"):
        if game and game.state:
            leave_game()
        game = Game("host", server)
        game.state = "lobby"
    g = game
    g.server = server
    g.bots = max(0, min(MAX_PLAYERS - 1, bots if bots is not None else g.bots))
    new = []
    for nick in nicks:
        if same_nick(nick, own_nick(server)) or invite_name(g, nick):
            continue
        if 1 + len(g.invites) + g.bots >= MAX_PLAYERS:
            error("at most %d players" % MAX_PLAYERS)
            break
        g.invites[nick] = "invited"
        new.append(nick)
    g.open()
    if new:
        send_ctcp(server, new, "INVITE", g.id, PROTOCOL_VERSION, SCRIPT_VERSION,
                  ",".join(CAPABILITIES))
        g.set_timer("invite", int_opt("invite_timeout", 300), "invite_timeout_cb")
        if int_opt("hint_delay", 20) > 0:
            g.set_timer("hint", int_opt("hint_delay", 20), "hint_timer_cb")
    g.draw()


def host_lobby_update(g):
    accepted = [n for n, s in g.invites.items() if s == "accepted"]
    if accepted:
        send_ctcp(g.server, accepted, "LOBBY", g.id,
                  *["%s:%s" % (n, s) for n, s in g.invites.items()])
    if g.invites and all(s != "invited" for s in g.invites.values()):
        if accepted:
            host_start_game(g)          # everybody answered: start
        else:
            g.set_message("Nobody accepted - invite other players or start with "
                          "computer players: /weeno solo")
    else:
        g.draw()


def client_accept():
    g = game
    if not (g and g.role == "client" and g.state == "invited"):
        error("no invitation")
        return
    g.state = "joined"
    send_ctcp(g.server, g.host_nick, "ACCEPT", g.id)
    g.open()


def handle_host_ctcp(g, nick, cmd, words):
    """Messages of the players to the host."""
    if cmd == "RENAME" and len(words) > 3:
        # a player changed his nick (we did not see it): he proves it with his key
        old = invite_name(g, words[2])
        if old and g.keys.get(old) == words[3] and not invite_name(g, nick):
            rename_remote(g, old, nick)
        return
    nick = invite_name(g, nick)
    if not nick:
        return
    if cmd == "HELLO":
        g.peer_has_script.add(nick)
        g.peer_version[nick] = clean_token(words[3]) if len(words) > 3 else ""
        g.peer_caps[nick] = parse_caps(words[4]) if len(words) > 4 else []
        return
    if cmd in ("ACCEPT", "DECLINE") and g.state == "lobby" and g.invites[nick] == "invited":
        g.peer_has_script.add(nick)
        g.invites[nick] = "accepted" if cmd == "ACCEPT" else (
            "declined (%s)" % clean_token(words[2]) if len(words) > 2 else "declined")
        if cmd == "ACCEPT":
            g.keys[nick] = new_id()
            send_ctcp(g.server, nick, "KEY", g.id, g.keys[nick])
        if all(n in g.peer_has_script for n in g.invites):
            g.cancel_timer("hint")
        host_lobby_update(g)
        return
    index = remote_index(g, nick) if g.table else -1
    if index < 0 or not g.table.players[index]["active"]:
        return
    if cmd == "LEAVE":
        g.table.leave(index)
        host_sync(g)
        return
    if cmd == "SAY" and len(words) > 2:
        now = time.time()
        times = [t for t in g.chat_times.get(nick, []) if now - t < CHAT_LIMIT[1]]
        if len(times) >= CHAT_LIMIT[0]:
            return
        g.chat_times[nick] = times + [now]
        text = clean_text(" ".join(words[2:]))
        g.add_chat(nick, text)
        others = [n for n in remote_nicks(g) if n != nick]
        send_ctcp(g.server, others, "CHAT", g.id, index, text)
        g.draw()
        g.notify()
        return
    try:
        seq = int(words[2])
    except (IndexError, ValueError):
        return
    if seq != g.table.seq and cmd != "CALL":
        resync(g, index)                # out of date
        return
    if cmd == "PLAY" and len(words) > 5 and CARD_RE.match(words[3]):
        chosen = words[4] if words[4] in COLORS else ""
        host_action(index, "play", words[3], chosen, words[5] == "1")
    elif cmd in ("DRAW", "PASS", "CALL"):
        host_action(index, cmd.lower())


def handle_client_ctcp(g, nick, cmd, words):
    """Messages of the host to a player."""
    if cmd == "RENAME" and len(words) > 4 and g.key and words[4] == g.key \
            and same_nick(nick, words[3]) and NAME_RE.match(nick) and ":" not in nick:
        # the host changed his nick (we did not see it): he proves it with my key
        g.seats = [nick if same_nick(n, g.host_nick) else n for n in g.seats]
        g.host_nick = nick
        g.draw()
        return
    if not same_nick(nick, g.host_nick):
        return
    if cmd == "KEY" and len(words) > 2 and ID_RE.match(words[2]):
        g.key = words[2]
        return
    if cmd == "RENAME" and len(words) > 3:
        try:
            seat = int(words[2])
        except ValueError:
            return
        if 0 <= seat < len(g.seats) and NAME_RE.match(words[3]) and ":" not in words[3]:
            g.add_event("%s is now known as %s" % (g.seats[seat], words[3]))
            g.seats[seat] = words[3]
            g.draw()
        return
    if cmd == "CANCEL":
        g.state = ""
        g.cancel_timer()
        g.set_message("%s cancelled the game" % nick)
        return
    if cmd == "END":
        g.state = ""
        g.set_message("Game over: %s (%s)" % (nick, clean_text(" ".join(words[2:]))))
        g.notify()
        return
    if cmd == "LOBBY":
        g.seats = [clean_text(w.split(":")[0]) for w in words[2:2 + MAX_PLAYERS]]
        g.draw()
        return
    if cmd == "ERR":
        g.waiting = False
        g.set_message(clean_text(" ".join(words[2:])))
        return
    if cmd == "START" and len(words) > 3:
        try:
            count = int(words[2])
        except ValueError:
            return
        names = words[3:3 + count]
        if not 2 <= count <= MAX_PLAYERS or len(names) != count or \
                not all(NAME_RE.match(n) for n in names):
            return
        me = own_nick(g.server)
        seats = [n[4:] if n.startswith("bot:") else n for n in names]
        mine = [i for i, n in enumerate(names) if same_nick(n, me)]
        if not mine:
            return
        g.seats, g.me = seats, mine[0]
        g.state = "playing"
        g.events = []
        g.open(switch=False)
        g.notify("3")
        return
    if cmd == "CHAT" and len(words) > 3:
        try:
            seat = int(words[2])
        except ValueError:
            return
        if 0 <= seat < len(g.seats):
            g.add_chat(g.seats[seat], clean_text(" ".join(words[3:])))
            g.draw()
            g.notify()
        return
    if cmd == "HAND" and len(words) > 4 and g.seats:
        hand = decode_hand(words[3])
        if hand is None:
            return
        g.hand = hand
        g.drawn = words[4] if CARD_RE.match(words[4]) and words[4] in hand else None
        g.waiting = False
        g.draw()
        return
    if cmd == "STATE" and len(words) > 17 and g.seats:
        parse_state(g, words)


def parse_state(g, words):
    """STATE <id> <seq> <round> <turn> <dir> <color> <top> <deck> <pending> <phase>
    <winner> <target> <stack> <counts> <scores> <flags> <active> <event>"""
    n = len(g.seats)
    try:
        seq, rnd, turn, direction = int(words[2]), int(words[3]), int(words[4]), int(words[5])
        col, top, deck = words[6], words[7], int(words[8])
        match = re.match(r"^(\d+)([DF]?)$", words[9])
        phase = {"p": "playing", "r": "round_over", "g": "game_over"}[words[10]]
        winner, target = int(words[11]), int(words[12])
        stack = {code: mode for mode, code in STACK_MODES.items()}.get(words[13][:1], "off")
        grace = words[13][1:2] == "g"
        rule = {code: r for r, code in DRAW_RULES.items()}.get(words[13][2:3], "drawn")
        counts = [int(c) for c in words[14].split(",")]
        scores = [int(s) for s in words[15].split(",")]
        flags = [c == "1" for c in words[16]]
        active = [c == "1" for c in words[17]]
    except (ValueError, KeyError, IndexError):
        return
    if not match or col not in COLORS or not CARD_RE.match(top) or \
            not 0 <= turn < n or direction not in (1, -1) or not -1 <= winner < n or \
            not (len(counts) == len(scores) == len(flags) == len(active) == n):
        return
    if g.view and seq < g.view["seq"]:
        return                          # old state
    g.view = {"seq": seq, "round": rnd, "turn": turn, "dir": direction, "color": col,
              "top": top, "deck": deck, "pending": int(match.group(1)),
              "pending_type": match.group(2), "phase": phase, "winner": winner,
              "target": target, "stack": stack, "grace": grace,
              "rule": rule, "official": (target, stack, grace, rule) == OFFICIAL_RULES,
              "counts": counts, "scores": scores,
              "flags": flags, "active": active,
              "event": clean_text(" ".join(words[18:]))}
    g.waiting = False
    if turn != g.me:
        g.drawn = None
        g.choosing = None
    g.add_event(g.view["event"])
    if turn == g.me and phase == "playing":
        g.notify()
    g.draw()


def handle_ctcp(server, nick, words):
    global game
    cmd = words[0].upper() if words else ""
    if len(words) < 2 or not ID_RE.match(words[1]):
        return
    game_id = words[1]
    if cmd == "INVITE":
        if not invite_allowed(server, nick):
            return
        send_ctcp(server, nick, "HELLO", game_id, PROTOCOL_VERSION, SCRIPT_VERSION,
                  ",".join(CAPABILITIES))
        protocol = clean_token(words[2]) if len(words) > 2 else ""
        peer_version = clean_token(words[3]) if len(words) > 3 else ""
        if protocol != PROTOCOL_VERSION:
            send_ctcp(server, nick, "DECLINE", game_id, "version")
            notice(server, nick, "%s invited you to weeno, but uses weeno %s (protocol %s), "
                   "incompatible with your %s (protocol %s): /script update"
                   % (nick, peer_version or "?", protocol or "?", SCRIPT_VERSION,
                      PROTOCOL_VERSION))
            return
        if game and game.state in ("lobby", "joined", "playing") or \
                (game and game.state == "invited" and not same_nick(game.host_nick, nick)):
            send_ctcp(server, nick, "DECLINE", game_id, "busy")
            return
        game = Game("client", server, nick)
        game.id = game_id
        game.state = "invited"
        game.open(switch=False)
        game.notify("3")
        notice(server, nick, "%s invites you to play weeno (cards): /weeno accept %s  "
               "(or: /weeno decline)" % (nick, nick), exclude=game.buffer)
        return
    g = game
    if not g or g.server != server or g.id != game_id:
        return
    if not message_allowed(server, nick):
        return
    if g.role == "host":
        handle_host_ctcp(g, nick, cmd, words)
    else:
        handle_client_ctcp(g, nick, cmd, words)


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
    me = own_nick(server)
    if not nick or not any(same_nick(t, me) for t in target.split(",")):
        return ""
    handle_ctcp(server, nick, text[1:-1].split()[1:])
    return ""


def quit_signal_cb(data, signal, signal_data):
    """A player (or the host) has quit IRC."""
    server = signal.split(",")[0]
    parsed = weechat.info_get_hashtable("irc_message_parse",
                                        {"message": signal_data, "server": server})
    nick = parsed.get("nick", "")
    g = game
    if not g or g.server != server or not nick:
        return weechat.WEECHAT_RC_OK
    if g.role == "client" and same_nick(nick, g.host_nick):
        g.state = ""
        g.set_message("%s (the host) has quit IRC - game over" % nick)
    elif g.role == "host" and g.table and remote_index(g, nick) >= 0:
        g.table.leave(remote_index(g, nick))
        host_sync(g)
    elif g.role == "host" and g.state == "lobby" and invite_name(g, nick):
        g.invites[invite_name(g, nick)] = "quit"
        host_lobby_update(g)
    return weechat.WEECHAT_RC_OK


# ----------------------------------------------------------------------------
# timers of the lobby
# ----------------------------------------------------------------------------

def hint_timer_cb(data, remaining_calls):
    g = game
    if not (g and g.id == data and g.role == "host" and g.state == "lobby"):
        return weechat.WEECHAT_RC_OK
    g.timers.pop("hint", None)
    for nick, status in g.invites.items():
        key = (g.server, nick.lower())
        if status == "invited" and nick not in g.peer_has_script and key not in hinted:
            hinted.add(key)
            text = weechat.string_eval_expression(
                opt("hint_message"), {},
                {"me": own_nick(g.server), "nick": nick, "server": g.server}, {})
            weechat.command(server_buffer(g.server) or "",
                            "/msg -server %s %s %s" % (g.server, nick, text))
            g.add_event("No answer from %s - sent how to install weeno" % nick)
    g.draw()
    return weechat.WEECHAT_RC_OK


def invite_timeout_cb(data, remaining_calls):
    g = game
    if not (g and g.id == data and g.role == "host" and g.state == "lobby"):
        return weechat.WEECHAT_RC_OK
    g.timers.pop("invite", None)
    late = [n for n, s in g.invites.items() if s == "invited"]
    for nick in late:
        g.invites[nick] = "no answer"
    if late:
        send_ctcp(g.server, late, "CANCEL", g.id)
    host_lobby_update(g)
    return weechat.WEECHAT_RC_OK


# ----------------------------------------------------------------------------
# buffer callbacks and command
# ----------------------------------------------------------------------------

def buffer_input_cb(data, buffer, input_data):
    g = game
    text = input_data.strip().lower()
    if text in ("q", "quit", "leave"):
        weechat.buffer_close(buffer)
        return weechat.WEECHAT_RC_OK
    if text in ("+", "-"):
        set_card_size(text, buffer)
        return weechat.WEECHAT_RC_OK
    if not g:
        return weechat.WEECHAT_RC_OK
    if g.state == "invited":
        if text in ("a", "accept"):
            client_accept()
        elif text in ("d", "decline"):
            leave_game()
            weechat.buffer_close(buffer)
        return weechat.WEECHAT_RC_OK
    if g.state == "lobby" and text in ("s", "start"):
        host_start_game(g)
        return weechat.WEECHAT_RC_OK
    if g.choosing is not None and text in ("r", "y", "g", "b", "red", "yellow", "green",
                                           "blue"):
        g.do_play(g.choosing, text[0])
    elif text.isdigit():
        g.cursor = int(text) - 1
        g.do_play(int(text) - 1)
    elif text in ("d", "draw"):
        g.do_draw()
    elif text in ("p", "pass"):
        g.do_pass()
    elif text in ("w", "weeno", "weeno!"):
        g.do_call()
    else:
        g.set_message("Unknown input - chat: /weeno say <text>")
    return weechat.WEECHAT_RC_OK


def buffer_close_cb(data, buffer):
    if not runtime["unloading"]:
        leave_game()
    return weechat.WEECHAT_RC_OK


def mouse_cb(data, signal, hashtable):
    """Click on a card of the hand: play it."""
    g = game
    if not g or not g.view:
        return weechat.WEECHAT_RC_OK
    try:
        x = int(hashtable.get("_chat_line_x", "-1"))
        y = int(hashtable.get("_chat_line_y", "-1"))
    except ValueError:
        return weechat.WEECHAT_RC_OK
    for first, start, count, size in g.hand_layout:
        width, height = SIZES[size]
        if first <= y < first + height and x >= MARGIN:
            col, inside = divmod(x - MARGIN, width + 1)
            if col < count and inside < width:
                g.cursor = start + col
                g.do_play(start + col)
            break
    return weechat.WEECHAT_RC_OK


def set_card_size(value, buffer=""):
    """/weeno size: small, medium, large, auto, + (larger) or - (smaller)."""
    if value in ("+", "-"):
        sizes = ["small", "medium", "large"]
        current = opt("card_size")
        if current not in sizes:
            current = game.card_size() if game else "medium"
        index = sizes.index(current)
        value = sizes[min(2, index + 1) if value == "+" else max(0, index - 1)]
    if value not in SIZE_ORDER:
        error("size must be one of: %s, + or -" % ", ".join(SIZE_ORDER), buffer)
        return
    weechat.config_set_plugin("card_size", value)
    if game:
        game.set_message("Card size: %s" % value)


def config_cb(data, option, value):
    if game:
        game.draw()
    return weechat.WEECHAT_RC_OK


def sigwinch_cb(data, signal, signal_data):
    if game and opt("card_size") == "auto":
        game.draw()
    return weechat.WEECHAT_RC_OK


def cmd_weeno(data, buffer, args):
    argv = args.split()
    sub = argv[0].lower() if argv else "solo"
    g = game
    if sub == "solo":
        bots = int_opt("bots", 3)
        if len(argv) > 1 and argv[1].isdigit():
            bots = int(argv[1])
        start_solo(bots, buffer)
    elif sub == "invite":
        server = weechat.buffer_get_string(buffer, "localvar_server")
        bots = None
        nicks = []
        i = 1
        while i < len(argv):
            if argv[i] == "-server" and i + 1 < len(argv):
                server = argv[i + 1]
                i += 2
            elif argv[i] == "-bots" and i + 1 < len(argv) and argv[i + 1].isdigit():
                bots = int(argv[i + 1])
                i += 2
            else:
                nicks.append(argv[i])
                i += 1
        if not nicks:
            error("/weeno invite <nick> [<nick>...] [-bots <n>] [-server <server>]")
            return weechat.WEECHAT_RC_ERROR
        if not server or not own_nick(server):
            error("not connected to an IRC server (use -server <server>)")
            return weechat.WEECHAT_RC_ERROR
        host_invite(server, nicks, bots)
    elif sub == "start":
        if g and g.role == "host" and g.state == "lobby":
            host_start_game(g)
        else:
            error("no game to start (invite players first)")
    elif sub == "accept":
        client_accept()
    elif sub == "decline":
        if g and g.state == "invited":
            leave_game()
            if g.buffer:
                weechat.buffer_close(g.buffer)
    elif sub == "leave":
        if g and g.buffer:
            weechat.buffer_close(g.buffer)
    elif sub == "official":
        if not g:
            error("no game - start one first, then: /weeno official", buffer)
        else:
            set_official(g, not (len(argv) > 1 and argv[1].lower() == "off"), buffer)
    elif sub == "size":
        set_card_size(argv[1].lower() if len(argv) > 1 else "+", buffer)
    elif sub == "say":
        text = args.split(None, 1)[1] if len(argv) > 1 else ""
        text = text.strip()
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
            text = text[1:-1]
        text = clean_text(text)
        if not g or not text:
            return weechat.WEECHAT_RC_OK
        if g.role == "client" and g.state in ("joined", "playing"):
            send_ctcp(g.server, g.host_nick, "SAY", g.id, text)
            g.add_chat(own_nick(g.server), text)
        elif g.role == "host" and g.table and remote_nicks(g):
            send_ctcp(g.server, remote_nicks(g), "CHAT", g.id, g.me, text)
            g.add_chat(g.seats[g.me], text)
        else:
            g.message = "Nobody to chat with"
        g.draw()
    elif g and sub in ("left", "right", "play", "draw", "pass", "call", "next"):
        if sub == "left":
            if g.choosing is not None:
                g.choose_cursor = (g.choose_cursor - 1) % 4
            else:
                g.cursor = max(0, g.cursor - 1)
            g.draw()
        elif sub == "right":
            if g.choosing is not None:
                g.choose_cursor = (g.choose_cursor + 1) % 4
            else:
                g.cursor = min(len(g.hand) - 1, g.cursor + 1)
            g.draw()
        elif sub == "play":
            if g.choosing is not None:
                g.do_play(g.choosing, COLORS[g.choose_cursor])
            elif len(argv) > 1 and argv[1].isdigit():
                chosen = argv[2][0].lower() if len(argv) > 2 else ""
                g.do_play(int(argv[1]) - 1, chosen)
            else:
                g.do_play()
        elif sub == "draw":
            g.do_draw()
        elif sub == "pass":
            g.do_pass()
        elif sub == "call":
            g.do_call()
        elif sub == "next" and g.role == "host" and g.table:
            if g.table.phase == "round_over":
                g.cancel_timer("round")
                g.table.start_round()
                host_sync(g, full=True)
            elif g.table.phase == "game_over":
                players = [{"name": n, "kind": k} for n, k, p in
                           zip(g.seats, g.kinds, g.table.players) if p["active"]]
                g.seats = [p["name"] for p in players]
                g.kinds = [p["kind"] for p in players]
                if len(players) < 2:
                    g.set_message("Not enough players for a new game")
                    return weechat.WEECHAT_RC_OK
                g.table = Table(players, *table_rules(g))
                remote = remote_nicks(g)
                if remote:
                    send_ctcp(g.server, remote, "START", g.id, len(g.seats),
                              *[("bot:" if k == "bot" else "") + n
                                for n, k in zip(g.seats, g.kinds)])
                g.table.start_round()
                host_sync(g, full=True)
    elif g and g.buffer:
        weechat.buffer_set(g.buffer, "display", "1")
    else:
        weechat.command(buffer, "/help %s" % SCRIPT_NAME)
    return weechat.WEECHAT_RC_OK


def unload_cb():
    leave_game()
    runtime["unloading"] = True
    weechat.key_unbind("mouse", MOUSE_KEY)
    return weechat.WEECHAT_RC_OK


HELP = """\
    solo: play against computer players (default: option bots, max 5)
  invite: invite nicks to a game (up to 6 players with you and the computer
          players of -bots); you are the host: your script shuffles, deals and
          checks the moves; the game starts when everybody has answered, or
          with /weeno start (s + Enter in the buffer)
  accept: accept an invitation (in the buffer: a + Enter)
 decline: decline an invitation (in the buffer: d + Enter)
   start: start the game now (host, with the players who accepted)
   leave: leave the game (q + Enter)
official: official rules for the current game, until the buffer is closed:
          no stacking, after drawing only the drawn card, 500 points ("off":
          back to the rules of the options; host only)
    size: size of the cards: small, medium, large or auto (the largest that
          fits into the window); without argument: one size larger
          (in the buffer: + and - + Enter)
     say: chat with the other players (only shown in the weeno buffer)
    play/draw/pass/call/next/left/right: actions (for key bindings)

Rules: play a card of the same color or the same value, or a wild card.
  skip: the next player is skipped        reverse: change the direction
  +2: the next player draws 2 cards and is skipped
  wild: choose the color                  wild +4: choose the color, the next
                                          player draws 4 and is skipped
If you can not (or do not want to) play, draw a card (down). Then you can
play a matching card or pass (alt+p); if no card matches, your turn is over.
Which cards you can play after drawing: option draw_rule (any card of your
hand, only the drawn card, or draw until a card matches). Say "weeno!" (alt+w) when you have
2 cards, before you play the second-to-last one - else you draw 2 cards.
If you forgot it, you can still say it (alt+w) until the next player moves
(option call_grace, the host decides).
The first player without cards wins the round and gets the points of the
cards of the others (numbers: their value, skip/reverse/+2: 20, wild: 50).
Stacking (option stack_draws, the host decides): the next player can answer
a +2/+4 with another draw card, and the first one who can not draws the sum.
  off: no stacking (official rule)   plus2: +2 on +2 (default)
  same: +2 on +2, +4 on +4           all: +2 and +4 on each other

Keys in the buffer:
  left / right     choose a card            up      play the card
  down             draw a card              alt+p   pass (after drawing)
  alt+w            say "weeno!"             alt+n   next round / new game (host)
  mouse click      play the clicked card    1-99 + Enter: play card number
  wild cards: choose the color with left/right + up, or r/y/g/b + Enter
  + / - + Enter    larger / smaller cards

Cards you can play now are filled with their color (option card_style), the
others only have a gray frame. Below the cards, the selected card is shown in
words, e.g. "3: yellow skip" (option show_selection). Symbols: option card_labels.

In games with IRC players, the host's script shuffles and deals, like the
dealer at a real card table: it knows all cards, but shows each player only
his own cards. All IRC messages are private CTCP messages
"WEENO" (not displayed); invitations are only taken from nicks in option
allow_invites, at most invite_limit per minute. Only messages from the players
of your game are used, at most 40 in 10 seconds per nick; everything from the
network is checked (cards, numbers, names) and cleaned of control characters.
If a player changes his nick, the game goes on: he proves it with a secret
key that only he and the host know.

Examples:
  play against 3 computer players:
    /weeno
  official rules for this game only:
    /weeno official
  your name in solo games:
    /set plugins.var.python.weeno.player_name Nils
  own names for the computer players:
    /set plugins.var.python.weeno.bot_names "Anna,Ben,Carla,Dirk,Emma,Fritz"
  play against 5 computer players:
    /weeno solo 5
  invite two friends and add one computer player:
    /weeno invite FlashCode nils_2 -bots 1
  start without waiting for everybody:
    /weeno start
  chat:
    /weeno say good luck!
  play card number 3, a wild card as green:
    /weeno play 3 green
  large cards:
    /weeno size large
  cards without UTF-8 symbols:
    /set plugins.var.python.weeno.card_labels "S R +2 W +4"
  stacking: +2 on +2 and +4 on +4:
    /set plugins.var.python.weeno.stack_draws same
"""


if __name__ == "__main__" and IMPORT_OK:
    if weechat.register(SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION, SCRIPT_LICENSE,
                        SCRIPT_DESC, "unload_cb", ""):
        for option, (default, desc) in SETTINGS.items():
            if not weechat.config_is_set_plugin(option):
                weechat.config_set_plugin(option, default)
            weechat.config_set_desc_plugin(option, "%s (default: \"%s\")" % (desc, default))
        if opt("bot_names").replace(" ", "") == OLD_BOT_NAMES:    # old default
            weechat.config_set_plugin("bot_names", ",".join(BOT_NAMES))
        if opt("stack_draws").lower() == "on":         # was on/off up to 0.2
            weechat.config_set_plugin("stack_draws", "plus2")
        weechat.hook_command(
            SCRIPT_NAME, SCRIPT_DESC,
            "[solo [<bots>]] || invite <nick> [<nick>...] [-bots <n>] [-server <server>]"
            " || start || accept || decline || leave || official [on|off]"
            " || size [small|medium|large|auto]"
            " || say <text>"
            " || play [<number> [<color>]] || draw || pass || call || next",
            HELP,
            "solo 1|2|3|4|5 || invite %(nicks)|-bots|-server %* || start || accept"
            " || decline || leave || official on|off || size small|medium|large|auto"
            " || say || play || draw || pass || call || next",
            "cmd_weeno", "")
        weechat.hook_modifier("irc_in2_privmsg", "privmsg_modifier_cb", "")
        weechat.hook_signal("*,irc_in2_quit", "quit_signal_cb", "")
        weechat.hook_signal("*,irc_in2_nick", "nick_signal_cb", "")
        weechat.hook_hsignal("weeno_mouse", "mouse_cb", "")
        weechat.hook_config("plugins.var.python.%s.*" % SCRIPT_NAME, "config_cb", "")
        weechat.hook_signal("signal_sigwinch", "sigwinch_cb", "")
        weechat.key_bind("mouse", {MOUSE_KEY: MOUSE_CMD})
