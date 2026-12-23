# SPDX-FileCopyrightText: 2026 nils_2 <weechatter@arcor.de>
# SPDX-License-Identifier: GPL-3.0-or-later

# scratch.py - freely editable scratch/notes buffers for WeeChat
#
# Implements the idea from https://github.com/weechat/weechat/issues/327:
#   * one or more "scratch" buffers for quick notes (free buffers, no IRC noise,
#     not logged by the logger plugin)
#   * a movable line cursor: insert, edit, delete, move and mark lines anywhere,
#     undo/redo, search, todo checkboxes
#   * contents are saved automatically to plain text files and reloaded when
#     the file is changed externally (e.g. with vim in a tmux split)
#   * lines (or the whole buffer, or marked lines) can be executed:
#       - as WeeChat commands   (/scratch run)
#       - as Python code        (/scratch py)   -> live scripting / debugging
#       - as shell script       (/scratch sh)
#     Output of Python/shell goes to the buffer "scratch-output".
#   * a note can be saved and (re)loaded as a real WeeChat script
#     (/scratch script) -> live script editing
#   * chat lines can be captured into a note in cursor mode (key "n")
#   * WeeChat is never blocked: Python code runs in a forked process via the
#     API function hook_process("func:..."), shell code via hook_process too
#     (with timeout, /scratch stop); the weechat API is available in Python
#     code through a proxy that executes each call inside WeeChat.

from __future__ import print_function

import io
import json
import os
import re
import time
import traceback

try:
    import weechat
    IMPORT_OK = True
except ImportError:
    print("This script must be run under WeeChat: https://weechat.org/")
    IMPORT_OK = False

SCRIPT_NAME = "scratch"
SCRIPT_AUTHOR = "nils_2 <weechatter@arcor.de>"
SCRIPT_VERSION = "1.7"
SCRIPT_LICENSE = "GPL3"
SCRIPT_DESC = "Freely editable scratch/notes buffers (run lines as command, Python or shell)"

BUFFER_PREFIX = "scratch."
OUTPUT_BUFFER = "scratch-output"
DEFAULT_NOTE = "main"
STATE_FILE = ".scratch-state.json"
NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")
TODO_RE = re.compile(r"^(\s*)\[([ xX])\] ?")

SETTINGS = {
    "directory": ("${weechat_data_dir}/scratch",
                  "directory where notes are saved (evaluated, "
                  "on WeeChat < 3.2 use \"%h/scratch\")"),
    "line_numbers": ("on", "display line numbers"),
    "auto_scroll": ("on", "scroll the window so that the cursor stays visible"),
    "auto_reload": ("on", "reload a note when its file was changed externally"),
    "auto_reload_interval": ("2", "interval in seconds to check note files "
                             "for external changes"),
    "restore_open": ("on", "reopen the notes that were open when the script "
                     "was unloaded (WeeChat restart, /upgrade, /script reload)"),
    "undo_levels": ("100", "number of undo steps per note"),
    "status_timeout": ("5", "seconds after which short hints in the title disappear "
                       "(0 = keep them); running code and the result of the last "
                       "run stay until the next status"),
    "run_target": ("scratch", "buffer where /scratch run executes commands: "
                   "\"scratch\" (the scratch buffer, \"/exec -o\" output goes "
                   "into the note) or \"last\" (last used non-scratch buffer)"),
    "capture_note": (DEFAULT_NOTE, "note for lines captured in cursor mode (key n)"),
    "capture_format": ("${time} [${buffer}] ${if:${nick}?<${nick}> :}${message}",
                       "format of captured lines (evaluated; variables: "
                       "${time}, ${date}, ${buffer}, ${buffer_full}, ${nick}, "
                       "${prefix}, ${message})"),
    "bind_cursor": ("on", "bind key \"n\" in cursor mode to capture a chat line"),
    "bind_mouse": ("on", "bind mouse click in scratch buffers to move the cursor"),
    "color_cursor": ("white,blue", "color of the line under the cursor"),
    "color_number": ("darkgray", "color of line numbers"),
    "color_marked": ("lightmagenta", "color of marked lines"),
    "color_comment": ("green", "color of comment lines (starting with #)"),
    "color_command": ("cyan", "color of WeeChat command lines (starting with /)"),
    "color_todo": ("yellow", "color of open todo lines ([ ])"),
    "color_done": ("darkgray", "color of done todo lines ([x])"),
    "color_search": ("black,yellow", "color of search matches"),
    "color_hint": ("darkgray", "color of the hint in an empty note"),
    "color_title_current": ("lightcyan", "color of the current line number in title"),
    "color_title_count": ("cyan", "color of the number of lines in title"),
    "color_title_note": ("lightgreen", "color of the note name in title"),
    "color_title_status": ("yellow", "color of status (editing, last run) in title"),
    "color_output_title": ("lightcyan", "color of headers in scratch-output"),
    "color_output_error": ("lightred", "color of errors in scratch-output"),
    "python_timeout": ("30", "kill Python code after this many seconds (0 = never)"),
    "shell_timeout": ("60", "kill shell code after this many seconds (0 = never)"),
    "max_output_lines": ("2000", "max output lines per run in scratch-output "
                         "(0 = unlimited)"),
}

# buffer-local keys (WeeChat >= 4.0 key names / older raw key codes)
KEYS_COMMON = {
    "meta-e": "/scratch edit",
    "meta-D": "/scratch del",
    "meta-R": "/scratch run",
    "meta-X": "/scratch py",
    "meta-u": "/scratch undo",
    "meta-U": "/scratch redo",
    "meta-,": "/scratch mark",
    "meta-t": "/scratch todo",
    "meta-n": "/scratch search",
    "meta-S": "/scratch stop",
}
KEYS_NEW = dict(KEYS_COMMON, **{
    "up": "/scratch up",
    "down": "/scratch down",
    "meta-up": "/scratch move-up",
    "meta-down": "/scratch move-down",
    "shift-up": "/scratch up;/scratch mark",
    "shift-down": "/scratch mark;/scratch down",
    "meta-home": "/scratch top",
    "meta-end": "/scratch bottom",
    "meta-return": "/scratch edit -load",
    "pgup": "/scratch page-up",
    "pgdn": "/scratch page-down",
})
KEYS_OLD = dict(KEYS_COMMON, **{
    "meta2-A": "/scratch up",
    "meta2-B": "/scratch down",
    "meta2-1;3A": "/scratch move-up",
    "meta2-1;3B": "/scratch move-down",
    "meta-meta2-A": "/scratch move-up",
    "meta-meta2-B": "/scratch move-down",
    "meta2-1;2A": "/scratch up;/scratch mark",
    "meta2-1;2B": "/scratch mark;/scratch down",
    "meta2-1;3H": "/scratch top",
    "meta2-1;3F": "/scratch bottom",
    "meta-ctrl-M": "/scratch edit -load",
    "meta2-5~": "/scratch page-up",
    "meta2-6~": "/scratch page-down",
})
MOUSE_KEY = "@chat(python.scratch.*):button1"
MOUSE_CMD = "hsignal:scratch_mouse"
CURSOR_KEY = "@chat:n"
CURSOR_CMD = "hsignal:scratch_capture;/cursor stop"

# short key help shown in the buffer title (like /fset and /color)
TITLE_KEYS = ("up/down=move cursor, "
              "pgup/pgdn=page up/down, "
              "alt+up/alt+down=move line(s), "
              "alt+home/alt+end=first/last line, "
              "alt+enter=line to input, "
              "alt+e=edit line/cancel, "
              "alt+D=delete line(s), "
              "alt+u/alt+U=undo/redo, "
              "alt+','=mark/unmark, "
              "shift+down=mark and move down, "
              "shift+up=move up and mark, "
              "alt+t=toggle todo, "
              "alt+n=next search match, "
              "alt+R=run line(s) as command, "
              "alt+X=run note/marked lines as Python, "
              "alt+S=stop running code, "
              "click=select line, "
              "//text=line starting with '/', "
              "/help scratch=help")

# script languages for /scratch script and /scratch import
SCRIPT_LANGS = {".py": "python", ".pl": "perl", ".rb": "ruby", ".lua": "lua",
                ".tcl": "tcl", ".scm": "guile", ".js": "javascript",
                ".php": "php"}

notes = {}              # name -> Note
state = {"notes": {}, "open": []}   # persisted in STATE_FILE
runtime = {"unloading": False, "last_buffer": "", "timer": ""}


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


def error(msg, buffer=""):
    weechat.prnt(buffer, "%s%s: %s" % (weechat.prefix("error"), SCRIPT_NAME, msg))


def info(msg, buffer=""):
    weechat.prnt(buffer, "%s: %s" % (SCRIPT_NAME, msg))


def eval_path(path):
    if version() < 0x03020000 and "${weechat_data_dir}" in path:
        path = path.replace("${weechat_data_dir}", "%h")
    return weechat.string_eval_path_home(path, {}, {}, {})


def notes_dir():
    path = eval_path(opt("directory"))
    if not os.path.isdir(path):
        os.makedirs(path)
    return path


def note_path(name):
    return os.path.join(notes_dir(), name + ".txt")


def saved_note_names():
    try:
        return sorted(f[:-4] for f in os.listdir(notes_dir()) if f.endswith(".txt"))
    except OSError:
        return []


def file_mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def buffer_alive(buf):
    return bool(buf) and weechat.buffer_get_string(buf, "full_name") != ""


def note_by_buffer(buffer):
    for note in notes.values():
        if note.buffer and note.buffer == buffer:
            return note
    return None


def is_scratch_buffer(buffer):
    return weechat.buffer_get_string(buffer, "localvar_type") in ("scratch",
                                                                  "scratch_output")


def load_state():
    try:
        with io.open(os.path.join(notes_dir(), STATE_FILE), "r", encoding="utf-8") as f:
            data = json.load(f)
        state["notes"] = data.get("notes", {}) or {}
        state["open"] = data.get("open", []) or []
    except (IOError, OSError, ValueError):
        pass


def save_state():
    if not runtime["unloading"]:
        state["open"] = [name for name, note in notes.items() if buffer_alive(note.buffer)]
    for name, note in notes.items():
        meta = state["notes"].setdefault(name, {})
        meta["cursor"] = note.cursor
    path = os.path.join(notes_dir(), STATE_FILE)
    try:
        with io.open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(json.dumps(state, indent=1, sort_keys=True))
        os.rename(path + ".tmp", path)
    except (IOError, OSError) as e:
        error("cannot save state: %s" % e)


def note_meta(name):
    return state["notes"].setdefault(name, {})


# ----------------------------------------------------------------------------
# Note
# ----------------------------------------------------------------------------

class Note(object):

    def __init__(self, name):
        self.name = name
        self.lines = []
        self.marks = []         # parallel to lines: True = marked
        self.cursor = 0
        self.editing = None
        self.buffer = ""
        self.status = ""
        self.status_token = ""
        self.status_timer = ""
        self.search = ""
        self.undo_stack = []
        self.redo_stack = []
        self.drawn = 0          # number of lines currently printed in buffer
        self.mtime = None
        self.load()
        try:
            self.cursor = int(note_meta(name).get("cursor", 0))
        except (TypeError, ValueError):
            self.cursor = 0
        self.clamp()

    # --- persistence ---

    def load(self):
        self.lines = []
        path = note_path(self.name)
        if os.path.isfile(path):
            with io.open(path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            if content.endswith("\n"):
                content = content[:-1]
            self.lines = content.split("\n") if content else []
        self.marks = [False] * len(self.lines)
        self.mtime = file_mtime(path)
        self.clamp()

    def save(self):
        path = note_path(self.name)
        tmp = path + ".tmp"
        try:
            with io.open(tmp, "w", encoding="utf-8") as f:
                f.write(u"\n".join(self.lines) + (u"\n" if self.lines else u""))
            os.rename(tmp, path)
            self.mtime = file_mtime(path)
        except (IOError, OSError) as e:
            error("cannot save note \"%s\": %s" % (self.name, e))

    # --- undo / redo ---

    def snapshot(self):
        """Save current state for undo (call before every change)."""
        self.undo_stack.append((list(self.lines), self.cursor))
        levels = max(int_opt("undo_levels", 100), 0)
        if len(self.undo_stack) > levels:
            del self.undo_stack[:len(self.undo_stack) - levels]
        self.redo_stack = []

    def _restore(self, from_stack, to_stack, what):
        if not from_stack:
            set_status(self, "nothing to %s" % what)
            return
        to_stack.append((list(self.lines), self.cursor))
        lines, cursor = from_stack.pop()
        self.lines = lines
        self.marks = [False] * len(lines)
        self.cursor = cursor
        self.editing = None
        self.changed()
        set_status(self, "%s (%d left)" % (what, len(from_stack)))

    def undo(self):
        self._restore(self.undo_stack, self.redo_stack, "undo")

    def redo(self):
        self._restore(self.redo_stack, self.undo_stack, "redo")

    # --- cursor / marks ---

    def clamp(self):
        if not self.lines:
            self.cursor = 0
        else:
            self.cursor = max(0, min(self.cursor, len(self.lines) - 1))

    def current(self):
        if self.lines:
            return self.lines[self.cursor]
        return None

    def marked_indexes(self):
        return [i for i, m in enumerate(self.marks) if m]

    def selection(self):
        """Indexes of marked lines, or the cursor line if nothing is marked."""
        marked = self.marked_indexes()
        if marked:
            return marked
        return [self.cursor] if self.lines else []

    def move_cursor(self, new):
        if not self.lines:
            return
        old = self.cursor
        self.cursor = max(0, min(new, len(self.lines) - 1))
        if old != self.cursor:
            self.redraw_lines([old, self.cursor])
        self.scroll_to_cursor()
        self.update_title()

    def toggle_mark(self, all_lines=False):
        if not self.lines:
            return
        if all_lines:
            value = not all(self.marks)
            self.marks = [value] * len(self.lines)
            self.redraw()
        else:
            self.marks[self.cursor] = not self.marks[self.cursor]
            self.redraw_lines([self.cursor])
            self.update_title()

    def unmark(self):
        self.marks = [False] * len(self.lines)
        self.redraw()

    # --- changes ---

    def insert(self, new_lines, pos=None):
        self.snapshot()
        if pos is None:
            pos = self.cursor + 1 if self.lines else 0
        self.lines[pos:pos] = new_lines
        self.marks[pos:pos] = [False] * len(new_lines)
        self.cursor = pos + len(new_lines) - 1
        self.changed()

    def append(self, new_lines):
        """Append at the end without moving the cursor (capture/append)."""
        self.snapshot()
        cursor = self.cursor
        self.lines.extend(new_lines)
        self.marks.extend([False] * len(new_lines))
        self.cursor = cursor
        self.changed(scroll=False)

    def replace(self, index, new_lines):
        self.snapshot()
        self.lines[index:index + 1] = new_lines
        self.marks[index:index + 1] = [False] * len(new_lines)
        self.cursor = index + len(new_lines) - 1
        self.changed()

    def delete(self):
        indexes = self.selection()
        if not indexes:
            return
        self.snapshot()
        for i in sorted(indexes, reverse=True):
            del self.lines[i]
            del self.marks[i]
        self.cursor = min(indexes)
        self.editing = None
        self.changed()
        if len(indexes) > 1:
            set_status(self, "deleted %d lines (alt+u = undo)" % len(indexes))

    def clear(self):
        self.snapshot()
        self.lines = []
        self.marks = []
        self.editing = None
        self.changed()

    def move(self, delta):
        """Move the marked lines (or the cursor line) up/down by one."""
        if not self.lines:
            return
        indexes = self.selection()
        if (delta < 0 and indexes[0] == 0) or \
                (delta > 0 and indexes[-1] == len(self.lines) - 1):
            return
        self.snapshot()
        order = indexes if delta < 0 else list(reversed(indexes))
        for i in order:
            j = i + delta
            self.lines[i], self.lines[j] = self.lines[j], self.lines[i]
            self.marks[i], self.marks[j] = self.marks[j], self.marks[i]
            if self.cursor == i:
                self.cursor = j
            elif self.cursor == j:
                self.cursor = i
        if self.editing is not None:
            self.editing = None
            weechat.buffer_set(self.buffer, "input", "")
        self.changed()

    def toggle_todo(self):
        indexes = self.selection()
        if not indexes:
            return
        self.snapshot()
        for i in indexes:
            line = self.lines[i]
            match = TODO_RE.match(line)
            if match:
                box = "[ ]" if match.group(2) in "xX" else "[x]"
                self.lines[i] = match.group(1) + box + " " + line[match.end():]
            else:
                indent = len(line) - len(line.lstrip())
                self.lines[i] = line[:indent] + "[ ] " + line[indent:]
        self.changed()

    def start_edit(self, toggle=True):
        """
        Load the cursor line into the input bar; the next Enter replaces it.
        toggle=True (alt+e): cancel if already editing;
        toggle=False (alt+enter, like /fset): always (re)load the cursor line.
        """
        if not self.lines:
            return
        if self.editing is not None and toggle:
            self.cancel_edit()
            return
        old = self.editing
        self.editing = self.cursor
        text = self.lines[self.cursor]
        weechat.buffer_set(self.buffer, "input", text)
        weechat.buffer_set(self.buffer, "input_pos", str(len(text)))
        self.redraw_lines([i for i in (old, self.cursor) if i is not None])
        self.update_title()

    def cancel_edit(self):
        old = self.editing
        self.editing = None
        if buffer_alive(self.buffer):
            weechat.buffer_set(self.buffer, "input", "")
        if old is not None and old < len(self.lines):
            self.redraw_lines([old])
        self.update_title()

    def reload(self, reason):
        self.snapshot()
        self.load()
        self.editing = None
        self.redraw()
        set_status(self, reason)

    def changed(self, scroll=True):
        self.clamp()
        self.save()
        self.redraw(scroll=scroll)

    def find_next(self, text=None):
        if text:
            self.search = text
        if not self.search:
            set_status(self, "no search text (/scratch search <text>)")
            return
        if not self.lines:
            return
        needle = self.search.lower()
        count = len(self.lines)
        for step in range(1, count + 1):
            i = (self.cursor + step) % count
            if needle in self.lines[i].lower():
                status = "search: \"%s\"%s" % (
                    self.search, " (wrapped)" if i <= self.cursor else "")
                self.redraw()       # highlight matches
                self.move_cursor(i)
                set_status(self, status)
                return
        self.redraw()
        set_status(self, "search: \"%s\" not found" % self.search)

    # --- buffer ---

    def open(self, switch=True):
        if not buffer_alive(self.buffer):
            buf = weechat.buffer_search("python", BUFFER_PREFIX + self.name)
            if not buf:
                buf = weechat.buffer_new(BUFFER_PREFIX + self.name,
                                         "buffer_input_cb", "",
                                         "buffer_close_cb", "")
                weechat.buffer_set(buf, "type", "free")
            self.buffer = buf
            self.drawn = 0
            weechat.buffer_clear(buf)
            weechat.buffer_set(buf, "short_name", "scratch:" + self.name)
            weechat.buffer_set(buf, "localvar_set_type", "scratch")
            weechat.buffer_set(buf, "localvar_set_no_log", "1")
            weechat.buffer_set(buf, "localvar_set_scratch", self.name)
            keys = KEYS_NEW if version() >= 0x04000000 else KEYS_OLD
            for key, cmd in keys.items():
                weechat.buffer_set(buf, "key_bind_" + key, cmd)
            self.redraw()
            save_state()
        if switch:
            weechat.buffer_set(self.buffer, "display", "1")
            self.scroll_to_cursor()

    def line_text(self, i):
        """Formatted text of line i (number, marks, colors, search highlight)."""
        line = self.lines[i]
        width = len(str(len(self.lines)))
        flag = "*" if i == self.editing else ("+" if self.marks[i] else " ")
        num = "%*d%s" % (width, i + 1, flag) if opt_on("line_numbers") else flag
        if i == self.cursor:
            c_num = c_text = weechat.color(opt("color_cursor"))
        else:
            c_num = weechat.color(opt("color_marked") if self.marks[i]
                                  else opt("color_number"))
            c_text = self.line_color(line, i)
        text = line if line else " "
        if self.search:
            c_search = weechat.color(opt("color_search"))
            text = re.sub("(%s)" % re.escape(self.search),
                          lambda m: c_search + m.group(1) + weechat.color("reset") + c_text,
                          text, flags=re.IGNORECASE)
        return "%s%s%s %s%s%s" % (c_num, num, weechat.color("reset"),
                                  c_text, text, weechat.color("reset"))

    def line_color(self, line, i):
        if self.marks[i]:
            return weechat.color(opt("color_marked"))
        stripped = line.strip()
        todo = TODO_RE.match(line)
        if todo:
            return weechat.color(opt("color_done") if todo.group(2) in "xX"
                                 else opt("color_todo"))
        if stripped.startswith("#"):
            return weechat.color(opt("color_comment"))
        if stripped.startswith("/") and not weechat.string_input_for_buffer(stripped):
            return weechat.color(opt("color_command"))
        return ""

    def redraw_lines(self, indexes):
        if not buffer_alive(self.buffer):
            return
        for i in indexes:
            if 0 <= i < len(self.lines):
                weechat.prnt_y(self.buffer, i, self.line_text(i))

    def redraw(self, scroll=True):
        """Redraw all lines (without clearing, so the scroll position is kept)."""
        if not buffer_alive(self.buffer):
            return
        buf = self.buffer
        if not self.lines:
            weechat.prnt_y(buf, 0, "%s(empty note - type text and press Enter, "
                                   "/help scratch for keys)" % weechat.color(opt("color_hint")))
            count = 1
        else:
            for i in range(len(self.lines)):
                weechat.prnt_y(buf, i, self.line_text(i))
            count = len(self.lines)
        # remove lines that are not used any more (from the end)
        for y in range(self.drawn - 1, count - 1, -1):
            weechat.prnt_y(buf, y, "")
        self.drawn = count
        if scroll:
            self.scroll_to_cursor()
        self.update_title()

    def window_info(self):
        """(window number, chat height, first displayed line) or None."""
        if not buffer_alive(self.buffer):
            return None
        window = weechat.window_search_with_buffer(self.buffer)
        if not window:
            return None
        try:
            height = weechat.window_get_integer(window, "win_chat_height")
            number = weechat.window_get_integer(window, "number")
            scroll = weechat.hdata_pointer(weechat.hdata_get("window"), window, "scroll")
            start_line = weechat.hdata_pointer(weechat.hdata_get("window_scroll"),
                                               scroll, "start_line")
            top = 0     # no start_line = not scrolled = first line on top
            if start_line:
                data = weechat.hdata_pointer(weechat.hdata_get("line"), start_line, "data")
                top = weechat.hdata_integer(weechat.hdata_get("line_data"), data, "y")
        except Exception:  # noqa - scrolling is only cosmetic
            return None
        if height <= 0:
            return None
        return number, height, top

    def scroll_window(self, number, delta):
        if delta:
            weechat.command(self.buffer, "/window scroll -window %d %+d" % (number, delta))

    def scroll_to_cursor(self):
        """Scroll the window showing this note so that the cursor is visible."""
        if not opt_on("auto_scroll") or not self.lines:
            return
        win = self.window_info()
        if not win:
            return
        number, height, top = win
        if self.cursor < top:
            self.scroll_window(number, self.cursor - top)
        elif self.cursor >= top + height:
            self.scroll_window(number, self.cursor - (top + height) + 1)

    def page(self, direction):
        """Page up (-1) / down (+1): scroll the window and move the cursor along."""
        if not self.lines:
            return
        win = self.window_info()
        height = win[1] if win else 20
        step = max(height - 1, 1)     # keep one line of context, like /window page_up
        if win:
            number, height, top = win
            max_top = max(len(self.lines) - height, 0)
            new_top = max(0, min(top + direction * step, max_top))
            self.scroll_window(number, new_top - top)
        self.move_cursor(self.cursor + direction * step)

    def update_title(self):
        """Title like /fset: position | note | status | Key(input): ..."""
        if not buffer_alive(self.buffer):
            return
        c_bar = weechat.color("bar_fg")
        c_status = weechat.color(opt("color_title_status"))
        title = "%s%d%s/%s%d%s | Note: %s%s%s" % (
            weechat.color(opt("color_title_current")),
            self.cursor + 1 if self.lines else 0, c_bar,
            weechat.color(opt("color_title_count")), len(self.lines), c_bar,
            weechat.color(opt("color_title_note")), self.name, c_bar)
        marked = len(self.marked_indexes())
        if marked:
            title += " (%s%d marked%s)" % (weechat.color(opt("color_marked")), marked, c_bar)
        script = note_meta(self.name).get("script")
        if script:
            title += " | Script: %s" % script
        if self.editing is not None:
            title += " | %sEDITING line %d%s" % (c_status, self.editing + 1, c_bar)
        if self.status:
            title += " | %s%s%s" % (c_status, self.status, c_bar)
        title += " | Key(input): " + TITLE_KEYS
        weechat.buffer_set(self.buffer, "title", title)


def get_note(name, create=True):
    note = notes.get(name)
    if note is None and create:
        note = Note(name)
        notes[name] = note
    return note


def set_status(note, status, sticky=False):
    """
    Show a status in the title of the note.
    Short hints (sticky=False) disappear after option status_timeout;
    sticky ones (running code, result of last run) stay until the next status.
    """
    note.status = status
    note.status_token = new_id()
    if note.status_timer:
        weechat.unhook(note.status_timer)
        note.status_timer = ""
    timeout = int_opt("status_timeout", 5)
    if status and not sticky and timeout > 0:
        note.status_timer = weechat.hook_timer(
            timeout * 1000, 0, 1, "status_timer_cb",
            "%s:%s" % (note.name, note.status_token))
    note.update_title()
    if not runtime["unloading"]:
        update_output_title()


def status_timer_cb(data, remaining_calls):
    name, token = data.rsplit(":", 1)
    note = notes.get(name)
    if note and note.status_token == token:
        note.status_timer = ""
        note.status = ""
        note.update_title()
    return weechat.WEECHAT_RC_OK


# ----------------------------------------------------------------------------
# output buffer
# ----------------------------------------------------------------------------

def output_buffer():
    buf = weechat.buffer_search("python", OUTPUT_BUFFER)
    if not buf:
        buf = weechat.buffer_new(OUTPUT_BUFFER, "output_input_cb", "", "", "")
        weechat.buffer_set(buf, "localvar_set_type", "scratch_output")
        weechat.buffer_set(buf, "key_bind_meta-S", "/scratch stop")
        update_output_title(buf)
    return buf


def is_running(name):
    """True if Python or shell code of the note is running."""
    worker = workers.get(note_workers.get(name, ""))
    return bool(worker and worker.busy) or any(r.note == name for r in shells.values())


def running_count():
    return len([w for w in workers.values() if w.busy]) + len(shells)


def update_output_title(buf=None):
    """Title of the output buffer like /fset: running code | keys."""
    buf = buf or weechat.buffer_search("python", OUTPUT_BUFFER)
    if not buf:
        return
    count = running_count()
    c_bar = weechat.color("bar_fg")
    running = "%s%d%s running" % (weechat.color(opt("color_title_status") if count
                                                else opt("color_title_count")),
                                  count, c_bar)
    weechat.buffer_set(buf, "title",
                       "Scratch output | %s | Key(input): alt+S=stop all running code, "
                       "stop=stop all running code, "
                       "/scratch stop <note>=stop code of one note, "
                       "clear=clear buffer" % running)


def output_input_cb(data, buffer, input_data):
    text = input_data.strip()
    if text == "clear":
        weechat.buffer_clear(buffer)
    elif text == "stop":
        stop_all(buffer)
    return weechat.WEECHAT_RC_OK


def out_header(text):
    weechat.prnt_date_tags(output_buffer(), 0, "no_highlight",
                           "%s==>\t%s%s" % (weechat.color(opt("color_output_title")),
                                            weechat.color(opt("color_output_title")), text))


def out_lines(text, is_error=False, prefix=""):
    buf = output_buffer()
    color = weechat.color(opt("color_output_error")) if is_error else ""
    text = text.rstrip("\n")
    if not text:
        return
    for line in text.split("\n"):
        weechat.prnt_date_tags(buf, 0, "notify_message,no_highlight",
                               "%s\t%s%s" % (prefix, color, line))


# ----------------------------------------------------------------------------
# execution
#
# Nothing here may block WeeChat:
#   * Python code runs in a worker process (one per note, started on demand)
#     created with hook_process_hashtable("func:scratch_worker", ...).
#     The weechat API is available there through a proxy: each call
#     is sent to WeeChat as a message, executed in WeeChat's main loop and the
#     result is sent back. WeeChat itself never waits for the worker.
#   * Shell code runs in a separate process via hook_process.
#   * Both are killed after a timeout or with /scratch stop.
# ----------------------------------------------------------------------------

# API functions that need callbacks in the script itself -> not proxied
DENY_FUNCS = ["register", "buffer_new", "buffer_new_props", "bar_item_new",
              "config_new", "config_new_section", "config_new_option",
              "upgrade_new"]


def scratch_worker(data):
    """
    Worker for Python code, started with hook_process("func:scratch_worker").

    WeeChat forks and calls this function in the child process, so it never
    blocks WeeChat. It reads requests (JSON lines) from stdin, sends output and
    weechat API calls as JSON lines on stdout; the API calls are executed by
    WeeChat in py_worker_cb and the result is sent back on stdin.
    The function only returns when stdin is closed (process killed by unhook).
    """
    import sys
    import types

    proto_fd = os.dup(1)
    os.dup2(2, 1)       # stray writes to fd 1 (os.system...) go to stderr
    stdin = io.open(0, "rb", closefd=False)

    def send(**msg):
        raw = (json.dumps(msg, default=str) + "\n").encode("utf-8")
        while raw:
            raw = raw[os.write(proto_fd, raw):]

    def recv():
        line = stdin.readline()
        if not line:
            os._exit(0)
        return json.loads(line.decode("utf-8"))

    class Stream(io.TextIOBase):
        def __init__(self, kind):
            self.kind = kind

        def writable(self):
            return True

        def write(self, text):
            if text:
                send(type="out", stream=self.kind, text=text)
            return len(text)

    counter = [0]

    def call(fn, args):
        counter[0] += 1
        cid = counter[0]
        send(type="call", id=cid, fn=fn, args=args)
        while True:
            msg = recv()
            if msg.get("type") == "reply" and msg.get("id") == cid:
                break
        if "error" in msg:
            raise RuntimeError("weechat.%s: %s" % (fn, msg["error"]))
        return msg.get("result")

    class WeeChatProxy(types.ModuleType):
        """Replaces the weechat module in the worker: calls run inside WeeChat."""

        def __getattr__(self, name):
            if name.startswith("_"):
                raise AttributeError(name)
            if name.isupper():
                return call("__const__", [name])
            if name.startswith("hook_") or name in DENY_FUNCS:
                def denied(*args, **kwargs):
                    raise RuntimeError(
                        "weechat.%s needs callbacks and is not available in "
                        "scratch code (it runs in a forked process)" % name)
                return denied

            def func(*args):
                return call(name, list(args))
            return func

    proxy = WeeChatProxy("weechat")
    sys.modules["weechat"] = proxy      # "import weechat" in user code -> proxy
    sys.stdout = Stream("stdout")
    sys.stderr = Stream("stderr")
    sys.stdin = io.StringIO(u"")
    namespace = {"__name__": "__scratch__", "weechat": proxy}
    send(type="ready")

    while True:
        msg = recv()
        if msg.get("type") != "exec":
            continue
        namespace["buffer"] = msg.get("buffer", "")
        namespace["lines"] = msg.get("lines", [])
        ok, tb = True, ""
        try:
            try:
                code, is_expr = compile(msg["code"], msg["filename"], "eval"), True
            except SyntaxError:
                code, is_expr = compile(msg["code"], msg["filename"], "exec"), False
            if is_expr:
                result = eval(code, namespace)
                if result is not None:
                    print(repr(result))
            else:
                exec(code, namespace)
        except BaseException:  # noqa - user code may raise anything
            ok = False
            tb = traceback.format_exc()
        send(type="done", ok=ok, tb=tb)


workers = {}        # worker id -> PyWorker
note_workers = {}   # note name -> worker id
shells = {}         # process id -> ShellRun
id_counter = [0]


def new_id():
    id_counter[0] += 1
    return str(id_counter[0])


class OutSink(object):
    """Collects output chunks, prints complete lines, limits the amount."""

    def __init__(self):
        self.partial = {"out": "", "err": ""}
        self.count = 0
        self.truncated = False

    def feed(self, kind, text, final=False):
        data = self.partial[kind] + (text or "")
        if final:
            complete, rest = (data[:-1] if data.endswith("\n") else data), ""
        elif "\n" in data:
            complete, rest = data.rsplit("\n", 1)
        else:
            complete, rest = None, data
        if len(rest) > 65536:   # very long line without newline
            complete = rest if complete is None else complete + "\n" + rest
            rest = ""
        self.partial[kind] = rest
        if complete is not None and (complete or not final):
            self.emit(complete, kind == "err")

    def flush(self):
        self.feed("out", "", final=True)
        self.feed("err", "", final=True)

    def emit(self, text, is_error):
        limit = int_opt("max_output_lines", 2000)
        for line in text.split("\n"):
            if limit > 0 and self.count >= limit:
                if not self.truncated:
                    self.truncated = True
                    out_lines("... output truncated after %d lines "
                              "(plugins.var.python.scratch.max_output_lines)" % limit,
                              is_error=True, prefix="--")
                return
            self.count += 1
            out_lines(line, is_error=is_error)


# --- WeeChat commands ---------------------------------------------------------

def run_target_buffer(note, target):
    """Buffer for /scratch run: the scratch buffer or the last used buffer."""
    if target == "last":
        buf = runtime["last_buffer"]
        if buffer_alive(buf) and not is_scratch_buffer(buf):
            return buf
        return weechat.buffer_search_main()
    return note.buffer


def run_commands(note, lines, target="scratch"):
    buffer = run_target_buffer(note, target)
    count = 0
    skipped = 0
    for line in list(lines):
        stripped = line.strip()
        if not stripped.startswith("/"):
            continue
        # only real commands: text like "//x", "/ x" or "/path/file" would be
        # sent to the input of the scratch buffer and inserted as a new line
        if weechat.string_input_for_buffer(stripped):
            skipped += 1
            continue
        weechat.command(buffer, stripped)
        count += 1
    where = ""
    if buffer != note.buffer and buffer_alive(buffer):
        where = " in %s" % weechat.buffer_get_string(buffer, "name")
    set_status(note, "ran %d command(s)%s%s" % (
        count, where, ", skipped %d non-command line(s)" % skipped if skipped else ""))


# --- Python (worker process) --------------------------------------------------

class PyWorker(object):

    def __init__(self, note_name):
        self.id = new_id()
        self.note = note_name
        self.hook = ""
        self.ready = False
        self.busy = False
        self.pending = None     # exec message waiting for "ready"
        self.inbuf = ""
        self.sink = None
        self.timer = ""
        self.run_id = None
        self.started = 0

    def send(self, msg):
        if self.hook:
            weechat.hook_set(self.hook, "stdin", json.dumps(msg, default=str) + "\n")


def worker_start(note):
    worker = PyWorker(note.name)
    # "func:" = WeeChat forks and runs scratch_worker() in the child process;
    # the process starts in the next main loop iteration, so code is sent
    # only after the worker said "ready"
    worker.hook = weechat.hook_process_hashtable(
        "func:scratch_worker", {"stdin": "1", "buffer_flush": "1"},
        0, "py_worker_cb", worker.id)
    if not worker.hook:
        out_lines("could not start Python worker", is_error=True, prefix="--")
        return None
    workers[worker.id] = worker
    note_workers[note.name] = worker.id
    return worker


def worker_kill(worker, reason):
    if worker.timer:
        weechat.unhook(worker.timer)
        worker.timer = ""
    if worker.hook:
        weechat.unhook(worker.hook)     # kills the child process
        worker.hook = ""
    if worker.sink:
        worker.sink.flush()
    workers.pop(worker.id, None)
    if note_workers.get(worker.note) == worker.id:
        del note_workers[worker.note]
    out_lines("python (note %s): %s - variables of this note are reset"
              % (worker.note, reason), is_error=True, prefix="--")
    note = notes.get(worker.note)
    if note:
        set_status(note, "python: %s" % reason, sticky=True)


def run_python(note, code, label):
    worker = workers.get(note_workers.get(note.name, ""))
    if worker and worker.busy:
        error("Python code of note \"%s\" is still running (/scratch stop)" % note.name,
              note.buffer)
        return
    if worker is None:
        worker = worker_start(note)
        if worker is None:
            return
    out_header("python: %s (%s)" % (note.name, label))
    worker.busy = True
    worker.sink = OutSink()
    worker.run_id = new_id()
    worker.started = time.time()
    timeout = int_opt("python_timeout", 30)
    if timeout > 0:
        worker.timer = weechat.hook_timer(timeout * 1000, 0, 1, "py_timeout_cb",
                                          worker.id + ":" + worker.run_id)
    msg = {"type": "exec", "code": code, "filename": "<scratch:%s>" % note.name,
           "buffer": note.buffer, "lines": list(note.lines)}
    if worker.ready:
        worker.send(msg)
    else:
        worker.pending = msg
    set_status(note, "python: running... (/scratch stop)", sticky=True)


def py_timeout_cb(data, remaining_calls):
    worker_id, run_id = data.split(":", 1)
    worker = workers.get(worker_id)
    if worker and worker.busy and worker.run_id == run_id:
        worker.timer = ""
        worker_kill(worker, "killed after %ss (timeout)" % opt("python_timeout"))
    return weechat.WEECHAT_RC_OK


def py_handle_message(worker, msg):
    kind = msg.get("type")
    if kind == "ready":
        worker.ready = True
        if worker.pending:
            worker.send(worker.pending)
            worker.pending = None
    elif kind == "out":
        if worker.sink:
            worker.sink.feed("err" if msg.get("stream") == "stderr" else "out",
                             msg.get("text", ""))
    elif kind == "call":
        reply = {"type": "reply", "id": msg.get("id")}
        fn = msg.get("fn", "")
        args = msg.get("args") or []
        try:
            if fn == "__const__":
                reply["result"] = getattr(weechat, args[0])
            elif fn.startswith("_") or fn.startswith("hook_") or fn in DENY_FUNCS:
                raise ValueError("not allowed")
            else:
                reply["result"] = getattr(weechat, fn)(*args)
        except Exception as e:  # noqa
            reply["error"] = "%s: %s" % (type(e).__name__, e)
        worker.send(reply)
    elif kind == "done":
        if worker.timer:
            weechat.unhook(worker.timer)
            worker.timer = ""
        if worker.sink:
            worker.sink.flush()
        if not msg.get("ok"):
            for line in msg.get("tb", "").rstrip("\n").split("\n"):
                out_lines(line, is_error=True)
        worker.busy = False
        note = notes.get(worker.note)
        if note:
            set_status(note, "python: %s in %.2fs (see %s)" % (
                "ok" if msg.get("ok") else "ERROR", time.time() - worker.started,
                OUTPUT_BUFFER), sticky=True)


def py_worker_cb(data, command, rc, out, err):
    worker = workers.get(data)
    if worker is None:
        return weechat.WEECHAT_RC_OK
    if out:
        worker.inbuf += out
        while "\n" in worker.inbuf:
            line, worker.inbuf = worker.inbuf.split("\n", 1)
            if not line.strip():
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                msg = {"type": "out", "stream": "stdout", "text": line + "\n"}
            py_handle_message(worker, msg)
            if worker.id not in workers:    # killed while handling
                return weechat.WEECHAT_RC_OK
    if err:
        # raw output on fd 1/2 (os.system, C extensions, interpreter errors)
        if worker.sink is None:
            worker.sink = OutSink()
        worker.sink.feed("err", err)
    rc = int(rc)
    if rc >= 0 or rc == weechat.WEECHAT_HOOK_PROCESS_ERROR:
        worker.hook = ""    # process is gone
        worker_kill(worker, "Python worker exited (rc %d)" % rc)
    return weechat.WEECHAT_RC_OK


# --- shell --------------------------------------------------------------------

class ShellRun(object):
    def __init__(self, note_name):
        self.id = new_id()
        self.note = note_name
        self.hook = ""
        self.sink = OutSink()
        self.started = time.time()


def run_shell(note, script, label):
    run = ShellRun(note.name)
    timeout = int_opt("shell_timeout", 60) * 1000
    out_header("shell: %s (%s)" % (note.name, label))
    # script is passed as argument, no stdin needed
    run.hook = weechat.hook_process_hashtable(
        "sh", {"arg1": "-c", "arg2": script, "buffer_flush": "1"},
        max(timeout, 0), "shell_cb", run.id)
    if not run.hook:
        out_lines("could not start shell", is_error=True, prefix="--")
        return
    shells[run.id] = run
    set_status(note, "shell: running... (/scratch stop)", sticky=True)


def shell_cb(data, command, rc, out, err):
    run = shells.get(data)
    if run is None:
        return weechat.WEECHAT_RC_OK
    run.sink.feed("out", out)
    run.sink.feed("err", err)
    rc = int(rc)
    if rc >= 0 or rc == weechat.WEECHAT_HOOK_PROCESS_ERROR:
        run.sink.flush()
        del shells[data]
        if rc == weechat.WEECHAT_HOOK_PROCESS_ERROR:
            msg = "error or timeout (killed)"
        else:
            msg = "exit code %d" % rc
        out_lines(msg, is_error=(rc != 0), prefix="--")
        note = notes.get(run.note)
        if note:
            set_status(note, "shell: %s in %.2fs (see %s)" % (
                msg, time.time() - run.started, OUTPUT_BUFFER), sticky=True)
    return weechat.WEECHAT_RC_OK


def stop_processes(name=None, include_idle=False):
    """
    Kill running Python/shell code of the note "name" (None = all notes).
    Idle Python workers (which only keep the variables) are killed only with
    include_idle. Return the number of stopped processes.
    """
    stopped = 0
    for worker in list(workers.values()):
        if (name is None or worker.note == name) and (worker.busy or include_idle):
            worker_kill(worker, "stopped by /scratch stop")
            stopped += 1
    for run_id, run in list(shells.items()):
        if name is None or run.note == name:
            weechat.unhook(run.hook)        # kills the child process
            run.sink.flush()
            del shells[run_id]
            out_lines("shell (note %s) stopped by /scratch stop" % run.note,
                      is_error=True, prefix="--")
            stopped += 1
            note = notes.get(run.note)
            if note:
                set_status(note, "shell: stopped by /scratch stop", sticky=True)
    update_output_title()
    return stopped


def stop_note(note, include_idle=False):
    if not stop_processes(note.name, include_idle):
        set_status(note, "nothing running")


def stop_all(buffer):
    """Stop all running code (used in the output buffer and other buffers)."""
    count = stop_processes()
    msg = "stopped %d process(es)" % count if count else "nothing running"
    if buffer == weechat.buffer_search("python", OUTPUT_BUFFER):
        out_lines(msg, prefix="--")
    else:
        feedback(buffer, msg)


# ----------------------------------------------------------------------------
# script export / import (live script editing)
# ----------------------------------------------------------------------------

def script_lang(filename):
    return SCRIPT_LANGS.get(os.path.splitext(filename)[1].lower())


def script_dir(lang):
    return eval_path("${weechat_data_dir}/" + lang)


def loaded_script(lang, path=None, name=None):
    """Find a loaded script by path or by name: return (name, filename)."""
    result = ("", "")
    infolist = weechat.infolist_get(lang + "_script", "", "")
    if not infolist:
        return result
    while weechat.infolist_next(infolist):
        s_name = weechat.infolist_string(infolist, "name")
        s_file = weechat.infolist_string(infolist, "filename")
        if (path and os.path.realpath(s_file) == os.path.realpath(path)) or \
                (name and s_name == name):
            result = (s_name, s_file)
            break
    weechat.infolist_free(infolist)
    return result


def script_export(note, args):
    words = args.split()
    force = "-force" in words
    noload = "-noload" in words
    names = [w for w in words if not w.startswith("-")]
    meta = note_meta(note.name)
    filename = os.path.basename(names[0]) if names else meta.get("script", "")
    if not filename:
        error("missing file name: /scratch script <name.py> [-noload] [-force]",
              note.buffer)
        return
    lang = script_lang(filename)
    if not lang:
        error("unknown script extension (known: %s)" % " ".join(sorted(SCRIPT_LANGS)),
              note.buffer)
        return
    if not note.lines:
        error("note is empty", note.buffer)
        return
    directory = script_dir(lang)
    path = os.path.join(directory, filename)
    own_file = loaded_script("python", name=SCRIPT_NAME)[1]
    if own_file and os.path.realpath(own_file) == os.path.realpath(path):
        error("refusing to overwrite %s itself" % SCRIPT_NAME, note.buffer)
        return
    if os.path.exists(path) and meta.get("script") != filename and not force:
        error("%s already exists and is not linked to this note, "
              "use -force to overwrite it" % path, note.buffer)
        return
    try:
        if not os.path.isdir(directory):
            os.makedirs(directory)
        with io.open(path, "w", encoding="utf-8") as f:
            f.write(u"\n".join(note.lines) + u"\n")
    except (IOError, OSError) as e:
        error("cannot write %s: %s" % (path, e), note.buffer)
        return
    meta["script"] = filename
    save_state()
    if noload:
        set_status(note, "saved %s" % path)
        return
    loaded_name = loaded_script(lang, path=path)[0]
    if loaded_name:
        weechat.command("", "/%s reload %s" % (lang, loaded_name))
        action = "reloaded"
    else:
        weechat.command("", "/%s load %s" % (lang, path))
        action = "loaded"
    set_status(note, "script %s saved and %s (messages: core buffer)" % (filename, action))


def note_import(note, arg):
    path = arg.strip()
    if not path:
        error("missing file: /scratch import <file>", note.buffer)
        return
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        lang = script_lang(path)
        candidates = [os.path.join(script_dir(lang), path)] if lang else []
        candidates.append(os.path.join(notes_dir(), path))
        path = next((c for c in candidates if os.path.isfile(c)), path)
    try:
        with io.open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except (IOError, OSError) as e:
        error("cannot read %s: %s" % (path, e), note.buffer)
        return
    was_empty = not note.lines
    lines = content[:-1].split("\n") if content.endswith("\n") else content.split("\n")
    note.insert(lines)
    lang = script_lang(path)
    if was_empty and lang and \
            os.path.realpath(os.path.dirname(path)) == os.path.realpath(script_dir(lang)):
        note_meta(note.name)["script"] = os.path.basename(path)
        save_state()
    set_status(note, "imported %d lines from %s" % (len(lines), path))


# ----------------------------------------------------------------------------
# capture / append
# ----------------------------------------------------------------------------

def feedback(buffer, msg):
    """Short message in a normal buffer (not logged), or in the core buffer."""
    if buffer and buffer_alive(buffer) and not is_scratch_buffer(buffer):
        weechat.prnt_date_tags(buffer, 0, "no_log,notify_none,no_highlight",
                               "%s\t%s" % (SCRIPT_NAME, msg))
    else:
        info(msg)


def append_to_note(name, lines, buffer):
    if not NAME_RE.match(name):
        error("invalid note name \"%s\"" % name)
        return False
    note = get_note(name)
    note.append(lines)
    set_status(note, "%d line(s) appended" % len(lines))
    if note.buffer != buffer:
        feedback(buffer, "added to note \"%s\" (/scratch %s)" % (name, name))
    return True


def capture_cb(data, signal, hashtable):
    buffer = hashtable.get("_buffer", "")
    if not buffer or is_scratch_buffer(buffer):
        return weechat.WEECHAT_RC_OK
    message = hashtable.get("_chat_line_message", "")
    prefix = weechat.string_remove_color(hashtable.get("_chat_line_prefix", ""), "")
    if not message and not prefix:
        return weechat.WEECHAT_RC_OK
    try:
        date = time.strftime("%Y-%m-%d",
                             time.localtime(int(hashtable.get("_chat_line_date", "0"))))
    except (ValueError, OverflowError):
        date = ""
    variables = {
        "time": hashtable.get("_chat_line_time", ""),
        "date": date,
        "buffer": hashtable.get("_buffer_name", ""),
        "buffer_full": hashtable.get("_buffer_full_name", ""),
        "nick": hashtable.get("_chat_line_nick", ""),
        "prefix": prefix,
        "message": message,
    }
    text = weechat.string_eval_expression(opt("capture_format"), {}, variables, {})
    append_to_note(opt("capture_note") or DEFAULT_NOTE, text.split("\n"), buffer)
    return weechat.WEECHAT_RC_OK


# ----------------------------------------------------------------------------
# callbacks
# ----------------------------------------------------------------------------

def buffer_input_cb(data, buffer, input_data):
    note = note_by_buffer(buffer)
    if note is None:
        return weechat.WEECHAT_RC_OK
    # WeeChat passes "//text" as-is to the input callback: remove the escape
    # slash, so the note contains "/text" (and /scratch run executes it)
    new_lines = [line[1:] if line.startswith("//") else line
                 for line in input_data.split("\n")]
    if note.editing is not None and 0 <= note.editing < len(note.lines):
        index = note.editing
        note.editing = None
        note.replace(index, new_lines)
    else:
        note.editing = None
        note.insert(new_lines)
    return weechat.WEECHAT_RC_OK


def buffer_close_cb(data, buffer):
    note = note_by_buffer(buffer)
    if note is not None:
        note.save()
        if not runtime["unloading"]:
            stop_note(note, include_idle=True)
        note.buffer = ""
        note.editing = None
        note.drawn = 0
        save_state()
    return weechat.WEECHAT_RC_OK


def buffer_switch_cb(data, signal, signal_data):
    if signal_data and not is_scratch_buffer(signal_data):
        runtime["last_buffer"] = signal_data
    return weechat.WEECHAT_RC_OK


def mouse_cb(data, signal, hashtable):
    note = note_by_buffer(hashtable.get("_buffer", ""))
    if note is None or not note.lines:
        return weechat.WEECHAT_RC_OK
    try:
        y = int(hashtable.get("_chat_line_y", "-1"))
    except ValueError:
        return weechat.WEECHAT_RC_OK
    if 0 <= y < len(note.lines):
        note.move_cursor(y)
    return weechat.WEECHAT_RC_OK


def watch_timer_cb(data, remaining_calls):
    """Reload notes whose file was changed by another program."""
    if not opt_on("auto_reload"):
        return weechat.WEECHAT_RC_OK
    for note in list(notes.values()):
        mtime = file_mtime(note_path(note.name))
        if mtime is not None and mtime != note.mtime:
            note.reload("reloaded: file changed externally (alt+u = undo)")
    return weechat.WEECHAT_RC_OK


def completion_cb(data, completion_item, buffer, completion):
    names = set(saved_note_names()) | set(notes.keys())
    # completion_list_add exists since WeeChat 2.9
    list_add = getattr(weechat, "completion_list_add", None) or weechat.hook_completion_list_add
    for name in sorted(names):
        list_add(completion, name, 0, weechat.WEECHAT_LIST_POS_SORT)
    return weechat.WEECHAT_RC_OK


def config_cb(data, option, value):
    for note in notes.values():
        note.redraw(scroll=False)
    update_bindings()
    setup_timer()
    return weechat.WEECHAT_RC_OK


def update_bindings():
    if opt_on("bind_mouse"):
        weechat.key_bind("mouse", {MOUSE_KEY: MOUSE_CMD})
    else:
        weechat.key_unbind("mouse", MOUSE_KEY)
    if opt_on("bind_cursor"):
        weechat.key_bind("cursor", {CURSOR_KEY: CURSOR_CMD})
    else:
        weechat.key_unbind("cursor", CURSOR_KEY)


def setup_timer():
    if runtime["timer"]:
        weechat.unhook(runtime["timer"])
    interval = max(int_opt("auto_reload_interval", 2), 1)
    runtime["timer"] = weechat.hook_timer(interval * 1000, 0, 0, "watch_timer_cb", "")


def unload_cb():
    for note in notes.values():
        note.save()
    save_state()                    # remember open notes for restore_open
    runtime["unloading"] = True
    if opt_on("bind_mouse"):
        weechat.key_unbind("mouse", MOUSE_KEY)
    if opt_on("bind_cursor"):
        weechat.key_unbind("cursor", CURSOR_KEY)
    return weechat.WEECHAT_RC_OK


# ----------------------------------------------------------------------------
# list / remove notes
# ----------------------------------------------------------------------------

def all_note_names():
    """All notes (files + loaded), sorted: the order used by /scratch list."""
    return sorted(set(saved_note_names()) | set(notes.keys()))


def note_line_count(name):
    note = notes.get(name)
    if note:
        return len(note.lines)
    try:
        with io.open(note_path(name), "r", encoding="utf-8", errors="replace") as f:
            return len(f.read().splitlines())
    except (IOError, OSError):
        return 0


def parse_note_targets(tokens, names):
    """
    Resolve "3", "1-4", "1,3,5-7", "all" or note names to note names
    (numbers are the ones shown by /scratch list).
    Return (selected names, list of invalid tokens).
    """
    selected, invalid = [], []
    for token in tokens:
        for part in token.split(","):
            if not part:
                continue
            match = re.match(r"^(\d+)(?:-(\d+))?$", part)
            if part == "all":
                selected.extend(names)
            elif match:
                first = int(match.group(1))
                last = int(match.group(2) or first)
                first, last = min(first, last), max(first, last)
                if first < 1 or last > len(names):
                    invalid.append("%s (valid numbers: 1-%d)" % (part, len(names)))
                else:
                    selected.extend(names[first - 1:last])
            elif part in names:
                selected.append(part)
            else:
                invalid.append(part)
    unique = []
    for name in selected:
        if name not in unique:
            unique.append(name)
    return unique, invalid


def remove_note(name):
    """Remove a note: stop its code, close its buffer, delete its file."""
    note = notes.pop(name, None)
    if note:
        stop_processes(name, include_idle=True)
        if buffer_alive(note.buffer):
            # note is not in "notes" any more -> close callback does not save
            weechat.buffer_close(note.buffer)
    for path in (note_path(name), note_path(name) + ".tmp"):
        try:
            os.remove(path)
        except OSError:
            pass
    meta = state["notes"].pop(name, {})
    if name in state["open"]:
        state["open"].remove(name)
    return meta.get("script")


def cmd_remove(args, buffer):
    tokens = args.split()
    confirmed = "-yes" in tokens
    tokens = [t for t in tokens if t != "-yes"]
    names = all_note_names()
    if not tokens:
        error("/scratch remove <number|range|name|all> [...] -yes "
              "(numbers: see /scratch list)")
        return
    selected, invalid = parse_note_targets(tokens, names)
    if invalid:
        error("unknown note(s): %s (see /scratch list)" % ", ".join(invalid))
        return
    if not selected:
        error("no notes to remove")
        return
    if not confirmed:
        info("this removes %d note(s) and their files: %s" % (
            len(selected), ", ".join(selected)))
        info("confirm with: /scratch remove %s -yes" % " ".join(tokens))
        return
    scripts = []
    for name in selected:
        script = remove_note(name)
        if script:
            scripts.append(script)
    save_state()
    target = buffer if buffer_alive(buffer) else ""
    feedback(target, "removed %d note(s): %s" % (len(selected), ", ".join(selected)))
    if scripts:
        feedback(target, "script files saved with /scratch script were kept: %s"
                 % ", ".join(scripts))


# ----------------------------------------------------------------------------
# /scratch command
# ----------------------------------------------------------------------------

NOTE_SUBCOMMANDS = ("up", "down", "page-up", "page-down", "top", "bottom", "goto",
                    "move-up", "move-down",
                    "edit", "cancel", "add", "del", "clear", "reload",
                    "undo", "redo", "mark", "unmark", "todo", "search",
                    "script", "import", "run", "py", "sh")
GLOBAL_SUBCOMMANDS = ("open", "list", "close", "append", "stop", "remove",
                      "dismiss")


def cmd_scratch(data, buffer, args):
    argv = args.split(None, 1)
    sub = argv[0] if argv else ""
    rest = argv[1] if len(argv) > 1 else ""

    if sub in ("", "open") or (sub not in NOTE_SUBCOMMANDS and
                               sub not in GLOBAL_SUBCOMMANDS):
        name = rest.strip() if sub == "open" else (sub or DEFAULT_NOTE)
        name = name or DEFAULT_NOTE
        if not NAME_RE.match(name):
            error("invalid note name \"%s\" (allowed: letters, digits, _ . -)" % name)
            return weechat.WEECHAT_RC_ERROR
        get_note(name).open()
        return weechat.WEECHAT_RC_OK

    if sub == "list":
        names = all_note_names()
        open_names = [n for n, note in notes.items() if buffer_alive(note.buffer)]
        info("notes in %s:" % notes_dir())
        if not names:
            weechat.prnt("", "  (none)")
        width = len(str(len(names)))
        for number, name in enumerate(names, 1):
            script = state["notes"].get(name, {}).get("script")
            weechat.prnt("", "  %*d. %s (%d lines)%s%s" % (
                width, number, name, note_line_count(name),
                " [open]" if name in open_names else "",
                " [script: %s]" % script if script else ""))
        if names:
            weechat.prnt("", "  remove notes with: /scratch remove <number|range|name|all> -yes")
        return weechat.WEECHAT_RC_OK

    if sub == "remove":
        cmd_remove(rest, buffer)
        return weechat.WEECHAT_RC_OK

    if sub == "dismiss":
        # remove the status message from the title (current note, given note
        # or all notes with -all); "running..." stays while code is running
        name = rest.strip()
        if name == "-all":
            targets = list(notes.values())
        elif name:
            targets = [notes[name]] if name in notes else []
            if not targets:
                error("unknown note \"%s\"" % name)
                return weechat.WEECHAT_RC_ERROR
        else:
            note = note_by_buffer(buffer)
            targets = [note] if note else list(notes.values())
        for note in targets:
            if note.status and not is_running(note.name):
                set_status(note, "")
        return weechat.WEECHAT_RC_OK

    if sub == "close":
        name = rest.strip()
        note = get_note(name, create=False) if name else note_by_buffer(buffer)
        if note and buffer_alive(note.buffer):
            weechat.buffer_close(note.buffer)
        else:
            error("no open note to close")
        return weechat.WEECHAT_RC_OK

    if sub == "append":
        parts = rest.split(None, 1)
        if len(parts) < 2:
            error("/scratch append <note> <text>")
            return weechat.WEECHAT_RC_ERROR
        append_to_note(parts[0], [parts[1]], buffer)
        return weechat.WEECHAT_RC_OK

    if sub == "stop":
        # in a note: stop its code; with a name: that note; elsewhere
        # (e.g. in scratch-output): stop all running code
        name = rest.strip()
        note = get_note(name, create=False) if name else note_by_buffer(buffer)
        if note:
            stop_note(note)
        elif name:
            error("unknown note \"%s\"" % name)
        else:
            stop_all(buffer)
        return weechat.WEECHAT_RC_OK

    # all other subcommands act on the note of the current buffer
    note = note_by_buffer(buffer)
    if note is None:
        error("/scratch %s must be used in a scratch buffer" % sub)
        return weechat.WEECHAT_RC_ERROR
    flags = rest.split()

    if sub == "up":
        note.move_cursor(note.cursor - 1)
    elif sub == "down":
        note.move_cursor(note.cursor + 1)
    elif sub == "page-up":
        note.page(-1)
    elif sub == "page-down":
        note.page(1)
    elif sub == "top":
        note.move_cursor(0)
    elif sub == "bottom":
        note.move_cursor(len(note.lines) - 1)
    elif sub == "goto":
        try:
            note.move_cursor(int(rest) - 1)
        except ValueError:
            error("/scratch goto <line number>", buffer)
            return weechat.WEECHAT_RC_ERROR
    elif sub == "move-up":
        note.move(-1)
    elif sub == "move-down":
        note.move(1)
    elif sub == "edit":
        note.start_edit(toggle="-load" not in flags)
    elif sub == "cancel":
        note.cancel_edit()
    elif sub == "add":
        note.insert([rest])
    elif sub == "del":
        note.delete()
    elif sub == "clear":
        if rest.strip() != "-yes":
            error("this deletes all lines of \"%s\", confirm with: /scratch clear -yes"
                  % note.name, buffer)
            return weechat.WEECHAT_RC_OK
        note.clear()
    elif sub == "reload":
        note.reload("reloaded from file (alt+u = undo)")
    elif sub == "undo":
        note.undo()
    elif sub == "redo":
        note.redo()
    elif sub == "mark":
        note.toggle_mark(all_lines="-all" in flags)
    elif sub == "unmark":
        note.unmark()
    elif sub == "todo":
        note.toggle_todo()
    elif sub == "search":
        note.find_next(rest.strip() or None)
    elif sub == "script":
        script_export(note, rest)
    elif sub == "import":
        note_import(note, rest)
    elif sub in ("run", "py", "sh"):
        if not note.lines:
            return weechat.WEECHAT_RC_OK
        marked = note.marked_indexes()
        if "-all" in flags:
            indexes, label = range(len(note.lines)), "all %d lines" % len(note.lines)
        elif "-line" in flags:
            indexes, label = [note.cursor], "line %d" % (note.cursor + 1)
        elif marked:
            indexes, label = marked, "%d marked lines" % len(marked)
        elif sub == "run":
            indexes, label = [note.cursor], "line %d" % (note.cursor + 1)
        else:
            indexes, label = range(len(note.lines)), "all %d lines" % len(note.lines)
        lines = [note.lines[i] for i in indexes]
        if sub == "run":
            if "-last" in flags:
                target = "last"
            elif "-scratch" in flags:
                target = "scratch"
            else:
                target = opt("run_target")
            run_commands(note, lines, target)
        elif sub == "py":
            run_python(note, "\n".join(lines), label)
        else:
            run_shell(note, "\n".join(lines), label)
    return weechat.WEECHAT_RC_OK


HELP = """\
    open: open (or create) a note; "/scratch" alone opens "%(default)s"
    list: list all notes with numbers (used by remove)
  remove: remove notes and their files: by number, range (1-4), list
          (1,3,5-7), name or "all"; without -yes only shows what would be
          removed; script files saved with /scratch script are kept
   close: close the note buffer (content stays saved)
  append: append a line at the end of a note (works in any buffer)
      up/down/page-up/page-down/top/bottom/goto: move the cursor
          (page-up/page-down also scroll the window by one page)
  move-up/move-down: move the current line (or the marked lines)
    edit: load current line into input bar; next Enter replaces it (again = cancel);
          -load: always (re)load the cursor line, never cancel (alt+enter)
  cancel: cancel editing
     add: insert a line below the cursor (without text: empty line)
     del: delete the current line (or the marked lines)
   clear: delete all lines (needs -yes)
  reload: reload the note from its file
    undo: undo last change (also external reload, clear, del...)
    redo: redo last undone change
    mark: mark/unmark current line (-all: all lines)
  unmark: unmark all lines
    todo: toggle todo checkbox "[ ]" / "[x]" of current (or marked) lines
  search: search text (case insensitive) and jump to next match;
          without text: jump to next match of last search
  script: save the note as script file in the language directory of WeeChat
          (e.g. ~/.local/share/weechat/python/) and load it, or reload it if
          it is already loaded; without file name the last one of this note
          is used; an existing file that is not linked to this note is only
          overwritten with -force; -noload: save only
  import: insert a file below the cursor (relative script names are searched
          in the language directory: "/scratch import foo.py")
     run: execute WeeChat commands: current line, marked lines or all lines
          (-all); only lines that are real commands are run.
          -scratch: run in the scratch buffer ("/exec -o cmd" appends the
          output of cmd to the note), -last: run in the last used buffer
          (default: option run_target)
      py: execute the note (or marked lines, -line: current line, -all: all
          lines) as Python code in a forked process (hook_process "func:",
          WeeChat is never blocked); variables persist per note;
          "weechat" (API proxy), "buffer" and "lines" are available;
          a single expression prints its value (like a REPL)
      sh: like py, but with /bin/sh
  dismiss: remove the status message from the title of this note (or of the
          given note, -all: all notes); messages also disappear by themselves
          after status_timeout seconds, except running code and the result of
          the last run
    stop: kill running Python/shell code of this note (or of the given
          note); in the buffer "%(output)s" or other buffers: of all notes

Output of py/sh is printed in the buffer "%(output)s". There, alt+S or
"/scratch stop" (or typing "stop") stops all running code, "clear" clears it.

Text typed in a scratch buffer is inserted below the cursor.
Start a line with "//" to insert text that begins with "/".
Multi-line paste inserts all lines.

Keys in scratch buffers:
  up / down             move cursor
  pgup / pgdn           page up / down (cursor moves with the page)
  alt+home / alt+end    first / last line
  alt+up / alt+down     move current line (or marked lines)
  alt+enter             put current line into input bar (Enter replaces the line,
                        like alt+enter in /fset)
  alt+e                 edit current line (again: cancel)
  alt+D                 delete current line (or marked lines)   (alt+shift+d)
  alt+u / alt+U         undo / redo
  alt+,                 mark/unmark current line
  shift+down / shift+up mark and move down / move up and mark
  alt+t                 toggle todo checkbox
  alt+n                 jump to next search match
  alt+R                 run line(s) as WeeChat command          (alt+shift+r)
  alt+X                 run note (or marked lines) as Python    (alt+shift+x)
  alt+S                 stop running Python/shell code          (alt+shift+s)
  mouse click           move cursor to clicked line
Key in cursor mode (/cursor, or middle click in chat):
  n                     add the chat line under the cursor to the note
                        "capture_note" (format: option capture_format)

Colors: comments (#), WeeChat commands (/), todo lines, marked lines and
search matches have their own colors (options color_*).

Notes are saved automatically to the directory of option "directory"; they
are reloaded when the file is changed by another program (auto_reload), so
you can edit a note with your editor at the same time. Open notes are
reopened after a restart or /upgrade (restore_open).

Python and shell code run in child processes, so endless loops or slow
code never block WeeChat; they are killed after python_timeout/shell_timeout
seconds or with /scratch stop. In Python, every weechat.* call is executed by
WeeChat (all API functions except those needing callbacks, like hook_*;
for callbacks use /scratch script). The code runs with your user rights.

Examples:
  open the default note / a note named "todo":
    /scratch
    /scratch todo
  insert a line that starts with "/" (type it in the scratch buffer):
    //join #weechat
  run the line under the cursor as WeeChat command (or press alt+R):
    /scratch run
  run all command lines of the note, e.g. a list of channels to join:
    /scratch run -all
  run the command lines in the buffer you used before the scratch buffer:
    /scratch run -last
  append the output of a shell command to the note (type it in the scratch
  buffer, the output is inserted below the cursor):
    /exec -o uptime
  Python: put these lines in a note and run them with alt+X:
    for name in ("weechat.look.buffer_time_format", "weechat.look.prefix_suffix"):
        print(name, "=", weechat.config_string(weechat.config_get(name)))
  Python: evaluate only the line under the cursor (prints the value):
    len(lines)
    /scratch py -line
  write a script in the note "myscript", then save and (re)load it after
  each change:
    /scratch myscript
    /scratch script myscript.py
    /scratch script
  edit an existing script in a note:
    /scratch go
    /scratch import go.py
  save a URL from any buffer to the note "links":
    /scratch append links https://weechat.org/
  capture chat lines into the note "irc":
    /set plugins.var.python.scratch.capture_note irc
    /cursor  (move to the line, then press n)
  mark three lines and run only them as shell script:
    alt+, (on each line)
    /scratch sh
  search and jump to the next match:
    /scratch search TODO
    alt+n
  stop an endless loop (in the note or in %(output)s):
    alt+S
  stop running code of the note "test" from any buffer:
    /scratch stop test
  remove the status message (e.g. "python: ERROR") from the title:
    /scratch dismiss
  undo an accidental delete:
    alt+u
  delete all lines of the note:
    /scratch clear -yes
  list notes and remove some of them (file on disk is deleted):
    /scratch list
    /scratch remove 3 -yes
    /scratch remove 1-4 -yes
    /scratch remove 2,5,7-9 -yes
    /scratch remove todo links -yes
  show what would be removed, then remove all notes:
    /scratch remove all
    /scratch remove all -yes
""" % {"default": DEFAULT_NOTE, "output": OUTPUT_BUFFER}


if __name__ == "__main__" and IMPORT_OK:
    if weechat.register(SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION, SCRIPT_LICENSE,
                        SCRIPT_DESC, "unload_cb", ""):
        for option, (default, desc) in SETTINGS.items():
            if not weechat.config_is_set_plugin(option):
                weechat.config_set_plugin(option, default)
            weechat.config_set_desc_plugin(option, "%s (default: \"%s\")" % (desc, default))

        weechat.hook_command(
            SCRIPT_NAME, SCRIPT_DESC,
            "[open] [<name>] || list || remove <number|range|name|all>... -yes"
            " || close [<name>] || append <name> <text> || dismiss [<name>|-all]"
            " || up|down|page-up|page-down|top|bottom|move-up|move-down|cancel|del"
            " || goto <n> || edit [-load]"
            " || add [<text>] || clear -yes || reload || undo || redo"
            " || mark [-all] || unmark || todo || search [<text>]"
            " || script [<file>] [-noload] [-force] || import <file>"
            " || run [-all] [-last|-scratch] || py [-line|-all] || sh [-line|-all]"
            " || stop [<name>]",
            HELP,
            "open %(scratch_notes)"
            " || list || remove %(scratch_notes)|all|-yes %*"
            " || close %(scratch_notes) || append %(scratch_notes)"
            " || dismiss %(scratch_notes)|-all"
            " || up || down || page-up || page-down || top || bottom || goto"
            " || move-up || move-down"
            " || edit -load || cancel || add || del || clear -yes || reload"
            " || undo || redo || mark -all || unmark || todo || search"
            " || script -noload|-force -noload|-force || import %(filename)"
            " || run -all|-last|-scratch -all|-last|-scratch"
            " || py -line|-all || sh -line|-all || stop %(scratch_notes)"
            " || %(scratch_notes)",
            "cmd_scratch", "")
        weechat.hook_completion("scratch_notes", "scratch note names", "completion_cb", "")
        weechat.hook_hsignal("scratch_mouse", "mouse_cb", "")
        weechat.hook_hsignal("scratch_capture", "capture_cb", "")
        weechat.hook_signal("buffer_switch", "buffer_switch_cb", "")
        weechat.hook_config("plugins.var.python.%s.*" % SCRIPT_NAME, "config_cb", "")
        current = weechat.current_buffer()
        if not is_scratch_buffer(current):
            runtime["last_buffer"] = current
        update_bindings()
        setup_timer()
        load_state()
        if opt_on("restore_open"):
            for name in list(state["open"]):
                if NAME_RE.match(name):
                    get_note(name).open(switch=False)
