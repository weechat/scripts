#
# SPDX-FileCopyrightText: 2010-2026 Nils Görs <weechatter@arcor.de>
# SPDX-FileCopyrightText: 2025 Kamil Wiśniewski <tomteipl@gmail.com>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# display the status and visited buffers of your buddies in a buddylist bar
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
# History:
# 3.0   : rewrite of the script (options and file of the buddylist are unchanged):
#         new option "use.monitor": with MONITOR (IRCv3) the server tells at once
#         when a buddy comes online or goes offline (/whois is only needed for the
#         away status of online buddies), away/back of buddies in your channels
#         is displayed at once (away-notify), slow servers (I2P, Tor): only one
#         /whois at the same time per server, late answers are used and not
#         displayed,
#         buffer numbers are taken from the nicklists (always up to date, also
#         without /whois), a buddy is not set offline any more when he parts one
#         channel, a nick change does not rename the buddy in the list any more,
#         buddies are found case-insensitive, buddies are not hidden any more
#         when option "buddy.on.server" is off, IRCv3 message tags are handled,
#         channel prefixes like ~ & % are removed, multiple 319 lines are read,
#         an empty line in the file does not stop the reading any more, no more
#         "uninitialized value" errors, no redraw for every printed line, mouse
#         works also in a bar at top/bottom (issue #308), the timeout error is displayed only
#         once per server, a server with the same color for online/offline is
#         not skipped any more, new options "-server" for add/del, key bindings
#         are removed on unload, requires WeeChat >= 2.9
# 2.3   : fix (get nickname) function and remake it to use "irc_message_parse". Fixed "completion_list_add" for compatibility with WeeChat >= 2.9
# 2.2   : fix: make /whois lower-case
# 2.1   : add compatibility with WeeChat >= 3.2 (XDG directories)
# 2.0   : make call to bar_new compatible with WeeChat >= 2.9
# 1.9   : added: cursor support
# 1.8   : fixed: problem with temporary server
#       : added: %h variable for filename
# 1.7   : fixed: perl error when adding and removing nick
#       : fixed: perl error: Use of uninitialized value $bitlbee_service_separator (reported by gtmanfred)
#       : improved: a warning will be displayed if no filename for the buddylist is given.
# 1.6   : added: support for new option "irc.network.whois_double_nick"
# 1.5   : fixed: wrong pointer in bar_item_remove()
#       : fixed: perl error: Use of uninitialized value $nickname
# 1.4   : added: option hide.servername.in.buddylist (suggested by Cubox)
# 1.3.1 : fixed: perl error: Use of uninitialized value in string comparison (reported by ArcAngel)
# 1.3   : added: mouse support (weechat >= v0.3.6)
#       : added: nick completion for add/del
#       : improved: hide_bar function (for example after /upgrade).
#       : fixed: did action on bar in the build callback => crashed latest git
#       : fixed: typo with option "hide.bar" and "social.net.color" removed.
# 1.2.1 : fixed: bitlbee_service was not set, for new added buddy
# v1.2  : added: function "hide_bar = always" (requested by: Emralegna)
#       : added: buddies will be separated by protocol (msn/jabber etc.pp.) on bitlbee server (requested by: ArcAngel)
#       : added: options "text.online", "text.away", "text.offline" (maybe usefull for color-blind people:-)
#       : added: function weechat_config_set_desc_plugin() (only for weechat >= v0.3.5)
# v1.1  : fixed: offline users on bitlbee were shown as away. (reported and beta-testing by javuchi)
# v1.0  : redirection implemented (needs weechat >= 0.3.4). Now, its a real buddylist
#       : new options: "check.buddies", "callback.timeout", "use.redirection", "display.original.nick"
#       : buffer-number will be displayed behind nickname (option: "color.number")
#       : buddylist will be build instandly when switching bar-position.
#       : thanks to shariebeth for beta-testing
# 0.9.4 : now using irc.server_default.away_check_max_nicks and irc.server_default.away_check
# 0.9.3 : check for JOIN signal (requested by Rupp)
# 0.9.2 : server wasn't hidden for "default" settings
#         server will be hidden if all buddies are offline for this server (option: hide.server.if.buddies.offline (requested by TenOfTen))
#         buddies will be hidden when offline (option: hide.buddy.if.offline (requested by TenOfTen))
#         new function added: "list"
#         the buddylist will be saved in a new format : servername.nickname (old format will be recognized, too)
#         and other internal changes
# 0.9.1 : bar could not be hidden (detrate-)
#       : error message for old datafile (bazerka)
# 0.9   : servername without nicks will not be displayed in buddylist
#         servername will be displayed in different color or will be hidden if not connected (option "color.server.offline")
#         buddylist bar will be hidden if you are not connected to a server (option "hide.bar")
# 0.8   : - major changes - (buddylist file changed!!!)
#         buddylist uses now server / nick structure
#         change entries in buddylist to : servername,nickname (e.g.: freenode,nils_2)
#         or add your buddies again with the add function.
# 0.7   : nick change will be recognize
# 0.6   : nick wasn't set to offline, if buddy leave channel
# 0.5   : server information will be used now instead of nicklist
#         reduction of cpu load (reported by ArcAngel and tigrmesh)
#         bar will be removed if you unload the script. (requested by bazerka)
#         help page will be displayed when you call buddylist without arguments
# 0.4   : added option "sort"
# 0.3   : remove spaces for indenting when bar position is top/bottom
#         hook_config when settings changed.
# 0.2   : work-around for crash when searching nick in buffer without nicklist (function nicklist_search_nick) removed
# 0.1   : initial release
#
# Development is currently hosted at
# https://github.com/weechatter/weechat-scripts

use strict;

my $PRGNAME     = "buddylist";
my $VERSION     = "3.0";
my $DESCRIPTION = "display the status and visited buffers of your buddies in a bar";

# status of a buddy
my $ONLINE  = 0;
my $AWAY    = 1;
my $OFFLINE = 2;
my %STATUS_NAME = ($ONLINE => "online", $AWAY => "away", $OFFLINE => "offline");

# options: name => [default, description]
my %OPTIONS = (
    "buddylist"                      => ["%h/buddylist.txt", "path/file name of the buddylist (\"%h\" is replaced by the WeeChat config directory)"],
    "color.default"                  => ["default", "fall back color"],
    "color.online"                   => ["yellow", "color for online buddies"],
    "color.away"                     => ["cyan", "color for away buddies"],
    "color.offline"                  => ["blue", "color for offline buddies"],
    "color.server"                   => ["white", "color for the server name"],
    "color.server.offline"           => ["hide", "color for a disconnected server (\"hide\" = do not display the server and its buddies)"],
    "color.number"                   => ["lightred", "color for the buffer numbers behind a buddy (empty = do not display buffer numbers)"],
    "show.query"                     => ["on", "display the number of a query buffer (\"Q:\") in front of the buffer numbers"],
    "hide.server.if.buddies.offline" => ["off", "hide a server when all its buddies are offline"],
    "hide.buddy.if.offline"          => ["off", "hide buddies who are offline"],
    "buddy.on.server"                => ["on", "use color of option \"buddy.on.server.color\" for an online buddy who is in none of your channels"],
    "buddy.on.server.color"          => ["lightgreen", "color for an online buddy who is in none of your channels"],
    "hide.bar"                       => ["on", "on = hide the bar when no server with buddies is connected, always = always hide the bar (for example to use item \"buddylist\" in another bar), off = never hide the bar"],
    "use.monitor"                    => ["on", "use MONITOR (IRCv3, if the server supports it): the server tells at once when a buddy comes online or goes offline"],
    "check.buddies"                  => ["20", "interval in seconds for a /whois of the next buddy (one buddy each time; buddies watched with MONITOR only when they are online, for the away status; 0 = no /whois)"],
    "callback.timeout"               => ["60", "time in seconds to wait for the answer of a /whois"],
    "timeout.message.interval"       => ["60", "minutes until the message about a /whois timeout is displayed again for the same server (0 = only once)"],
    "use.redirection"                => ["on", "get status of buddies with /whois (on) or only from the nicklists and the away check of WeeChat (off, see option irc.server_default.away_check)"],
    "display.original.nick"          => ["off", "if the /whois of a buddy says he is logged in as another buddy (account), set the status for that buddy"],
    "sort"                           => ["default", "sort buddies: default = by nick, status = by status (online, away, offline), then by nick"],
    "display.social.net"             => ["on", "bitlbee: sort buddies in sublists with the name of the network (msn, jabber, facebook, yahoo)"],
    "display.social.net.color"       => ["yellow", "color for the name of the network (bitlbee)"],
    "text.online"                    => ["", "optional text in front of the online buddies (option sort has to be \"status\")"],
    "text.away"                      => ["", "optional text in front of the away buddies (option sort has to be \"status\")"],
    "text.offline"                   => ["", "optional text in front of the offline buddies (option sort has to be \"status\")"],
    "text.color"                     => ["white", "color for the texts of options text.online, text.away and text.offline"],
    "hide.servername.in.buddylist"   => ["off", "hide the server names, only nicks are displayed"],
);
my %opt = ();

my %MOUSE_KEYS = (
    "\@item(buddylist):button1*"                                => "hsignal:buddylist_mouse",
    "\@item(buffer_nicklist)>item(buddylist):button1-gesture-*" => "hsignal:buddylist_mouse",
    "\@chat(*)>item(buddylist):button1-gesture-*"               => "hsignal:buddylist_mouse",
    "\@item(buddylist):button1-gesture-*"                       => "hsignal:buddylist_mouse",
);
my %CURSOR_KEYS = (
    "\@item(buddylist):q" => "hsignal:buddylist_cursor",
    "\@item(buddylist):w" => "hsignal:buddylist_cursor",
);

# buddies: $buddies{server}{lower case nick} = {
#     nick     => nick as written in the buddylist,
#     irc_nick => nick as the server writes it (from /whois),
#     status   => $ONLINE / $AWAY / $OFFLINE,
#     channels => channels from the last /whois (for /buddylist list),
#     service  => network on bitlbee (msn, jabber, ...),
#     refresh  => 1 if a /whois should be done soon }
our %buddies = ();
our @focus = ();
our %monitored = ();    # server => { lower case nick => 1 }: nicks we added with MONITOR
                        # (2 = the server has sent the status for this nick)             # buddies in the bar item, for mouse and cursor
my %hooks = ();             # timer and hsignal for the /whois
my $whois_index = 0;        # next buddy for the /whois (round robin)
my %timeout_shown = ();     # server => time when the timeout error was displayed
our %pending = ();          # server => [lower case nick, time]: /whois without answer yet
our %late = ();             # server => { lower case nick => [expiry time, lines] }:
                            # /whois with timeout, the answer can still come
my $redraw_pending = 0;
my $debug = 0;

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

# lower case of a nick, with the IRC (rfc1459) case mapping: []\~ = {}|^
sub irc_lc
{
    my $nick = lc($_[0] // "");
    $nick =~ tr/[]\\~/{}|^/;
    return $nick;
}

sub buddy
{
    my ($server, $nick) = @_;
    return undef if (not defined $server or not defined $nick or not exists $buddies{$server});
    return $buddies{$server}{irc_lc($nick)};
}

sub valid_nick
{
    # the buddylist file uses "server.nick": no dot, comma or space in a nick;
    # no ":" and no control characters (the nick is used in IRC commands)
    return (defined $_[0] and length($_[0]) <= 64 and $_[0] =~ /^[^\s.,:\x00-\x1f\x7f]+$/);
}

sub server_connected
{
    my ($server) = @_;
    my $connected = 0;
    my $infolist = weechat::infolist_get("irc_server", "", $server);
    if ($infolist ne "")
    {
        while (weechat::infolist_next($infolist))
        {
            if (weechat::infolist_string($infolist, "name") eq $server)
            {
                $connected = weechat::infolist_integer($infolist, "is_connected");
                last;
            }
        }
        weechat::infolist_free($infolist);
    }
    return $connected ? 1 : 0;
}

sub parse_message
{
    my ($server, $message) = @_;
    my $parsed = weechat::info_get_hashtable("irc_message_parse",
                                             { "message" => $message, "server" => $server });
    return $parsed // {};
}

sub server_of_signal
{
    my ($signal) = @_;
    my ($server) = split(/,/, $signal, 2);
    return $server;
}

sub print_error
{
    weechat::print("", weechat::prefix("error") . "$PRGNAME: $_[0]");
}

sub redraw
{
    # several changes in a row (netsplit, join of a channel): only one redraw
    return if ($redraw_pending);
    $redraw_pending = 1;
    weechat::hook_timer(50, 0, 1, "redraw_timer_cb", "");
}

sub redraw_timer_cb
{
    $redraw_pending = 0;
    weechat::bar_item_update($PRGNAME);
    return weechat::WEECHAT_RC_OK;
}

sub set_status
{
    my ($buddy, $status) = @_;
    return 0 if (not defined $buddy or $buddy->{status} == $status);
    $buddy->{status} = $status;
    if ($status == $OFFLINE)
    {
        $buddy->{channels} = "";
    }
    return 1;
}

# ---------------------------------------------------------------------------
# options
# ---------------------------------------------------------------------------

sub init_options
{
    foreach my $name (sort keys %OPTIONS)
    {
        my ($default, $desc) = @{$OPTIONS{$name}};
        if (!weechat::config_is_set_plugin($name))
        {
            weechat::config_set_plugin($name, $default);
        }
        weechat::config_set_desc_plugin($name, "$desc (default: \"$default\")");
        $opt{$name} = weechat::config_get_plugin($name);
    }
    $debug = (weechat::config_get_plugin("debug.redir.out") eq "on") ? 1 : 0;
}

sub config_cb
{
    my ($data, $option, $value) = @_;
    my $name = substr($option, length("plugins.var.perl.$PRGNAME."));
    if ($name eq "debug.redir.out")
    {
        $debug = ($value eq "on") ? 1 : 0;
        return weechat::WEECHAT_RC_OK;
    }
    return weechat::WEECHAT_RC_OK if (not exists $OPTIONS{$name});
    $opt{$name} = $value;
    if ($name eq "buddylist")
    {
        buddylist_read();
    }
    elsif ($name =~ /^(check\.buddies|use\.redirection|callback\.timeout)$/)
    {
        setup_whois();
    }
    elsif ($name eq "use.monitor")
    {
        if ($value eq "on")
        {
            monitor_sync($_) foreach (keys %buddies);
        }
        else
        {
            monitor_remove($_, keys %{$monitored{$_}}) foreach (keys %monitored);
        }
    }
    update_bar_visibility();
    redraw();
    return weechat::WEECHAT_RC_OK;
}

# ---------------------------------------------------------------------------
# buddylist file: one line per buddy, "server.nick" (old format: "server,nick")
# ---------------------------------------------------------------------------

sub buddylist_file
{
    my $file = $opt{"buddylist"} // "";
    return "" if ($file eq "");
    return weechat::string_eval_path_home($file, {}, {}, { "directory" => "config" });
}

sub buddylist_read
{
    my $file = buddylist_file();
    %buddies = ();
    if ($file eq "")
    {
        print_error("please set a file name: /set plugins.var.perl.$PRGNAME.buddylist");
        return;
    }
    return if (not -e $file);
    my $fh;
    if (not open($fh, "<", $file))
    {
        print_error("can not read $file: $!");
        return;
    }
    my $line_number = 0;
    while (my $line = <$fh>)
    {
        $line_number++;
        $line =~ s/^\s+|\s+$//g;
        next if ($line eq "" or $line =~ /^#/);
        # "server.nick" (the server name can contain dots: last dot), old format "server,nick"
        my $pos = rindex($line, ".");
        $pos = rindex($line, ",") if ($pos < 0);
        my $server = ($pos > 0) ? substr($line, 0, $pos) : "";
        my $nick = ($pos > 0) ? substr($line, $pos + 1) : "";
        if ($server eq "" or not valid_nick($nick))
        {
            print_error("$file, line $line_number: invalid entry \"$line\" (format: server.nick)");
            next;
        }
        add_buddy($server, $nick);
    }
    close($fh);
}

sub buddylist_save
{
    my $file = buddylist_file();
    if ($file eq "")
    {
        print_error("please set a file name: /set plugins.var.perl.$PRGNAME.buddylist");
        return 0;
    }
    my $fh;
    if (not open($fh, ">", "$file.tmp"))
    {
        print_error("can not write $file: $!");
        return 0;
    }
    foreach my $server (sort keys %buddies)
    {
        foreach my $key (sort keys %{$buddies{$server}})
        {
            print $fh "$server.$buddies{$server}{$key}{nick}\n";
        }
    }
    if (not close($fh) or not rename("$file.tmp", $file))
    {
        print_error("can not write $file: $!");
        unlink("$file.tmp");
        return 0;
    }
    return 1;
}

sub add_buddy
{
    my ($server, $nick) = @_;
    return 0 if (buddy($server, $nick));
    $buddies{$server}{irc_lc($nick)} = {
        "nick"     => $nick,
        "irc_nick" => $nick,
        "status"   => $OFFLINE,
        "channels" => "",
        "service"  => "",
        "refresh"  => 1,
    };
    return 1;
}

sub del_buddy
{
    my ($server, $nick) = @_;
    return 0 if (not buddy($server, $nick));
    delete $buddies{$server}{irc_lc($nick)};
    delete $buddies{$server} if (not %{$buddies{$server}});
    return 1;
}

# ---------------------------------------------------------------------------
# bar and bar item
# ---------------------------------------------------------------------------

sub create_bar
{
    return if (weechat::bar_search($PRGNAME) ne "");
    weechat::bar_new($PRGNAME, "1", "0", "root", "", "left", "horizontal",
                     "vertical", "0", "0", "default", "default", "default", "default",
                     "1", $PRGNAME);
}

sub bar_option
{
    my $option = weechat::config_get("weechat.bar.$PRGNAME.$_[0]");
    return ($option ne "") ? weechat::config_string($option) : "";
}

# bar on the left or right side: buddies are indented below the server name
sub bar_on_side
{
    my $position = bar_option("position");
    return ($position eq "" or $position eq "left" or $position eq "right") ? 1 : 0;
}

sub update_bar_visibility
{
    my $bar = weechat::bar_search($PRGNAME);
    return if ($bar eq "");
    my $hide = $opt{"hide.bar"} // "on";
    my $hidden;
    if ($hide eq "always")
    {
        $hidden = "on";
    }
    elsif ($hide eq "off")
    {
        $hidden = "off";
    }
    else
    {
        $hidden = (grep { server_connected($_) } keys %buddies) ? "off" : "on";
    }
    weechat::bar_set($bar, "hidden", $hidden);
}

# irc buffers of a server: list of [buffer, number, name, type (channel/private)]
sub server_buffers
{
    my ($server) = @_;
    my @list = ();
    my $infolist = weechat::infolist_get("irc_channel", "", $server);
    return @list if ($infolist eq "");
    while (weechat::infolist_next($infolist))
    {
        my $buffer = weechat::infolist_pointer($infolist, "buffer");
        next if ($buffer eq "");
        push(@list, [$buffer,
                     weechat::buffer_get_integer($buffer, "number"),
                     weechat::infolist_string($infolist, "name"),
                     weechat::infolist_integer($infolist, "type")]);
    }
    weechat::infolist_free($infolist);
    return @list;
}

# numbers of the buffers where the buddy is (channels from the nicklists, query)
sub buddy_buffers
{
    my ($buddy, $buffers) = @_;
    my %numbers = ();
    my $query = "";
    foreach my $nick (unique($buddy->{irc_nick}, $buddy->{nick}))
    {
        foreach my $buf (@$buffers)
        {
            my ($buffer, $number, $name, $type) = @$buf;
            if ($type == 0)
            {
                $numbers{$number} = 1 if (weechat::nicklist_search_nick($buffer, "", $nick) ne "");
            }
            elsif (irc_lc($name) eq irc_lc($nick))
            {
                $query = $number;
            }
        }
        last if (%numbers);
    }
    return ($query, sort { $a <=> $b } keys %numbers);
}

sub unique
{
    my %seen = ();
    return grep { defined $_ and $_ ne "" and not $seen{$_}++ } @_;
}

sub color_option
{
    my ($name) = @_;
    my $value = $opt{$name} // "";
    $value = $opt{"color.default"} if ($value eq "");
    $value = "default" if (not defined $value or $value eq "");
    return weechat::color($value);
}

# build the bar item; @focus gets the buddies (and their position) for the mouse
sub build_buddylist_cb
{
    my ($data, $item, $window) = @_;
    @focus = ();
    my $indent = (bar_on_side() and ($opt{"hide.servername.in.buddylist"} // "off") ne "on") ? "  " : "";
    my $by_status = (($opt{"sort"} // "") eq "status") ? 1 : 0;
    my $show_numbers = (($opt{"color.number"} // "") ne "") ? 1 : 0;
    my @parts = ();     # [text with colors, buddy hash or undef]
    my $connected_servers = 0;

    foreach my $server (sort keys %buddies)
    {
        my $connected = server_connected($server);
        $connected_servers++ if ($connected);
        next if (not $connected and ($opt{"color.server.offline"} // "") eq "hide");
        my @buffers = $connected ? server_buffers($server) : ();
        my @list = ();
        foreach my $buddy (values %{$buddies{$server}})
        {
            my ($query, @numbers) = $connected ? buddy_buffers($buddy, \@buffers) : ("");
            if (@numbers and $buddy->{status} == $OFFLINE)
            {
                $buddy->{status} = $ONLINE;     # he is in one of our channels
            }
            my @all = ();
            push(@all, "Q:$query") if ($query ne "" and ($opt{"show.query"} // "on") eq "on");
            push(@all, @numbers);
            push(@list, [$buddy, join(",", @all), scalar(@numbers)]);
        }
        next if (($opt{"hide.server.if.buddies.offline"} // "off") eq "on"
                 and not grep { $_->[0]{status} != $OFFLINE } @list);
        if (($opt{"hide.buddy.if.offline"} // "off") eq "on")
        {
            @list = grep { $_->[0]{status} != $OFFLINE } @list;
        }
        next if (not @list);    # all buddies hidden

        if (($opt{"hide.servername.in.buddylist"} // "off") ne "on")
        {
            my $color = $connected ? color_option("color.server") : color_option("color.server.offline");
            push(@parts, [$color . "$server:", undef]);
        }
        @list = sort {
            ($by_status ? $a->[0]{status} <=> $b->[0]{status} : 0)
            || $a->[0]{service} cmp $b->[0]{service}
            || lc($a->[0]{nick}) cmp lc($b->[0]{nick})
        } @list;
        my $last_status = -1;
        my $last_service = "";
        foreach my $entry (@list)
        {
            my ($buddy, $numbers, $in_channels) = @$entry;
            my $status = $buddy->{status};
            if ($by_status and $status != $last_status)
            {
                my $text = $opt{"text." . $STATUS_NAME{$status}} // "";
                if ($text ne "")
                {
                    push(@parts, [color_option("text.color") . $text, undef]);
                }
                $last_status = $status;
                $last_service = "";
            }
            if (($opt{"display.social.net"} // "on") eq "on"
                and $buddy->{service} ne "" and $buddy->{service} ne $last_service)
            {
                my $text = "($buddy->{service})";
                push(@parts, [color_option("display.social.net.color") . $text, undef]);
            }
            $last_service = $buddy->{service};
            my $color = color_option("color." . $STATUS_NAME{$status});
            if ($status == $ONLINE and not $in_channels
                and ($opt{"buddy.on.server"} // "on") eq "on")
            {
                $color = color_option("buddy.on.server.color");
            }
            my $text = $color . $indent . $buddy->{nick};
            if ($show_numbers and $numbers ne "")
            {
                $text .= weechat::color("reset") . "(" . color_option("color.number") . $numbers
                    . weechat::color("reset") . ")";
            }
            push(@parts, [$text, { "server" => $server, "nick" => $buddy->{irc_nick},
                                           "status" => $status }]);
        }
    }

    if (not @parts)
    {
        return "Not connected to a server" if (%buddies and not $connected_servers);
        return "No buddies: /$PRGNAME add <nick>" if (not %buddies);
        return "";
    }
    # one line per entry, also for a bar at the top/bottom: with filling
    # "horizontal", WeeChat displays the lines separated by spaces, and the
    # mouse gives the line of the entry (_bar_item_line) in all fillings
    my @output = ();
    foreach my $part (@parts)
    {
        my ($text, $buddy) = @$part;
        push(@focus, { %$buddy, "line" => scalar(@output) }) if ($buddy);
        push(@output, $text . weechat::color("reset"));
    }
    return join("\n", @output);
}

# ---------------------------------------------------------------------------
# IRC signals
# ---------------------------------------------------------------------------

sub irc_join_cb
{
    my ($data, $signal, $signal_data) = @_;
    my $server = server_of_signal($signal);
    my $parsed = parse_message($server, $signal_data);
    my $buddy = buddy($server, $parsed->{"nick"});
    if ($buddy)
    {
        $buddy->{irc_nick} = $parsed->{"nick"};
        set_status($buddy, $ONLINE) if ($buddy->{status} == $OFFLINE);
        redraw();
    }
    return weechat::WEECHAT_RC_OK;
}

# part or kick: the buddy can still be online (other channels): /whois soon
sub irc_part_cb
{
    my ($data, $signal, $signal_data) = @_;
    my $server = server_of_signal($signal);
    my $parsed = parse_message($server, $signal_data);
    my $nick = $parsed->{"nick"};
    if (($parsed->{"command"} // "") =~ /^kick$/i)
    {
        $nick = (split(/ /, $parsed->{"arguments"} // ""))[1];
    }
    my $buddy = buddy($server, $nick);
    if ($buddy)
    {
        $buddy->{refresh} = 1;
        redraw();
    }
    return weechat::WEECHAT_RC_OK;
}

sub irc_quit_cb
{
    my ($data, $signal, $signal_data) = @_;
    my $server = server_of_signal($signal);
    my $parsed = parse_message($server, $signal_data);
    redraw() if (set_status(buddy($server, $parsed->{"nick"}), $OFFLINE));
    return weechat::WEECHAT_RC_OK;
}

# nick change: the old nick is no longer online, the new one is
sub irc_nick_cb
{
    my ($data, $signal, $signal_data) = @_;
    my $server = server_of_signal($signal);
    my $parsed = parse_message($server, $signal_data);
    my $new = $parsed->{"text"};
    $new = $parsed->{"arguments"} if (not defined $new or $new eq "");
    $new = "" if (not defined $new);
    $new =~ s/^://;
    my $changed = set_status(buddy($server, $parsed->{"nick"}), $OFFLINE);
    my $buddy = buddy($server, $new);
    if ($buddy)
    {
        $buddy->{irc_nick} = $new;
        $changed = 1 if (set_status($buddy, $ONLINE));
    }
    redraw() if ($changed);
    return weechat::WEECHAT_RC_OK;
}

# away-notify (IRCv3): a nick of one of our channels is away or back
# ":nick!user@host AWAY :message" = away, ":nick!user@host AWAY" = back
sub irc_away_cb
{
    my ($data, $signal, $signal_data) = @_;
    my $server = server_of_signal($signal);
    my $parsed = parse_message($server, $signal_data);
    my $buddy = buddy($server, $parsed->{"nick"});
    if ($buddy)
    {
        my $away = (($parsed->{"arguments"} // "") =~ /\S/) ? 1 : 0;
        $buddy->{irc_nick} = $parsed->{"nick"} if (irc_lc($parsed->{"nick"}) eq irc_lc($buddy->{nick}));
        redraw() if (set_status($buddy, $away ? $AWAY : $ONLINE));
    }
    return weechat::WEECHAT_RC_OK;
}

# answer of /who (away check of WeeChat):
# :server 352 me #channel user host server nick H|G :0 real name
sub irc_352_cb
{
    my ($data, $signal, $signal_data) = @_;
    my $server = server_of_signal($signal);
    my $parsed = parse_message($server, $signal_data);
    my @args = split(/ /, $parsed->{"arguments"} // "");
    return weechat::WEECHAT_RC_OK if (@args < 7);
    my $buddy = buddy($server, $args[5]);
    if ($buddy)
    {
        $buddy->{irc_nick} = $args[5];
        redraw() if (set_status($buddy, (substr($args[6], 0, 1) eq "G") ? $AWAY : $ONLINE));
    }
    return weechat::WEECHAT_RC_OK;
}

# the nicklist of a channel has changed: redraw if it is a buddy
sub nicklist_cb
{
    my ($data, $signal, $signal_data) = @_;
    my ($buffer, $nick) = split(/,/, $signal_data // "", 2);
    return weechat::WEECHAT_RC_OK if (not defined $nick or $buffer eq "");
    return weechat::WEECHAT_RC_OK if (weechat::buffer_get_string($buffer, "plugin") ne "irc");
    my $server = weechat::buffer_get_string($buffer, "localvar_server");
    my $buddy = buddy($server, $nick);
    if ($buddy)
    {
        # the nicklist is case-sensitive: remember how the nick is really written
        $buddy->{irc_nick} = $nick if ($signal eq "nicklist_nick_added");
        redraw();
    }
    return weechat::WEECHAT_RC_OK;
}

sub server_connected_cb
{
    my ($data, $signal, $server) = @_;
    # the MONITOR list is empty after a connection: add the buddies
    delete $monitored{$server // ""};
    weechat::hook_timer(5000, 0, 1, "monitor_timer_cb", $server // "");
    update_bar_visibility();
    redraw();
    return weechat::WEECHAT_RC_OK;
}

sub server_disconnected_cb
{
    my ($data, $signal, $server) = @_;
    delete $monitored{$server};
    if (exists $buddies{$server})
    {
        set_status($_, $OFFLINE) foreach (values %{$buddies{$server}});
    }
    update_bar_visibility();
    redraw();
    return weechat::WEECHAT_RC_OK;
}

sub buffer_changed_cb
{
    redraw();
    return weechat::WEECHAT_RC_OK;
}

sub upgrade_ended_cb
{
    update_bar_visibility();
    redraw();
    return weechat::WEECHAT_RC_OK;
}

# ---------------------------------------------------------------------------
# MONITOR (IRCv3): the server tells us when a buddy comes online or goes offline
# ---------------------------------------------------------------------------

sub monitor_enabled
{
    my ($server) = @_;
    return (($opt{"use.monitor"} // "on") eq "on"
            and weechat::info_get("irc_server_isupport", "$server,MONITOR") eq "1");
}

# nicks of the /notify list of WeeChat (they also use MONITOR, we must not touch them)
sub notify_nicks
{
    my ($server) = @_;
    my %nicks = ();
    my $infolist = weechat::infolist_get("irc_notify", "", $server);
    return %nicks if ($infolist eq "");
    while (weechat::infolist_next($infolist))
    {
        $nicks{irc_lc(weechat::infolist_string($infolist, "nick"))} = 1
            if (weechat::infolist_string($infolist, "server_name") eq $server);
    }
    weechat::infolist_free($infolist);
    return %nicks;
}

# "MONITOR + a,b,c" or "MONITOR - a,b,c" (several lines if needed)
sub send_monitor
{
    my ($server, $action, @nicks) = @_;
    while (@nicks)
    {
        my @chunk = ();
        my $length = 0;
        while (@nicks and (not @chunk or $length + length($nicks[0]) + 1 <= 400))
        {
            $length += length($nicks[0]) + 1;
            push(@chunk, shift(@nicks));
        }
        weechat::hook_signal_send("irc_input_send", weechat::WEECHAT_HOOK_SIGNAL_STRING,
                                  "$server;;priority_low;;/quote MONITOR $action " . join(",", @chunk));
    }
}

# add all buddies of a server to the MONITOR list (also to resync: the server
# answers with the status of each nick)
sub monitor_sync
{
    my ($server) = @_;
    return if (not exists $buddies{$server} or not server_connected($server)
               or not monitor_enabled($server));
    my @nicks = map { $_->{irc_nick} } sort { $a->{nick} cmp $b->{nick} } values %{$buddies{$server}};
    $monitored{$server}{irc_lc($_)} ||= 1 foreach (@nicks);
    send_monitor($server, "+", @nicks);
}

sub monitor_add
{
    my ($server, @nicks) = @_;
    return if (not server_connected($server) or not monitor_enabled($server));
    $monitored{$server}{irc_lc($_)} ||= 1 foreach (@nicks);
    send_monitor($server, "+", @nicks);
}

sub monitor_remove
{
    my ($server, @nicks) = @_;
    return if (not exists $monitored{$server});
    my %notify = notify_nicks($server);
    my @remove = grep { delete $monitored{$server}{irc_lc($_)} and not $notify{irc_lc($_)} } @nicks;
    send_monitor($server, "-", @remove) if (@remove and server_connected($server));
}

sub monitor_timer_cb
{
    my ($data) = @_;
    foreach my $server (sort keys %buddies)
    {
        monitor_sync($server) if ($data eq "" or $data eq $server);
    }
    return weechat::WEECHAT_RC_OK;
}

# the /notify list of a server has changed: WeeChat has sent "MONITOR C" (that
# clears the whole MONITOR list, also our buddies): add them again
sub notify_option_cb
{
    my ($data, $option, $value) = @_;
    if ($option =~ /^irc\.server\.(.+)\.notify$/ and exists $buddies{$1})
    {
        delete $monitored{$1};
        weechat::hook_timer(2000, 0, 1, "monitor_timer_cb", $1);
    }
    return weechat::WEECHAT_RC_OK;
}

# ":server 730 me :nick1!user@host,nick2!user@host" (online)
# ":server 731 me :nick1,nick2" (offline)
# our buddies are removed from the message (WeeChat would display them), the
# other nicks (/notify of WeeChat, other scripts) are left in the message
sub monitor_modifier_cb
{
    my ($data, $modifier, $server, $string) = @_;
    return $string if ($string !~ /^(.*? (73[01]) \S+ :)(.*)$/);
    my ($start, $numeric, $list) = ($1, $2, $3);
    my %notify = notify_nicks($server);
    my @keep = ();
    my $changed = 0;
    foreach my $entry (split(/,/, $list))
    {
        my ($nick) = split(/!/, $entry, 2);
        my $buddy = buddy($server, $nick);
        if (not $buddy or not $monitored{$server}{irc_lc($nick)})
        {
            push(@keep, $entry);
            next;
        }
        $monitored{$server}{irc_lc($nick)} = 2;     # status received
        if ($numeric eq "730")
        {
            $buddy->{irc_nick} = $nick if (irc_lc($nick) eq irc_lc($buddy->{nick}));
            if ($buddy->{status} == $OFFLINE)
            {
                set_status($buddy, $ONLINE);
                $buddy->{refresh} = 1;      # /whois soon (away, network)
                $changed = 1;
            }
        }
        else
        {
            $changed = 1 if (set_status($buddy, $OFFLINE));
        }
        push(@keep, $entry) if ($notify{irc_lc($nick)});
    }
    redraw() if ($changed);
    return @keep ? $start . join(",", @keep) : "";
}

# ":server 734 me 100 nick1,nick2 :Monitor list is full": /whois for these nicks
sub monitor_full_modifier_cb
{
    my ($data, $modifier, $server, $string) = @_;
    if ($string =~ / 734 \S+ \S+ (\S+)/)
    {
        delete $monitored{$server}{irc_lc($_)} foreach (split(/,/, $1));
    }
    return $string;
}

# ---------------------------------------------------------------------------
# /whois with redirection: one buddy every "check.buddies" seconds (buddies
# watched with MONITOR only when they are online, for the away status)
# ---------------------------------------------------------------------------

sub interval_option
{
    my $value = $opt{$_[0]} // "0";
    return ($value =~ /^\d+$/) ? $value : 0;
}

sub setup_whois
{
    foreach my $name (keys %hooks)
    {
        weechat::unhook($hooks{$name});
    }
    %hooks = ();
    return if (($opt{"use.redirection"} // "on") ne "on");
    $hooks{"hsignal_whois"} = weechat::hook_hsignal("irc_redirection_${PRGNAME}_whois", "whois_result_cb", "");
    my $whois = interval_option("check.buddies");
    $hooks{"timer_whois"} = weechat::hook_timer($whois * 1000, 0, 0, "whois_timer_cb", "") if ($whois > 0);
}

sub redirect_timeout
{
    my $timeout = interval_option("callback.timeout");
    return ($timeout > 0) ? $timeout : 60;
}

# displayed again only after "timeout.message.interval" minutes (a slow server,
# for example on I2P or Tor, can have timeouts again and again)
sub show_timeout
{
    my ($server) = @_;
    my $interval = interval_option("timeout.message.interval");
    if ($timeout_shown{$server})
    {
        return if ($interval == 0 or time() - $timeout_shown{$server} < $interval * 60);
    }
    print_error("timeout for /whois on server $server (option callback.timeout: "
                . redirect_timeout() . "); late answers are used and not displayed"
                . ($interval ? " (next message in $interval minutes at the earliest,"
                   . " option timeout.message.interval)" : " (message displayed only once)"));
    $timeout_shown{$server} = time();
}

# numerics of a /whois answer
my @WHOIS_NUMERICS = qw(276 301 307 310 311 312 313 317 318 319 320 330 335 338 378 379 401 671);

# late answer of a /whois (after the timeout): use it, do not display it
sub late_whois_modifier_cb
{
    my ($data, $modifier, $server, $string) = @_;
    return $string if (not $late{$server} or not %{$late{$server}});
    my $parsed = parse_message($server, $string);
    my ($me, $nick) = split(/ /, $parsed->{"arguments"} // "");
    my $key = irc_lc($nick // "");
    my $entry = $late{$server}{$key};
    return $string if (not $entry);
    if (time() > $entry->[0])
    {
        delete $late{$server}{$key};
        return $string;
    }
    push(@{$entry->[1]}, $string);
    if (($parsed->{"command"} // "") eq "318")
    {
        delete $late{$server}{$key};
        my $buddy = buddy($server, $nick);
        apply_whois($server, $nick, $buddy, join("\n", @{$entry->[1]})) if ($buddy);
    }
    return "";
}

sub whois_timer_cb
{
    my @candidates = ();
    foreach my $server (sort keys %buddies)
    {
        next if (not server_connected($server));
        foreach my $key (sort keys %{$buddies{$server}})
        {
            my $buddy = $buddies{$server}{$key};
            # watched with MONITOR: a /whois is only needed when he is online
            # (or as long as the server has not sent his status, for example if
            # the nick was already in the MONITOR list of /notify)
            next if ($buddy->{status} == $OFFLINE and ($monitored{$server}{$key} // 0) == 2);
            push(@candidates, [$server, $buddy]);
        }
    }
    # only one /whois per server at the same time (slow servers): no new
    # /whois on a server as long as the last one has no answer
    my $now = time();
    @candidates = grep { not $pending{$_->[0]} or $now - $pending{$_->[0]}[1] > redirect_timeout() + 10 }
        @candidates;
    return weechat::WEECHAT_RC_OK if (not @candidates);
    # buddies with a change (join, part, new buddy) first, then all in turn
    my ($next) = grep { $_->[1]{refresh} } @candidates;
    if (not $next)
    {
        $whois_index = 0 if ($whois_index >= @candidates);
        $next = $candidates[$whois_index++];
    }
    my ($server, $buddy) = @$next;
    $buddy->{refresh} = 0;
    send_whois($server, $buddy->{irc_nick});
    return weechat::WEECHAT_RC_OK;
}

sub send_whois
{
    my ($server, $nick) = @_;
    $pending{$server} = [irc_lc($nick), time()];
    weechat::hook_hsignal_send("irc_redirect_command",
                               { "server" => $server, "pattern" => "whois", "signal" => $PRGNAME,
                                 "count" => "1", "string" => $nick, "timeout" => redirect_timeout(),
                                 "cmd_filter" => "" });
    weechat::hook_signal_send("irc_input_send", weechat::WEECHAT_HOOK_SIGNAL_STRING,
                              "$server;;2;;/whois $nick");
}

sub whois_result_cb
{
    my ($data, $signal, $hashtable) = @_;
    my $server = $hashtable->{"server"} // "";
    my $output = $hashtable->{"output"} // "";
    my $error = $hashtable->{"error"} // "";
    if ($debug)
    {
        weechat::print("", "$PRGNAME: $_ = " . ($hashtable->{$_} // "")) foreach (sort keys %$hashtable);
    }
    # the nick of the /whois: last word of the command ("/whois nick" or "/whois nick nick")
    my $nick = (split(/\s+/, $hashtable->{"command"} // ""))[-1] // "";
    $nick =~ s/^://;
    my $buddy = buddy($server, $nick);
    delete $pending{$server};
    if ($error ne "")
    {
        if ($error eq "timeout")
        {
            show_timeout($server);
            # the answer can still come: use it, but do not display it
            $late{$server}{irc_lc($nick)} = [time() + 300, []] if ($buddy);
        }
        return weechat::WEECHAT_RC_OK;
    }
    apply_whois($server, $nick, $buddy, $output) if ($buddy);
    return weechat::WEECHAT_RC_OK;
}

# status of a buddy from the lines of a /whois
sub apply_whois
{
    my ($server, $nick, $buddy, $output) = @_;
    my %whois = parse_whois($server, $output);
    my $changed = 0;
    if (not $whois{online} or $whois{bitlbee_offline})
    {
        $changed = set_status($buddy, $OFFLINE);
    }
    else
    {
        my $target = $buddy;
        if (($opt{"display.original.nick"} // "off") eq "on" and $whois{account} ne ""
            and irc_lc($whois{account}) ne irc_lc($nick) and buddy($server, $whois{account}))
        {
            # logged in as another buddy: status for that buddy, this nick is an alias
            $target = buddy($server, $whois{account});
            $changed = 1 if (set_status($buddy, $OFFLINE));
        }
        # only another case of the same nick (never a different nick from the server)
        $target->{irc_nick} = $whois{nick}
            if ($target == $buddy and irc_lc($whois{nick}) eq irc_lc($buddy->{nick}));
        $target->{channels} = $whois{channels};
        $changed = 1 if (set_status($target, $whois{away} ? $AWAY : $ONLINE));
        my $service = (($opt{"display.social.net"} // "on") eq "on") ? $whois{service} : "";
        if ($target->{service} ne $service)
        {
            $target->{service} = $service;
            $changed = 1;
        }
    }
    redraw() if ($changed);
    return weechat::WEECHAT_RC_OK;
}

# read the lines of a /whois
sub parse_whois
{
    my ($server, $output) = @_;
    my %whois = ("online" => 0, "away" => 0, "nick" => "", "channels" => "", "account" => "",
                 "service" => "", "bitlbee_offline" => 0);
    my @channels = ();
    my $prefixes = weechat::info_get("irc_server_isupport_value", "$server,PREFIX") // "";
    $prefixes = ($prefixes =~ /^\([^)]*\)(.+)$/) ? $1 : "~&@%+";
    my $chantypes = weechat::info_get("irc_server_isupport_value", "$server,CHANTYPES") // "";
    $chantypes = "#&" if ($chantypes eq "");
    foreach my $line (split(/\n/, $output))
    {
        my $parsed = parse_message($server, $line);
        my $command = $parsed->{"command"} // "";
        my ($params, $text) = split(/ :/, $parsed->{"arguments"} // "", 2);
        my @args = split(/ /, $params // "");
        $text //= "";
        if ($command eq "311")
        {
            $whois{online} = 1;
            $whois{nick} = $args[1] // "";
        }
        elsif ($command eq "301")
        {
            $whois{away} = 1;
            $whois{bitlbee_offline} = 1 if ($text =~ /^(User is offline|Offline)$/);
        }
        elsif ($command eq "319")
        {
            foreach my $channel (split(/ /, $text))
            {
                # remove prefixes (@, +, ~, ...), but not the first character of the channel
                while (length($channel) > 1 and index($prefixes, substr($channel, 0, 1)) >= 0
                       and index($prefixes . $chantypes, substr($channel, 1, 1)) >= 0)
                {
                    $channel = substr($channel, 1);
                }
                push(@channels, $channel);
            }
        }
        elsif ($command eq "330")
        {
            $whois{account} = $args[2] // "";
        }
        elsif ($command eq "312")
        {
            # bitlbee: "312 me nick server :jabber network"
            if ($text =~ /^(msn|jabber|yahoo)\b/)
            {
                $whois{service} = $1;
                $whois{service} = "facebook" if ($1 eq "jabber" and $output =~ /chat\.facebook\.com/);
            }
        }
    }
    # only printed with /buddylist list: no control characters (colors), limited
    $whois{channels} = substr(join(" ", unique(grep { !/[\x00-\x1f\x7f]/ } @channels)), 0, 500);
    return %whois;
}

# ---------------------------------------------------------------------------
# command, completion
# ---------------------------------------------------------------------------

sub command_cb
{
    my ($data, $buffer, $args) = @_;
    my @argv = split(/\s+/, $args // "");
    shift(@argv) if (@argv and $argv[0] eq "");
    my $cmd = lc(shift(@argv) // "");

    if ($cmd eq "list")
    {
        buddylist_print();
        return weechat::WEECHAT_RC_OK;
    }
    if ($cmd ne "add" and $cmd ne "del")
    {
        weechat::command("", "/help $PRGNAME");
        return weechat::WEECHAT_RC_OK;
    }
    my $server = weechat::buffer_get_string($buffer, "localvar_server");
    if (@argv >= 2 and $argv[0] eq "-server")
    {
        shift(@argv);
        $server = shift(@argv);
    }
    if (not defined $server or $server eq "")
    {
        print_error("no server: use this command in an IRC buffer or with \"-server <name>\"");
        return weechat::WEECHAT_RC_ERROR;
    }
    if (not @argv)
    {
        print_error("missing nick: /$PRGNAME $cmd [-server <server>] <nick> [<nick>...]");
        return weechat::WEECHAT_RC_ERROR;
    }
    my $changed = 0;
    foreach my $nick (@argv)
    {
        if ($cmd eq "add")
        {
            if (not valid_nick($nick))
            {
                print_error("invalid nick: \"$nick\"");
            }
            elsif (add_buddy($server, $nick))
            {
                weechat::print("", "$PRGNAME: buddy \"$nick\" added (server: $server)");
                monitor_add($server, $nick);
                $changed = 1;
            }
            else
            {
                print_error("\"$nick\" is already in the buddylist (server: $server)");
            }
        }
        else
        {
            if (del_buddy($server, $nick))
            {
                weechat::print("", "$PRGNAME: buddy \"$nick\" removed (server: $server)");
                monitor_remove($server, $nick);
                $changed = 1;
            }
            else
            {
                print_error("\"$nick\" is not in the buddylist (server: $server)");
            }
        }
    }
    if ($changed)
    {
        buddylist_save();
        update_bar_visibility();
        redraw();
    }
    return weechat::WEECHAT_RC_OK;
}

sub buddylist_print
{
    weechat::print("", "$PRGNAME: " . weechat::color("green") . "server" . weechat::color("reset")
                   . "." . weechat::color("lightgreen") . "nick" . weechat::color("reset")
                   . " (status) channels:");
    if (not %buddies)
    {
        weechat::print("", "  (no buddies)");
        return;
    }
    foreach my $server (sort keys %buddies)
    {
        foreach my $key (sort keys %{$buddies{$server}})
        {
            my $buddy = $buddies{$server}{$key};
            my $status = $STATUS_NAME{$buddy->{status}};
            weechat::print("", "  " . weechat::color("green") . $server . weechat::color("reset")
                           . "." . weechat::color("lightgreen") . $buddy->{nick}
                           . weechat::color("reset")
                           . ($buddy->{service} ne "" ? " ($buddy->{service})" : "")
                           . " (" . color_option("color.$status") . $status
                           . weechat::color("reset") . ")"
                           . ($buddy->{channels} ne "" ? " $buddy->{channels}" : ""));
        }
    }
}

sub completion_cb
{
    my ($data, $completion_item, $buffer, $completion) = @_;
    my $server = weechat::buffer_get_string($buffer, "localvar_server");
    # "/buddylist del -server <server> ...": buddies of that server
    my $args = weechat::completion_get_string($completion, "args") // "";
    $server = $1 if ($args =~ /(?:^|\s)-server\s+(\S+)\s/);
    if ($server ne "" and exists $buddies{$server})
    {
        foreach my $buddy (values %{$buddies{$server}})
        {
            weechat::completion_list_add($completion, $buddy->{nick}, 1,
                                         weechat::WEECHAT_LIST_POS_SORT);
        }
    }
    return weechat::WEECHAT_RC_OK;
}

# ---------------------------------------------------------------------------
# mouse and cursor
# ---------------------------------------------------------------------------

sub focus_cb
{
    my ($data, $info) = @_;
    return {} if (($info->{"_bar_item_name"} // "") ne $PRGNAME);
    my $line = $info->{"_bar_item_line"} // -1;
    return {} if ($line !~ /^\d+$/);
    foreach my $entry (@focus)
    {
        next if ($entry->{line} != $line);
        return { "server" => $entry->{server}, "nick" => $entry->{nick},
                 "status" => $entry->{status} };
    }
    return {};
}

sub mouse_cb
{
    my ($data, $signal, $hash) = @_;
    my $from = $hash->{"_bar_item_name"} // "";
    my $to = $hash->{"_bar_item_name2"} // "";
    my $server = $hash->{"server"} // "";
    my $nick = $hash->{"nick"} // "";
    if ($from eq $PRGNAME and $to eq $PRGNAME)
    {
        # click on a buddy: open a query
        if ($server ne "" and $nick ne "")
        {
            weechat::command("", "/query -server $server $nick");
        }
    }
    elsif ($from eq $PRGNAME)
    {
        # drag a buddy out of the bar: remove him
        if ($server ne "" and $nick ne "" and del_buddy($server, $nick))
        {
            monitor_remove($server, $nick);
            buddylist_save();
            update_bar_visibility();
            redraw();
        }
    }
    elsif ($to eq $PRGNAME)
    {
        # drop a nick from the chat area or the nicklist on the bar: add him
        $server = $hash->{"_buffer_localvar_server"} // "";
        my $new = $hash->{"_chat_line_nick"} // "";
        $new = $hash->{"nick"} // "" if ($new eq "");
        if ($server ne "" and valid_nick($new) and add_buddy($server, $new))
        {
            monitor_add($server, $new);
            buddylist_save();
            update_bar_visibility();
            redraw();
        }
    }
    return weechat::WEECHAT_RC_OK;
}

sub cursor_cb
{
    my ($data, $signal, $hash) = @_;
    my $server = $hash->{"server"} // "";
    my $nick = $hash->{"nick"} // "";
    if ($server ne "" and $nick ne "")
    {
        my $key = $hash->{"_key"} // "";
        if ($key eq "q")
        {
            weechat::command("", "/query -server $server $nick");
        }
        elsif ($key eq "w")
        {
            my $buffer = weechat::buffer_search("irc", "server.$server");
            weechat::command($buffer, "/whois $nick");
        }
    }
    weechat::command("", "/cursor stop");
    return weechat::WEECHAT_RC_OK;
}

# ---------------------------------------------------------------------------
# init and shutdown
# ---------------------------------------------------------------------------

sub shutdown_cb
{
    monitor_remove($_, keys %{$monitored{$_}}) foreach (keys %monitored);
    my $bar = weechat::bar_search($PRGNAME);
    weechat::bar_set($bar, "hidden", "on") if ($bar ne "");
    weechat::key_unbind("mouse", $_) foreach (keys %MOUSE_KEYS);
    weechat::key_unbind("cursor", $_) foreach (keys %CURSOR_KEYS);
    return weechat::WEECHAT_RC_OK;
}

my $HELP = <<"END_HELP";
 add: add nicks to the buddylist (on the server of the current buffer, or on
      the server given with -server)
 del: remove nicks from the buddylist
list: display all buddies with their status (and the channels from the last
      /whois)
Without arguments, this help is displayed.

The buddylist is saved in the file of option "buddylist" (one line per
buddy: server.nick).

Status of the buddies:
  - MONITOR (IRCv3, option "use.monitor"): the server tells at once when a
    buddy comes online or goes offline (/notify of WeeChat is not affected)
  - away-notify (IRCv3): away/back of buddies in your channels at once
  - /whois: one buddy every "check.buddies" seconds (with MONITOR only
    online buddies, for the away status of buddies in none of your channels)
  - joins, quits and nick changes, and the nicklists of your channels
  With option "use.redirection" off, there is no /whois: then the away
  status comes from the away check of WeeChat
  (option irc.server_default.away_check).

Display:
  nick in color of option color.online, color.away or color.offline;
  online, but in none of your channels: color of option buddy.on.server.color
  behind the nick: numbers of the buffers where the buddy is ("Q:" = query,
  options show.query and color.number)
  all options: /fset $PRGNAME

Mouse:
  click on a buddy: open a query
  drag a nick from the nicklist on the bar: add him
  drag a line from the chat area on the bar: add the nick who wrote it
  drag a buddy from the bar to another area: remove him
Cursor mode (/cursor), on a buddy:
  q: open a query
  w: /whois

Examples:
  add buddies on the server of the current buffer:
    /$PRGNAME add nils_2 FlashCode
  add a buddy on another server:
    /$PRGNAME add -server libera nils_2
  remove a buddy:
    /$PRGNAME del nils_2
  display the bar at the top:
    /set weechat.bar.$PRGNAME.position top
  use the item in the status bar instead of an own bar:
    /set plugins.var.perl.$PRGNAME.hide.bar always
    /eval /set weechat.bar.status.items "\${weechat.bar.status.items},$PRGNAME"
END_HELP

if (weechat::register($PRGNAME, "Nils Görs <weechatter\@arcor.de>", $VERSION, "GPL3",
                      $DESCRIPTION, "shutdown_cb", ""))
{
    my $weechat_version = weechat::info_get("version_number", "") || 0;
    if ($weechat_version < 0x02090000)
    {
        print_error("WeeChat >= 2.9 is required");
        weechat::command("", "/wait 1ms /perl unload $PRGNAME");
    }
    else
    {
        init_options();
        buddylist_read();
        weechat::bar_item_new($PRGNAME, "build_buddylist_cb", "");
        create_bar();

        weechat::hook_command($PRGNAME, $DESCRIPTION,
                              "add|del [-server <server>] <nick> [<nick>...] || list",
                              $HELP,
                              "add -server %(irc_servers) %(nicks)|%*"
                              . " || add %(nicks)|%*"
                              . " || del -server %(irc_servers) %(perl_buddylist)|%*"
                              . " || del %(perl_buddylist)|%*"
                              . " || list",
                              "command_cb", "");
        weechat::hook_completion("perl_buddylist", "buddies of the current server",
                                 "completion_cb", "");

        weechat::hook_signal("*,irc_in2_join", "irc_join_cb", "");
        weechat::hook_signal("*,irc_in2_part", "irc_part_cb", "");
        weechat::hook_signal("*,irc_in2_kick", "irc_part_cb", "");
        weechat::hook_signal("*,irc_in2_quit", "irc_quit_cb", "");
        weechat::hook_signal("*,irc_in2_nick", "irc_nick_cb", "");
        weechat::hook_signal("*,irc_in2_352", "irc_352_cb", "");
        weechat::hook_signal("*,irc_in2_away", "irc_away_cb", "");
        weechat::hook_signal("nicklist_nick_added", "nicklist_cb", "");
        weechat::hook_signal("nicklist_nick_removed", "nicklist_cb", "");
        weechat::hook_signal("nicklist_nick_changed", "nicklist_cb", "");
        weechat::hook_signal("irc_server_connected", "server_connected_cb", "");
        weechat::hook_signal("irc_server_disconnected", "server_disconnected_cb", "");
        foreach my $signal ("buffer_opened", "buffer_closed", "buffer_moved", "buffer_merged",
                            "buffer_unmerged", "buffer_renamed")
        {
            weechat::hook_signal($signal, "buffer_changed_cb", "");
        }
        weechat::hook_signal("upgrade_ended", "upgrade_ended_cb", "");
        weechat::hook_config("plugins.var.perl.$PRGNAME.*", "config_cb", "");

        weechat::hook_focus($PRGNAME, "focus_cb", "");
        weechat::hook_hsignal("buddylist_mouse", "mouse_cb", "");
        weechat::hook_hsignal("buddylist_cursor", "cursor_cb", "");
        weechat::key_bind("mouse", \%MOUSE_KEYS);
        weechat::key_bind("cursor", \%CURSOR_KEYS);

        weechat::hook_modifier("irc_in2_730", "monitor_modifier_cb", "");
        weechat::hook_modifier("irc_in2_731", "monitor_modifier_cb", "");
        weechat::hook_modifier("irc_in2_734", "monitor_full_modifier_cb", "");
        weechat::hook_modifier("irc_in2_$_", "late_whois_modifier_cb", "") foreach (@WHOIS_NUMERICS);
        weechat::hook_config("irc.server.*.notify", "notify_option_cb", "");
        # MONITOR now, and again every 10 minutes (the list can also be cleared
        # in other ways, for example by /reload of irc.conf)
        weechat::hook_timer(1000, 0, 1, "monitor_timer_cb", "");
        weechat::hook_timer(600 * 1000, 0, 0, "monitor_timer_cb", "");

        setup_whois();
        update_bar_visibility();
    }
}
