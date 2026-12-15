#
# SPDX-FileCopyrightText: 2008-2025 Sébastien Helleu <flashcode@flashtux.org>
# SPDX-FileCopyrightText: 2009 drubin <drubin@smartcube.co.za>
# SPDX-FileCopyrightText: 2010-2011 Trashlord <dornenreich666@gmail.com>
# SPDX-FileCopyrightText: 2026 nils_2 <weechatter@arcor.de>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#

"""Tetris game for WeeChat, yeah! Now with a battle mode against IRC users."""

SCRIPT_NAME = "weetris"
SCRIPT_AUTHOR = "Sébastien Helleu <flashcode@flashtux.org>"
SCRIPT_VERSION = "2.0"
SCRIPT_LICENSE = "GPL3"
SCRIPT_DESC = "Tetris game for WeeChat, yeah! (solo or battle against IRC users)"

import_ok = True

try:
    import weechat
except ImportError:
    print("This script must be run under WeeChat.")
    print("Get WeeChat now at: https://weechat.org/")
    import_ok = False

try:
    import fnmatch
    import random
    import re
    import time
except ImportError as exc:
    print(f"Missing package(s) for {SCRIPT_NAME}: {exc}")
    import_ok = False

GAME_WIDTH = 10
GAME_HEIGHT = 20

MAX_LEVEL = 10

START_Y = 0

PIECES = (
    1024 + 512 + 64 + 32,  # O
    2048 + 1024 + 512 + 256,  # I
    2048 + 1024 + 512 + 64,  # T
    2048 + 1024 + 512 + 128,  # L
    2048 + 1024 + 512 + 32,  # J
    1024 + 512 + 128 + 64,  # S
    2048 + 1024 + 64 + 32,  # Z
)
GARBAGE_PIECE = 7  # color index of garbage lines (battle mode)
PIECE_COLOR = {
    # < 256 colors
    False: [
        "yellow",  # O
        "lightcyan",  # I
        "magenta",  # T
        "brown",  # L
        "blue",  # J
        "green",  # S
        "red",  # Z
        "darkgray",  # garbage
    ],
    # >= 256 colors
    True: [
        "yellow",  # O
        "lightcyan",  # I
        "magenta",  # T
        "172",  # L
        "blue",  # J
        "green",  # S
        "red",  # Z
        "240",  # garbage
    ],
}
PIECE_X_INC = (3, 2, 1, 0, 3, 2, 1, 0, 3, 2, 1, 0, 3, 2, 1, 0)
PIECE_Y_INC = (3, 3, 3, 3, 2, 2, 2, 2, 1, 1, 1, 1, 0, 0, 0, 0)
PIECE_ROTATION = (
    4096,
    256,
    16,
    1,
    8192,
    512,
    32,
    2,
    16384,
    1024,
    64,
    4,
    32768,
    2048,
    128,
    8,
)

# ---------------------------------          ---------------------------------
# |       |       |       |       |          |       |       |       |       |
# | 32768 | 16384 |  8192 |  4096 |          |     8 |   128 |  2048 | 32768 |
# |       |       |       |       |          |       |       |       |       |
# ---------------------------------          ---------------------------------
# |       |       |       |       |          |       |       |       |       |
# |  2048 |  1024 |   512 |   256 |          |     4 |    64 |  1024 | 16384 |
# |       |       |       |       |  after   |       |       |       |       |
# ---------------------------------  rotate  ---------------------------------
# |       |       |       |       |          |       |       |       |       |
# |   128 |    64 |    32 |    16 |  =====>  |     2 |    32 |   512 |  8192 |
# |       |       |       |       |          |       |       |       |       |
# ---------------------------------          ---------------------------------
# |       |       |       |       |          |       |       |       |       |
# |     8 |     4 |     2 |     1 |          |     1 |    16 |   256 |  4096 |
# |       |       |       |       |          |       |       |       |       |
# ---------------------------------          ---------------------------------

weetris = {
    # will be set to True if 256 colors are supported by the terminal
    "256colors": False,
    "buffer": "",
    "timer": "",
    "level": 1,
    "matrix": [],
    "matrix_next": [],
    "playing": False,
    "paused": False,
    "lines": 0,
    "piece_x": 0,
    "piece_y": 0,
    "piece_number": -1,
    "next_piece_number": -1,
    "piece_form": 0,
    "best_level": 1,
    "best_lines": 0,
    "play_start_time": 0,
    "pause_start_time": 0,
    "time_display_timer": "",
    # random generator for the pieces (battle: same seed for both players)
    "rng": random.Random() if import_ok else None,
    # remaining pieces of the current "bag" (option randomizer = bag)
    "bag": [],
    "unloading": False,
}

# script options
weetris_settings_default = {
    "display_next_piece": (
        "on",
        "display the next piece",
    ),
    "key_down_slow": (
        "on",
        "the key arrow down moves the piece slowly: one position, and ctrl+down "
        "moves directly to the bottom; if disabled, the two keys are "
        "reversed",
    ),
    "randomizer": (
        "bag",
        'order of the pieces: "bag" = the 7 pieces are shuffled and come one '
        "after the other, then they are shuffled again (no long waits for a "
        'piece, like modern tetris games), "random" = each piece is drawn at '
        "random (classic); a battle always uses bag",
    ),
    "allow_invites": (
        "*",
        'battle: who may invite you: "*" = everybody, empty = nobody '
        "(invitations are ignored without an answer), or a comma separated list "
        "of nicks, wildcard * allowed",
    ),
    "invite_limit": (
        "5",
        "battle: max invitations per minute from all nicks together; more are "
        "ignored (protection against invitation floods)",
    ),
    "invite_timeout": (
        "300",
        "battle: seconds after which an unanswered invitation is cancelled",
    ),
    "hint_delay": (
        "20",
        "battle: seconds to wait for an answer of the invited nick before "
        "sending the install hint (0 = never send it)",
    ),
    "hint_message": (
        "${me} invites you to a battle of weetris (tetris) in WeeChat. To play, "
        "install the script: /script install weetris.py -- then: "
        "/weetris accept ${me}",
        "battle: message sent once to an invited nick who does not have the "
        "script (evaluated, variables: ${me}, ${nick}, ${server})",
    ),
}
weetris_settings = {}


def buffer_title():
    """Return the buffer title (keys depend on option key_down_slow)."""
    slow = weetris_settings.get("key_down_slow", "on") == "on"
    bottom_key = "ctrl-down" if slow else "down"
    return (
        f"{SCRIPT_NAME} {SCRIPT_VERSION} - enjoy!  |  "
        "Keys: arrows: "
        f"move/rotate ({bottom_key}: bottom), "
        "alt-n: new game / rematch, "
        "alt-p: pause  |  "
        "Input: q = quit, a = accept battle, d = decline battle  |  "
        "Battle: /weetris invite <nick>, chat: /weetris say <text>"
    )


def weetris_config_cb(data, option, value):
    """Called when a script option is changed."""
    pos = option.rfind(".")
    if pos > 0:
        name = option[pos + 1 :]
        if name in weetris_settings:
            weetris_settings[name] = value
            if name == "key_down_slow" and weetris["buffer"]:
                weechat.buffer_set(weetris["buffer"], "title", buffer_title())
    return weechat.WEECHAT_RC_OK


def buffer_input_cb(data, buf, input_data):
    """Input on weetris buffer."""
    text = input_data.strip().lower()
    if text == "q":
        weechat.buffer_close(weetris["buffer"])
    elif text in ("a", "accept"):
        battle_accept()
    elif text in ("d", "decline"):
        battle_decline()
    else:
        battle_message("Unknown input - chat with: /weetris say <text>")
    return weechat.WEECHAT_RC_OK


def stop_game():
    """Stop the current game (timers off, not playing)."""
    weetris["playing"] = False
    weetris["paused"] = False
    if weetris["timer"]:
        weechat.unhook(weetris["timer"])
        weetris["timer"] = ""
    if weetris["time_display_timer"]:
        weechat.unhook(weetris["time_display_timer"])
        weetris["time_display_timer"] = ""


def buffer_close_cb(data, buf):
    """Weetris buffer closed (oh no, why?)."""
    if not weetris["unloading"]:
        battle_leave()
    weetris["buffer"] = ""
    stop_game()
    weetris["play_start_time"] = 0
    weechat.prnt("", "Thank you for playing WeeTris!")
    return weechat.WEECHAT_RC_OK


def get_piece_block(value):
    """
    Return a string with a single block of a piece
    (spaces with background color).
    """
    if value < 0:
        block = weechat.color(",default")
    else:
        block = weechat.color("," + PIECE_COLOR[weetris["256colors"]][value])
    return block + "  "


def display_line(y):
    """Display a line of the matrix."""
    line = " │"
    if weetris["paused"]:
        if y == GAME_HEIGHT // 2:
            spaces_before = ((GAME_WIDTH * 2) - 6) // 2
            spaces_after = (GAME_WIDTH * 2) - 6 - spaces_before
            line += (" " * spaces_before) + "PAUSED" + (" " * spaces_after)
        else:
            line += "  " * GAME_WIDTH
    else:
        for x in range(GAME_WIDTH):
            line += get_piece_block(weetris["matrix"][y][x])
    line += weechat.color(",default") + "│"
    next_width = 0  # visible width of the "next piece" area
    if weetris["playing"] and weetris_settings["display_next_piece"] == "on":
        if y == 0:
            line += "    Next: "
            next_width = 10
        elif 1 <= y <= 4:
            line += "    "
            for x in range(4):
                line += get_piece_block(weetris["matrix_next"][y - 1][x])
            line += weechat.color(",default")
            next_width = 12
    if battle_board_visible():
        line += " " * (OPPONENT_X - next_width) + opponent_line(y)
    weechat.prnt_y(weetris["buffer"], START_Y + y + 1, line)


def weetris_display_playing_time_cb(data, remaining_calls):
    """Callback of timer to display the playing time."""
    if weetris["paused"]:
        return weechat.WEECHAT_RC_OK
    total_seconds = time.time() - weetris["play_start_time"]
    minutes = int(total_seconds // 60)
    seconds = int(total_seconds % 60)
    weechat.prnt_y(
        weetris["buffer"],
        START_Y + GAME_HEIGHT + 6,
        f" Playing time : {minutes:02d}:{seconds:02d}",
    )
    return weechat.WEECHAT_RC_OK


def display_level_lines():
    """Display the current level and number of lines."""
    str_lines = "lines" if weetris["lines"] > 1 else "line"
    list_info = [
        f"Level {weetris['level']:-3d} {weetris['lines']:6d} {str_lines}",
        "-" * (1 + (GAME_WIDTH * 2) + 1),
        f"Highest level: {weetris['best_level']}",
        f"Max lines    : {weetris['best_lines']}",
    ]
    for y, info in enumerate(list_info):
        weechat.prnt_y(weetris["buffer"], START_Y + GAME_HEIGHT + 2 + y, " " + info)


def display_piece(display):
    """Display (or hide) the current piece."""
    value = weetris["piece_number"] if display else -1
    for i in range(16):
        if weetris["piece_form"] & (1 << i):
            x2 = weetris["piece_x"] + PIECE_X_INC[i]
            y2 = weetris["piece_y"] + PIECE_Y_INC[i]
            weetris["matrix"][y2][x2] = value


def display_all():
    """Display everything on the weetris buffer."""
    if not weetris["buffer"]:
        return
    display_piece(True)
    top = " ┌" + ("──" * GAME_WIDTH) + "┐"
    bottom = " └" + ("──" * GAME_WIDTH) + "┘"
    if battle_board_visible():
        top += " " * OPPONENT_X + "  ┌" + ("─" * GAME_WIDTH) + "┐ " + battle["nick"]
        bottom += " " * OPPONENT_X + "  └" + ("─" * GAME_WIDTH) + "┘"
    weechat.prnt_y(weetris["buffer"], START_Y, top)
    for y in range(GAME_HEIGHT):
        display_line(y)
    weechat.prnt_y(weetris["buffer"], START_Y + GAME_HEIGHT + 1, bottom)
    display_piece(False)
    display_battle()


def random_piece():
    """Return a random piece number (7-bag or pure random, see "randomizer")."""
    use_bag = (
        battle["state"] == "playing"
        or weetris_settings.get("randomizer", "bag") != "random"
    )
    if not use_bag:
        return weetris["rng"].randint(0, len(PIECES) - 1)
    if not weetris["bag"]:
        weetris["bag"] = list(range(len(PIECES)))
        weetris["rng"].shuffle(weetris["bag"])
    return weetris["bag"].pop()


def set_matrix_next():
    """Set the matrix for the next piece."""
    weetris["matrix_next"] = [[-1] * 4 for i in range(4)]
    number = weetris["next_piece_number"]
    form = PIECES[number]
    for i in range(16):
        if form & (1 << i):
            weetris["matrix_next"][PIECE_Y_INC[i]][PIECE_X_INC[i]] = number


def set_new_form():
    """Choose a new random form."""
    if weetris["next_piece_number"] < 0:
        weetris["next_piece_number"] = random_piece()
    weetris["piece_number"] = weetris["next_piece_number"]
    weetris["next_piece_number"] = random_piece()
    set_matrix_next()
    weetris["piece_form"] = PIECES[weetris["piece_number"]]
    weetris["piece_x"] = (GAME_WIDTH // 2) - 2
    weetris["piece_y"] = 0


def init_timer():
    """Initialize timer."""
    if weetris["timer"]:
        weechat.unhook(weetris["timer"])
    delay = max(100, 700 - ((weetris["level"] - 1) * 60))
    weetris["timer"] = weechat.hook_timer(delay, 0, 0, "weetris_timer_cb", "")


def new_game(seed=None):
    """New game (seed: same sequence of pieces for both players of a battle)."""
    weetris["rng"] = random.Random(seed) if seed is not None else random.Random()
    weetris["bag"] = []
    weechat.prnt_y(weetris["buffer"], START_Y + GAME_HEIGHT + 2, "")
    weetris["matrix"] = [[-1] * GAME_WIDTH for i in range(GAME_HEIGHT)]
    weetris["next_piece_number"] = -1
    set_new_form()
    weetris["playing"] = True
    weetris["paused"] = False
    weetris["lines"] = 0
    weetris["level"] = 1
    weetris["play_start_time"] = time.time()
    weechat.prnt_y(
        weetris["buffer"], START_Y + GAME_HEIGHT + 6, " Playing time : 00:00"
    )
    init_timer()
    if weetris["time_display_timer"]:
        weechat.unhook(weetris["time_display_timer"])
    weetris["time_display_timer"] = weechat.hook_timer(
        1000,
        0,
        0,
        "weetris_display_playing_time_cb",
        "",
    )
    display_all()
    display_level_lines()


def rotation(form):
    """Rotate a form."""
    new_form = 0
    for i in range(16):
        if form & (1 << i):
            new_form |= PIECE_ROTATION[i]
    return new_form


def is_possible(new_x, new_y, new_form):
    """Check if the "new_form" can be moved to position (new_x, new_y)."""
    for i in range(16):
        if not new_form & (1 << i):
            continue
        x = new_x + PIECE_X_INC[i]
        y = new_y + PIECE_Y_INC[i]
        if (
            x < 0
            or x >= GAME_WIDTH
            or y < 0
            or y >= GAME_HEIGHT
            or weetris["matrix"][y][x] >= 0
        ):
            return 0
    return 1


def remove_completed_lines():
    """Remove completed lines, return the number of lines removed."""
    y = GAME_HEIGHT - 1
    lines_removed = 0
    while y >= 0:
        if -1 not in weetris["matrix"][y]:
            for i in range(y, -1, -1):
                if i == 0:
                    weetris["matrix"][i] = [-1] * GAME_WIDTH
                else:
                    weetris["matrix"][i] = weetris["matrix"][i - 1]
            # Removes the line and increases the number of lines made
            # in the game in "lines"
            weetris["lines"] += 1
            lines_removed += 1
            if weetris["lines"] > weetris["best_lines"]:
                set_best("max_lines", weetris["lines"])
                weetris["best_lines"] = weetris["lines"]
        else:
            y -= 1
    if lines_removed:
        new_level = min(MAX_LEVEL, (weetris["lines"] // 10) + 1)
        if new_level != weetris["level"]:
            # Next level
            weetris["level"] = new_level
            if weetris["level"] > weetris["best_level"]:
                set_best("max_level", weetris["level"])
                weetris["best_level"] = weetris["level"]
            init_timer()
        display_level_lines()
    return lines_removed


def end_of_piece():
    """End of a piece (it can not go down any more)."""
    display_piece(True)
    # completed lines are removed BEFORE the next piece is placed: a line
    # removed at the top can make room for it
    lines_removed = remove_completed_lines()
    topped_out = False
    if battle["state"] == "playing":
        battle_send_garbage(lines_removed)
        topped_out = battle_apply_garbage()
        battle_send_board()
    set_new_form()
    if not topped_out and is_possible(
        weetris["piece_x"], weetris["piece_y"], weetris["piece_form"]
    ):
        return
    weetris["piece_form"] = 0
    stop_game()
    weechat.prnt_y(
        weetris["buffer"],
        START_Y + GAME_HEIGHT + 2,
        f">> End of game, score: {weetris['lines']} lines, "
        f"level {weetris['level']} (alt-n to restart) <<",
    )
    if battle["state"] == "playing":
        battle_lost()


def weetris_init(start=True, switch=True):
    """Initialize weetris (start: start a solo game)."""
    keys = {
        "up": "up",
        "down": "down",
        "ctrl-down": "bottom",
        "left": "left",
        "right": "right",
        "meta-n": "new_game",
        "meta-p": "pause",
    }
    weetris["buffer"] = weechat.buffer_search("python", "weetris")
    if not weetris["buffer"]:
        weetris["buffer"] = weechat.buffer_new(
            "weetris", "buffer_input_cb", "", "buffer_close_cb", ""
        )
    if weetris["buffer"]:
        weechat.buffer_set(weetris["buffer"], "type", "free")
        weechat.buffer_set(weetris["buffer"], "title", buffer_title())
        weechat.buffer_set(weetris["buffer"], "localvar_set_type", "weetris")
        for key, action in keys.items():
            weechat.buffer_set(
                weetris["buffer"], f"key_bind_{key}", f"/weetris {action}"
            )
        if start:
            new_game()
        else:
            if not weetris["matrix"]:
                weetris["matrix"] = [[-1] * GAME_WIDTH for i in range(GAME_HEIGHT)]
            display_all()
            display_level_lines()
        if switch:
            weechat.buffer_set(weetris["buffer"], "display", "1")


def run_action(action):
    """Run an action, when a key is pressed on weetris buffer."""
    if action == "rotate":
        new_form = rotation(weetris["piece_form"])
        if is_possible(weetris["piece_x"], weetris["piece_y"], new_form):
            weetris["piece_form"] = new_form
            display_all()
    elif action == "left":
        if is_possible(
            weetris["piece_x"] - 1, weetris["piece_y"], weetris["piece_form"]
        ):
            weetris["piece_x"] -= 1
            display_all()
    elif action == "right":
        if is_possible(
            weetris["piece_x"] + 1, weetris["piece_y"], weetris["piece_form"]
        ):
            weetris["piece_x"] += 1
            display_all()
    elif action == "down":
        if is_possible(
            weetris["piece_x"], weetris["piece_y"] + 1, weetris["piece_form"]
        ):
            weetris["piece_y"] += 1
        else:
            end_of_piece()
        display_all()
    elif action == "bottom":
        while is_possible(
            weetris["piece_x"], weetris["piece_y"] + 1, weetris["piece_form"]
        ):
            weetris["piece_y"] += 1
        end_of_piece()
        display_all()


def weetris_cmd_cb(data, buf, args):
    """Callback for command /weetris."""
    argv = args.split()
    if argv and argv[0] in ("invite", "accept", "decline", "say", "solo"):
        return battle_command(buf, argv, args)

    if weetris["buffer"]:
        weechat.buffer_set(weetris["buffer"], "display", "1")
    else:
        weetris_init()  # starts a new game
        if args == "new_game":
            return weechat.WEECHAT_RC_OK

    if args == "new_game":
        if battle["state"]:
            battle_new_game()
        else:
            new_game()
    elif args == "pause":
        if battle["state"] in ("playing", "countdown"):
            battle_message("No pause in a battle!")
        elif weetris["playing"]:
            weetris["paused"] = not weetris["paused"]
            if weetris["paused"]:
                weetris["pause_start_time"] = time.time()
            else:
                # the pause does not count as playing time
                pause = time.time() - weetris["pause_start_time"]
                weetris["play_start_time"] += pause
            display_all()
    else:
        if weetris["playing"] and not weetris["paused"]:
            key_slow_down = weetris_settings["key_down_slow"] == "on"
            actions = {
                "up": "rotate",
                "left": "left",
                "right": "right",
                "down": "down" if key_slow_down else "bottom",
                "bottom": "bottom" if key_slow_down else "down",
            }
            action = actions.get(args)
            if action:
                run_action(action)
    return weechat.WEECHAT_RC_OK


def weetris_timer_cb(data, remaining_calls):
    """Weetris timer callback."""
    if weetris["buffer"] and weetris["playing"] and not weetris["paused"]:
        if is_possible(
            weetris["piece_x"], weetris["piece_y"] + 1, weetris["piece_form"]
        ):
            weetris["piece_y"] += 1
        else:
            end_of_piece()
        display_all()
    return weechat.WEECHAT_RC_OK


def get_best(name, default=0):
    """Get the best level/lines."""
    value = weechat.config_get_plugin(name)
    return int(value) if value else default


def set_best(name, value):
    """Set the best level/lines."""
    weechat.config_set_plugin(name, str(value))


# ----------------------------------------------------------------------------
# battle mode: two players on IRC, private CTCP messages "WEETRIS ..."
#
#   INVITE <id> <protocol> <seed> <script version> <capabilities>
#   HELLO <id> <protocol> <script version> <capabilities>  (automatic answer)
#   ACCEPT <id> / DECLINE <id> [busy|version] / CANCEL <id>
#   BOARD <id> <board> <lines> <level>   board: 3 hex digits per row (top first)
#   GARBAGE <id> <count> <hole>          garbage lines for the opponent
#   LOST <id> <lines> / RESIGN <id>
#   SAY <id> <text>                      chat, only shown in the weetris buffer
#
# Both players get the same sequence of pieces (same seed). Removing 2, 3 or
# 4 lines at once sends 1, 2 or 4 garbage lines to the opponent; they are added
# at the bottom of his board when his next piece is placed. Who tops out loses.
# ----------------------------------------------------------------------------

PROTOCOL = "WEETRIS"
PROTOCOL_VERSION = "1"
CAPABILITIES = ["battle", "chat"]
ID_RE = re.compile(r"^[A-Za-z0-9]{1,16}$")
BOARD_RE = re.compile(r"^[0-9a-f]{%d}$" % (GAME_HEIGHT * 3))
GARBAGE_FOR_LINES = {2: 1, 3: 2, 4: 4}
OPPONENT_X = 14  # columns between the board and the opponent's board
MAX_CHAT = 300
CHAT_LIMIT = (5, 10)  # chat: at most 5 messages in 10 seconds
MAX_INVITES_PER_NICK = 3  # invitations per nick and minute

battle = {
    "state": "",  # "", inviting, invited, countdown, playing, over
    "server": "",
    "nick": "",
    "id": "",
    "seed": 0,
    "incoming": None,  # (id, seed) of an invitation of the opponent
    "opp_rows": [0] * GAME_HEIGHT,
    "opp_lines": 0,
    "opp_level": 1,
    "garbage": [],  # (count, hole) not yet added to the board
    "score": {"me": 0, "opponent": 0},
    "message": "",
    "chat": [],
    "chat_times": [],
    "timers": {},
    "board_dirty": False,
    "countdown": 0,
    "peer_has_script": False,
    "peer_version": "",
    "peer_protocol": "",
    "peer_caps": None,
}
invite_log = []  # (time, server, nick) of accepted invitations
last_sent = {}  # server -> time of the last CTCP sent (anti-flood)
hinted = set()  # (server, nick) that already got the install hint


def opt(name):
    """Get a script option."""
    return weechat.config_get_plugin(name)


def int_opt(name, default):
    """Get a script option as integer."""
    try:
        return int(opt(name))
    except ValueError:
        return default


def new_id():
    """Return a new random game id."""
    return "".join(
        random.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(10)
    )


def own_nick(server):
    """Return the own nick on a server."""
    return weechat.info_get("irc_nick", server)


def same_nick(nick1, nick2):
    """Compare two nicks (case insensitive)."""
    return nick1.lower() == nick2.lower()


def clean_token(value, maxlen=16):
    """Version, protocol or capability from the network: only safe chars."""
    return re.sub(r"[^A-Za-z0-9._-]", "", value or "")[:maxlen]


def clean_text(text):
    """Chat text: no control characters (colors, CTCP), limited length."""
    return "".join(c for c in text if c >= " ")[:MAX_CHAT]


def parse_caps(value):
    """Parse capabilities of the opponent."""
    caps = (clean_token(cap, 32) for cap in (value or "").split(",")[:16])
    return [cap for cap in caps if cap]


def send_ctcp(server, nick, *args):
    """Send a CTCP request (not displayed locally, therefore /quote)."""
    payload = " ".join([PROTOCOL] + [str(arg) for arg in args])
    last_sent[server] = time.time()
    weechat.command("", f"/quote -server {server} PRIVMSG {nick} :\x01{payload}\x01")


def battle_board_visible():
    """Return True if the board of the opponent is displayed."""
    return battle["state"] in ("countdown", "playing", "over")


def opponent_line(y):
    """Return one line of the board of the opponent (one char per cell)."""
    bits = battle["opp_rows"][y]
    cells = "".join("█" if bits & (1 << x) else " " for x in range(GAME_WIDTH))
    return "  │" + weechat.color("darkgray") + cells + weechat.color("reset") + "│"


def battle_message(text):
    """Set the status message of the battle and display it."""
    battle["message"] = text
    display_battle()


def battle_status():
    """Return the status line of the battle."""
    if battle["message"]:
        return battle["message"]
    nick = battle["nick"]
    state = battle["state"]
    if state == "inviting":
        return f"Waiting for {nick} to accept the battle..."
    if state == "invited":
        return (
            f"{nick} invites you to a battle! a + Enter = accept, "
            "d + Enter = decline"
        )
    if state == "countdown":
        return f"Battle against {nick} starts in {battle['countdown']}..."
    if state == "over" and battle["incoming"]:
        return f"{nick} wants a rematch! a + Enter (or alt-n) to accept"
    return ""


def display_battle():
    """Display the battle info, the status and the last chat messages."""
    if not weetris["buffer"]:
        return
    y = START_Y + GAME_HEIGHT + 7
    info = ""
    if battle["state"]:
        info = (
            f"Battle vs {battle['nick']}: you {weetris['lines']} lines, "
            f"{battle['nick']} {battle['opp_lines']} lines  |  "
            f"score {battle['score']['me']}:{battle['score']['opponent']}"
        )
        pending = sum(count for count, _ in battle["garbage"])
        if pending:
            info += f"  |  incoming garbage: {pending}"
    weechat.prnt_y(weetris["buffer"], y, " " + info)
    weechat.prnt_y(
        weetris["buffer"],
        y + 1,
        " " + weechat.color("yellow") + battle_status() + weechat.color("reset"),
    )
    for i in range(3):
        text = " "
        chat = battle["chat"][-3:]
        if i < len(chat):
            when, mine, nick, message = chat[i]
            color = "lightcyan" if mine else "yellow"
            text = (
                f" {weechat.color('darkgray')}{when} {weechat.color(color)}<{nick}>"
                f"{weechat.color('reset')} {message}"
            )
        weechat.prnt_y(weetris["buffer"], y + 2 + i, text)


def battle_timer(name, seconds, callback, calls=1):
    """Start a battle timer (replaces a running timer with the same name)."""
    battle_cancel_timer(name)
    if seconds > 0:
        battle["timers"][name] = weechat.hook_timer(
            int(seconds * 1000), 0, calls, callback, battle["id"]
        )


def battle_cancel_timer(name=None):
    """Stop one or all battle timers."""
    for key in [name] if name else list(battle["timers"]):
        hook = battle["timers"].pop(key, None)
        if hook:
            weechat.unhook(hook)


def battle_reset(server, nick):
    """New opponent: reset the battle (and the score)."""
    battle_cancel_timer()
    battle.update(
        {
            "state": "",
            "server": server,
            "nick": nick,
            "id": "",
            "incoming": None,
            "score": {"me": 0, "opponent": 0},
            "message": "",
            "chat": [],
            "chat_times": [],
            "peer_has_script": False,
            "peer_version": "",
            "peer_protocol": "",
            "peer_caps": None,
        }
    )


def battle_ensure_buffer(switch=True):
    """Open the weetris buffer without starting a solo game."""
    if weetris["buffer"]:
        if switch:
            weechat.buffer_set(weetris["buffer"], "display", "1")
    else:
        weetris_init(start=False, switch=switch)


def battle_invite(server, nick):
    """Invite a nick to a battle (or to a rematch)."""
    if battle["state"] in ("countdown", "playing", "inviting"):
        battle_message(f"There is already a battle against {battle['nick']}")
        return
    if battle["state"] == "invited" and not same_nick(battle["nick"], nick):
        battle_decline()
    if not (battle["server"] == server and same_nick(battle["nick"], nick)):
        battle_reset(server, nick)
    battle_ensure_buffer()
    stop_game()
    battle.update(
        {
            "state": "inviting",
            "id": new_id(),
            "seed": random.randrange(1, 10**9),
            "incoming": None,
            "message": "",
        }
    )
    send_ctcp(
        server,
        nick,
        "INVITE",
        battle["id"],
        PROTOCOL_VERSION,
        battle["seed"],
        SCRIPT_VERSION,
        ",".join(CAPABILITIES),
    )
    battle_timer("invite", int_opt("invite_timeout", 300), "battle_invite_timeout_cb")
    if not battle["peer_has_script"]:
        battle_timer("hint", int_opt("hint_delay", 20), "battle_hint_cb")
    display_all()


def battle_accept():
    """Accept the invitation of the opponent."""
    if not battle["incoming"]:
        battle_message("No invitation to accept")
        return
    battle["id"], battle["seed"] = battle["incoming"]
    battle["incoming"] = None
    send_ctcp(battle["server"], battle["nick"], "ACCEPT", battle["id"])
    battle_ensure_buffer()
    battle_start_countdown()


def battle_decline():
    """Decline the invitation of the opponent."""
    if not battle["incoming"]:
        battle_message("No invitation to decline")
        return
    send_ctcp(battle["server"], battle["nick"], "DECLINE", battle["incoming"][0])
    battle["incoming"] = None
    if battle["state"] == "invited":
        battle["state"] = ""
    battle_message(f"You declined the battle against {battle['nick']}")


def battle_leave():
    """The player leaves (buffer closed): resign or cancel."""
    server, nick = battle["server"], battle["nick"]
    if battle["state"] in ("countdown", "playing"):
        send_ctcp(server, nick, "RESIGN", battle["id"])
    elif battle["state"] == "inviting":
        send_ctcp(server, nick, "CANCEL", battle["id"])
    if battle["incoming"]:
        send_ctcp(server, nick, "DECLINE", battle["incoming"][0])
    battle_cancel_timer()
    battle.update({"state": "", "incoming": None, "message": ""})


def battle_new_game():
    """alt-n during a battle: rematch (or accept the rematch of the opponent)."""
    if battle["state"] in ("countdown", "playing", "inviting"):
        battle_message("The battle is still running!")
    elif battle["incoming"]:
        battle_accept()
    elif battle["nick"]:
        battle_invite(battle["server"], battle["nick"])


def battle_start_countdown():
    """Both players accepted: start the battle after a countdown."""
    battle_cancel_timer()
    stop_game()
    weetris["matrix"] = [[-1] * GAME_WIDTH for i in range(GAME_HEIGHT)]
    weetris["piece_form"] = 0
    weetris["lines"] = 0
    battle.update(
        {
            "state": "countdown",
            "countdown": 3,
            "opp_rows": [0] * GAME_HEIGHT,
            "opp_lines": 0,
            "opp_level": 1,
            "garbage": [],
            "message": "",
        }
    )
    display_all()
    battle_timer("countdown", 1, "battle_countdown_cb", calls=3)


def battle_countdown_cb(data, remaining_calls):
    """Countdown before the battle."""
    if battle["state"] != "countdown" or data != battle["id"]:
        return weechat.WEECHAT_RC_OK
    battle["countdown"] -= 1
    if battle["countdown"] > 0:
        display_battle()
        return weechat.WEECHAT_RC_OK
    battle["timers"].pop("countdown", None)
    battle["state"] = "playing"
    new_game(battle["seed"])
    battle_send_board()
    weechat.buffer_set(weetris["buffer"], "hotlist", "2")
    return weechat.WEECHAT_RC_OK


def anti_flood_ms(server):
    """Delay (ms) between two messages of WeeChat's anti-flood for a server."""
    names = (f"irc.server.{server}.anti_flood", "irc.server_default.anti_flood")
    for name in names:
        option = weechat.config_get(name)
        if option and not weechat.config_option_is_null(option):
            return weechat.config_integer(option)
    # older WeeChat: anti_flood_prio_high in seconds
    for name in names:
        option = weechat.config_get(name + "_prio_high")
        if option and not weechat.config_option_is_null(option):
            return weechat.config_integer(option) * 1000
    return 2000


def battle_send_board():
    """
    Send my board to the opponent after a piece, but not faster than the
    anti-flood of WeeChat sends messages (else they would pile up in its
    queue): only the latest board is sent, at most once per anti-flood delay.
    """
    battle["board_dirty"] = True
    delay = anti_flood_ms(battle["server"])
    interval = delay / 1000 + 0.2 if delay > 0 else 0
    wait = last_sent.get(battle["server"], 0) + interval - time.time()
    if wait <= 0:
        battle_send_board_now()
    elif "board" not in battle["timers"]:
        battle_timer("board", wait, "battle_board_timer_cb")


def battle_board_timer_cb(data, remaining_calls):
    """Send the latest board (delayed because of the anti-flood)."""
    battle["timers"].pop("board", None)
    if data == battle["id"] and battle["state"] == "playing" and battle["board_dirty"]:
        battle_send_board()
    return weechat.WEECHAT_RC_OK


def battle_send_board_now():
    """Send my board to the opponent now."""
    battle["board_dirty"] = False
    rows = []
    for row in weetris["matrix"]:
        bits = sum(1 << x for x, value in enumerate(row) if value >= 0)
        rows.append(f"{bits:03x}")
    send_ctcp(
        battle["server"],
        battle["nick"],
        "BOARD",
        battle["id"],
        "".join(rows),
        weetris["lines"],
        weetris["level"],
    )


def battle_send_garbage(lines_removed):
    """Send garbage lines to the opponent for 2+ lines removed at once."""
    count = GARBAGE_FOR_LINES.get(lines_removed, 0)
    if count:
        hole = random.randrange(GAME_WIDTH)
        send_ctcp(
            battle["server"], battle["nick"], "GARBAGE", battle["id"], count, hole
        )
        battle_message(f"You sent {count} garbage line(s) to {battle['nick']}!")


def battle_apply_garbage():
    """Add received garbage lines at the bottom; return True if topped out."""
    topped_out = False
    for count, hole in battle["garbage"]:
        for _ in range(count):
            if any(value >= 0 for value in weetris["matrix"][0]):
                topped_out = True
            weetris["matrix"].pop(0)
            weetris["matrix"].append(
                [GARBAGE_PIECE if x != hole else -1 for x in range(GAME_WIDTH)]
            )
    battle["garbage"] = []
    return topped_out


def battle_lost():
    """I topped out: the opponent wins."""
    send_ctcp(battle["server"], battle["nick"], "LOST", battle["id"], weetris["lines"])
    battle_end("opponent", f"{battle['nick']} wins the battle!  alt-n = rematch")


def battle_end(winner, text):
    """End of the battle."""
    if battle["state"] not in ("countdown", "playing"):
        return
    battle_cancel_timer()
    stop_game()
    battle["state"] = "over"
    battle["score"][winner] += 1
    battle_message(text)
    display_all()
    weechat.buffer_set(weetris["buffer"], "hotlist", "2")


def battle_chat(mine, nick, text):
    """Add a chat message."""
    battle["chat"].append((time.strftime("%H:%M"), mine, nick, text))
    del battle["chat"][:-50]
    display_battle()


def notice(server, nick, text):
    """Show a message in the query with nick and in the current buffer."""
    targets = []
    query = weechat.buffer_search("irc", f"{server}.{nick}")
    if query:
        targets.append(query)
    current = weechat.current_buffer()
    if (
        current
        and current != weetris["buffer"]
        and current not in targets
        and weechat.buffer_get_integer(current, "type") == 0
    ):
        targets.append(current)
    if not targets:
        targets.append(weechat.buffer_search("irc", f"server.{server}") or "")
    for buf in targets:
        weechat.prnt_date_tags(
            buf,
            0,
            "notify_private,no_log",
            f"{weechat.color('yellow')}{SCRIPT_NAME}\t{text}",
        )


def nick_matches(nick, option):
    """True if nick matches the comma separated masks of an option."""
    masks = [mask.strip().lower() for mask in opt(option).split(",") if mask.strip()]
    return any(fnmatch.fnmatchcase(nick.lower(), mask) for mask in masks)


def invite_allowed(server, nick):
    """
    Allow list and rate limit for incoming invitations. An invitation that is
    not allowed is ignored silently: no message, no answer.
    """
    if not nick_matches(nick, "allow_invites"):
        return False
    now = time.time()
    invite_log[:] = [entry for entry in invite_log if now - entry[0] < 60]
    if len(invite_log) >= max(1, int_opt("invite_limit", 5)):
        return False
    same = [e for e in invite_log if e[1] == server and same_nick(e[2], nick)]
    if len(same) >= MAX_INVITES_PER_NICK:
        return False
    invite_log.append((now, server, nick))
    return True


def battle_command(buf, argv, args):
    """Commands of the battle mode."""
    cmd = argv[0]
    if cmd == "invite":
        nick = argv[1] if len(argv) > 1 else ""
        server = weechat.buffer_get_string(buf, "localvar_server")
        if "-server" in argv:
            index = argv.index("-server")
            server = argv[index + 1] if index + 1 < len(argv) else ""
        if not nick or nick.startswith("-"):
            weechat.prnt("", "weetris: /weetris invite <nick> [-server <server>]")
        elif not server or not own_nick(server):
            weechat.prnt("", "weetris: not connected (use -server <server>)")
        elif same_nick(nick, own_nick(server)):
            weechat.prnt("", "weetris: you cannot play against yourself")
        else:
            battle_invite(server, nick)
    elif cmd == "accept":
        if len(argv) > 1 and not same_nick(argv[1], battle["nick"]):
            weechat.prnt("", f"weetris: no invitation from {argv[1]}")
        else:
            battle_accept()
    elif cmd == "decline":
        battle_decline()
    elif cmd == "solo":
        battle_leave()
        battle_ensure_buffer()
        new_game()
    elif cmd == "say":
        text = args.split(None, 1)[1] if len(argv) > 1 else ""
        text = text.strip()
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
            text = text[1:-1]
        text = clean_text(text)
        if not battle["nick"]:
            weechat.prnt("", "weetris: no opponent to chat with")
        elif battle["peer_caps"] is not None and "chat" not in battle["peer_caps"]:
            battle_message(f"{battle['nick']}'s version does not support chat")
        elif text:
            send_ctcp(battle["server"], battle["nick"], "SAY", battle["id"], text)
            battle_chat(True, own_nick(battle["server"]), text)
    return weechat.WEECHAT_RC_OK


def handle_ctcp(server, nick, words):
    """Handle a CTCP message "WEETRIS ..." of a nick."""
    cmd = words[0].upper() if words else ""
    if len(words) < 2 or not ID_RE.match(words[1]):
        return
    game_id = words[1]
    same = bool(battle["nick"]) and battle["server"] == server
    same = same and same_nick(battle["nick"], nick)

    if cmd == "INVITE":
        if not invite_allowed(server, nick):
            return  # not allowed / flood: ignore silently, no answer
        send_ctcp(
            server,
            nick,
            "HELLO",
            game_id,
            PROTOCOL_VERSION,
            SCRIPT_VERSION,
            ",".join(CAPABILITIES),
        )
        protocol = clean_token(words[2]) if len(words) > 2 else ""
        peer_version = clean_token(words[4]) if len(words) > 4 else ""
        if protocol != PROTOCOL_VERSION:
            send_ctcp(server, nick, "DECLINE", game_id, "version")
            notice(
                server,
                nick,
                f"{nick} invited you to a weetris battle, but uses weetris "
                f"{peer_version or '?'} (protocol {protocol or '?'}), "
                f"incompatible with your {SCRIPT_VERSION} (protocol "
                f"{PROTOCOL_VERSION}): /script update",
            )
            return
        try:
            seed = int(words[3])
        except (IndexError, ValueError):
            return
        busy = battle["state"] in ("countdown", "playing")
        busy = busy or (battle["state"] in ("inviting", "invited") and not same)
        if busy:
            send_ctcp(server, nick, "DECLINE", game_id, "busy")
            return
        rematch = same and battle["state"] == "over"
        if not same:
            battle_reset(server, nick)
        battle_cancel_timer()  # crossed invitations: theirs wins
        battle.update(
            {
                "peer_has_script": True,
                "peer_version": peer_version,
                "peer_protocol": protocol,
                "peer_caps": parse_caps(words[5]) if len(words) > 5 else [],
                "incoming": (game_id, seed),
                "message": "",
            }
        )
        if battle["state"] != "over":
            battle["state"] = "invited"
        battle_ensure_buffer(switch=False)
        display_all()
        weechat.buffer_set(weetris["buffer"], "hotlist", "3")
        if rematch:
            notice(
                server,
                nick,
                f"{nick} wants a weetris rematch: alt-n in the "
                f"weetris buffer or /weetris accept {nick}",
            )
        else:
            notice(
                server,
                nick,
                f"{nick} invites you to a weetris battle: "
                f"/weetris accept {nick}  (or: /weetris decline)",
            )
        return

    if not same:
        return
    if cmd == "HELLO":
        battle["peer_has_script"] = True
        battle["peer_protocol"] = clean_token(words[2]) if len(words) > 2 else ""
        battle["peer_version"] = clean_token(words[3]) if len(words) > 3 else ""
        battle["peer_caps"] = parse_caps(words[4]) if len(words) > 4 else []
        battle_cancel_timer("hint")
        return
    if cmd == "CANCEL":
        if battle["incoming"] and battle["incoming"][0] == game_id:
            battle["incoming"] = None
            if battle["state"] == "invited":
                battle["state"] = ""
            battle_message(f"{nick} cancelled the invitation")
        return
    if cmd == "SAY" and len(words) > 2:
        now = time.time()
        battle["chat_times"] = [t for t in battle["chat_times"] if now - t < 10]
        if len(battle["chat_times"]) >= CHAT_LIMIT[0]:
            return  # chat flood: drop
        battle["chat_times"].append(now)
        battle_chat(False, nick, clean_text(" ".join(words[2:])))
        weechat.buffer_set(weetris["buffer"], "hotlist", "2")
        return
    if game_id != battle["id"]:
        return
    if cmd == "ACCEPT" and battle["state"] == "inviting":
        battle["peer_has_script"] = True
        battle_start_countdown()
        weechat.buffer_set(weetris["buffer"], "hotlist", "2")
    elif cmd == "DECLINE" and battle["state"] == "inviting":
        battle_cancel_timer()
        battle["state"] = ""
        reason = words[2] if len(words) > 2 else ""
        if reason == "version":
            battle_message(
                f"{nick} uses weetris {battle['peer_version'] or '?'} (protocol "
                f"{battle['peer_protocol'] or '?'}), incompatible: /script update"
            )
        elif reason == "busy":
            battle_message(f"{nick} is already playing")
        else:
            battle_message(f"{nick} declined the battle")
    elif cmd == "BOARD" and battle["state"] == "playing" and len(words) > 4:
        if not BOARD_RE.match(words[2]):
            return
        try:
            lines, level = int(words[3]), int(words[4])
        except ValueError:
            return
        board = words[2]
        battle["opp_rows"] = [
            int(board[i * 3 : i * 3 + 3], 16) & ((1 << GAME_WIDTH) - 1)
            for i in range(GAME_HEIGHT)
        ]
        battle["opp_lines"] = max(0, lines)
        battle["opp_level"] = max(1, min(MAX_LEVEL, level))
        display_all()
    elif cmd == "GARBAGE" and battle["state"] == "playing" and len(words) > 3:
        try:
            count, hole = int(words[2]), int(words[3])
        except ValueError:
            return
        if 1 <= count <= 4 and 0 <= hole < GAME_WIDTH:
            battle["garbage"].append((count, hole))
            battle_message(f"{nick} sent you {count} garbage line(s)!")
    elif cmd in ("LOST", "RESIGN") and battle["state"] in ("countdown", "playing"):
        what = "topped out" if cmd == "LOST" else "resigned"
        battle_end("me", f"You win! {nick} {what}.  alt-n = rematch")


def privmsg_modifier_cb(data, modifier, modifier_data, string):
    """Catch our CTCP messages (and hide them from WeeChat)."""
    if f"\x01{PROTOCOL} " not in string:
        return string
    server = modifier_data
    parsed = weechat.info_get_hashtable(
        "irc_message_parse", {"message": string, "server": server}
    )
    text = parsed.get("text")
    if text is None:  # WeeChat < 3.3
        arguments = parsed.get("arguments", "")
        text = arguments.split(" :", 1)[1] if " :" in arguments else ""
    target, nick = parsed.get("channel", ""), parsed.get("nick", "")
    if not (text.startswith(f"\x01{PROTOCOL} ") and text.endswith("\x01")):
        return string
    if not nick or not same_nick(target, own_nick(server)):
        return ""  # only used in private: ignore and hide
    handle_ctcp(server, nick, text[1:-1].split()[1:])
    return ""


def nick_signal_cb(data, signal, signal_data):
    """The opponent changed his nick."""
    server = signal.split(",")[0]
    parsed = weechat.info_get_hashtable(
        "irc_message_parse", {"message": signal_data, "server": server}
    )
    old = parsed.get("nick", "")
    new = (parsed.get("text") or parsed.get("arguments", "")).lstrip(":")
    if old and new and battle["server"] == server and same_nick(battle["nick"], old):
        battle["nick"] = new
        display_all()
    return weechat.WEECHAT_RC_OK


def quit_signal_cb(data, signal, signal_data):
    """The opponent has quit IRC."""
    server = signal.split(",")[0]
    parsed = weechat.info_get_hashtable(
        "irc_message_parse", {"message": signal_data, "server": server}
    )
    nick = parsed.get("nick", "")
    if not (battle["server"] == server and same_nick(battle["nick"], nick)):
        return weechat.WEECHAT_RC_OK
    if battle["state"] in ("countdown", "playing"):
        battle_end("me", f"{nick} has quit IRC - you win!")
    elif battle["state"] in ("inviting", "invited"):
        battle_cancel_timer()
        battle.update({"state": "", "incoming": None})
        battle_message(f"{nick} has quit IRC")
    return weechat.WEECHAT_RC_OK


def battle_hint_cb(data, remaining_calls):
    """No answer of the invited nick: send a hint how to install weetris."""
    battle["timers"].pop("hint", None)
    if data != battle["id"] or battle["state"] != "inviting":
        return weechat.WEECHAT_RC_OK
    if battle["peer_has_script"]:
        return weechat.WEECHAT_RC_OK
    key = (battle["server"], battle["nick"].lower())
    if key not in hinted:
        hinted.add(key)
        text = weechat.string_eval_expression(
            opt("hint_message"),
            {},
            {
                "me": own_nick(battle["server"]),
                "nick": battle["nick"],
                "server": battle["server"],
            },
            {},
        )
        weechat.command("", f"/msg -server {battle['server']} {battle['nick']} {text}")
        battle_message(f"No answer from {battle['nick']} - sent how to install weetris")
    return weechat.WEECHAT_RC_OK


def battle_invite_timeout_cb(data, remaining_calls):
    """The invited nick did not answer."""
    battle["timers"].pop("invite", None)
    if data == battle["id"] and battle["state"] == "inviting":
        send_ctcp(battle["server"], battle["nick"], "CANCEL", battle["id"])
        battle_cancel_timer()
        battle["state"] = ""
        battle_message(f"{battle['nick']} did not answer - invitation cancelled")
    return weechat.WEECHAT_RC_OK


def weetris_unload_cb():
    """Script unloaded: resign a running battle."""
    if battle["state"]:
        battle_leave()
    weetris["unloading"] = True
    return weechat.WEECHAT_RC_OK


def main():
    """Main function."""
    if weechat.register(
        SCRIPT_NAME,
        SCRIPT_AUTHOR,
        SCRIPT_VERSION,
        SCRIPT_LICENSE,
        SCRIPT_DESC,
        "weetris_unload_cb",
        "",
    ):
        term_colors = int(weechat.info_get("term_colors", "") or "8")
        weetris["256colors"] = term_colors >= 256

        # set default settings
        version = weechat.info_get("version_number", "") or 0
        for option, value in weetris_settings_default.items():
            if weechat.config_is_set_plugin(option):
                weetris_settings[option] = weechat.config_get_plugin(option)
            else:
                weechat.config_set_plugin(option, value[0])
                weetris_settings[option] = value[0]
            if int(version) >= 0x00030500:
                weechat.config_set_desc_plugin(
                    option, f'{value[1]} (default: "{value[0]}")'
                )

        # detect config changes
        weechat.hook_config(
            f"plugins.var.python.{SCRIPT_NAME}.*", "weetris_config_cb", ""
        )

        # command /weetris
        weechat.hook_command(
            "weetris",
            "Run WeeTris (solo or battle against an IRC user)",
            "|| invite <nick> [-server <server>] || accept [<nick>] || decline"
            " || say <text> || solo",
            " invite: invite a nick to a battle (server of the current buffer\n"
            "         or -server)\n"
            " accept: accept the invitation (in the buffer: a + Enter)\n"
            "decline: decline the invitation (in the buffer: d + Enter)\n"
            "    say: chat with the opponent (only shown in the weetris buffer)\n"
            "   solo: leave the battle mode and start a solo game\n"
            "\n"
            "Keys:\n"
            "   arrow up: rotate current piece\n"
            " arrow left: move piece to the left\n"
            "arrow right: move piece to the right\n"
            " arrow down: increase speed of the piece\n"
            "  ctrl+down: move piece to the bottom\n"
            "             (both keys are reversed if option key_down_slow is off)\n"
            "      alt+n: restart the game (battle: rematch)\n"
            "      alt+p: pause current game (not in a battle)\n"
            "\n"
            'Pieces come in a shuffled "bag" of all 7 pieces (option randomizer).\n'
            "\n"
            "Battle: both players get the same pieces. Removing 2, 3 or 4 lines\n"
            "at once sends 1, 2 or 4 garbage lines to the opponent. Who tops out\n"
            "loses. The board of the opponent is displayed on the right.\n"
            "Both players need this script; if the invited nick does not answer,\n"
            "a short message explains how to install it. Invitations are only\n"
            "taken from nicks in option allow_invites, at most invite_limit per\n"
            "minute. Closing the buffer during a battle resigns it.\n"
            "\n"
            "Examples:\n"
            "  play a battle against FlashCode:\n"
            "    /weetris invite FlashCode\n"
            "  accept an invitation:\n"
            "    /weetris accept FlashCode\n"
            "  chat during the battle:\n"
            "    /weetris say good luck!\n"
            "  only friends may invite you:\n"
            '    /set plugins.var.python.weetris.allow_invites "FlashCode,nils*"',
            "invite %(nicks) -server %(irc_servers) || accept || decline || say"
            " || solo",
            "weetris_cmd_cb",
            "",
        )
        weechat.hook_modifier("irc_in2_privmsg", "privmsg_modifier_cb", "")
        weechat.hook_signal("*,irc_in2_nick", "nick_signal_cb", "")
        weechat.hook_signal("*,irc_in2_quit", "quit_signal_cb", "")

        # initialization (best values first: they are displayed by weetris_init)
        weetris["best_level"] = get_best("max_level", 1)
        weetris["best_lines"] = get_best("max_lines", 0)
        if weechat.buffer_search("python", "weetris"):
            weetris_init()


if __name__ == "__main__" and import_ok:
    main()
