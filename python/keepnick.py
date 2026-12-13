# -*- coding: utf-8 -*-
#
# SPDX-FileCopyrightText: 2006 EgS <i@egs.name>
# SPDX-FileCopyrightText: 2012-2026 nils_2 <weechatter@arcor.de>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# script to keep your nick and recover it in case it's occupied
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
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# 2026-12-13: nils_2 (libera.#weechat)
#       1.8 : fix "Erroneous Nickname" with nicks "2", "3", ... (WeeChat >= 4.0 uses ${username} in
#             option irc.server.xxx.nicks): use the nicks evaluated by WeeChat (hdata "nicks_array")
#             (https://github.com/weechat/scripts/issues/575)
#           : fix empty option "serverlist" matched all servers, now it matches none (use ".*" for all)
#           : fix delay "0" started a timer with 0 ms interval instead of disabling the timer
#           : fix QUIT/NICK of the nick thief not detected with IRCv3 message tags, nicks compared
#             case-insensitive
#           : the server password (irc.server.xxx.password) is no longer sent to NickServ, use option
#             "plugins.var.python.keepnick.<server>.password"; no IDENTIFY when SASL is configured
#           : QUIT/NICK of the nick thief is watched also with delay "0"
#           : /ison only asks for nicks preferred to the current one, nothing is sent if the
#             current nick is already the first one
#           : text is displayed in the server buffer, option "command" works without "%s"
#           : add SPDX copyright and license tags
#
# 2023-06-14: Sébastien Helleu <flashcode@flashtux.org>
#       1.7 : remove use of infolist variable "ssl_connected"
#
# 2017-10-19: nils_2 (freenode.#weechat)
#       1.6 : fix parsing error, now using weechat.info_get_hashtable() (reported by Mikaela)
#
# 2017-10-14: Kaijo & nils_2 (freenode.#weechat)
#       1.5 : fix empty string breaks output
#           : add evaluation for option "text" and use variable "$server" instead of "%s"
#
# 2017-09-06: nils_2 (freenode.#weechat)
#      1.4.2: fix missing weechat.config_string()
#
# 2017-08-17: nils_2 (freenode.#weechat)
#      1.4.1: fix eval_expression for nicks
#           : add evaluation for options
#
# 2017-08-17: nils_2 (freenode.#weechat)
#       1.4 : eval_expression for nicks
#           : use irc.server.<servername>.password
#           : add short /help
#
# 2016-05-12: picasso (freenode.#weechat)
#       1.3 : monitor quits and nick changes
#
# 2014-10-30: nils_2 (freenode.#weechat)
#       1.2 : support of regular expression for server option (idea by michele)
#
# 2013-09-17: nils_2 (freenode.#weechat)
#       1.1 : format of weechat_string_eval_expression() changed
#
# 2013-07-29: nils_2 (freenode.#weechat)
#       1.0 : support of /secure for passwords
#
# 2013-01-29: nils_2 (freenode.#weechat)
#       0.9 : script optimized
#
# 2013-01-27: nils_2 (freenode.#weechat)
#       0.8 : make script compatible with Python 3.x
#
# 2012-10-05: nils_2, (freenode.#weechat)
#       0.7 : add options "plugins.var.python.keepnick.nickserv", "plugins.var.python.keepnick.<server>.password"
#           : changed default "delay" value from 60 to 600 seconds.
#
# 2012-10-04: nils_2, (freenode.#weechat)
#       0.6 : fix bug with case-sensitive nicks (reported by Faethor)
#
# 2012-02-08: nils_2, (freenode.#weechat)
#       0.5 : sync with 0.3.x API (requested by CAHbI4)
#
# requires: WeeChat version 1.3
#
# Development is currently hosted at
# https://github.com/weechatter/weechat-scripts
#
#######################################################################
#                                                                     #
# This script enables the user to keep their nicks and recover it in  #
# case it get's stolen. It uses the servers prefered nicks, so there  #
# is no need for any kind of setup.                                   #
#                                                                     #
# Name:    Keepnick                                                   #
# Licence: GPL v2                                                     #
# Author:  Marcus Eggenberger <i@egs.name>                            #
#
#  Changelog:                                                         #
#   0.4: now starts on load and features user defined check intervals #
#   0.3: Fixed major bug with continuous nickchanges                  #
#   0.2: Fixed Bug: now only checks connected servers                 #
#   0.1: first version released                                       #
#                                                                     #
#######################################################################

try:
    from string import Template
    import weechat
    import re

except Exception:
    print("This script must be run under WeeChat.")
    print("Get WeeChat now at: https://weechat.org")
    quit()

# -------------------------------[ Constants ]-------------------------------------
SCRIPT_NAME     = "keepnick"
SCRIPT_AUTHOR   = "nils_2 <weechatter@arcor.de>"
SCRIPT_VERSION  = "1.8"
SCRIPT_LICENCE  = "GPL3"
SCRIPT_DESC     = "keep your nick and recover it in case it's occupied"

ISON            = '/ison %s'

OPTIONS         =       { 'delay'       : ('600','delay (in seconds) to look at occupied nick with /ison (0 means OFF; quits and nick changes of the nick thief are still watched). It is not recommended to flood the server with /ison requests'),
                          'timeout'     : ('60','timeout (in seconds) to wait for an answer from server.'),
                          'serverlist'  : ('','comma separated list of servers to look at (empty = no server). Try to register a nickname on server (see: /msg NickServ help). Regular expressions are allowed (eg. ".*" = matches ALL server, "libera|oftc" = matches libera and oftc) (this option is evaluated).'),
                          'text'        : ('Nickstealer left Network: $server!','text to display in the server buffer, when you get your nick back. (\"$server and $nick\" can be used) (this option is evaluated).'),
                          'nickserv'    : ('/msg -server $server NICKSERV IDENTIFY $passwd','This command will be used to IDENTIFY you on server after getting the nick back (following placeholder can be used: \"$server\" for servername; \"$passwd\" for password). The password is read from option \"plugins.var.python.%s.<servername>.password\" (evaluated, e.g. \"${sec.data.libera_pass}\"). No IDENTIFY is sent if no password is set or if SASL is configured for the server (recommended) (this option is evaluated).' % SCRIPT_NAME),
                          'command'     : ('/nick %s','This command will be used to rename your nick (\"%s\" will be replaced with your nickname; if \"%s\" is missing, the nick is appended)'),
                          'debug'       : ('off', 'When enabled, will output verbose debugging information during script operation'),
                        }
HOOK            =       { 'timer': '', 'redirect': '', 'quit': '', 'nick': '' }


# ================================[ redirection ]===============================
# calling /ison all x seconds using hook:timer()
def ison(servername, nicklist):
    nicklist = [nick for nick in nicklist if nick]
    if not nicklist:
        return
    command = ISON % ' '.join(nicklist)
    debug_print("Checking nicks on server %s with command: %s" % (servername, command) )
    weechat.hook_hsignal_send('irc_redirect_command',
                                  { 'server': servername, 'pattern': 'ison', 'signal': SCRIPT_NAME, 'count': '1', 'string': '', 'timeout': str(option_int('timeout', 60) or 60), 'cmd_filter': '' })
    weechat.hook_signal_send('irc_input_send', weechat.WEECHAT_HOOK_SIGNAL_STRING, '%s;;;;%s' % (servername,command))

def redirect_isonhandler(data, signal, hashtable):
    debug_print("ISON response: %s" % hashtable.get('output', ''))
    if not hashtable.get('output'):
        return weechat.WEECHAT_RC_OK

    servername = hashtable['server']
    parsed = weechat.info_get_hashtable( "irc_message_parse",dict(message=hashtable['output']) )
    # nicks online on server (separated with space) are in 'text'
    ison_nicks = [ nick.lower() for nick in parsed.get('text', '').split() ]

    mynick = my_nick_on_server(servername)
    for nick in wanted_nicks(servername):
        if nick.lower() == mynick.lower():
            debug_print("I already have nick %s; not changing" % mynick)
            return weechat.WEECHAT_RC_OK
        if nick.lower() not in ison_nicks:
            grabnick_and_auth(servername, nick)
            return weechat.WEECHAT_RC_OK
    return weechat.WEECHAT_RC_OK

# ================================[ functions ]===============================
def option_int(option, default):
    try:
        return max(0, int(OPTIONS[option]))
    except (KeyError, TypeError, ValueError):
        return default

# nicks of server as evaluated by WeeChat (option irc.server.xxx.nicks)
def server_nicks(servername):
    hdata = weechat.hdata_get('irc_server')
    ptr_server = weechat.hdata_get_list(hdata, 'irc_servers')
    while ptr_server:
        if weechat.hdata_string(hdata, ptr_server, 'name') == servername:
            count = weechat.hdata_integer(hdata, ptr_server, 'nicks_count')
            nicks = [ weechat.hdata_string(hdata, ptr_server, '%d|nicks_array' % i) for i in range(count) ]
            return [ nick for nick in nicks if nick ]
        ptr_server = weechat.hdata_pointer(hdata, ptr_server, 'next_server')
    return []

# nicks to look at: the configured nicks preferred to the current one
# (empty list if we already have the first nick)
def wanted_nicks(servername):
    mynick = my_nick_on_server(servername).lower()
    wanted = []
    for nick in server_nicks(servername):
        if nick.lower() == mynick:
            break
        wanted.append(nick)
    return wanted

def server_enabled(servername):
    for entry in string_eval_expression( OPTIONS['serverlist'] ).split(','):
        entry = entry.strip()
        if not entry:
            continue
        if entry == servername:
            return True
        try:
            if re.search(r"\b(?:%s)\b" % entry, servername):
                return True
        except re.error:
            pass
    return False

def check_nicks(data, remaining_calls):
    infolist = weechat.infolist_get('irc_server','','')

    while weechat.infolist_next(infolist):
        servername = weechat.infolist_string(infolist, 'name')
        nick = weechat.infolist_string(infolist, 'nick')
        is_connected = weechat.infolist_integer(infolist,'is_connected')

        if nick and is_connected and server_enabled(servername):
            nicks = wanted_nicks(servername)
            if nicks:
                ison(servername, nicks)
            else:
                debug_print("I already have my first nick on %s; nothing to check" % servername)
    weechat.infolist_free(infolist)
    return weechat.WEECHAT_RC_OK

# nick in a QUIT/NICK message (also with IRCv3 message tags)
def message_nick(message):
    parsed = weechat.info_get_hashtable('irc_message_parse', dict(message=message))
    return parsed.get('nick', '')

def check_quit(data, signal, signal_data):
    servername = signal.split(',')[0]
    if not server_enabled(servername):
        return weechat.WEECHAT_RC_OK
    nick = message_nick(signal_data)
    nicks = wanted_nicks(servername)
    if nick and nick.lower() in [ n.lower() for n in nicks ]:
        debug_print("Saw %s quit on %s; checking nick" % (nick, servername))
        ison(servername, nicks)
    return weechat.WEECHAT_RC_OK

def check_nick_change(data, signal, signal_data):
    servername = signal.split(',')[0]
    if not server_enabled(servername):
        return weechat.WEECHAT_RC_OK
    nick = message_nick(signal_data)
    if nick and nick.lower() == my_nick_on_server(servername).lower():
        debug_print("Saw my own nick change on server (%s); ignoring" % nick)
        return weechat.WEECHAT_RC_OK
    nicks = wanted_nicks(servername)
    if nick and nick.lower() in [ n.lower() for n in nicks ]:
        debug_print("Saw %s change nick on %s; checking nick" % (nick, servername))
        ison(servername, nicks)
    return weechat.WEECHAT_RC_OK

def my_nick_on_server(servername):
    return weechat.info_get("irc_nick", servername) or ''

def sasl_configured(servername):
    option = weechat.config_get("irc.server.%s.sasl_mechanism" % servername)
    mechanism = weechat.config_string(option) if option else ''
    if not mechanism:
        mechanism = weechat.config_string(weechat.config_get("irc.server_default.sasl_mechanism"))
    username = weechat.config_get("irc.server.%s.sasl_username" % servername)
    username = string_eval_expression(weechat.config_string(username)) if username else ''
    if not username:
        username = string_eval_expression(weechat.config_string(weechat.config_get("irc.server_default.sasl_username")))
    # "external" needs no username (client certificate)
    return bool(username) or (mechanism or '').lower() == 'external'

def grabnick_and_auth(servername, nick):
    grabnick(servername, nick)  # get your nick back

    if not OPTIONS['nickserv'] or sasl_configured(servername):
        return
    password = string_eval_expression( weechat.config_get_plugin('%s.password' % servername) )
    if password:
        # command stored in "keepnick.nickserv" option
        t = Template(string_eval_expression( OPTIONS['nickserv']) )
        run_msg = t.safe_substitute(server=servername, passwd=password)
        weechat.command(server_buffer(servername), run_msg)

def string_eval_expression(string):
    return weechat.string_eval_expression(string or '',{},{},{})

def server_buffer(servername):
    return weechat.buffer_search('irc','server.%s' % servername) or ''

def grabnick(servername, nick):
    if nick and servername:
        buffer = server_buffer(servername)
        if OPTIONS['text']:
            t = Template( string_eval_expression(OPTIONS['text']) )
            text = t.safe_substitute(server=servername, nick=nick)
            weechat.prnt(buffer, text)
        command = OPTIONS['command'] or '/nick %s'
        if '%s' in command:
            command = command.replace('%s', nick)
        else:
            command = '%s %s' % (command, nick)
        weechat.command(buffer, command)

# ================================[ weechat hook ]===============================
def install_hooks():
    global HOOK

    # Should never happen
    if any([HOOK[k] != '' for k in HOOK]):
        return

    # quits and nick changes of the nick thief are always watched
    HOOK['redirect'] = weechat.hook_hsignal('irc_redirection_%s_ison' % SCRIPT_NAME, 'redirect_isonhandler', '' )
    HOOK['quit'] = weechat.hook_signal('*,irc_raw_in_quit', 'check_quit', '')
    HOOK['nick'] = weechat.hook_signal('*,irc_raw_in_nick', 'check_nick_change', '')

    delay = option_int('delay', 600)
    if delay > 0:
        debug_print("Installing timer with delay %s seconds" % delay)
        HOOK['timer'] = weechat.hook_timer(delay * 1000, 0, 0, 'check_nicks', '')
    else:
        debug_print("Timer disabled (delay is 0)")

    for k in HOOK:
        if not HOOK[k] and (k != 'timer' or delay > 0):
            weechat.prnt('', "%s%s: can't install hook '%s'" %
                         (weechat.prefix('error'), SCRIPT_NAME, k))

def remove_hooks():
    global HOOK

    for k in HOOK:
        if HOOK[k] != '':
            weechat.unhook(HOOK[k])
            HOOK[k] = ''

def debug_print(msg):
    if OPTIONS['debug'].lower() != 'off':
        weechat.prnt('', "%s DEBUG: %s" % (SCRIPT_NAME, msg))

# ================================[ weechat options and description ]===============================
def init_options():
    global OPTIONS
    for option,value in list(OPTIONS.items()):
        weechat.config_set_desc_plugin(option, '%s (default: "%s")' % (value[1], value[0]))
        if not weechat.config_is_set_plugin(option):
            weechat.config_set_plugin(option, value[0])
            OPTIONS[option] = value[0]
        else:
            OPTIONS[option] = weechat.config_get_plugin(option)

def toggle_refresh(pointer, name, value):
    global OPTIONS
    option = name[len('plugins.var.python.' + SCRIPT_NAME + '.'):]              # get optionname
    if option not in OPTIONS:                                                   # e.g. <server>.password
        return weechat.WEECHAT_RC_OK
    OPTIONS[option] = value                                                     # save new value

    if option == 'delay':
        remove_hooks()
        install_hooks()
    return weechat.WEECHAT_RC_OK

def print_usage(data, buffer, args):
    weechat.prnt(buffer, "%s\t%s: script already running..." % ( string_eval_expression(weechat.config_string(weechat.config_get("weechat.look.prefix_error"))), SCRIPT_NAME) )
    return weechat.WEECHAT_RC_OK

# ================================[ main ]===============================
if __name__ == '__main__':
    if weechat.register(SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION, SCRIPT_LICENCE, SCRIPT_DESC, '',''):
        weechat.hook_command(SCRIPT_NAME,SCRIPT_DESC,
                        '',
                        'You have to edit options with: /set *keepnick*\n'
                        'I suggest using /fset plugins.var.python.keepnick\n'
                        '\n'
                        'The script only looks at the servers in option "serverlist" (use ".*" for all servers).',
                        '',
                        'print_usage',
                        '')

        version = weechat.info_get("version_number", "") or 0
        if int(version) >= 0x01030000:
            init_options()
            install_hooks()
            weechat.hook_config( 'plugins.var.python.' + SCRIPT_NAME + '.*', 'toggle_refresh', '' )
            if not string_eval_expression(OPTIONS['serverlist']).strip():
                weechat.prnt('', '%s: option "serverlist" is empty, no server is watched. '
                             'Set it with: /set plugins.var.python.%s.serverlist ".*" (all servers)'
                             % (SCRIPT_NAME, SCRIPT_NAME))
        else:
            weechat.prnt('','%s%s %s' % (weechat.prefix('error'),SCRIPT_NAME,': needs version 1.3 or higher'))
            weechat.command('','/wait 1ms /python unload %s' % SCRIPT_NAME)
