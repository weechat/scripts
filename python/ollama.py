# SPDX-FileCopyrightText: 2025 teraflops <cprieto.ortiz@gmail.com>
#
# SPDX-License-Identifier: MIT

"""
Ollama bot for WeeChat.

This script automatically responds to highlights in channels and to private
messages, using an LLM served by Ollama (https://ollama.com).

Features:
- Responds to highlights in channels.
- Can respond to private messages ending with a question mark, if enabled.
- Allows manual queries using the /ollama command (the answer is sent to the
  current buffer).
- Uses hook_url for non-blocking HTTP requests (WeeChat >= 4.1.0 is required).

Usage:
- To ask a question manually:
  /ollama What is Python?

- To enable or disable automatic responses in channels:
  /set plugins.var.python.ollama.highlight_response on
  /set plugins.var.python.ollama.highlight_response off

- To enable or disable automatic responses in private messages:
  /set plugins.var.python.ollama.pm_response on
  /set plugins.var.python.ollama.pm_response off

- To change the Ollama server, the model or the request timeout (in seconds):
  /set plugins.var.python.ollama.url http://localhost:11434/api/generate
  /set plugins.var.python.ollama.model gemma2:2b
  /set plugins.var.python.ollama.timeout 30

Dependencies:
- An Ollama server, by default at http://localhost:11434
"""

import json

import weechat

SCRIPT_NAME = "ollama"
SCRIPT_AUTHOR = "teraflops"
SCRIPT_VERSION = "2.1"
SCRIPT_LICENSE = "MIT"
SCRIPT_DESC = (
    "Automatically responds to mentions using Ollama "
    "and allows manual queries, including PMs"
)

DEFAULT_TIMEOUT = 30

OPTIONS = {
    "highlight_response": (
        "on",
        "automatically respond to highlights in channels (on/off)",
    ),
    "pm_response": (
        "off",
        "automatically respond to private messages ending with a question "
        "mark (on/off)",
    ),
    "url": (
        "http://localhost:11434/api/generate",
        "URL of the Ollama API endpoint used to generate responses",
    ),
    "model": (
        "gemma2:2b",
        "Ollama model used to generate responses",
    ),
    "timeout": (
        str(DEFAULT_TIMEOUT),
        "timeout for the request to Ollama, in seconds",
    ),
}


def setup_config():
    for option, (default_value, description) in OPTIONS.items():
        if not weechat.config_is_set_plugin(option):
            weechat.config_set_plugin(option, default_value)
        weechat.config_set_desc_plugin(
            option, f'{description} (default: "{default_value}")'
        )


def print_error(buffer, message):
    weechat.prnt(buffer, f"{weechat.prefix('error')}{SCRIPT_NAME}: {message}")


def send_text(buffer, text):
    # the answer comes from the model: never let it be executed as a command
    if not weechat.string_input_for_buffer(text):
        text = f" {text}"
    weechat.command(buffer, text)


def ask_ollama(prompt, buffer):
    payload = json.dumps({
        "model": weechat.config_get_plugin("model"),
        "prompt": prompt,
        "stream": False,
    })
    try:
        timeout = int(weechat.config_get_plugin("timeout"))
    except ValueError:
        timeout = DEFAULT_TIMEOUT
    options = {
        "post": "1",
        "copypostfields": payload,
        "httpheader": "Content-Type: application/json",
    }
    # the buffer may be closed when the answer is received: give its name
    # (not its pointer) to the callback
    weechat.hook_url(
        weechat.config_get_plugin("url"),
        options,
        timeout * 1000,
        "ollama_response_cb",
        weechat.buffer_get_string(buffer, "full_name"),
    )


def ollama_response_cb(data, url, options, output):
    buffer = weechat.buffer_search("==", data)
    if not buffer:
        return weechat.WEECHAT_RC_OK

    error = output.get("error")
    if error:
        print_error(buffer, f"request failed: {error}")
        return weechat.WEECHAT_RC_OK

    try:
        reply = json.loads(output.get("output", ""))
    except ValueError:
        reply = None
    if not isinstance(reply, dict):
        print_error(buffer, "invalid response from server")
        return weechat.WEECHAT_RC_OK

    if reply.get("error"):
        print_error(buffer, f"server error: {reply['error']}")
        return weechat.WEECHAT_RC_OK

    # the answer is sent as a single line
    text = " ".join(str(reply.get("response", "")).split())
    if not text:
        print_error(buffer, "empty response from server")
        return weechat.WEECHAT_RC_OK

    send_text(buffer, text)
    return weechat.WEECHAT_RC_OK


def command_ollama(data, buffer, args):
    if not args:
        weechat.prnt(buffer, f"{SCRIPT_NAME}: usage: /ollama <question>")
        return weechat.WEECHAT_RC_OK

    ask_ollama(args, buffer)
    return weechat.WEECHAT_RC_OK


def message_cb(data, buffer, date, tags, displayed, highlight, prefix,
               message):
    # never respond to own messages or to notices
    tags = tags.split(",")
    if "self_msg" in tags or "irc_notice" in tags:
        return weechat.WEECHAT_RC_OK

    buffer_type = weechat.buffer_get_string(buffer, "localvar_type")
    if buffer_type == "private":
        # in private, respond only to questions
        respond = (
            weechat.config_get_plugin("pm_response") == "on"
            and message.rstrip().endswith("?")
        )
    elif buffer_type == "channel":
        respond = (
            weechat.config_get_plugin("highlight_response") == "on"
            and int(highlight)
        )
    else:
        respond = False

    if respond:
        ask_ollama(message, buffer)
    return weechat.WEECHAT_RC_OK


if __name__ == "__main__" and weechat.register(
    SCRIPT_NAME, SCRIPT_AUTHOR, SCRIPT_VERSION, SCRIPT_LICENSE, SCRIPT_DESC,
    "", "",
):
    setup_config()
    weechat.hook_command(
        "ollama",
        "Ask something to Ollama",
        "<question>",
        "Example: /ollama What is Python?",
        "",
        "command_ollama",
        "",
    )
    weechat.hook_print(
        "",
        "notify_message,notify_private,notify_highlight",
        "",
        1,
        "message_cb",
        "",
    )
