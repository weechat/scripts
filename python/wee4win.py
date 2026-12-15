# SPDX-FileCopyrightText: 2026 nils_2 <weechatter@arcor.de>
# SPDX-License-Identifier: GPL-3.0-or-later

# wee4win.py - four in a row game for WeeChat
#
# Play against other WeeChat users on IRC, against the computer or with two
# players at one keyboard.
#
#   * the board is drawn in its own buffer, with an optional animation of the
#     falling piece; all colors and piece characters are configurable
#   * IRC games: moves are sent as CTCP "WEE4WIN" messages in private, they
#     are not displayed in your buffers; if the invited nick does not answer
#     (script not installed), a short message explains how to install it
#   * computer opponent (3 levels) runs in a forked process via
#     hook_process("func:..."), so WeeChat is never blocked

from __future__ import print_function

import fnmatch
import os
import random
import re
import time

try:
    import weechat
    IMPORT_OK = True
except ImportError:
    print("This script must be run under WeeChat: https://weechat.org/")
    IMPORT_OK = False

SCRIPT_NAME = "wee4win"
SCRIPT_AUTHOR = "nils_2 <weechatter@arcor.de>"
SCRIPT_VERSION = "1.6"
SCRIPT_LICENSE = "GPL3"
SCRIPT_DESC = "Four in a row: play against IRC users, the computer or locally"

PROTOCOL = "WEE4WIN"
PROTOCOL_VERSION = "1"
# features of this version, sent in INVITE and HELLO; new optional features
# are added here (the protocol version only changes for incompatible changes)
CAPABILITIES = ["size", "hint", "chat"]
MAX_CHAT = 300                # max length of a chat message
MIN_SIZE, MAX_SIZE = 4, 9     # rows/columns (max 9: input 1-9 + Enter)
ID_RE = re.compile(r"^[A-Za-z0-9]{1,16}$")

SETTINGS = {
    "color_me": ("lightred", "color of your pieces"),
    "color_opponent": ("yellow", "color of the opponent's pieces "
                       "(in local games: player 2)"),
    "color_board": ("blue", "color of the board"),
    "color_numbers": ("darkgray", "color of the column numbers"),
    "color_win": ("white,green", "color of the four winning pieces"),
    "color_cursor": ("piece", "color of the column marker above the board (your turn): "
                     "a WeeChat color, or \"piece\" for the color of the pieces of the "
                     "player whose turn it is"),
    "color_header": ("lightcyan", "color of the header (players and score)"),
    "color_status": ("yellow", "color of the status line"),
    "color_hint": ("darkgray", "color of the key hints in the buffer"),
    "rows": ("6", "number of rows of the board (4-9); in IRC games the board "
             "of the inviting player is used"),
    "columns": ("7", "number of columns of the board (4-9); in IRC games the board "
                "of the inviting player is used"),
    "size": ("1", "display size of the board: 1 (small), 2 (medium), 3 (large), "
             "4 (extra large) or "
             "auto (biggest size that fits the window; with relay clients like "
             "weechat-android use a fixed size)"),
    "shape": ("round", "pieces in display size 2 to 4: round (half blocks) or block "
              "(option piece repeated)"),
    "piece": ("●", "character for a piece (e.g. \"O\" for ASCII terminals)"),
    "empty": ("·", "character for an empty field"),
    "marker_size": ("auto", "size of the column marker: auto (grows with the display "
                    "size) or small (option marker, one character)"),
    "marker": ("▼", "character for the column marker (display size 1, or "
               "marker_size small)"),
    "animation": ("on", "animate the falling piece"),
    "animation_speed": ("60", "animation: milliseconds per row"),
    "level": ("medium", "default level of the computer: easy, medium, hard"),
    "hint_time": ("2", "seconds the engine thinks for a hint or for mind reading"),
    "hint_marker": ("\u2605", "character marking the hint column"),
    "mind_marker": ("\u25c6", "character marking the column the opponent wants to play "
                    "(mind reading)"),
    "color_hint_marker": ("yellow", "color of the hint marker"),
    "think_time": ("3", "seconds the computer thinks per move on level hard"),
    "ai_timeout": ("60", "seconds after which the computer plays a random move"),
    "invite_timeout": ("300", "seconds after which an unanswered invitation "
                       "is cancelled"),
    "hint_delay": ("20", "seconds to wait for an answer of the invited nick "
                   "before sending the install hint (0 = never send it)"),
    "hint_message": ("${me} invites you to play wee4win (four in a row) in WeeChat. "
                     "To play, install the script: /script install wee4win.py "
                     "-- then: /wee4win accept ${me}",
                     "message sent once to an invited nick who does not have the "
                     "script (evaluated, variables: ${me}, ${nick}, ${server})"),
    "allow_invites": ("*", "who may invite you: \"*\" = everybody, empty = nobody "
                      "(invitations are ignored without an answer), or a comma separated "
                      "list of nicks, wildcard * allowed"),
    "invite_limit": ("5", "max invitations per minute from all nicks together; more are "
                     "ignored (protection against invitation floods)"),
    "auto_accept": ("", "accept invitations and rematch offers automatically: empty = "
                    "never, \"*\" = from everybody, or a comma separated list of "
                    "nicks, wildcard * allowed (e.g. \"FlashCode,nils*\"); careful: "
                    "with \"*\" everybody can start a game with you at any time, "
                    "better use a list of nicks"),
    "auto_accept_switch": ("on", "switch to the game buffer when an invitation was "
                           "accepted automatically (off: open it in the background "
                           "and add it to the hotlist)"),
    "chat_lines": ("5", "number of chat lines shown below the board (0 = none)"),
    "color_chat_time": ("darkgray", "color of the time of chat lines"),
    "color_chat_text": ("default", "color of the text of chat lines"),
    "computer_talk": ("on", "the computer comments the game"),
    "player_name": ("", "your name in the comments of the computer (empty: your IRC "
                    "nick of the buffer where the game was started)"),
    "auto_hotlist": ("on", "add the game buffer to the hotlist on invitations "
                     "and opponent moves"),
}

# level: (max depth, probability of a random move, thinking time in seconds;
#         None = option think_time)
LEVELS = {"easy": (2, 0.2, 1.0), "medium": (10, 0.0, 1.0), "hard": (64, 0.0, None)}

KEYS_NEW = {"left": "/wee4win left", "right": "/wee4win right",
            "down": "/wee4win drop", "meta-r": "/wee4win rematch",
            "meta-h": "/wee4win hint", "meta-u": "/wee4win undo"}
KEYS_OLD = {"meta2-D": "/wee4win left", "meta2-C": "/wee4win right",
            "meta2-B": "/wee4win drop", "meta-r": "/wee4win rematch",
            "meta-h": "/wee4win hint", "meta-u": "/wee4win undo"}
MOUSE_KEY = "@chat(python.wee4win.*):button1"
MOUSE_CMD = "hsignal:wee4win_mouse"

TITLE_KEYS = ("left/right=choose column, down=drop piece, 1-9+enter=drop in column, "
              "click=drop, alt+r=rematch, a+enter=accept, d+enter=decline, "
              "+/-+enter=display size, q+enter=close, "
              "cheats: alt+h=hint (visible to IRC opponents), alt+u=undo, "
              "m+enter=mind reading (not in IRC games), "
              "/wee4win say text=chat, "
              "/help wee4win=help")

# board layout in the buffer: header, empty line, marker, numbers, rows...
MARGIN = 2

# column marker for display size 2 to 4 (option marker_size): two lines,
# as wide as a piece
MARKER_SHAPES = {
    # size 2: ███ / ▀
    2: ["\u2588\u2588\u2588", " \u2580 "],
    # size 3: █████ / ▀█▀
    3: ["\u2588\u2588\u2588\u2588\u2588", " \u2580\u2588\u2580 "],
    # size 4: ▀█████▀ / ▀█▀
    4: ["\u2580\u2588\u2588\u2588\u2588\u2588\u2580", "  \u2580\u2588\u2580  "],
}

# round pieces made of half blocks for display size 2 to 4 (option shape)
MAX_DISPLAY = 4
SHAPES = {
    # size 2:  ▄█▄ / ▀█▀
    2: ["\u2584\u2588\u2584",
        "\u2580\u2588\u2580"],
    # size 3:  ▄▄▄ / █████ / ▀▀▀
    3: [" \u2584\u2584\u2584 ",
        "\u2588\u2588\u2588\u2588\u2588",
        " \u2580\u2580\u2580 "],
    # size 4:  ▄▄▄ / ▄█████▄ / ▀█████▀ / ▀▀▀
    4: ["  \u2584\u2584\u2584  ",
        "\u2584\u2588\u2588\u2588\u2588\u2588\u2584",
        "\u2580\u2588\u2588\u2588\u2588\u2588\u2580",
        "  \u2580\u2580\u2580  "],
}
Y_HEADER, Y_MARKER, Y_NUMBERS, Y_ROW0 = 0, 2, 3, 4

# comments of the computer: event -> texts; {nick} = name of the player
# (option player_name, else the IRC nick of the buffer where the game was started)
TALK = {
    "start": [
        "Let's go! Good luck - you will need it. \U0001f60f",
        "Ready when you are, {nick}.",
        "Another victim... I mean: opponent!",
        "Welcome back, {nick}. I have been practicing.",
        "{nick} vs. me. Again. Do you never learn? \U0001f604",
        "I calculated 4,531,985,219,092 positions while you were away.",
        "Fresh board, fresh chances. For me, mostly.",
        "Let's keep this short, {nick}. I have bits to flip.",
        "May the best algorithm win.",
        "Ah, {nick}. My favourite sparring partner.",
    ],
    "winning": [
        "I can see the end already... \U0001f60f",
        "You didn't see that coming, did you, {nick}?",
        "Checkmate in a few moves. Oh wait, wrong game.",
        "This is going to be quick.",
        "Sorry {nick}, the math is on my side.",
        "Three in a row and counting...",
        "Don't worry {nick}, losing builds character.",
        "I'd say good game, but it's not over yet. Almost, though.",
        "Resistance is futile. \U0001f916",
        "{nick}, have you tried turning it off and on again?",
    ],
    "losing": [
        "Hmm. This does not look good for me.",
        "Wait... how did you do that, {nick}?",
        "I need to recalculate. \U0001f630",
        "Okay {nick}, you got me thinking.",
        "Is it getting hot in here, or is it just my CPU?",
        "Did someone update you, {nick}?",
        "This was not in my training data.",
        "Error 404: good move not found.",
        "{nick}, are you using a hint? Be honest.",
    ],
    "good": [
        "I like my position.",
        "Interesting...",
        "Your move, {nick}. Choose wisely.",
        "Hmm, hmm, hmm. Yes.",
        "I see what you're doing, {nick}.",
        "The center is mine.",
        "Tick tock, {nick}.",
        "Patience. The trap is set.",
    ],
    "bad": [
        "Nice move!",
        "Hmm...",
        "Not bad, human.",
        "Not bad, {nick}. Not bad at all.",
        "Where did you learn that, {nick}?",
        "I'll allow it. This time.",
        "Okay, that one hurt.",
        "Lucky. Very lucky.",
    ],
    "computer_wins": [
        "GG! Rematch? \U0001f60e",
        "Better luck next time, {nick}!",
        "Four in a row. Classic.",
        "Don't be sad, {nick}. I'm just very good at this.",
        "Machine 1, {nick} 0. Want to try again?",
        "That's what happens when you play against {level} me.",
        "I'd let you win next time, {nick}, but I'm not programmed to.",
        "Victory tastes like electricity. ⚡",
        "Another one for the statistics, {nick}.",
    ],
    "human_wins": [
        "Congratulations, {nick}! I want a rematch!",
        "Well played, {nick}. I'll remember that.",
        "That was luck. Pure luck.",
        "Impossible! I demand a recount!",
        "Fine, {nick}. You win this time. \U0001f624",
        "I let you win. Obviously.",
        "{nick} has defeated the machine. Humanity rejoices.",
        "Nooo! My circuits! \U0001f635",
        "Okay {nick}, you're better than I thought. Slightly.",
    ],
    "draw": [
        "A draw. Not bad!",
        "Nobody wins. Again?",
        "A draw, {nick}? I call that a moral victory. Mine.",
        "Full board, no winner. How very balanced.",
        "We are equally matched, {nick}. For now.",
    ],
    "hint": [
        "Asking for help? \U0001f60f",
        "A hint won't save you, {nick}.",
        "I saw that!",
        "Using my own brain against me, {nick}? Sneaky.",
        "Hints are for beginners. Just saying.",
        "Go ahead, {nick}. Ask the engine. I'll still win.",
    ],
    "undo": [
        "Undo doesn't count! ...okay, fine.",
        "Changed your mind, {nick}?",
        "Cheater! \U0001f602",
        "In real life there is no undo, {nick}.",
        "Time travel? That's against the rules!",
        "I'll pretend I didn't see that.",
    ],
    "mind": [
        "Hey! Stay out of my head!",
        "Reading my mind? Rude, {nick}.",
        "My thoughts are private, {nick}!",
        "Fine, look. You won't understand them anyway.",
    ],
    "reply": [
        "Talk is cheap. Make your move.",
        "I'm a computer, I don't do small talk.",
        "Sure, {nick}. Now play!",
        "\U0001f916 beep boop",
        "Less talking, more dropping, {nick}.",
        "I'm listening. I'm also calculating your defeat.",
        "Interesting point, {nick}. Anyway...",
        "Did you know I can think while you type? Scary, right?",
    ],
    "hello": [
        "Hello! Ready to lose? \U0001f604",
        "Hi there!",
        "Hello {nick}! Nice to see you.",
        "Hey {nick}! Long time no see.",
        "Greetings, {nick}. Shall we play a game?",
    ],
    "gg": [
        "gg!",
        "gg wp!",
        "gg {nick}!",
        "Good game indeed, {nick}.",
    ],
}

games = {}          # buffer name -> Game
runtime = {"unloading": False}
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


def send_ctcp(server, nick, *args):
    """Send a CTCP request (not displayed locally, therefore /quote)."""
    payload = " ".join([PROTOCOL] + [str(a) for a in args])
    weechat.command("", "/quote -server %s PRIVMSG %s :\x01%s\x01" % (server, nick, payload))


def server_buffer(server):
    return weechat.buffer_search("irc", "server." + server)


# ----------------------------------------------------------------------------
# board logic (also used by the computer in the child process)
# ----------------------------------------------------------------------------

def empty_board(rows, cols):
    return [[0] * cols for _ in range(rows)]


def free_row(board, col):
    """Lowest free row in column col (0 = top) or -1 if the column is full."""
    for row in range(len(board) - 1, -1, -1):
        if board[row][col] == 0:
            return row
    return -1


def winning_cells(board, row, col):
    """Cells of a line of 4+ through (row, col), or [] if none."""
    player = board[row][col]
    if not player:
        return []
    rows, cols = len(board), len(board[0])
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        cells = [(row, col)]
        for sign in (1, -1):
            r, c = row + sign * dr, col + sign * dc
            while 0 <= r < rows and 0 <= c < cols and board[r][c] == player:
                cells.append((r, c))
                r, c = r + sign * dr, c + sign * dc
        if len(cells) >= 4:
            return cells
    return []


def board_full(board):
    return all(value != 0 for value in board[0])


def clamp_size(value, default):
    try:
        return max(MIN_SIZE, min(MAX_SIZE, int(value)))
    except (TypeError, ValueError):
        return default


# --- computer opponent ---------------------------------------------------------
#
# Bitboard engine (runs in a child process, see wee4win_ai):
#   * one bit per cell, column by column, (rows + 1) bits per column
#   * negamax with alpha-beta, transposition table and iterative deepening
#     within a time budget
#   * never plays a move that lets the opponent win immediately
#   * evaluation: number of cells where a player would complete four
#     ("threats"), lower threats count more, plus center control

WIN = 1000000


class AiTimeout(Exception):
    pass


def popcount(value):
    return bin(value).count("1")


class Engine(object):

    def __init__(self, rows, cols, board, player, deadline):
        self.rows, self.cols = rows, cols
        self.h = rows + 1
        self.cells = rows * cols
        self.deadline = deadline
        self.nodes = 0
        self.table = {}
        self.bottom = sum(1 << (c * self.h) for c in range(cols))
        self.board_mask = self.bottom * ((1 << rows) - 1)
        self.col_mask = [((1 << rows) - 1) << (c * self.h) for c in range(cols)]
        self.order = sorted(range(cols), key=lambda c: abs(c - (cols - 1) / 2.0))
        center = cols // 2
        self.center_mask = self.col_mask[center]
        if cols % 2 == 0:
            self.center_mask |= self.col_mask[center - 1]
        # low rows: threats there are more dangerous
        self.low_mask = sum(((1 << max(1, rows // 2)) - 1) << (c * self.h)
                            for c in range(cols))
        self.cur = self.mask = 0
        for c in range(cols):
            for r in range(rows):               # r = 0 is the bottom row
                value = board[rows - 1 - r][c]
                if value:
                    bit = 1 << (c * self.h + r)
                    self.mask |= bit
                    if value == player:
                        self.cur |= bit

    def winning_cells(self, pos, mask):
        """Empty cells where pos would complete four in a row."""
        h = self.h
        r = (pos << 1) & (pos << 2) & (pos << 3)        # vertical
        for s in (h, h - 1, h + 1):                       # horizontal, diagonals
            p = (pos << s) & (pos << 2 * s)
            r |= p & (pos << 3 * s)
            r |= p & (pos >> s)
            p = (pos >> s) & (pos >> 2 * s)
            r |= p & (pos << s)
            r |= p & (pos >> 3 * s)
        return r & (self.board_mask ^ mask)

    def possible(self, mask):
        return (mask + self.bottom) & self.board_mask

    def non_losing(self, cur, mask):
        """Moves that do not let the opponent win immediately (0 = lost)."""
        possible = self.possible(mask)
        opp_win = self.winning_cells(cur ^ mask, mask)
        forced = possible & opp_win
        if forced:
            if forced & (forced - 1):       # two threats: cannot block both
                return 0
            possible = forced
        return possible & ~(opp_win >> 1)

    def evaluate(self, cur, mask):
        opp = cur ^ mask
        mine = self.winning_cells(cur, mask)
        theirs = self.winning_cells(opp, mask)
        return (20 * (popcount(mine) - popcount(theirs)) +
                15 * (popcount(mine & self.low_mask) - popcount(theirs & self.low_mask)) +
                3 * (popcount(cur & self.center_mask) - popcount(opp & self.center_mask)))

    def ordered_moves(self, cur, mask, moves, first=None):
        result = []
        for c in self.order:
            move = moves & self.col_mask[c]
            if move:
                score = popcount(self.winning_cells(cur | move, mask))
                result.append((1000 if c == first else score, c, move))
        result.sort(key=lambda item: -item[0])
        return result

    def negamax(self, cur, mask, ply, depth, alpha, beta):
        self.nodes += 1
        if self.nodes & 1023 == 0 and time_now() > self.deadline:
            raise AiTimeout()
        if self.winning_cells(cur, mask) & self.possible(mask):
            return WIN - ply - 1
        moves = self.non_losing(cur, mask)
        if not moves:
            return -(WIN - ply - 2) if self.possible(mask) else 0
        if popcount(mask) >= self.cells - 1:
            return 0
        if depth <= 0:
            return self.evaluate(cur, mask)
        key = cur + mask
        entry = self.table.get(key)
        best_col = None
        if entry:
            e_depth, e_flag, e_value, best_col = entry
            if e_depth >= depth:
                if e_flag == 0:
                    return e_value
                if e_flag < 0 and e_value <= alpha:
                    return e_value
                if e_flag > 0 and e_value >= beta:
                    return e_value
        alpha_start = alpha
        best = -WIN * 2
        for _, col, move in self.ordered_moves(cur, mask, moves, best_col):
            new_mask = mask | move
            value = -self.negamax(new_mask ^ (cur | move), new_mask, ply + 1,
                                  depth - 1, -beta, -alpha)
            if value > best:
                best, best_col = value, col
            if best > alpha:
                alpha = best
            if alpha >= beta:
                break
        flag = 0
        if best <= alpha_start:
            flag = -1           # upper bound
        elif best >= beta:
            flag = 1            # lower bound
        if len(self.table) > 2000000:
            self.table.clear()
        self.table[key] = (depth, flag, best, best_col)
        return best

    def search(self, max_depth):
        """Iterative deepening; return (column, value, depth reached)."""
        cur, mask = self.cur, self.mask
        possible = self.possible(mask)
        cols = [c for c in self.order if possible & self.col_mask[c]]
        if not cols:
            return -1, 0, 0
        win_now = self.winning_cells(cur, mask) & possible
        if win_now:
            return next(c for c in cols if win_now & self.col_mask[c]), WIN, 0
        moves = self.non_losing(cur, mask)
        if not moves:
            # lost anyway: block one threat if possible
            opp_win = self.winning_cells(cur ^ mask, mask) & possible
            block = [c for c in cols if opp_win & self.col_mask[c]]
            return (block or cols)[0], -WIN, 0
        candidates = self.ordered_moves(cur, mask, moves)
        if len(candidates) == 1:
            return candidates[0][1], 0, 0
        best_col, best_value, reached = candidates[0][1], 0, 0
        for depth in range(1, max_depth + 1):
            try:
                alpha, beta = -WIN * 2, WIN * 2
                values = []
                for _, col, move in self.ordered_moves(cur, mask, moves, best_col):
                    new_mask = mask | move
                    value = -self.negamax(new_mask ^ (cur | move), new_mask, 1,
                                          depth - 1, -beta, -alpha)
                    values.append((value, col))
                    if value > alpha:
                        alpha = value
            except AiTimeout:
                break
            values.sort(key=lambda item: -item[0])
            best_value = values[0][0]
            # among equal best moves prefer the center (stable order)
            best_col = values[0][1]
            reached = depth
            if abs(best_value) > WIN // 2 or depth >= self.cells - popcount(mask):
                break           # forced win/loss found or end of game reached
        return best_col, best_value, reached


def time_now():
    import time
    return time.time()


def time_now_str():
    import time
    return time.strftime("%H:%M")


def wee4win_analyse(data):
    """
    Hint / mind reading, runs in a child process (hook_process
    "func:wee4win_analyse"). data: "<buffer>|<id>|<kind>|<rows>x<cols>:<board>:
    <player>:<seconds>". Returns "<column> <value>" for the best move of player.
    """
    size, cells, player, seconds = data.rsplit("|", 1)[-1].split(":")
    rows, cols = [int(v) for v in size.split("x")]
    board = [[int(cells[r * cols + c]) for c in range(cols)] for r in range(rows)]
    engine = Engine(rows, cols, board, int(player), time_now() + float(seconds))
    col, value, _ = engine.search(64)
    return "%d %d" % (col, value)


def describe_value(value):
    """Engine value -> short text ("win in 3 moves", ...)."""
    if value > WIN // 2:
        return "win in %d move(s)" % max(1, (WIN - value + 1) // 2)
    if value < -WIN // 2:
        return "you lose in %d move(s) with best play" % max(1, (WIN + value) // 2)
    if value > 30:
        return "good position"
    if value < -30:
        return "difficult position"
    return "balanced"


def wee4win_ai(data):
    """
    Runs in a child process (hook_process "func:wee4win_ai"), so the search
    never blocks WeeChat.
    data: the callback data of hook_process, which WeeChat passes to the
    function as is: "<buffer>|<game id>|<rows>x<cols>:<board digits, row by
    row>:<player>:<level>:<seconds>".
    Returns "<column (0-based)> <value from the computer's view>".
    """
    random.seed(os.urandom(16))
    parts = data.rsplit("|", 1)[-1].split(":")
    size, cells, player, level = parts[:4]
    seconds = float(parts[4]) if len(parts) > 4 else 3.0
    rows, cols = [int(v) for v in size.split("x")]
    board = [[int(cells[r * cols + c]) for c in range(cols)] for r in range(rows)]
    depth, randomness, budget = LEVELS.get(level, LEVELS["medium"])
    if budget is None:
        budget = seconds
    engine = Engine(rows, cols, board, int(player), time_now() + budget)
    possible = [c for c in range(cols) if board[0][c] == 0]
    if randomness and random.random() < randomness and possible:
        # weak level: sometimes a random move, but never miss a win / block
        col, value, _ = engine.search(1)
        if abs(value) < WIN // 2:
            return "%d 0" % random.choice(possible)
        return "%d %d" % (col, value)
    col, value, _ = engine.search(depth)
    return "%d %d" % (col, value)


# ----------------------------------------------------------------------------
# Game
# ----------------------------------------------------------------------------

class Game(object):
    """
    One game buffer: against an IRC nick ("irc"), the computer ("computer")
    or two players at one keyboard ("local"). Player 1 always starts.
    """

    def __init__(self, kind, server="", nick="", level="medium"):
        self.kind = kind
        self.server = server
        self.nick = nick
        self.level = level
        self.buffer = ""
        self.score = {"me": 0, "opponent": 0, "draw": 0}
        self.peer_has_script = False
        self.peer_version = ""      # script version of the opponent
        self.peer_caps = None       # capabilities of the opponent (None = unknown)
        self.incoming = None        # (id, inviter_player, rows, cols) of an invitation
        self.timers = {}            # name -> hook
        self.ai_hook = ""
        self.ai_output = ""
        self.anim = None            # (col, current_row, target_row, player)
        self.anim_token = 0
        self.mind = False           # mind reading on/off (computer, local)
        self.chat = []              # (time, player or 0, name, text)
        self.mood = ""              # last mood of the computer (comments)
        self.analysis = {}          # kind ("hint", "mind") -> [hook, output]
        self.drawn = 0              # number of lines printed in the buffer
        self.last_size = 1          # last display size (for size "auto")
        self.confirm_quit = False
        self.player_name = ""       # IRC nick of the player (computer comments)
        self.reset(new_id(), me=1, state="playing")

    def reset(self, game_id, me, state, rows=None, cols=None):
        self.id = game_id
        self.me = me
        self.rows = rows or clamp_size(opt("rows"), 6)
        self.cols = cols or clamp_size(opt("columns"), 7)
        self.board = empty_board(self.rows, self.cols)
        self.turn = 1
        self.moves = 0
        self.cursor = self.cols // 2
        self.state = state          # inviting, invited, playing, over
        self.result = ""
        self.win = []
        self.message = ""
        self.anim = None
        self.history = []           # (row, col, player) of all moves
        self.result_key = ""        # score key of the result (for undo)
        self.hints = {1: 0, 2: 0}   # hints used per player
        self.undos = 0
        self.hint_col = -1
        self.mind_col = -1

    # --- names ---

    def name_of(self, player):
        if self.kind == "local":
            return "Player %d" % player
        if player == self.me:
            return "you"
        if self.kind == "computer":
            return "computer (%s)" % self.level
        return self.nick

    def color_of(self, player):
        if self.kind == "local":
            return color("color_me" if player == 1 else "color_opponent")
        return color("color_me" if player == self.me else "color_opponent")

    def piece(self, player):
        return "%s%s%s" % (self.color_of(player), opt("piece"), weechat.color("reset"))

    def my_turn(self):
        if self.state != "playing" or self.anim is not None:
            return False
        return self.kind == "local" or self.turn == self.me

    # --- buffer ---

    def buffer_name(self):
        if self.kind == "irc":
            return "%s.%s.%s" % (SCRIPT_NAME, self.server, self.nick.lower())
        return "%s.%s" % (SCRIPT_NAME, self.kind)

    def open(self, switch=True):
        if not buffer_alive(self.buffer):
            name = self.buffer_name()
            self.buffer = weechat.buffer_search("python", name) or \
                weechat.buffer_new(name, "buffer_input_cb", "", "buffer_close_cb", "")
            weechat.buffer_set(self.buffer, "type", "free")
            short = {"irc": self.nick, "computer": "computer", "local": "local"}[self.kind]
            weechat.buffer_set(self.buffer, "short_name", "4win:" + short)
            weechat.buffer_set(self.buffer, "localvar_set_type", "wee4win")
            weechat.buffer_set(self.buffer, "localvar_set_no_log", "1")
            keys = KEYS_NEW if version() >= 0x04000000 else KEYS_OLD
            for key, command in keys.items():
                weechat.buffer_set(self.buffer, "key_bind_" + key, command)
            games[name] = self
        self.draw()
        if switch:
            weechat.buffer_set(self.buffer, "display", "1")

    def notify(self, priority="2"):
        """Add the game buffer to the hotlist (2 = private, 3 = highlight)."""
        if opt_on("auto_hotlist") and buffer_alive(self.buffer):
            weechat.buffer_set(self.buffer, "hotlist", priority)

    # --- drawing ---

    def display_size(self):
        """Size 1-4 from option "size"; "auto": biggest that fits the window."""
        value = opt("size")
        if value != "auto":
            try:
                return max(1, min(MAX_DISPLAY, int(value)))
            except ValueError:
                return 1
        window = weechat.window_search_with_buffer(self.buffer) if self.buffer else ""
        if not window:
            return self.last_size       # not displayed: keep the last size
        chat_width = weechat.window_get_integer(window, "win_chat_width")
        chat_height = weechat.window_get_integer(window, "win_chat_height")
        for size in range(MAX_DISPLAY, 0, -1):
            width = MARGIN + self.cols * (2 * size + 2) + 1
            height = Y_ROW0 + self.rows * size + 4
            if width <= chat_width and height <= chat_height:
                self.last_size = size
                return size
        self.last_size = 1
        return 1

    def layout(self):
        """Display size: (inner width, height in lines, cell width)."""
        size = self.display_size()
        width = 2 * size - 1
        return width, size, width + 3       # cell: "|" + " " + content + " "

    def cell_lines(self, value, highlight):
        """Lines of one cell content (width x height) for a player or empty."""
        width, height, _ = self.layout()
        reset = weechat.color("reset")
        if not value:
            lines = [" " * width] * height
            mid = height // 2
            lines[mid] = " " * (width // 2) + opt("empty") + " " * (width // 2)
            return lines
        col = color("color_win") if highlight else self.color_of(value)
        if height > 1 and opt("shape") == "round":
            shape = SHAPES[height]
        else:
            shape = [opt("piece") * width] * height
        return ["%s%s%s" % (col, line, reset) for line in shape]

    def y_positions(self):
        """Y of first board line, bottom line, status and hint."""
        height = self.layout()[1]
        y_bottom = Y_ROW0 + self.rows * height
        return y_bottom, y_bottom + 2, y_bottom + 3

    def draw(self):
        if not buffer_alive(self.buffer):
            return
        buf = self.buffer
        reset = weechat.color("reset")
        c_board = color("color_board")
        width, height, cell = self.layout()
        y_bottom, y_status, y_hint = self.y_positions()
        weechat.prnt_y(buf, Y_HEADER, self.header())
        # column marker above the column: one character, or (bigger display
        # sizes) a triangle of blocks over two lines, the empty line above included
        center = 2 + width // 2         # position of the cell center in a cell
        markers = {}                    # column -> (color, lines of the marker, offset)
        if self.my_turn():
            player = self.turn if self.kind == "local" else self.me
            marker_color = self.color_of(player) if opt("color_cursor") in ("", "piece") \
                else color("color_cursor")
            shape = MARKER_SHAPES.get(height) if opt("marker_size") != "small" else None
            if shape:
                markers[self.cursor] = (marker_color, shape, 2)
            else:
                markers[self.cursor] = (marker_color, [opt("marker")], center)
        if self.mind_col >= 0 and self.state == "playing":
            markers[self.mind_col] = (self.color_of(3 - self.turn), [opt("mind_marker")], center)
        if self.hint_col >= 0 and self.state == "playing":
            markers[self.hint_col] = (color("color_hint_marker"), [opt("hint_marker")], center)
        lines = [" " * MARGIN, " " * MARGIN]       # upper line, lower line
        for col in range(self.cols):
            entry = markers.get(col)
            # a one-line marker sits on the lower line
            parts = (["", entry[1][0]] if len(entry[1]) == 1 else entry[1]) if entry \
                else ["", ""]
            for i in (0, 1):
                if parts[i]:
                    lines[i] += " " * entry[2] + "%s%s%s" % (entry[0], parts[i], reset) + \
                        " " * (cell - entry[2] - len(parts[i]))
                else:
                    lines[i] += " " * cell
        weechat.prnt_y(buf, Y_HEADER + 1, lines[0].rstrip() or " ")
        weechat.prnt_y(buf, Y_MARKER, lines[1].rstrip() or " ")
        numbers = "".join(" " * center + str(c + 1) + " " * (cell - center - 1)
                          for c in range(self.cols))
        weechat.prnt_y(buf, Y_NUMBERS, " " * MARGIN + color("color_numbers") +
                       numbers + reset)
        # rows (a falling piece is drawn at its current row)
        for row in range(self.rows):
            cells = []
            for col in range(self.cols):
                value = self.board[row][col]
                if self.anim and (row, col) == (self.anim[2], self.anim[0]):
                    value = 0       # target cell: piece is still falling
                if self.anim and (row, col) == (self.anim[1], self.anim[0]):
                    value = self.anim[3]
                highlight = (row, col) in self.win and not self.anim
                cells.append(self.cell_lines(value, highlight))
            for sub in range(height):
                line = " " * MARGIN
                for content in cells:
                    line += "%s\u2502%s %s " % (c_board, reset, content[sub])
                line += "%s\u2502%s" % (c_board, reset)
                weechat.prnt_y(buf, Y_ROW0 + row * height + sub, line)
        weechat.prnt_y(buf, y_bottom, " " * MARGIN + c_board + "\u2514" +
                       "\u2534".join(["\u2500" * (cell - 1)] * self.cols) +
                       "\u2518" + reset)
        weechat.prnt_y(buf, y_bottom + 1, " ")
        weechat.prnt_y(buf, y_status,
                       "%s%s%s" % (color("color_status"), self.status() or " ", reset))
        weechat.prnt_y(buf, y_hint, "%s%s%s" % (color("color_hint"), self.hint() or " ", reset))
        last = y_hint
        chat_lines = max(0, int_opt("chat_lines", 5))
        if chat_lines and self.chat and self.kind != "local":
            weechat.prnt_y(buf, y_hint + 1, " ")
            for i, (when, player, name, text) in enumerate(self.chat[-chat_lines:]):
                nick_color = self.color_of(player) if player else color("color_status")
                weechat.prnt_y(buf, y_hint + 2 + i, "%s%s %s<%s%s%s> %s%s%s" % (
                    " " * MARGIN, color("color_chat_time") + when, reset,
                    nick_color, name, reset, color("color_chat_text"), text, reset))
                last = y_hint + 2 + i
        # remove lines left over from a bigger board/size/chat (from the end)
        for y in range(self.drawn - 1, last, -1):
            weechat.prnt_y(buf, y, "")
        self.drawn = last + 1
        self.update_title()

    def header(self):
        reset = weechat.color("reset")
        c_head = color("color_header")
        if self.kind == "local":
            left, right = (1, "Player 1"), (2, "Player 2")
        else:
            left, right = (self.me, "You"), (3 - self.me, self.name_of(3 - self.me))
        text = "%s%s %s%s%s vs %s %s%s%s" % (
            " " * MARGIN, self.piece(left[0]), c_head, left[1], reset,
            self.piece(right[0]), c_head, right[1], reset)
        text += "%s   score %d:%d (draws: %d)%s" % (
            c_head, self.score["me"], self.score["opponent"], self.score["draw"], reset)
        cheats = []
        if self.kind == "irc":
            if self.hints[1] or self.hints[2]:
                cheats.append("\U0001f4a1 hints: you %d, %s %d" % (
                    self.hints[self.me], self.nick, self.hints[3 - self.me]))
        else:
            if self.kind == "local" and (self.hints[1] or self.hints[2]):
                cheats.append("\U0001f4a1 hints: P1 %d, P2 %d"
                              % (self.hints[1], self.hints[2]))
            elif self.hints[self.me]:
                cheats.append("\U0001f4a1 hints: %d" % self.hints[self.me])
            if self.undos:
                cheats.append("\u21b6 undos: %d" % self.undos)
            if self.mind:
                cheats.append("\U0001f52e mind reading")
        if cheats:
            text += "%s   %s%s" % (color("color_hint_marker"), "  ".join(cheats), reset)
        return text

    def status(self):
        if self.message:
            return self.message
        if self.state == "inviting":
            return "Waiting for %s to accept the invitation..." % self.nick
        if self.state == "invited":
            size = " (%dx%d)" % (self.incoming[3], self.incoming[2]) if self.incoming else ""
            return "%s invites you to play%s! Accept: a + Enter, decline: d + Enter" % (
                self.nick, size)
        if self.state == "over":
            if self.incoming:
                return "%s  --  %s wants a rematch! Accept: alt+r, decline: d + Enter" % (
                    self.result, self.nick)
            return self.result
        if self.anim:
            return " "
        if self.kind == "local":
            return "%s, your turn" % self.name_of(self.turn)
        if self.turn == self.me:
            return "Your turn"
        if self.kind == "computer":
            return "The computer is thinking..."
        return "%s is thinking..." % self.nick

    def hint(self):
        if self.state == "playing":
            return ("left/right: column   down: drop   1-%d + Enter: drop in column   "
                    "q + Enter: close" % self.cols)
        if self.state == "over":
            if self.incoming:
                return "%s wants a rematch: alt+r (or r + Enter) to accept" % self.nick
            return "Rematch: alt+r (or r + Enter)   close: q + Enter"
        return " "

    def update_title(self):
        if not buffer_alive(self.buffer):
            return
        if self.kind == "irc":
            version = ", wee4win %s" % self.peer_version if self.peer_version else ""
            who = "vs %s (%s%s)" % (self.nick, self.server, version)
        elif self.kind == "computer":
            who = "vs computer (%s)" % self.level
        else:
            who = "local game"
        title = "wee4win %s | %dx%d | score %d:%d | %s | Key(input): %s" % (
            who, self.cols, self.rows, self.score["me"], self.score["opponent"],
            self.status() if self.state != "playing" or not self.anim else "...",
            TITLE_KEYS)
        weechat.buffer_set(self.buffer, "title", title)

    # --- timers ---

    def set_timer(self, name, seconds, callback):
        self.cancel_timer(name)
        if seconds > 0:
            self.timers[name] = weechat.hook_timer(
                seconds * 1000, 0, 1, callback, "%s|%s" % (self.buffer_name(), self.id))

    def cancel_timer(self, name):
        hook = self.timers.pop(name, None)
        if hook:
            weechat.unhook(hook)

    def cleanup(self):
        for name in list(self.timers):
            self.cancel_timer(name)
        self.stop_analysis()
        if self.ai_hook:
            weechat.unhook(self.ai_hook)
            self.ai_hook = ""
        if self.anim:
            self.finish_animation()

    # --- moves ---

    def drop(self, col, player):
        """Drop a piece; return False if not possible."""
        if self.state != "playing" or player != self.turn or not 0 <= col < self.cols:
            return False
        row = free_row(self.board, col)
        if row < 0:
            return False
        if self.anim:
            self.finish_animation()
        self.board[row][col] = player
        self.moves += 1
        self.history.append((row, col, player))
        self.hint_col = self.mind_col = -1
        self.stop_analysis()
        self.win = winning_cells(self.board, row, col)
        if self.win:
            self.end_game(player)
        elif board_full(self.board):
            self.end_game(0)
        else:
            self.turn = 3 - player
        self.message = ""
        if opt_on("animation") and int_opt("animation_speed", 60) > 0:
            self.anim = (col, 0, row, player)
            self.anim_token += 1
            weechat.hook_timer(int_opt("animation_speed", 60), 0, row + 1,
                               "anim_timer_cb", "%s|%d" % (self.buffer_name(),
                                                           self.anim_token))
        self.draw()
        self.refresh_mind()
        return True

    def finish_animation(self):
        self.anim = None

    def end_game(self, winner):
        self.state = "over"
        if winner == 0:
            self.result_key = "draw"
            self.result = "Draw!"
        elif self.kind == "local":
            self.result_key = "me" if winner == 1 else "opponent"
            self.result = "%s wins!" % self.name_of(winner)
        elif winner == self.me:
            self.result_key = "me"
            self.result = "You win!"
        else:
            self.result_key = "opponent"
            self.result = "%s wins!" % ("The computer" if self.kind == "computer"
                                        else self.nick)
        self.score[self.result_key] += 1

    def my_move(self, col):
        """Move of the local player (keys, mouse, input)."""
        if not self.my_turn():
            if self.state == "playing" and self.anim is None:
                self.message = "Not your turn - %s is thinking..." % self.name_of(self.turn)
                self.draw()
            return
        player = self.turn
        if not self.drop(col, player):
            self.message = "Column %d is full" % (col + 1)
            self.draw()
            return
        self.cursor = col
        if self.kind == "computer" and self.state == "over":
            self.computer_talk("human_wins" if self.result_key == "me" else "draw")
        if self.kind == "irc":
            send_ctcp(self.server, self.nick, "MOVE", self.id, self.moves, col + 1)
        elif self.kind == "computer" and self.state == "playing":
            self.start_ai()

    # --- cheats: hint, undo, mind reading ---

    def board_data(self, player, seconds):
        cells = "".join(str(v) for row in self.board for v in row)
        return "%dx%d:%s:%d:%s" % (self.rows, self.cols, cells, player, seconds)

    def start_analysis(self, kind, player):
        self.stop_analysis(kind)
        try:
            seconds = max(0.2, float(opt("hint_time")))
        except ValueError:
            seconds = 2.0
        hook = weechat.hook_process(
            "func:wee4win_analyse", int(seconds * 1000) + 30000, "analyse_cb",
            "%s|%s|%s:%d|%s" % (self.buffer_name(), self.id, kind, self.moves,
                                self.board_data(player, seconds)))
        self.analysis[kind] = [hook, ""]

    def stop_analysis(self, kind=None):
        for name in ([kind] if kind else list(self.analysis)):
            entry = self.analysis.pop(name, None)
            if entry and entry[0]:
                weechat.unhook(entry[0])

    def request_hint(self):
        if not self.my_turn():
            self.message = "A hint is only possible when it is your turn"
            self.draw()
            return
        player = self.turn if self.kind == "local" else self.me
        if self.kind == "irc" and not peer_supports(self, "hint"):
            # hints must be visible to the opponent: refuse if he cannot see them
            self.message = ("No hint: %s's version (%s) cannot show your hints"
                            % (self.nick, self.peer_version or "?"))
            self.draw()
            return
        self.hints[player] += 1
        self.computer_talk("hint", chance=0.7)
        if self.kind == "irc":
            # cheating is visible: the opponent is told about every hint
            send_ctcp(self.server, self.nick, "HINT", self.id)
        self.message = "\U0001f4a1 thinking about a hint..."
        self.start_analysis("hint", player)
        self.draw()

    def toggle_mind(self):
        if self.kind == "irc":
            self.message = "Mind reading is not possible in IRC games"
        else:
            self.mind = not self.mind
            self.mind_col = -1
            if self.mind:
                self.computer_talk("mind", chance=0.8)
            self.message = "\U0001f52e mind reading %s" % ("on" if self.mind else "off")
            if not self.mind:
                self.stop_analysis("mind")
            self.refresh_mind()
        self.draw()

    def refresh_mind(self):
        """Mind reading: show the column the opponent would like to play."""
        if self.mind and self.kind != "irc" and self.state == "playing" and \
                (self.kind == "local" or self.turn == self.me):
            self.start_analysis("mind", 3 - self.turn)

    def undo(self):
        if self.kind == "irc":
            self.message = "Undo is not possible in IRC games"
            self.draw()
            return
        if not self.history or self.state not in ("playing", "over"):
            self.message = "Nothing to undo"
            self.draw()
            return
        if self.ai_hook:
            weechat.unhook(self.ai_hook)
            self.ai_hook = ""
        self.stop_analysis()
        self.anim = None
        if self.state == "over" and self.result_key:
            self.score[self.result_key] -= 1
        self.state, self.result, self.result_key, self.win = "playing", "", "", []
        while self.history:
            row, col, player = self.history.pop()
            self.board[row][col] = 0
            self.moves -= 1
            self.turn = player
            if self.kind == "local" or player == self.me:
                break
        self.undos += 1
        self.computer_talk("undo", chance=0.8)
        self.hint_col = self.mind_col = -1
        self.message = "\u21b6 move taken back"
        self.draw()
        if self.kind == "computer" and self.turn != self.me:
            self.start_ai()         # computer started the game: let it move again
        else:
            self.refresh_mind()

    # --- chat and computer comments ---

    def add_chat(self, player, name, text):
        self.chat.append((time_now_str(), player, name, text))
        del self.chat[:-50]
        self.draw()

    def say(self, text):
        """Send a chat message to the opponent (IRC) or talk to the computer."""
        text = text.strip()
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
            text = text[1:-1]       # /wee4win say "text"
        if not text:
            return
        if self.kind == "local":
            self.message = "No chat in local games - you are sitting next to each other \U0001f609"
            self.draw()
            return
        # no control characters (they would break the CTCP), limited length
        text = "".join(c for c in text if c >= " ")[:MAX_CHAT]
        if self.kind == "irc" and not peer_supports(self, "chat"):
            self.message = ("%s's version (%s) does not support chat"
                            % (self.nick, self.peer_version or "?"))
            self.draw()
            return
        if self.kind == "irc":
            # hidden CTCP: shown only in the game buffer of the opponent
            send_ctcp(self.server, self.nick, "SAY", self.id, text)
            self.add_chat(self.me, own_nick(self.server), text)
            return
        self.add_chat(self.me, "you", text)
        lower = text.lower()
        if re.search(r"\b(hi|hello|hallo|moin|servus|hey)\b", lower):
            self.computer_talk("hello", force=True)
        elif re.search(r"\b(gg|good game|gut gespielt)\b", lower):
            self.computer_talk("gg", force=True)
        else:
            self.computer_talk("reply", force=True)

    def computer_talk(self, event, chance=1.0, force=False):
        if self.kind != "computer" or not opt_on("computer_talk"):
            return
        if not force and random.random() > chance:
            return
        text = random.choice(TALK[event])
        text = text.replace("{nick}", self.player_display_name()).replace("{level}", self.level)
        self.add_chat(3 - self.me, "computer", text)

    def player_display_name(self):
        """Name the computer uses for the player (option player_name or IRC nick)."""
        return opt("player_name") or self.player_name or "human"

    def computer_comment_move(self, value):
        """Comment after a computer move, depending on the engine value."""
        if self.state == "over":
            self.computer_talk("computer_wins" if self.result_key == "opponent" else
                               "human_wins" if self.result_key == "me" else "draw")
            return
        if value > WIN // 2:
            mood = "winning"
        elif value < -WIN // 2:
            mood = "losing"
        elif value > 60:
            mood = "good"
        elif value < -60:
            mood = "bad"
        else:
            mood = ""
        if mood and mood != self.mood:
            # new mood: comment (almost) always if it is decisive
            self.computer_talk(mood, chance=0.9 if mood in ("winning", "losing") else 0.4)
        self.mood = mood

    def start_ai(self):
        cells = "".join(str(v) for row in self.board for v in row)
        self.ai_output = ""
        self.ai_error = ""
        self.ai_hook = weechat.hook_process(
            "func:wee4win_ai", int_opt("ai_timeout", 60) * 1000, "ai_cb",
            "%s|%s|%dx%d:%s:%d:%s:%s" % (self.buffer_name(), self.id, self.rows,
                                         self.cols, cells, self.turn, self.level,
                                         opt("think_time")))
        self.draw()

    def start_round(self, game_id, me, state, rows=None, cols=None):
        self.cleanup()
        self.reset(game_id, me, state, rows, cols)
        self.mood = ""
        if state == "playing":
            self.computer_talk("start", chance=0.6)
        self.incoming = None
        self.draw()
        if self.kind == "computer" and state == "playing" and self.turn != self.me:
            self.start_ai()
        else:
            self.refresh_mind()


def find_game(buffer_name):
    return games.get(buffer_name)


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


# ----------------------------------------------------------------------------
# IRC protocol
#   INVITE <id> <inviter_player> <protocol> <rows> <cols> <script version> <caps>
#                                            inviter_player 1 = inviter starts
#   HELLO <id> <protocol> <script version> <caps>
#                                            automatic answer: script installed
#   caps: comma separated capabilities (e.g. "size,hint,chat")
#   a different protocol version is incompatible: DECLINE <id> version
#   ACCEPT <id> / DECLINE <id> [reason] / CANCEL <id>
#   MOVE <id> <move number> <column 1-7>
#   RESIGN <id>
#   HINT <id>                                the player used a hint (cheat, shown)
#   SAY <id> <text>                          chat message, only shown in the game buffer
# ----------------------------------------------------------------------------

def auto_accept_nick(nick):
    """True if invitations of nick are accepted automatically (option auto_accept)."""
    masks = [m.strip().lower() for m in opt("auto_accept").split(",") if m.strip()]
    return any(fnmatch.fnmatchcase(nick.lower(), mask) for mask in masks)


def announce(game, text):
    """
    Show an invitation where it is seen: in the current buffer and in the
    query with the opponent (the server buffer is often merged with the core
    buffer, where nobody looks). The game buffer shows it in its status line.
    """
    notice(game.server, game.nick, text, exclude=game.buffer)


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


def version_info(version, protocol):
    return "wee4win %s (protocol %s)" % (version or "?", protocol or "?")


def peer_supports(game, capability):
    """True if the opponent's version supports a capability (unknown: assume yes)."""
    return game.peer_caps is None or capability in game.peer_caps


def invite(server, nick, rematch_game=None):
    game = rematch_game or irc_game(server, nick)
    if game and game.state in ("playing", "inviting"):
        error("there is already a game with %s" % nick)
        if game.buffer:
            weechat.buffer_set(game.buffer, "display", "1")
        return
    if game is None:
        game = Game("irc", server, nick)
    # rematch: the player who did not start last time starts now
    me = 1 if rematch_game is None else 3 - game.me
    game.start_round(new_id(), me, "inviting")
    game.open()
    send_ctcp(server, nick, "INVITE", game.id, me, PROTOCOL_VERSION, game.rows, game.cols,
              SCRIPT_VERSION, ",".join(CAPABILITIES))
    game.set_timer("invite", int_opt("invite_timeout", 300), "invite_timeout_cb")
    if not game.peer_has_script:
        game.set_timer("hint", int_opt("hint_delay", 20), "hint_timer_cb")


def accept(game):
    if not game.incoming:
        error("no invitation from %s" % game.nick, game.buffer)
        return
    game_id, inviter_player, rows, cols = game.incoming
    game.start_round(game_id, 3 - inviter_player, "playing", rows, cols)
    send_ctcp(game.server, game.nick, "ACCEPT", game_id)
    game.draw()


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
        protocol = clean_token(words[3]) if len(words) > 3 else ""
        peer_version = clean_token(words[6]) if len(words) > 6 else ""
        if protocol != PROTOCOL_VERSION:
            send_ctcp(server, nick, "DECLINE", game_id, "version")
            notice(server, nick,
                   "%s invited you to wee4win, but uses %s - incompatible with your %s. "
                   "Both players need the same protocol: /script update"
                   % (nick, version_info(peer_version, protocol),
                      version_info(SCRIPT_VERSION, PROTOCOL_VERSION)))
            return
        try:
            inviter_player = int(words[2])
            rows = int(words[4]) if len(words) > 4 else 6
            cols = int(words[5]) if len(words) > 5 else 7
        except ValueError:
            return
        if inviter_player not in (1, 2) or not MIN_SIZE <= rows <= MAX_SIZE or \
                not MIN_SIZE <= cols <= MAX_SIZE:
            return
        if game and game.state in ("playing", "inviting"):
            if game.state == "inviting":
                # both invited each other: accept theirs
                game.cleanup()
            else:
                send_ctcp(server, nick, "DECLINE", game_id, "busy")
                return
        if game is None:
            game = Game("irc", server, nick)
            game.state = "invited"
            game.open(switch=False)
        elif game.state != "over":
            game.state = "invited"      # crossed invitations
        # state "over" + incoming = rematch offer (shown in the hint line)
        game.peer_has_script = True
        game.peer_version = peer_version
        game.peer_caps = parse_caps(words[7]) if len(words) > 7 else []
        game.incoming = (game_id, inviter_player, rows, cols)
        rematch_offer = game.state == "over"
        if auto_accept_nick(nick):
            accept(game)
            switch = opt_on("auto_accept_switch")
            game.open(switch=switch)
            game.message = "Invitation of %s accepted automatically (option auto_accept)" % nick
            game.draw()
            if not switch:
                game.notify("3")
                announce(game, "%s: %s accepted automatically (%dx%d), see buffer %s" % (
                    "rematch" if rematch_offer else "game", nick, cols, rows,
                    weechat.buffer_get_string(game.buffer, "short_name") or game.buffer_name()))
            return
        game.message = ""
        game.draw()
        game.notify("3")
        if rematch_offer:
            text = ("%s wants a rematch (%dx%d)! Accept: alt+r in the game buffer "
                    "or /wee4win accept %s" % (nick, cols, rows, nick))
        else:
            text = ("%s invites you to play wee4win (%dx%d): "
                    "/wee4win accept %s  (or: /wee4win decline %s)"
                    % (nick, cols, rows, nick, nick))
        announce(game, text)
        return

    if game is None:
        return
    if cmd == "HELLO":
        game.peer_has_script = True
        game.peer_version = clean_token(words[3]) if len(words) > 3 else ""
        game.peer_caps = parse_caps(words[4]) if len(words) > 4 else []
        game.peer_protocol = clean_token(words[2]) if len(words) > 2 else ""
        game.cancel_timer("hint")
        game.update_title()
        return
    if cmd == "CANCEL":
        if game.incoming and game.incoming[0] == game_id:
            game.incoming = None
            if game.state == "invited":
                game.state = "over"
                game.result = "%s cancelled the invitation" % nick
            game.draw()
        return
    if cmd == "SAY" and len(words) > 2:
        if not chat_allowed(game):
            return          # chat flood: drop
        text = "".join(c for c in " ".join(words[2:]) if c >= " ")[:MAX_CHAT]
        if buffer_alive(game.buffer):
            game.add_chat(3 - game.me, nick, text)
            game.notify()
        return
    if game_id != game.id:
        return
    if cmd == "ACCEPT" and game.state == "inviting":
        game.cancel_timer("invite")
        game.cancel_timer("hint")
        game.peer_has_script = True
        game.state = "playing"
        game.draw()
        game.notify()
    elif cmd == "DECLINE" and game.state == "inviting":
        game.cleanup()
        game.state = "over"
        reason = " (already playing)" if len(words) > 2 and words[2] == "busy" else ""
        if len(words) > 2 and words[2] == "version":
            game.result = ("%s uses %s - incompatible with your %s. Both players need "
                           "the same protocol version: /script update" % (
                               nick, version_info(game.peer_version,
                                                  getattr(game, "peer_protocol", "")),
                               version_info(SCRIPT_VERSION, PROTOCOL_VERSION)))
        else:
            game.result = "%s declined the invitation%s" % (nick, reason)
        game.draw()
        game.notify()
    elif cmd == "HINT" and game.state == "playing":
        game.hints[3 - game.me] += 1
        game.message = "\U0001f4a1 %s used a hint (%d so far)" % (nick, game.hints[3 - game.me])
        game.draw()
        game.notify()
    elif cmd == "RESIGN" and game.state == "playing":
        game.state = "over"
        game.score["me"] += 1
        game.result = "%s resigned - you win!" % nick
        game.draw()
        game.notify()
    elif cmd == "MOVE" and len(words) >= 4:
        try:
            number, col = int(words[2]), int(words[3]) - 1
        except ValueError:
            return
        opponent = 3 - game.me
        if number != game.moves + 1 or not game.drop(col, opponent):
            game.message = "Invalid move received from %s" % nick
            game.draw()
            return
        game.notify()


def privmsg_modifier_cb(data, modifier, modifier_data, string):
    """Catch our CTCP messages (and hide them from WeeChat)."""
    if "\x01%s " % PROTOCOL not in string:
        return string
    server = modifier_data
    parsed = weechat.info_get_hashtable("irc_message_parse",
                                        {"message": string, "server": server})
    text = parsed.get("text")
    if text is None:    # WeeChat < 3.3
        arguments = parsed.get("arguments", "")
        text = arguments.split(" :", 1)[1] if " :" in arguments else ""
    target = parsed.get("channel", "")
    nick = parsed.get("nick", "")
    if not (text.startswith("\x01%s " % PROTOCOL) and text.endswith("\x01")):
        return string
    if not nick or not same_nick(target, own_nick(server)):
        return ""       # our protocol is only used in private: ignore and hide
    handle_ctcp(server, nick, text[1:-1].split()[1:])
    return ""


def nick_signal_cb(data, signal, signal_data):
    server = signal.split(",")[0]
    parsed = weechat.info_get_hashtable("irc_message_parse",
                                        {"message": signal_data, "server": server})
    old, new = parsed.get("nick", ""), (parsed.get("text") or
                                        parsed.get("arguments", "")).lstrip(":")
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
    if game and game.state in ("playing", "inviting"):
        game.cleanup()
        game.state = "over"
        game.result = "%s has quit IRC - game over" % game.nick
        game.draw()
        game.notify()
    return weechat.WEECHAT_RC_OK


# ----------------------------------------------------------------------------
# callbacks
# ----------------------------------------------------------------------------

def timer_game(data):
    name, game_id = data.split("|", 1)
    game = find_game(name)
    if game and game.id == game_id:
        return game
    return None


def hint_timer_cb(data, remaining_calls):
    game = timer_game(data)
    if game:
        game.timers.pop("hint", None)
    if game and game.state == "inviting" and not game.peer_has_script:
        key = (game.server, game.nick.lower())
        if key not in hinted:
            hinted.add(key)
            me = own_nick(game.server)
            text = weechat.string_eval_expression(
                opt("hint_message"), {},
                {"me": me, "nick": game.nick, "server": game.server}, {})
            weechat.command(server_buffer(game.server) or "",
                            "/msg -server %s %s %s" % (game.server, game.nick, text))
            game.message = "No answer from %s - sent a hint how to install wee4win" % game.nick
            game.draw()
    return weechat.WEECHAT_RC_OK


def invite_timeout_cb(data, remaining_calls):
    game = timer_game(data)
    if game:
        game.timers.pop("invite", None)
    if game and game.state == "inviting":
        send_ctcp(game.server, game.nick, "CANCEL", game.id)
        game.cleanup()
        game.state = "over"
        game.result = "%s did not answer - invitation cancelled" % game.nick
        game.draw()
    return weechat.WEECHAT_RC_OK


def anim_timer_cb(data, remaining_calls):
    name, token = data.rsplit("|", 1)
    game = find_game(name)
    if game and game.anim and str(game.anim_token) == token:
        col, row, target, player = game.anim
        if row >= target or int(remaining_calls) == 0:
            game.anim = None
        else:
            game.anim = (col, row + 1, target, player)
        game.draw()
    return weechat.WEECHAT_RC_OK


def ai_cb(data, command, rc, out, err):
    name, game_id, _ = data.split("|", 2)
    game = find_game(name)
    if game is None or game.id != game_id:
        return weechat.WEECHAT_RC_OK
    game.ai_output += out or ""
    game.ai_error = getattr(game, "ai_error", "") + (err or "")
    rc = int(rc)
    if rc >= 0 or rc == weechat.WEECHAT_HOOK_PROCESS_ERROR:
        game.ai_hook = ""
        try:
            tokens = game.ai_output.split()
            col = int(tokens[0])
            value = int(tokens[1]) if len(tokens) > 1 else 0
        except (ValueError, IndexError):
            col, value = -1, 0
        if game.state == "playing" and game.turn != game.me:
            if col < 0 or free_row(game.board, col) < 0:
                # should not happen: show why instead of hiding it
                reason = "timeout" if rc == weechat.WEECHAT_HOOK_PROCESS_ERROR \
                    else "no valid move (rc %d)" % rc
                error("computer: %s, playing a random move; output: %r, errors: %s"
                      % (reason, game.ai_output[:200], game.ai_error.strip()[-500:]))
                col = random.choice([c for c in range(game.cols)
                                     if game.board[0][c] == 0])
                game.drop(col, game.turn)
                game.message = "Computer error (see core buffer) - random move"
                game.draw()
            else:
                game.drop(col, game.turn)
                game.computer_comment_move(value)
            game.notify()
    return weechat.WEECHAT_RC_OK


def analyse_cb(data, command, rc, out, err):
    name, game_id, task, _ = data.split("|", 3)
    kind, moves = task.split(":")
    game = find_game(name)
    if game is None or game.id != game_id or kind not in game.analysis:
        return weechat.WEECHAT_RC_OK
    entry = game.analysis[kind]
    entry[1] += out or ""
    if int(rc) == -1:
        return weechat.WEECHAT_RC_OK        # still running
    game.analysis.pop(kind, None)
    if str(game.moves) != moves or game.state != "playing":
        return weechat.WEECHAT_RC_OK        # board changed meanwhile
    try:
        col, value = [int(v) for v in entry[1].split()]
    except ValueError:
        game.message = "%s failed" % ("Hint" if kind == "hint" else "Mind reading")
        game.draw()
        return weechat.WEECHAT_RC_OK
    if col < 0:
        return weechat.WEECHAT_RC_OK
    if kind == "hint":
        game.hint_col = col
        game.cursor = col
        game.message = "\U0001f4a1 hint: column %d (%s)" % (col + 1, describe_value(value))
    else:
        game.mind_col = col
        who = "the computer" if game.kind == "computer" else game.name_of(3 - game.turn)
        game.message = "\U0001f52e %s would like to play column %d" % (who, col + 1)
    game.draw()
    return weechat.WEECHAT_RC_OK


def buffer_input_cb(data, buffer, input_data):
    game = game_by_buffer(buffer)
    if game is None:
        return weechat.WEECHAT_RC_OK
    text = input_data.strip().lower()
    if text not in ("q", "quit", "close"):
        game.confirm_quit = False
    if text in [str(c) for c in range(1, game.cols + 1)]:
        game.my_move(int(text) - 1)
    elif text in ("r", "rematch"):
        rematch(game)
    elif text in ("a", "accept"):
        if game.kind == "irc":
            accept(game)
    elif text in ("d", "decline"):
        if game.kind == "irc":
            decline(game)
    elif text in ("h", "hint"):
        game.request_hint()
    elif text in ("u", "undo"):
        game.undo()
    elif text in ("m", "mind"):
        game.toggle_mind()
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
        return weechat.WEECHAT_RC_OK
    else:
        game.message = ("Unknown input - type 1-%d to drop; chat: /wee4win say <text>"
                        % game.cols)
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
        x = int(hashtable.get("_chat_line_x", "-1"))
        y = int(hashtable.get("_chat_line_y", "-1"))
    except ValueError:
        return weechat.WEECHAT_RC_OK
    if Y_MARKER <= y <= game.y_positions()[0] and x >= MARGIN:
        col = (x - MARGIN) // game.layout()[2]
        if 0 <= col < game.cols:
            game.cursor = col
            game.my_move(col)
    return weechat.WEECHAT_RC_OK


def redraw_signal_cb(data, signal, signal_data):
    """Terminal resized or buffer switched: redraw (display size "auto")."""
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
# commands
# ----------------------------------------------------------------------------

def rematch(game):
    if game.state in ("playing", "inviting"):
        game.message = "The game is still running"
        game.draw()
        return
    if game.kind == "irc":
        if game.incoming:
            accept(game)
        else:
            invite(game.server, game.nick, rematch_game=game)
    else:
        game.start_round(new_id(), 3 - game.me if game.kind == "computer" else 1,
                         "playing")


def resign(game):
    if game.state != "playing":
        return
    if game.kind == "irc":
        send_ctcp(game.server, game.nick, "RESIGN", game.id)
    game.cleanup()
    game.state = "over"
    if game.kind != "local":
        game.score["opponent"] += 1
    game.result = "You resigned"
    game.draw()


def change_size(value, game=None):
    """Set display size: 1-4, auto, + (bigger) or - (smaller)."""
    value = value.strip().lower()
    if value in ("+", "-"):
        if opt("size") == "auto":
            current = game.last_size if game else 1
        else:
            try:
                current = max(1, min(MAX_DISPLAY, int(opt("size"))))
            except ValueError:
                current = 1
        value = str(max(1, min(MAX_DISPLAY, current + (1 if value == "+" else -1))))
    if value not in [str(n) for n in range(1, MAX_DISPLAY + 1)] + ["auto"]:
        return False
    weechat.config_set_plugin("size", value)
    for g in games.values():        # config_cb redraws too; be explicit for safety
        g.draw()
    if game:
        game.message = "Display size: %s (+/- + Enter to change)" % value
        game.draw()
    return True


def player_nick(buffer):
    """IRC nick of the player: from the buffer, else from a connected server."""
    nick = weechat.buffer_get_string(buffer, "localvar_nick") if buffer else ""
    if nick:
        return nick
    infolist = weechat.infolist_get("irc_server", "", "")
    if infolist:
        while weechat.infolist_next(infolist):
            if weechat.infolist_integer(infolist, "is_connected"):
                nick = weechat.infolist_string(infolist, "nick")
                if nick:
                    break
        weechat.infolist_free(infolist)
    return nick


def new_local_game(kind, level="medium", buffer=""):
    name = "%s.%s" % (SCRIPT_NAME, kind)
    game = games.get(name)
    nick = player_nick(buffer)
    if game and buffer_alive(game.buffer):
        game.level = level
        game.player_name = nick or game.player_name
        if game.state == "over":
            rematch(game)
        game.open()
        return
    game = Game(kind, level=level)
    game.player_name = nick
    game.open()
    game.start_round(new_id(), 1, "playing")


def cmd_wee4win(data, buffer, args):
    argv = args.split()
    sub = argv[0].lower() if argv else ""
    game = game_by_buffer(buffer)

    if sub == "invite":
        nick = argv[1] if len(argv) > 1 else ""
        server = weechat.buffer_get_string(buffer, "localvar_server")
        if "-server" in argv:
            index = argv.index("-server")
            server = argv[index + 1] if index + 1 < len(argv) else ""
        if not nick or nick.startswith("-"):
            error("/wee4win invite <nick> [-server <server>]")
            return weechat.WEECHAT_RC_ERROR
        if not server or not own_nick(server):
            error("not connected to an IRC server (use -server <server>)")
            return weechat.WEECHAT_RC_ERROR
        if same_nick(nick, own_nick(server)):
            error("you cannot play against yourself - try /wee4win local")
            return weechat.WEECHAT_RC_ERROR
        invite(server, nick)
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
    elif sub == "computer":
        level = argv[1].lower() if len(argv) > 1 else opt("level")
        if level not in LEVELS:
            error("unknown level \"%s\" (easy, medium, hard)" % level)
            return weechat.WEECHAT_RC_ERROR
        new_local_game("computer", level, buffer)
    elif sub == "local":
        new_local_game("local")
    elif sub == "size":
        if len(argv) < 2 or not change_size(argv[1], game):
            error("/wee4win size <1|2|3|4|auto|+|->")
            return weechat.WEECHAT_RC_ERROR
    elif sub == "list":
        if not games:
            info("no games")
        for name, g in sorted(games.items()):
            info("%s: %s, score %d:%d%s" % (
                g.buffer_name(), g.state, g.score["me"], g.score["opponent"],
                " (invitation pending)" if g.incoming else ""))
    elif sub == "say":
        if game is None:
            error("/wee4win say must be used in a game buffer")
            return weechat.WEECHAT_RC_ERROR
        game.say(args.split(None, 1)[1] if len(argv) > 1 else "")
    elif sub in ("hint", "undo", "mind"):
        if game is None:
            error("/wee4win %s must be used in a game buffer" % sub)
            return weechat.WEECHAT_RC_ERROR
        {"hint": game.request_hint, "undo": game.undo, "mind": game.toggle_mind}[sub]()
    elif sub in ("left", "right", "drop", "move", "rematch", "resign"):
        if game is None:
            error("/wee4win %s must be used in a game buffer" % sub)
            return weechat.WEECHAT_RC_ERROR
        if sub == "left":
            game.cursor = (game.cursor - 1) % game.cols
            game.draw()
        elif sub == "right":
            game.cursor = (game.cursor + 1) % game.cols
            game.draw()
        elif sub == "drop":
            game.my_move(game.cursor)
        elif sub == "move":
            try:
                col = int(argv[1]) - 1
            except (IndexError, ValueError):
                col = -1
            if not 0 <= col < game.cols:
                error("/wee4win move <1-%d>" % game.cols, buffer)
                return weechat.WEECHAT_RC_ERROR
            game.my_move(col)
        elif sub == "rematch":
            rematch(game)
        else:
            resign(game)
    else:
        weechat.command(buffer, "/help %s" % SCRIPT_NAME)
    return weechat.WEECHAT_RC_OK


HELP = """\
  invite: invite a nick to a game (server of the current buffer or -server);
          if the nick does not answer within hint_delay seconds (script not
          installed), a short message explains how to install wee4win
  accept: accept an invitation (in the game buffer: a + Enter)
 decline: decline an invitation (in the game buffer: d + Enter)
computer: play against the computer (level: easy, medium, hard)
   local: two players at one keyboard
     say: send a chat message to the opponent (or talk to the computer); it is
          only shown in the game buffers (hidden CTCP, not in the query or
          the logs); text typed without /wee4win say is never sent;
          quotes are optional: /wee4win say "h"
    hint: cheat: show the best column (visible to IRC opponents)
    undo: cheat: take back the last move (computer and local games)
    mind: cheat: mind reading on/off (computer and local games)
    size: display size of the board: 1, 2, 3, 4, auto, + (bigger), - (smaller);
          can be changed at any time, also during a game (it is a personal
          setting, the opponent does not see it)
    list: list games
    left/right/drop/move: choose column / drop piece (for key bindings)
 rematch: new game against the same opponent (alt+r); the player who did not
          start the last game starts
  resign: give up the current game

Keys in the game buffer:
  left / right      choose column
  down              drop the piece
  1-9 + Enter       drop the piece in the column
  mouse click       drop the piece in the clicked column
  alt+r             rematch (or accept a rematch)
  a / d + Enter     accept / decline an invitation
                    (accept automatically: option auto_accept)
  + / - + Enter     bigger / smaller display (also: s 1 ... s 4, s auto)
  h + Enter, alt+h  cheat: hint - the engine shows the best column (star);
                    in IRC games the opponent sees that you used a hint
  u + Enter, alt+u  cheat: take back your last move (computer, local)
  m + Enter         cheat: mind reading on/off - shows the column the
                    opponent would like to play (computer, local)
  q + Enter         close the game buffer (during an IRC game: asks first,
                    because closing resigns the game)

IRC games use private CTCP messages "WEE4WIN" (not displayed). Both players
need this script with the same protocol version; an invitation from an
incompatible version is declined automatically with a message for both
players. The title of the game buffer shows the opponent's version.
Closing the game buffer during a game resigns it.

Protection: invitations are only taken from nicks in option allow_invites
("*" = everybody, empty = nobody), at most invite_limit per minute, 3 per
nick and 5 unanswered at the same time; anything more is ignored without an
answer. Chat messages of an opponent are limited to 5 in 10 seconds.

The computer runs in a forked process (hook_process "func:"), so WeeChat is
never blocked while it is thinking.

The board size (options rows and columns, 4-9, default 7x6) applies to new
games; in IRC games the board of the inviting player is used. The display
size (option size: 1, 2, 3, 4 or auto) is a personal setting: every player
can use his own (e.g. 1 on a phone, 3 on a desktop), even in the same game.
With size 2 to 4 the pieces are round (option shape).

Colors and piece characters can be changed with the options
plugins.var.python.wee4win.color_* and .piece / .empty / .marker,
the animation of the falling piece with .animation and .animation_speed.

Examples:
  play against FlashCode on the server of the current buffer:
    /wee4win invite FlashCode
  play against someone on another server:
    /wee4win invite FlashCode -server libera
  accept or decline an invitation:
    /wee4win accept FlashCode
    /wee4win decline FlashCode
  accept invitations of friends automatically and open the game buffer:
    /set plugins.var.python.wee4win.auto_accept "FlashCode,nils*"
  accept all invitations automatically, but open the buffer in the background:
    /set plugins.var.python.wee4win.auto_accept "*"
    /set plugins.var.python.wee4win.auto_accept_switch off
  play against the computer:
    /wee4win computer
    /wee4win computer hard
  two players at one keyboard:
    /wee4win local
  use your own colors and ASCII pieces:
    /set plugins.var.python.wee4win.color_me lightgreen
    /set plugins.var.python.wee4win.color_opponent lightmagenta
    /set plugins.var.python.wee4win.piece O
  bigger display and a bigger board (8 columns, 7 rows):
    /set plugins.var.python.wee4win.size 2
    /set plugins.var.python.wee4win.columns 8
    /set plugins.var.python.wee4win.rows 7
  biggest display that fits into the terminal:
    /wee4win size auto
  bigger / smaller display during a game (in the game buffer):
    + (Enter)
    - (Enter)
  turn off the animation:
    /set plugins.var.python.wee4win.animation off
  chat with the opponent (in the game buffer):
    /wee4win say good luck!
    /wee4win say "?"
  the computer should call you by another name:
    /set plugins.var.python.wee4win.player_name Nils
  the computer should not comment the game:
    /set plugins.var.python.wee4win.computer_talk off
  cheat a little against the computer:
    /wee4win hint
    /wee4win undo
    /wee4win mind
  short alias:
    /alias add w4w /wee4win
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
            "invite <nick> [-server <server>] || accept [<nick>] || decline [<nick>]"
            " || computer [easy|medium|hard] || local || size 1|2|3|4|auto|+|- || list"
            " || left || right || drop || move <column> || rematch || resign"
            " || hint || undo || mind || say <text>",
            HELP,
            "invite %(nicks) -server %(irc_servers)"
            " || accept || decline || computer easy|medium|hard || local"
            " || size 1|2|3|4|auto|+|- || list"
            " || left || right || drop || move 1|2|3|4|5|6|7|8|9 || rematch || resign"
            " || hint || undo || mind || say",
            "cmd_wee4win", "")
        weechat.hook_modifier("irc_in2_privmsg", "privmsg_modifier_cb", "")
        weechat.hook_signal("*,irc_in2_nick", "nick_signal_cb", "")
        weechat.hook_signal("*,irc_in2_quit", "quit_signal_cb", "")
        weechat.hook_hsignal("wee4win_mouse", "mouse_cb", "")
        weechat.hook_signal("signal_sigwinch", "redraw_signal_cb", "")
        weechat.hook_signal("buffer_switch", "redraw_signal_cb", "")
        weechat.hook_signal("window_switch", "redraw_signal_cb", "")
        weechat.hook_config("plugins.var.python.%s.*" % SCRIPT_NAME, "config_cb", "")
        weechat.key_bind("mouse", {MOUSE_KEY: MOUSE_CMD})
