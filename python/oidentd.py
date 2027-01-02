# -*- coding: utf-8 -*-
#
# SPDX-FileCopyrightText: 2026 PeGaSuS <pegasus@computer4u.com>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# oidentd.py — WeeChat mini-identd integration
#
# Spins a small RFC 1413 ident server integrated into WeeChat's event loop
# via hook_fd(). oidentd forwards queries to it via:
#
#   force forward <listen_ip> <listen_port>
#
# in /etc/oidentd.conf (inside your user block). The script answers each
# query by looking up which server connection owns that local port.
#
# The ident query can arrive right after the TCP connect, before WeeChat has
# made the new socket visible in hdata. On a miss, the lookup is therefore
# retried for a short time before answering with error NO-USER.
#
# Installation:
#   cp oidentd.py ~/.local/share/weechat/python/autoload/oidentd.py
#
# /etc/oidentd.conf:
#   user <you> {
#       default {
#           allow spoof
#           allow spoof_all
#           force forward 127.0.0.1 1113
#       }
#   }
#
# Commands:
#   /oidentd status          — show listener state and port→server map
#   /oidentd debug <server>  — show fd/lport detail for one server
#   /oidentd restart         — rebind the listener
#

import weechat
import os
import pwd
import socket

SCRIPT_NAME    = "oidentd"
SCRIPT_AUTHOR  = "PeGaSuS"
SCRIPT_VERSION = "1.0"
SCRIPT_LICENSE = "GPL3"
SCRIPT_DESC    = "Mini RFC 1413 ident server integrated into WeeChat's event loop"

_config_file    = None
_config_section = None
_options        = {}
_config_loaded  = False  # True once the initial config_read() is done

_server_sock    = None   # listening socket
_server_hook    = None   # hook_fd on the listening socket
_client_hooks   = {}     # fd -> (hook, hook_timer, client_sock)

# close the connection if no query is received after this delay (milliseconds)
CLIENT_TIMEOUT  = 10000

# id -> (hook_timer, client_sock, fport, lport)  — queries deferred while a
# server is mid-connect, so we can retry the lookup instead of answering
# with error NO-USER immediately on a miss
_pending_replies = {}
_pending_next_id = 0


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def config_init():
    global _config_file, _config_section, _config_loaded

    _config_file = weechat.config_new("oidentd", "config_reload_cb", "")
    if not _config_file:
        weechat.prnt("", "[oidentd] ERROR: config_new failed")
        return False

    _config_section = weechat.config_new_section(
        _config_file, "main",
        0, 0,
        "", "", "", "", "", "", "", "", "", "",
    )
    if not _config_section:
        weechat.prnt("", "[oidentd] ERROR: config_new_section failed")
        weechat.config_free(_config_file)
        return False

    _options["listen_ip"] = weechat.config_new_option(
        _config_file, _config_section,
        "listen_ip", "string",
        "IP address the mini-identd listens on. Use 127.0.0.1 for IPv4 "
        "loopback or ::1 for IPv6. Must match the 'force forward' address "
        "in /etc/oidentd.conf",
        "", 0, 0, "127.0.0.1", "127.0.0.1", 0,
        "", "", "config_change_cb", "", "", "",
    )

    _options["listen_port"] = weechat.config_new_option(
        _config_file, _config_section,
        "listen_port", "integer",
        "TCP port the mini-identd listens on. Must match the 'force forward' "
        "port in /etc/oidentd.conf. Ports below 1024 require root.",
        "", 1024, 65535, "1113", "1113", 0,
        "", "", "config_change_cb", "", "", "",
    )

    _options["default_ident"] = weechat.config_new_option(
        _config_file, _config_section,
        "default_ident", "string",
        "Ident reply used when the username of the server is empty",
        "", 0, 0, "weechat", "weechat", 0,
        "", "", "", "", "", "",
    )

    _options["reply_retry_interval"] = weechat.config_new_option(
        _config_file, _config_section,
        "reply_retry_interval", "integer",
        "How often (in milliseconds) to retry an ident lookup that missed "
        "while a server is still mid-connect, before giving up and "
        "answering with error NO-USER",
        "", 5, 1000, "20", "20", 0,
        "", "", "", "", "", "",
    )

    _options["reply_retry_max"] = weechat.config_new_option(
        _config_file, _config_section,
        "reply_retry_max", "integer",
        "Maximum number of retries for a deferred ident reply "
        "(total wait = reply_retry_interval * reply_retry_max ms)",
        "", 1, 200, "25", "25", 0,
        "", "", "", "", "", "",
    )

    _options["verbose"] = weechat.config_new_option(
        _config_file, _config_section,
        "verbose", "boolean",
        "Print routine per-query diagnostic messages (replies, defers, "
        "timeouts). Off by default — errors and the "
        "listener start/stop messages always print regardless.",
        "", 0, 0, "off", "off", 0,
        "", "", "", "", "", "",
    )

    weechat.config_read(_config_file)
    _config_loaded = True
    return True


def config_reload_cb(data, config_file):
    return weechat.config_read(_config_file)


def config_change_cb(data, option):
    """Rebind automatically when listen_ip or listen_port changes."""
    if not _config_loaded:
        return weechat.WEECHAT_RC_OK
    weechat.prnt("", "[oidentd] config changed — rebinding listener")
    listener_start()
    return weechat.WEECHAT_RC_OK


def opt_string(name):
    return weechat.config_string(_options[name])


def opt_integer(name):
    return weechat.config_integer(_options[name])


def opt_boolean(name):
    return weechat.config_boolean(_options[name])


# ---------------------------------------------------------------------------
# Socket helpers
# ---------------------------------------------------------------------------

def get_lport_for_fd(fd):
    """Return the local port for a socket fd, or None on failure.
    The fd is duplicated, so that closing the Python socket does not close
    the connection of WeeChat."""
    try:
        with socket.socket(fileno=os.dup(fd)) as sock:
            return sock.getsockname()[1]
    except OSError:
        return None


# ---------------------------------------------------------------------------
# Ident lookup
# ---------------------------------------------------------------------------

def get_server_ident(server_name):
    """Return the evaluated username of a server, as sent by the irc plugin.
    If irc.server.<name>.username is null, the value is inherited from
    irc.server_default.username."""
    option = weechat.config_get("irc.server.{}.username".format(server_name))
    if not option or weechat.config_option_is_null(option):
        option = weechat.config_get("irc.server_default.username")
    ident = ""
    if option:
        raw = weechat.config_string(option)
        if raw:
            # same extra variables as the irc plugin
            try:
                username = pwd.getpwuid(os.geteuid()).pw_name
            except KeyError:
                username = "weechat"
            extra_vars = {"server": server_name, "username": username}
            ident = weechat.string_eval_expression(raw, {}, extra_vars, {})
    if not ident:
        ident = opt_string("default_ident")
    return ident.replace(" ", "_")[:512] or opt_string("default_ident")


def find_server_by_lport(lport):
    """Look up the server connection which owns the local port.
    Returns (server_name, ident) or (None, None)."""
    hdata = weechat.hdata_get("irc_server")
    server = weechat.hdata_get_list(hdata, "irc_servers")
    while server:
        sock_fd = weechat.hdata_integer(hdata, server, "sock")
        if sock_fd != -1:
            port = get_lport_for_fd(sock_fd)
            if port == lport:
                name = weechat.hdata_string(hdata, server, "name")
                return name, get_server_ident(name)
        server = weechat.hdata_pointer(hdata, server, "next_server")

    return None, None


# ---------------------------------------------------------------------------
# Listener
# ---------------------------------------------------------------------------

def listener_start():
    global _server_sock, _server_hook

    listener_stop()

    ip   = opt_string("listen_ip")
    port = opt_integer("listen_port")

    try:
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        _server_sock = socket.socket(family, socket.SOCK_STREAM)
        _server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        _server_sock.setblocking(False)
        _server_sock.bind((ip, port))
        _server_sock.listen(8)
    except Exception as e:
        weechat.prnt("", "[oidentd] ERROR binding {}:{} — {}".format(ip, port, e))
        _server_sock = None
        return False

    _server_hook = weechat.hook_fd(
        _server_sock.fileno(),
        1, 0, 0,
        "cb_accept", "",
    )
    weechat.prnt("", "[oidentd] listening on {}:{}".format(ip, port))
    return True


def listener_stop():
    global _server_sock, _server_hook

    for fd, (hook, timer, sock) in list(_client_hooks.items()):
        weechat.unhook(hook)
        weechat.unhook(timer)
        try:
            sock.close()
        except Exception:
            pass
    _client_hooks.clear()

    for pending_id, (hook, sock, fport, lport) in list(_pending_replies.items()):
        weechat.unhook(hook)
        try:
            sock.close()
        except Exception:
            pass
    _pending_replies.clear()

    if _server_hook:
        weechat.unhook(_server_hook)
        _server_hook = None
    if _server_sock:
        try:
            _server_sock.close()
        except Exception:
            pass
        _server_sock = None


# ---------------------------------------------------------------------------
# Accept / read callbacks
# ---------------------------------------------------------------------------

def cb_accept(data, fd):
    """hook_fd callback on the listening socket — accept a new client."""
    try:
        client_sock, _ = _server_sock.accept()
        client_sock.setblocking(False)
        fd = client_sock.fileno()
        hook = weechat.hook_fd(fd, 1, 0, 0, "cb_read", str(fd))
        timer = weechat.hook_timer(CLIENT_TIMEOUT, 0, 1,
                                   "cb_client_timeout", str(fd))
        _client_hooks[fd] = (hook, timer, client_sock)
    except Exception as e:
        weechat.prnt("", "[oidentd] accept error: {}".format(e))
    return weechat.WEECHAT_RC_OK


def cb_client_timeout(data, remaining_calls):
    """Timer callback: close a client connection if no query was received."""
    entry = _client_hooks.pop(int(data), None)
    if entry:
        # the timer is automatically removed by WeeChat after this call
        hook, _, client_sock = entry
        weechat.unhook(hook)
        client_sock.close()
        if opt_boolean("verbose"):
            weechat.prnt("", "[oidentd] no query received, connection closed")
    return weechat.WEECHAT_RC_OK


def cb_read(data, fd):
    """hook_fd callback on a client socket — read query and reply."""
    fd = int(data)
    entry = _client_hooks.pop(fd, None)
    if not entry:
        return weechat.WEECHAT_RC_OK
    hook, timer, client_sock = entry
    weechat.unhook(hook)
    weechat.unhook(timer)

    deferred = False

    try:
        raw = client_sock.recv(64).decode("ascii", errors="replace").strip()
        if not raw:
            if opt_boolean("verbose"):
                weechat.prnt("", "[oidentd] empty query, connection closed")
            return weechat.WEECHAT_RC_OK

        parts = [p.strip() for p in raw.split(",")]
        if len(parts) != 2:
            raise ValueError("malformed query: {!r}".format(raw))

        # RFC 1413: the first port is the one on the system running the ident
        # server (our local port), the second is the port on the ircd.
        lport = int(parts[0])
        fport = int(parts[1])

        server_name, ident = find_server_by_lport(lport)

        if server_name is None:
            # Miss: the socket may not be visible in hdata yet, so retry for
            # a short time before answering with error NO-USER.
            defer_reply(client_sock, fport, lport)
            deferred = True
            return weechat.WEECHAT_RC_OK

        reply = "{}, {} : USERID : UNIX : {}\r\n".format(lport, fport, ident)
        client_sock.sendall(reply.encode("utf-8"))

        if opt_boolean("verbose"):
            weechat.prnt("", '[oidentd] {}:{} → {} reply "{}"'.format(
                lport, fport, server_name, ident))

    except Exception as e:
        weechat.prnt("", "[oidentd] read/reply error: {}".format(e))
        try:
            parts = [p.strip() for p in raw.split(",")]
            client_sock.sendall(
                "{}, {} : ERROR : UNKNOWN-ERROR\r\n".format(
                    parts[0] if len(parts) > 0 else "0",
                    parts[1] if len(parts) > 1 else "0",
                ).encode("ascii"))
        except Exception:
            pass
    finally:
        if not deferred:
            try:
                client_sock.close()
            except Exception:
                pass

    return weechat.WEECHAT_RC_OK


def defer_reply(client_sock, fport, lport):
    """Hold a client connection open and retry the lookup on a timer
    instead of answering immediately with error NO-USER. Closes the
    socket itself once resolved or once retries are exhausted."""
    global _pending_next_id

    _pending_next_id += 1
    pending_id = str(_pending_next_id)

    if opt_boolean("verbose"):
        weechat.prnt("", "[oidentd] {} miss, deferring".format(lport))

    hook = weechat.hook_timer(
        opt_integer("reply_retry_interval"), 0, opt_integer("reply_retry_max"),
        "cb_retry_reply", pending_id)
    _pending_replies[pending_id] = (hook, client_sock, fport, lport)


def send_pending_reply(pending_id, server_name, ident):
    entry = _pending_replies.pop(pending_id, None)
    if not entry:
        return
    hook, client_sock, fport, lport = entry
    weechat.unhook(hook)
    try:
        if server_name:
            reply = "{}, {} : USERID : UNIX : {}\r\n".format(lport, fport, ident)
        else:
            reply = "{}, {} : ERROR : NO-USER\r\n".format(lport, fport)
        client_sock.sendall(reply.encode("utf-8"))
        if opt_boolean("verbose"):
            if server_name:
                weechat.prnt("", '[oidentd] {}:{} → {} reply "{}" (deferred)'.format(
                    lport, fport, server_name, ident))
            else:
                weechat.prnt("", '[oidentd] {}:{} → no match after retry, reply NO-USER'.format(
                    lport, fport))
    except Exception as e:
        weechat.prnt("", "[oidentd] deferred reply error: {}".format(e))
    finally:
        try:
            client_sock.close()
        except Exception:
            pass


def cb_retry_reply(pending_id, remaining_calls):
    """Timer callback: retry a deferred lookup until it hits or times out."""
    entry = _pending_replies.get(pending_id)
    if not entry:
        return weechat.WEECHAT_RC_OK

    _, _, _, lport = entry
    server_name, ident = find_server_by_lport(lport)

    if server_name is not None:
        send_pending_reply(pending_id, server_name, ident)
        return weechat.WEECHAT_RC_OK

    if int(remaining_calls) <= 1:
        # Retries exhausted — answer with error NO-USER rather than
        # holding the connection open indefinitely.
        send_pending_reply(pending_id, None, None)

    return weechat.WEECHAT_RC_OK


# ---------------------------------------------------------------------------
# /oidentd command
# ---------------------------------------------------------------------------

def cb_command(data, buffer, args):
    parts = args.strip().split(None, 1)
    cmd = parts[0].lower() if parts else ""

    if cmd == "status":
        if _server_sock:
            weechat.prnt("", "[oidentd] listening on {}:{}".format(
                opt_string("listen_ip"), opt_integer("listen_port")))
        else:
            weechat.prnt("", "[oidentd] listener is NOT running")
        hdata = weechat.hdata_get("irc_server")
        server = weechat.hdata_get_list(hdata, "irc_servers")
        while server:
            name = weechat.hdata_string(hdata, server, "name")
            sock_fd = weechat.hdata_integer(hdata, server, "sock")
            if sock_fd != -1:
                port = get_lport_for_fd(sock_fd)
                weechat.prnt("", '[oidentd]   {} → lport {} ident "{}"'.format(
                    name, port or "?", get_server_ident(name)))
            server = weechat.hdata_pointer(hdata, server, "next_server")

    elif cmd == "debug" and len(parts) > 1:
        server_name = parts[1]
        hdata = weechat.hdata_get("irc_server")
        server = weechat.hdata_get_list(hdata, "irc_servers")
        while server:
            name = weechat.hdata_string(hdata, server, "name")
            if name == server_name:
                sock_fd = weechat.hdata_integer(hdata, server, "sock")
                weechat.prnt("", "[oidentd] {} sock_fd={}".format(name, sock_fd))
                if sock_fd != -1:
                    port = get_lport_for_fd(sock_fd)
                    weechat.prnt("", "[oidentd] lport={}".format(port))
                break
            server = weechat.hdata_pointer(hdata, server, "next_server")

    elif cmd == "restart":
        weechat.prnt("", "[oidentd] restarting listener...")
        listener_start()

    else:
        weechat.prnt("", "[oidentd] commands: status | debug <server> | restart")

    return weechat.WEECHAT_RC_OK


# ---------------------------------------------------------------------------
# Shutdown
# ---------------------------------------------------------------------------

def shutdown_cb():
    listener_stop()
    weechat.config_write(_config_file)
    return weechat.WEECHAT_RC_OK


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if weechat.register(SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION,
                    SCRIPT_LICENSE, SCRIPT_DESC, "shutdown_cb", ""):
    if config_init():
        listener_start()
        weechat.hook_command(
            "oidentd",
            "Mini-identd management",
            "status | debug <server> | restart",
            "   status: show listener state and per-server map\n"
            "    debug: show fd/lport detail for one server\n"
            "  restart: rebind the listener (after changing listen_ip/listen_port)",
            "status || debug %(irc_servers) || restart",
            "cb_command", "",
        )
        weechat.prnt("", "[oidentd] loaded (PID {}) — default ident: {}".format(
            os.getpid(), opt_string("default_ident")))
    else:
        weechat.prnt("", "[oidentd] ERROR: failed to initialize config")
