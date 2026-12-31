# SPDX-FileCopyrightText: 2026 Automatio <support@automatio.ai>
#
# SPDX-License-Identifier: MIT
"""Ask the Automatio AI agent from WeeChat. Answers are only shown to you.

  /secure set automatio_key <key>   (key: https://automatio.ai/integrations?tab=api-keys)
  /automatio <task>
  /automatio search <words>
  /automatio read <address>

Calls use the credits of your Automatio account.
"""

import json
import re
import uuid

try:
    import weechat
except ImportError:
    raise SystemExit("This script runs inside WeeChat: https://weechat.org")

NAME = "automatio"
VERSION = "1.0.0"
API = "https://automatio.ai/api/v1"
POLL_MS = 5000
MAX_POLLS = 120
MAX_CHARS = 6000

jobs = {}
counter = 0


def clean(text):
    """Remove control characters, so an answer cannot change colors or the terminal."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", str(text)).replace("\t", " ")


def output():
    buffer = weechat.buffer_search("python", NAME)
    if not buffer:
        buffer = weechat.buffer_new(NAME, "input_cb", "", "", "")
        weechat.buffer_set(buffer, "title", "Automatio: type a task, or search/read")
    return buffer


def show(text):
    buffer = output()
    for line in clean(text)[:MAX_CHARS].split("\n"):
        weechat.prnt(buffer, " \t" + line)


def api_key():
    value = weechat.config_get_plugin("key")
    return weechat.string_eval_expression(value, {}, {}, {}).strip()


def request(job, method, path, body=None):
    global counter
    counter += 1
    token = str(counter)
    jobs[token] = job
    options = {
        "httpheader": "Authorization: Bearer %s\nContent-Type: application/json" % api_key(),
        "followlocation": "0",
    }
    if method == "POST":
        options["postfields"] = json.dumps(body)
    weechat.hook_url(API + path, options, 120000, "response_cb", token)


def response_cb(token, url, options, result):
    job = jobs.pop(token, None)
    if job is None:
        return weechat.WEECHAT_RC_OK
    try:
        answer = json.loads(result.get("output", ""))
        assert isinstance(answer, dict)
    except (ValueError, AssertionError):
        show("Could not reach Automatio. %s" % result.get("error", ""))
        return weechat.WEECHAT_RC_OK
    code = result.get("response_code", "")
    if not str(code).startswith("2") or answer.get("success") is False:
        show("Automatio (%s): %s" % (code, answer.get("error") or "The call was refused."))
        return weechat.WEECHAT_RC_OK
    handle(job, answer)
    return weechat.WEECHAT_RC_OK


def handle(job, answer):
    if job["kind"] == "search":
        results = (answer.get("data") or {}).get("results") or []
        if not results:
            show("No results.")
        for item in results[:8]:
            show("%s\n  %s" % (item.get("title", ""), item.get("url", "")))
    elif job["kind"] == "read":
        data = answer.get("data") or {}
        show("%s\n%s" % (data.get("title", ""), data.get("content", "")))
    elif "jobId" in job:
        status = answer.get("status")
        if status == "running":
            wait(job)
        elif status == "completed":
            show(answer.get("result") or "Done, with no text.")
        elif status == "awaiting_input":
            show("The agent needs an answer. Open your chats at automatio.ai.")
        else:
            show("The task %s. %s" % (status, answer.get("result") or ""))
    else:
        job["jobId"] = re.sub(r"[^A-Za-z0-9_-]", "", str(answer.get("jobId", "")))
        job["polls"] = 0
        wait(job)


def wait(job):
    global counter
    job["polls"] += 1
    if job["polls"] > MAX_POLLS:
        show("Still running. Look in your chats at automatio.ai.")
        return
    counter += 1
    token = str(counter)
    jobs[token] = job
    weechat.hook_timer(POLL_MS, 0, 1, "poll_cb", token)


def poll_cb(token, remaining):
    job = jobs.pop(token, None)
    if job is not None:
        request(job, "GET", "/agent/" + job["jobId"])
    return weechat.WEECHAT_RC_OK


def run(args):
    args = args.strip()
    if not args:
        show("Usage: /automatio <task> | search <words> | read <address>")
        return
    if not api_key():
        show("No key. Make one at https://automatio.ai/integrations?tab=api-keys\n"
             "then run: /secure set automatio_key <key>")
        return
    word, _, rest = args.partition(" ")
    rest = rest.strip()
    if word == "search" and rest:
        show("Searching: " + rest)
        request({"kind": "search"}, "POST", "/tools/web_search", {"query": rest})
    elif word == "read" and rest:
        show("Reading: " + rest)
        request({"kind": "read"}, "POST", "/tools/web_read_url", {"url": rest})
    else:
        show("Working on: " + args)
        request({"kind": "task"}, "POST", "/agent",
                {"goal": args, "idempotencyKey": "weechat-" + str(uuid.uuid4())})


def command_cb(data, buffer, args):
    run(args)
    return weechat.WEECHAT_RC_OK


def input_cb(data, buffer, text):
    run(text)
    return weechat.WEECHAT_RC_OK


if weechat.register(NAME, "Automatio", VERSION, "MIT",
                    "Ask the Automatio AI agent, search the web or read a page", "", ""):
    if int(weechat.info_get("version_number", "") or 0) < 0x04010000:
        weechat.prnt("", "automatio: WeeChat 4.1.0 or newer is needed.")
    else:
        if not weechat.config_is_set_plugin("key"):
            weechat.config_set_plugin("key", "${sec.data.automatio_key}")
        weechat.hook_command(
            NAME,
            "Ask the Automatio AI agent. Answers are only shown to you.",
            "<task> || search <words> || read <address>",
            "Key: /secure set automatio_key <key> (make one at "
            "https://automatio.ai/integrations?tab=api-keys)\n"
            "Calls use the credits of your Automatio account.",
            "search|read", "command_cb", "")
