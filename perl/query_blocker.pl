# SPDX-FileCopyrightText: 2009-2014 rettub <rettub@gmx.net>
# SPDX-FileCopyrightText: 2011-2026 nils_2 <weechatter@arcor.de>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# -----------------------------------------------------------------------------
#
# query_blocker.pl - Simple blocker for private messages (i.e. spam).
#
# -----------------------------------------------------------------------------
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
# -----------------------------------------------------------------------------
#
# Simple IRC query blocker.
# - requires WeeChat 2.9 or newer
# - suggests perl script newsbar
#
# Got inspiration from (xchat script):
# GodOfGTA's Query-Blocker (eng) 1.2.3
#   http://home.arcor.de/godofgta/xchat/queryblocker-eng.pl
#
#
# Newest version available at:
#   git://github.com/rettub/weechat-plugins.git
#
## Development is currently hosted at
# https://github.com/weechatter/weechat-scripts
#
# -----------------------------------------------------------------------------
# History:
# 2026-12-13: nils_2@libera.#weechat
#     version 1.9:
#     FIX: '/msg nick text' (without -server) adds nick to whitelist again
#     FIX: options of /msg and /query (-server <name>, -noswitch) are no longer taken as nick,
#          server names with '-' or '.' work, channels and bouncer modules (*status) are not whitelisted
#     FIX: server names with a dot (irc.libera.chat.nick): entries are split at the last dot
#     FIX: 'del nick' without server uses the server of the current buffer (like 'add')
#     FIX: auto message is sent only once per nick, plus a global limit (new option auto_message_rate)
#     FIX: counter of blocked messages was reset with show_first_message_only = off
#     FIX: empty lines and CRLF in whitelist files no longer unload the script; a wrong entry is skipped
#     FIX: 'reload' forgets nicks removed from the file
#     FIX: invalid value for block_queries created a wrong option
#     FIX: relative file names (ignore_auto_message) are relative to the WeeChat config directory
#     FIX: messages from bouncer modules (*status) pass, CTCP requests (VERSION, PING, ...) are handled
#          by WeeChat as usual, DCC offers from blocked nicks are dropped without auto message
#     FIX: ignore_auto_message only suppresses the auto message, as described (queries were dropped silently)
#     FIX: case-insensitive option values, wrong parenthesis in buffer_closing_cb,
#          msgbuffer set to a buffer name showed the wrong server, minimum WeeChat version 2.9
#     ADD: variables ${nick} and ${server} in auto_message and auto_message_prefix,
#          e.g. a different message per network with ${if:...}
#     IMP: use modifier irc_in2_privmsg (valid UTF-8), SPDX copyright and license tags
#
# 2025-05-26: nils_2@libera.#weechat
#     version 1.8:
#     ADD: new argument '-all' for del (idea PeGaSuS)
#     IMP: hook_completion_list_add() to completion_list_add()
#
# 2025-03-02: nils_2@libera.#weechat
#     version 1.7:
#     ADD: use of print_date_tags to set an tag for query_blocker messages, new option msg_tag (idea PeGaSuS)
#
# 2023-06-29: nils_2@libera.#weechat
#     version 1.6:
#     FIX: nick was not correctly parsed when message has tags.
#
# 2022-02-21: CrazyCat <crazycat@c-p-f.org>
#     version 1.5:
#     FIX: regression from https://github.com/weechat/scripts/issues/493
#
# 2022-02-18: nils_2@libera.#weechat:
#     version 1.4:
#     FIX: https://github.com/weechat/scripts/issues/493
#
# 2021-05-05: Sébastien Helleu <flashcode@flashtux.org>:
#     version 1.3:
#     FIX: add compatibility with XDG directories (WeeChat >= 3.2)
#
# 2018-07-30, usefulz & nils_2:
#     version 1.2:
#     FIX: undefine subroutine
#     ADD: eval_expression() for options
#     FIX: Warnung: Use of uninitialized value using highmon as a bar
#     FIX: Warnung: Use of uninitialized value using newsbar
#
# 2017-04-14, nils_2:
#     version 1.1:
#       ADD: function to ignore server (https://github.com/weechat/scripts/issues/79)
#
# 2016-12-11, mumixam:
#     version 1.0:
#     FIX: message starting with color not caught
#
# 2014-05-22, nils_2:
#     version 0.9:
#     IMPROVED: use NOTICE instead of PRIVMSG for auto-response (suggested by Mkaysi)
#
# 2013-05-01, nils_2:
#     version 0.8:
#     ADD: option ignore_auto_message (suggested by bpeak)
#
# 2013-02-24, nils_2:
#     version 0.7:
#     FIX: case insensitive comparison for "nickserv" and "chanserv"
#     ADD: option 'show_first_message_only' (suggested by gry)
#
# 2012-08-16, nils_2:
#     version 0.6.1:
#     IMPROVED: help text to allow a temporary query
#
# 2012-06-12, nils_2:
#     version 0.6:
#     FIX: allow own queries without 'mynick' in query whitelist
#     ADD: option 'temporary_mode'.
#     ADD: whitelist is now using format: server.nickname (please update your qb-whitelist!)
#     ADD: tab completion for all commands
#
# 2012-05-03, nils_2:
#     version 0.5:
#     FIX: invalid pointer for function infolist_get()
#     FIX: problem with case-sensitive nicks
#     FIX: work-around for [bug #27936] removed. (weechat ≥ 0.3.2)
#     ADD: option msgbuffer (idea by pmo)
#     ADD: option open_on_startup (idea by pmo)
#     ADD: option show_nick_only and show_deny_message
#     ADD: nick completion for add/del
#
# 2011-09-17, nils_2:
#     version 0.4:
#     FIX:         infolist() not freed
#
# 2010-12-20, nils_2:
#     version 0.3:
#     FIX:         find_color_nick(), now using API function weechat::info_get("irc_nick_color")
#
# 2010-01-10, rettub:
#     version 0.2:
#     new options: quiet, show_hint
#                  auto_message, auto_message_prefix
#
# 2009-11-03, rettub:
#     version 0.1: initial release
#
# -----------------------------------------------------------------------------

use warnings;
use strict;

my $SCRIPT      = 'query_blocker';
my $AUTHOR      = 'rettub <rettub@gmx.net>';
my $VERSION     = '1.9';
my $LICENSE     = 'GPL3';
my $DESCRIPTION = 'Simple blocker for private message (i.e. spam)';
my $COMMAND     = "query_blocker";             # new command name
my $ARGS_HELP   = "<on> | <off> | <status> | <list [last]> | <add [nick_1 [... [nick_n]]]> | <del nick_1 [... [nick_n][-all]]> | <reload> | <blocked [clear]>";
my %help_desc = ( "block_queries"       => "to enable or disable $COMMAND (default: 'off')",
                  "quiet"               => "will send auto reply about blocking, but don't send any notice to you. (default: 'off')",
                  "show_deny_message"   => "show you the deny message, sent to user. (default: 'off')",
                  "show_hint"           => "show hint how to allow queries for nick. (default: 'on')",
                  "show_nick_only"      => "only show nick and server. (default: 'off')",
                  "show_first_message_only"=> "Show only first message sent by blocked queries (default: 'on')",
                  "whitelist"           => "path/file-name to store/read nicks not to be blocked (default: qb-whitelist.txt, relative names are in the WeeChat config directory)",
                  "auto_message"        => "messages to inform user that you don't like to get private messages without asking first. '%N' or \${nick} will be replaced with users nick, \${server} with the server name (note: content is evaluated, see /help eval; example for a message per network: \${if:\${server}==libera?text for libera:text for others}).",
                  "auto_message_prefix" => "Prefix for auto message, may not be empty! \${nick} and \${server} can be used as in auto_message (note: content is evaluated, see /help eval)",
                  "auto_message_rate"   => "maximum number of auto messages sent per minute (all nicks together), protects you from being disconnected for flooding when many bots query you. Each nick gets the auto message only once. 0 = no limit (default: '3')",
                  "msgbuffer"           => "buffer used to display $SCRIPT messages (current = current buffer, private = private buffer, weechat = weechat core buffer, server = server buffer, buffer = $SCRIPT buffer, highmon = highmon buffer, newsbar = newsbar-bar)",
                  "logger"              => "logger status for $SCRIPT buffer (default: 'off')",
                  "hotlist_show"        => "$SCRIPT buffer appear in hotlists (status bar/buflist) (default: 'off')",
                  "open_on_startup"     => "open $SCRIPT buffer on startup. option msgbuffer has to be set to 'buffer' (default: 'off')",
                  "temporary_mode"      => "if 'on' you have to manually add a nick to whitelist. otherwise a conversation will be temporary only and after closing query buffer the nick will be discard (default: 'off')",
                  "ignore_auto_message" => "path/file-name to read nicks (format: servername.nickname, one per line) that never get an auto message; their queries are still blocked (default: qb-ignore_auto_message.txt, relative names are in the WeeChat config directory)",
                  "msg_tag"             => "set a tag for query_blocker messages to filter or trigger messages (default: '')",
);

my $CMD_HELP    = <<EO_HELP;
If a not allowed (blocked) nick sends you a private message, you will see a notice about nick, server and the message, but no buffer will be created. Then the nick gets a 'blocked' state, which will prevent you from seeing his queries again till you restart WeeChat, reload the script or you put the nick into the whitelist (if newsbar.pl is running notices will be printed there). In addition the user will be informed about blocking by an auto responce message when he gains the blocked state. So he can ask you in the public channel to allow his private messages.
If you send a private message to a user, his nick will be added to the whitelist.

Arguments:
               on/off: toggle blocking of queries.
               status: show blocking status.
          list [last]: show whitelist, use last to show the nick blocked last.
add/del [nicks][-all]: add/delete nick(s) to/from whitelist. (if no nick is given, 'add' will use the last blocked one).
                       ('nicks' is a list of nicks separated by spaces, as server.nick or nick for the server of the current buffer)
                       ('-all' will delete whitelist and save empty list to disk).
               reload: reload whitelist and ignore_auto_message list (useful if you changed the file-location i.e. to use a common file).
      blocked [clear]: list blocked nicks. If arg 'clear' is given all blocked nicks will be removed.

Script Options:
 ignore_auto_message: $help_desc{ignore_auto_message}
           whitelist: $help_desc{whitelist}
       block_queries: $help_desc{block_queries}
        auto_message: $help_desc{auto_message}
 auto_message_prefix: $help_desc{auto_message_prefix}
   auto_message_rate: $help_desc{auto_message_rate}
               quiet: $help_desc{quiet}
   show_deny_message: $help_desc{show_deny_message}
           show_hint: $help_desc{show_hint}
      show_nick_only: $help_desc{show_nick_only}
           msgbuffer: $help_desc{msgbuffer}
              logger: $help_desc{logger}
        hotlist_show: $help_desc{hotlist_show}
     open_on_startup: $help_desc{open_on_startup}
      temporary_mode: $help_desc{temporary_mode}

By default all private messages (/query, /msg) from nicks not in the whitelist will be blocked.
 - to allow all private message, $SCRIPT can be disabled, type '/$COMMAND off'.
 - to allow private messages from certain nicks, put them into the whitelist, type '/$COMMAND add nick' (you can use nick-completion).
   if you start a query, the nick will be added as a temporary nick. the nick will be removed when you close query
 - to remove a nick from the whitelist, type '/$COMMAND del nick' (you can use nick-completion).
 - you can add a localvar for a specific server to disable $COMMAND for this server: /buffer set localvar_set_query_blocker 1
 - messages from bouncer modules (nicks starting with '*', e.g. *status) are never blocked.
 - CTCP requests (VERSION, PING, ...) are handled by WeeChat as usual, DCC offers from blocked nicks are dropped.

NOTE: If you load $SCRIPT the first time, blocking of private messages is disabled, you have to enable blocking, type '/$COMMAND on'.
EO_HELP

my $COMPLETITION  = "on %-".
                    "||off %-".
                    "||status %-".
                    "||list last %-".
                    "||add %(perl_query_blocker_add)| %(nick)|%*".
                    "||del %(perl_query_blocker_del)| %(nick)|%*".
                    "||reload %-".
                    "||blocked clear %-";
my $CALLBACK      = $COMMAND;
my $CALLBACK_DATA = undef;
my $weechat_version;

# script options
my %SETTINGS = (
    "block_queries" => "off",
    "quiet"         => "off",
    "show_deny_message" => "off",
    "show_hint"     => "on",
    "show_nick_only"=> "off",
    "show_first_message_only" => "on",
    "whitelist"     => "qb-whitelist.txt",
    "auto_message"  => "I'm using a query blocking script, please wait while i whitelist you!",
    "auto_message_prefix" => "Auto-Message: ",
    "auto_message_rate"   => "3",
    "msgbuffer"     => "server", # current, private, weechat, buffer, highmon
    "logger"        => "off",
    "hotlist_show"  => "off",
    "open_on_startup"  => "off",
    "temporary_mode" => "off",
    "ignore_auto_message" => "qb-ignore_auto_message.txt",
    "msg_tag"      => "",
);

my $Last_query_nick = undef;

sub DEBUG {weechat::print('', "***\t" . $_[0]);}

# {{{ helpers
# 
# irc_nick_find_color: find a color for a nick (according to nick letters)
sub irc_nick_find_color
{
    my $nick_name = $_[0];
    return weechat::info_get("irc_nick_color", $nick_name);
}
# }}}

my %Blocked = ();
my %Allowed = ();
my %ignore_auto_message = ();
my @auto_message_times = ();    # send times of the auto messages (for auto_message_rate)

# "server.nick" -> (server, nick). Nicks never contain a dot, server names may (irc.libera.chat),
# so the entry is split at the LAST dot. Without a dot, server is undef.
sub split_entry {
    my ($entry) = @_;
    return ($1, $2) if defined $entry && $entry =~ /^(.+)\.([^.]+)$/;
    return (undef, $entry);
}

# Value of an on/off option, case-insensitive.
sub opt_on { return lc(weechat::config_get_plugin($_[0])) eq 'on'; }

# Absolute path of a file option: "~" is the home directory, relative names are in the WeeChat config directory.
sub file_path {
    my ($file) = @_;
    return '' if !defined $file || $file eq '';
    $file =~ s/^~(?=\/|$)/$ENV{HOME}/;
    return $file if $file =~ m{^/};
    my $dir = weechat::info_get("weechat_config_dir", "");
    $dir = weechat::info_get("weechat_dir", "") if (!$dir);
    return $dir . "/" . $file;
}

# Read a file with one "servername.nickname" per line into %$href (value 1).
# Empty lines and Windows line endings are fine; wrong entries are reported and skipped.
sub read_entries {
    my ($file, $href) = @_;
    return 0 unless -e $file;
    my $fh;
    if (!open($fh, "<", $file)) {
        weechat::print("", weechat::prefix("error") . "$SCRIPT: cannot read $file: $!");
        return 0;
    }
    my $bad = 0;
    while (my $line = <$fh>) {
        $line =~ s/[\r\n]+$//;
        $line =~ s/^\s+|\s+$//g;
        next if $line eq '';
        my ($server, $nick) = split_entry($line);
        if (!defined $server) {
            weechat::print("", weechat::prefix("error") . "$SCRIPT: $file: wrong format for entry '$line' "
                             . "(format: servername.nickname), entry skipped.");
            $bad++;
            next;
        }
        $href->{$line} = 1;
    }
    close $fh;
    return $bad;
}

sub check_ignore_auto_message { return exists $ignore_auto_message{ $_[0] }; }

sub ignore_auto_message_read {
    %ignore_auto_message = ();
    return read_entries(file_path(weechat::config_get_plugin("ignore_auto_message")), \%ignore_auto_message);
}

sub nick_allowed { return exists $Allowed{ $_[0] }; }

# (Re)read the whitelist. Temporary entries (value 2) of open queries are kept.
sub whitelist_read {
    delete $Allowed{$_} foreach grep { $Allowed{$_} != 2 } keys %Allowed;
    return read_entries(file_path(weechat::config_get_plugin("whitelist")), \%Allowed);
}

sub whitelist_save {
    my $whitelist = file_path(weechat::config_get_plugin("whitelist"));
    my $fh;
    if (!open($fh, ">", $whitelist)) {
        weechat::print("", weechat::prefix("error") . "$SCRIPT: cannot write whitelist $whitelist: $!");
        return;
    }
    foreach ( sort { "\L$a" cmp "\L$b" } keys %Allowed ){
        print $fh "$_\n" if ($Allowed{$_} == 1);
    }
    close $fh;
}

# True if another auto message may be sent now (auto_message_rate per minute, 0 = no limit).
sub auto_message_allowed {
    my $max = weechat::config_get_plugin('auto_message_rate');
    $max = 3 if $max !~ /^\d+$/;
    my $now = time();
    @auto_message_times = grep { $_ > $now - 60 } @auto_message_times;
    return 0 if $max > 0 && @auto_message_times >= $max;
    push @auto_message_times, $now;
    return 1;
}

# newsbar api staff {{{
sub info2newsbar {
    my ( $color, $category, $server, $nick, $message ) = @_;
    weechat::command( '',
            "/newsbar  add --color $color $category\t"
          . irc_nick_find_color($nick)
          . $nick
          . weechat::color('reset') . '@'
          . irc_nick_find_color($server)
          . $server
          . weechat::color('reset')
          . weechat::color('bold')
          . " tries to start a query: "
          . weechat::color('reset')
          . $message );
    weechat::command( '',
            "/newsbar  add --color $color $category\t"
          . "To allow the query, type: "
          . "/$COMMAND add $server.$nick" ) unless (lc(weechat::config_get_plugin('show_hint')) eq 'off');
}

sub newsbar {
    my $info_list = weechat::infolist_get( "perl_script", "", "newsbar" );
    weechat::infolist_next($info_list);
    my $newsbar = weechat::infolist_string( $info_list, "name" ) eq 'newsbar';
    weechat::infolist_free($info_list);
    return $newsbar if (defined $newsbar);
}
#}}}

sub print_info {
    my ( $buffer, $server, $my_nick, $nick, $message ) = @_;
    my $prefix_network = weechat::config_string( weechat::config_get("weechat.look.prefix_network"));
    my $buf_pointer = "";
    my $bar_pointer = "";
    my $orig_message = $message;

    if     ( $buffer eq "current" ){
        $buf_pointer = weechat::current_buffer();
    }elsif ( $buffer eq "weechat" ){
        $buf_pointer = weechat::buffer_search("core","weechat");
    }elsif ( $buffer eq "server" ){
        $buf_pointer = weechat::buffer_search("irc","server".".".$server);
    }elsif ( $buffer eq "private" ){
        $buf_pointer = weechat::buffer_search("irc",$server.".".$my_nick);
    }elsif ( $buffer eq "buffer" ){
        $buf_pointer = weechat::buffer_search("perl",$SCRIPT);
        $buf_pointer = query_blocker_buffer_open() if ( $buf_pointer eq "" );
    }elsif ( $buffer eq "highmon" ){
        $buf_pointer = weechat::buffer_search("perl","highmon");
    }else{
        $buf_pointer = weechat::buffer_search("",$buffer);     # keep $server: it is the server of the query
    }

    # no buffer found, use weechat fallback buffer
    if ( $buf_pointer eq "" or not defined $buf_pointer ){
        if ( $server eq "" ){
            $buf_pointer = weechat::buffer_search_main();
        }else{
            $buf_pointer = fallback_buffer($server);
        }
    }
    return $buf_pointer if opt_on('quiet');

    if (!opt_on('show_nick_only')) {
        $message = ": $message";
    }else{
        $message = "";
    }
    unless ( exists $Blocked{$server.".".$nick} and !opt_on('show_first_message_only') ) {
    my $print_line = "$prefix_network\t"
                                    .irc_nick_find_color($nick).$nick
                                    .weechat::color('reset')
                                    ." tries to start a query on "
                                    .irc_nick_find_color($server).$server
                                    .weechat::color('reset')
                                    .$message;
    weechat::print_date_tags($buf_pointer,0,weechat::config_get_plugin('msg_tag'),$print_line);

#        weechat::print($buf_pointer,"$prefix_network\t"
#                                    .irc_nick_find_color($nick).$nick
#                                    .weechat::color('reset')
#                                    ." tries to start a query on "
#                                    .irc_nick_find_color($server).$server
#                                    .weechat::color('reset')
#                                    .$message );
        weechat::print($buf_pointer,"$prefix_network\t"
                                    ."to allow query: /$COMMAND add "
                                    .irc_nick_find_color($server).$server
                                    .weechat::color('reset')
                                    ."."
                                    .irc_nick_find_color($nick).$nick
                                    .weechat::color('reset')."\n"
                                    ."or to allow temporary query: /query -server "
                                    .irc_nick_find_color($server).$server
                                    .weechat::color('reset')
                                    ." "
                                    .irc_nick_find_color($nick).$nick
                                    .weechat::color('reset')) unless (lc(weechat::config_get_plugin('show_hint')) eq 'off');
    }else{
       my $print_line = irc_nick_find_color($server).$server."."
                                    .irc_nick_find_color($nick).$nick."\t"
                                    .weechat::color('reset')
                                    .$orig_message;
       weechat::print_date_tags($buf_pointer,0,weechat::config_get_plugin('msg_tag'),$print_line);
#       weechat::print($buf_pointer,irc_nick_find_color($server).$server."."
#                                    .irc_nick_find_color($nick).$nick."\t"
#                                    .weechat::color('reset')
#                                    .$orig_message );
    }
    return $buf_pointer;
}

# Evaluate an option value (see /help eval). $vars are extra variables, e.g. { nick => ..., server => ... },
# usable as ${nick} and ${server}.
sub eval_expression{
    my ($string, $vars) = @_;
    return weechat::string_eval_expression($string, {}, $vars // {}, {});
}

# get value from msgbuffer_fallback option
sub fallback_buffer{
    my ($server) = @_;
    my $fallback = weechat::config_string( weechat::config_get("irc.look.msgbuffer_fallback") );
    my $buf_pointer;
    $buf_pointer = weechat::current_buffer() if ( $fallback eq "current" );
    $buf_pointer = weechat::buffer_search("irc","server".".".$server) if ( $fallback eq "server" );
    return $buf_pointer;
}

sub modifier_irc_in_privmsg {
    my ( $data, $signal, $server, $arg ) = @_;
    my $my_nick = weechat::info_get( 'irc_nick', $server );

    # by default, blocking is enabled for all server. except the one with a localvar
    return $arg if (weechat::buffer_get_string(weechat::buffer_search("irc", "server.".$server), 'localvar_query_blocker'));

    # check for query message
    return $arg if ( $arg !~ m/:(.+?)!.+? PRIVMSG (.+?) :(.*)/i );
    my $hashtable = weechat::info_get_hashtable("irc_message_parse" => + { "message" => $arg });
    my $query_nick = $hashtable->{nick};
    my $my_nick_msg = $2;
    my $query_msg  = $3;
    return $arg if (!defined $query_nick or $query_nick eq '');

    return $arg if (lc($my_nick) ne lc($my_nick_msg));

    # always allow own queries
    return $arg if (lc($query_nick) eq lc($my_nick));

    # bouncer modules (ZNC *status, *controlpanel, ...) are never blocked
    return $arg if ($query_nick =~ /^\*/);

    # if nick is allowed to send queries, let WeeChat handle the query
    my $key = $server . "." . $query_nick;
    return $arg if nick_allowed($key);

    # CTCP requests other than ACTION do not open a query buffer: let WeeChat answer them as usual.
    # DCC offers from blocked nicks are dropped, without an auto message.
    if ( $query_msg =~ /^\x01(\S+)/ ) {
        my $ctcp = uc($1);
        $ctcp =~ s/\x01$//;
        return '' if ($ctcp eq 'DCC');
        return $arg if ($ctcp ne 'ACTION');
    }

    my $first = !exists $Blocked{$key};    # first blocked message of this nick in this session
    $Last_query_nick = $key;
    my $buf_pointer;
    my $msgbuffer = lc(weechat::config_get_plugin('msgbuffer'));

    # show the blocked message: always the first one, all of them with show_first_message_only = off
    if ( ($first or !opt_on('show_first_message_only')) and !opt_on('quiet') )
    {
        # print messages to.... newsbar, current, private, server, weechat, buffer, highmon
        if ( newsbar() eq "1" and $msgbuffer eq 'newsbar' ) {
            info2newsbar( 'lightred', '[QUERY-WARN]', $server, $query_nick, $query_msg );
        } elsif ( $msgbuffer =~ /^(?:current|server|private|weechat|buffer|highmon)$/ ) {
            $buf_pointer = print_info($msgbuffer, $server, $my_nick, $query_nick, $query_msg);
        } else {
            $buf_pointer = print_info(weechat::config_get_plugin('msgbuffer'), $server, $my_nick, $query_nick, $query_msg);
        }
    }

    # auto responce msg to query_nick (deny_message): only once per nick, never to nicks
    # in the ignore_auto_message list, and at most auto_message_rate per minute.
    if ( $first and !check_ignore_auto_message($key) and auto_message_allowed() )
    {
        my $msg = weechat::config_get_plugin('auto_message_prefix') . weechat::config_get_plugin('auto_message');
        $msg =~ s/%N/\${nick}/g;        # keep this for historical reasons
        $msg = eval_expression($msg, { nick => $query_nick, server => $server });

        # According to the RFC 1459, automatic messages must not be sent as response to NOTICEs and
        # currently it might be possible to get in loop of automatic away messages or something similar.
        weechat::command( '', "/mute -all /notice -server $server $query_nick $msg " );

        if ( opt_on('show_deny_message') and !opt_on('quiet') )        # show deny message!
        {
            if ( newsbar() eq "1" and $msgbuffer eq 'newsbar' ) {
                weechat::command( '',
                "/newsbar  add --color lightred [QUERY-WARN]\t"     # $color $category
                . irc_nick_find_color($query_nick)
                . $query_nick
                . weechat::color('reset') . '@'
                . irc_nick_find_color($server)
                . $server
                . weechat::color('reset')
                . ": "
                . weechat::color('bold')
                . "$msg");
            }
            else {
                $buf_pointer = print_info_buffer($server) if (!defined $buf_pointer or $buf_pointer eq '');
                weechat::print($buf_pointer,"$SCRIPT\t"."$query_nick"."@"."$server: $msg");
            }
        }
    }

    # counter for how many blocked messages
    $Blocked{$key}++;

    # return empty string - don't create a new buffer
    return '';
}

# buffer for script messages when print_info was not called (fallback chain like print_info)
sub print_info_buffer {
    my ($server) = @_;
    my $buf = fallback_buffer($server);
    $buf = weechat::buffer_search_main() if (!defined $buf or $buf eq '');
    return $buf;
}

# add nick to whitelist
sub _add {
    my $arg = shift;
    my $temporary_mode = shift;
    my $temporary_txt = "";

    if ( defined $arg ) {
        foreach ( split( / +/, $arg ) ) {
            next if $_ eq '';
            my ($server,$nick) = split_entry($_);
            if (not defined $server){
                $server = weechat::buffer_get_string(weechat::current_buffer(),"localvar_server");
                if ($server eq ""){
                    weechat::print( '', "Server missing for: '".
                                        irc_nick_find_color($nick).
                                        $nick . weechat::color('reset') . "'");
                    return;
                }
            }
            $Last_query_nick = undef if ( defined $Last_query_nick and $server.".".$nick eq $Last_query_nick );
            $Allowed{$server.".".$nick} = $temporary_mode;
            delete $Blocked{$server.".".$nick};
            $temporary_txt = " (temporary)" if ($temporary_mode == 2);
            weechat::print( '', "Allow" . $temporary_txt ." queries for: '".
                                weechat::color(weechat::config_color(weechat::config_get("weechat.color.chat_server"))).$server .
                                weechat::color('reset') . "." .
                                irc_nick_find_color($nick).
                                $nick . weechat::color('reset') . "'");
        }
        whitelist_save();
    } elsif ( defined $Last_query_nick and not exists $Allowed{$Last_query_nick} ) {
        $Allowed{$Last_query_nick} = $temporary_mode;
        $temporary_txt = " (temporary)" if ($temporary_mode == 2);
        my ($server,$nick) = split_entry($Last_query_nick);
        delete $Blocked{$Last_query_nick};
        weechat::print( '', "Allow" . $temporary_txt . " queries for: '".
                            weechat::color(weechat::config_color(weechat::config_get("weechat.color.chat_server"))).$server .
                            weechat::color('reset') . "." .
                            irc_nick_find_color($nick).
                            $nick . weechat::color('reset') . "'");
        $Last_query_nick = undef;
        whitelist_save();
        # FIXME: open query window
    } else {
        weechat::print( '', "There is no nick to be added to the whitelist");
    }
}

# handle hooks {{{
{
my %Hooks;

sub qb_hooked { %Hooks };

sub qb_hook {
    return 1 if qb_hooked();

    $Hooks{query}          = weechat::hook_command_run( '/query *', 'qb_query', "" );
    $Hooks{msg}            = weechat::hook_command_run( '/msg *',   'qb_msg',   "" );
    $Hooks{modifier_in}    = weechat::hook_modifier( "irc_in2_privmsg", "modifier_irc_in_privmsg", "" );
    $Hooks{completion_del} = weechat::hook_completion("perl_query_blocker_del", "query blocker completion_del", "query_blocker_completion_del_cb", "");
    $Hooks{completion_add} = weechat::hook_completion("perl_query_blocker_add", "query blocker completion_add", "query_blocker_completion_add_cb", "");

    # FIXME handle hook errors (hook_ returns NULL := '')
    DEBUG("cant hook completion for del argument")      if $Hooks{completion_del}    eq '';
    DEBUG("cant hook completion for add argument")      if $Hooks{completion_add}    eq '';
    DEBUG("cant hook command '/query'")                 if $Hooks{query}    eq '';
    DEBUG("cant hook command '/msg'")                   if $Hooks{msg}      eq '';
    DEBUG("cant hook modifier 'irc_in2_privmsg'")        if $Hooks{modifier_in} eq '';

    return 0;
}

sub qb_unhook {
    return 1 unless qb_hooked();

    # FIXME handle hook errors (hook_ returns NULL := '')
    weechat::unhook( $Hooks{query} );
    weechat::unhook( $Hooks{msg} );
    weechat::unhook( $Hooks{modifier_in} );
    weechat::unhook( $Hooks{completion_del} );
    weechat::unhook( $Hooks{completion_add} );
    undef %Hooks;

    return 0;
}
} # }}}

sub query_blocker_completion_del_cb{
    my ($data, $completion_item, $buffer, $completion) = @_;
    foreach ( sort { "\L$a" cmp "\L$b" } keys %Allowed ) {
        weechat::completion_list_add($completion, $_,1, weechat::WEECHAT_LIST_POS_SORT);
    }
return weechat::WEECHAT_RC_OK;
}
sub query_blocker_completion_add_cb{
    my ($data, $completion_item, $buffer, $completion) = @_;
    foreach (reverse keys %Blocked) {
        weechat::completion_list_add($completion, $_,1, weechat::WEECHAT_LIST_POS_SORT);
    }
return weechat::WEECHAT_RC_OK;
}


sub toggled_by_set {
    my ( $script, $option, $value ) = @_;
    $value = lc($value // '');

    if ( $value ne 'on' ) { # all values different to 'on' will disable blocking
        if ( $value ne 'off' ) {
            # $option is the full name (plugins.var.perl.query_blocker.block_queries),
            # config_set_plugin() needs the short one
            weechat::config_set_plugin( 'block_queries', "off" );
            DEBUG("wrong value for option '$option', falling back to 'off'");
            return weechat::WEECHAT_RC_OK;      # setting 'off' calls this callback again
        }
        if ( qb_hooked() ) {    # enabled?
            qb_unhook();
            weechat::print( '', "$COMMAND: disabled" );
        } else {
            weechat::print( '', "$COMMAND: already disabled" );
        }
    } else {    # enable blocking
        unless ( qb_hooked() ) {
            qb_hook();
            weechat::print( '', "$COMMAND: private messages will be blocked" );
        } else {
            weechat::print( '', "$COMMAND: private messages already blocked" );
        }
    }

    return weechat::WEECHAT_RC_OK;
}

sub query_blocker {
    my ( $data, $buffer, $args ) = ( $_[0], $_[1], $_[2] );

    if ( $args =~ /^o(n|ff)$/ ) {
        weechat::config_set_plugin( 'block_queries', $args );
    } elsif ( $args eq 'status' ) {
        if ( opt_on('block_queries') ) {
            weechat::print( '', "$COMMAND: private messages will be blocked");
        } else {
            weechat::print( '', "$COMMAND: disabled");
        }
    } elsif ( $args eq 'reload' ) {
        whitelist_read();
        ignore_auto_message_read();
        weechat::print( '', "$COMMAND: reloaded whitelist '" . file_path(weechat::config_get_plugin("whitelist")) . "'");
    } else {
        my ( $cmd, $arg ) = ( $args =~ /(.*?)\s+(.*)/ );
        $cmd = $args unless $cmd;
        if ( $cmd eq 'list' ) {
            if ( defined $arg and $arg eq 'last' ) {
                if (defined $Last_query_nick) {
                    my ($server,$nick) = split_entry($Last_query_nick);
                    weechat::print( '', "Last blocked nick: '".
                                        weechat::color(weechat::config_color(weechat::config_get("weechat.color.chat_server"))).$server .
                                        weechat::color('reset') . "." .
                                        irc_nick_find_color($nick).
                                        $nick . weechat::color('reset') . "'");
                } else {
                    weechat::print( '', "No blocked nicks");
                }
            } else {
                my $n = keys %Allowed;
                weechat::print( '', "Allowed nicks for queries ($n):" );
                foreach ( sort { "\L$a" cmp "\L$b" } keys %Allowed ) {
                    my ($server,$nick) = split_entry($_);
                    my $temporary_txt = "";
                    $temporary_txt = "  (temporary)" if ( $Allowed{$server.".".$nick} == 2);
                    weechat::print( '', "   ".
                                        weechat::color(weechat::config_color(weechat::config_get("weechat.color.chat_server"))).$server .
                                        weechat::color('reset') . "." .
                                        irc_nick_find_color($nick).
                                        $nick . weechat::color('reset').
                                        $temporary_txt);
                }
            }
        } elsif ( $cmd eq 'blocked' ) {
            if ( keys %Blocked ) {
                if ( defined $arg and $arg eq 'clear' ) {
                    weechat::print( '', "Removing blocked state from:");
                    foreach ( sort { "\L$a" cmp "\L$b" } keys %Blocked ) {
                        my ($server,$nick) = split_entry($_);
                        weechat::print( '', "   " .
                                            weechat::color(weechat::config_color(weechat::config_get("weechat.color.chat_server"))).$server .
                                            weechat::color('reset') . "." .
                                            irc_nick_find_color($nick) . $nick .
                                            weechat::color('reset') . " (#$Blocked{$_})");
                        delete $Blocked{$_};
                    }
                } else {
                    weechat::print( '', "Queries of this nicks have been blocked:" );
                    foreach ( sort { "\L$a" cmp "\L$b" } keys %Blocked ) {
                        my ($server,$nick) = split_entry($_);
                        weechat::print( '', "   " .
                                            weechat::color(weechat::config_color(weechat::config_get("weechat.color.chat_server"))).$server .
                                            weechat::color('reset') . "." .
                                            irc_nick_find_color($nick) . $nick .
                                            weechat::color('reset') . " (#$Blocked{$_})");
                    }
                }
            } else {
                weechat::print( '', "No nicks have been blocked" );
            }
        } elsif ( $cmd eq 'add' ) {
            _add($arg,1);
        }elsif ( $cmd eq 'del' and defined $arg ) {
            if ( $arg eq '-all' ) {
                %Allowed = ();                       # empty hash with all whitelist nick
                weechat::print( '', "Nicks removed from whitelist");
            }
            else {
                foreach ( split( / +/, $arg ) ) {
                    next if $_ eq '';
                    # like 'add': a nick without server uses the server of the current buffer
                    if ( !defined((split_entry($_))[0]) ) {
                        my $cur = weechat::buffer_get_string(weechat::current_buffer(),"localvar_server");
                        $_ = $cur . "." . $_ if ($cur ne "");
                    }
                    if (exists $Allowed{$_} ) {
                        delete $Allowed{$_};
                        my ($server,$nick) = split_entry($_);
                        weechat::print( '', "Nick removed from whitelist: '".
                                            weechat::color(weechat::config_color(weechat::config_get("weechat.color.chat_server"))).$server .
                                            weechat::color('reset') . "." .
                                            irc_nick_find_color($nick) . $nick .
                                            weechat::color('reset') . "'");
                    } else {
                        weechat::print( '', "Can't remove nick, not in whitelist: '" . irc_nick_find_color($_) . $_ . weechat::color('reset') . "'");
                    }
                }
            }
            whitelist_save();
        }
    }
    return weechat::WEECHAT_RC_OK;
}

# Parse "/query [-noswitch] [-server <name>] nick[,nick...] [text]" and
# "/msg [-server <name>] target[,target...] text".
# Returns (server, [targets], text); server is the one given with -server, else undef.
sub _parse_command {
    my ($command) = @_;
    my @w = split(/ +/, $command);
    shift @w;                                   # "/query" or "/msg"
    my $server;
    while (@w and $w[0] =~ /^-/) {
        my $opt = shift @w;
        $server = shift @w if (lc($opt) eq '-server');
    }
    my $targets = shift @w;
    return ($server, [ defined $targets ? grep { $_ ne '' } split(/,/, $targets) : () ], join(' ', @w));
}

# True if a /msg or /query target is a nick that may be put on the whitelist
# (not a channel, a bouncer module like *status, or services).
sub _whitelistable {
    my ($n) = @_;
    return 0 if (!defined $n or $n eq '' or $n eq '*');
    return 0 if ($n =~ /^[#&+!*]/);
    return 0 if (lc($n) eq "nickserv" or lc($n) eq "chanserv");
    return 1;
}

# /query
sub qb_query {
    my ($data, $buffer, $command) = @_;
    my ($server, $targets) = _parse_command($command);
    $server = weechat::buffer_get_string($buffer,"localvar_server") if (!defined $server or $server eq "");
    return weechat::WEECHAT_RC_OK if (!defined $server or $server eq "");

    my $temporary_mode = opt_on('temporary_mode') ? 2 : 1;
    foreach my $n (grep { _whitelistable($_) } @$targets) {
        _add($server.".".$n,$temporary_mode) unless nick_allowed($server.".".$n);
    }
    return weechat::WEECHAT_RC_OK;
}

# add nick as allowed if responce isn't auto reply
sub qb_msg {
    my ($data, $buffer, $command) = @_;
    my ($server, $targets, $msg) = _parse_command($command);
    $server = weechat::buffer_get_string($buffer,"localvar_server") if (!defined $server or $server eq "");
    return weechat::WEECHAT_RC_OK if (!defined $server or $server eq "");
    return weechat::WEECHAT_RC_OK if ($msg eq "");          # "/msg nick" without text sends nothing

    my $prefix = eval_expression(weechat::config_get_plugin('auto_message_prefix'),
                                 { nick => $targets->[0] // '', server => $server });
    return weechat::WEECHAT_RC_OK if ($prefix ne "" and $msg =~ /^\Q$prefix\E/);

    my $temporary_mode = opt_on('temporary_mode') ? 2 : 1;
    foreach my $n (grep { _whitelistable($_) } @$targets) {
        _add($server.".".$n,$temporary_mode) unless nick_allowed($server.".".$n);
    }
    return weechat::WEECHAT_RC_OK;
}

sub query_blocker_buffer_open
{
    my $query_blocker_buffer = weechat::buffer_new($SCRIPT, "query_blocker_buffer_input", "", "query_blocker_buffer_close", "");

    if ($query_blocker_buffer ne "")
    {
        if (!opt_on("hotlist_show")){
            weechat::buffer_set($query_blocker_buffer, "notify", "0");
        }else{
            weechat::buffer_set($query_blocker_buffer, "notify", "3");
#            weechat::buffer_set($query_blocker_buffer, "hotlist", "WEECHAT_HOTLIST_HIGHLIGHT");
        }
        weechat::buffer_set($query_blocker_buffer, "title", $SCRIPT);
        # logger
        weechat::buffer_set($query_blocker_buffer, "localvar_set_no_log", "1") if (!opt_on("logger"));
    }
    return $query_blocker_buffer;
}
sub query_blocker_buffer_close
{
    return weechat::WEECHAT_RC_OK;
}
sub query_blocker_buffer_input
{
    return weechat::WEECHAT_RC_OK;
}

sub buffer_closing_cb
{
    my ($data, $signal, $signal_data) = @_;
    return weechat::WEECHAT_RC_OK if ( weechat::buffer_get_string($signal_data, "localvar_type") ne "private" );
    my $name = lc(weechat::buffer_get_string($signal_data, "localvar_name"));
    foreach ( keys %Allowed )
    {
        delete $Allowed{$_} if ( $Allowed{$_} == 2 and lc($_) eq $name );
    }
    return weechat::WEECHAT_RC_OK;
}

# -----------------------------------------------------------------------------
#
if ( weechat::register( $SCRIPT, $AUTHOR, $VERSION, $LICENSE, $DESCRIPTION, "", "" ) ) {
    weechat::hook_command( $COMMAND, $DESCRIPTION, $ARGS_HELP, $CMD_HELP, $COMPLETITION, $CALLBACK, "" );
    $weechat_version = weechat::info_get("version_number", "");
    if ( ($weechat_version ne "") && ($weechat_version < 0x02090000) ) {      # completion_list_add()
        weechat::print("",weechat::prefix("error")."$SCRIPT: needs WeeChat >= 2.9. Please upgrade: https://weechat.org/");
        weechat::command("","/wait 1ms /perl unload $SCRIPT");
        return;
    }

    my $weechat_dir = weechat::info_get("weechat_config_dir", "");
    $weechat_dir = weechat::info_get("weechat_dir", "") if (!$weechat_dir);
    if ( weechat::config_get_plugin("whitelist") eq '' ) {
        weechat::config_set_plugin( "whitelist", $weechat_dir . "/" . $SETTINGS{"whitelist"} );
    }
    while ( my ( $option, $default_value ) = each(%SETTINGS) ) {
        weechat::config_set_plugin( $option, $default_value )
          if weechat::config_get_plugin($option) eq "";
    }

    # wrong entries are reported and skipped, the script keeps running
    whitelist_read();

    weechat::print( '', "$COMMAND: loaded whitelist '" . file_path(weechat::config_get_plugin( "whitelist" )) . "'");

    ignore_auto_message_read();

    weechat::hook_signal("buffer_closing","buffer_closing_cb","");
    weechat::hook_config( "plugins.var.perl.$SCRIPT.block_queries", 'toggled_by_set', $SCRIPT );
    foreach my $option ( keys %help_desc ){
        weechat::config_set_desc_plugin( $option,$help_desc{$option} );
    }

    if ( opt_on('block_queries') ) {
        qb_hook();
        weechat::print( '', "$COMMAND: private messages will be blocked");
        if ( opt_on('open_on_startup') and lc(weechat::config_get_plugin('msgbuffer')) eq "buffer" )
        {
            my $buf_pointer = weechat::buffer_search("perl",$SCRIPT);
            $buf_pointer = query_blocker_buffer_open() if ( $buf_pointer eq "" );
        }
    } else {
        weechat::print( '', "$COMMAND: disabled");
    }
}
