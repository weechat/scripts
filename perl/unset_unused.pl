#
# SPDX-FileCopyrightText: 2011-2019 Nils Görs <weechatter@arcor.de>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# unset script option(s) not used by any loaded script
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
#
# 26-12-28: 0.6: fixed: options were kept if a script name matched any part of the option name
#               changed: compare script names per language
#               changed: help text (options from scripts not loaded are removed)
#               fixed: remove options "plugins.desc.*" without matching "plugins.var.*", too
#               fixed: skip only option "check_license" of the language plugin itself
#               add: optional argument <language>
#               add: argument "-ignore" and option "ignore" to keep options of given scripts
#               add: mark options with a description ("plugins.desc.*") with "(*)"
#               add: argument "-desc" to list/remove only descriptions without option
#               add: completion of languages, arguments and scripts (after "-ignore")
#               add: message if there are no unused options, error on wrong arguments
#               add SPDX copyright and license tags
#               code cleanup
# 22-07-19: 0.5: fixed: scripts currently unloaded wasn't recognised (reported by squigz)
# 18-04-18: 0.4: add support for php and javascript
# 14-10-04: 0.3: fixed: problem with unset options (reported by GermainZ)
# 13-07-27: 0.2: added: support for guile_script
# 11-08-28: 0.1
#
# Development is currently hosted at
# https://github.com/weechatter/weechat-scripts

use strict;
use warnings;

my $PRGNAME     = "unset_unused";
my $VERSION     = "0.6";
my $AUTHOR      = "Nils Görs <weechatter\@arcor.de>";
my $LICENCE     = "GPL3";
my $DESCR       = "unset script option(s) not used by any loaded script (YOU ARE USING THIS SCRIPT AT YOUR OWN RISK!)";
my $weechat_version = "";
my %script_plugins = (
                    "python"        => "python_script",
                    "perl"          => "perl_script",
                    "ruby"          => "ruby_script",
                    "tcl"           => "tcl_script",
                    "lua"           => "lua_script",
                    "guile"         => "guile_script",
                    "php"           => "php_script",
                    "javascript"    => "javascript_script",
);

my %keep_scripts;       # $keep_scripts{language}{script name in lower case}

# keep options of all loaded scripts
sub add_loaded_scripts
{
    foreach my $language (keys %script_plugins)
    {
        my $infolist = weechat::infolist_get($script_plugins{$language}, "", "");
        next if (not $infolist);        # language plugin is not loaded
        while (weechat::infolist_next($infolist))
        {
            $keep_scripts{$language}{lc(weechat::infolist_string($infolist, "name"))} = 1;
        }
        weechat::infolist_free($infolist);
    }
}

# keep options of ignored scripts
# $ignore: list of "<script>" (all languages) or "<language>.<script>", separated by comma or space
sub add_ignored_scripts
{
    my ($ignore) = @_;
    foreach my $entry (grep { $_ ne "" } split(/[\s,]+/, lc($ignore)))
    {
        my ($language, $script) = split(/\./, $entry, 2);
        if (defined $script && $script ne "" && exists $script_plugins{$language})
        {
            $keep_scripts{$language}{$script} = 1;
        }
        else
        {
            $keep_scripts{$_}{$entry} = 1 foreach (keys %script_plugins);
        }
    }
}

# set scripts whose options have to be kept: loaded scripts, option "ignore" and argument "-ignore"
sub set_keep_scripts
{
    my ($ignore) = @_;
    %keep_scripts = ();     # reset
    add_loaded_scripts();
    add_ignored_scripts(weechat::config_get_plugin("ignore"));
    add_ignored_scripts($ignore) if (defined $ignore);
}

# check if an option has to be kept
# $option_name: "<language>.<script>.<option>" (script name can contain dots)
sub is_kept
{
    my ($language, $option_name) = @_;
    my $name = lc(substr($option_name, length($language) + 1));
    return 1 if ($name eq "check_license");     # option of the language plugin itself
    foreach my $script (keys %{ $keep_scripts{$language} })
    {
        return 1 if (index($name, $script . ".") == 0);
    }
    return 0;
}

# return names of unused options in a section ("var" or "desc") for a language
sub get_unused_names
{
    my ($section, $language) = @_;
    my @names;
    my $infolist = weechat::infolist_get("option", "", "plugins.$section.$language.*");
    return @names if (not $infolist);
    while (weechat::infolist_next($infolist))
    {
        my $option_name = weechat::infolist_string($infolist, "option_name");
        push(@names, $option_name) if (not is_kept($language, $option_name));
    }
    weechat::infolist_free($infolist);
    return @names;
}

# return all unused options for given languages, as list of hashes:
#   text:    text to display in list, with "(*)" if the option has a description
#   options: full names of options to remove
#   orphan:  1 if it is a description without option
sub get_unused_options
{
    my @languages = @_;
    my @unused;
    foreach my $language (@languages)
    {
        my @names = get_unused_names("var", $language);
        my %desc = map { $_ => 1 } get_unused_names("desc", $language);
        my %desc_of;        # $desc_of{option name} = name of its description

        # same name first, then names which differ only in upper/lower case
        foreach my $name (@names)
        {
            $desc_of{$name} = $name if (delete $desc{$name});
        }
        my %desc_lc = map { lc($_) => $_ } (sort keys %desc);
        foreach my $name (@names)
        {
            next if (exists $desc_of{$name} or not exists $desc_lc{lc($name)});
            $desc_of{$name} = delete $desc_lc{lc($name)};
            delete $desc{$desc_of{$name}};
        }

        foreach my $name (@names)
        {
            my $desc_name = $desc_of{$name};
            push(@unused, { "text"    => "plugins.var.$name" . (defined $desc_name ? " (*)" : ""),
                            "options" => [ "plugins.var.$name", defined $desc_name ? "plugins.desc.$desc_name" : () ],
                            "orphan"  => 0 });
        }
        foreach my $name (sort keys %desc)
        {
            push(@unused, { "text"    => "plugins.desc.$name",
                            "options" => [ "plugins.desc.$name" ],
                            "orphan"  => 1 });
        }
    }
    return @unused;
}

# display an error and return the error code for the command callback
sub command_error
{
    my ($message) = @_;
    weechat::print("", weechat::prefix("error") . "$PRGNAME: $message (see /help $PRGNAME)");
    return weechat::WEECHAT_RC_ERROR;
}

sub my_command_cb
{
    my ($data, $buffer, $args) = @_;

    # everything after "-ignore" is the list of scripts to ignore
    my ($arguments, $ignore) = split(/(?:^|\s+)-ignore(?=\s|$)/, $args, 2);
    my ($action, @languages) = split(" ", lc($arguments // ""));

    return command_error("missing argument") if (not defined $action);
    return command_error("unknown argument \"$action\"") if ($action !~ /^(?:list|unset)$/);
    my $only_desc = grep { $_ eq "-desc" } @languages;     # only descriptions without option
    @languages = grep { $_ ne "-desc" } @languages;
    return command_error("missing script name after \"-ignore\"") if (defined $ignore and $ignore !~ /[^\s,]/);
    foreach my $language (@languages)
    {
        return command_error("unknown language \"$language\"") if (not exists $script_plugins{$language});
    }
    my %selected = map { $_ => 1 } (@languages ? @languages : keys %script_plugins);

    set_keep_scripts($ignore);

    my @unused = get_unused_options(sort keys %selected);
    @unused = grep { $_->{"orphan"} } @unused if ($only_desc);
    my $count = scalar(@unused);

    if ($count == 0)
    {
        weechat::print("", $only_desc ? "no descriptions without option found" : "no unused script options found");
    }
    elsif ($action eq "list")
    {
        weechat::print("", $only_desc ? "descriptions without option:" : "unused script options:");
        weechat::print("", $_->{"text"}) foreach (@unused);
        if ($only_desc)
        {
            weechat::print("", "Number of descriptions without option: $count");
        }
        else
        {
            my $orphans = grep { $_->{"orphan"} } @unused;
            my $with_desc = grep { @{ $_->{"options"} } > 1 } @unused;
            weechat::print("", "Number of unused options: " . ($count - $orphans) .
                           ($with_desc ? ", with description (*): $with_desc" : "") .
                           ($orphans ? ", descriptions without option: $orphans" : ""));
        }
    }
    else
    {
        my $number = 0;
        foreach my $option (@unused)
        {
            $number++;
            weechat::command("", "/mute unset $_") foreach (@{ $option->{"options"} });
            my ($name, $desc) = @{ $option->{"options"} };
            weechat::print("", "$number/$count deleted... $name" . (defined $desc ? " ($desc)" : ""));
        }
    }
    return weechat::WEECHAT_RC_OK;
}

sub add_completion
{
    my ($completion, $word) = @_;
    if (($weechat_version || 0) >= 0x02090000)
    {
        weechat::completion_list_add($completion, $word, 0, weechat::WEECHAT_LIST_POS_SORT);
    }
    else
    {
        weechat::hook_completion_list_add($completion, $word, 0, weechat::WEECHAT_LIST_POS_SORT);
    }
}

# completion of arguments after "list" and "unset":
#   before "-ignore": languages, "-desc" and "-ignore"
#   after "-ignore":  scripts with unused options, as "<language>.<script>"
sub completion_args_cb
{
    my ($data, $completion_item, $buffer, $completion) = @_;
    my $input = substr(weechat::buffer_get_string($buffer, "input"), 0,
                       weechat::buffer_get_integer($buffer, "input_pos"));

    if ($input !~ /\s-ignore\s/)
    {
        add_completion($completion, $_) foreach (keys %script_plugins, "-desc", "-ignore");
        return weechat::WEECHAT_RC_OK;
    }

    set_keep_scripts();
    my %scripts;
    foreach my $language (keys %script_plugins)
    {
        foreach my $name (get_unused_names("var", $language), get_unused_names("desc", $language))
        {
            # end of script name is unknown if it contains dots: use the part up to the first dot,
            # this is enough for "-ignore" because is_kept() compares only the beginning of the name
            $scripts{$1} = 1 if ($name =~ /^([^.]+\.[^.]+)\./);
        }
    }
    add_completion($completion, $_) foreach (keys %scripts);
    return weechat::WEECHAT_RC_OK;
}

# -------------------------------[ init ]-------------------------------------
# first function called by a WeeChat-script.
weechat::register($PRGNAME, $AUTHOR, $VERSION,
                  $LICENCE, $DESCR, "", "");

$weechat_version = weechat::info_get("version_number", "");

if (not weechat::config_is_set_plugin("ignore"))
{
    weechat::config_set_plugin("ignore", "");
}
if (($weechat_version || 0) >= 0x00030500)
{
    weechat::config_set_desc_plugin("ignore",
                                    "comma separated list of scripts whose options are never removed, ".
                                    "format: \"script\" (all languages) or \"language.script\" (default: \"\")");
}

weechat::hook_completion("${PRGNAME}_args", "arguments for command /$PRGNAME", "completion_args_cb", "");

weechat::hook_command($PRGNAME, $DESCR,
                "list [<language>...] [-desc] [-ignore <script>[,<script>...]]\n".
                "|| unset [<language>...] [-desc] [-ignore <script>[,<script>...]]",
                "    list: list all script options not used by any loaded script (run this command first!)\n".
                "   unset: remove script options not used by any loaded script (without warning!)\n".
                "language: use only options of this language (" . join(", ", sort keys %script_plugins) . "), default: all\n".
                "   -desc: use only descriptions (\"plugins.desc.\") without option, options are not touched\n".
                " -ignore: keep options of these scripts, only for this call (must be the last argument)\n".
                "  script: name of script (all languages) or language.script\n\n".
                "To keep options of scripts permanently, use option \"plugins.var.perl.$PRGNAME.ignore\".\n\n".
                "Options from scripts that are installed but not loaded will be removed, too.\n".
                "This also applies to all scripts of a language plugin that is not loaded.\n\n".
                "Descriptions of unused options (\"plugins.desc.\") will be removed, too:\n".
                "options with a description are marked with \"(*)\" in the list, descriptions without option are listed separately.\n\n".
                "save your settings with \"/save plugins\" or restore settings with \"/reload plugins\"\n".
                "You can also use \"/unset -mask\", see /help unset\n\n".
                "Examples:\n".
                "  list all unused options:\n".
                "    /$PRGNAME list\n".
                "  list unused options of python and perl scripts:\n".
                "    /$PRGNAME list python perl\n".
                "  list unused options, except options of script \"go\" (all languages):\n".
                "    /$PRGNAME list -ignore go\n".
                "  remove all unused options:\n".
                "    /$PRGNAME unset\n".
                "  remove unused options of python scripts:\n".
                "    /$PRGNAME unset python\n".
                "  remove all unused options, except options of two scripts:\n".
                "    /$PRGNAME unset -ignore go,python.autosort\n".
                "  remove unused options of python scripts, except options of script \"autosort\":\n".
                "    /$PRGNAME unset python -ignore autosort\n".
                "  remove only descriptions without option:\n".
                "    /$PRGNAME unset -desc\n".
                "  never remove options of these scripts:\n".
                "    /set plugins.var.perl.$PRGNAME.ignore \"go,python.autosort\"",
                "list|unset %(${PRGNAME}_args)|%*",
                "my_command_cb", "");
