# SPDX-FileCopyrightText: 2015-2016 wowaname
# SPDX-FileCopyrightText: 2018-2026 nils_2 <weechatter@arcor.de>
#
# SPDX-License-Identifier: CC0-1.0
#
# bastion.pl - IRC defense suite for WeeChat
#
# Original script "antifuck.pl": wowaname (v1.0-v1.1, 2015-2016)
#                                basic spam/notice blocking
# Everything since v1.2:         nils_2
#
# History:
#   v1.0-v1.1 (2015-2016) Basic spam/notice blocks (wowaname).
#   v1.2  (2018-2026)     Badwords, mass-highlight protection, CTCP dampening,
#                         whitelist, rate limiting, panic mode, SQLite backend
#                         with RAM fallback. Renamed from 'antifuck' to 'bastion'.
#                         Single-user cycle-spam (join/part) protection.
#                         Cleanup: exact-match whitelist, real nick-membership
#                         check for mass-highlight, IRCv3 message-tag support,
#                         JOINs are no longer dropped (keeps nicklist in sync),
#                         panic mode with cooldown and auto-release, periodic
#                         state pruning, auto_kick for all offence types,
#                         SQLite handle closed on unload, all text in English.
#                         Reconnect-flood redirect: users who rejoin over and over
#                         (flaky connection) are kicked and ban-forwarded to a help
#                         channel (e.g. #fix_your_connection) instead of being
#                         blacklisted. Panic mode is off by default.
#                         Netsplit-aware: users who left through a netsplit are
#                         recognised on return and ignored by panic mode and the
#                         cycle check (option split_grace).
#                         Tab completion for '/bastion unban'.
#                         - Blacklist follows nick changes; optional blacklisting
#                           by host (track_nick_changes, blacklist_by_host).
#                         - Whitelist by hostmask / services account, optional
#                           strict mode against nick impersonation
#                           (whitelist_masks, whitelist_accounts, whitelist_strict).
#                         - Operator check before kick/ban/mode, no false
#                           "redirected" reports (check_ops).
#                         - Repeated-message detection (max_repeats, repeat_*).
#                         - NOTICE filtering (notice_policy, max_notices).
#                         - Nick-change flood detection (max_nick_changes,
#                           nick_window).
#                         - Badword normalisation: leetspeak, unicode look-alikes,
#                           zero-width characters, separators (badwords_mode).
#                         /bastion list shows blacklist entries with remaining time;
#                         /bastion unban accepts entry numbers from that list.
#                         trusted_prefixes: users with a channel status (default
#                         founder/admin/op/halfop) are never filtered in that channel.
#                         - Own configuration file bastion.conf (/set bastion.*,
#                           /fset bastion, /reload bastion). Old settings from
#                           plugins.var.perl.bastion.* are imported once.
#                         - Global repeat detection across many nicks (botnets),
#                           nick-clone detection (guest1, guest2, ...).
#                         - URL limit, URL blocklist, channel advertising filter.
#                         - INVITE filtering (invite_policy).
#                         - Badwords/URL checks also for PART and QUIT reasons,
#                           invites, nicks and realnames (badwords_scope);
#                           regex badwords (badwords_regex).
#                         - Escalating blacklist durations for repeat offenders.
#                         - Channel-wide message-flood panic mode.
#                         - Probation for newly joined / unregistered users.
#                         - CAPS, message-length and zalgo (combining marks) limits.
#                         - DCC blocking.
#                         - New commands: /bastion ban, badword, whitelist.
#                         - Incident history with date and time; size and optional
#                           persistence configurable (history_size, history_persistent),
#                           /bastion history [count|clear].
#                         - Fixes: STATUSMSG targets (@#channel) are treated as
#                           channel messages; the "trusted recently" exemption now
#                           also checks the host (no nick takeover); rate-limit and
#                           repeat counters follow nick changes.
#                         - Fixes: manual host bans (/bastion ban @host) work without
#                           blacklist_by_host; own nick is never filtered (echo-message,
#                           bouncers); fake CTCP-reply notices no longer bypass the
#                           blacklist; probation_unregistered works on its own; bouncer
#                           playback / chathistory is not counted as flood; panic mode
#                           leaves an existing +m alone; panic mode and forward-bans are
#                           released on unload; probation follows nick changes; the
#                           nick->host link of host bans is stored in SQLite;
#                           max_ctcp 0 = no limit; badwords in "normal" mode handle
#                           non-ASCII letters; optional whole-word badwords
#                           (badwords_whole_words, "word*" for prefixes).
#
# NOTE: WeeChat modifiers only change what *you* see. Dropped messages are
# hidden locally; they are not removed from the channel for anyone else.
# Only kick (auto_kick), forward-bans and +m (panic mode) act on the channel,
# and all of them need channel operator privileges.

use strict;
use warnings;

my $PRGNAME     = 'bastion';
my $AUTHOR      = 'nils_2';    # based on antifuck.pl by wowaname
my $VERSION     = '1.2';
my $LICENSE     = 'CC0-1.0';
my $DESCRIPTION = 'IRC defense suite against spam, floods, badwords, repeats, link spam and cycle-spam';

weechat::register($PRGNAME, $AUTHOR, $VERSION, $LICENSE, $DESCRIPTION, 'shutdown_cb', '');

# ------------------------------------------------------------------------------
# State
# ------------------------------------------------------------------------------

my %blacklist;       # key => expiry (unix time); nick keys "server_nick", host keys "server_@host"
my %offences;        # key => [count, last offence time] (for escalating durations)
my %nick_host;       # nick key => host key (only filled when blacklist_by_host is on)
my %msg_times;       # "user_key|target"        => [timestamps]
my %notice_times;    # "user_key|target"        => [timestamps]
my %repeat_times;    # "user_key|fingerprint"   => [timestamps]
my %invite_times;    # "user_key|"              => [timestamps]
my %ctcp_times;      # user_key                 => [timestamps]
my %nick_times;      # "server_user@host"       => [timestamps] (nick changes)
my %join_times;      # "user_key|channel"       => [timestamps]
my %channel_joins;   # "server_channel"         => [timestamps]
my %channel_msgs;    # "server_channel"         => [timestamps] (message-flood panic)
my %global_repeat;   # "server|fingerprint"     => { nick => time } (same text from many nicks)
my %clone_nicks;     # "server_channel|skeleton"=> { nick => time } (guest1, guest2, ...)
my %first_seen;      # "server_channel_nick"    => time we saw him join (probation)
my %panic_active;    # "server_channel"         => "server,channel" while our +m is set
my %split_nicks;     # "server_nick"            => time of a netsplit QUIT
my %forwarded;       # "server_channel|mask"    => "server,channel,mask" while a forward-ban is active
my %batches;         # "server|batch-ref"       => [type, time] (IRCv3 BATCH, to recognise history playback)
my %trusted_seen;    # "server_channel_nick"    => { t => time, host => user@host } of his last trusted status
my %ops_warned;      # "server_channel"         => time of the last "no ops" warning
my %bw_cache;        # normalised badword list cache
my ($re_src, $re_obj, $re_warned);   # compiled badwords_regex cache
my @list_snapshot;   # entries shown by the last "/bastion list": [key, server, label]
my @incident_history;
my ($history_appended, $history_warned, $history_ready) = (0, 0, 0);   # incident history file bookkeeping
my $TRUSTED_MEMORY   = 3600;   # seconds a trusted user stays exempt from join checks after we last saw his status
my $REPLAY_AGE       = 120;    # lines with a server-time tag older than this are history playback, not live traffic

my $HAS_SQLITE = eval { require DBI; require DBD::SQLite; 1; };
my $HAS_NORM   = eval { require Unicode::Normalize; 1; };
require Time::Local;
my $dbh;

# ------------------------------------------------------------------------------
# Options (stored in bastion.conf, section.option)
# ------------------------------------------------------------------------------

my @SECTIONS = qw(content flood join probation trust identity punishment storage);
my @OPT_DEFS;       # [section, name, type, default, min, max, check, description]
my (%opt_ptr, %opt_type, %opt_default);

sub def { push @OPT_DEFS, [@_]; return; }
my $BIG = 1000000;

# ---- content -----------------------------------------------------------------
def('content', 'badwords', 'string', 'bitcoin,free-nudes,casino,arschloch,bastard', 0, 0, '',
    'Comma-separated list of banned words/phrases. Matching messages are hidden and the sender is blacklisted (locally). With badwords_whole_words on, end an entry with * to also match longer words (bitcoin* matches bitcoins). Avoid short or technical words (e.g. crypto also hits cryptography and crypto_hash).');
def('content', 'badwords_whole_words', 'boolean', 'off', 0, 0, '',
    'Match badwords only as whole words [on/off]: crypto then no longer matches cryptography or crypto_hash. Use "word*" for word beginnings. Ignored in badwords_mode strict, which has no word borders.');
def('content', 'badwords_regex', 'string', '', 0, 0, 'regex',
    'One optional regular expression (case-insensitive, Perl syntax) that counts like a banned word, e.g. free\\s*\\w+\\s*coins?  Use | for alternatives. Empty = disabled.');
def('content', 'badwords_mode', 'string', 'normalized', 0, 0, 'enum:normal,normalized,strict',
    'How badwords are compared [normal|normalized|strict]. normal: plain case-insensitive substring. normalized: also undoes leetspeak (b1tc0in), unicode look-alikes, zero-width characters, accents and repeated letters. strict: additionally ignores all separators (b.i.t c o i n) - catches more, but can produce false positives across word borders.');
def('content', 'badwords_scope', 'string', 'message,part,quit,invite', 0, 0, 'scope',
    'Where badwords and badwords_regex are applied. Comma-separated list of: message (channel/private messages and notices), part (PART reasons), quit (QUIT reasons), invite (invited channel name), nick (nicks on JOIN and NICK), realname (realname on JOIN, needs extended-join). Reasons of offenders are replaced by a placeholder, the PART/QUIT lines themselves are never dropped.');
def('content', 'max_highlights', 'integer', '4', 0, $BIG, '',
    'Maximum number of nicks from the channel that one message may mention before it counts as mass-highlight spam (0 = disabled).');
def('content', 'max_urls', 'integer', '0', 0, $BIG, '',
    'Maximum number of links (http://, https://, www.) in one message. More counts as link spam (0 = disabled, recommended: 3).');
def('content', 'url_blocklist', 'string', '', 0, 0, '',
    'Comma-separated domains (or domain/path) whose links are never allowed, e.g. discord.gg,discord.com/invite,bit.ly,tinyurl.com. Subdomains match too. Also checked in PART/QUIT reasons and invites. Empty = disabled.');
def('content', 'block_channel_ads', 'boolean', 'off', 0, 0, '',
    'Treat messages like "join #somechannel" / "visit #somechannel" as channel advertising [on/off]. Can hit legitimate recommendations, so use it with care.');
def('content', 'max_channel_mentions', 'integer', '0', 0, $BIG, '',
    'Maximum number of different #channels mentioned in one message (0 = disabled, recommended: 2).');
def('content', 'max_caps_ratio', 'integer', '0', 0, 100, '',
    'Percentage of capital letters (of all letters) at which a message counts as shouting (0 = disabled, recommended: 80). Only messages with at least caps_min_length letters are checked.');
def('content', 'caps_min_length', 'integer', '15', 1, $BIG, '',
    'Minimum number of letters a message needs before max_caps_ratio is applied.');
def('content', 'max_msg_length', 'integer', '0', 0, 100000, '',
    'Maximum message length in characters (0 = disabled, recommended: 400). An IRC line is limited to 512 bytes including the sender prefix, so values above about 450 never trigger.');
def('content', 'max_combining_run', 'integer', '0', 0, $BIG, '',
    'Maximum number of combining marks stacked on one character before a message counts as zalgo text (0 = disabled, recommended: 6). Normal text in any script stays far below that.');

# ---- flood -------------------------------------------------------------------
def('flood', 'user_rate_limit', 'integer', '4', 0, $BIG, '',
    'Maximum messages per user and target within 5 seconds before the user is throttled and blacklisted (0 = disabled).');
def('flood', 'max_repeats', 'integer', '3', 0, $BIG, '',
    'How often the same message (ignoring case, digits, punctuation and stretched letters) may be sent within repeat_window seconds. The next repeat blacklists the sender (0 = disabled).');
def('flood', 'repeat_window', 'integer', '60', 1, $BIG, '',
    'Time window in seconds for max_repeats.');
def('flood', 'repeat_min_length', 'integer', '8', 0, $BIG, '',
    'Messages with fewer letters than this are ignored by the repeat checks, so short replies like "ok" or "lol" never count.');
def('flood', 'max_global_repeats', 'integer', '0', 0, $BIG, '',
    'Botnet protection: how many DIFFERENT nicks may send the same message (same fingerprint as max_repeats) within global_repeat_window seconds. The sender that exceeds it and all earlier senders of that text are blacklisted (0 = disabled, recommended: 5).');
def('flood', 'global_repeat_window', 'integer', '60', 1, $BIG, '',
    'Time window in seconds for max_global_repeats.');
def('flood', 'notice_policy', 'string', 'filter', 0, 0, 'enum:off,filter,block',
    'What to do with NOTICEs from non-whitelisted users [off|filter|block]. off: do nothing. filter: apply the usual filters (rate limit via max_notices, repeats, highlights, badwords, links). block: hide every such notice (channel and private). Server notices and CTCP replies are never touched.');
def('flood', 'max_notices', 'integer', '2', 0, $BIG, '',
    'Maximum NOTICEs per user and target within 5 seconds before the user is blacklisted (only used when notice_policy is filter).');
def('flood', 'max_ctcp', 'integer', '2', 0, $BIG, '',
    'Maximum non-ACTION CTCP requests and CTCP replies per user within 5 seconds. Extra ones are silently hidden (0 = no limit).');
def('flood', 'block_dcc', 'boolean', 'off', 0, 0, '',
    'Hide all DCC requests (DCC CHAT/SEND) from non-whitelisted users [on/off].');
def('flood', 'invite_policy', 'string', 'filter', 0, 0, 'enum:off,filter,block',
    'What to do with INVITEs from non-whitelisted users [off|filter|block]. filter: more than max_invites within invite_window seconds blacklist the sender; badwords and blocked links in the channel name are checked. block: hide every such invite.');
def('flood', 'max_invites', 'integer', '2', 0, $BIG, '',
    'Maximum INVITEs per user within invite_window seconds (only used when invite_policy is filter).');
def('flood', 'invite_window', 'integer', '60', 1, $BIG, '',
    'Time window in seconds for max_invites.');

# ---- join / nick behaviour ---------------------------------------------------
def('join', 'max_cycles', 'integer', '3', 0, $BIG, '',
    'Maximum joins of one user in one channel within cycle_window seconds before the user is kicked and redirected to forward_channel (or blacklisted if forward_channel is empty).');
def('join', 'cycle_window', 'integer', '60', 1, $BIG, '',
    'Time window in seconds for max_cycles. Flaky connections usually reconnect every 20-60s, so 60 is a good default.');
def('join', 'split_grace', 'integer', '900', 0, $BIG, '',
    'Seconds after a netsplit QUIT during which a returning user is ignored by panic mode and the cycle check. 0 = disable netsplit handling.');
def('join', 'max_nick_changes', 'integer', '4', 0, $BIG, '',
    'Maximum nick changes of one user@host within nick_window seconds before the user is blacklisted (0 = disabled). NICK lines are never hidden, so the nicklist stays correct.');
def('join', 'nick_window', 'integer', '30', 1, $BIG, '',
    'Time window in seconds for max_nick_changes.');
def('join', 'max_nick_clones', 'integer', '0', 0, $BIG, '',
    'Clone-bot protection: how many different nicks with the same letters (guest1, guest22, Guest_3 ...) may join one channel within clone_window seconds. The joiner that exceeds it and the earlier clones are blacklisted (0 = disabled, recommended: 5).');
def('join', 'clone_window', 'integer', '60', 1, $BIG, '',
    'Time window in seconds for max_nick_clones.');
def('join', 'panic_threshold', 'integer', '0', 0, $BIG, '',
    'Number of joins within 3 seconds in one channel that triggers panic mode (+m). 0 = disabled (recommended: netsplit recoveries look like join bursts).');
def('join', 'panic_duration', 'integer', '120', 0, $BIG, '',
    'Seconds after which panic mode is released again (-m). It is also released when the script is unloaded. 0 = never release automatically (also not on unload).');
def('join', 'msg_panic_threshold', 'integer', '0', 0, $BIG, '',
    'Number of messages from non-whitelisted users within msg_panic_window seconds in one channel that triggers panic mode (+m), also when they come from many different nicks. 0 = disabled (depends on how busy your channels are, try 30).');
def('join', 'msg_panic_window', 'integer', '5', 1, $BIG, '',
    'Time window in seconds for msg_panic_threshold.');
def('join', 'forward_channel', 'string', '#fix_your_connection', 0, 0, '',
    'Help channel that reconnect-flooding users are redirected to via a forward-ban (mask$#channel, solanum/charybdis). Empty = disable redirecting.');
def('join', 'forward_duration', 'integer', '600', 0, $BIG, '',
    'Seconds before the forward-ban is removed again (-b). Active forward-bans are also removed when the script is unloaded. 0 = never remove automatically (also not on unload).');

# ---- probation ---------------------------------------------------------------
def('probation', 'probation_time', 'integer', '0', 0, $BIG, '',
    'Seconds after joining a channel (as seen by this client) during which a user counts as new and is held to stricter rules (0 = disabled, recommended: 600).');
def('probation', 'probation_strict_limits', 'boolean', 'on', 0, 0, '',
    'During probation, user_rate_limit and max_repeats are halved [on/off].');
def('probation', 'probation_block_urls', 'boolean', 'off', 0, 0, '',
    'During probation, any link (http://, https://, www.) counts as spam [on/off].');
def('probation', 'probation_unregistered', 'boolean', 'off', 0, 0, '',
    'Users without a services account are always on probation, also when probation_time is 0. Needs the IRCv3 capabilities account-tag, account-notify or extended-join, otherwise everybody looks unregistered [on/off].');

# ---- trust -------------------------------------------------------------------
def('trust', 'whitelist_nicks', 'string', 'chanserv,nickserv,flashcode,nils_2', 0, 0, '',
    'Comma-separated trusted nicks (case-insensitive) excluded from all filters. WARNING: a nick alone can be impersonated while the real user is offline - combine with whitelist_strict, or prefer whitelist_masks / whitelist_accounts.');
def('trust', 'whitelist_masks', 'string', 'chanserv!*@services.*,nickserv!*@services.*', 0, 0, '',
    'Comma-separated hostmask patterns nick!user@host (wildcards * and ?, case-insensitive) excluded from all filters, e.g. *!*@libera/staff/*');
def('trust', 'whitelist_accounts', 'string', '', 0, 0, '',
    'Comma-separated services accounts excluded from all filters. Needs the IRCv3 capabilities account-tag, account-notify or extended-join (see /set irc.server_default.capabilities).');
def('trust', 'whitelist_strict', 'boolean', 'off', 0, 0, '',
    'If on, a nick listed in whitelist_nicks is only trusted while it is logged in to an account with the same name (needs account-notify/extended-join/account-tag) [on/off].');
def('trust', 'trusted_prefixes', 'string', '~&@%', 0, 0, '',
    'Channel statuses that are never filtered in that channel, as prefix symbols or mode letters: ~ or q (founder), & or a (admin), @ or o (op), % or h (halfop), + or v (voice). Default ~&@% = founder, admin, op and halfop. Empty = disabled. Status is read from the live nicklist, so it only applies in channels, not in private messages. For reconnect checks (a user who just rejoined has no status yet) a user stays exempt for one hour after Bastion last saw his status - but only from the same host.');

# ---- identity ----------------------------------------------------------------
def('identity', 'track_nick_changes', 'boolean', 'on', 0, 0, '',
    'If a user changes his nick, move his blacklist entry, offence count and rate-limit/repeat counters to the new nick so a /nick does not undo them [on/off].');
def('identity', 'blacklist_by_host', 'boolean', 'off', 0, 0, '',
    'Also blacklist the host of an offender automatically, so a new nick or reconnect from the same host stays hidden. Everyone behind the same host (NAT, shell, bouncer) is affected too, so keep this off unless you need it [on/off]. Host bans set by hand with /bastion ban @host always apply.');

# ---- punishment --------------------------------------------------------------
def('punishment', 'duration_flood', 'integer', '600', 1, 31536000, '',
    'Base blacklist time in seconds for message/notice/invite floods, shouting and oversized messages.');
def('punishment', 'duration_repeat', 'integer', '1800', 1, 31536000, '',
    'Base blacklist time in seconds for repeated messages, botnet repeats, link spam and channel advertising.');
def('punishment', 'duration_content', 'integer', '3600', 1, 31536000, '',
    'Base blacklist time in seconds for badwords, mass-highlights and zalgo text.');
def('punishment', 'duration_cycle', 'integer', '3600', 1, 31536000, '',
    'Base blacklist time in seconds for join/part cycling (when no forward_channel is set) and nick clones.');
def('punishment', 'duration_nick', 'integer', '1800', 1, 31536000, '',
    'Base blacklist time in seconds for nick-change floods.');
def('punishment', 'escalation', 'boolean', 'on', 0, 0, '',
    'Repeat offenders get doubled blacklist times: base, 2x, 4x, 8x ... up to escalation_max [on/off].');
def('punishment', 'escalation_max', 'integer', '86400', 0, 31536000, '',
    'Upper limit in seconds for an escalated blacklist time (0 = no limit).');
def('punishment', 'escalation_decay', 'integer', '86400', 0, 31536000, '',
    'Seconds without a new offence after which a user starts again at the base time (0 = never).');
def('punishment', 'auto_kick', 'boolean', 'off', 0, 0, '',
    'Kick offenders from the channel. Requires channel operator privileges [on/off].');
def('punishment', 'check_ops', 'boolean', 'on', 0, 0, '',
    'Check for channel operator status before kicking, banning or setting modes. Without ops the action is skipped and a warning is shown instead of reporting a fake success [on/off].');

# ---- storage -----------------------------------------------------------------
def('storage', 'history_size', 'integer', '20', 1, 10000, '',
    'How many incidents /bastion history keeps (the oldest ones are dropped).');
def('storage', 'history_persistent', 'boolean', 'off', 0, 0, '',
    'Keep the incident history in the file perl/bastion.history in the WeeChat data directory, so it survives restarts and script reloads [on/off]. Works without SQLite. Turning it on writes the current history to the file.');
def('storage', 'use_db', 'boolean', 'on', 0, 0, '',
    'Persist the blacklist and offence counters in an SQLite3 database so they survive restarts [on/off]. Needs DBI and DBD::SQLite. Read when the script is loaded: a change takes effect after /perl reload bastion.');

foreach my $d (@OPT_DEFS) { $opt_default{$d->[1]} = $d->[3]; $opt_type{$d->[1]} = $d->[2]; }

# Value checks used by the options above (called by WeeChat before a value is accepted).
sub check_value_cb {
    my ($data, $option, $value) = @_;
    $value = '' if !defined $value;
    if ($data =~ /^enum:(.*)$/) {
        my %ok = map { $_ => 1 } split /,/, $1;
        return $ok{$value} ? 1 : 0;
    }
    if ($data eq 'scope') {
        foreach my $s (csv($value)) {
            return 0 if $s !~ /^(?:message|part|quit|invite|nick|realname)$/i;
        }
        return 1;
    }
    if ($data eq 'regex') {
        return 1 if $value eq '';
        my $v = $value;
        utf8::decode($v);
        return eval { qr/$v/i; 1 } ? 1 : 0;
    }
    return 1;
}

# Cached derived data depends on option values; drop it when one changes.
sub option_changed_cb {
    my ($data, $option) = @_;
    %bw_cache = ();
    undef $re_src;
    undef $re_obj;
    undef $re_warned;
    if ($history_ready) {
        if    ($data eq 'history_size')       { history_trim(); }
        elsif ($data eq 'history_persistent') { history_rewrite(); }
    }
    return weechat::WEECHAT_RC_OK;
}

sub config_reload_cb {
    my ($data, $config_file) = @_;
    return weechat::config_read($config_file);
}

my $config_file = weechat::config_new($PRGNAME, 'config_reload_cb', '');
if ($config_file) {
    my %section;
    foreach my $s (@SECTIONS) {
        $section{$s} = weechat::config_new_section($config_file, $s, 0, 0, '', '', '', '', '', '', '', '', '', '');
    }
    foreach my $d (@OPT_DEFS) {
        my ($sec, $name, $type, $default, $min, $max, $check, $desc) = @$d;
        next if !$section{$sec};
        $opt_ptr{$name} = weechat::config_new_option(
            $config_file, $section{$sec}, $name, $type, $desc, '', $min, $max, $default, $default, 0,
            'check_value_cb', $check, 'option_changed_cb', $name, '', '');
    }
} else {
    weechat::print('', "bastion.pl: could not create bastion.conf, using built-in defaults.");
}

sub opt {
    my ($name) = @_;
    my $p = $opt_ptr{$name};
    my $type = $opt_type{$name} // 'string';
    if (!$p) {
        my $v = $opt_default{$name};
        return defined $v ? $v : '';
    }
    return weechat::config_boolean($p) ? 'on' : 'off' if $type eq 'boolean';
    return weechat::config_integer($p) + 0             if $type eq 'integer';
    my $s = weechat::config_string($p);
    return defined $s ? $s : '';
}

sub opt_int {
    my ($name) = @_;
    my $v = opt($name);
    return ($v =~ /^\d+$/) ? $v + 0 : (($opt_default{$name} // 0) =~ /^\d+$/ ? $opt_default{$name} + 0 : 0);
}

# Change an option from inside the script (value is validated by the check callback).
sub set_option {
    my ($name, $value) = @_;
    my $p = $opt_ptr{$name} or return 0;
    my $rc = weechat::config_option_set($p, $value, 1);
    return ($rc == weechat::WEECHAT_CONFIG_OPTION_SET_ERROR) ? 0 : 1;
}

# Split a comma-separated option value into trimmed, non-empty items.
sub csv {
    my ($s) = @_;
    return () if !defined $s;
    return grep { $_ ne '' } map { my $x = $_; $x =~ s/^\s+|\s+$//g; $x } split /,/, $s;
}

# First start with bastion.conf: take over values from the old plugins.var.perl.bastion.* options.
sub migrate_old_settings {
    my $n = 0;
    foreach my $name (sort keys %opt_ptr) {
        next if !weechat::config_is_set_plugin($name);
        my $old = weechat::config_get_plugin($name);
        next if !defined $old;
        $n++ if set_option($name, $old);
    }
    if ($n) {
        weechat::print('', "bastion.pl: imported $n settings from plugins.var.perl.bastion.*. "
                         . "They now live in bastion.conf; remove the old ones with: /unset -mask plugins.var.perl.bastion.*");
    }
}

if ($config_file) {
    my $rc = weechat::config_read($config_file);
    migrate_old_settings() if $rc == weechat::WEECHAT_CONFIG_READ_FILE_NOT_FOUND;
    weechat::config_write($config_file);
}

# ------------------------------------------------------------------------------
# SQLite backend (optional)
# ------------------------------------------------------------------------------

if ($HAS_SQLITE && opt('use_db') eq 'on') {
    my $dir = weechat::info_get('weechat_data_dir', '') || weechat::info_get('weechat_dir', '');
    $dir .= '/perl';
    mkdir $dir if !-d $dir;

    if (eval { $dbh = DBI->connect("dbi:SQLite:dbname=$dir/bastion.db", '', '',
                                   { RaiseError => 1, PrintError => 0 }); 1; }) {
        eval {
            my $now = time();
            $dbh->do("CREATE TABLE IF NOT EXISTS blacklist (user_key TEXT PRIMARY KEY, expires INTEGER)");
            $dbh->do("CREATE TABLE IF NOT EXISTS offences (user_key TEXT PRIMARY KEY, level INTEGER, last INTEGER)");
            $dbh->do("DELETE FROM blacklist WHERE expires <= ?", undef, $now);
            my $rows = $dbh->selectall_arrayref("SELECT user_key, expires FROM blacklist");
            $blacklist{$_->[0]} = $_->[1] foreach @$rows;

            my $decay = opt_int('escalation_decay');
            $dbh->do("DELETE FROM offences WHERE last <= ?", undef, $now - $decay) if $decay > 0;
            $rows = $dbh->selectall_arrayref("SELECT user_key, level, last FROM offences");
            $offences{$_->[0]} = [ $_->[1], $_->[2] ] foreach @$rows;

            # nick key -> host key of host bans, so "/bastion unban nick" also lifts the host after a restart
            $dbh->do("CREATE TABLE IF NOT EXISTS nick_host (user_key TEXT PRIMARY KEY, host_key TEXT)");
            $dbh->do("DELETE FROM nick_host WHERE host_key NOT IN (SELECT user_key FROM blacklist)");
            $rows = $dbh->selectall_arrayref("SELECT user_key, host_key FROM nick_host");
            $nick_host{$_->[0]} = $_->[1] foreach @$rows;
            1;
        } or do {
            weechat::print('', "bastion.pl: SQLite error, falling back to RAM only.");
            undef $dbh;
        };
        weechat::print('', "bastion.pl: Persistent SQLite database loaded.") if $dbh;
    } else {
        undef $dbh;
        weechat::print('', "bastion.pl: Could not open SQLite database, using RAM only.");
    }
}

# ---- incident history (optionally persistent) --------------------------------

sub perl_data_dir {
    my $dir = weechat::info_get('weechat_data_dir', '') || weechat::info_get('weechat_dir', '');
    $dir .= '/perl';
    mkdir $dir if !-d $dir;
    return $dir;
}

sub history_file { return perl_data_dir() . '/bastion.history'; }

sub history_trim {
    my $max = opt_int('history_size') || 20;
    shift @incident_history while @incident_history > $max;
}

sub history_warn {
    my ($what) = @_;
    return if $history_warned++;
    weechat::print('', "bastion.pl: cannot $what the history file ($!). The history stays in memory only.");
}

# Write the in-memory history to the file (also trims the file to history_size lines).
sub history_rewrite {
    return if opt('history_persistent') ne 'on';
    my $file = history_file();
    if (open(my $fh, '>', "$file.tmp")) {
        binmode $fh;
        print $fh "$_\n" foreach @incident_history;
        close $fh;
        rename("$file.tmp", $file) or history_warn('replace');
        $history_appended = 0;
    } else {
        history_warn('write');
    }
}

sub history_load {
    if (opt('history_persistent') eq 'on') {
        my $file = history_file();
        if (open(my $fh, '<', $file)) {
            binmode $fh;
            while (my $l = <$fh>) {
                $l =~ s/[\r\n]+\z//;
                push @incident_history, $l if $l ne '';
            }
            close $fh;
        }
        history_trim();
        history_rewrite();
    }
    $history_ready = 1;
}

sub db_do {
    return if !$dbh;
    eval { $dbh->do(@_); 1; } or weechat::print('', "bastion.pl: database error: $@");
}

# ------------------------------------------------------------------------------
# Hooks
# ------------------------------------------------------------------------------

history_load();

weechat::hook_modifier('irc_in2_privmsg', 'filter_privmsg_cb', '');
weechat::hook_modifier('irc_in2_notice', 'filter_notice_cb',  '');
weechat::hook_modifier('irc_in2_join',   'filter_join_cb',    '');
weechat::hook_modifier('irc_in2_part',   'filter_part_cb',    '');
weechat::hook_modifier('irc_in2_quit',   'filter_quit_cb',    '');
weechat::hook_modifier('irc_in2_nick',   'filter_nick_cb',    '');
weechat::hook_modifier('irc_in2_invite', 'filter_invite_cb',  '');
weechat::hook_modifier('irc_in2_batch',  'filter_batch_cb',   '');
weechat::hook_timer(60 * 1000, 0, 0, 'prune_cb', '');

weechat::hook_completion('bastion_blacklist', 'blacklisted nicks/hosts of the current server', 'complete_blacklist_cb', '');
weechat::hook_completion('bastion_badwords',  'banned words of bastion', 'complete_badwords_cb', '');
weechat::hook_completion('bastion_whitelist', 'whitelist entries of bastion', 'complete_whitelist_cb', '');

my $HELP = join("\n",
    'status:    Show current settings and metrics.',
    'history:   Show the logged incidents with date and time ("history 10" = only the last 10,',
    '           "history clear" = delete them). Size and persistence: storage.history_size, storage.history_persistent.',
    'list:      Show active blacklist entries with number, type and remaining time ("list all" = all servers).',
    'unban:     Remove entries from the blacklist (RAM and SQLite), reset their counters and offence level.',
    '           Accepts nicks, "@host" / "user@host" and entry numbers from the last "/bastion list";',
    '           several can be given at once, e.g. /bastion unban 1 3 somenick',
    'ban:       /bastion ban <nick|@host> [duration]  Blacklist (hide) a user by hand on the current server.',
    '           Duration like 90, 30m, 2h, 7d (default: duration_content).',
    'badword:   /bastion badword add <word or phrase> | del <word> | list   Edit the badwords option.',
    'whitelist: /bastion whitelist add <entry> | del <entry> | list   Edit the whitelist options. The entry type',
    '           is detected: account:<name> = services account, anything with ! @ * ? = hostmask, else a nick.',
    '',
    'All settings live in their own file, bastion.conf:',
    '  /fset bastion            browse and edit every option with its help text',
    '  /set bastion.<section>.<option> <value>',
    '  /reload bastion          re-read the file after editing it by hand',
    '  Sections: content, flood, join, probation, trust, identity, punishment, storage.',
    '',
    'Protections and the options that control them:',
    '',
    ' Rate limit      flood.user_rate_limit: too many messages in 5s.',
    ' Repeats         flood.max_repeats, repeat_window, repeat_min_length: the same message again and again,',
    '                 digits, punctuation, case and stretched letters are ignored.',
    ' Botnet repeats  flood.max_global_repeats, global_repeat_window: the same text from many different nicks.',
    ' Notices         flood.notice_policy (off|filter|block), max_notices: NOTICE spam from users.',
    ' CTCP / DCC      flood.max_ctcp (CTCP request floods), flood.block_dcc (hide DCC requests).',
    ' Invites         flood.invite_policy (off|filter|block), max_invites, invite_window.',
    ' Mass-highlight  content.max_highlights: messages that mention many nicks of the channel.',
    ' Badwords        content.badwords, badwords_regex, badwords_mode (normal|normalized|strict),',
    '                 badwords_whole_words ("word*" = word beginning), badwords_scope',
    '                 (message,part,quit,invite,nick,realname).',
    ' Links           content.max_urls, url_blocklist, block_channel_ads, max_channel_mentions.',
    ' Shouting etc.   content.max_caps_ratio, caps_min_length, max_msg_length, max_combining_run (zalgo).',
    ' Reconnect flood join.max_cycles, cycle_window, forward_channel, forward_duration: users rejoining',
    '                 too fast are kicked and ban-forwarded to the help channel.',
    ' Clone bots      join.max_nick_clones, clone_window: guest1, guest2, guest3 ... joining together.',
    ' Netsplits       join.split_grace: users returning from a netsplit are not counted as floods.',
    ' Nick flood      join.max_nick_changes, nick_window: rapid /nick changes.',
    ' Panic mode      join.panic_threshold (join burst), join.msg_panic_threshold (message flood),',
    '                 panic_duration: +m on the channel. Both off by default.',
    ' Probation       probation.probation_time, probation_strict_limits, probation_block_urls,',
    '                 probation_unregistered: stricter rules for newly joined / unregistered users.',
    '',
    'Punishment',
    ' punishment.duration_* are the base times. With escalation on, repeat offenders get 2x, 4x, 8x ...',
    ' (escalation_max, escalation_decay). auto_kick and check_ops control actions in the channel.',
    '',
    'Identity handling',
    ' identity.track_nick_changes  Blacklist entry, offence count and flood counters follow a /nick.',
    ' identity.blacklist_by_host   Also blacklist the offender\'s host (affects everyone behind that host).',
    '',
    'Trust',
    ' trust.whitelist_nicks, whitelist_masks, whitelist_accounts, whitelist_strict: never filtered.',
    ' trust.trusted_prefixes: users with a channel status (default ~&@% = founder, admin, op, halfop) are',
    ' never filtered in that channel; mode letters like "qaoh" work too. A nick alone can be impersonated;',
    ' masks, accounts or strict mode close that gap.',
    '',
    'Your own nick is never filtered. History replayed by a bouncer or the server (chathistory batches,',
    'server-time stamps older than 2 minutes) is shown as it is and never counted as a flood; only lines',
    'of users who are blacklisted right now are hidden there.',
    '',
    'NOTE: Filters only hide lines locally in your WeeChat. Kicks, bans and modes are the only',
    'actions that affect the channel itself and they need channel operator status.',
);

weechat::hook_command(
    $PRGNAME,
    'Mitigation suite protecting channels from floods and malicious spam.',
    'status | history [count|clear] | list [all] | unban <nickname|@host|number> [...] | ban <nickname|@host> [duration]'
    . ' | badword add|del|list [word] | whitelist add|del|list [entry]',
    $HELP,
    'status || history clear || list all || unban %(bastion_blacklist) || ban %(nicks) || '
    . 'badword add || badword del %(bastion_badwords) || badword list || '
    . 'whitelist add || whitelist del %(bastion_whitelist) || whitelist list',
    'bastion_cmd_cb',
    ''
);

weechat::print('', "bastion.pl v$VERSION loaded. Settings: /fset bastion   Manual: /help $PRGNAME");

sub shutdown_cb {
    # Timers die with the script: release what they would have released, so no +m or
    # forward-ban is left behind forever (only when automatic release is configured).
    if (opt_int('panic_duration') > 0) {
        foreach my $v (values %panic_active) {
            my ($server, $channel) = split /,/, $v, 2;
            chan_command($server, $channel, "/mode $channel -m", "mode -m");
        }
    }
    if (opt_int('forward_duration') > 0) {
        foreach my $v (values %forwarded) {
            my ($server, $channel, $mask) = split /,/, $v, 3;
            chan_command($server, $channel, "/mode $channel -b $mask", "unban $mask");
        }
    }
    %panic_active = ();
    %forwarded    = ();

    weechat::config_write($config_file) if $config_file;
    if ($dbh) { eval { $dbh->disconnect; }; undef $dbh; }
    return weechat::WEECHAT_RC_OK;
}

# ------------------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------------------

# Tab completion: offer the nicks (and "@host" entries) currently blacklisted on this buffer's server.
sub complete_blacklist_cb {
    my ($data, $item, $buffer, $completion) = @_;
    my $server = weechat::buffer_get_string($buffer, 'localvar_server');
    return weechat::WEECHAT_RC_OK if !defined $server || $server eq '';

    my $prefix = $server . '_';
    my $now    = time();
    foreach my $key (sort keys %blacklist) {
        next if $blacklist{$key} <= $now;
        next if index($key, $prefix) != 0;
        weechat::completion_list_add($completion, substr($key, length $prefix),
                                          0, weechat::WEECHAT_LIST_POS_SORT);
    }
    return weechat::WEECHAT_RC_OK;
}

sub complete_badwords_cb {
    my ($data, $item, $buffer, $completion) = @_;
    weechat::completion_list_add($completion, $_, 0, weechat::WEECHAT_LIST_POS_SORT) foreach csv(opt('badwords'));
    return weechat::WEECHAT_RC_OK;
}

sub complete_whitelist_cb {
    my ($data, $item, $buffer, $completion) = @_;
    foreach my $e (whitelist_entries()) {
        weechat::completion_list_add($completion, $e->[1], 0, weechat::WEECHAT_LIST_POS_SORT);
    }
    return weechat::WEECHAT_RC_OK;
}

sub user_key { return $_[0] . '_' . lc($_[1]); }

# True if $nick is our own nick on $server (own lines come back via echo-message or a bouncer).
sub is_self {
    my ($server, $nick) = @_;
    return 0 if !defined $nick || $nick eq '';
    my $me = weechat::info_get('irc_nick', $server);
    return (defined $me && $me ne '' && lc($me) eq lc($nick)) ? 1 : 0;
}

# Value of one IRCv3 message tag ("a=b;time=...;c"), undef if absent.
sub tag_value {
    my ($tags, $name) = @_;
    return undef if !defined $tags;
    return $1 if $tags =~ /(?:^|;)\Q$name\E=([^;\s]*)/;
    return undef;
}

# Remember BATCH types, so lines of a history playback batch can be recognised.
# Entries are kept after "BATCH -ref" (the batched lines may be processed afterwards); prune_cb drops them.
sub filter_batch_cb {
    my ($data, $modifier, $server, $string) = @_;
    if ($string =~ /^(?:\@\S+ )?(?::\S+ )?BATCH \+(\S+)(?: (\S+))?/i) {
        $batches{$server . '|' . $1} = [ lc($2 // ''), time() ];
    }
    return $string;
}

# True if a line is history replayed by a bouncer or the server (chathistory batch, or an
# old server-time stamp), not live traffic. Such lines are shown, but never filtered or counted.
sub is_replay {
    my ($server, $tags) = @_;
    return 0 if !defined $tags;
    my $ref = tag_value($tags, 'batch');
    if (defined $ref) {
        my $b = $batches{$server . '|' . $ref};
        return 1 if $b && $b->[0] =~ /chathistory|playback/;
    }
    my $t = tag_value($tags, 'time');
    if (defined $t && $t =~ /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)/) {
        my $ts = eval { Time::Local::timegm($6, $5, $4, $3, $2 - 1, $1) };
        return 1 if defined $ts && time() - $ts > $REPLAY_AGE;
    }
    return 0;
}

# True if the channel currently has the (argument-less) mode $mode set, e.g. "m".
sub channel_has_mode {
    my ($server, $channel, $mode) = @_;
    my $il = weechat::infolist_get('irc_channel', '', "$server,$channel");
    return 0 if !$il;
    my $modes = '';
    if (weechat::infolist_next($il)) {
        $modes = weechat::infolist_string($il, 'modes') // '';
    }
    weechat::infolist_free($il);
    $modes =~ s/ .*//;                                  # drop mode arguments (key, limit)
    return index($modes, $mode) != -1 ? 1 : 0;
}

sub set_nick_host {
    my ($key, $hk) = @_;
    $nick_host{$key} = $hk;
    db_do("INSERT OR REPLACE INTO nick_host (user_key, host_key) VALUES (?, ?)", undef, $key, $hk);
}

sub del_nick_host {
    my ($key) = @_;
    my $hk = delete $nick_host{$key};
    db_do("DELETE FROM nick_host WHERE user_key = ?", undef, $key);
    return $hk;
}

# Key for blacklisting a whole host ("server_@host"); undef if no host is known.
sub host_key {
    my ($server, $userhost) = @_;
    return undef if !defined $userhost;
    my ($host) = $userhost =~ /\@(.+)\z/;
    return undef if !defined $host;
    return $server . '_@' . lc($host);
}

# The channel a PRIVMSG/NOTICE target refers to, or undef for private messages.
# Handles STATUSMSG targets such as "@#channel" or "+#channel" (messages to ops/voices only).
sub chan_from_target {
    my ($t) = @_;
    return undef if !defined $t;
    return $1 if $t =~ /^(?:[~&\@%+]+(?=[#&+!]))?([#&+!]\S*)\z/;
    return undef;
}

# One history line per incident, written as a sentence: "[time] [server] <nick> <what happened>".
# Events without a culprit (panic mode, skipped actions) pass 'SYSTEM' and get no nick.
sub log_incident {
    my ($server, $user, $text) = @_;
    my @t  = localtime();
    my $ts = sprintf('[%04d-%02d-%02d %02d:%02d:%02d]', $t[5] + 1900, $t[4] + 1, $t[3], $t[2], $t[1], $t[0]);
    my $who = (!defined $user || $user eq 'SYSTEM') ? '' : "$user ";
    my $line = "$ts [$server] $who$text";
    $line =~ s/[\r\n]+/ /g;
    push @incident_history, $line;
    history_trim();

    if (opt('history_persistent') eq 'on') {
        if (open(my $fh, '>>', history_file())) {
            binmode $fh;
            print $fh "$line\n";
            close $fh;
            history_rewrite() if ++$history_appended >= (opt_int('history_size') || 20);   # keep the file small
        } else {
            history_warn('write');
        }
    }
}

# "10 min", "1 h", "2 d" - for the history.
sub fmt_span {
    my ($s) = @_;
    return int($s / 86400) . ' d' if $s >= 86400 && $s % 86400 == 0;
    return int($s / 3600) . ' h' if $s >= 3600;
    return int($s / 60) . ' min' if $s >= 60;
    return "$s s";
}

# "90", "30m", "2h", "7d" -> seconds, undef if invalid.
sub parse_duration {
    my ($s) = @_;
    return undef if !defined $s || $s !~ /^(\d+)([smhd]?)$/i;
    my ($n, $u) = ($1, lc $2);
    my %mult = ('' => 1, s => 1, m => 60, h => 3600, d => 86400);
    my $secs = $n * $mult{$u};
    return ($secs >= 1 && $secs <= 31536000) ? $secs : undef;
}

# Add $now to the array and drop entries older than $window; return the count.
sub track {
    my ($href, $key, $now, $window) = @_;
    my $list = $href->{$key} ||= [];
    push @$list, $now;
    @$list = grep { $_ > $now - $window } @$list;
    return scalar @$list;
}

# Add $nick to the { nick => time } set stored under $key, drop old members, return the members.
sub track_set {
    my ($href, $key, $nick, $now, $window) = @_;
    my $set = $href->{$key} ||= {};
    $set->{lc $nick} = $now;
    delete $set->{$_} foreach grep { $set->{$_} <= $now - $window } keys %$set;
    return keys %$set;
}

# ---- whitelist ---------------------------------------------------------------

sub glob_to_re {
    my ($glob) = @_;
    my $g = quotemeta(lc $glob);
    $g =~ s/\\\*/.*/g;
    $g =~ s/\\\?/./g;
    return qr/^$g\z/;
}

# Extract the "account" value from an IRCv3 tag string ("a=b;account=foo;c").
sub tag_account {
    my ($tags) = @_;
    return undef if !defined $tags;
    return $1 if $tags =~ /(?:^|;)account=([^;\s]+)/;
    return undef;
}

# Services account of a user: from message tags if present, else from WeeChat's nicklist.
sub get_account {
    my ($server, $channel, $nick, $tag_account) = @_;
    return $tag_account if defined $tag_account && $tag_account ne '' && $tag_account ne '*';
    return undef if !$channel;

    my $il = weechat::infolist_get('irc_nick', '', "$server,$channel,$nick");
    return undef if !$il;
    my $acc;
    if (weechat::infolist_next($il)) {
        $acc = weechat::infolist_string($il, 'account');
        undef $acc if defined $acc && ($acc eq '' || $acc eq '*');
    }
    weechat::infolist_free($il);
    return $acc;
}

sub is_whitelisted {
    my ($server, $channel, $nick, $userhost, $tag_acct) = @_;
    my $lnick = lc($nick);
    my $account;
    my $account_known = 0;

    # 1. hostmask
    if (defined $userhost) {
        my $full = $lnick . '!' . lc($userhost);
        foreach my $mask (csv(opt('whitelist_masks'))) {
            my $re = glob_to_re($mask);
            return 1 if $full =~ $re;
        }
    }

    # 2. nick (optionally only together with a matching services account)
    if (grep { lc($_) eq $lnick } csv(opt('whitelist_nicks'))) {
        return 1 if opt('whitelist_strict') ne 'on';
        $account = get_account($server, $channel, $nick, $tag_acct);
        $account_known = 1;
        return 1 if defined $account && lc($account) eq $lnick;
    }

    # 3. channel status (op, halfop, ...) in this channel
    return 1 if has_trusted_prefix($server, $channel, $nick, $userhost);

    # 4. services account
    my @accounts = map { lc($_) } csv(opt('whitelist_accounts'));
    if (@accounts) {
        $account = get_account($server, $channel, $nick, $tag_acct) if !$account_known;
        return 1 if defined $account && grep { $_ eq lc($account) } @accounts;
    }

    return 0;
}

# All whitelist entries as [type, entry] with type nick|mask|account.
sub whitelist_entries {
    return ((map { ['nick',    $_] } csv(opt('whitelist_nicks'))),
            (map { ['mask',    $_] } csv(opt('whitelist_masks'))),
            (map { ['account', $_] } csv(opt('whitelist_accounts'))));
}

# ---- blacklist ---------------------------------------------------------------

sub is_blacklisted {
    my ($key) = @_;
    return 0 if !exists $blacklist{$key};
    if (time() < $blacklist{$key}) { return 1; }
    delete $blacklist{$key};
    db_do("DELETE FROM blacklist WHERE user_key = ?", undef, $key);
    return 0;
}

# True if the nick or his host is blacklisted. Host entries exist only when they were set
# by hand (/bastion ban @host) or automatically with blacklist_by_host, so they are always checked.
sub identity_blacklisted {
    my ($server, $nick, $userhost) = @_;
    return 1 if is_blacklisted(user_key($server, $nick));
    my $hk = host_key($server, $userhost);
    return 1 if defined $hk && is_blacklisted($hk);
    return 0;
}

sub add_to_blacklist {
    my ($key, $duration) = @_;
    my $expiry = time() + $duration;
    $blacklist{$key} = $expiry;
    db_do("INSERT OR REPLACE INTO blacklist (user_key, expires) VALUES (?, ?)", undef, $key, $expiry);
}

sub remove_from_blacklist {
    my ($key) = @_;
    delete $blacklist{$key};
    db_do("DELETE FROM blacklist WHERE user_key = ?", undef, $key);
}

# ---- offences / escalation ---------------------------------------------------

sub set_offence {
    my ($key, $count, $when) = @_;
    $offences{$key} = [ $count, $when ];
    db_do("INSERT OR REPLACE INTO offences (user_key, level, last) VALUES (?, ?, ?)", undef, $key, $count, $when);
}

sub clear_offence {
    my ($key) = @_;
    delete $offences{$key};
    db_do("DELETE FROM offences WHERE user_key = ?", undef, $key);
}

# Number of recent offences of a key (0 if none or if they have decayed).
sub offence_count {
    my ($key) = @_;
    my $o = $offences{$key} or return 0;
    my $decay = opt_int('escalation_decay');
    return 0 if $decay > 0 && time() - $o->[1] > $decay;
    return $o->[0];
}

# Base duration of a punishment class, doubled per earlier offence, capped by escalation_max.
sub punish_duration {
    my ($class, $count) = @_;
    my $base = opt_int("duration_$class") || 600;
    return $base if opt('escalation') ne 'on' || $count <= 0;

    my $cap = opt_int('escalation_max');
    my $d = $base;
    for (1 .. $count) {
        $d *= 2;
        if ($cap > 0 && $d >= $cap) { $d = $cap; last; }
        last if $d >= 31536000;
    }
    $d = $base if $d < $base;       # a cap below the base time must never shorten it
    return $d > 31536000 ? 31536000 : int($d);
}

# Blacklist, log and optionally kick. $channel may be undef (private message, NICK, INVITE).
# $class is one of flood, repeat, content, cycle, nick (picks duration_<class>).
sub punish {
    my ($server, $channel, $sender, $userhost, $class, $reason) = @_;
    my $key = user_key($server, $sender);
    my $now = time();

    my $already = is_blacklisted($key);
    my $count   = $already ? 0 : offence_count($key);
    my $duration = punish_duration($class, $count);

    if ($already) {
        # Already hidden: do not escalate again for lines that were still in flight.
        $duration = $blacklist{$key} - $now;
        $duration = 1 if $duration < 1;
    } else {
        add_to_blacklist($key, $duration);
        set_offence($key, $count + 1, $now);
        if (opt('blacklist_by_host') eq 'on') {
            my $hk = host_key($server, $userhost);
            if (defined $hk) {
                add_to_blacklist($hk, $duration);
                set_nick_host($key, $hk);
            }
        }
    }

    my $kicked = 0;
    if ($channel && opt('auto_kick') eq 'on') {
        $kicked = chan_command($server, $channel, "/kick $channel $sender bastion: $reason", "kick $sender");
    }

    log_incident($server, $sender, "$reason - messages hidden for " . fmt_span($duration)
                 . ($count > 0 ? " (offence #" . ($count + 1) . ")" : '')
                 . ($kicked ? ', kicked' : ''));
}

# Blacklist somebody quietly (no kick, no escalation) - used for the other members of a clone or botnet group.
sub quiet_blacklist {
    my ($server, $nick, $class, $why) = @_;
    my $key = user_key($server, $nick);
    return if is_blacklisted($key);
    my $d = punish_duration($class, 0);
    add_to_blacklist($key, $d);
    set_offence($key, 1, time());
    log_incident($server, $nick, "$why - messages hidden for " . fmt_span($d));
}

# ---- channel actions ---------------------------------------------------------

# Status prefixes ("@", "@+", ...) a nick currently has in a channel, '' if unknown.
sub nick_prefixes {
    my ($server, $channel, $nick) = @_;
    return '' if !$channel || !defined $nick || $nick eq '';
    my $il = weechat::infolist_get('irc_nick', '', "$server,$channel,$nick");
    return '' if !$il;
    my $p = '';
    if (weechat::infolist_next($il)) {
        $p = (weechat::infolist_string($il, 'prefix') // '') . (weechat::infolist_string($il, 'prefixes') // '');
    }
    weechat::infolist_free($il);
    return $p;
}

# The trusted_prefixes option as a string of prefix symbols (mode letters are translated).
sub trusted_set {
    my $set = opt('trusted_prefixes') // '';
    $set =~ tr/qaohv/~&@%+/;
    $set =~ s/[^~&\@%+]//g;
    return $set;
}

# True if the nick holds one of the trusted statuses in this channel right now.
# Remembers the host he had at that moment (see trusted_recently).
sub has_trusted_prefix {
    my ($server, $channel, $nick, $userhost) = @_;
    return 0 if !$channel;
    my $set = trusted_set();
    return 0 if $set eq '';

    my $p = nick_prefixes($server, $channel, $nick);
    return 0 if $p eq '';
    foreach my $c (split //, $set) {
        if (index($p, $c) != -1) {
            $trusted_seen{$server . '_' . lc($channel) . '_' . lc($nick)} = { t => time(), host => $userhost };
            return 1;
        }
    }
    return 0;
}

# True if we saw this nick with a trusted status in the channel recently AND from the same host.
# Used for JOINs, where the nick is not yet in the nicklist. The host check stops somebody
# from taking over the nick of an op who has just left.
sub trusted_recently {
    my ($server, $channel, $nick, $userhost) = @_;
    my $v = $trusted_seen{$server . '_' . lc($channel) . '_' . lc($nick)};
    return 0 if !$v || time() - $v->{t} > $TRUSTED_MEMORY;
    return 0 if !defined $v->{host} || !defined $userhost;
    return (lc($v->{host}) eq lc($userhost)) ? 1 : 0;
}

# True if we are a channel operator in $channel (or if check_ops is off).
sub have_ops {
    my ($server, $channel) = @_;
    return 1 if opt('check_ops') ne 'on';

    my $me = weechat::info_get('irc_nick', $server);
    return 0 if !$me;
    return (nick_prefixes($server, $channel, $me) =~ /[~&\@%]/) ? 1 : 0;
}

# Run a command in the channel buffer, but only if we have operator status.
# Warns (at most every 5 minutes per channel) instead of failing silently.
sub chan_command {
    my ($server, $channel, $cmd, $what) = @_;
    my $buf = weechat::info_get('irc_buffer', "$server,$channel");
    return 0 if !$buf;

    if (!have_ops($server, $channel)) {
        my $ck  = $server . '_' . lc($channel);
        my $now = time();
        if (($ops_warned{$ck} // 0) < $now - 300) {
            $ops_warned{$ck} = $now;
            weechat::print('', "bastion: no channel operator status on $channel ($server), skipped: $what");
            log_incident($server, 'SYSTEM', "Skipped '$what' in $channel - no channel operator status");
        }
        return 0;
    }

    weechat::command($buf, $cmd);
    return 1;
}

# True if $nick is currently in $channel on $server.
sub nick_in_channel {
    my ($server, $channel, $nick) = @_;
    my $il = weechat::infolist_get('irc_nick', '', "$server,$channel,$nick");
    return 0 if !$il;
    my $found = weechat::infolist_next($il) ? 1 : 0;
    weechat::infolist_free($il);
    return $found;
}

# ---- text normalisation ------------------------------------------------------

# Make look-alike obfuscation comparable: unicode compatibility folding, no
# accents/zero-width characters, leetspeak, separators, repeated letters.
sub normalize_text {
    my ($text, $compact, $keep_underscore) = @_;
    my $t = $text;
    utf8::decode($t);                                   # bytes -> characters (if valid UTF-8)
    $t = Unicode::Normalize::NFKD($t) if $HAS_NORM;     # fullwidth / math letters -> ASCII, split accents
    $t =~ s/[\p{M}\p{Cf}]//g;                           # accents, zero-width and other format characters
    $t = lc $t;
    $t =~ tr/013457@$!/oieastasi/;                      # leetspeak
    if ($keep_underscore) {                             # whole-word mode: crypto_hash stays one word
        $t =~ s/[^\p{L}\p{N}_]+/ /g;
    } else {
        $t =~ s/[^\p{L}\p{N}]+/ /g;                     # separators -> single space
    }
    $t =~ s/^ | $//g;
    $t =~ s/ //g if $compact;                           # strict: ignore separators completely
    $t =~ s/(\p{L})\1+/$1/g;                            # biiiitcoin -> bitcoin
    return $t;
}

# Fingerprint for the repeat checks: letters only, lowercase, runs squeezed.
sub repeat_fingerprint {
    my ($text) = @_;
    my $t = $text;
    utf8::decode($t);
    $t = lc $t;
    $t =~ s/[^\p{L}]+//g;
    $t =~ s/(\p{L})\1+/$1/g;
    return substr($t, 0, 100);
}

# Entries: [word as configured, normalised form, plain lowercase form, prefix flag ("word*")].
sub badword_list {
    my ($src, $mode, $whole) = @_;
    my $ck = $mode . "\0" . ($whole ? 1 : 0) . "\0" . $src;
    return $bw_cache{$ck} if $bw_cache{$ck};

    %bw_cache = ();                                     # keep only the current list
    my @list;
    foreach my $w (csv($src)) {
        my $base   = $w;
        my $prefix = ($base =~ s/\*+\z//) ? 1 : 0;
        next if $base eq '';
        my $plain = $base;
        utf8::decode($plain);
        $plain = lc $plain;
        my $norm = ($mode eq 'normal') ? $plain : normalize_text($base, $mode eq 'strict', $whole);
        push @list, [ $w, $norm, $plain, $prefix ];
    }
    return $bw_cache{$ck} = \@list;
}

# Whole-word match of $word in $text; with $prefix the word may continue ("bitcoin*").
sub word_match {
    my ($text, $word, $prefix) = @_;
    return 0 if $word eq '';
    return $prefix ? ($text =~ /(?<![\p{L}\p{N}_])\Q$word\E/ ? 1 : 0)
                   : ($text =~ /(?<![\p{L}\p{N}_])\Q$word\E(?![\p{L}\p{N}_])/ ? 1 : 0);
}

# The compiled badwords_regex, or undef (empty or invalid). Compiled once per value.
sub badword_regex {
    my $src = opt('badwords_regex');
    return undef if $src eq '';
    if (!defined $re_src || $re_src ne $src) {
        $re_src = $src;
        my $s = $src;
        utf8::decode($s);
        $re_obj = eval { qr/$s/i };
        if (!$re_obj && !$re_warned) {
            $re_warned = 1;
            weechat::print('', "bastion: badwords_regex is not a valid regular expression and is ignored.");
        }
    }
    return $re_obj;
}

# ---- links and channel advertising -------------------------------------------

# Number of explicit links (http://, https://, www.) in a text.
sub count_urls {
    my ($text) = @_;
    my $n = () = $text =~ m{(?:https?://|www\.)[^\s<>"']+}gi;
    return $n;
}

# The url_blocklist entry that matches a link in the text, or undef.
# Entries are "domain" (also matches subdomains) or "domain/path-prefix".
sub blocked_url {
    my ($text) = @_;
    my @entries;
    foreach my $raw (map { lc } csv(opt('url_blocklist'))) {
        $raw =~ s{^https?://}{};
        push @entries, [ $1, $2 // '', $raw ] if $raw =~ m{^([^/]+)(/.*)?\z};
    }
    return undef if !@entries;

    my $t = $text;
    utf8::decode($t);
    $t = lc $t;
    $t =~ s/\p{Cf}//g;                                  # zero-width characters inside a domain

    while ($t =~ m{(?:https?://)?(?:[a-z0-9._-]+\@)?([a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)*\.[a-z]{2,24})(?::\d+)?(/[^\s<>"']*)?}g) {
        my ($host, $path) = ($1, $2 // '');
        foreach my $e (@entries) {
            my ($bh, $bp, $raw) = @$e;
            next if !($host eq $bh || $host =~ /\.\Q$bh\E\z/);
            next if $bp ne '' && index($path, $bp) != 0;
            return $raw;
        }
    }
    return undef;
}

# Distinct #channels mentioned in a text.
sub channel_mentions {
    my ($text) = @_;
    my %ch;
    $ch{lc $1} = 1 while $text =~ /(?:^|[\s,;(])(#[^\s,;:)]{2,})/g;
    return scalar keys %ch;
}

sub looks_like_channel_ad {
    my ($text) = @_;
    return ($text =~ /\b(?:join|visit|come\s+to|enter)\s+(?:our\s+|my\s+|the\s+)?(?:channel\s+)?#[^\s,;:)]{2,}/i) ? 1 : 0;
}

# ---- probation ---------------------------------------------------------------

# True if the user is "new" in this channel: joined recently (as seen by us), or has no
# services account when probation_unregistered is on.
sub is_probation {
    my ($server, $channel, $nick, $tag_acct) = @_;
    return 0 if !$channel;

    my $pt = opt_int('probation_time');
    if ($pt > 0) {
        my $t = $first_seen{$server . '_' . lc($channel) . '_' . lc($nick)};
        return 1 if defined $t && time() - $t <= $pt;
    }

    if (opt('probation_unregistered') eq 'on') {
        return 1 if !defined get_account($server, $channel, $nick, $tag_acct);
    }
    return 0;
}

# ------------------------------------------------------------------------------
# Filters
# ------------------------------------------------------------------------------

my %WHERE = (
    message  => '',
    part     => ' in his part message',
    quit     => ' in his quit message',
    invite   => ' in an invite',
    nick     => ' in his nick',
    realname => ' in his realname',
);

sub scope_has {
    my ($kind) = @_;
    foreach my $s (csv(opt('badwords_scope'))) { return 1 if lc($s) eq $kind; }
    return 0;
}

# Content checks that work on any text (message, PART/QUIT reason, invited channel, nick, realname).
# No rate limits here. Punishes and returns 1 on a hit.
sub inspect_text {
    my ($server, $channel, $sender, $userhost, $text, $kind) = @_;
    return 0 if !defined $text || $text eq '';
    my $where = $WHERE{$kind} // '';

    # Badwords and regex badwords
    if (scope_has($kind)) {
        my $bad = opt('badwords');
        if ($bad ne '') {
            my $mode = opt('badwords_mode');
            $mode = 'normalized' if $mode !~ /^(?:normal|normalized|strict)$/;

            my $whole = (opt('badwords_whole_words') eq 'on' && $mode ne 'strict') ? 1 : 0;

            my $plain = $text;
            utf8::decode($plain);                       # compare characters, so "ÄRGER" matches "ärger"
            $plain = lc $plain;
            my $norm  = ($mode eq 'normal') ? $plain : normalize_text($text, $mode eq 'strict', $whole);

            foreach my $entry (@{ badword_list($bad, $mode, $whole) }) {
                my ($word, $nword, $pword, $prefix) = @$entry;
                next if $nword eq '' && $pword eq '';
                my $hit = $whole
                    ? (word_match($norm, $nword, $prefix) || word_match($plain, $pword, $prefix))
                    : (($nword ne '' && index($norm, $nword) != -1) || ($pword ne '' && index($plain, $pword) != -1));
                if ($hit) {
                    punish($server, $channel, $sender, $userhost, 'content', "used a banned word ('$word')$where");
                    return 1;
                }
            }
        }

        if (my $re = badword_regex()) {
            my $dec = $text;
            utf8::decode($dec);
            if ($dec =~ $re) {
                punish($server, $channel, $sender, $userhost, 'content', "matched a banned pattern$where");
                return 1;
            }
        }
    }

    return 0 if $kind eq 'nick' || $kind eq 'realname';

    # Blocked domains
    if (opt('url_blocklist') ne '') {
        my $hit = blocked_url($text);
        if (defined $hit) {
            punish($server, $channel, $sender, $userhost, 'repeat', "posted a blocked link ($hit)$where");
            return 1;
        }
    }

    # Channel advertising
    my $mc = opt_int('max_channel_mentions');
    if ($mc > 0) {
        my $n = channel_mentions($text);
        if ($n > $mc) {
            punish($server, $channel, $sender, $userhost, 'repeat', "mentioned $n different channels$where");
            return 1;
        }
    }
    if (opt('block_channel_ads') eq 'on' && looks_like_channel_ad($text)) {
        punish($server, $channel, $sender, $userhost, 'repeat', "advertised a channel$where");
        return 1;
    }

    return 0;
}

# Shared checks for PRIVMSG and NOTICE. Returns 1 if the line must be hidden.
sub inspect_message {
    my ($server, $target, $sender, $userhost, $text, $kind, $tag_acct) = @_;
    my $now     = time();
    my $key     = user_key($server, $sender);
    my $channel = chan_from_target($target);

    my $prob   = is_probation($server, $channel, $sender, $tag_acct);
    my $strict = ($prob && opt('probation_strict_limits') eq 'on') ? 1 : 0;

    # Rate limiting (per user and target)
    my ($times, $limit, $label) = ($kind eq 'NOTICE')
        ? (\%notice_times, opt_int('max_notices'),     'sent too many notices too quickly')
        : (\%msg_times,    opt_int('user_rate_limit'), 'sent too many messages too quickly');
    $limit = int($limit / 2) || 1 if $strict && $limit > 1;
    if ($limit > 0 && track($times, $key . '|' . lc($target), $now, 5) > $limit) {
        punish($server, $channel, $sender, $userhost, 'flood', $label . ($strict ? ' (probation)' : ''));
        return 1;
    }

    # Repeated messages: same sender, then the same text from many different nicks
    my $max_rep    = opt_int('max_repeats');
    my $max_global = opt_int('max_global_repeats');
    if ($max_rep > 0 || $max_global > 0) {
        my $fp = repeat_fingerprint($text);
        if (length($fp) >= opt_int('repeat_min_length')) {
            if ($max_rep > 0) {
                my $maxr = $strict ? (int($max_rep / 2) || 1) : $max_rep;
                my $n = track(\%repeat_times, $key . '|' . $fp, $now, opt_int('repeat_window'));
                if ($n > $maxr) {
                    punish($server, $channel, $sender, $userhost, 'repeat', "repeated the same message $n times");
                    return 1;
                }
            }
            if ($max_global > 0) {
                my @nicks = track_set(\%global_repeat, $server . '|' . $fp, $sender, $now, opt_int('global_repeat_window'));
                if (@nicks > $max_global) {
                    foreach my $other (grep { $_ ne lc($sender) } @nicks) {
                        quiet_blacklist($server, $other, 'repeat', 'sent the same text as ' . (@nicks - 1) . ' other nicks');
                    }
                    punish($server, $channel, $sender, $userhost, 'repeat',
                           'sent the same text as ' . (@nicks - 1) . ' other nicks (botnet pattern)');
                    return 1;
                }
            }
        }
    }

    # Size, shouting and zalgo checks
    my $max_len  = opt_int('max_msg_length');
    my $max_caps = opt_int('max_caps_ratio');
    my $max_run  = opt_int('max_combining_run');
    if ($max_len > 0 || $max_caps > 0 || $max_run > 0) {
        my $dec = $text;
        utf8::decode($dec);

        if ($max_len > 0 && length($dec) > $max_len) {
            punish($server, $channel, $sender, $userhost, 'flood', 'sent a message of ' . length($dec) . " characters (limit $max_len)");
            return 1;
        }
        if ($max_caps > 0) {
            my $letters = () = $dec =~ /\p{L}/g;
            if ($letters >= opt_int('caps_min_length')) {
                my $upper = () = $dec =~ /\p{Lu}/g;
                if ($upper * 100 >= $max_caps * $letters) {
                    punish($server, $channel, $sender, $userhost, 'flood', 'wrote in capital letters (' . int($upper * 100 / $letters) . '%)');
                    return 1;
                }
            }
        }
        if ($max_run > 0) {
            my $min = $max_run + 1;
            if ($dec =~ /\p{M}{$min,}/) {
                punish($server, $channel, $sender, $userhost, 'content', 'sent zalgo text (stacked combining marks)');
                return 1;
            }
        }
    }

    # Links: general limit and probation rule
    my $max_urls = opt_int('max_urls');
    my $nurls    = ($max_urls > 0 || ($prob && opt('probation_block_urls') eq 'on')) ? count_urls($text) : 0;
    if ($prob && opt('probation_block_urls') eq 'on' && $nurls > 0) {
        punish($server, $channel, $sender, $userhost, 'repeat', 'posted a link while on probation (new user)');
        return 1;
    }
    if ($max_urls > 0 && $nurls > $max_urls) {
        punish($server, $channel, $sender, $userhost, 'repeat', "posted $nurls links in one message");
        return 1;
    }

    # Mass-highlight protection (channel messages only; counts real channel members)
    my $max_hl = opt_int('max_highlights');
    if ($channel && $max_hl > 0) {
        my %seen;
        foreach my $w (split /\s+/, $text) {
            $w =~ s/^[^\w\[\]\\`^{}|-]+|[^\w\[\]\\`^{}|-]+$//g;   # trim punctuation like "nick:" or "(nick)"
            next if $w eq '' || lc($w) eq lc($sender);
            next if $seen{lc $w};
            $seen{lc $w} = 1 if nick_in_channel($server, $channel, $w);
        }
        my $count = scalar keys %seen;
        if ($count > $max_hl) {
            punish($server, $channel, $sender, $userhost, 'content', "mentioned $count nicks in a single message");
            return 1;
        }
    }

    # Badwords, blocked links, channel advertising
    return 1 if inspect_text($server, $channel, $sender, $userhost, $text, 'message');

    return 0;
}

# Counts a CTCP request or reply of a user; true if it exceeds max_ctcp (0 = no limit).
sub ctcp_flood {
    my ($server, $sender) = @_;
    my $max = opt_int('max_ctcp');
    return 0 if $max <= 0;
    return track(\%ctcp_times, user_key($server, $sender), time(), 5) > $max ? 1 : 0;
}

sub filter_privmsg_cb {
    my ($data, $modifier, $server, $string) = @_;

    # Optional IRCv3 message tags ("@a=b;c ") before the prefix.
    return $string if $string !~ /^(?:\@(\S+) )?:([^!\s]+)!(\S*) PRIVMSG (\S+) :(.*)$/;
    my ($tags, $sender, $userhost, $target, $msg) = ($1, $2, $3, $4, $5);
    my $channel = chan_from_target($target);
    my $acct    = tag_account($tags);

    return $string if is_self($server, $sender);
    return $string if is_whitelisted($server, $channel, $sender, $userhost, $acct);

    # History playback (bouncer, chathistory): hide blacklisted users, but never count or punish.
    if (is_replay($server, $tags)) {
        return identity_blacklisted($server, $sender, $userhost) ? '' : $string;
    }

    # Channel-wide message flood (many nicks at once): counts hidden lines too.
    my $mpt = opt_int('msg_panic_threshold');
    if ($mpt > 0 && $channel) {
        my $ckey = $server . '_' . lc($channel);
        my $n = track(\%channel_msgs, $ckey, time(), opt_int('msg_panic_window'));
        if ($n > $mpt && !$panic_active{$ckey}) {
            start_panic($server, $channel, $ckey, "message flood ($n messages in " . opt('msg_panic_window') . 's)');
        }
    }

    return '' if identity_blacklisted($server, $sender, $userhost);

    my $text = $msg;

    # CTCP handling: dampen requests, treat ACTION as normal text.
    if ($msg =~ /^\x01([^\s\x01]+)\s?(.*?)\x01?$/s) {
        my ($ctcp, $rest) = (uc($1), $2);
        if ($ctcp eq 'ACTION') {
            $text = $rest;
        } else {
            return '' if $ctcp eq 'DCC' && opt('block_dcc') eq 'on';
            return '' if ctcp_flood($server, $sender);
            return $string;
        }
    }

    return inspect_message($server, $target, $sender, $userhost, $text, 'PRIVMSG', $acct) ? '' : $string;
}

sub filter_notice_cb {
    my ($data, $modifier, $server, $string) = @_;

    # Only user notices have a "nick!user@host" prefix; server notices pass untouched.
    return $string if $string !~ /^(?:\@(\S+) )?:([^!\s]+)!(\S*) NOTICE (\S+) :(.*)$/;
    my ($tags, $sender, $userhost, $target, $msg) = ($1, $2, $3, $4, $5);
    my $channel = chan_from_target($target);
    my $acct    = tag_account($tags);

    my $policy = opt('notice_policy');
    return $string if $policy ne 'filter' && $policy ne 'block';

    return $string if is_self($server, $sender);
    return $string if is_whitelisted($server, $channel, $sender, $userhost, $acct);

    return '' if identity_blacklisted($server, $sender, $userhost);
    return $string if is_replay($server, $tags);

    # CTCP replies (answers to our own requests) are not spam, but they are rate limited,
    # so a fake "\x01..." notice cannot be used to get around the filters.
    if ($msg =~ /^\x01/) {
        return ctcp_flood($server, $sender) ? '' : $string;
    }

    return '' if $policy eq 'block';

    return inspect_message($server, $target, $sender, $userhost, $msg, 'NOTICE', $acct) ? '' : $string;
}

# The letters of a nick without digits and the usual nick filler: guest42, Guest_7, [guest]9 -> "guest".
sub nick_skeleton {
    my ($nick) = @_;
    my $s = lc($nick);
    $s =~ s/[\d_\-\[\]\\`^{}|]+//g;
    return $s;
}

# Move every counter that belongs to an old nick key to the new key (used on NICK).
sub move_user_state {
    my ($oldkey, $newkey) = @_;
    foreach my $h (\%msg_times, \%notice_times, \%join_times, \%repeat_times, \%invite_times) {
        foreach my $k (grep { index($_, $oldkey . '|') == 0 } keys %$h) {
            my $nk = $newkey . substr($k, length $oldkey);
            push @{ $h->{$nk} ||= [] }, @{ $h->{$k} };
            delete $h->{$k};
        }
    }
    if (exists $ctcp_times{$oldkey}) {
        push @{ $ctcp_times{$newkey} ||= [] }, @{ delete $ctcp_times{$oldkey} };
    }
    if (exists $offences{$oldkey}) {
        my $o = $offences{$oldkey};
        clear_offence($oldkey);
        set_offence($newkey, @$o);
    }
}

# JOINs are never dropped, otherwise the nicklist would get out of sync.
# Offenders are blacklisted (their messages get hidden) and, depending on the
# options, kicked and/or redirected to a help channel.
sub filter_join_cb {
    my ($data, $modifier, $server, $string) = @_;

    # Plain "JOIN #chan" / "JOIN :#chan" and IRCv3 extended-join "JOIN #chan account :realname".
    return $string if $string !~ /^(?:\@(\S+) )?:([^!\s]+)!(\S+) JOIN :?(\S+)(?: (\S+) :(.*?))?\s*$/i;
    my ($tags, $sender, $userhost, $channel, $ext_account, $realname) = ($1, $2, $3, $4, $5, $6);

    my $acct = defined $ext_account ? $ext_account : tag_account($tags);
    return $string if is_self($server, $sender) || is_replay($server, $tags);
    return $string if is_whitelisted($server, $channel, $sender, $userhost, $acct);
    return $string if trusted_set() ne '' && trusted_recently($server, $channel, $sender, $userhost);

    my $now  = time();
    my $key  = user_key($server, $sender);
    my $ckey = $server . '_' . lc($channel);

    # Users coming back from a netsplit are neither a flood nor a reconnect loop.
    return $string if returning_from_split($key, $now);

    # Badwords in nick / realname
    if (scope_has('nick'))                              { inspect_text($server, $channel, $sender, $userhost, $sender,   'nick'); }
    if (defined $realname && scope_has('realname'))     { inspect_text($server, $channel, $sender, $userhost, $realname, 'realname'); }

    # Probation: remember when we saw him arrive
    $first_seen{$ckey . '_' . lc($sender)} = $now if opt_int('probation_time') > 0;

    # Panic mode: many users joining at once
    my $joins = track(\%channel_joins, $ckey, $now, 3);
    my $pt = opt_int('panic_threshold');
    if ($pt > 0 && $joins > $pt && !$panic_active{$ckey}) {
        start_panic($server, $channel, $ckey, 'join burst');
    }

    # Clone bots: guest1, guest2, guest3 ...
    my $max_clones = opt_int('max_nick_clones');
    if ($max_clones > 0) {
        my $skel = nick_skeleton($sender);
        if (length($skel) >= 3) {
            my @group = track_set(\%clone_nicks, $ckey . '|' . $skel, $sender, $now, opt_int('clone_window'));
            if (@group > $max_clones) {
                foreach my $other (grep { $_ ne lc($sender) } @group) {
                    quiet_blacklist($server, $other, 'cycle', "joined $channel as one of " . scalar(@group) . " similar nicks ('$skel*')");
                }
                punish($server, $channel, $sender, $userhost, 'cycle',
                       "joined $channel as one of " . scalar(@group) . " similar nicks ('$skel*')");
            }
        }
    }

    # Cycle spam: one user joining the same channel again and again
    my $cycles = track(\%join_times, $key . '|' . lc($channel), $now, opt_int('cycle_window'));
    if ($cycles > opt_int('max_cycles')) {
        # Preferred: redirect to the help channel. A redirected user is NOT
        # blacklisted, so his messages stay visible once the connection is fixed.
        # Fallback (no forward_channel, or no ops): blacklist and optionally kick.
        if (!forward_user($server, $channel, $sender, $userhost, 'Reconnecting too fast')
            && !is_blacklisted($key)) {
            punish($server, $channel, $sender, $userhost, 'cycle', 'kept joining and leaving ' . $channel);
        }
    }

    return $string;
}

# PART and QUIT lines are never dropped (the nicklist would break). If the reason is spam,
# it is replaced by a short placeholder.
sub hide_reason {
    my ($tags, $sender, $userhost, $command, $channel) = @_;
    return (defined $tags ? "\@$tags " : '') . ":$sender!$userhost $command" . (defined $channel ? " $channel" : '')
           . ' :[reason hidden by bastion]';
}

sub filter_part_cb {
    my ($data, $modifier, $server, $string) = @_;

    return $string if $string !~ /^(?:\@(\S+) )?:([^!\s]+)!(\S*) PART (\S+)(?: :(.*?))?\s*$/;
    my ($tags, $sender, $userhost, $channel, $reason) = ($1, $2, $3, $4, $5);
    return $string if !defined $reason || $reason eq '';

    return $string if is_self($server, $sender);
    return $string if is_whitelisted($server, $channel, $sender, $userhost, tag_account($tags));
    return hide_reason($tags, $sender, $userhost, 'PART', $channel) if identity_blacklisted($server, $sender, $userhost);
    return $string if is_replay($server, $tags);

    return inspect_text($server, $channel, $sender, $userhost, $reason, 'part')
        ? hide_reason($tags, $sender, $userhost, 'PART', $channel)
        : $string;
}

# A netsplit shows up as QUIT with a reason of two server names ("a.net b.net").
# Servers prefix real user quit messages ("Quit: ..."), so users cannot fake it
# on solanum/charybdis. Other ircds may differ - adjust the pattern if needed.
sub filter_quit_cb {
    my ($data, $modifier, $server, $string) = @_;

    return $string if $string !~ /^(?:\@(\S+) )?:([^!\s]+)!(\S*) QUIT(?: :?(.*?))?\s*$/;
    my ($tags, $sender, $userhost, $reason) = ($1, $2, $3, $4);
    return $string if is_self($server, $sender);
    if (is_replay($server, $tags)) {
        return identity_blacklisted($server, $sender, $userhost) && defined $reason && $reason ne ''
            ? hide_reason($tags, $sender, $userhost, 'QUIT') : $string;
    }

    if (defined $reason && $reason =~ /^\S+\.\S+ \S+\.\S+$/) {
        $split_nicks{user_key($server, $sender)} = time() if opt_int('split_grace') > 0;
        return $string;
    }
    return $string if !defined $reason || $reason eq '';

    return $string if is_whitelisted($server, undef, $sender, $userhost, tag_account($tags));
    return hide_reason($tags, $sender, $userhost, 'QUIT') if identity_blacklisted($server, $sender, $userhost);

    return inspect_text($server, undef, $sender, $userhost, $reason, 'quit')
        ? hide_reason($tags, $sender, $userhost, 'QUIT')
        : $string;
}

# NICK lines are never dropped (the nicklist would break). Jobs:
#  - a blacklisted user keeps his blacklist entry under the new nick; counters and offence level follow
#  - badwords in the new nick
#  - rapid nick changes of one user@host are a flood
sub filter_nick_cb {
    my ($data, $modifier, $server, $string) = @_;

    return $string if $string !~ /^(?:\@(\S+) )?:([^!\s]+)!(\S+) NICK :?(\S+)/i;
    my ($tags, $old, $userhost, $new) = ($1, $2, $3, $4);

    return $string if is_self($server, $old) || is_self($server, $new) || is_replay($server, $tags);
    return $string if is_whitelisted($server, undef, $old, $userhost, tag_account($tags));

    my $now    = time();
    my $oldkey = user_key($server, $old);
    my $newkey = user_key($server, $new);

    # Probation follows the user, otherwise a /nick would end it early.
    if ($oldkey ne $newkey) {
        my ($pfx, $sfx) = ($server . '_', '_' . lc($old));
        foreach my $k (grep { index($_, $pfx) == 0 && substr($_, -length $sfx) eq $sfx } keys %first_seen) {
            my $nk = substr($k, 0, length($k) - length($sfx)) . '_' . lc($new);
            $first_seen{$nk} = delete $first_seen{$k};
        }
    }

    if (opt('track_nick_changes') eq 'on' && $oldkey ne $newkey) {
        # Carry the blacklist over to the new nick.
        if (is_blacklisted($oldkey)) {
            my $remaining = $blacklist{$oldkey} - $now;
            add_to_blacklist($newkey, $remaining);
            remove_from_blacklist($oldkey);
            set_nick_host($newkey, del_nick_host($oldkey)) if exists $nick_host{$oldkey};
        }
        # Rate-limit, repeat and invite counters and the offence level follow too.
        move_user_state($oldkey, $newkey);
    }

    # Badwords in the new nick
    inspect_text($server, undef, $new, $userhost, $new, 'nick') if scope_has('nick');

    # Nick-change flood
    my $max = opt_int('max_nick_changes');
    if ($max > 0) {
        my $ident = $server . '_' . lc($userhost);
        if (track(\%nick_times, $ident, $now, opt_int('nick_window')) > $max && !is_blacklisted($newkey)) {
            punish($server, undef, $new, $userhost, 'nick', 'changed nick too often');
        }
    }

    return $string;
}

# INVITEs from strangers: rate limit, content check, or block completely.
sub filter_invite_cb {
    my ($data, $modifier, $server, $string) = @_;

    my $policy = opt('invite_policy');
    return $string if $policy ne 'filter' && $policy ne 'block';
    return $string if $string !~ /^(?:\@(\S+) )?:([^!\s]+)!(\S*) INVITE (\S+) :?(\S+)/;
    my ($tags, $sender, $userhost, $target, $invited) = ($1, $2, $3, $4, $5);

    return $string if is_self($server, $sender);
    return $string if is_whitelisted($server, undef, $sender, $userhost, tag_account($tags));
    return '' if identity_blacklisted($server, $sender, $userhost);
    return $string if is_replay($server, $tags);
    return '' if $policy eq 'block';

    my $max = opt_int('max_invites');
    if ($max > 0 && track(\%invite_times, user_key($server, $sender) . '|', time(), opt_int('invite_window')) > $max) {
        punish($server, undef, $sender, $userhost, 'flood', 'sent too many invites');
        return '';
    }

    return inspect_text($server, undef, $sender, $userhost, $invited, 'invite') ? '' : $string;
}

sub returning_from_split {
    my ($key, $now) = @_;
    my $t = $split_nicks{$key};
    return 0 if !defined $t;
    if ($now - $t <= opt_int('split_grace')) { return 1; }
    delete $split_nicks{$key};
    return 0;
}

sub start_panic {
    my ($server, $channel, $ckey, $why) = @_;
    $why = 'join burst' if !defined $why;

    # Already moderated (by an op or by us): do nothing, so we never lift a +m that someone else set.
    return if channel_has_mode($server, $channel, 'm');

    return if !chan_command($server, $channel, "/mode $channel +m", "mode +m");

    $panic_active{$ckey} = "$server,$channel";
    weechat::print('', "bastion: PANIC MODE on $channel ($server): $why detected.");
    log_incident($server, 'SYSTEM', "Panic mode: $why in $channel, channel set to +m");

    my $duration = opt_int('panic_duration');
    if ($duration > 0) {
        weechat::hook_timer($duration * 1000, 0, 1, 'panic_release_cb', "$server,$channel");
    }
}

sub panic_release_cb {
    my ($data, $remaining) = @_;
    my ($server, $channel) = split /,/, $data, 2;
    return weechat::WEECHAT_RC_OK if !delete $panic_active{$server . '_' . lc($channel)};   # already released
    if (chan_command($server, $channel, "/mode $channel -m", "mode -m")) {
        weechat::print('', "bastion: Panic mode released on $channel ($server).");
    }
    return weechat::WEECHAT_RC_OK;
}

# Ban-forward a user: new joins from his host are redirected to forward_channel.
# A ban does not remove existing members, so the user is kicked as well.
# Returns 1 if the user was (or already is) redirected, 0 otherwise
# (no forward_channel, no host, or no operator status).
sub forward_user {
    my ($server, $channel, $sender, $userhost, $reason) = @_;
    my $target = opt('forward_channel');
    return 0 if $target eq '';

    my ($host) = $userhost =~ /\@(.+)\z/;
    return 0 if !defined $host;

    my $mask = '*!*@' . $host . '$' . $target;
    my $fkey = $server . '_' . lc($channel) . '|' . lc($mask);
    return 1 if $forwarded{$fkey};

    return 0 if !chan_command($server, $channel, "/mode $channel +b $mask", "ban $mask");
    $forwarded{$fkey} = "$server,$channel,$mask";

    chan_command($server, $channel, "/kick $channel $sender bastion: $reason - see $target", "kick $sender");
    log_incident($server, $sender, "kept reconnecting to $channel - kicked and redirected to $target (ban $mask)");

    my $duration = opt_int('forward_duration');
    if ($duration > 0) {
        weechat::hook_timer($duration * 1000, 0, 1, 'unforward_cb', "$server,$channel,$mask");
    }
    return 1;
}

sub unforward_cb {
    my ($data, $remaining) = @_;
    my ($server, $channel, $mask) = split /,/, $data, 3;
    return weechat::WEECHAT_RC_OK if !delete $forwarded{$server . '_' . lc($channel) . '|' . lc($mask)};   # already removed
    chan_command($server, $channel, "/mode $channel -b $mask", "unban $mask");
    return weechat::WEECHAT_RC_OK;
}

# ---- blacklist listing / removal ---------------------------------------------

sub known_servers {
    my @names;
    my $il = weechat::infolist_get('irc_server', '', '');
    if ($il) {
        while (weechat::infolist_next($il)) {
            my $n = weechat::infolist_string($il, 'name');
            push @names, $n if defined $n && $n ne '';
        }
        weechat::infolist_free($il);
    }
    return @names;
}

sub fmt_remaining {
    my ($s) = @_;
    return sprintf('%dd %02dh', int($s / 86400), int(($s % 86400) / 3600)) if $s >= 86400;
    return sprintf('%dh %02dm', int($s / 3600), int(($s % 3600) / 60))    if $s >= 3600;
    return sprintf('%dm %02ds', int($s / 60), $s % 60)                     if $s >= 60;
    return sprintf('%ds', $s);
}

# Active blacklist entries as [key, server, label, remaining_seconds], sorted by server and name.
# $only_server limits the result to one server. Keys look like "server_nick" or "server_@host".
sub blacklist_entries {
    my ($only_server) = @_;
    my $now = time();

    my %seen;
    my @servers = grep { !$seen{$_}++ } (known_servers(), (defined $only_server ? ($only_server) : ()));
    @servers = sort { length($b) <=> length($a) } @servers;     # longest name first: no prefix mix-ups

    my @out;
    foreach my $key (keys %blacklist) {
        my $remaining = $blacklist{$key} - $now;
        next if $remaining <= 0;

        my ($srv, $label);
        foreach my $s (@servers) {
            if (index($key, $s . '_') == 0) { ($srv, $label) = ($s, substr($key, length($s) + 1)); last; }
        }
        if (!defined $srv) {
            next if defined $only_server;
            ($srv, $label) = ('?', $key);
        }
        next if defined $only_server && $srv ne $only_server;
        push @out, [ $key, $srv, $label, $remaining ];
    }
    return sort { $a->[1] cmp $b->[1] || $a->[2] cmp $b->[2] } @out;
}

# Remove one blacklist key (nick or host) plus everything tied to it. True if it was active.
sub unban_key {
    my ($key) = @_;
    my $was = is_blacklisted($key);
    remove_from_blacklist($key);

    # Drop the host entry that was added together with this nick.
    my $hk = del_nick_host($key);
    if (defined $hk) {
        $was = 1 if is_blacklisted($hk);
        remove_from_blacklist($hk);
    }

    # A manual unban means "this was a mistake": forget the offence level as well.
    clear_offence($key);

    # Reset the per-user counters so no stale state is left behind.
    foreach my $h (\%msg_times, \%notice_times, \%join_times, \%repeat_times, \%invite_times) {
        delete $h->{$_} foreach grep { index($_, $key . '|') == 0 } keys %$h;
    }
    delete $ctcp_times{$key};
    return $was ? 1 : 0;
}

# ------------------------------------------------------------------------------
# Housekeeping
# ------------------------------------------------------------------------------

sub prune_cb {
    my $now = time();

    foreach my $pair ([\%msg_times, 5], [\%notice_times, 5], [\%ctcp_times, 5],
                      [\%repeat_times,  opt_int('repeat_window')],
                      [\%nick_times,    opt_int('nick_window')],
                      [\%join_times,    opt_int('cycle_window')],
                      [\%invite_times,  opt_int('invite_window')],
                      [\%channel_msgs,  opt_int('msg_panic_window')],
                      [\%channel_joins, 3]) {
        my ($h, $window) = @$pair;
        foreach my $k (keys %$h) {
            @{$h->{$k}} = grep { $_ > $now - $window } @{$h->{$k}};
            delete $h->{$k} if !@{$h->{$k}};
        }
    }

    foreach my $pair ([\%global_repeat, opt_int('global_repeat_window')],
                      [\%clone_nicks,   opt_int('clone_window')]) {
        my ($h, $window) = @$pair;
        foreach my $k (keys %$h) {
            my $set = $h->{$k};
            delete $set->{$_} foreach grep { $set->{$_} <= $now - $window } keys %$set;
            delete $h->{$k} if !%$set;
        }
    }

    my $grace = opt_int('split_grace');
    foreach my $k (keys %split_nicks) {
        delete $split_nicks{$k} if $now - $split_nicks{$k} > $grace;
    }

    my $pt = opt_int('probation_time');
    foreach my $k (keys %first_seen) {
        delete $first_seen{$k} if $now - $first_seen{$k} > $pt;
    }

    foreach my $k (keys %blacklist) {
        delete $blacklist{$k} if $blacklist{$k} <= $now;
    }
    foreach my $k (keys %nick_host) {
        del_nick_host($k) if !exists $blacklist{$k} && !exists $blacklist{$nick_host{$k}};
    }
    foreach my $k (keys %batches) {
        delete $batches{$k} if $now - $batches{$k}[1] > 600;
    }
    foreach my $k (keys %trusted_seen) {
        delete $trusted_seen{$k} if $now - $trusted_seen{$k}{t} > $TRUSTED_MEMORY;
    }
    foreach my $k (keys %ops_warned) {
        delete $ops_warned{$k} if $ops_warned{$k} < $now - 300;
    }

    my $decay = opt_int('escalation_decay');
    if ($decay > 0) {
        foreach my $k (keys %offences) {
            delete $offences{$k} if $now - $offences{$k}[1] > $decay && !exists $blacklist{$k};
        }
        db_do("DELETE FROM offences WHERE last <= ?", undef, $now - $decay);
    }
    db_do("DELETE FROM blacklist WHERE expires <= ?", undef, $now);

    return weechat::WEECHAT_RC_OK;
}

# ------------------------------------------------------------------------------
# /bastion command
# ------------------------------------------------------------------------------

# Add or remove one item of a comma-separated option.
# add: 1 = added, 0 = was already there, -1 = value rejected.  del: 1 = removed, 0 = not found.
sub csv_modify {
    my ($optname, $action, $value) = @_;
    my @items = csv(opt($optname));
    my $lv = lc $value;

    if ($action eq 'add') {
        return 0 if grep { lc($_) eq $lv } @items;
        return set_option($optname, join(',', @items, $value)) ? 1 : -1;
    }
    my @rest = grep { lc($_) ne $lv } @items;
    return 0 if @rest == @items;
    return set_option($optname, join(',', @rest)) ? 1 : -1;
}

sub bastion_status {
    my ($buffer) = @_;
    my $p = sub { weechat::print($buffer, sprintf(' %-22s%s', $_[0] . ':', $_[1])); };
    my $lim = sub { my ($n, $text) = @_; return $n ? $text : 'disabled'; };

    my $storage = $dbh ? 'SQLite3 (persistent)' : 'RAM only (volatile)';
    my $active  = scalar grep { $blacklist{$_} > time() } keys %blacklist;

    weechat::print($buffer, '');
    weechat::print($buffer, "=== bastion.pl v$VERSION status (settings: /fset bastion) ===");
    $p->('Storage',             $storage);
    $p->('History',             scalar(@incident_history) . ' / ' . opt('history_size') . ' entries, '
                                . (opt('history_persistent') eq 'on' ? 'persistent (perl/bastion.history)' : 'memory only'));
    $p->('Blacklist entries',   $active . (opt('blacklist_by_host') eq 'on' ? ' (incl. hosts)' : ''));
    $p->('Escalation',          opt('escalation') eq 'on'
         ? 'on (cap ' . (opt_int('escalation_max') ? fmt_span(opt_int('escalation_max')) : 'none') . ', decay '
           . (opt_int('escalation_decay') ? fmt_span(opt_int('escalation_decay')) : 'never') . ', '
           . scalar(keys %offences) . ' offenders tracked)'
         : 'off');
    $p->('Base durations',      'flood ' . fmt_span(opt_int('duration_flood')) . ', repeat ' . fmt_span(opt_int('duration_repeat'))
                                . ', content ' . fmt_span(opt_int('duration_content')) . ', cycle ' . fmt_span(opt_int('duration_cycle'))
                                . ', nick ' . fmt_span(opt_int('duration_nick')));
    weechat::print($buffer, ' -- flood --');
    $p->('Rate limit',          $lim->(opt_int('user_rate_limit'), opt('user_rate_limit') . ' msgs / 5s'));
    $p->('Repeats',             $lim->(opt_int('max_repeats'), opt('max_repeats') . ' / ' . opt('repeat_window') . 's (min ' . opt('repeat_min_length') . ' letters)'));
    $p->('Botnet repeats',      $lim->(opt_int('max_global_repeats'), opt('max_global_repeats') . ' nicks / ' . opt('global_repeat_window') . 's'));
    $p->('Notices',             opt('notice_policy') . (opt('notice_policy') eq 'filter' ? ' (' . opt('max_notices') . ' / 5s)' : ''));
    $p->('CTCP / DCC',          opt('max_ctcp') . ' requests / 5s, DCC ' . (opt('block_dcc') eq 'on' ? 'blocked' : 'allowed'));
    $p->('Invites',             opt('invite_policy') . (opt('invite_policy') eq 'filter' ? ' (' . opt('max_invites') . ' / ' . opt('invite_window') . 's)' : ''));
    weechat::print($buffer, ' -- content --');
    $p->('Mass-highlight',      $lim->(opt_int('max_highlights'), opt('max_highlights') . ' channel nicks'));
    $p->('Badwords',            scalar(csv(opt('badwords'))) . ' words' . (opt('badwords_regex') ne '' ? ' + regex' : '')
                                . ', mode ' . opt('badwords_mode') . ', whole words ' . opt('badwords_whole_words')
                                . ', scope ' . opt('badwords_scope'));
    $p->('Links',               'max ' . (opt_int('max_urls') || 'unlimited') . ' per message, blocklist ' . scalar(csv(opt('url_blocklist')))
                                . ' domains, channel ads ' . (opt('block_channel_ads') eq 'on' ? 'blocked' : 'allowed')
                                . ', max channels ' . (opt_int('max_channel_mentions') || 'unlimited'));
    $p->('Caps / length / zalgo', 'caps ' . $lim->(opt_int('max_caps_ratio'), opt('max_caps_ratio') . '% from ' . opt('caps_min_length') . ' letters')
                                . ', length ' . $lim->(opt_int('max_msg_length'), opt('max_msg_length'))
                                . ', zalgo ' . $lim->(opt_int('max_combining_run'), 'run > ' . opt('max_combining_run')));
    weechat::print($buffer, ' -- joins and nicks --');
    $p->('Cycle limit',         opt('max_cycles') . ' joins / ' . opt('cycle_window') . 's');
    $p->('Redirect channel',    (opt('forward_channel') || 'disabled') . ' (ban for ' . opt('forward_duration') . 's)');
    $p->('Active forward-bans', scalar(keys %forwarded));
    $p->('Clone nicks',         $lim->(opt_int('max_nick_clones'), opt('max_nick_clones') . ' nicks / ' . opt('clone_window') . 's'));
    $p->('Nick-change limit',   $lim->(opt_int('max_nick_changes'), opt('max_nick_changes') . ' / ' . opt('nick_window') . 's'));
    $p->('Netsplit grace',      $lim->(opt_int('split_grace'), opt('split_grace') . 's (' . scalar(keys %split_nicks) . ' nicks tracked)'));
    $p->('Panic (joins)',       $lim->(opt_int('panic_threshold'), opt('panic_threshold') . ' joins / 3s, release after ' . opt('panic_duration') . 's'));
    $p->('Panic (messages)',    $lim->(opt_int('msg_panic_threshold'), opt('msg_panic_threshold') . ' msgs / ' . opt('msg_panic_window') . 's'));
    $p->('Panic active in',     join(', ', sort keys %panic_active) || 'none');
    $p->('Probation',           $lim->(opt_int('probation_time'), opt('probation_time') . 's, strict limits ' . opt('probation_strict_limits')
                                . ', block links ' . opt('probation_block_urls') . ', unregistered ' . opt('probation_unregistered')));
    weechat::print($buffer, ' -- trust and actions --');
    $p->('Follow nick changes', opt('track_nick_changes'));
    $p->('Whitelist',           scalar(csv(opt('whitelist_nicks'))) . ' nicks, ' . scalar(csv(opt('whitelist_masks'))) . ' masks, '
                                . scalar(csv(opt('whitelist_accounts'))) . ' accounts (strict: ' . opt('whitelist_strict') . ')');
    $p->('Trusted statuses',    trusted_set() ne '' ? trusted_set() : 'none');
    $p->('Auto-kick',           opt('auto_kick') . ', ops check: ' . opt('check_ops'));
}

sub bastion_cmd_cb {
    my ($data, $buffer, $args) = @_;
    my ($cmd, $target) = split(/\s+/, $args // '', 2);
    $cmd = lc($cmd // '');

    if ($cmd eq 'history') {
        my $arg = defined $target ? lc($target) : '';
        $arg =~ s/^\s+|\s+$//g;

        if ($arg eq 'clear') {
            my $n = scalar @incident_history;
            @incident_history = ();
            history_rewrite();
            weechat::print($buffer, "bastion: history cleared ($n entries removed" . (opt('history_persistent') eq 'on' ? ', file emptied' : '') . ').');
            return weechat::WEECHAT_RC_OK;
        }
        if ($arg ne '' && $arg !~ /^\d+$/) {
            weechat::print($buffer, 'bastion: Usage: /bastion history [count|clear]');
            return weechat::WEECHAT_RC_OK;
        }

        my @show = @incident_history;
        @show = @show[ ($#show - $arg + 1 > 0 ? $#show - $arg + 1 : 0) .. $#show ] if $arg ne '' && $arg > 0 && @show > $arg;

        weechat::print($buffer, '');
        weechat::print($buffer, '=== bastion.pl incident history (' . scalar(@show) . ' of ' . scalar(@incident_history)
                                . ' entries, max ' . opt('history_size') . (opt('history_persistent') eq 'on' ? ', persistent' : ', memory only') . ') ===');
        if (!@show) {
            weechat::print($buffer, ' No incidents logged.');
        } else {
            weechat::print($buffer, " $_") foreach @show;
        }
    }
    elsif ($cmd eq 'status') {
        bastion_status($buffer);
    }
    elsif ($cmd eq 'list') {
        my $all    = (defined $target && $target =~ /^all\b/i) ? 1 : 0;
        my $server = weechat::buffer_get_string($buffer, 'localvar_server');
        if (!$all && (!defined $server || $server eq '')) {
            weechat::print($buffer, 'bastion: Run this in an IRC server or channel buffer, or use /bastion list all');
            return weechat::WEECHAT_RC_OK;
        }

        my @entries = blacklist_entries($all ? undef : $server);
        @list_snapshot = map { [ $_->[0], $_->[1], $_->[2] ] } @entries;

        weechat::print($buffer, '');
        weechat::print($buffer, '=== bastion.pl blacklist' . ($all ? ' (all servers)' : " ($server)") . ' ===');
        if (!@entries) {
            weechat::print($buffer, ' No active blacklist entries.');
        } else {
            foreach my $i (0 .. $#entries) {
                my ($key, $srv, $label, $remaining) = @{ $entries[$i] };
                my $type = ($label =~ /^\@/) ? 'host' : 'nick';
                my $lvl  = offence_count($key);
                my $line = sprintf(' %3d.  %-4s  %-32s  %-9s%s%s',
                    $i + 1, $type, $label, fmt_remaining($remaining), $all ? "  [$srv]" : '',
                    $lvl > 1 ? "  (offence #$lvl)" : '');
                $line =~ s/\s+$//;
                weechat::print($buffer, $line);
            }
            weechat::print($buffer, ' Remove entries with: /bastion unban <number> [<number> ...]');
        }
    }
    elsif ($cmd eq 'unban') {
        if (!defined $target || $target eq '') {
            weechat::print($buffer, 'bastion: Please specify a nickname, host or entry number. Usage: /bastion unban <nickname|@host|number> [...]');
            return weechat::WEECHAT_RC_OK;
        }

        my $server = weechat::buffer_get_string($buffer, 'localvar_server');

        foreach my $t (split /\s+/, $target) {
            next if $t eq '';

            if ($t =~ /^\d+$/) {
                # Entry number from the last "/bastion list"
                if (!@list_snapshot) {
                    weechat::print($buffer, 'bastion: No list available yet. Run /bastion list first.');
                    last;
                }
                my $entry = ($t >= 1) ? $list_snapshot[$t - 1] : undef;
                if (!defined $entry) {
                    weechat::print($buffer, "bastion: There is no entry number $t in the last list.");
                    next;
                }
                my ($key, $srv, $label) = @$entry;
                if (unban_key($key)) {
                    weechat::print($buffer, "bastion: Entry $t ('$label' on '$srv') has been removed from the blacklist.");
                } else {
                    weechat::print($buffer, "bastion: Entry $t ('$label' on '$srv') is no longer blacklisted.");
                }
                next;
            }

            if (!defined $server || $server eq '') {
                weechat::print($buffer, 'bastion: Run this command in an IRC server or channel buffer.');
                last;
            }

            my $key = ($t =~ /\@(.+)\z/) ? $server . '_@' . lc($1) : user_key($server, $t);
            if (unban_key($key)) {
                weechat::print($buffer, "bastion: '$t' has been removed from the blacklist on server '$server'.");
            } else {
                weechat::print($buffer, "bastion: '$t' is not blacklisted on server '$server'. Nothing to unban.");
            }
        }
    }
    elsif ($cmd eq 'ban') {
        my $server = weechat::buffer_get_string($buffer, 'localvar_server');
        if (!defined $server || $server eq '') {
            weechat::print($buffer, 'bastion: Run this command in an IRC server or channel buffer.');
            return weechat::WEECHAT_RC_OK;
        }
        my ($who, $dur) = split /\s+/, ($target // ''), 2;
        if (!defined $who || $who eq '') {
            weechat::print($buffer, 'bastion: Usage: /bastion ban <nickname|@host> [duration, e.g. 90, 30m, 2h, 7d]');
            return weechat::WEECHAT_RC_OK;
        }
        my $secs = (defined $dur && $dur ne '') ? parse_duration($dur) : opt_int('duration_content');
        if (!defined $secs) {
            weechat::print($buffer, "bastion: '$dur' is not a valid duration. Use seconds or a number with s, m, h or d (max 365d).");
            return weechat::WEECHAT_RC_OK;
        }

        my $is_host = ($who =~ /\@(.+)\z/) ? 1 : 0;
        if (!$is_host && is_whitelisted($server, undef, $who, undef, undef)) {
            weechat::print($buffer, "bastion: '$who' is on the whitelist and cannot be blacklisted. Remove the whitelist entry first.");
            return weechat::WEECHAT_RC_OK;
        }
        my $key = $is_host ? $server . '_@' . lc($1) : user_key($server, $who);
        add_to_blacklist($key, $secs);
        log_incident($server, $who, 'blacklisted by hand - messages hidden for ' . fmt_span($secs));
        weechat::print($buffer, "bastion: '$who' is blacklisted on server '$server' for " . fmt_span($secs) . '.');
    }
    elsif ($cmd eq 'badword') {
        my ($sub, $arg) = split /\s+/, ($target // ''), 2;
        $sub = lc($sub // '');
        $arg =~ s/^\s+|\s+$//g if defined $arg;

        if ($sub eq 'list') {
            my @w = csv(opt('badwords'));
            weechat::print($buffer, 'bastion: ' . (@w ? scalar(@w) . ' banned words: ' . join(', ', @w) : 'no banned words.')
                                    . (opt('badwords_regex') ne '' ? " Regex: " . opt('badwords_regex') : ''));
        }
        elsif ($sub eq 'add' || $sub eq 'del') {
            if (!defined $arg || $arg eq '') {
                weechat::print($buffer, "bastion: Usage: /bastion badword $sub <word or phrase>");
            } elsif ($arg =~ /,/) {
                weechat::print($buffer, 'bastion: A banned word must not contain a comma.');
            } else {
                my $rc = csv_modify('badwords', $sub, $arg);
                weechat::print($buffer,
                    $rc < 0 ? "bastion: Could not change the badwords option."
                  : $sub eq 'add' ? ($rc ? "bastion: '$arg' added to the badwords." : "bastion: '$arg' is already a banned word.")
                  :                 ($rc ? "bastion: '$arg' removed from the badwords." : "bastion: '$arg' is not in the badwords."));
            }
        }
        else {
            weechat::print($buffer, 'bastion: Usage: /bastion badword add <word> | del <word> | list');
        }
    }
    elsif ($cmd eq 'whitelist') {
        my ($sub, $arg) = split /\s+/, ($target // ''), 2;
        $sub = lc($sub // '');
        $arg =~ s/^\s+|\s+$//g if defined $arg;

        if ($sub eq 'list') {
            my @e = whitelist_entries();
            weechat::print($buffer, 'bastion: whitelist: '
                . (@e ? join(', ', map { ($_->[0] eq 'account' ? 'account:' : '') . $_->[1] } @e) : 'empty')
                . ' (channel statuses "' . trusted_set() . '" are trusted as well)');
        }
        elsif ($sub eq 'add' || $sub eq 'del') {
            if (!defined $arg || $arg eq '') {
                weechat::print($buffer, "bastion: Usage: /bastion whitelist $sub <nick | hostmask | account:name>");
            } elsif ($arg =~ /[,\s]/) {
                weechat::print($buffer, 'bastion: An entry must not contain commas or spaces.');
            } elsif ($sub eq 'add') {
                my ($optname, $value, $type);
                if    ($arg =~ /^account:(.+)$/i) { ($optname, $value, $type) = ('whitelist_accounts', $1, 'account'); }
                elsif ($arg =~ /[!\@*?]/)         { ($optname, $value, $type) = ('whitelist_masks',    $arg, 'hostmask'); }
                else                              { ($optname, $value, $type) = ('whitelist_nicks',    $arg, 'nick'); }
                my $rc = csv_modify($optname, 'add', $value);
                weechat::print($buffer,
                    $rc < 0 ? 'bastion: Could not change the whitelist.'
                  : $rc     ? "bastion: '$value' added to the whitelist as $type."
                  :           "bastion: '$value' is already on the whitelist as $type.");
                weechat::print($buffer, 'bastion: Note: a bare nick can be impersonated. A hostmask or account:<name> entry is safer.')
                    if $rc > 0 && $type eq 'nick' && opt('whitelist_strict') ne 'on';
            } else {
                my $value = $arg;
                $value = $1 if $value =~ /^account:(.+)$/i;
                my $removed = 0;
                foreach my $optname (qw(whitelist_nicks whitelist_masks whitelist_accounts)) {
                    $removed = 1 if csv_modify($optname, 'del', $value) > 0;
                }
                weechat::print($buffer, $removed ? "bastion: '$value' removed from the whitelist."
                                                 : "bastion: '$value' is not on the whitelist.");
            }
        }
        else {
            weechat::print($buffer, 'bastion: Usage: /bastion whitelist add <entry> | del <entry> | list');
        }
    }
    else {
        weechat::print($buffer, "bastion: Unknown command. Use 'status', 'history', 'list', 'unban', 'ban', 'badword' or 'whitelist'. See /help $PRGNAME");
    }

    return weechat::WEECHAT_RC_OK;
}
