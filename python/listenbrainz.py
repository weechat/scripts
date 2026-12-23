# SPDX-FileCopyrightText: 2026 yano <yano@yano.me>
#
# SPDX-License-Identifier: GPL-3.0-or-later
# coding: utf-8

"""
    listenbrainz.py

    author: yano <yano@yano.me>
      desc: Sends your "now playing" ListenBrainz track to the current buffer
     usage:
       /set plugins.var.python.listenbrainz.listenbrainz_username yourusername
       /set plugins.var.python.listenbrainz.listenbrainz_token TOKEN
       /listenbrainz
   license: GPLv3

   history:
       1.0 - 2026-12-09, yano <yano@yano.me>
             Renamed/ported to using ListenBrainz.org instead of Last.fm

       0.9 - 2022-01-25, Sébastien Helleu <flashcode@flashtux.org>
             Fix mixed spaces and tabs for indentation

       0.8 - 2020-03-18, prg <prg@xannode.com>
             Port to python3

       0.7 - 2016-01-29, timss <timsateroy@gmail.com>
             Fix UnicodeEncodeError

       0.6 - 2016-01-14, Lukas Martini <lutoma@ohai.su>
             Use Last.fm API as RSS feeds are broken

       0.5 - 2014-05-07, Kromonos <weechat@kromonos.net>
             fixed some simple bugs

       0.4 - 2011-11-21, Jimmy Zelinskie <jimmyzelinskie@gmail.com>
             changed default encoding to utf-8

       0.3 - 2011-03-11, Sébastien Helleu <flashcode@flashtux.org>
             get python 2.x binary for hook_process (fix problem when
             python 3.x is default python version)

       0.2 - using hook_process for last.fm call (prevents hang)
           - using ?limit=1 in last.fm call (faster, more efficient)

       0.1 - initial script

"""

import weechat
import requests
import json

weechat.register("listenbrainz", "yano", "1.0", "GPL3", "Sends your 'now playing' ListenBrainz track to the current buffer", "", "")

defaults = {
        "listenbrainz_username" : "yourusername",
        "command" : "/me is listening to %s",
        "listenbrainz_token" : "",
}

cmd_hook_process = ""
cmd_buffer       = ""
cmd_stdout       = ""
cmd_stderr       = ""


for k, v in defaults.items():
        if not weechat.config_is_set_plugin(k):
                weechat.config_set_plugin(k, v)


def listenbrainz_cmd(data, buffer, args):
        global cmd_hook_process, cmd_buffer, cmd_stdout, cmd_stderr

        if cmd_hook_process != "":
                weechat.prnt(buffer, "ListenBrainz is already running!")
                return weechat.WEECHAT_RC_OK

        cmd_buffer = buffer
        cmd_stdout = ""
        cmd_stderr = ""

        TOKEN = weechat.config_get_plugin('listenbrainz_token')
        username = weechat.config_get_plugin('listenbrainz_username')

        if username == "yourusername" and not TOKEN and len(TOKEN) == 0:
            weechat.prnt("[ListenBrainz] - FAILED to grab `listenbrainz_username` or `listenbrainz_token` from WeeChat settings, see `/help listenbrainz` for more info.")
            return weechat.WEECHAT_RC_ERROR

        AUTH_HEADER = {'Authorization': 'Token {0}'.format(TOKEN)}
        response = dict()

        try:
            response = requests.get('https://api.listenbrainz.org/1/user/{0}/playing-now'.format(username))
        except:
            weechat.prnt("", "[ListenBrainz] failed to query api.listenbrainz.org")
            return weechat.WEECHAT_RC_ERROR

        artist_name = str()
        track_name = str()
        album_name = str()
        media_player = str()

        if response:
            inc_json = response.content
            try:
                inc_json_data = json.loads(inc_json)
            except:
                weechat.prnt("", "[ListenBrainz] - failed to parse as json")
                return weechat.WEECHAT_RC_ERROR

            if inc_json_data and len(inc_json_data['payload']['listens']) >= 1:
                artist_name = inc_json_data['payload']['listens'][0]['track_metadata']['artist_name']
                track_name = inc_json_data['payload']['listens'][0]['track_metadata']['track_name']
                album_name = inc_json_data['payload']['listens'][0]['track_metadata']['release_name']
                media_player = inc_json_data['payload']['listens'][0]['track_metadata']['additional_info']['media_player']

        if not track_name:
            ## assume we don't have a json object
            weechat.prnt("", "[ListenBrainz] - no info found in json")
            return weechat.WEECHAT_RC_ERROR

        out = str()

        if track_name:
            out += '\x02\x0312{0}\x03\x02'.format(str(track_name))
        if artist_name:
            out += ' by \x0313{0}\x03\x0F'.format(str(artist_name))
        if album_name:
            out += ' on \x0306{0}\x03\x0F'.format(str(album_name))
        if media_player:
            out += ', via {0}'.format(media_player)

        if track_name and out:
            weechat.command("", "/me is now listening to %s" % out)
            return weechat.WEECHAT_RC_OK
        else:
            weechat.prnt("", "[ListenBrainz] - no output generated")
            return weechat.WEECHAT_RC_ERROR

        return weechat.WEECHAT_RC_OK


def listenbrainz_cb(data, command, rc, stdout, stderr):
        global cmd_hook_process, cmd_buffer, cmd_stdout, cmd_stderr
        cmd_stdout += stdout
        cmd_stderr += stderr
        if int(rc) >= 0:
                if cmd_stderr != "":
                        weechat.prnt(cmd_buffer, "%s" % cmd_stderr)
                if cmd_stdout != "":
                        weechat.command(cmd_buffer, weechat.config_get_plugin("command") % cmd_stdout.replace('\n',''))
                cmd_hook_process = ""
        return weechat.WEECHAT_RC_OK


hook = weechat.hook_command(
        "listenbrainz",
        "Sends your 'now playing' ListenBrainz track to the current buffer. Before using /listenbrainz, set your ListenBrainz username like this:\n\n"
        "    /set plugins.var.python.listenbrainz.listenbrainz_username yourusername\n\n"
        "You can also customize the command that will be sent to the buffer like this:\n\n"
        "    /set plugins.var.python.listenbrainz.command Right now I'm listening to %s\n",
        "", "", "", "listenbrainz_cmd", "")
