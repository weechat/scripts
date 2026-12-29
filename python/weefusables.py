# -*- coding: utf-8 -*-
#
# SPDX-FileCopyrightText: 2021-2026 nils_2 <weechatter@arcor.de>
# SPDX-License-Identifier: GPL-3.0-or-later
#
# set message tag, when confusables chars will be used in words
#
# eg /!\ THΙS ⅭᎻΑΝNΕᏞ HᎪЅ ΜOVED TⲞ ⅠᎡϹ.ᏞⅠⲂERА.ⅭⲎᎪТ #HAΜᎡᎪⅮIΟ ⁄!＼
#
# 2026-12-29: nils_2, (libera.#weechat)
#       0.3 : precompile regexes, strip IRC colors & zero-width chars, use finditer(),
#             prevent duplicate tags, fix hook_line return & tag reload, add whole_words option,
#             ignore own messages, check notices, improve performance of regexes,
#             use dictionaries of spell plugin (aspell) to avoid false positives,
#             add tag "confusable_word_<word>", add command "/weefusables test <text>"
# 2021-06-28: nils_2, (libera.#weechat)
#       0.2 : make script less greedy
# 2021-06-23: nils_2, (libera.#weechat)
#       0.1 : initial release
#
# requires: WeeChat version 3.2
# idea by trn
#
# Development is currently hosted at
# https://github.com/weechatter/weechat-scripts
#
# pip3 install confusables
# Debian/Ubuntu/Raspberry Pi OS:
# pip3 install --user --break-system-packages confusables

import_ok = True

try:
    import re
    import unicodedata
    import weechat
except Exception:
    print('This script must be run under WeeChat.')
    print('Get WeeChat now at: https://weechat.org/')
    import_ok = False

# optional, used to check words with aspell
try:
    import ctypes
    import ctypes.util
except Exception:
    ctypes = None

try:
    from confusables import confusable_regex
except Exception:
    print('Confusables has to be installed.')
    print('Install it using `pip3 install confusables`')
    print('Debian/Ubuntu/Raspberry Pi OS: `pip3 install --user --break-system-packages confusables`')
    import_ok = False

SCRIPT_NAME = 'weefusables'
SCRIPT_AUTHOR = 'nils_2 <weechatter@arcor.de>'
SCRIPT_VERSION = '0.3'
SCRIPT_LICENSE = 'GPL-3.0-or-later'
SCRIPT_DESC = 'set message tag when confusables chars will be used in words'

# option: (default value, description)
DEFAULTS = {
    'tags': ('confusable_filter', 'set tag to use for /filter'),
    'message_tags': ('irc_privmsg,irc_notice', 'catch only messages with these tags (optional, empty = all messages): comma-separated list of tags that must be in message (logical "or"); it is possible to combine many tags as a logical "and" with separator +; wildcard * is allowed in tags'),
    'list_of_words': ('moved,irc,freenode,libera,channel,server,network,crypto,bitcoin,airdrop,discord,telegram,nickserv,admin,http', 'comma separated list of words to check'),
    'whole_words': ('off', 'match whole words only to avoid false positives inside longer words (on/off)'),
    'spell_check': ('on', 'do not tag words known by the dictionaries of the spell plugin (on/off); needs WeeChat spell plugin with aspell and a dictionary set for the buffer; add your own exceptions with /spell addword'),
}
OPTIONS = {option: value[0] for option, value in DEFAULTS.items()}

COMPILED_PATTERNS = []
HOOK_LINE = ''

# zero-width/invisible chars and strike-through overlays
INVISIBLE_RE = re.compile(r'[\u00ad\u0335-\u0338\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]')

# chars that can join two parts of a word ("don't", "e-mail")
APOSTROPHES = "'\u2019"
WORD_JOINERS = APOSTROPHES + '-'

# padding chars allowed between two letters ("m.o.v.e.d"), limited to a few chars
PADDING = r'[*_~|`\-.]{0,3}'

# chars missing in the table of confusables module
EXTRA_CONFUSABLES = {'b': '\u2c82'}


def char_regex(char):
    extra = EXTRA_CONFUSABLES.get(char.lower())
    return f'(?:{confusable_regex(char)}|[{extra}])' if extra else confusable_regex(char)


class Speller:
    """Check words with libaspell, using the dictionaries of WeeChat spell plugin."""

    def __init__(self):
        self.lib = None
        self.lib_searched = False
        self.spellers = {}
        self.cache = {}
        self.added = {}

    def load(self):
        if self.lib_searched:
            return self.lib
        self.lib_searched = True
        if not ctypes:
            return None
        for name in ('libaspell.so.15', 'libaspell.15.dylib', None):
            try:
                name = name or ctypes.util.find_library('aspell')
                if not name:
                    continue
                lib = ctypes.CDLL(name)
                ptr, string, integer = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
                for func, restype, argtypes in (
                        ('new_aspell_config', ptr, []),
                        ('delete_aspell_config', None, [ptr]),
                        ('aspell_config_replace', integer, [ptr, string, string]),
                        ('new_aspell_speller', ptr, [ptr]),
                        ('aspell_error_number', ctypes.c_uint, [ptr]),
                        ('delete_aspell_can_have_error', None, [ptr]),
                        ('to_aspell_speller', ptr, [ptr]),
                        ('delete_aspell_speller', None, [ptr]),
                        ('aspell_speller_add_to_session', integer, [ptr, string, integer]),
                        ('aspell_speller_check', integer, [ptr, string, integer])):
                    getattr(lib, func).restype = restype
                    getattr(lib, func).argtypes = argtypes
                self.lib = lib
                break
            except (OSError, AttributeError):
                continue
        return self.lib

    def get_speller(self, lang):
        if lang not in self.spellers:
            config = self.lib.new_aspell_config()
            self.lib.aspell_config_replace(config, b'lang', lang.encode())
            self.lib.aspell_config_replace(config, b'encoding', b'utf-8')
            result = self.lib.new_aspell_speller(config)
            self.lib.delete_aspell_config(config)
            if self.lib.aspell_error_number(result):
                self.lib.delete_aspell_can_have_error(result)
                self.spellers[lang] = None
            else:
                self.spellers[lang] = self.lib.to_aspell_speller(result)
                for word in self.added.get(lang, ()):
                    self.add_to_session(lang, word)
        return self.spellers[lang]

    def add_to_session(self, lang, word):
        encoded = word.encode('utf-8', 'replace')
        self.lib.aspell_speller_add_to_session(self.spellers[lang], encoded, len(encoded))

    def add_word(self, lang, word):
        """Remember a word added with "/spell addword".

        The spell plugin writes the personal dictionary only when it frees its own
        speller (often on /quit), so the file can not be used to get the new word.
        """
        words = self.added.setdefault(lang, [])
        if word in words:
            return
        words.append(word)
        if self.spellers.get(lang):
            self.add_to_session(lang, word)
        self.cache = {}

    def reset(self):
        """Free spellers."""
        for speller in self.spellers.values():
            if speller:
                self.lib.delete_aspell_speller(speller)
        self.spellers = {}
        self.cache = {}

    def find(self, word, dicts):
        """Return the first dictionary that contains the word, or an empty string."""
        # aspell accepts every single char it does not know, so check real words only
        if len(word) < 2 or not all(char.isalpha() or char in WORD_JOINERS for char in word) or not dicts or not self.load():
            return ''
        key = (word, dicts)
        if key not in self.cache:
            if len(self.cache) >= 1000:
                self.cache = {}
            self.cache[key] = self._find(word, dicts)
        return self.cache[key]

    def _find(self, word, dicts):
        encoded = word.encode('utf-8', 'replace')
        for lang in dicts.split(','):
            lang = lang.strip()
            speller = self.get_speller(lang) if lang else None
            if speller and self.lib.aspell_speller_check(speller, encoded, len(encoded)) == 1:
                return lang
        return ''


SPELLER = Speller()


def is_on(option):
    return OPTIONS[option].strip().lower() in ('on', 'true', '1', 'yes')


def compile_patterns():
    global COMPILED_PATTERNS
    COMPILED_PATTERNS = []

    for word in OPTIONS['list_of_words'].split(','):
        word = word.strip()
        if not word:
            continue
        try:
            # padding is only useful between the letters: around the word it is
            # normal punctuation ("moved.", "#irc-help")
            regex = PADDING.join(char_regex(char) for char in word)
            if is_on('whole_words'):
                # "_" is not part of a word: "_moved_"
                regex = rf'(?<![^\W_])(?:{regex})(?![^\W_])'
            COMPILED_PATTERNS.append((word.lower(), re.compile(regex, re.IGNORECASE)))
        except re.error as err:
            weechat.prnt('', f"{weechat.prefix('error')}{SCRIPT_NAME}: invalid regex for word '{word}' ({err})")


def install_hook_line():
    global HOOK_LINE
    if HOOK_LINE:
        weechat.unhook(HOOK_LINE)
    HOOK_LINE = weechat.hook_line('', '', OPTIONS['message_tags'], 'line_cb', '')


def init_options():
    for option, (default, description) in DEFAULTS.items():
        if weechat.config_is_set_plugin(option):
            OPTIONS[option] = weechat.config_get_plugin(option)
        else:
            weechat.config_set_plugin(option, default)
            OPTIONS[option] = default
        weechat.config_set_desc_plugin(option, f'{description} (default: "{default}")')

    compile_patterns()


def toggle_refresh(pointer, name, value):
    option = name[len(f'plugins.var.python.{SCRIPT_NAME}.'):]
    if option not in DEFAULTS:
        return weechat.WEECHAT_RC_OK

    # option removed with /unset: use default value
    OPTIONS[option] = value if weechat.config_is_set_plugin(option) else DEFAULTS[option][0]

    if option in ('list_of_words', 'whole_words'):
        compile_patterns()
    elif option == 'message_tags':
        install_hook_line()

    return weechat.WEECHAT_RC_OK


def spell_addword_cb(data, buffer, command):
    # same syntax as spell plugin: /spell addword [<dict>] <word>
    args = command.split()[2:]
    if len(args) == 1:
        # without dictionary, spell plugin needs exactly one dictionary in buffer
        dicts = weechat.info_get('spell_dict', weechat.buffer_get_string(buffer, 'full_name')) or ''
        if not dicts or ',' in dicts:
            return weechat.WEECHAT_RC_OK
        args.insert(0, dicts)
    if len(args) == 2:
        SPELLER.add_word(args[0], args[1])
    return weechat.WEECHAT_RC_OK


def shutdown_cb():
    SPELLER.reset()
    return weechat.WEECHAT_RC_OK


def surrounding_word(text, start, end, joiners=''):
    """Extend match to the whole word; joiners are used only between two letters."""
    def in_word(pos):
        if not 0 <= pos < len(text):
            return False
        if text[pos].isalnum():
            return True
        return text[pos] in joiners and 0 < pos < len(text) - 1 \
            and text[pos - 1].isalnum() and text[pos + 1].isalnum()

    while in_word(start - 1):
        start -= 1
    while in_word(end):
        end += 1
    return text[start:end]


def check_word(text, start, end, dicts):
    """Return (word, dictionary that knows the word or '').

    The longest form is checked first, then its parts: most dictionaries know "don't",
    but not words with hyphen ("e-mail"), where aspell expects the single parts.
    """
    for joiners in (WORD_JOINERS, APOSTROPHES, ''):
        word = surrounding_word(text, start, end, joiners)
        known = SPELLER.find(word, dicts)
        if known:
            break
    return word, known


def find_confusables(message, dicts):
    """Yield (word of list, matched text, dictionary that knows the word or '')."""
    clean = INVISIBLE_RE.sub('', message)
    # position of each remaining char in message, to find invisible chars inside a match
    positions = None
    if len(clean) != len(message):
        positions = [i for i, char in enumerate(message) if not INVISIBLE_RE.match(char)]

    for word, regex in COMPILED_PATTERNS:
        for match in regex.finditer(clean):
            start, end = match.span()
            if positions:
                raw = message[positions[start]:positions[end - 1] + 1]
                if len(raw) != end - start:
                    yield word, raw, ''
                    continue
            if match.group().lower() != word:
                yield (word, *check_word(clean, start, end, dicts))


def get_dicts(buffer):
    if not is_on('spell_check'):
        return ''
    # empty if spell plugin is not loaded or if there is no dictionary for the buffer
    return weechat.info_get('spell_dict', weechat.buffer_get_string(buffer, 'full_name')) or ''


def line_cb(data, line):
    target_tag = OPTIONS['tags'].strip()
    if not COMPILED_PATTERNS or not target_tag:
        return {}

    tags = [tag for tag in line['tags'].split(',') if tag]
    if 'self_msg' in tags:
        return {}

    message = weechat.string_remove_color(line['message'], '')
    new_tags = []
    for word, _, known in find_confusables(message, get_dicts(line['buffer'])):
        if not known:
            new_tags += [target_tag, f"confusable_word_{word.replace(' ', '_')}"]

    new_tags = [tag for tag in dict.fromkeys(new_tags) if tag not in tags]
    if not new_tags:
        return {}
    return {'tags': ','.join(tags + new_tags)}


def command_cb(data, buffer, args):
    action, _, text = args.partition(' ')
    if action != 'test' or not text.strip():
        weechat.command('', f'/help {SCRIPT_NAME}')
        return weechat.WEECHAT_RC_OK

    dicts = get_dicts(buffer)
    target_tag = OPTIONS['tags'].strip()
    clean_text = weechat.string_remove_color(text, '')
    weechat.prnt(buffer, f"{SCRIPT_NAME}: dictionaries: {dicts or '-'}")
    found = False
    new_tags = []
    for word, matched, known in find_confusables(clean_text, dicts):
        found = True
        if not known and target_tag:
            new_tags += [target_tag, f"confusable_word_{word.replace(' ', '_')}"]
        result = f'not tagged, known by dictionary "{known}"' if known else 'tagged'
        weechat.prnt(buffer, f'  "{matched}" looks like "{word}": {result}')
        for char in dict.fromkeys(matched):
            if not char.isascii():
                weechat.prnt(buffer, f"    U+{ord(char):04X} {unicodedata.name(char, '?')}")
    if not found:
        weechat.prnt(buffer, '  no confusables found')
    else:
        unique_tags = list(dict.fromkeys(new_tags))
        weechat.prnt(buffer, f"  tags added: {', '.join(unique_tags) if unique_tags else 'none'}")
    return weechat.WEECHAT_RC_OK


if __name__ == "__main__" and import_ok:
    if weechat.register(SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION, SCRIPT_LICENSE, SCRIPT_DESC, 'shutdown_cb', ''):
        version = weechat.info_get('version_number', '') or 0

        if int(version) >= 0x03020000:
            weechat.hook_command(
                SCRIPT_NAME,
                SCRIPT_DESC,
                'test <text>',
                f'test: show which words in text are detected, and why\n'
                f'\n'
                f'Configure script options with /set or /fset {SCRIPT_NAME}:\n'
                f'  tags          : tag added to matched messages\n'
                f'  message_tags  : tags to filter incoming messages (empty = all messages)\n'
                f'  list_of_words : comma-separated words to check\n'
                f'  whole_words   : match whole words only (on/off)\n'
                f'  spell_check   : do not tag words known by the spell plugin (on/off)\n'
                f'\n'
                f'Create a filter to hide messages tagged by this script:\n'
                f'  all buffers and all words:\n'
                f'    /filter add confusable * confusable_filter *\n'
                f'  only on a specific server or channel:\n'
                f'    /filter add confusable_libera irc.libera.* confusable_filter *\n'
                f'    /filter add confusable_chan irc.libera.#weechat confusable_filter *\n'
                f'  only for specific words from the list (logical OR with comma):\n'
                f'    /filter add confusable_words * confusable_word_irc,confusable_word_crypto *\n'
                f'  only in public channels, messages and notices (ignore private queries):\n'
                f'    /filter add confusable_pub * confusable_filter+notify_message *\n'
                f'See /help filter for details.\n'
                f'\n'
                f'Set dictionaries and add exceptions:\n'
                f'  /set spell.check.default_dict "en,de"\n'
                f'  /spell addword en lrc\n'
                f'\n'
                f'Examples:\n'
                f'  /{SCRIPT_NAME} test THΙS ⅭᎻΑΝNΕᏞ HᎪЅ ΜOVED TⲞ ⅠᎡϹ.ᏞⅠⲂERА.ⅭⲎᎪТ\n',
                'test', 'command_cb', '')

            init_options()
            install_hook_line()
            weechat.hook_config(f'plugins.var.python.{SCRIPT_NAME}.*', 'toggle_refresh', '')
            weechat.hook_command_run('/spell addword *', 'spell_addword_cb', '')
        else:
            weechat.prnt('', f"{weechat.prefix('error')}{SCRIPT_NAME}: needs version 3.2 or higher")
            weechat.command('', f'/wait 1ms /python unload {SCRIPT_NAME}')
