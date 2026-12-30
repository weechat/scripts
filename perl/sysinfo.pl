#
# SPDX-FileCopyrightText: 2026 TehPeGaSuS <pegasus@computer4u.com>
# SPDX-FileCopyrightText: 2011-2026 Nils Görs <weechatter@arcor.de>
# SPDX-FileCopyrightText: 2015 Keridos <fuffzehn@gmail.com>
# SPDX-FileCopyrightText: 2013 Thomas Poechtrager <t.poechtrager@gmail.com>
# SPDX-FileCopyrightText: 2012 welwood08
# SPDX-FileCopyrightText: 2002-2005 David Rudie <d.rudie@gmail.com>
# SPDX-FileCopyrightText: 2003-2006 Travis Morgan <imbezol@criticaldamage.com>
#
# SPDX-License-Identifier: BSD-2-Clause
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions
# are met:
# 1. Redistributions of source code must retain the above copyright
#    notice, this list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED BY THE AUTHOR AND CONTRIBUTORS ``AS IS'' AND
# ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED.  IN NO EVENT SHALL THE AUTHOR OR CONTRIBUTORS BE LIABLE
# FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
# DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
# OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
# HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
# LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
# OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
# SUCH DAMAGE.
#
# based on sysinfo 2.81.24 by David Rudie and Travis Morgan
# ported to WeeChat (https://weechat.org/) by Nils Görs.
#
# Please report bugs here: https://github.com/weechat/scripts/issues
#
# 2026-12-30: 1.3 nils_2 <weechatter@arcor.de>
#           : add: items "temperature" and "swap" (Linux only)
#           : add: info "sysinfo", eg: /eval -n ${info:sysinfo,memory}
#           : add: battery support via /sys/class/power_supply, charging status
#           : add: distro detection via /etc/os-release
#           : change: memory usage is calculated like in "free" (MemAvailable)
#           : change: "df" runs in background, a hanging filesystem does not
#             block WeeChat anymore (needs WeeChat >= 0.3.7)
#           : change: use /proc and uname() instead of external commands
#           : change: network traffic with auto-scaled unit, bar item shows
#             the current speed
#           : change: items without a value are not displayed anymore
#           : fix: error messages of commands destroyed the display (closes #18)
#           : fix: "strict subs" error if script is not run under WeeChat, show
#             a useful message instead (closes #193)
#           : fix: empty cpu on aarch64 and other unhandled Linux architectures
#           : fix: disk usage ignored ZFS and counted /dev/shm, loop devices,
#             btrfs subvolumes, bind mounts and APFS volumes several times
#           : fix: "df" with wrapped lines and names with spaces
#           : fix: network interface name was not matched exactly (eth0/veth0),
#             only some interfaces were shown if 10 or more were set
#           : fix: option "text_dummy" was used as an unescaped regex
#           : fix: option "useshorthostname" had no effect
#           : fix: arguments of /sysinfo could overwrite options, /unset now
#             restores the default value
#           : fix: bar items "cpu" and "distro" depended on showcpu/showdistro,
#             "distro" did not show the name
#           : fix: slow reading of /proc files on machines with many cores
#           : fix: empty uptime during the first minute, trailing space
#           : fix: uptime, cpu frequency and page size on current macOS
#           : remove: support for IRIX, Cobalt and Mandrake
#           : code cleanup: "use warnings", one table for all items, no global
#             variables
# 2026-09-05: 1.2.3 TehPeGaSuS <pegasus@computer4u.com>
#           : fix: memoryusage() showed free memory mislabeled as used, and
#             the percentage could go negative, because the used/free values
#             were swapped in the final display/percent calculation
# 2026-09-05: 1.2.2 TehPeGaSuS <pegasus@computer4u.com>
#           : fix: memory usage broken (uninitialized values / division by 0,
#             closes #581) on kernel >= 6.x due to kernel version regex only
#             matching majors 3-5
#           : change: show memory/disk usage with an auto-scaled unit
#             (B/KB/MB/GB/TB) instead of hardcoded MB/GB
# 2025-04-22: 1.2.1 Sébastien Helleu <flashcode@flashtux.org>
#           : fix script license
# 2019-05-13: 1.2 nils_2 (freenode@nils_2)
#           : make script compatible with kernel 5.x
# 2019-03-17: 1.1 nils_2 (freenode@nils_2)
#           : fix: warning isn't numeric in subtraction
# 2016-03-23: 1.0 nils_2 (freenode@nils_2)
#           : fix: problem with armv7l Processor (eg cubietruck)
# 2015-05-16: 0.9 Keridos <fuffzehn@gmail.com>
#             add compatibility with linux kernel 4.x
# 2015-02-15: 0.8 nils_2 (freenode@nils_2)
#           : based on sysinfo 2.81.24 (Feb 10 2015)
# 2013-08-10: 0.7 nils_2 (freenode@nils_2)
#           : add: support of vcgencmd (eg raspberry pi)
# 2013-03-06: 0.6 Thomas Poechtrager <t.poechtrager@gmail.com>
#           : fixed memory usage
# 2012-11-15: 0.5 nils_2 (freenode@nils_2)
#           : based on sysinfo 2.81.21
#           : bug with "armv5tel" in sysinfo 2.81.21 fixed (Version bumped to 2.81.22 and sent to maintainer)
# 2012-01-07: 0.4 welwood08
#           : Fix distro+version for Ubuntu LTS
#           : version bumped to 0.4 and copyright status changed
# 2011-10-01: 0.3 nils_2 <weechatter@arcor.de>
#           : bar_item added (idea by Banton)
# 2011-09-27: 0.2 nils_2 <weechatter@arcor.de>
#           : recognition for linux kernel 3.x added
#           : option "channel" changed to "-channel"
# 2011-06-03: initial release
#           : ported to weechat by nils_2@freenode.#weechat
#           : based on sysinfo 2.81.16
#
# Development is currently hosted at
# https://github.com/weechatter/weechat-scripts

use POSIX qw(floor uname);
use Time::HiRes qw(time);
use strict;
use warnings;

if (!defined &weechat::register) {
    die("This script must be run under WeeChat.\nGet WeeChat now at: https://weechat.org/\n");
}

my $SCRIPT_NAME         = "sysinfo";
my $SCRIPT_VERSION      = "1.3";
my $SCRIPT_DESCR        = "provides a system info command";
my $SCRIPT_LICENSE      = "BSD-2-Clause";
my $SCRIPT_AUTHOR       = "Nils Görs <weechatter\@arcor.de>";

# default values in setup file (~/.weechat/plugins.conf)
my %default_options = (
                'showhostname'          => 'on',
                'useshorthostname'      => 'on',
                'showdistro'            => 'on',
                'showos'                => 'on',
                'showusers'             => 'on',
                'showcpu'               => 'on',
                'showtemperature'       => 'off',       # Linux only
                'showprocesses'         => 'on',
                'showuptime'            => 'on',
                'showloadaverage'       => 'on',
                'showbattery'           => 'off',       # Requires /sys/class/power_supply, /proc/apm or /proc/acpi/battery/
                'showmemoryusage'       => 'on',
                'showswapusage'         => 'off',       # Linux only
                'showdiskusage'         => 'on',
                'shownetworktraffic'    => 'off',
                'color'                 => 'default',
                'text_color'            => 'default',
                'nic'                   => '',
                'nicname'               => '',
                'baritems'              => 'memory',
                'refresh'               => '0',         # default : 0 = off
                'text_dummy'            => '-',
                'text_hostname'         => 'Host: ',
                'text_distro'           => 'Distro: ',
                'text_os'               => 'OS: ',
                'text_users'            => 'Users: ',
                'text_cpu'              => 'CPU: ',
                'text_temperature'      => 'Temperature: ',
                'text_processes'        => 'Processes: ',
                'text_uptime'           => 'Uptime: ',
                'text_loadaverage'      => 'Load Average: ',
                'text_battery'          => 'Battery: ',
                'text_memoryusage'      => 'Memory Usage: ',
                'text_swapusage'        => 'Swap Usage: ',
                'text_diskusage'        => 'Disk Usage: ',
                'text_network'          => 'Network: ',
);
my %options = %default_options;

my %desc_options = ('baritems'          => 'comma separated list with name(s) of systeminformation to be displayed in a bar',
                    'refresh'           => 'refresh rate in seconds for info-bar (0 means off)',
                    'nic'               => 'comma separated list to specify your NIC interface name(s) (wlan0,eth0,etc)',
                    'nicname'           => 'comma separated list with name(s) for interface(s) (wireless,cable,etc)',
                    'color'             => 'color for optionsname',
                    'text_color'        => 'text color for results',
                    'text_dummy'        => 'separator between different options',
                    'showtemperature'   => 'show cpu temperature (Linux only)',
                    'showswapusage'     => 'show swap usage (Linux only)',
);

# All available items, in order of the output of /sysinfo.
# To add a new item: add a line here, the two options above and the help text.
# The function gets 1 as argument if it is called for the bar.
my @items = (
    # name            option to enable        option for text      function
    [ 'hostname',    'showhostname',        'text_hostname',     \&hostname       ],
    [ 'os',          'showos',              'text_os',           \&osname         ],
    [ 'distro',      'showdistro',          'text_distro',       \&distro         ],
    [ 'cpu',         'showcpu',             'text_cpu',          \&cpu            ],
    [ 'temperature', 'showtemperature',     'text_temperature',  \&temperature    ],
    [ 'processes',   'showprocesses',       'text_processes',    \&processes      ],
    [ 'uptime',      'showuptime',          'text_uptime',       \&uptime         ],
    [ 'users',       'showusers',           'text_users',        \&users          ],
    [ 'loadaverage', 'showloadaverage',     'text_loadaverage',  \&loadaverage    ],
    [ 'battery',     'showbattery',         'text_battery',      \&battery        ],
    [ 'memory',      'showmemoryusage',     'text_memoryusage',  \&memoryusage    ],
    [ 'swap',        'showswapusage',       'text_swapusage',    \&swapusage      ],
    [ 'disk',        'showdiskusage',       'text_diskusage',    \&diskusage      ],
    [ 'network',     'shownetworktraffic',  'text_network',      \&networktraffic ],
);
my %item_by_name = map { $_->[0] => $_ } @items;

my $DF_TIMEOUT = 10 * 1000;                     # ms, for a hanging filesystem

my $color_reset     = '';
my $bar_item        = "";
my %Hooks           = ();
my $weechat_version = "";
my %requests        = ();                       # running "df" processes
my $request_id      = 0;
my $disk_usage      = "";                       # last known result of "df"
my $disk_time       = 0;                        # time of last result
my %net_last        = ();                       # nic => [time, bytes in, bytes out]
my %net_rate        = ();                       # nic => [bytes/s in, bytes/s out]
my ($cpu_name_cache, $distro_cache);

# -------------------------------[ system ]-------------------------------------
my ($os, $osn, $osv, undef, $osm) = uname();

my $darwin      = ($os eq "Darwin");
my $freebsd     = ($os eq "FreeBSD");
my $dragonfly   = ($os eq "DragonFly");
my $linux       = ($os eq "Linux");
my $netbsd      = ($os eq "NetBSD");
my $openbsd     = ($os eq "OpenBSD");
my $sun         = ($os eq "SunOS");

my $darwin9     = ($darwin && $osv =~ /^9\.\d+\.\d+/);
my $sysctl      = $darwin ? '/usr/sbin/sysctl' : '/sbin/sysctl';

my $is_jail = 0;
if ($freebsd) {
    my $jailed = run(qq{sysctl -n security.jail.jailed});
    $is_jail = ($jailed =~ /^1/);
}

# -------------------------------[ helper ]-------------------------------------
# run a command. error messages are discarded, otherwise they would destroy the
# display of WeeChat. LC_ALL: output must not be translated
sub run {
    my $command = shift;
    return `exec 2>/dev/null; LC_ALL=C; export LC_ALL; $command`;
}

# returns first number of a string or 0, eg if a command failed
sub number {
    my $string = shift;
    return defined $string && $string =~ /(\d+(?:\.\d+)?(?:e[+-]?\d+)?)/i ? $1 + 0 : 0;
}

# returns all lines of a file (without newline), nothing if file is not readable
sub openfile {
    my $file = shift;
    my @lines;
    if (open(my $fh, '<', $file)) {
        @lines = <$fh>;
        close($fh);
        chomp(@lines);
    }
    return @lines;
}

# returns first line of a file or ""
sub firstline {
    my ($line) = openfile(shift);
    return defined $line ? $line : "";
}

sub human_size {
    my $bytes = shift;
    my @units = ('B', 'KB', 'MB', 'GB', 'TB', 'PB');
    my $i = 0;
    while ($bytes >= 1024 && $i < $#units) {
        $bytes /= 1024;
        $i++;
    }
    return sprintf($i == 0 ? "%.0f%s" : "%.2f%s", $bytes, $units[$i]);
}

# used and total in bytes
sub format_usage {
    my ($used, $total) = @_;
    return "" if (!$total || $total <= 0);
    return human_size($used)."/".human_size($total).sprintf(" (%.2f%%)", $used / $total * 100);
}

sub split_list {
    return grep { $_ ne "" } split(/\s*,\s*/, shift);
}

# -------------------------------[ hostname, os, distro ]-------------------------------------
sub hostname {
    my $name = $osn;
    $name =~ s/\..*// if ($options{useshorthostname} eq "on");
    return $name;
}

sub osname {
    return "$os $osv/$osm";
}

sub distro {
    return "" if (!$linux);
    $distro_cache = detect_distro() if (!defined $distro_cache);
    return $distro_cache;
}

sub detect_distro {
    my @distros = (
        [ "Arch",         "/etc/arch-release"      ],
        [ "Gentoo",       "/etc/gentoo-release"    ],
        [ "Fedora Core",  "/etc/fedora-release"    ],
        [ "SUSE",         "/etc/SuSE-release"      ],
        [ "Slackware",    "/etc/slackware-version" ],
        [ "Debian",       "/etc/debian_version"    ],
        [ "Yellow Dog",   "/etc/yellowdog-release" ],
        [ "OpenFiler",    "/etc/distro-release"    ],
        [ "Red Hat",      "/etc/redhat-release"    ],
    );
    my ($name, $version) = ("", "");
    foreach (@distros) {
        next if (! -e $_->[1]);
        $name    = $_->[0];
        $version = firstline($_->[1]);
        $version =~ s/[^0-9]*([0-9.]+)[^0-9.]{0,1}.*/$1/;
        last;
    }
    if ($name eq "Debian") {
        my $issue = firstline("/etc/issue");
        if ($issue =~ /^Raspbian/) {
            $name    = "Raspbian";
            $version = $issue;
            $version =~ s/.* ([0-9.]*) .*/$1/;
        } elsif ($issue =~ /^OSMC:/) {
            $name    = "Open Source Media Center";
            $version = "";
        }
        foreach (openfile("/etc/lsb-release")) {
            next unless (/^DISTRIB_DESCRIPTION="?(.*?)"?\s*$/);
            my $description = $1;
            ($name    = $description) =~ s/ [0-9.]+.*$//;
            ($version = $description) =~ s/^\Q$name\E ?//;
        }
    }
    if ($name eq "Red Hat" && firstline("/etc/redhat-release") =~ /^CentOS/) {
        $name = "CentOS";
    }
    if ($name eq "SUSE") {
        my $release = firstline("/etc/SuSE-release");
        if ($release =~ /^openSUSE/) {
            $name = "openSUSE";
        } elsif ($release =~ /^SUSE Linux Enterprise Server/) {
            $name = "SLES";
        } elsif ($release =~ /^SUSE Linux Enterprise Desktop/) {
            $name = "SLED";
        }
    }
    # no (or only an outdated) match above: use os-release
    if ($name eq "" || $name =~ /^(Fedora Core|Red Hat|SUSE|openSUSE|SLES|SLED)$/) {
        my %os_release;
        foreach (openfile(-e "/etc/os-release" ? "/etc/os-release" : "/usr/lib/os-release")) {
            $os_release{$1} = $2 if (/^(\w+)=["']?(.*?)["']?\s*$/);
        }
        if ($os_release{NAME}) {
            $name    = $os_release{NAME};
            $version = defined $os_release{VERSION_ID} ? $os_release{VERSION_ID} : "";
        }
    }
    return join(" ", grep { $_ ne "" } ($name, $version));
}

# -------------------------------[ cpu ]-------------------------------------
# returns value of first line in /proc/cpuinfo which matches or ""
sub cpuinfo {
    my ($string, $cpuinfo) = @_;
    foreach (@$cpuinfo) {
        next unless (/$string/);
        my (undef, $value) = split(/: /, $_);
        return defined $value ? $value : "";
    }
    return "";
}

# returns (name, number of cpus)
sub cpu_linux {
    my @cpuinfo = openfile("/proc/cpuinfo");
    my $count   = scalar(grep { /^processor\s*:/ } @cpuinfo);
    my ($cpu, $model, $mhz);

    if ($osm eq "alpha") {
        $cpu    = cpuinfo("cpu\\s+: ", \@cpuinfo);
        $model  = cpuinfo("cpu model\\s+: ", \@cpuinfo)." (".cpuinfo("system type", \@cpuinfo).")";
        $mhz    = cpuinfo("cycle frequency \\[Hz\\]\\s+: ", \@cpuinfo);
        $mhz    =~ s/^(\d*).*/$1/;
        $cpu    = sprintf("%s %s (%.2f MHz)", $cpu, $model, ($mhz || 0) / 1000000);
        $count  = cpuinfo("cpus detected\\s+: ", \@cpuinfo);
    } elsif ($osm eq "arm") {
        $cpu    = cpuinfo("Processor\\s+: ", \@cpuinfo);
    } elsif ($osm =~ /^armv([678])l$/) {
        $cpu    = cpuinfo("model name\\s+: ", \@cpuinfo);
        $cpu    = cpuinfo("Processor\\s+: ", \@cpuinfo) if ($cpu eq "");
        $cpu    =~ s/-compatible//;
        $cpu    =~ s/processor //;
        $cpu    .= cpufreq_linux() if ($cpu ne "");
    } elsif ($osm =~ /^(i586|i686|x86_64)$/) {
        $cpu    = cpuinfo("model name\\s+: ", \@cpuinfo);
        $cpu    =~ s/(.+) CPU family\t+\d+MHz/$1/g;
        $cpu    =~ s/(.+) CPU .+GHz/$1/g;
        $mhz    = cpuinfo("cpu MHz\\s+: ", \@cpuinfo);
        $mhz    =~ s/^\s*//g;
        $cpu    .= " ($mhz MHz)" if ($mhz ne "");
    } elsif ($osm eq "ia64") {
        $cpu    = sprintf("%s %s (%.2f MHz)", cpuinfo("vendor\\s+: ", \@cpuinfo),
                          cpuinfo("family\\s+: ", \@cpuinfo), number(cpuinfo("cpu MHz\\s+: ", \@cpuinfo)));
    } elsif ($osm eq "mips") {
        $cpu    = cpuinfo("cpu\\s+: ", \@cpuinfo)." ".cpuinfo("cpu model\\s+: ", \@cpuinfo);
        $count  = 1;
    } elsif ($osm =~ /^parisc(64)?$/) {
        $cpu    = sprintf("%s %s (%.2f MHz)", cpuinfo("model name\\s+: ", \@cpuinfo),
                          cpuinfo("cpu\\s+: ", \@cpuinfo), number(cpuinfo("cpu MHz\\s+: ", \@cpuinfo)));
    } elsif ($osm =~ /^ppc(64)?$/) {
        $cpu    = cpuinfo("cpu\\s+: ", \@cpuinfo);
        $mhz    = cpuinfo("clock\\s+: ", \@cpuinfo);
        $mhz    =~ s/^(\d+\.\d{3})\d*\s*MHz/$1 MHz/;
        $cpu    =~ s/, altivec supported//;
        if ($cpu =~ /^(PPC)*9.+/) {
            $model = "IBM PowerPC G5";
        } elsif ($cpu =~ /^74.+/) {
            $model = "Motorola PowerPC G4";
        } else {
            $model = "IBM PowerPC G3";
        }
        $cpu    = "$model $cpu ($mhz)";
    } elsif ($osm =~ /^s390x?$/) {
        $cpu    = cpuinfo("vendor_id\\s+: ", \@cpuinfo);
        $count  = cpuinfo("processors\\s+: ", \@cpuinfo);
    } elsif ($osm =~ /^sh/) {
        $cpu    = cpuinfo("cpu family\\s+: ", \@cpuinfo)." ".cpuinfo("cpu type\\s+: ", \@cpuinfo).
                  " (".cpuinfo("cpu_clk\\s+: ", \@cpuinfo)." MHz)";
    } elsif ($osm =~ /^sparc(64)?$/) {
        $cpu    = cpuinfo("type\\s+: ", \@cpuinfo)." ".cpuinfo("cpu\\s+: ", \@cpuinfo).
                  " (".(hex(cpuinfo("Cpu0ClkTck\\s+: ", \@cpuinfo)) / 1000000)." MHz)";
        $count  = cpuinfo("ncpus active\\s+: ", \@cpuinfo);
    }

    # aarch64, riscv64, etc: /proc/cpuinfo has often no cpu name
    if (!defined $cpu || $cpu eq "") {
        $cpu_name_cache = cpu_name_linux(\@cpuinfo) if (!defined $cpu_name_cache);
        $cpu = $cpu_name_cache.cpufreq_linux();
    }
    return ($cpu, $count);
}

sub cpu_name_linux {
    my $cpuinfo = shift;
    my $name = cpuinfo("model name\\s+: ", $cpuinfo);
    if ($name eq "") {
        my %seen;
        $name = join(" + ", grep { $_ ne "-" && !$seen{$_}++ }
                map { /^\s*Model name:\s*(.*?)\s*$/ ? $1 : () } run(qq{lscpu}));
    }
    $name = cpuinfo("Model\\s+: ", $cpuinfo) if ($name eq "");
    $name = cpuinfo("Hardware\\s+: ", $cpuinfo) if ($name eq "");
    return $name ne "" ? $name : $osm;
}

sub cpufreq_linux {
    my $khz = firstline("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq");
    return $khz =~ /^\d+$/ ? sprintf(" (%.2f MHz)", $khz / 1000) : "";
}

# returns (name, number of cpus)
sub cpu_bsd {
    my @dmesg = openfile("/var/run/dmesg.boot");
    my ($cpu, $count) = ("", "");

    if ($osm eq "alpha" && !$openbsd) {
        ($cpu) = grep { /^COMPAQ/ } @dmesg;
        $cpu = "" if (!defined $cpu);
        ($cpu) = split(/, /, $cpu) if ($netbsd && $cpu ne "");
        return ($cpu, "");
    }
    if ($freebsd || $dragonfly) {
        if ($is_jail) {                         # full dmesg not available to jails
            $cpu = run(qq{sysctl -n hw.model});
            chomp($cpu);
        } else {
            $cpu = join("\n", grep { /CPU: / } @dmesg);
            $cpu =~ s/Warning:.*disabled//;
            $cpu =~ s/^CPU: //;
            $cpu =~ s/\s\d\.\d\dGHz//g;
            $cpu =~ s/\s*[^\s]*-class CPU//gi;
            $cpu =~ s/(\S*)-MHz/$1 MHz/gi;
            $cpu =~ s/@\s+//;
        }
    } elsif ($netbsd) {
        my ($line) = grep { !/apic/ } grep { /^v?cpu0.*MHz/ } @dmesg;
        if (defined $line) {
            (undef, $cpu) = split(/: /, $line);
            $cpu =~ s/, id.*//;
            my $mhz = $cpu;
            $mhz =~ s/.* ([.0-9]+) *MHz.*$/$1/;
            $cpu =~ s/,.*//;
            $cpu = "$cpu ($mhz MHz)";
        }
    } elsif ($openbsd) {
        my ($line) = grep { /[MG]Hz/ } grep { /cpu0: / } @dmesg;
        if (defined $line) {
            (undef, $cpu) = split(/: /, $line);
            $cpu =~ s/, / /;
            $cpu =~ s/([0-9.]* [MG]Hz)$/($1)/;
        }
    }
    $count = run(qq{$sysctl -n hw.ncpu});
    chomp($count);
    return ($cpu, $count);
}

sub cpu_sun {
    my ($cpu, $count) = ("", "");
    my $osp = run(qq{uname -p}); chomp($osp);
    if ($osv =~ /^5\.11/ || ($osv =~ /^5\.10/ && $osp =~ /i386/)) {
        $cpu    = run(qq{/usr/sbin/psrinfo -vp | tail -1}); chomp($cpu);
        my $mhz = run(qq{/usr/sbin/psrinfo -vp | grep MHz | awk '{ print "(" \$(NF-1) " " \$NF}' | tail -1}); chomp($mhz);
        $cpu    = "$cpu $mhz";
        $count  = run(qq{/usr/sbin/psrinfo -p}); chomp($count);
    }
    if ($osp =~ /sparc/) {
        $cpu    = run(qq{/usr/platform/${osm}/sbin/prtdiag | head -1}); chomp($cpu);
        $cpu    =~ s/.*\Q${osm}\E //;
        $count  = run(qq{/usr/sbin/psrinfo | wc -l}); chomp($count);
    }
    return ($cpu, $count);
}

sub cpu_darwin {
    my $cpu = run(qq{hostinfo | grep 'Processor type' | cut -f2 -d':'}); chomp($cpu);
    $cpu =~ s/^\s*(.+)\s*$/$1/g;
    if ($cpu =~ /^ppc7.+/) {
        $cpu = "Motorola PowerPC G4";
    } elsif ($cpu =~ /^ppc970/) {
        $cpu = "Motorola PowerPC G5";
    } elsif ($cpu =~ /^(i486|x86_64|arm64)/) {
        $cpu = run(qq{$sysctl -n machdep.cpu.brand_string}); chomp($cpu);
    }
    my $hz = run(qq{$sysctl -n hw.cpufrequency}); chomp($hz);
    $cpu = sprintf("%s (%.2f MHz)", $cpu, $hz / 1000000) if ($hz);     # not available on Apple Silicon
    my $count = run(qq{hostinfo | grep "physically available" | cut -f1 -d' '}); chomp($count);
    return ($cpu, $count);
}

sub cpu {
    my ($cpu, $count) = $linux  ? cpu_linux()
                      : $sun    ? cpu_sun()
                      : $darwin ? cpu_darwin()
                      :           cpu_bsd();
    return "" if (!defined $cpu || $cpu eq "");
    $cpu = "$1 x $cpu" if (defined $count && $count =~ /(\d+)/ && $1 > 1);
    $cpu =~ s/\s*@\s*\d*\.\d*\s*GHz//;
    $cpu =~ s/^\s+//;
    $cpu =~ s/\(R\)//gi;
    $cpu =~ s/\(tm\)//gi;
    $cpu =~ s/\([^(]*GenuineIntel[^)]*\)//;
    $cpu =~ s/\s*processor//gi;
    $cpu =~ s/\s*CPU//gi;
    $cpu =~ s/ +/ /g;
    return $cpu;
}

# -------------------------------[ temperature ]-------------------------------------
sub temperature {
    return "" if (!$linux);
    my $temp = "";
    # sensor inside of cpu
    foreach my $dir (glob("/sys/class/hwmon/hwmon*")) {
        next if (firstline("$dir/name") !~ /^(coretemp|k8temp|k10temp|zenpower|cpu_?thermal|soc_?thermal)$/);
        $temp = firstline("$dir/temp1_input");
        last if ($temp =~ /^-?\d+$/);
    }
    # thermal zones (eg raspberry pi), prefer cpu
    if ($temp !~ /^-?\d+$/) {
        my @zones = map { [ firstline("$_/type"), firstline("$_/temp") ] } glob("/sys/class/thermal/thermal_zone*");
        @zones = grep { $_->[1] =~ /^-?\d+$/ } @zones;
        my ($zone) = grep { $_->[0] =~ /cpu|pkg|soc/i } @zones;
        $zone = $zones[0] if (!defined $zone);
        return "" if (!defined $zone);
        $temp = $zone->[1];
    }
    return sprintf("%.1f°C", $temp / 1000);
}

# -------------------------------[ processes, uptime, users, load ]-------------------------------------
sub processes {
    if ($linux && opendir(my $dh, "/proc")) {
        my $count = scalar(grep { /^\d+$/ } readdir($dh));
        closedir($dh);
        return $count;
    }
    my $count = $sun ? run(qq{ps -e | grep -v PID | wc -l}) : run(qq{ps ax | grep -v PID | wc -l});
    $count =~ s/\s+//g;
    return $count;
}

sub uptime {
    my $seconds;
    if ($darwin9 || $sun) {
        my $uptime = run(qq{uptime}); chomp($uptime);
        if ($uptime =~ /day/) {
            $uptime =~ s/^.* ([0-9]*) day.* ([0-9]*):([0-9]*), .*$/$1d $2h $3m/;
        } elsif ($uptime =~ /min/) {
            $uptime =~ s/^.* ([0-9]*) min.*$/0d 0h $1m/;
        } else {
            $uptime =~ s/^.* ([0-9]*):([0-9]*),.*$/0d $1h $2m/;
        }
        return $uptime;
    } elsif ($linux) {
        ($seconds) = split(/ /, firstline("/proc/uptime"));
        return "" if (!defined $seconds);
    } else {
        my $boottime = run(qq{$sysctl -n kern.boottime}); chomp($boottime);
        $boottime = $1 if ($boottime =~ /\bsec\s*=\s*(\d+)/);           # { sec = 123, usec = 456 } ...
        return "" if ($boottime !~ /^\d+$/);
        $seconds = time() - $boottime;
    }
    $seconds = int($seconds);
    return $seconds."s" if ($seconds < 60);
    my $days    = floor($seconds / 86400);
    my $hours   = floor($seconds % 86400 / 3600);
    my $minutes = floor($seconds % 3600 / 60);
    my @result;
    push(@result, $days."d")    if ($days);
    push(@result, $hours."h")   if ($hours);
    push(@result, $minutes."m") if ($minutes);
    return join(" ", @result);
}

sub users {
    my $users = run(qq{uptime});
    return $users =~ /(\d+)\s+user/ ? $1 : "";
}

sub loadaverage {
    if ($linux) {
        my ($load) = split(/ /, firstline("/proc/loadavg"));
        return defined $load ? $load : "";
    }
    my $uptime = run(qq{uptime}); chomp($uptime);
    my (undef, $loads) = split(/averages*: /, $uptime, 2);
    return "" if (!defined $loads);
    my ($load) = $darwin ? split(/ +/, $loads, 2) : split(/, /, $loads, 2);
    return $load;
}

# -------------------------------[ battery ]-------------------------------------
# current kernels: /sys/class/power_supply/*/{type,scope,capacity,status}
sub battery_sysfs {
    my @result;
    foreach my $dir (glob("/sys/class/power_supply/*")) {
        next if (firstline("$dir/type") ne "Battery");
        next if (firstline("$dir/scope") eq "Device");                  # mouse, keyboard, etc
        my $capacity = firstline("$dir/capacity");
        my $status   = lc(firstline("$dir/status"));
        next if ($capacity eq "");
        push(@result, $capacity."%".($status ne "" && $status ne "unknown" ? " ($status)" : ""));
    }
    return join(" ", @result);
}

# old kernels
sub battery_acpi {
    my @result;
    foreach my $dir (glob("/proc/acpi/battery/*")) {
        my ($full) = map { /^last full capacity:\s+([0-9]+)/ ? $1 : () } openfile("$dir/info");
        my ($cur)  = map { /^remaining capacity:\s+([0-9]+)/ ? $1 : () } openfile("$dir/state");
        push(@result, sprintf("%.0f%%", $cur / $full * 100)) if ($full && defined $cur);
    }
    return join(" ", @result);
}

sub battery {
    my $result = battery_sysfs();
    return $result if ($result ne "");
    if (-f '/proc/apm') {
        return firstline('/proc/apm') =~ /\s(\d+%)/ ? $1 : "";
    }
    return battery_acpi();
}

# -------------------------------[ memory, swap ]-------------------------------------
# returns hash with all values of /proc/meminfo in bytes
sub meminfo {
    my %mem;
    foreach (openfile("/proc/meminfo")) {
        $mem{$1} = $2 * 1024 if (/^([^:\s]+):\s+(\d+)\s*kB/);
    }
    return %mem;
}

sub memoryusage {
    my ($used, $total);
    if ($linux) {
        my %mem = meminfo();
        $total = $mem{MemTotal} || 0;
        if (defined $mem{MemAvailable}) {                               # same as "free", kernel >= 3.14
            $used = $total - $mem{MemAvailable};
        } else {
            $used = $total - ($mem{MemFree} || 0) - ($mem{Buffers} || 0) - ($mem{Cached} || 0);
        }
    } else {
        if ($darwin) {
            $used  = number(run(qq{vm_stat | grep 'Pages active' | awk '{print \$3}'})) *
                     (number(run(qq{$sysctl -n hw.pagesize})) || 4096);
            $total = number(run(qq{$sysctl -n hw.memsize}));
        } elsif ($sun) {
            my $free = number(run(qq{/bin/vmstat 1 2 | tail -1 | awk '{print \$5}'})) * 1024;
            $total = number(run(qq{/usr/sbin/prtconf | grep "Mem" | awk '{print \$3}'})) * 1024 * 1024;
            $used  = $free ? $total - $free : 0;
        } elsif ($netbsd) {
            $used  = number(run(qq{vmstat -t | tail -n 1 | awk '{print \$8}'})) * 4096;
            $total = number(run(qq{sysctl -n hw.physmem}));
        } else {
            $used  = number(run(qq{vmstat -s | grep 'pages active' | awk '{print \$1}'})) *
                     number(run(qq{vmstat -s | grep 'per page' | awk '{print \$1}'}));
            $total = number(run(qq{$sysctl -n hw.physmem}));
        }
        return "" if (!$used);                                          # command failed, don't show a wrong value
    }
    return format_usage($used, $total);
}

sub swapusage {
    return "" if (!$linux);
    my %mem = meminfo();
    return "" if (!$mem{SwapTotal});
    return format_usage($mem{SwapTotal} - ($mem{SwapFree} || 0), $mem{SwapTotal});
}

# -------------------------------[ disk ]-------------------------------------
# "df" runs in background (hook_process), a hanging filesystem will not block WeeChat
sub df_command {
    if ($linux) {
        # busybox has no option -l
        return 'export LC_ALL=C; o=$(df -lkPT 2>/dev/null); [ -n "$o" ] || o=$(df -kPT 2>/dev/null); echo "$o"';
    }
    # -P: one line for each filesystem, never wrapped. Solaris: -P would switch to 512-byte blocks
    return 'LC_ALL=C; export LC_ALL; df -lk 2>/dev/null' if ($sun);
    my $options = $freebsd       ? '-lkPT'
                : $darwin        ? '-lkPI'                              # -I: without inodes
                : $osm eq "arm"  ? '-kP'
                :                  '-lkP';
    # try again without -P, filesystems which are listed twice are ignored by parse_df()
    (my $fallback = $options) =~ s/[PI]//g;
    return "LC_ALL=C; export LC_ALL; df $options 2>/dev/null || df $fallback 2>/dev/null";
}

# returns (used, total) in bytes
sub parse_df {
    my $output = shift;
    my $with_type = ($linux || $freebsd);                               # output has a column with type
    my $capacity  = qr/(?:-?\d+%|-)/;                                   # names can contain spaces and numbers
    my ($total, $used, $root_total, $root_used) = (0, 0, 0, 0);
    my (%seen, %pool);
    # a line with a long device name can be wrapped: join both parts
    $output =~ s/^(\S+)[ \t]*\n[ \t]+(?=(?:\S+[ \t]+)?\d+[ \t]+-?\d+[ \t])/$1 /mg;
    foreach (split(/\n/, $output)) {
        my ($dev, $type, $fs_total, $fs_used, $fs_avail, $mount);
        if ($with_type) {
            next unless (/^(.+?)\s+(\S+)\s+(\d+)\s+(-?\d+)\s+(-?\d+)\s+$capacity\s+(\/.*)$/);
            ($dev, $type, $fs_total, $fs_used, $fs_avail, $mount) = ($1, $2, $3, $4, $5, $6);
        } else {
            # macOS: 3 additional columns for inodes if -I is not supported
            next unless (/^(.+?)\s+(\d+)\s+(-?\d+)\s+(-?\d+)\s+$capacity\s+(?:\d+\s+\d+\s+$capacity\s+)?(\/.*)$/);
            ($dev, $type, $fs_total, $fs_used, $fs_avail, $mount) = ($1, "", $2, $3, $4, $5);
        }
        ($root_total, $root_used) = ($fs_total, $fs_used) if ($mount eq "/");
        next if (!$with_type && ($sun ? /swap|libc/ : $dev !~ /^\/dev\//));
        next if ($seen{$dev}++);                                        # btrfs subvolumes, bind mounts

        # filesystems which share the same free space: zfs datasets of a pool, apfs volumes of a container
        my $pool = "";
        if ($type eq "zfs") {
            ($pool) = split(/\//, $dev);
        } elsif ($darwin && $dev =~ /^\/dev\/(disk\d+)s/) {
            $pool = "$1 $fs_total";
        }
        if ($pool ne "") {
            $used  += $fs_used;
            $total += $fs_used;
            $pool{$pool} = $fs_avail if (!defined $pool{$pool} || $fs_avail > $pool{$pool});
            next;
        }
        if ($with_type) {
            next if ($type =~ /^(squashfs|iso9660|cd9660|udf|erofs|devfs|tmpfs|procfs|fdescfs|linprocfs|linsysfs)$/);
            next if ($dev =~ /^\/dev\/loop/);
            next if ($dev !~ /^\/dev\// && !$is_jail);                  # jails: storage is listed as mountpoint of host
        }
        $used  += $fs_used;
        $total += $fs_total;
    }
    $total += $_ foreach (values %pool);
    # nothing found (eg container with overlay): use root filesystem
    ($total, $used) = ($root_total, $root_used) if ($total <= 0);
    return ($used * 1024, $total * 1024);
}

# start "df", process_df() is called with the result. returns 0 if this fails
sub start_df {
    my ($id, $request) = @_;
    $requests{$id} = $request;
    $requests{$id}{output} = "";
    my $hook = weechat::hook_process_hashtable("sh", { "arg1" => "-c", "arg2" => df_command() }, $DF_TIMEOUT, "process_df", $id);
    return 1 if ($hook);
    delete $requests{$id};
    return 0;
}

sub process_df {
    my ($id, $command, $return_code, $out, $err) = @_;
    my $request = $requests{$id};
    return weechat::WEECHAT_RC_OK() if (!defined $request);

    $request->{output} .= $out if (defined $out);
    return weechat::WEECHAT_RC_OK() if ($return_code == weechat::WEECHAT_HOOK_PROCESS_RUNNING());

    delete $requests{$id};
    $disk_usage = format_usage(parse_df($request->{output}));           # "" after an error or timeout
    $disk_usage = "n/a" if ($disk_usage eq "");
    $disk_time  = time();
    if (defined $request->{names}) {
        print_items($request);
    } else {
        weechat::bar_item_update($SCRIPT_NAME);
    }
    return weechat::WEECHAT_RC_OK();
}

sub diskusage {
    return $disk_usage;
}

# -------------------------------[ network ]-------------------------------------
# returns (bytes in, bytes out), nothing if interface doesn't exist
sub network_bytes {
    my ($nic, $lines) = @_;
    if ($linux) {
        foreach (@$lines) {
            next unless (/^\s*\Q$nic\E:\s*(.*)$/);
            my @values = split(/\s+/, $1);
            return ($values[0], $values[8]);
        }
        return;
    }
    my ($in, $out) = ($netbsd || $openbsd) ? (4, 5) : $sun ? (4, 6) : (6, 9);
    foreach (@$lines) {
        next unless (/^\Q$nic\E\*?\s/ && /Link/);
        my @values = split(/\s+/, $_);
        return ($values[$in], $values[$out]);
    }
    return;
}

sub network_lines {
    return openfile("/proc/net/dev") if ($linux);
    my @lines = $sun ? run(qq{netstat -in}) : run(qq{netstat -ibn});
    chomp(@lines);
    return @lines;
}

# calculate current speed, called by timer
sub network_sample {
    my @lines = network_lines();
    foreach my $nic (split_list($options{nic})) {
        my ($in, $out) = network_bytes($nic, \@lines);
        if (!defined $in || !defined $out) {
            delete $net_last{$nic};
            delete $net_rate{$nic};
            next;
        }
        my $now = time();
        if (defined $net_last{$nic}) {
            my ($last, $last_in, $last_out) = @{$net_last{$nic}};
            my $elapsed = $now - $last;
            next if ($elapsed >= 0 && $elapsed < 0.5);                  # too short for a useful result
            # counter can be reset
            $net_rate{$nic} = [ $in  >= $last_in  ? ($in  - $last_in)  / $elapsed : 0,
                                $out >= $last_out ? ($out - $last_out) / $elapsed : 0 ] if ($elapsed > 0);
        }
        $net_last{$nic} = [ $now, $in, $out ];
    }
}

# bar: current speed, /sysinfo: total traffic
sub networktraffic {
    my $for_bar = shift;
    my @nic     = split_list($options{nic});
    my @nicname = split(/\s*,\s*/, $options{nicname});
    return "" if (scalar @nic == 0);

    my @lines = $for_bar ? () : network_lines();
    my @result;
    foreach my $i (0 .. $#nic) {
        my $name = (defined $nicname[$i] && $nicname[$i] ne "") ? $nicname[$i] : $nic[$i];
        my $text = "n/a";
        if ($for_bar) {
            my $rate = $net_rate{$nic[$i]};
            $text = human_size($rate->[0])."/s In/".human_size($rate->[1])."/s Out" if (defined $rate);
        } else {
            my ($in, $out) = network_bytes($nic[$i], \@lines);
            $text = human_size($in)." In/".human_size($out)." Out" if (defined $in && defined $out);
        }
        push(@result, "$name Traffic ($nic[$i]): $text");
    }
    return join(" - ", @result);
}

# -------------------------------[ output ]-------------------------------------
# build output for a list of item names. items without a value are skipped or
# displayed as "n/a" (show_empty)
sub build_output {
    my ($names, $for_bar, $show_empty) = @_;
    my $color = weechat::color($options{color});
    my @result;
    foreach my $name (@$names) {
        my $item = $item_by_name{$name};
        next if (!defined $item);
        my $value = $item->[3]->($for_bar);
        if (!defined $value || $value eq "") {
            next if (!$show_empty);
            $value = "n/a";
        }
        push(@result, $color.$options{$item->[2]}.weechat::color($options{text_color}).$value);
    }
    return "" if (scalar @result == 0);
    return join($color.$options{text_dummy}.$color_reset, @result).$color_reset;
}

sub print_items {
    my $request = shift;
    # buffer could be closed in the meantime
    my $buffer = weechat::buffer_search("==", $request->{buffer});
    return if ($buffer eq "");

    my $output = build_output($request->{names}, 0, $request->{show_empty});
    return if ($output eq "");
    if ($request->{to_channel}) {
        weechat::command($buffer, "/say ".weechat::string_remove_color($output, ""));
    } else {
        weechat::print($buffer, $output);
    }
}

sub cmd_sysinfo {
    my ($data, $buffer, $args) = @_;
    my %args_hash  = map { $_ => 1 } split(' ', $args);
    my $to_channel = delete $args_hash{"-channel"} ? 1 : 0;
    my $use_args   = scalar(keys %args_hash) > 0;                       # items from user-command

    my @names = map { $_->[0] } grep { $use_args ? $args_hash{$_->[0]} : $options{$_->[1]} eq "on" } @items;
    return weechat::WEECHAT_RC_OK() if (scalar @names == 0);

    my %request = ( 'names'      => \@names,
                    'buffer'     => weechat::buffer_get_string($buffer, "full_name"),
                    'to_channel' => $to_channel,
                    'show_empty' => $use_args );
    # output is displayed as soon as "df" is finished
    if (grep { $_ eq "disk" } @names) {
        return weechat::WEECHAT_RC_OK() if (start_df("cmd".$request_id++, \%request));
        $disk_usage = "n/a";
    }
    print_items(\%request);
    return weechat::WEECHAT_RC_OK();
}

# -------------------------------[ info ]-------------------------------------
# ${info:sysinfo,memory} or ${info:sysinfo,cpu,memory}: values without text and color
sub info_sysinfo {
    my ($data, $info_name, $arguments) = @_;
    my @result;
    foreach my $name (split_list(defined $arguments ? $arguments : "")) {
        my $item = $item_by_name{$name};
        next if (!defined $item);
        # an info can't wait for "df": return last known value and update it in background
        start_df("info", {}) if ($name eq "disk" && !defined $requests{info} && abs(time() - $disk_time) > 5);
        my $value = $item->[3]->(0);
        push(@result, $value) if (defined $value && $value ne "");
    }
    return join($options{text_dummy}, @result);
}

# -------------------------------[ item ]-------------------------------------
sub create_item {
    return build_output([ split_list($options{baritems}) ], 1, 0);
}

sub baritems_update {
    my %used = map { $_ => 1 } split_list($options{baritems});
    network_sample() if ($used{network});
    # bar will be updated again when "df" is finished
    start_df("bar", {}) if ($used{disk} && !defined $requests{bar});
    weechat::bar_item_update($SCRIPT_NAME);
    return weechat::WEECHAT_RC_OK();
}

# -------------------------------[ hooks ]-------------------------------------
sub hook_timer {
    $Hooks{timer} = weechat::hook_timer($options{refresh} * 1000, 0, 0, "baritems_update", "");
    if ($Hooks{timer} eq '') {
        %Hooks = ();
        weechat::print("", "ERROR: can't enable $SCRIPT_NAME, hook failed");
        return 0;
    }
    $bar_item = weechat::bar_item_new($SCRIPT_NAME, "create_item", "");
    baritems_update();
    return 1;
}

sub unhook_timer {
    return if (!defined $Hooks{timer});
    weechat::bar_item_remove($bar_item);
    weechat::unhook($Hooks{timer});
    %Hooks = ();
    weechat::bar_item_update($SCRIPT_NAME);
}

sub refresh_enabled {
    return $options{refresh} =~ /^\d+$/ && $options{refresh} > 0;
}

# -------------------------------[ config ]-------------------------------------
sub toggle_config_by_set {
    my ($pointer, $name, $value) = @_;
    $name = substr($name, length("plugins.var.perl.".$SCRIPT_NAME."."));
    # use default value if option was removed (/unset)
    $value = $default_options{$name} if (!weechat::config_is_set_plugin($name) && defined $default_options{$name});
    $options{$name} = $value;

    unhook_timer();
    if (refresh_enabled()) {
        weechat::config_set_plugin("refresh", "0") unless hook_timer();         # fall back to '0', if hook fails
    }
    return weechat::WEECHAT_RC_OK();
}

sub init_config {
    foreach my $option (keys %options) {
        if (!weechat::config_is_set_plugin($option)) {
            weechat::config_set_plugin($option, $options{$option});
        } else {
            $options{$option} = weechat::config_get_plugin($option);
        }
    }
    # help text for options
    if (($weechat_version ne "") && ($weechat_version >= 0x00030500)) {         # v0.3.5
        foreach my $option (keys %desc_options) {
            weechat::config_set_desc_plugin($option, $desc_options{$option});
        }
    }
}

# -------------------------------[ init ]-------------------------------------
# first function called by a WeeChat-script.
weechat::register($SCRIPT_NAME, $SCRIPT_AUTHOR, $SCRIPT_VERSION,
                  $SCRIPT_LICENSE, $SCRIPT_DESCR, "", "");
$weechat_version = weechat::info_get("version_number", "");
$color_reset = weechat::color("reset");

init_config();
hook_timer() if (refresh_enabled());

weechat::hook_command($SCRIPT_NAME, $SCRIPT_DESCR, join(" || ", (map { $_->[0] } @items), "-channel"),
                      "   hostname : show hostname\n".
                      "         os : show os\n".
                      "     distro : show distro\n".
                      "        cpu : show cpu\n".
                      "temperature : show cpu temperature (Linux only)\n".
                      "  processes : show amount of processes\n".
                      "     uptime : show uptime\n".
                      "      users : show number of users on the system\n".
                      "loadaverage : show load average\n".
                      "    battery : show battery status\n".
                      "     memory : show memory usage\n".
                      "       swap : show swap usage (Linux only)\n".
                      "       disk : show disk usage\n".
                      "    network : show network traffic (in a bar: current speed)\n".
                      "   -channel : print output to channel\n".
                      "\n".
                      "Options:\n".
                      "plugins.var.perl.$SCRIPT_NAME.nic     : comma separated list to specify your NIC interface name(s) (wlan0,eth0,etc)\n".
                      "plugins.var.perl.$SCRIPT_NAME.nicname : comma separated list with name(s) for interface(s) (wireless,cable,etc)\n".
                      "plugins.var.perl.$SCRIPT_NAME.baritems: comma separated list with name(s) of systeminformation to be displayed in a bar\n".
                      "plugins.var.perl.$SCRIPT_NAME.refresh : refresh rate in seconds for info-bar (0 means off)\n".
                      "\n".
                      "Values can be used in evaluated expressions, separate several items with a comma:\n".
                      "  /eval -n \${info:$SCRIPT_NAME,memory}\n".
                      "  /eval -n \${info:$SCRIPT_NAME,cpu,temperature}\n".
                      "\n".
                      "add \"$SCRIPT_NAME\" to weechat.bar.status.items, to use $SCRIPT_NAME as an item in status-bar.\n".
                      "",
                      join("|", (map { $_->[0] } @items), "-channel")."%*", "cmd_sysinfo", "");

weechat::hook_config("plugins.var.perl.$SCRIPT_NAME.*", "toggle_config_by_set", "");
weechat::hook_info($SCRIPT_NAME, "system information (values without text and color)",
                   "comma separated list of items: ".join(", ", map { $_->[0] } @items), "info_sysinfo", "");
start_df("info", {});                           # first value for info "disk"
