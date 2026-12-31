# SPDX-FileCopyrightText: 2026 Damien Tardy-Panis <damien.dev@tardypad.me>
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# This is a compiled file.
# For the original source, see https://git.sr.ht/~tardypad/wee-most
# Forked from wee_matter, inspired by wee_slack

from abc import ABC
from abc import abstractmethod
from dataclasses import KW_ONLY
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timedelta
from functools import wraps
from ssl import SSLWantReadError
from websocket import ABNF
from websocket import WebSocketConnectionClosedException
from websocket import WebSocketException
from websocket import WebSocketTimeoutException
from websocket import create_connection
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request
import weechat




class WeeChatBufferBase:
    _pointer: str = field(init=False)

    def print(self, message, date=None, tags=None, error=False):
        if not date:
            date = 0

        if not tags:
            tags = []

        if error:
            message = f"{weechat.prefix('error')}{message}"

        weechat.prnt_date_tags(self._pointer, date, ",".join(tags), message)

    def is_current(self):
        return self._pointer == weechat.current_buffer()


@dataclass
class WeeChatBuffer(WeeChatBufferBase):
    name: str
    props: dict
    local_props: dict
    callback_close: WeeChatCallback | None = None
    callback_input: WeeChatCallback | None = None

    def __post_init__(self):
        self._pointer = weechat.buffer_new_props(
            self.name,
            self.props | {f"localvar_set_{k}": v for k, v in self.local_props.items()},
            self.callback_input.name if self.callback_input else "",
            self.callback_input.data_as_string() if self.callback_input else "",
            self.callback_close.name if self.callback_close else "",
            self.callback_close.data_as_string() if self.callback_close else "",
        )

    @property
    def number(self):
        return weechat.buffer_get_integer(self._pointer, "number")

    @property
    def short_name(self):
        return weechat.buffer_get_string(self._pointer, "short_name")

    @property
    def full_name(self):
        return weechat.buffer_get_string(self._pointer, "full_name")

    @property
    def type(self):
        return weechat.buffer_get_string(self._pointer, "localvar_type")

    def __setattr__(self, prop, value):
        if prop in ["hotlist", "notify", "short_name", "title", "unread"]:
            weechat.buffer_set(self._pointer, prop, value)
        else:
            super().__setattr__(prop, value)

    def run_command(self, command):
        weechat.command(self._pointer, command)

    def merge_with(self, buffer):
        weechat.buffer_merge(self._pointer, buffer._pointer)

    def unmerge(self):
        weechat.buffer_unmerge(self._pointer, 0)

    def invalidate(self):
        self._pointer = None

    def unload(self):
        if not self._pointer:
            # make sure not to close the buffer twice from the close callback
            return

        weechat.buffer_close(self._pointer)
        self._pointer = None


class WeeChatBufferCore(WeeChatBufferBase):
    def __init__(self):
        self._pointer = weechat.buffer_search_main()
class WeeChatCallback:
    STORE: dict

    DATA_SEPARATOR = "|"

    def __init__(self, func, data=None):
        self._func = func
        self.data = [] if not data else data

    @staticmethod
    def set_store(store):
        WeeChatCallback.STORE = store

    @property
    def name(self):
        # add "id" to make it impossible to use the callback name directly by mistake
        name = f"{self._func.__name__}-{id(self._func)}"
        WeeChatCallback.STORE[name] = self._func
        return name

    def data_as_string(self):
        return WeeChatCallback.DATA_SEPARATOR.join([str(d) for d in self.data])

    def run(self, *args):
        return self._func(*args)

    @staticmethod
    def split_data(data):
        return data.split(WeeChatCallback.DATA_SEPARATOR)




@dataclass
class WeeChatConfigFile:
    name: str

    def __post_init__(self):
        self._pointer = weechat.config_new(self.name, "", "")

    def load(self):
        weechat.config_read(self._pointer)


@dataclass
class WeeChatConfigSection:
    config_file: WeeChatConfigFile
    name: str
    callback_read_option: WeeChatCallback | None = None

    def __post_init__(self):
        self._pointer = weechat.config_new_section(
            self.config_file._pointer,
            self.name,
            0,
            0,
            self.callback_read_option.name if self.callback_read_option else "",
            self.callback_read_option.data_as_string() if self.callback_read_option else "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
        )


@dataclass
class WeeChatConfigOptionBase:
    name: str
    type: str
    _pointer: str = field(init=False)
    _: KW_ONLY
    eval_expr: bool = False  # only valid for string type

    def _raw_value(self):
        match self.type:
            case "boolean":
                return weechat.config_boolean_inherited(self._pointer)
            case "integer":
                return weechat.config_integer_inherited(self._pointer)
            case "string":
                return weechat.config_string_inherited(self._pointer)
            case "color":
                return weechat.config_color_inherited(self._pointer)
            case "enum":
                return weechat.config_string_inherited(self._pointer)

        return ""

    @property
    def value(self):
        value = self._raw_value()
        if self.eval_expr:
            return weechat.string_eval_expression(value, {}, {}, {})
        return value


@dataclass
class WeeChatConfigOption(WeeChatConfigOptionBase):
    section: WeeChatConfigSection
    description: str
    default_value: str | None
    string_values: tuple = ()
    min_value: int | None = None
    max_value: int | None = None
    inherit: str | None = None
    callback_change: WeeChatCallback | None = None

    def __post_init__(self):
        change_cb = None
        if self.callback_change:
            change_cb = WeeChatCallback(self._change_cb)

            if self.inherit:
                WeeChatHookConfig(
                    self.inherit,
                    callback=WeeChatCallback(self._change_cb, "inherited_config_changed"),
                )

        self._pointer = weechat.config_new_option(
            self.section.config_file._pointer,
            self.section._pointer,
            self.name if not self.inherit else f"{self.name} << {self.inherit}",
            self.type,
            self.description,
            "|".join(str(x) for x in self.string_values),
            self.min_value if self.min_value is not None else -(2**31),
            self.max_value if self.max_value is not None else 2**31 - 1,
            self.default_value,
            self.default_value,
            1 if self.default_value is None else 0,
            "",
            "",
            change_cb.name if change_cb else "",
            change_cb.data_as_string() if change_cb else "",
            "",
            "",
        )

    def _change_cb(self, data, option, value=None):
        if not self.callback_change:
            return weechat.WEECHAT_RC_OK

        if data == "inherited_config_changed" and self.value is not None:
            # the change has no impact
            return weechat.WEECHAT_RC_OK

        return self.callback_change.run()

    def set_value(self, value):
        if value is None:
            return weechat.config_option_set_null(self._pointer, 1)

        return weechat.config_option_set(self._pointer, value, 1)


@dataclass
class WeeChatConfigOptionGlobal(WeeChatConfigOptionBase):
    def __post_init__(self):
        self._pointer = weechat.config_get(self.name)




@dataclass
class WeeChatHookBase:
    _pointer: str = field(init=False)
    _: KW_ONLY
    callback: WeeChatCallback | None = None

    def unload(self):
        weechat.unhook(self._pointer)


@dataclass
class WeeChatHookCommand(WeeChatHookBase):
    command: str
    description: str
    args: str
    args_description: str
    completion: str

    def __post_init__(self):
        self._pointer = weechat.hook_command(
            self.command,
            self.description,
            self.args,
            self.args_description,
            self.completion,
            self.callback.name,
            self.callback.data_as_string(),
        )


@dataclass
class WeeChatHookCompletion(WeeChatHookBase):
    item: str
    description: str

    def __post_init__(self):
        self._pointer = weechat.hook_completion(
            self.item,
            self.description,
            self.callback.name,
            self.callback.data_as_string(),
        )


@dataclass
class WeeChatHookConfig(WeeChatHookBase):
    name: str

    def __post_init__(self):
        self._pointer = weechat.hook_config(
            self.name,
            self.callback.name,
            self.callback.data_as_string(),
        )


@dataclass
class WeeChatHookFD(WeeChatHookBase):
    fd: int
    read: bool
    write: bool

    def __post_init__(self):
        self._pointer = weechat.hook_fd(
            self.fd,
            1 if self.read else 0,
            1 if self.write else 0,
            0,
            self.callback.name,
            self.callback.data_as_string(),
        )


@dataclass
class WeeChatHookHSignal(WeeChatHookBase):
    name: str

    def __post_init__(self):
        self._pointer = weechat.hook_hsignal(
            self.name,
            self.callback.name,
            self.callback.data_as_string(),
        )


@dataclass
class WeeChatHookProcess(WeeChatHookBase):
    command: str

    def __post_init__(self):
        self._pointer = weechat.hook_process(
            self.command,
            0,
            "",
            "",
        )


@dataclass
class WeeChatHookProcessHashTable(WeeChatHookBase):
    command: str
    args: dict
    timeout: int

    def __post_init__(self):
        self._pointer = weechat.hook_process_hashtable(
            self.command,
            self.args,
            self.timeout,
            self.callback.name,
            self.callback.data_as_string(),
        )


@dataclass
class WeeChatHookSignal(WeeChatHookBase):
    name: str

    def __post_init__(self):
        self._pointer = weechat.hook_signal(
            self.name,
            self.callback.name,
            self.callback.data_as_string(),
        )


@dataclass
class WeeChatHookTimer(WeeChatHookBase):
    interval: int

    def __post_init__(self):
        self._pointer = weechat.hook_timer(
            self.interval,
            0,
            0,
            self.callback.name,
            self.callback.data_as_string(),
        )


@dataclass
class WeeChatHookUrl(WeeChatHookBase):
    url: str
    options: dict
    timeout: int

    def __post_init__(self):
        self._pointer = weechat.hook_url(
            self.url,
            self.options,
            self.timeout,
            self.callback.name,
            self.callback.data_as_string(),
        )




@dataclass
class WeeChatNicklist:
    buffer: WeeChatBufferBase

    def add_nick(self, group, name, color):
        weechat.nicklist_add_nick(self.buffer._pointer, group, name, color, "", color, 1)

    def remove_nick(self, name):
        nick = weechat.nicklist_search_nick(self.buffer._pointer, "", name)
        if nick:
            weechat.nicklist_remove_nick(self.buffer._pointer, nick)

    def create_group(self, name, color):
        return weechat.nicklist_add_group(self.buffer._pointer, "", name, color, 1)

    def get_group(self, name):
        return weechat.nicklist_search_group(self.buffer._pointer, "", name)

    def remove_empty_groups(self):
        root = weechat.hdata_pointer(weechat.hdata_get("buffer"), self.buffer._pointer, "nicklist_root")
        group = weechat.hdata_pointer(weechat.hdata_get("nick_group"), root, "children")

        while group:
            if not weechat.hdata_pointer(weechat.hdata_get("nick_group"), group, "last_nick"):
                # tried deleting or marking group as not visible via hdata_update but it doesn't seem to work
                name = weechat.hdata_string(weechat.hdata_get("nick_group"), group, "name")
                g = weechat.nicklist_search_group(self.buffer._pointer, "", name)
                weechat.nicklist_remove_group(self.buffer._pointer, g)

            group = weechat.hdata_pointer(weechat.hdata_get("nick_group"), group, "next_group")




class Buffer(WeeChatBuffer):
    callback_close: WeeChatCallback | None = field(init=False)

    def __post_init__(self):
        self.callback_close = WeeChatCallback(container_close_cb)

        super().__post_init__()

        if self.type == "server":
            buffer_to_merge_with = get_buffer_to_merge_with()
            if buffer_to_merge_with:
                self.merge_with(buffer_to_merge_with)

    def update_last_line_matching_tag(self, tag, data):
        line_data = self._get_last_line_data_matching_tag(tag)

        if not line_data:
            return

        weechat.hdata_update(weechat.hdata_get("line_data"), line_data, data)

    def _get_last_line_data_matching_tag(self, tag):
        lines = weechat.hdata_pointer(weechat.hdata_get("buffer"), self._pointer, "lines")
        line = weechat.hdata_pointer(weechat.hdata_get("lines"), lines, "last_line")

        while line:
            line_data = weechat.hdata_pointer(weechat.hdata_get("line"), line, "data")
            if self._line_has_tag(line_data, tag):
                return line_data
            line = weechat.hdata_pointer(weechat.hdata_get("line"), line, "prev_line")

        return None

    def _line_has_tag(self, line_data, tag):
        tags_count = weechat.hdata_integer(weechat.hdata_get("line_data"), line_data, "tags_count")

        for i in range(tags_count):
            t = weechat.hdata_string(weechat.hdata_get("line_data"), line_data, f"{i}|tags_array")

            if t == tag:
                return True

        return False


def container_close_cb(data, buffer_pointer):
    container = get_buffer_container_from_buffer_pointer(buffer_pointer)

    if not container:
        return weechat.WEECHAT_RC_OK

    container.buffer.invalidate()
    container.unload()

    return weechat.WEECHAT_RC_OK




@dataclass
class Request:
    path: str
    callback: WeeChatCallback | None = None
    query_params: dict | None = None
    body_params: dict | None = None
    options: dict | None = None


def api_endpoint(f):
    @wraps(f)
    def wrapper(self, **kwargs):
        request = f(self, **kwargs)
        if request:
            self._requests_queue.append(request)

    return wrapper


class ServerApi:
    def __init__(self, server):
        self._server = server
        self._requests_queue = []
        self._hooks = []

        self._hooks.append(
            WeeChatHookTimer(
                int(0.2 * 1000),
                callback=WeeChatCallback(request_queue_next_cb, [self._server.id]),
            )
        )

    def unload(self):
        for hook in self._hooks:
            hook.unload()

    def request_queue_next(self):
        try:
            request = self._requests_queue.pop(0)
        except IndexError:
            return

        self._http_request(request)

    def _http_request(self, request):
        url = self._server.api_url(request.path)
        if request.query_params:
            url += f"?{urllib.parse.urlencode(request.query_params)}"

        options = {
            **(request.options if request.options else {}),
            "failonerror": "1",
            "httpheader": f"Authorization: Bearer {self._server.token}",
        }

        if request.body_params:
            options["postfields"] = json.dumps(request.body_params)

        callback = request.callback
        if not callback:
            callback = WeeChatCallback(noop_cb)

        # automatically prepend server id as callback data
        callback.data.insert(0, self._server.id)

        WeeChatHookUrl(url, options, 30 * 1000, callback=callback)

    @api_endpoint
    def get_user_teams(self, *, callback):
        return Request(
            path="users/me/teams",
            callback=callback,
        )

    @api_endpoint
    def get_team(self, *, team_id, callback):
        return Request(
            path=f"teams/{team_id}",
            callback=callback,
        )

    @api_endpoint
    def get_users(self, *, page=0, callback):
        return Request(
            path="users",
            callback=callback,
            query_params={"per_page": 200, "page": page},
        )

    @api_endpoint
    def get_user(self, *, user_id, callback):
        return Request(
            path=f"users/{user_id}",
            callback=callback,
        )

    @api_endpoint
    def get_custom_emojis(self, *, page=0, callback):
        return Request(
            path="emoji",
            callback=callback,
            query_params={"per_page": 150, "page": page},
        )

    @api_endpoint
    def user_login(self, *, token_2fa, callback):
        body_params = {
            "login_id": self._server.config.username.value,
            "password": self._server.config.password.value,
        }
        if token_2fa:
            body_params["token"] = token_2fa

        return Request(
            path="users/login",
            callback=callback,
            body_params=body_params,
        )

    @api_endpoint
    def get_channel(self, *, channel_id, callback):
        return Request(
            path=f"channels/{channel_id}",
            callback=callback,
        )

    @api_endpoint
    def get_user_team_channels(self, *, team_id, callback):
        return Request(
            path=f"users/me/teams/{team_id}/channels",
            callback=callback,
        )

    @api_endpoint
    def post_post(self, *, post, callback=None):
        body_params = {
            "channel_id": post["channel_id"],
            "message": post["message"],
        }
        if "root_id" in post:
            body_params["root_id"] = post["root_id"]

        return Request(
            path="posts",
            callback=callback,
            body_params=body_params,
        )

    @api_endpoint
    def post_command(self, *, team_id, channel_id, command, callback=None):
        return Request(
            path="commands/execute",
            callback=callback,
            body_params={
                "channel_id": channel_id,
                "team_id": team_id,
                "command": command,
            },
        )

    @api_endpoint
    def get_channel_posts_around_oldest_unread(self, *, channel_id, callback):
        return Request(
            path=f"users/me/channels/{channel_id}/posts/unread",
            callback=callback,
        )

    @api_endpoint
    def get_channel_posts(self, *, channel_id, callback, after_post_id=None, since=None):
        query_params = {}
        if after_post_id:
            query_params["after"] = after_post_id
        elif since:
            # incompatible with "after"
            query_params["since"] = since

        return Request(
            path=f"channels/{channel_id}/posts",
            callback=callback,
            query_params=query_params,
        )

    @api_endpoint
    def get_channel_members(self, *, channel_id, page=0, callback):
        return Request(
            path=f"channels/{channel_id}/members",
            callback=callback,
            query_params={"per_page": 200, "page": page},
        )

    @api_endpoint
    def get_user_channel_members(self, *, page=0, callback):
        return Request(
            path="users/me/channel_members",
            callback=callback,
            query_params={"per_page": 100, "page": page},
        )

    @api_endpoint
    def post_users_status_ids(self, *, user_ids, callback):
        if not user_ids:
            return None

        return Request(
            path="users/status/ids",
            callback=callback,
            body_params=user_ids,
        )

    @api_endpoint
    def post_channel_view(self, *, channel_id, callback=None):
        return Request(
            path="channels/members/me/view",
            callback=callback,
            body_params={"channel_id": channel_id},
        )

    @api_endpoint
    def post_reaction(self, *, emoji_name, post_id, callback=None):
        return Request(
            path="reactions",
            callback=callback,
            body_params={
                "user_id": self._server.me.id,
                "post_id": post_id,
                "emoji_name": emoji_name.strip(":"),
                "create_at": int(time.time() * 1000),
            },
        )

    @api_endpoint
    def delete_reaction(self, *, emoji_name, post_id, callback=None):
        return Request(
            path=f"users/me/posts/{post_id}/reactions/{emoji_name.strip(':')}",
            callback=callback,
            options={"customrequest": "DELETE"},
        )

    @api_endpoint
    def delete_post(self, *, post_id, callback=None):
        return Request(
            path=f"posts/{post_id}",
            callback=callback,
            options={"customrequest": "DELETE"},
        )

    @api_endpoint
    def get_file(self, *, file_id, file_out_path, callback):
        return Request(
            path=f"files/{file_id}",
            callback=callback,
            options={"file_out": file_out_path},
        )

    @api_endpoint
    def get_preferences(self, *, callback):
        return Request(
            path="users/me/preferences",
            callback=callback,
        )


def request_queue_next_cb(server_id, remaining_calls):
    server = shared.servers[server_id]
    server.api.request_queue_next()
    return weechat.WEECHAT_RC_OK




def api_endpoint_callback(f):
    @wraps(f)
    def wrapper(data, url, options, output):
        server_id, *data = WeeChatCallback.split_data(data)
        server = shared.servers[server_id]

        if "error" in output:
            server = shared.servers[server_id]

            if "response_code" in output and output["response_code"] == "401":
                server.buffer.print(
                    "Your token has expired or your credentials are invalid, please reconnect", error=True
                )
                server.delete_saved_token()
                return weechat.WEECHAT_RC_ERROR

            server.buffer.print(f"An error occurred while calling {url}: {output['error']}", error=True)
            return weechat.WEECHAT_RC_ERROR

        if "output" in output:
            response = json.loads(output["output"])
        else:
            # no "output" when "file_out" is set
            response = None

        try:
            err = f(server, data, response, output["headers"])
        except (ChannelNotFoundError, PostNotFoundError):
            return weechat.WEECHAT_RC_ERROR

        if err:
            return weechat.WEECHAT_RC_ERROR

        return weechat.WEECHAT_RC_OK

    return wrapper


@api_endpoint_callback
def noop_cb(server, data, response, headers):
    """
    Callback used only to check the presence of error
    """


@api_endpoint_callback
def hydrate_channel_posts_cb(server, data, response, headers):
    channel_id = data[0]
    channel = server.get_channel(channel_id)

    if not response["order"]:
        channel.set_loading(False)
        return

    for post_id in reversed(response["order"]):
        try:
            post = Post(channel, **response["posts"][post_id])
        except DeletedPostError:
            continue

        if not channel.is_unread_marker_set and not post.read:
            channel.buffer.unread = ""
            channel.is_unread_marker_set = True

    if "" != response["next_post_id"]:
        server.api.get_channel_posts(
            after_post_id=post.id,
            channel_id=channel.id,
            callback=WeeChatCallback(
                hydrate_channel_posts_cb,
                [channel_id],
            ),
        )
    else:
        channel.set_loading(False)


@api_endpoint_callback
def hydrate_channel_users_cb(server, data, response, headers):
    channel_id, page = data
    page = int(page)
    channel = server.get_channel(channel_id)

    if len(response) == 200:
        server.api.get_channel_members(
            channel_id=channel.id,
            page=page + 1,
            callback=WeeChatCallback(
                hydrate_channel_users_cb,
                [channel_id, page + 1],
            ),
        )

    for user_data in response:
        channel.users.add(user_data["user_id"])


@api_endpoint_callback
def load_channels_cb(server, data, response, headers):
    page = data[0]
    page = int(page)

    if len(response) == 100:
        server.api.get_user_channel_members(
            page=page + 1,
            callback=WeeChatCallback(
                load_channels_cb,
                [page + 1],
            ),
        )

    for member_data in response:
        try:
            channel = server.get_channel(member_data["channel_id"])
        except ChannelNotFoundError:
            continue

        channel.last_viewed_at = member_data["last_viewed_at"]

        if member_data["notify_props"]["mark_unread"] == "all":
            channel.unmute()
        else:
            channel.mute()

        channel.load()


@api_endpoint_callback
def hydrate_channel_users_status_cb(server, data, response, headers):
    channel_id = data[0]
    channel = server.get_channel(channel_id)

    for user_data in response:
        user = channel.users.get(user_data["user_id"])
        if not user:
            continue
        user.status = user_data["status"]

    channel.users.refresh()


@api_endpoint_callback
def update_direct_channels_name_cb(server, data, response, headers):
    for user_data in response:
        try:
            channel = server.get_direct_channel(user_data["user_id"])
        except ChannelNotFoundError:
            continue

        channel.set_status(user_data["status"])


@api_endpoint_callback
def update_custom_emojis_cb(server, data, response, headers):
    page = data[0]
    page = int(page)

    for emoji in response:
        server.custom_emojis.append(emoji["name"])

    if len(response) == 150:
        server.api.get_custom_emojis(
            page=page + 1,
            callback=WeeChatCallback(
                update_custom_emojis_cb,
                [page + 1],
            ),
        )


@api_endpoint_callback
def connect_server_team_channel_cb(server, data, response, headers):
    try:
        channel = create_channel(response, server)
    except (HiddenChannelError, DuplicatedChannelError):
        return

    if isinstance(channel, DirectChannel):
        server.fetch_direct_channels_user_status(channel)

    # this is only used for channel appearing so shouldn't be muted immediately
    channel.load()


@api_endpoint_callback
def connect_server_team_channels_cb(server, data, response, headers):
    for channel_data in response:
        try:
            create_channel(channel_data, server)
        except (HiddenChannelError, DuplicatedChannelError):
            continue

    server.fetch_direct_channels_user_status()

    server.api.get_user_channel_members(
        callback=WeeChatCallback(
            load_channels_cb,
            [0],
        ),
    )


@api_endpoint_callback
def connect_server_users_cb(server, data, response, headers):
    page = data[0]
    page = int(page)

    for user in response:
        if user["id"] == server.me.id:
            server.register_user(server.me)
        else:
            server.register_user(User(**user))

    if len(response) == 200:
        server.api.get_users(
            page=page + 1,
            callback=WeeChatCallback(
                connect_server_users_cb,
                [page + 1],
            ),
        )
    else:
        server.api.get_user_teams(
            callback=WeeChatCallback(connect_server_teams_cb),
        )


@api_endpoint_callback
def connect_server_preferences_cb(server, data, response, headers):
    for pref in response:
        if pref["category"] in ["direct_channel_show", "group_channel_show"] and pref["value"] == "false":
            server.closed_channels[pref["name"]] = None  # will contain channel id if encountered later


@api_endpoint_callback
def connect_server_teams_cb(server, data, response, headers):
    for team_data in response:
        team = Team(server, **team_data)

        server.api.get_user_team_channels(
            team_id=team.id,
            callback=WeeChatCallback(connect_server_team_channels_cb),
        )


@api_endpoint_callback
def connect_server_team_cb(server, data, response, headers):
    team = Team(server, **response)

    server.api.get_user_team_channels(
        team_id=team.id,
        callback=WeeChatCallback(connect_server_team_channels_cb),
    )


@api_endpoint_callback
def new_user_cb(server, data, response, headers):
    server.register_user(User(**response))


@api_endpoint_callback
def connect_server_cb(server, data, response, headers):
    if "login" in data:
        token_search = re.search(r"[tT]oken: (\w*)", headers)
        server.token = token_search.group(1)
        server.save_token()

    server.init_me(**response)
    server.load()


@api_endpoint_callback
def file_get_cb(server, data, response, headers):
    channel_id, post_id, file_id, action = data

    channel = server.get_channel(channel_id)
    post = channel.get_post(post_id)

    if action == "open":
        post.open_files(file_id)
    elif action == "save":
        post.save_files(file_id)




class ServerWebSocket:
    def __init__(self, server):
        self.last_ping_time = 0
        self.last_pong_time = 0
        self._hooks = []

        try:
            url = server.api_url("websocket").replace("http", "ws", 1)
            self._ws = create_connection(url, origin=server.url())
            self._ws.sock.setblocking(0)

            params = {
                "seq": 1,
                "action": "authentication_challenge",
                "data": {
                    "token": server.token,
                },
            }

            self._hooks.append(
                WeeChatHookFD(
                    self._ws.sock.fileno(),
                    True,
                    False,
                    callback=WeeChatCallback(receive_ws_cb, [server.id]),
                )
            )

            self._ws.send(json.dumps(params))
        except (OSError, WebSocketException) as e:
            raise ServerWebSocketException("Failed to initialize connection") from e

        self._hooks.append(
            WeeChatHookTimer(
                5 * 1000,
                callback=WeeChatCallback(ws_ping_cb, [server.id]),
            )
        )

    def close(self):
        self._ws.close()

        for hook in self._hooks:
            hook.unload()


class ServerWebSocketException(Exception):
    pass


def ws_ping_cb(server_id, remaining_calls):
    server = shared.servers[server_id]
    ws = server.ws

    if ws.last_pong_time < ws.last_ping_time:
        server.handle_lost_connection()
        return weechat.WEECHAT_RC_OK

    try:
        ws._ws.ping()
        ws.last_ping_time = time.time()
        server.ws = ws
    except (OSError, WebSocketConnectionClosedException):
        server.handle_lost_connection()

    return weechat.WEECHAT_RC_OK


def receive_ws_cb(server_id, data):
    server = shared.servers[server_id]
    ws = server.ws

    while True:
        try:
            opcode, data = ws._ws.recv_data(control_frame=True)
        except SSLWantReadError:
            return weechat.WEECHAT_RC_OK
        except (OSError, WebSocketConnectionClosedException, WebSocketTimeoutException):
            return weechat.WEECHAT_RC_OK

        if opcode == ABNF.OPCODE_PONG:
            ws.last_pong_time = time.time()
            server.ws = ws
            return weechat.WEECHAT_RC_OK

        if data:
            message = json.loads(data.decode("utf-8"))
            server.ws_message_handler.handle(message)

    return weechat.WEECHAT_RC_OK




class ServerWebSocketMessageHandler:
    def __init__(self, server):
        self.server = server

    def handle(self, message):
        try:
            handler = getattr(self, f"_handle_{message['event']}")
            handler(message["data"], message["broadcast"])
        except (KeyError, AttributeError):
            return
        except (ChannelNotFoundError, PostNotFoundError, DeletedPostError):
            return

    def _connect_server_team_channel(self, channel_id, server):
        server.api.get_channel(
            channel_id=channel_id,
            callback=WeeChatCallback(connect_server_team_channel_cb),
        )

    def _handle_posted(self, data, broadcast):
        post = json.loads(data["post"])

        channel = self.server.get_channel(broadcast["channel_id"])
        if channel.is_loading():
            return

        post = Post(channel, **post)
        channel.write_post(post.id)

        if channel.buffer.is_current():
            post.channel.mark_as_read()

    def _handle_reaction_added(self, data, broadcast):
        reaction_data = json.loads(data["reaction"])
        channel = self.server.get_channel(broadcast["channel_id"])
        post = channel.get_post(reaction_data["post_id"])
        post.add_reaction(Reaction(self.server, **reaction_data))
        channel.update_post(post.id)

    def _handle_reaction_removed(self, data, broadcast):
        reaction_data = json.loads(data["reaction"])
        channel = self.server.get_channel(broadcast["channel_id"])
        post = channel.get_post(reaction_data["post_id"])
        post.remove_reaction(Reaction(self.server, **reaction_data))
        channel.update_post(post.id)

    def _handle_post_edited(self, data, broadcast):
        post_data = json.loads(data["post"])
        channel = self.server.get_channel(post_data["channel_id"])
        post = Post(channel, **post_data)
        channel.update_post(post.id)

    def _handle_post_deleted(self, data, broadcast):
        post_data = json.loads(data["post"])
        channel = self.server.get_channel(post_data["channel_id"])
        post = channel.get_post(post_data["id"])
        channel.remove_post(post.id)

    def _handle_channel_created(self, data, broadcast):
        self._connect_server_team_channel(broadcast["channel_id"], self.server)

    def _handle_channel_member_updated(self, data, broadcast):
        channel_member_data = json.loads(data["channelMember"])
        if channel_member_data["user_id"] == self.server.me.id:
            channel = self.server.get_channel(channel_member_data["channel_id"])
            if channel_member_data["notify_props"]["mark_unread"] == "all":
                channel.unmute()
            else:
                channel.mute()

    def _handle_channel_updated(self, data, broadcast):
        channel_data = json.loads(data["channel"])
        channel = self.server.get_channel(channel_data["id"])
        channel.update_properties(channel_data)

    def _handle_channel_viewed(self, data, broadcast):
        channel = self.server.get_channel(data["channel_id"])

        channel.buffer.unread = ""
        channel.buffer.hotlist = "-1"

        channel.last_read_post_id = channel.last_post_id
        channel.last_viewed_at = int(time.time() * 1000)

    def _handle_user_added(self, data, broadcast):
        if data["user_id"] == self.server.me.id:  # we are geing invited
            self._connect_server_team_channel(broadcast["channel_id"], self.server)
        else:
            channel = self.server.get_channel(broadcast["channel_id"])
            channel.users.add(data["user_id"])

    def _handle_direct_added(self, data, broadcast):
        self._connect_server_team_channel(broadcast["channel_id"], self.server)

    def _handle_group_added(self, data, broadcast):
        self._connect_server_team_channel(broadcast["channel_id"], self.server)

    def _handle_new_user(self, data, broadcast):
        self.server.api.get_user(
            user_id=data["user_id"],
            callback=WeeChatCallback(new_user_cb),
        )

    def _handle_user_removed(self, data, broadcast):
        if "channel_id" in data:  # when we leave
            channel = self.server.get_channel(data["channel_id"])
            user_id = broadcast["user_id"]
        else:  # when someone else leaves
            channel = self.server.get_channel(broadcast["channel_id"])
            user_id = data["user_id"]

        if user_id == self.server.me.id:  # we are leaving the channel
            channel.unload()
        else:
            channel.users.remove(user_id)

    def _handle_added_to_team(self, data, broadcast):
        # cannot test but probably this event is only triggered on own user
        self.server.api.get_team(
            team_id=data["team_id"],
            callback=WeeChatCallback(connect_server_team_cb),
        )

    def _handle_leave_team(self, data, broadcast):
        # cannot test but probably this event is only triggered on own user
        team = self.server.teams.pop(data["team_id"])
        team.unload()

    def _handle_status_change(self, data, broadcast):
        # this event seems only to be triggered on own user
        try:
            user_id = data["user_id"]
            user = self.server.get_user(user_id)
            user.status = data["status"]
        except UserNotFoundError:
            return

        buffer_pointer = weechat.current_buffer()
        channel = get_channel_from_buffer_pointer(buffer_pointer)
        channel.users.refresh(user.id)

        user_dm_channel = self.server.get_direct_channel(user.id)
        user_dm_channel.set_status(user.status)

    def _handle_preferences_changed(self, data, broadcast):
        prefs = json.loads(data["preferences"])

        for pref in prefs:
            try:
                if pref["category"] in ["direct_channel_show", "group_channel_show"]:
                    if pref["value"] == "false":
                        if pref["category"] == "direct_channel_show":
                            channel = self.server.get_direct_channel(pref["name"])
                        else:
                            channel = self.server.get_channel(pref["name"])
                        channel.unload()
                        self.server.closed_channels[pref["name"]] = channel.id
                    else:
                        if pref["category"] == "direct_channel_show":
                            channel_id = self.server.closed_channels.get(pref["name"])
                        else:
                            channel_id = pref["name"]
                        if channel_id:
                            self._connect_server_team_channel(channel_id, self.server)
                        if pref["name"] in self.server.closed_channels:
                            del self.server.closed_channels[pref["name"]]
            except ChannelNotFoundError:
                continue




class ServerChannelBase(ABC):
    def __init__(self, server, **kwargs):
        self.id = kwargs["id"]
        self.title = kwargs["header"]
        self.server = server
        self.name = self._format_name(kwargs["display_name"], kwargs["name"])
        self.buffer = None
        self._posts = {}
        self._is_loading = False
        self._is_muted = None
        self.last_post_id = None
        self.last_read_post_id = None
        self.last_viewed_at = 0
        self.is_unread_marker_set = False

        # register first before creating buffer as this can fail
        self._register()

        self._create_buffer()

        self.users = Users(self)

        self._is_unloading = False

    @abstractmethod
    def _register(self):
        raise NotImplementedError()

    @abstractmethod
    def _unregister(self):
        raise NotImplementedError()

    @abstractmethod
    def get_post_notify_tag(self, post, root_post):
        raise NotImplementedError()

    def _create_buffer(self):
        self.buffer = Buffer(
            self._format_buffer_name(),
            {
                "short_name": self.name,
                "title": self.title,
                "nicklist": "1",
                "input_multiline": "1",
                "highlight_words": ",".join(self.server.highlight_words),
            },
            {
                "server": self.server.id,
                "channel": self.id,
                "type": "channel",
                "nick": self.server.me.nick,
                "completion_default_template": "${weechat.completion.default_template}|%(mattermost_emojis)|%(mattermost_mentions)",
            },
            callback_input=WeeChatCallback(channel_input_cb),
        )

    def _update_buffer_name(self):
        prefix = ""
        if self._is_loading:
            prefix += shared.config.look.channel_loading_indicator.value

        color = ""
        if self._is_muted:
            color = weechat.color(shared.config.color.channel_muted.value)

        self.buffer.short_name = f"{color}{prefix}{self.name}"

    # expects muted status to be set beforehand to notify loading posts accordingly
    def load(self):
        self.set_loading(True)

        # TODO: fix this deferred import used to prevent circular imports

        if self.server.config.history_period_days.value:
            since = datetime.now() - timedelta(days=self.server.config.history_period_days.value)
            since = int(since.timestamp() * 1000)

            self.server.api.get_channel_posts(
                channel_id=self.id,
                since=since,
                callback=WeeChatCallback(
                    hydrate_channel_posts_cb,
                    [self.id],
                ),
            )

        else:
            self.server.api.get_channel_posts_around_oldest_unread(
                channel_id=self.id,
                callback=WeeChatCallback(
                    hydrate_channel_posts_cb,
                    [self.id],
                ),
            )

        self.server.api.get_channel_members(
            channel_id=self.id,
            callback=WeeChatCallback(
                hydrate_channel_users_cb,
                [self.id, 0],
            ),
        )

    def update_properties(self, channel_data):
        self.name = self._format_name(channel_data["display_name"], channel_data["name"])
        self.title = channel_data["header"]
        self.buffer.short_name = self.name
        self.buffer.title = self.title

    def _prefix_thread_message(self, message, post_id, root):
        prefix_format = (
            shared.config.format.thread_prefix_root.value if root else shared.config.format.thread_prefix.value
        )
        prefix_color = shared.config.color.thread_prefix_root.value if root else shared.config.color.thread_prefix.value

        if shared.config.look.thread_prefix_user_color.value:
            try:
                prefix_color = self._posts[post_id].user.color
            except KeyError:
                prefix_color = "default"

        suffix_string = shared.config.look.thread_prefix_suffix.value
        suffix_color = shared.config.color.thread_prefix_suffix.value
        suffix = colorize(suffix_string, suffix_color)

        prefix = prefix_format.format(post_id[:3])
        prefix_empty = f"{' ' * len(prefix)} {suffix} "
        prefix = colorize(prefix, prefix_color)
        prefix_full = f"{prefix} {suffix} "

        lines = message.split("\n")
        lines = [f"{prefix_full}{lines[0]}"] + [f"{prefix_empty}{line}" for line in lines[1:]]

        return "\n".join(lines)

    def find_post_id_from_prefix(self, post_id_prefix):
        newest = None
        for i, post in self._posts.items():
            if i.startswith(post_id_prefix):
                if newest is None or post.created_at > newest.created_at:
                    newest = post

        if newest is None:
            return None

        return newest.id

    def get_post(self, post_id):
        try:
            return self._posts[post_id]
        except KeyError as e:
            raise PostNotFoundError(post_id) from e

    def register_post(self, post):
        if post.id in self._posts:
            post.edit_from(self._posts[post.id])

        self._posts[post.id] = post

    def remove_post(self, post_id):
        del self._posts[post_id]

        message = colorize(shared.config.look.deleted_suffix.value, shared.config.color.deleted.value)

        self.buffer.update_last_line_matching_tag(
            f"post_id_{post_id}",
            {"message": message, "tags_array": ""},
        )

    def update_post(self, post_id):
        post = self._posts[post_id]

        message = post.render_message()

        if post.root_id:
            message = self._prefix_thread_message(message, post.root_id, root=False)
        elif post.thread_root:
            message = self._prefix_thread_message(message, post.id, root=True)

        self.buffer.update_last_line_matching_tag(
            f"post_id_{post.id}",
            {"message": message},
        )

    def write_post(self, post_id):
        if self._is_loading:
            # the post will get automatically written later when the loading is over
            return

        post = self._posts[post_id]

        tags = [f"post_id_{post.id}"]

        root_post = self._posts.get(post.root_id)
        if root_post:
            root_post.thread_root = True
            self.update_post(root_post.id)

        if post.read:
            tags.append("notify_none")
        else:
            tags.append(self.get_post_notify_tag(post, root_post))

        if post.user.is_me:
            tags.append("no_highlight")

        if post.created_at <= self.last_viewed_at:
            # Prevent the duplication of messages in log
            # This is not perfect as it doesn't prevent the duplication of new messages
            # that are not read when the plugin is unloaded
            tags.append("no_log")

        prefix = f"{post.render_nick()}\t"
        if post.type in ["system_join_channel", "system_join_team"]:
            prefix = weechat.prefix("join")
        elif post.type in ["system_leave_channel", "system_leave_team"]:
            prefix = weechat.prefix("quit")

        message = post.render_message()
        if post.root_id:
            message = self._prefix_thread_message(message, post.root_id, root=False)

        date = int(post.created_at / 1000)

        self.buffer.print(f"{prefix}{message}", date, tags)

        post.written_to_buffer = True

        self.last_post_id = post.id

    def _write_posts(self):
        posts = [post for post in self._posts.values() if not post.written_to_buffer]
        posts = sorted(posts, key=lambda post: post.created_at)
        for post in posts:
            self.write_post(post.id)

    def mark_as_read(self):
        if self.last_post_id and self.last_post_id == self.last_read_post_id:  # prevent spamming on buffer switch
            return

        self.server.api.post_channel_view(
            channel_id=self.id,
        )

    def set_loading(self, loading):
        self._is_loading = loading
        self._update_buffer_name()

        if not loading:
            self._write_posts()

    def is_loading(self):
        return self._is_loading

    def mute(self):
        self._is_muted = True
        self._update_buffer_name()

        self.buffer.notify = "1"  # highlight only

    def unmute(self):
        self._is_muted = False
        self._update_buffer_name()

        # using "/buffer notify reset" doesn't seem to do the trick
        buffer_full_name = self.buffer.full_name
        self.buffer.run_command(f"/mute /unset weechat.notify.{buffer_full_name}")

    def _format_buffer_name(self):
        parent_buffer_name = self.server.buffer.name
        # use "!" character so that the buffer gets sorted just after the server buffer and before all teams buffers
        return f"{parent_buffer_name[:-1]}.!.{self.name}"

    def _format_name(self, display_name, name):
        try:
            final_name = getattr(shared.config.channel_name_override, name).value
        except AttributeError:
            final_name = display_name

        type_name = self.__class__.__name__.replace("Channel", "").lower()
        prefix = getattr(shared.config.look, f"channel_prefix_{type_name}").value

        return f"{prefix}{final_name}"

    def unload(self):
        if self._is_unloading:
            return
        self._is_unloading = True

        self.buffer.unload()

        self._unregister()


def channel_input_cb(data, buffer_pointer, input_data):
    channel = get_channel_from_buffer_pointer(buffer_pointer)

    channel.server.api.post_post(
        post={
            "channel_id": channel.id,
            "message": input_data,
        },
    )

    return weechat.WEECHAT_RC_OK


class HiddenChannelError(Exception):
    def __init__(self):
        super().__init__("This channel is hidden")


class InvalidChannelTypeError(Exception):
    def __init__(self, channel_id, channel_type):
        super().__init__(f"Channel type '{channel_type}' ({channel_id}) is invalid")


def create_channel(data, server):
    try:
        match data["type"]:
            case DirectChannel.TYPE_API_ID:
                return DirectChannel(server, **data)
            case GroupChannel.TYPE_API_ID:
                return GroupChannel(server, **data)
            case PrivateChannel.TYPE_API_ID:
                team = server.teams[data["team_id"]]
                return PrivateChannel(team, **data)
            case PublicChannel.TYPE_API_ID:
                team = server.teams[data["team_id"]]
                return PublicChannel(team, **data)
            case _:
                raise InvalidChannelTypeError(data["id"], data["type"])

    except (ClosedChannelError, DeletedUserError, UserNotFoundError) as e:
        raise HiddenChannelError from e




class ClosedChannelError(Exception):
    def __init__(self, channel_id, channel_name):
        super().__init__(f"Channel {channel_name} ({channel_id}) is closed")


class DeletedUserError(Exception):
    def __init__(self, user_id, username):
        super().__init__(f"User {username} ({user_id}) is deleted")


class DirectChannel(ServerChannelBase):
    TYPE_API_ID = "D"

    def __init__(self, server, **kwargs):
        match = re.match(r"(\w+)__(\w+)", kwargs["name"])
        user = server.get_user(match.group(1))
        if user.is_me:
            user = server.get_user(match.group(2))

        if user.id in server.closed_channels:
            server.closed_channels[user.id] = kwargs["id"]
            raise ClosedChannelError(kwargs["id"], kwargs["name"])

        if user.deleted:
            raise DeletedUserError(user.id, user.username)

        self.user = user
        super().__init__(server, **kwargs)
        self._status = None

    def _register(self):
        self.server.register_channel(self)

    def _unregister(self):
        self.server.unregister_channel(self.id)

    def get_post_notify_tag(self, post, root_post):
        return "notify_private"

    def set_status(self, status):
        self._status = status
        self._update_buffer_name()

    def _update_buffer_name(self):
        prefix = ""
        if self._is_loading:
            prefix += shared.config.look.channel_loading_indicator.value

        try:
            prefix += getattr(shared.config.look, f"channel_prefix_direct_{self._status}").value
        except AttributeError:
            prefix += "?"

        color = ""
        if self._is_muted:
            color = weechat.color(shared.config.color.channel_muted.value)
        if self._status != "online" and shared.config.look.buflist_color_away_nick.value:
            color += weechat.color(f"|{shared.config.color.nicklist_away.value}")

        self.buffer.short_name = f"{color}{prefix}{self.name}"

    def _format_name(self, display_name, name):
        return self.user.nick


class GroupChannel(ServerChannelBase):
    TYPE_API_ID = "G"

    def __init__(self, server, **kwargs):
        if kwargs["id"] in server.closed_channels:
            raise ClosedChannelError(kwargs["id"], kwargs["name"])

        super().__init__(server, **kwargs)

    def _register(self):
        self.server.register_channel(self)

    def _unregister(self):
        self.server.unregister_channel(self.id)

    def get_post_notify_tag(self, post, root_post):
        if root_post and root_post.user.is_me and root_post.user != post.user:
            # if somebody in the group (not us) reply to our post
            return "notify_highlight"

        return "notify_private"


class TeamChannelBase(ServerChannelBase):
    def __init__(self, team, **kwargs):
        self.team = team
        super().__init__(team.server, **kwargs)

    def _register(self):
        self.team.register_channel(self)

    def _unregister(self):
        self.team.unregister_channel(self.id)

    def get_post_notify_tag(self, post, root_post):
        if root_post and root_post.user.is_me and root_post.user != post.user:
            # if somebody in the channel (not us) reply to our post
            return "notify_highlight"

        return "notify_message"

    def _format_buffer_name(self):
        parent_buffer_name = self.team.buffer.name
        return f"{parent_buffer_name[:-1]}.{self.name}"


class PrivateChannel(TeamChannelBase):
    TYPE_API_ID = "P"


class PublicChannel(TeamChannelBase):
    TYPE_API_ID = "O"  # ordinary

NICK_GROUPS = {
    "online": "0|Online",
    "away": "1|Away",
    "dnd": "2|Do not disturb",
    "offline": "3|Offline",
    "ooo": "4|Out of office",
    "unknown": "9|Unknown",
}


class Users:
    def __init__(self, channel):
        self.channel = channel
        self.users = {}
        self._nicklist = WeeChatNicklist(self.channel.buffer)

    def __iter__(self):
        yield from self.users.values()

    def add(self, user_id):
        try:
            user = self.channel.server.get_user(user_id)
        except UserNotFoundError:
            return

        if user.deleted:
            return

        self.users[user_id] = user

        self._add_to_nicklist(user)

    def remove(self, user_id):
        try:
            user = self.users.pop(user_id)
        except KeyError:
            return

        self._remove_from_nicklist(user)

    def get(self, user_id):
        return self.users.get(user_id, None)

    def refresh(self, user_id=None):
        if user_id:
            self._refresh_user(user_id)
        else:
            for inner_user_id in self.users:
                self._refresh_user(inner_user_id)

        self._nicklist.remove_empty_groups()

    def _add_to_nicklist(self, user):
        group = self._get_nick_group(user.status)
        color = ""

        if shared.config.look.color_nicks_in_nicklist.value:
            if user.status == "online":
                color = user.color
            else:
                color = shared.config.color.nicklist_away.value

        self._nicklist.add_nick(group, user.nick, color)

    def _remove_from_nicklist(self, user):
        self._nicklist.remove_nick(user.nick)

    def _refresh_user(self, user_id):
        try:
            user = self.users[user_id]
        except KeyError:
            return

        self._remove_from_nicklist(user)
        self._add_to_nicklist(user)

    def _get_nick_group(self, status):
        try:
            name = NICK_GROUPS[status]
        except KeyError:
            name = NICK_GROUPS["unknown"]

        group = self._nicklist.get_group(name)
        if not group:
            group = self._nicklist.create_group(name, "weechat.color.nicklist_group")

        return group


class Config:
    def __init__(self):
        self._config_file = WeeChatConfigFile("wee_most")

        self.look = ConfigSectionLook(self._config_file)
        self.format = ConfigSectionFormat(self._config_file)
        self.color = ConfigSectionColor(self._config_file)
        self.file = ConfigSectionFile(self._config_file)
        self.server = ConfigSectionServer(self._config_file)
        self.channel_name_override = ConfigSectionChannelNameOverride(self._config_file)

    def load(self):
        self._config_file.load()



def config_change_server_buffer_cb():
    # need to unmerge all before (maybe) merging again
    # directly covers the "independent" value
    for server in shared.servers.values():
        if not server.is_connected():
            continue

        server.buffer.unmerge()
        for team in server.teams.values():
            team.buffer.unmerge()

    buffer_to_merge_with = get_buffer_to_merge_with()

    if buffer_to_merge_with:
        for server in shared.servers.values():
            if not server.is_connected():
                continue

            server.buffer.merge_with(buffer_to_merge_with)
            for team in server.teams.values():
                team.buffer.merge_with(buffer_to_merge_with)

    return weechat.WEECHAT_RC_OK


class ConfigSectionBase:
    section: WeeChatConfigSection

    def __init__(self, config_file, name, callback_read_option=None):
        self._section = WeeChatConfigSection(
            config_file,
            name,
            callback_read_option=callback_read_option,
        )

    def add_option(
        self,
        name,
        type,
        description,
        default_value,
        string_values=(),
        min_value=None,
        max_value=None,
        inherit=None,
        eval_expr=False,
        callback_change=None,
    ):
        setattr(
            self,
            name,
            WeeChatConfigOption(
                name,
                type,
                self._section,
                description,
                default_value,
                string_values,
                min_value=min_value,
                max_value=max_value,
                inherit=inherit,
                eval_expr=eval_expr,
                callback_change=callback_change,
            ),
        )

    def add_global_option(self, name, type, full_name):
        setattr(
            self,
            name,
            WeeChatConfigOptionGlobal(
                full_name,
                type,
            ),
        )




class ConfigSectionChannelNameOverride(ConfigSectionBase):
    def __init__(self, config_file):
        super().__init__(
            config_file,
            "channel_name_override",
            callback_read_option=WeeChatCallback(read_channel_name_override_option_cb),
        )


def read_channel_name_override_option_cb(data, config_file, section, option_name, value):
    if not re.match(r"^[a-z0-9]+$", option_name):
        return weechat.WEECHAT_CONFIG_OPTION_SET_ERROR

    shared.config.channel_name_override.add_option(
        option_name,
        "string",
        "",
        value,
    )

    return weechat.WEECHAT_CONFIG_OPTION_SET_OK_CHANGED


class ConfigSectionColor(ConfigSectionBase):
    def __init__(self, config_file):
        super().__init__(config_file, "color")

        self.add_option(
            "attachment_field",
            "color",
            "Color for the message attachment fields",
            "default",
        )
        self.add_option(
            "attachment_title",
            "color",
            "Color for the message attachment title",
            "*default",
        )
        self.add_option(
            "bot_suffix",
            "color",
            "Color for the message nick suffix when it is a bot",
            "darkgray",
        )
        self.add_option(
            "channel_muted",
            "color",
            "Color for the muted channels in the buflist",
            "darkgray",
        )
        self.add_option(
            "deleted",
            "color",
            "Color for deleted messages",
            "red",
        )
        self.add_option(
            "edited_suffix",
            "color",
            "Color for edited suffix on edited posts",
            "magenta",
        )
        self.add_option(
            "files_downloaded_suffix",
            "color",
            "Color for the suffix of downloaded files",
            "green",
        )
        self.add_option(
            "file_name",
            "color",
            "Color for the name part of a file",
            "*default",
        )
        self.add_option(
            "file_url",
            "color",
            "Color for the URL part of a file",
            "default",
        )
        self.add_option(
            "reaction",
            "color",
            "Color for the messages reactions",
            "darkgray",
        )
        self.add_option(
            "reaction_own",
            "color",
            "Color for the messages reactions you have added",
            "gray",
        )
        self.add_option(
            "reference_link",
            "color",
            "Color for the reference-style links",
            "/gray",
        )
        self.add_option(
            "thread_prefix",
            "color",
            "Color for the thread prefix of a post (see also wee_most.look.thread_prefix_user_color)",
            "blue",
        )
        self.add_option(
            "thread_prefix_root",
            "color",
            "Color for the thread prefix of a root post (see also wee_most.look.thread_prefix_user_color)",
            "blue",
        )
        self.add_option(
            "thread_prefix_suffix",
            "color",
            "Color for the thread prefix suffix, if empty uses value from weechat.color.chat_prefix_suffix",
            None,
            inherit="weechat.color.chat_prefix_suffix",
        )

        self.add_global_option(
            "chat_nick_prefix",
            "color",
            "weechat.color.chat_nick_prefix",
        )
        self.add_global_option(
            "chat_nick_self",
            "color",
            "weechat.color.chat_nick_self",
        )
        self.add_global_option(
            "chat_nick_suffix",
            "color",
            "weechat.color.chat_nick_suffix",
        )
        self.add_global_option(
            "nicklist_away",
            "color",
            "weechat.color.nicklist_away",
        )



class ConfigSectionFile(ConfigSectionBase):
    def __init__(self, config_file):
        super().__init__(config_file, "file")

        download_dir = os.environ.get("XDG_DOWNLOAD_DIR", "~/Downloads")
        self.add_option(
            "download_location",
            "string",
            "Location for storing downloaded files",
            f"{download_dir}/wee_most",
        )


class ConfigSectionFormat(ConfigSectionBase):
    def __init__(self, config_file):
        super().__init__(config_file, "format")

        self.add_option(
            "file_name",
            "string",
            "Format for the display of a file name, {} is replaced by name",
            "[{}]",
        )
        self.add_option(
            "file_url",
            "string",
            "Format for the display of a file URL, {} is replaced by URL",
            "({})",
        )
        self.add_option(
            "thread_prefix",
            "string",
            "Format for the thread prefix of a post, {} is replaced by id",
            " {} ",
        )
        self.add_option(
            "thread_prefix_root",
            "string",
            "Format for the thread prefix of a root post, {} is replaced by id",
            "[{}]",
        )


class ConfigSectionLook(ConfigSectionBase):
    def __init__(self, config_file):
        super().__init__(config_file, "look")

        self.add_option(
            "bot_suffix",
            "string",
            "The suffix for the message nick when it is a bot",
            " [BOT]",
        )
        self.add_option(
            "buflist_color_away_nick",
            "boolean",
            "Use nicklist_away color for direct channels name in buflist if user is not online",
            "on",
        )
        self.add_option(
            "channel_loading_indicator",
            "string",
            "Indicator for channels being loaded with content",
            "…",
        )
        self.add_option(
            "channel_prefix_direct_away",
            "string",
            'The prefix of buffer names for direct channels if user status is "away"',
            "-",
        )
        self.add_option(
            "channel_prefix_direct_dnd",
            "string",
            'The prefix of buffer names for direct channels if user status is "do not disturb"',
            "@",
        )
        self.add_option(
            "channel_prefix_direct_offline",
            "string",
            'The prefix of buffer names for direct channels if user status is "offline"',
            " ",
        )
        self.add_option(
            "channel_prefix_direct_online",
            "string",
            'The prefix of buffer names for direct channels if user status is "online"',
            "+",
        )
        self.add_option(
            "channel_prefix_direct_ooo",
            "string",
            'The prefix of buffer names for direct channels if user status is "out of office"',
            "_",
        )
        self.add_option(
            "channel_prefix_group",
            "string",
            "The prefix of buffer names for group channels",
            "&",
        )
        self.add_option(
            "channel_prefix_private",
            "string",
            "The prefix of buffer names for private channels",
            "%",
        )
        self.add_option(
            "channel_prefix_public",
            "string",
            "The prefix of buffer names for public channels",
            "#",
        )
        self.add_option(
            "color_nicks_in_nicklist",
            "boolean",
            "use nick color in nicklist, if empty uses value from irc.look.color_nicks_in_nicklist",
            None,
            inherit="irc.look.color_nicks_in_nicklist",
        )
        self.add_option(
            "deleted_suffix",
            "string",
            "The suffix for deleted posts",
            "(deleted)",
        )
        self.add_option(
            "edited_suffix",
            "string",
            "The suffix for edited posts",
            "(edited)",
        )
        self.add_option(
            "files_downloaded_suffix",
            "string",
            "The suffix for downloaded files",
            "(downloaded)",
        )
        self.add_option(
            "nick_full_name",
            "boolean",
            "Use full name instead of username as nick",
            "off",
        )
        self.add_option(
            "reaction_as",
            "enum",
            "Display reaction as: emoji (😄), name (:smile:), both (:smile:😄)",
            "name",
            string_values=("emoji", "name", "both"),
        )
        self.add_option(
            "reaction_group",
            "boolean",
            "Group reactions by emoji",
            "on",
        )
        self.add_option(
            "reaction_nick_colorize",
            "boolean",
            "Colorize the reaction nick with the user color",
            "on",
        )
        self.add_option(
            "reaction_nick_show",
            "boolean",
            "Display the nick of the user(s) alongside the reaction",
            "off",
        )
        self.add_option(
            "render_emoji_as",
            "enum",
            "Render post emoji as: emoji (😄), name (:smile:), both (:smile:😄)",
            "name",
            string_values=("emoji", "name", "both"),
        )
        self.add_option(
            "server_buffer",
            "enum",
            "merge server buffers, if empty uses value from irc.look.server_buffer",
            None,
            inherit="irc.look.server_buffer",
            string_values=("merge_with_core", "merge_without_core", "independent"),
            callback_change=WeeChatCallback(config_change_server_buffer_cb),
        )
        self.add_option(
            "thread_prefix_suffix",
            "string",
            "String displayed after the thread prefix, if empty uses value from weechat.look.prefix_suffix",
            None,
            inherit="weechat.look.prefix_suffix",
        )
        self.add_option(
            "thread_prefix_user_color",
            "boolean",
            "Use root post user color for the thread prefix",
            "",
        )

        self.add_global_option(
            "nick_prefix",
            "string",
            "weechat.look.nick_prefix",
        )
        self.add_global_option(
            "nick_suffix",
            "string",
            "weechat.look.nick_suffix",
        )
        self.add_global_option(
            "tab_width",
            "integer",
            "weechat.look.tab_width",
        )



class ConfigSectionServer(ConfigSectionBase):
    def __init__(self, config_file):
        super().__init__(
            config_file,
            "server",
            callback_read_option=WeeChatCallback(read_server_option_cb),
        )

    def create_server_config(self, id):
        return ConfigSubSectionServer(self._section, id)


class ConfigSubSectionServer:
    def __init__(self, section, id):
        self._section = section
        self._id = id

        self._add_option(
            "autoconnect",
            "boolean",
            f"Automatically connect to {self._id} at start",
            "off",
        )
        self._add_option(
            "command_2fa",
            "string",
            f"Shell command to retrieve the 2FA token of {self._id} server",
            "",
        )
        self._add_option(
            "password",
            "string",
            f"Password for authentication to {self._id} server",
            "",
            # used mostly for evaluation of ${sec.data.name}
            eval_expr=True,
        )
        self._add_option(
            "url",
            "string",
            f"URL of {self._id} server",
            "",
        )
        self._add_option(
            "username",
            "string",
            f"Username for authentication to {self._id} server",
            "",
        )
        self._add_option(
            "history_period_days",
            "integer",
            f"Period in days to load initially for {self._id} server's channels (if empty load since around oldest unread post)",
            None,
        )

    def _add_option(self, name, type, description, default_value, eval_expr=False):
        setattr(
            self,
            name,
            WeeChatConfigOption(
                f"{self._id}.{name}",
                type,
                self._section,
                description,
                default_value,
                eval_expr=eval_expr,
            ),
        )


def read_server_option_cb(data, config_file, section, option_name, value):
    option_split = option_name.split(".", maxsplit=1)
    if len(option_split) < 2:
        return weechat.WEECHAT_CONFIG_OPTION_SET_ERROR

    server_id, name = option_split
    if not server_id or not name:
        return weechat.WEECHAT_CONFIG_OPTION_SET_ERROR

    if server_id not in shared.servers:
        # create a server with default configs on first encounter
        shared.servers[server_id] = Server(server_id)

    try:
        option = getattr(shared.servers[server_id].config, name)
    except AttributeError:
        return weechat.WEECHAT_CONFIG_OPTION_SET_OPTION_NOT_FOUND

    return option.set_value(value)




@dataclass
class Command:
    name: str
    args: str
    description: str
    completion: str = ""


commands = []


def weechat_command(
    args: str = "",
    completion: str = "",
):

    def wrapper(f):
        name = f.__name__.removeprefix("command_").replace("_", " ")
        expected_args_count = len(re.findall(r"<[a-z0-9-]+>", args))
        fnames = f.__code__.co_varnames
        mattermost_channel_required = len(fnames) > 1 and fnames[1] == "channel"
        mattermost_post_required = mattermost_channel_required and len(fnames) > 2 and fnames[2] == "post"

        @wraps(f)
        def wrapped(buffer_pointer, args):
            if mattermost_channel_required:
                channel = get_channel_from_buffer_pointer(buffer_pointer)

                if not channel:
                    write_command_error(
                        "Command must be executed on a Mattermost channel buffer", command=name, args=args
                    )
                    return weechat.WEECHAT_RC_ERROR

            if len(args.split(None, expected_args_count - 1)) != expected_args_count:
                write_command_error("Error with command", command=name, args=args)
                return weechat.WEECHAT_RC_ERROR

            if mattermost_post_required:
                post_id, _, args = args.partition(" ")
                try:
                    post = channel.get_post(post_id)
                except PostNotFoundError:
                    write_command_error(f'Cannot find post id "{post_id}"')
                    return weechat.WEECHAT_RC_ERROR

            if mattermost_post_required:
                err = f(args, channel, post)
            elif mattermost_channel_required:
                err = f(args, channel)
            else:
                err = f(args)

            if err:
                write_command_error(err)
                return weechat.WEECHAT_RC_ERROR

            return weechat.WEECHAT_RC_OK

        description = f.__doc__
        commands.append(Command(name, args, description, completion))

        return wrapped

    return wrapper


@weechat_command(
    args="<server-id>",
)
def command_server_add(args):
    "add a server"

    server_id = args
    shared.servers[server_id] = Server(server_id)

    shared.core_buffer.print(f'Server "{server_id}" added. You should now configure it.')
    shared.core_buffer.print(f"/set wee_most.server.{server_id}.*")


@weechat_command(
    args="<server-id>",
    completion="%(mattermost_server_ids)",
)
def command_server_connect(args):
    "connect to a server"

    server_id = args

    try:
        server = shared.servers[server_id]
    except KeyError:
        return f"Server {server_id} does not exist"

    server.connect()


@weechat_command(
    args="<server-id>",
    completion="%(mattermost_server_ids)",
)
def command_server_disconnect(args):
    "disconnect from a server"

    server_id = args

    try:
        server = shared.servers[server_id]
    except KeyError:
        return f"Server {server_id} does not exist"

    server.disconnect()


@weechat_command(
    args="<mattermost-command>",
    completion="%(mattermost_slash_commands)",
)
def command_slash(args, channel):
    "send a plain slash command"

    if hasattr(channel, "team"):
        team_id = channel.team.id
    else:
        team_id = next(iter(channel.server.teams.keys()))

    channel.server.api.post_command(
        team_id=team_id,
        channel_id=channel.id,
        command=f"/{args}",
    )


@weechat_command(
    args="<post-id-prefix> <message>",
)
def command_post_reply(args, channel):
    "reply to a post"

    post_id_prefix, _, message = args.partition(" ")

    post_id = channel.find_post_id_from_prefix(post_id_prefix)

    try:
        post = channel.get_post(post_id)
    except PostNotFoundError:
        return f'Cannot find post id "{post_id}"'

    channel.server.api.post_post(
        post={
            "channel_id": channel.id,
            "message": message,
            "root_id": post.root_id or post.id,
        },
    )


@weechat_command(
    args="<post-id>",
)
def command_post_reaction_toggle_nicks(args, channel, post):
    "toggle the display of reaction nicks on a post"

    post.toggle_reaction_nicks()
    post.channel.update_post(post.id)


@weechat_command(
    args="<post-id> <emoji-name>",
    completion="%(mattermost_emojis)",
)
def command_post_reaction_add(args, channel, post):
    "react to a post"

    emoji_name = args

    channel.server.api.post_reaction(
        emoji_name=emoji_name,
        post_id=post.id,
    )


@weechat_command(
    args="<post-id> <emoji-name>",
    completion="%(mattermost_emojis)",
)
def command_post_reaction_toggle(args, channel, post):
    "toggle a reaction on a post"

    emoji_name = args

    has_reaction = False
    for r in post.get_my_reactions():
        if r.emoji_name == emoji_name.strip(":"):
            has_reaction = True
            break

    if has_reaction:
        channel.server.api.delete_reaction(
            emoji_name=emoji_name,
            post_id=post.id,
        )
    else:
        channel.server.api.post_reaction(
            emoji_name=emoji_name,
            post_id=post.id,
        )


@weechat_command(
    args="<post-id> <emoji-name>",
    completion="%(mattermost_emojis)",
)
def command_post_reaction_delete(args, channel, post):
    "remove a reaction to a post"

    emoji_name = args

    channel.server.api.delete_reaction(
        emoji_name=emoji_name,
        post_id=post.id,
    )


@weechat_command(
    args="<post-id>",
)
def command_post_reaction_delete_all(args, channel, post):
    "remove a reaction to a post"

    for r in post.get_my_reactions():
        channel.server.api.delete_reaction(
            emoji_name=r.emoji_name,
            post_id=post.id,
        )


@weechat_command(
    args="<post-id>",
)
def command_post_delete(args, channel, post):
    "delete a post"

    channel.server.api.delete_post(
        post_id=post.id,
    )


def mattermost_command_cb(data, buffer, args):
    cmd_parts = []
    valid_cmd = None
    max_depth = 4

    for part in re.finditer("[^ ]+", args):
        if max_depth == 0:
            break
        max_depth -= 1

        cmd_parts.append(part.group(0))
        if f"command_{'_'.join(cmd_parts)}" in globals():
            valid_cmd = (f"command_{'_'.join(cmd_parts)}", args[part.end(0) :].strip())

    if not valid_cmd:
        write_command_error("Invalid command", full_command=args)
        return weechat.WEECHAT_RC_ERROR

    return globals()[valid_cmd[0]](buffer, valid_cmd[1])


def write_command_error(message, *, full_command="", command="", args=""):
    command_parts = ["/mattermost"]
    if full_command:
        command_parts.append(full_command)
    else:
        command_parts.append(command)
        command_parts.append(args)
    full_command = " ".join(filter(None, command_parts))
    shared.core_buffer.print(f'{message} "{full_command}" (help on command: /help mattermost)', error=True)


def setup_commands():
    WeeChatHookCommand(
        "mattermost",
        "Mattermost commands",
        "||".join([f"{c.name} {c.args}" for c in commands]),
        "\n".join([f"{c.name.rjust(10)}: {c.description}" for c in commands]),
        "||".join([f"{c.name} {c.completion}" for c in commands]),
        callback=WeeChatCallback(mattermost_command_cb),
    )




@dataclass
class Completion:
    item: str
    description: str
    callback: WeeChatCallback


completions = []


def weechat_completion(f):
    item = f.__name__.removeprefix("completion_")
    fnames = f.__code__.co_varnames
    mattermost_channel_required = len(fnames) > 1 and fnames[1] == "channel"

    @wraps(f)
    def wrapper(data, completion_item, buffer_pointer, completion):
        if mattermost_channel_required:
            channel = get_channel_from_buffer_pointer(buffer_pointer)

            if not channel:
                return weechat.WEECHAT_RC_OK

            err = f(completion, channel)
        else:
            err = f(completion)

        if err:
            return weechat.WEECHAT_RC_ERROR

        return weechat.WEECHAT_RC_OK

    description = f.__doc__
    completions.append(Completion(item, description, WeeChatCallback(wrapper)))

    return wrapper


@weechat_completion
def completion_mattermost_team_channels(completion):
    "complete team channels (private/public) for Mattermost"

    for server in shared.servers.values():
        weechat.completion_list_add(completion, server.id, 0, weechat.WEECHAT_LIST_POS_SORT)
        for team in server.teams.values():
            for channel in team.channels.values():
                buffer_name = channel.buffer.short_name
                weechat.completion_list_add(completion, buffer_name, 0, weechat.WEECHAT_LIST_POS_SORT)


@weechat_completion
def completion_mattermost_server_channels(completion):
    "complete server channels (direct/group) for Mattermost"

    for server in shared.servers.values():
        for channel in server.channels.values():
            buffer_name = channel.buffer.short_name
            weechat.completion_list_add(completion, buffer_name, 0, weechat.WEECHAT_LIST_POS_SORT)


@weechat_completion
def completion_mattermost_server_ids(completion):
    "complete server ids for Mattermost"

    for server_id in shared.servers:
        weechat.completion_list_add(completion, server_id, 0, weechat.WEECHAT_LIST_POS_SORT)


@weechat_completion
def completion_mattermost_slash_commands(completion):
    "complete Mattermost slash commands"

    slash_commands = [
        "away",
        "code",
        "collapse",
        "dnd",
        "echo",
        "expand",
        "groupmsg",
        "header",
        "help",
        "invite",
        "invite_people",
        "join",
        "kick",
        "leave",
        "logout",
        "me",
        "msg",
        "mute",
        "offline",
        "online",
        "purpose",
        "rename",
        "search",
        "settings",
        "shortcuts",
        "shrug",
        "status",
    ]

    for slash_command in slash_commands:
        weechat.completion_list_add(completion, slash_command, 0, weechat.WEECHAT_LIST_POS_SORT)


# use same item name as default weechat
@weechat_completion
def completion_nicks(completion, channel):
    "complete @-nicks for Mattermost"

    for user in channel.users:
        weechat.completion_list_add(completion, user.username, 1, weechat.WEECHAT_LIST_POS_SORT)
        weechat.completion_list_add(completion, f"@{user.username}", 1, weechat.WEECHAT_LIST_POS_SORT)


@weechat_completion
def completion_mattermost_emojis(completion, channel):
    "complete :emojis: for Mattermost"

    for emoji in shared.default_emojis:
        weechat.completion_list_add(completion, f":{emoji}:", 0, weechat.WEECHAT_LIST_POS_SORT)

    for emoji in channel.server.custom_emojis:
        weechat.completion_list_add(completion, f":{emoji}:", 0, weechat.WEECHAT_LIST_POS_SORT)


@weechat_completion
def completion_mattermost_mentions(completion, channel):
    "complete @-mentions for Mattermost"

    for mention in MENTIONS:
        weechat.completion_list_add(completion, mention, 0, weechat.WEECHAT_LIST_POS_SORT)


def setup_completions():
    for c in completions:
        WeeChatHookCompletion(c.item, c.description, callback=c.callback)

cursor_keybindings = {
    "+": "hsignal:mattermost_cursor_post_toggle_reaction; /input insert :+1:; /input return",
    "-": "hsignal:mattermost_cursor_post_toggle_reaction; /input insert :-1:; /input return",
    "D": "hsignal:mattermost_cursor_post_delete",
    "F": "hsignal:mattermost_cursor_post_save_files",
    "R": "hsignal:mattermost_cursor_post_delete_all_reactions",
    "f": "hsignal:mattermost_cursor_post_open_files",
    "o": "hsignal:mattermost_cursor_post_open",
    "r": "hsignal:mattermost_cursor_post_toggle_reaction; /input insert :; /cursor stop",
    "t": "hsignal:mattermost_cursor_post_reply; /cursor stop",
    "u": "hsignal:mattermost_cursor_post_insert_url; /cursor stop",
    "v": "hsignal:mattermost_cursor_post_toggle_reaction_nicks",
}


def setup_keybindings():
    weechat.key_bind(
        "cursor",
        {f"@chat(python.wee_most.*):{key}": command for key, command in cursor_keybindings.items()},
    )




@dataclass
class Signal:
    name: str
    callback: WeeChatCallback


signals = []
hsignals = []


def weechat_signal_cursor_post(f):
    name = f.__name__.removeprefix("signal_")

    @wraps(f)
    def wrapper(data, signal, signal_data):
        tags = signal_data["_chat_line_tags"].split(",")

        for tag in tags:
            if tag.startswith("post_id_"):
                post_id = tag[8:]
                break
        else:
            return weechat.WEECHAT_RC_OK

        buffer_pointer = signal_data["_buffer"]

        channel = get_channel_from_buffer_pointer(buffer_pointer)
        if not channel:
            return weechat.WEECHAT_RC_ERROR

        try:
            post = channel.get_post(post_id)
        except PostNotFoundError:
            return weechat.WEECHAT_RC_ERROR

        err = f(post)

        if err:
            return weechat.WEECHAT_RC_ERROR

        return weechat.WEECHAT_RC_OK

    hsignals.append(Signal(name, WeeChatCallback(wrapper)))

    return wrapper


def weechat_signal(f):
    name = f.__name__.removeprefix("signal_")

    @wraps(f)
    def wrapper(data, signal, signal_data):
        err = f(signal_data)

        if err:
            return weechat.WEECHAT_RC_ERROR

        return weechat.WEECHAT_RC_OK

    signals.append(Signal(name, WeeChatCallback(wrapper)))

    return wrapper


@weechat_signal_cursor_post
def signal_cursor_post_insert_id(post):
    post.channel.buffer.run_command(f"/input insert \\x20{post.id}\\x20")


@weechat_signal_cursor_post
def signal_cursor_post_insert_url(post):
    post.channel.buffer.run_command(f"/input insert \\x20{post.url}\\x20")


@weechat_signal_cursor_post
def signal_cursor_post_delete(post):
    post.channel.buffer.run_command(f"/input send /mattermost post delete {post.id}")


@weechat_signal_cursor_post
def signal_cursor_post_reply(post):
    post.channel.buffer.run_command("/input delete_line")
    post.channel.buffer.run_command(f"/input insert /mattermost post reply {post.id}\\x20")


@weechat_signal_cursor_post
def signal_cursor_post_toggle_reaction_nicks(post):
    post.channel.buffer.run_command(f"/input send /mattermost post reaction toggle_nicks {post.id}")


@weechat_signal_cursor_post
def signal_cursor_post_add_reaction(post):
    post.channel.buffer.run_command("/input delete_line")
    post.channel.buffer.run_command(f"/input insert /mattermost post reaction add {post.id}\\x20")


@weechat_signal_cursor_post
def signal_cursor_post_toggle_reaction(post):
    post.channel.buffer.run_command("/input delete_line")
    post.channel.buffer.run_command(f"/input insert /mattermost post reaction toggle {post.id}\\x20")


@weechat_signal_cursor_post
def signal_cursor_post_delete_reaction(post):
    post.channel.buffer.run_command("/input delete_line")
    post.channel.buffer.run_command(f"/input insert /mattermost post reaction delete {post.id}\\x20")


@weechat_signal_cursor_post
def signal_cursor_post_delete_all_reactions(post):
    post.channel.buffer.run_command(f"/input send /mattermost post reaction delete all {post.id}")


@weechat_signal_cursor_post
def signal_cursor_post_open(post):
    post.open()


@weechat_signal_cursor_post
def signal_cursor_post_save_files(post):
    post.save_files(download_if_missing=True)


@weechat_signal_cursor_post
def signal_cursor_post_open_files(post):
    post.open_files(download_if_missing=True)


@weechat_signal
def signal_buffer_switch(buffer_pointer):
    if shared.previous_channel:
        shared.previous_channel.mark_as_read()

    channel = get_channel_from_buffer_pointer(buffer_pointer)
    if channel:
        channel.server.api.post_users_status_ids(
            user_ids=[user.id for user in channel.users],
            callback=WeeChatCallback(
                hydrate_channel_users_status_cb,
                [channel.id],
            ),
        )

    shared.previous_channel = channel


def setup_signals():
    for s in hsignals:
        WeeChatHookHSignal(
            f"mattermost_{s.name}",
            callback=s.callback,
        )

    for s in signals:
        WeeChatHookSignal(
            s.name,
            callback=s.callback,
        )




def shutdown_cb():
    for server in shared.servers.values():
        if server.is_connected():
            server.disconnect()

    return weechat.WEECHAT_RC_OK


def register_script():
    shutdown_callback = WeeChatCallback(shutdown_cb)

    weechat.register(
        "wee_most",
        "Damien Tardy-Panis <damien.dev@tardypad.me>",
        "0.4.0",
        "GPL3",
        "Mattermost integration",
        shutdown_callback.name,
        shutdown_callback.data_as_string(),
    )


def load_default_emojis():
    data_dir = weechat.info_get("weechat_data_dir", "")
    emojis_file_path = f"{data_dir}/wee_most_emojis.json"
    try:
        with open(emojis_file_path, "r") as emojis_file:
            shared.default_emojis = json.load(emojis_file)
    except OSError:
        pass


def setup():
    register_script()

    shared.core_buffer = WeeChatBufferCore()

    load_default_emojis()

    shared.config = Config()
    shared.config.load()

    setup_commands()
    setup_completions()
    setup_keybindings()
    setup_signals()
    setup_timers()



def get_buffer_user_status_cb(data, remaining_calls):
    buffer_pointer = weechat.current_buffer()
    channel = get_channel_from_buffer_pointer(buffer_pointer)

    if channel:
        channel.server.api.post_users_status_ids(
            user_ids=[user.id for user in channel.users],
            callback=WeeChatCallback(
                hydrate_channel_users_status_cb,
                [channel.id],
            ),
        )

    return weechat.WEECHAT_RC_OK


def setup_timers():
    WeeChatHookTimer(
        60 * 1000,
        callback=WeeChatCallback(get_buffer_user_status_cb),
    )


class Attachment:
    def __init__(self, **kwargs):
        self.pretext = kwargs.get("pretext")
        self.author = kwargs.get("author_name")
        self.title = kwargs.get("title")
        self.title_link = kwargs.get("title_link")
        self.text = kwargs.get("text")
        self.footer = kwargs.get("footer")
        self.fields = kwargs.get("fields")

    def render(self):
        att = []

        if self.pretext:
            att.append(self.pretext)

        if self.author:
            att.append(self.author)

        title = ""
        # write link as markdown link for later generic formatting
        if self.title and self.title_link:
            title = f"{self.title} []({self.title_link})"
        elif self.title:
            title = self.title
        elif self.title_link:
            title = f"[]({self.title_link})"

        if title:
            att.append(colorize(format_style(title), shared.config.color.attachment_title.value))

        if self.text:
            att.append(self.text)

        if self.fields:
            for field in self.fields:
                field_text = ""
                if field["title"] and field["value"]:
                    field_text = f"{field['title']}: {field['value']}"
                elif field["title"]:
                    field_text = f"{field['title']}: "
                elif field["value"]:
                    field_text = field["value"]

                if field_text:
                    att.append(colorize(format_style(field_text), shared.config.color.attachment_field.value))

        if self.footer:
            att.append(self.footer)

        return format_markdown_links("\n".join(att))


class Attachments:
    def __init__(self, **kwargs):
        self._data = []

        if "attachments" in kwargs["props"] and kwargs["props"]["attachments"] is not None:
            for attachment_data in kwargs["props"]["attachments"]:
                self._data.append(Attachment(**attachment_data))

    def render(self):
        return "\n\n".join([a.render() for a in self._data])




class File:
    def __init__(self, server, post, **kwargs):
        self.id = kwargs["id"]
        self.name = kwargs["name"]
        self.extension = kwargs["extension"]
        self.server = server
        self.post = post
        self.url = server.api_url(f"files/{self.id}")

        self._dir_path_download = os.path.expanduser(shared.config.file.download_location.value)
        self._dir_path_tmp = weechat.string_eval_path_home(
            "${weechat_runtime_dir}" + f"/wee_most_files_{self.server.id}",
            {},
            {},
            {},
        )

    def render(self):
        name = colorize(shared.config.format.file_name.value.format(self.name), shared.config.color.file_name.value)
        url = colorize(shared.config.format.file_url.value.format(self.url), shared.config.color.file_url.value)

        text = f"{name}{url}"

        if self._is_downloaded():
            suffix = colorize(
                shared.config.look.files_downloaded_suffix.value, shared.config.color.files_downloaded_suffix.value
            )
            text += f"\n{suffix}"

        return text

    @property
    def _path_tmp(self):
        return f"{self._dir_path_tmp}/{self.id}.{self.extension}"

    @property
    def _path_download(self):
        return f"{self._dir_path_download}/{self.id}-{self.name}"

    def _is_downloaded(self):
        return os.path.isfile(self._path_download)

    def _download(self, action):
        if not os.path.exists(self._dir_path_tmp):
            try:
                os.makedirs(self._dir_path_tmp)
            except OSError:
                self.server.buffer.print(
                    f"Failed to create directory for downloading files: {self._dir_path_tmp}", error=True
                )
                return

        # TODO: fix this deferred import used to prevent circular imports

        self.server.api.get_file(
            file_id=self.id,
            file_out_path=self._path_tmp,
            callback=WeeChatCallback(
                file_get_cb,
                [self.post.channel.id, self.post.id, self.id, action],
            ),
        )

    def save(self, download_if_missing=False):
        if self._is_downloaded():
            return

        if not os.path.isfile(self._path_tmp):
            if download_if_missing:
                self._download(action="save")
                return

            self.server.buffer.print(f"Failed to save file {self.id}: not downloaded", error=True)
            return

        if not os.path.exists(self._dir_path_download):
            try:
                os.makedirs(self._dir_path_download)
            except OSError:
                self.server.buffer.print(
                    f"Failed to create directory for downloading files: {self._dir_path_download}", error=True
                )
                return

        try:
            shutil.copyfile(self._path_tmp, self._path_download)
        except OSError:
            self.server.buffer.print(f"Failed to copy file to download directory: {self._path_download}", error=True)
            return

        self.post.channel.update_post(self.post.id)

    def open(self, download_if_missing=False):
        if not os.path.isfile(self._path_tmp):
            if download_if_missing:
                self._download(action="open")
                return

            self.server.buffer.print(f"Failed to open file {self.id}: not downloaded", error=True)
            return

        open_file(self._path_tmp)


class Files:
    def __init__(self, server, post, **kwargs):
        self._data = {}

        if "metadata" in kwargs and "files" in kwargs["metadata"]:
            for file_data in kwargs["metadata"]["files"]:
                file = File(server, post, **file_data)
                self._data[file.id] = file

    def render(self):
        return "\n".join([f.render() for f in self._data.values()])

    def save(self, file_id=None, download_if_missing=False):
        if file_id:
            self._data[file_id].save(download_if_missing)
        else:
            for file in self._data.values():
                file.save(download_if_missing)

    def open(self, file_id=None, download_if_missing=False):
        if file_id:
            self._data[file_id].open(download_if_missing)
        else:
            for file in self._data.values():
                file.open(download_if_missing)


class Post:
    def __init__(self, channel, **kwargs):
        self.id = kwargs["id"]
        self.root_id = kwargs["root_id"]
        self.channel = channel
        self.message = kwargs["message"]
        self.type = kwargs["type"]
        self.created_at = kwargs["create_at"]
        self.edited = kwargs["edit_at"] != 0

        if kwargs["delete_at"] != 0:
            raise DeletedPostError(self.id)

        self.user = self.channel.server.get_user(kwargs["user_id"])

        self._files = Files(self.channel.server, self, **kwargs)
        self._reactions = Reactions(self.channel.server, **kwargs)
        self._attachments = Attachments(**kwargs)

        self.from_bot = kwargs["props"].get("from_bot", False) or kwargs["props"].get("from_webhook", False)
        self.username_override = kwargs["props"].get("override_username")

        # custom properties (not from Mattermost post data)
        self.thread_root = False
        self.written_to_buffer = False

        self.channel.register_post(self)

    @property
    def read(self):
        return self.created_at <= self.channel.last_viewed_at

    @property
    def url(self):
        if hasattr(self.channel, "team"):
            team_name = self.channel.team.name
        else:
            team_name = next(iter(self.channel.server.teams.values())).name

        return self.channel.server.url(f"{team_name}/pl/{self.id}")

    def edit_from(self, post):
        self.thread_root = post.thread_root
        self.written_to_buffer = post.written_to_buffer

    def render_nick(self):
        prefix_string = shared.config.look.nick_prefix.value
        prefix_color = shared.config.color.chat_nick_prefix.value
        prefix = colorize(prefix_string, prefix_color)

        suffix_string = shared.config.look.nick_suffix.value
        suffix_color = shared.config.color.chat_nick_suffix.value
        suffix = colorize(suffix_string, suffix_color)

        nick = self.username_override or self.user.nick
        nick = colorize(nick, self.user.color)

        if self.from_bot:
            nick += colorize(shared.config.look.bot_suffix.value, shared.config.color.bot_suffix.value)

        return f"{prefix}{nick}{suffix}"

    def render_message(self):
        # remove tabs to prevent display issue on multiline messages
        # where 2 tabs at the beginning of a line results in no alignment
        tab_width = shared.config.look.tab_width.value
        main_text = self.message.replace("\t", " " * tab_width)

        main_text = main_text.strip("\n")
        main_text = format_markdown_links(main_text)

        if self.edited and main_text:
            suffix = colorize(shared.config.look.edited_suffix.value, shared.config.color.edited_suffix.value)
            main_text += f"\n{suffix}"

        full_text = main_text

        attachments_text = self._attachments.render()
        if attachments_text:
            full_text += "\n\n" if full_text else ""
            full_text += attachments_text

        files_text = self._files.render()
        if files_text:
            full_text += "\n" if full_text else ""
            full_text += files_text

        full_text = format_emojis(full_text)
        full_text = format_style(full_text)

        if self.edited and not main_text:
            suffix = colorize(shared.config.look.edited_suffix.value, shared.config.color.edited_suffix.value)
            full_text += f"\n{suffix}"

        full_text += self._reactions.render()

        return full_text

    def add_reaction(self, reaction):
        self._reactions.add(reaction)

    def remove_reaction(self, reaction):
        self._reactions.remove(reaction)

    def toggle_reaction_nicks(self):
        self._reactions.toggle_nicks()

    def get_my_reactions(self):
        return self._reactions.get_mine()

    def save_files(self, file_id=None, download_if_missing=False):
        self._files.save(file_id, download_if_missing)

    def open_files(self, file_id=None, download_if_missing=False):
        self._files.open(file_id, download_if_missing)

    def open(self):
        open_url(self.url)


class Reaction:
    def __init__(self, server, **kwargs):
        self.user = server.get_user(kwargs["user_id"])
        self.emoji_name = kwargs["emoji_name"]
        self.id = f"{self.user}_{self.emoji_name}"

    def render(self):
        if self.user.is_me:
            color = shared.config.color.reaction_own.value
        else:
            color = shared.config.color.reaction.value

        name = f":{colorize(self.emoji_name, color)}:"
        char = shared.default_emojis.get(self.emoji_name, "")

        match shared.config.look.reaction_as.value:
            case "emoji":
                if char:
                    return char
            case "both":
                return f"{name}{char}"

        return name

    def render_nick(self):
        user_string = self.user.nick
        if shared.config.look.reaction_nick_colorize.value:
            user_string = colorize(user_string, self.user.color)
        return user_string


class ReactionsGroup:
    def __init__(self, emoji_name, show_nicks):
        self._emoji_name = emoji_name
        self._data = []
        self._show_nicks = show_nicks

    def add_reaction(self, reaction):
        if reaction.emoji_name != self._emoji_name:
            return
        self._data.append(reaction)

    def render(self):
        main_reaction = self._data[0]
        for r in self._data:
            if r.user.is_me:
                # reaction will have then the right color
                main_reaction = r
                break

        reaction_string = main_reaction.render()

        if self._show_nicks:
            users_string = [r.render_nick() for r in self._data]
            return f"{reaction_string}({','.join(users_string)})"

        return f"{reaction_string}{len(self._data)}"


class Reactions:
    def __init__(self, server, **kwargs):
        self._data = {}
        self._show_nicks = shared.config.look.reaction_nick_show.value

        if "metadata" in kwargs and "reactions" in kwargs["metadata"]:
            for reaction_data in kwargs["metadata"]["reactions"]:
                reaction = Reaction(server, **reaction_data)
                self._data[reaction.id] = reaction

    def add(self, reaction):
        self._data[reaction.id] = reaction

    def remove(self, reaction):
        del self._data[reaction.id]

    def get_mine(self):
        return [reaction for reaction in self._data.values() if reaction.user.is_me]

    def toggle_nicks(self):
        self._show_nicks = not self._show_nicks

    def render(self):
        if not self._data:
            return ""

        reactions_string = []

        if shared.config.look.reaction_group.value:
            reactions_groups = {}
            for r in self._data.values():
                if r.emoji_name not in reactions_groups:
                    reactions_groups[r.emoji_name] = ReactionsGroup(r.emoji_name, self._show_nicks)

                reactions_groups[r.emoji_name].add_reaction(r)

            for rg in reactions_groups.values():
                reactions_string.append(rg.render())

        else:
            for r in self._data.values():
                if self._show_nicks:
                    reaction_string = f"{r.render()}({r.render_nick()})"
                else:
                    reaction_string = f"{r.render()}"

                reactions_string.append(reaction_string)

        return f" [{' '.join(reactions_string)}]"




def format_emojis(text):
    def emoji_repl(match):
        name = match[0]
        char = shared.default_emojis.get(name.strip(":"), None)

        match shared.config.look.render_emoji_as.value:
            case "emoji":
                if char:
                    return char
            case "both":
                return f"{name}{char}"

        return name

    p = re.compile(r":[a-z0-9_+-]*:")
    new_text = p.sub(emoji_repl, text)

    return new_text


# needs to be called on uncolored text
def format_style(text):
    text = re.sub(
        r"(^| |\")(?:\*\*\*|___)([^*\n`]+)(?:\*\*\*|___)(?=[^\w]|$)",
        f"\\1{weechat.color('bold')}{weechat.color('italic')}\\2{weechat.color('-bold')}{weechat.color('-italic')}",
        text,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r"(^| |\")(?:\*\*|__)([^*\n`]+)(?:\*\*|__)(?=[^\w]|$)",
        f"\\1{weechat.color('bold')}\\2{weechat.color('-bold')}",
        text,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r"(^| |\")(?:\*|_)([^*\n`]+)(?:\*|_)(?=[^\w]|$)",
        f"\\1{weechat.color('italic')}\\2{weechat.color('-italic')}",
        text,
        flags=re.MULTILINE,
    )
    return text


def format_markdown_links(text):
    links = []

    def link_repl(match):
        nonlocal links
        text, url = match.groups()
        if text == url:
            return text
        counter = len(links) + 1
        links.append(colorize(f"[{counter}]: {url}", shared.config.color.reference_link.value))
        if text:
            return f"[{text}] [{counter}]"
        return f"[{counter}]"

    p = re.compile(r"\[([^]]*)\]\(([^\)*]*)\)")
    new_text = p.sub(link_repl, text)

    if links:
        return f"{new_text}\n{'\n'.join(links)}"

    return new_text
class DuplicatedChannelError(Exception):
    def __init__(self, channel_id):
        super().__init__(f"Channel '{channel_id}' already exists")


class DuplicatedTeamError(Exception):
    def __init__(self, team_id):
        super().__init__(f"Team '{team_id}' already exists")


class ChannelNotFoundError(Exception):
    pass


class PostNotFoundError(Exception):
    def __init__(self, post_id):
        super().__init__(f"Post '{post_id}' not found")


class UserNotFoundError(Exception):
    def __init__(self, user_id):
        super().__init__(f"User '{user_id}' not found")


class DeletedPostError(Exception):
    def __init__(self, post_id):
        super().__init__(f"Post '{post_id}' is deleted")


MENTIONS = ["@here", "@channel", "@all"]


class Server:
    def __init__(self, id):
        self.id = id

        self.config = shared.config.server.create_server_config(self.id)

        self.token = self._get_saved_token()

        self.api = ServerApi(self)
        self.me = None
        self.highlight_words = []
        self._users = {}
        self.teams = {}
        self.buffer = None
        self.channels = {}
        self.ws = None
        self.ws_message_handler = ServerWebSocketMessageHandler(self)
        self._hooks = []
        self.closed_channels = {}
        self.custom_emojis = []

        self._is_unloading = False

    def _create_buffer(self):
        # use "*" character so that the buffer is unique and gets sorted before all server buffers
        buffer_name = f"wee_most.{self.id}*"

        self.buffer = Buffer(
            buffer_name,
            {
                "short_name": self.id,
            },
            {
                "server": self.id,
                "type": "server",
            },
        )

    def register_team(self, team):
        if team.id in self.teams:
            raise DuplicatedTeamError(team.id)

        self.teams[team.id] = team

    def unregister_team(self, team_id):
        if self._is_unloading:
            return

        if team_id in self.teams:
            del self.teams[team_id]

    def register_channel(self, channel):
        if channel.id in self.channels:
            raise DuplicatedChannelError(channel.id)

        self.channels[channel.id] = channel

    def unregister_channel(self, channel_id):
        if self._is_unloading:
            return

        if channel_id in self.channels:
            del self.channels[channel_id]
            return

        for team in self.teams.values():
            if channel_id in team.channels:
                del team.channels[channel_id]
                return

    def init_me(self, **kwargs):
        self.me = User(**kwargs)
        self.me.color = shared.config.color.chat_nick_self.value
        self.me.is_me = True

        if kwargs["notify_props"]["first_name"] == "true":
            self.highlight_words.append(kwargs["first_name"])

        if kwargs["notify_props"]["channel"] == "true":
            self.highlight_words.extend(MENTIONS)

        if kwargs["notify_props"]["mention_keys"]:
            self.highlight_words.extend(kwargs["notify_props"]["mention_keys"].split(","))

    def _get_saved_token(self):
        return weechat.string_eval_expression(f"${{sec.data.{self.id}_token}}", {}, {}, {})

    def save_token(self):
        weechat.command("", f"/mute secure set {self.id}_token {self.token}")

    def delete_saved_token(self):
        weechat.command("", f"/mute secure del {self.id}_token")

    def url(self, path=""):
        base_url = self.config.url.value.rstrip("/")
        if not path:
            return base_url
        return f"{base_url}/{path.lstrip('/')}"

    def api_url(self, path):
        return self.url(f"api/v4/{path.lstrip('/')}")

    def get_user(self, user_id):
        try:
            return self._users[user_id]
        except KeyError as e:
            raise UserNotFoundError(user_id) from e

    def register_user(self, user):
        self._users[user.id] = user

    def get_channel(self, channel_id):
        if channel_id in self.channels:
            return self.channels[channel_id]

        for team in self.teams.values():
            if channel_id in team.channels:
                return team.channels[channel_id]

        raise ChannelNotFoundError(f"Channel '{channel_id}' not found")

    def get_direct_channels(self):
        channels = []

        for channel in self.channels.values():
            if isinstance(channel, DirectChannel):
                channels.append(channel)

        return channels

    def get_direct_channel(self, user_id):
        for channel in self.channels.values():
            if isinstance(channel, DirectChannel) and channel.user.id == user_id:
                return channel

        raise ChannelNotFoundError(f"Direct channel for user '{user_id}' not found")

    def fetch_direct_channels_user_status(self, channel=None):
        user_ids = []

        if channel:
            user_ids.append(channel.user.id)
        else:
            for ch in self.get_direct_channels():
                user_ids.append(ch.user.id)

        self.api.post_users_status_ids(
            user_ids=user_ids,
            callback=WeeChatCallback(update_direct_channels_name_cb),
        )

    def connect(self):
        if self.is_connected():
            self.buffer.print("Already connected", error=True)
            return

        self._create_buffer()

        self.buffer.print(f"Connecting to {self.id}")

        if self.token:
            self.api.get_user(
                user_id="me",
                callback=WeeChatCallback(connect_server_cb),
            )
            return

        if self.config.command_2fa.value:
            WeeChatHookProcessHashTable(
                "sh",
                {
                    "arg1": "-c",
                    "arg2": self.config.command_2fa.value,
                    "buffer_flush": "1",
                },
                15000,
                callback=WeeChatCallback(command_2fa_response_cb, [self.id]),
            )
        else:
            self.api.user_login(
                token_2fa=None,
                callback=WeeChatCallback(connect_server_cb, ["login"]),
            )

    def disconnect(self):
        if not self.is_connected():
            self.buffer.print("Not connected", error=True)
            return weechat.WEECHAT_RC_ERROR

        self.unload()

    def is_connected(self):
        return self.buffer is not None

    def load(self):
        try:
            self.ws = ServerWebSocket(self)
        except ServerWebSocketException:
            self.buffer.print("An error occurred while creating the websocket", error=True)
            raise

        self.buffer.print(f"Connected to {self.id}")

        self._hooks.append(
            WeeChatHookTimer(
                5 * 1000,
                callback=WeeChatCallback(ws_reconnection_loop_cb, [self.id]),
            )
        )

        self._hooks.append(
            WeeChatHookTimer(
                60 * 1000,
                callback=WeeChatCallback(get_direct_channels_user_status_cb, [self.id]),
            )
        )

        self.api.get_custom_emojis(
            callback=WeeChatCallback(
                update_custom_emojis_cb,
                [0],
            ),
        )

        self.api.get_users(
            callback=WeeChatCallback(
                connect_server_users_cb,
                [0],
            ),
        )

        self.api.get_preferences(
            callback=WeeChatCallback(connect_server_preferences_cb),
        )

    def rehydrate_channels(self):
        self.buffer.print("Syncing channels...")
        for channel in self.channels.values():
            self._rehydrate_channel(channel)
        for team in self.teams.values():
            for channel in team.channels.values():
                self._rehydrate_channel(channel)

    def _rehydrate_channel(self, channel):
        channel.set_loading(True)

        self.api.get_channel_posts(
            after_post_id=channel.last_post_id,
            channel_id=channel.id,
            callback=WeeChatCallback(
                hydrate_channel_posts_cb,
                [channel.id],
            ),
        )

    def handle_lost_connection(self):
        self.buffer.print("Connection lost.")
        self.ws.close()
        self.ws = None

    def unload(self):
        if self._is_unloading:
            return
        self._is_unloading = True

        self.api.unload()

        if self.ws:
            self.ws.close()

        for hook in self._hooks:
            hook.unload()

        for channel in self.channels.values():
            channel.unload()
        for team in self.teams.values():
            team.unload()

        if self.buffer:
            self.buffer.unload()
            self.buffer = None


def command_2fa_response_cb(data, command, rc, out, err):
    server_id = data
    server = shared.servers[server_id]

    if rc == weechat.WEECHAT_HOOK_PROCESS_RUNNING:
        if err:
            server.buffer.print(err)

        if out:
            server.api.user_login(
                token_2fa=out,
                callback=WeeChatCallback(connect_server_cb, ["login"]),
            )
        return weechat.WEECHAT_RC_OK

    if rc != 0:
        server.buffer.print("Failed to retrieve 2FA token")
        return weechat.WEECHAT_RC_ERROR

    return weechat.WEECHAT_RC_OK


def ws_reconnection_loop_cb(server_id, remaining_calls):
    server = shared.servers[server_id]
    if server is not None and server.ws:
        return weechat.WEECHAT_RC_OK

    server.buffer.print("Reconnecting...")

    try:
        new_ws = ServerWebSocket(server)
    except ServerWebSocketException:
        server.buffer.print("Reconnection issue. Trying again in a few seconds...", error=True)
        return weechat.WEECHAT_RC_ERROR

    server.ws = new_ws
    server.buffer.print("Reconnected.")
    server.rehydrate_channels()

    return weechat.WEECHAT_RC_OK


def get_direct_channels_user_status_cb(server_id, remaining_calls):
    server = shared.servers[server_id]
    server.fetch_direct_channels_user_status()

    return weechat.WEECHAT_RC_OK


class Shared:
    def __init__(self):
        self.config = None
        self.previous_channel = None
        self.servers = {}
        self.default_emojis = {}
        self.platform = sys.platform
        self.core_buffer = None


shared = Shared()


class Team:
    def __init__(self, server, **kwargs):
        self.server = server
        self.id = kwargs["id"]
        self.name = kwargs["name"]
        self.display_name = kwargs["display_name"]
        self.buffer = None
        self.channels = {}

        self._create_buffer()

        self._register()

        self._is_unloading = False

    def _create_buffer(self):
        parent_buffer_name = self.server.buffer.name[:-1]
        # use "*" character so that the buffer is unique and gets sorted before all team buffers
        buffer_name = f"{parent_buffer_name}.{self.display_name}*"

        self.buffer = Buffer(
            buffer_name,
            {
                "short_name": self.display_name,
            },
            {
                "server": self.server.id,
                "team": self.id,
                "type": "server",
            },
        )

    def _register(self):
        self.server.register_team(self)

    def _unregister(self):
        self.server.unregister_team(self.id)

    def register_channel(self, channel):
        if channel.id in self.channels:
            raise DuplicatedChannelError(channel.id)

        self.channels[channel.id] = channel

    def unregister_channel(self, channel_id):
        if self._is_unloading:
            return

        if channel_id in self.channels:
            del self.channels[channel_id]

    def unload(self):
        if self._is_unloading:
            return
        self._is_unloading = True

        for channel in self.channels.values():
            channel.unload()

        self.buffer.unload()

        self._unregister()



class User:
    def __init__(self, **kwargs):
        self.id = kwargs["id"]
        self.username = kwargs["username"]
        self.first_name = kwargs["first_name"]
        self.last_name = kwargs["last_name"]
        self.status = None
        self.deleted = kwargs["delete_at"] != 0
        self.color = weechat.info_get("nick_color_name", self.username)
        self.is_me = False

    @property
    def nick(self):
        nick = self.username

        if shared.config.look.nick_full_name.value and self.first_name and self.last_name:
            nick = f"{self.first_name} {self.last_name}"

        return nick



def get_buffer_container_from_buffer_pointer(buffer_pointer):
    channel = get_channel_from_buffer_pointer(buffer_pointer)
    if channel:
        return channel

    team = get_team_from_buffer_pointer(buffer_pointer)
    if team:
        return team

    server = get_server_from_buffer_pointer(buffer_pointer)
    if server:
        return server

    return None


def get_server_from_buffer_pointer(buffer_pointer):
    server_id = weechat.buffer_get_string(buffer_pointer, "localvar_server")

    if not server_id:
        return None

    try:
        return shared.servers[server_id]
    except KeyError:
        return None


def get_team_from_buffer_pointer(buffer_pointer):
    server = get_server_from_buffer_pointer(buffer_pointer)

    if not server:
        return None

    team_id = weechat.buffer_get_string(buffer_pointer, "localvar_team")

    if not team_id:
        return None

    try:
        return server.teams[team_id]
    except KeyError:
        return None


def get_channel_from_buffer_pointer(buffer_pointer):
    server = get_server_from_buffer_pointer(buffer_pointer)

    if not server:
        return None

    channel_id = weechat.buffer_get_string(buffer_pointer, "localvar_channel")

    if not channel_id:
        return None

    try:
        return server.get_channel(channel_id)
    except ChannelNotFoundError:
        return None


def colorize(sentence, color):
    return f"{weechat.color(color)}{sentence}{weechat.color('reset')}"


def get_buffer_to_merge_with():
    if shared.config.look.server_buffer.value == "merge_with_core":
        return shared.core_buffer
    elif shared.config.look.server_buffer.value == "merge_without_core":
        common_buffer = None
        for server in shared.servers.values():
            if not server.is_connected():
                continue
            # use the server buffer with the lowest number
            # this is more stable than choosing by minimum id for example
            # because the number increase with new servers and teams being added
            if not common_buffer or server.buffer.number < common_buffer.number:
                common_buffer = server.buffer

        return common_buffer


def open_file(path):
    if shared.platform == "darwin":
        WeeChatHookProcess(f'open "{path}"')
    else:
        WeeChatHookProcess(f'xdg-open "{path}"')


def open_url(url):
    if shared.platform == "darwin":
        WeeChatHookProcess(f'open "{url}"')
    else:
        WeeChatHookProcess(f'xdg-open "{url}"')


WeeChatCallback.set_store(globals())

setup()

if weechat.info_get("auto_connect", "") == "1":
    for server in shared.servers.values():
        if server.config.autoconnect.value:
            server.connect()
