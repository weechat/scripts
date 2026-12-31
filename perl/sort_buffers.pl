#
# SPDX-FileCopyrightText: 2011-2026 Nils Görs <weechatter@arcor.de>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# irc-buffers will be sorted alphabetically or in reverse order
#
# Development is currently hosted at
# https://github.com/weechatter/weechat-scripts
#
# 2026-12-29, nils_2:
#     version 0.5: move buffers without switching to them: hotlist, read marker and
#                : current buffer are kept, sort is a lot faster
#                : fix position of core and server buffers, keep merged buffers together
#                : ignore case, use option "sort_order" with "server_wide" off
#                : fix start position given as argument, other buffers are moved to the end
#                : add option "pinned" (buffers at a fixed position)
#                : ignore accents (#ärger is sorted like #arger), sort also renamed buffers
#                : sort only once if many buffers are opened at same time
#                : add SPDX copyright and license tags, code cleanup
# 2011-04-14, nils_2:
#     version 0.1: initial release
# 2013-07-16, prurigro:
#     version 0.2: fixed sorting duplicate channel names on different servers
# 2013-07-20, nils_2:
#     version 0.3: add options for script on hook_signal("buffer_opened")
#                : fix bug when irc.look.server_buffer was independent
# 2013-11-24, prurigro:
#     version 0.4: when sorting by server, duplicate channel names don't
#                : get placed with the wrong server 50% of the time

use strict;
use warnings;
use Encode qw(decode);

# optional, used to ignore accents (module is included in Perl)
my $has_normalize = eval { require Unicode::Normalize; 1 };

my $SCRIPT_NAME    = 'sort_buffers';
my $SCRIPT_AUTHOR  = 'Nils Görs <weechatter@arcor.de>';
my $SCRIPT_VERSION = '0.5';
my $SCRIPT_LICENSE = 'GPL-3.0-or-later';
my $SCRIPT_DESC    = 'irc-buffers will be sorted alphabetically or in reverse order';

# option: [default value, description]
my %defaults = (
    'sort_order'  => ['default', 'sort buffers in "default" or "reverse" order; used only if option "hook_signal" is on'],
    'server_wide' => ['on', 'sort channels of all servers together (on) or server by server (off); used only if option "hook_signal" is on'],
    'hook_signal' => ['off', 'sort buffers each time a buffer is opened or renamed, or closed if option "pinned" is used (on/off)'],
    'pinned'      => ['', 'comma separated list of buffers with a fixed position, with format "name" (right after core buffer, in order of the list) or "name;number"; wildcard "*" is allowed, case is ignored, for example: "libera.#weechat;3,libera.#python;4,oftc.*"'],
);
my %options = map { $_ => $defaults{$_}[0] } keys %defaults;

# delay before sort, when buffers are opened (milliseconds)
my $SORT_DELAY = 200;
my $timer = '';

# order of buffers
my ($RANK_CORE, $RANK_SERVERS, $RANK_CHAT, $RANK_OTHER) = (0 .. 3);

# ------------------------------[ buffers ]----------------------------------
# return string used to sort: lower case, without accents
sub get_sort_string {
    my $string = lc(decode('UTF-8', $_[0]));
    if ($has_normalize) {
        $string = Unicode::Normalize::NFD($string);
        $string =~ s/\p{Mn}//g;
    }
    return $string;
}

# return list of groups: buffers with same number are merged and must be kept together
sub get_groups {
    my %groups;
    my $infolist = weechat::infolist_get('buffer', '', '');
    while (weechat::infolist_next($infolist)) {
        my $pointer = weechat::infolist_pointer($infolist, 'pointer');
        my $number = weechat::infolist_integer($infolist, 'number');
        my $name = weechat::infolist_string($infolist, 'name');
        my $type = weechat::buffer_get_string($pointer, 'localvar_type');
        my $server = weechat::buffer_get_string($pointer, 'localvar_server');
        my $channel = weechat::buffer_get_string($pointer, 'localvar_channel');
        my %buffer = (
            pointer => $pointer,
            core    => weechat::infolist_string($infolist, 'full_name') eq 'core.weechat',
            server  => $server ne '' && $type eq 'server',
            chat    => $server ne '' && $type =~ /^(?:server|channel|private)$/,
            names   => [$name, weechat::infolist_string($infolist, 'full_name'), $channel],
            sort_server => get_sort_string($server),
            sort_name   => get_sort_string($channel ne '' ? $channel : $name),
        );
        push @{$groups{$number}}, \%buffer;
    }
    weechat::infolist_free($infolist);
    return map { { number => $_, buffers => $groups{$_} } } sort { $a <=> $b } keys %groups;
}

# set sort keys of group, using its most important buffer
sub set_sort_keys {
    my ($group, $all) = @_;
    my @buffers = @{$group->{buffers}};
    my @servers = grep { $_->{server} } @buffers;
    my ($chat) = grep { $_->{chat} } @buffers;
    my $first = $servers[0] || $chat || $buffers[0];

    if (grep { $_->{core} } @buffers) {
        $group->{rank} = $RANK_CORE;
    }
    elsif (@servers && ($all || @servers > 1)) {
        $group->{rank} = $RANK_SERVERS;
    }
    else {
        $group->{rank} = $chat ? $RANK_CHAT : $RANK_OTHER;
    }
    $group->{sort_server} = $first->{sort_server};
    $group->{sort_name} = $first->{sort_name};
    # server buffer is always displayed before its channels, also in reverse order
    $group->{is_channel} = @servers ? 0 : 1;
    return;
}

# return true if one buffer of group matches the mask
sub group_match {
    my ($group, $mask) = @_;
    foreach my $name (map { @{$_->{names}} } @{$group->{buffers}}) {
        return 1 if ($name ne '' && weechat::string_match($name, $mask, 0));
    }
    return 0;
}

# return false if gaps are allowed between numbers of buffers
sub auto_renumber {
    my $option = weechat::config_get('weechat.look.buffer_auto_renumber');
    return $option eq '' || weechat::config_boolean($option);
}

# return hash with number => group, with core and pinned buffers at their position
sub place_groups {
    my ($sorted, $numbers, $start) = @_;
    my @groups = @$sorted;
    my $renumber = auto_renumber();
    my %exists = map { $_ => 1 } @$numbers;
    my (%result, %reserved);

    # without automatic renumber, any number can be used
    my $is_free = sub { return !$result{$_[0]} && (!$renumber || $exists{$_[0]}) };

    # core buffer is always first
    if (@groups && $groups[0]{rank} == $RANK_CORE) {
        $result{$renumber ? $numbers->[0] : $start} = shift @groups;
    }

    # a buffer uses the first entry of list matching its name
    my (@fixed, @first);
    foreach my $entry (split(/,/, $options{pinned})) {
        $entry =~ s/^\s+|\s+$//g;
        my ($mask, $number) = $entry =~ /^(.*?)\s*;\s*([0-9]{1,5})$/ ? ($1, $2) : ($entry, undef);
        next if ($mask eq '');
        my @match = grep { group_match($_, $mask) } @groups;
        @groups = grep { !group_match($_, $mask) } @groups;
        if (defined $number) {
            $number = $start if ($number < $start);
            # without automatic renumber, number is kept free if the buffer is not opened
            $reserved{$number} = 1 if (!$renumber);
            push @fixed, map { [$_, $number] } @match;
        }
        else {
            push @first, @match;
        }
    }

    # pinned buffers: exact number, or next free one if it is already used
    my (@used, @too_high);
    foreach my $pinned (@fixed) {
        my ($group, $number) = @$pinned;
        if ($is_free->($number)) {
            $result{$number} = $group;
        }
        else {
            push @used, $pinned;
        }
    }
    foreach my $pinned (@used) {
        my ($group, $number) = @$pinned;
        my $last = $renumber ? $numbers->[-1] : $number + keys(%result) + keys(%reserved) + 1;
        $number++ while ($number <= $last && (!$is_free->($number) || $reserved{$number}));
        if ($number <= $last) {
            $result{$number} = $group;
        }
        else {
            push @too_high, $pinned;
        }
    }

    # number too high (only with automatic renumber): use last numbers
    my @free = grep { $is_free->($_) } @$numbers;
    foreach my $pinned (sort { $b->[1] <=> $a->[1] } reverse @too_high) {
        $result{pop @free} = $pinned->[0];
    }

    # other buffers: use existing numbers, then new ones (if numbers are reserved)
    @free = grep { $is_free->($_) && !$reserved{$_} } @$numbers;
    my $next = @$numbers ? $numbers->[-1] : 0;
    foreach my $group (@first, @groups) {
        my $number = shift @free;
        if (!defined $number) {
            do { $next++ } while ($result{$next} || $reserved{$next});
            $number = $next;
        }
        $result{$number} = $group;
    }
    return %result;
}

# sort buffers; buffers with a number lower than $start are not moved
sub sort_buffers {
    my ($all, $reverse, $start) = @_;

    my @groups = grep { $_->{number} >= $start } get_groups();
    # numbers may have gaps (see option weechat.look.buffer_auto_renumber)
    my @numbers = map { $_->{number} } @groups;
    set_sort_keys($_, $all) foreach @groups;

    my $order = $reverse ? -1 : 1;
    my @sorted = sort {
        $a->{rank} <=> $b->{rank}
            || ($all ? 0 : $order * ($a->{sort_server} cmp $b->{sort_server}))
            || $a->{is_channel} <=> $b->{is_channel}
            || $order * ($a->{sort_name} cmp $b->{sort_name})
            || $order * ($a->{sort_server} cmp $b->{sort_server})
            || $a->{number} <=> $b->{number}
    } @groups;

    my %result = place_groups(\@sorted, \@numbers, $start);
    foreach my $number (sort { $a <=> $b } keys %result) {
        my $group = $result{$number};
        my $pointer = $group->{buffers}[0]{pointer};
        if (weechat::buffer_get_integer($pointer, 'number') != $number) {
            weechat::buffer_set($pointer, 'number', $number);
        }
    }
    return;
}

# -----------------------------[ callbacks ]---------------------------------
sub sort_buffers_cmd {
    my ($data, $buffer, $args) = @_;
    my ($all, $reverse, $start) = (0, 0, 1);

    foreach my $arg (split(' ', $args)) {
        if ($arg eq 'all') {
            $all = 1;
        }
        elsif ($arg eq 'reverse') {
            $reverse = 1;
        }
        elsif ($arg =~ /^[1-9][0-9]*$/) {
            $start = $arg;
        }
        else {
            weechat::print('', weechat::prefix('error') . "$SCRIPT_NAME: unknown argument \"$arg\"");
            return weechat::WEECHAT_RC_OK;
        }
    }
    sort_buffers($all, $reverse, $start);
    return weechat::WEECHAT_RC_OK;
}

sub schedule_sort {
    # wait a little: other buffers may be opened, and local variables are not yet set
    if ($options{hook_signal} eq 'on' && $timer eq '') {
        $timer = weechat::hook_timer($SORT_DELAY, 0, 1, 'timer_cb', '');
    }
    return;
}

sub buffer_signal_cb {
    schedule_sort();
    return weechat::WEECHAT_RC_OK;
}

sub buffer_closed_cb {
    # numbers of next buffers have changed: move pinned buffers to their position
    schedule_sort() if ($options{pinned} ne '');
    return weechat::WEECHAT_RC_OK;
}

sub timer_cb {
    $timer = '';
    if ($options{hook_signal} eq 'on') {
        sort_buffers($options{server_wide} eq 'on', $options{sort_order} eq 'reverse', 1);
    }
    return weechat::WEECHAT_RC_OK;
}

sub config_cb {
    my ($data, $name, $value) = @_;
    my $option = substr($name, length("plugins.var.perl.$SCRIPT_NAME."));
    if (exists $defaults{$option}) {
        # option removed with /unset: use default value
        $options{$option} = weechat::config_is_set_plugin($option) ? $value : $defaults{$option}[0];
        schedule_sort();
    }
    return weechat::WEECHAT_RC_OK;
}

sub init_options {
    foreach my $option (keys %defaults) {
        my ($default, $description) = @{$defaults{$option}};
        if (weechat::config_is_set_plugin($option)) {
            $options{$option} = weechat::config_get_plugin($option);
        }
        else {
            weechat::config_set_plugin($option, $default);
            $options{$option} = $default;
        }
        weechat::config_set_desc_plugin($option, "$description (default: \"$default\")");
    }
    return;
}

# -------------------------------[ init ]------------------------------------
if (weechat::register($SCRIPT_NAME, $SCRIPT_AUTHOR, $SCRIPT_VERSION, $SCRIPT_LICENSE, $SCRIPT_DESC, '', '')) {
    init_options();

    weechat::hook_command(
        $SCRIPT_NAME,
        $SCRIPT_DESC,
        '[all] [reverse] [<number>]',
        "    all: sort channels of all servers together (default: server by server)\n" .
        "reverse: sort in reverse order\n" .
        " number: first number to sort, buffers with a lower number are not moved\n" .
        "\n" .
        "Core buffer is always first. A server buffer is displayed before its channels, or all " .
        "server buffers before all channels with \"all\". Other buffers (not irc) are at the end. " .
        "Merged buffers are kept together.\n" .
        "\n" .
        "Buffers can have a fixed position with option \"pinned\": \"name\" (right after core " .
        "buffer) or \"name;number\". If the number is already used, the next free one is used:\n" .
        "  /set plugins.var.perl.$SCRIPT_NAME.pinned \"libera.#weechat;3,libera.#python;4,oftc.*\"\n" .
        "If option weechat.look.buffer_auto_renumber is off, gaps are allowed: the exact number " .
        "is used, and it is kept free if the buffer is not opened.\n" .
        "\n" .
        "Sort buffers each time a buffer is opened or renamed (or closed, if buffers are pinned):\n" .
        "  /set plugins.var.perl.$SCRIPT_NAME.hook_signal on\n" .
        "\n" .
        "Examples:\n" .
        "  Sort irc-buffers alphabetically, server by server\n" .
        "    /$SCRIPT_NAME\n" .
        "  Sort irc-buffers alphabetically, server-wide\n" .
        "    /$SCRIPT_NAME all\n" .
        "  Sort irc-buffers in reverse order, but do not move the first four buffers\n" .
        "    /$SCRIPT_NAME reverse 5",
        'all|reverse|%*',
        'sort_buffers_cmd', '');

    weechat::hook_config("plugins.var.perl.$SCRIPT_NAME.*", 'config_cb', '');
    weechat::hook_signal('buffer_opened', 'buffer_signal_cb', '');
    weechat::hook_signal('buffer_renamed', 'buffer_signal_cb', '');
    weechat::hook_signal('buffer_closed', 'buffer_closed_cb', '');
}
