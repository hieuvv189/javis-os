"""Host-owned tool scope for chatbots.

A bot may carry `tool_allowlist`: the exact tool names its turns may see and call. The scope
comes from the stored bot record and the account the message really arrived on, never from
model arguments, message metadata or request headers. An absent field keeps today's behaviour;
any other value that fails validation closes the bot down to no tools at all.

The scope of a running turn is carried in the turn dict (`turn_context`) under `tool_allowlist`,
as a TUPLE. A reader of the turn gets a shallow copy, so a mutable list there could be widened by
a hook for the next reader; a tuple cannot, and it also keeps the hub's cache key hashable.
"""
import fnmatch
import re

# Brokers reach arbitrary tools or stored results by name, so they can never be allowlisted.
BROKERS = frozenset({'javis_run_tool', 'javis_search_tools', 'javis_query', 'javis_scout'})
# Tools that would let a scoped bot step outside its scope, so they are refused like the brokers.
# Work they create (reminders, Kanban jobs, team hand-offs, workflows, goals, job follow-ups, page
# watches) runs later, outside this turn, at the default level with every tool. The rest hand the
# bot a shell or a way to change Javis itself.
ESCAPES = frozenset({
    'javis_schedule', 'javis_task', 'javis_team', 'javis_workflow', 'javis_goal', 'javis_job',
    'javis_watch',
    'javis_terminal', 'javis_run_command', 'javis_process',
    'javis_improve', 'javis_plugin', 'javis_add_mcp',
})
REFUSED = BROKERS | ESCAPES
_NAME = re.compile(r'[A-Za-z0-9_-]{1,200}')
_PATTERN = re.compile(r'[A-Za-z0-9_.*-]{1,200}')


def _names(value):
    """The list in a value, whatever shape it arrived in: a real list, a JSON array or names
    separated by commas, semicolons or spaces. None when it is not a list at all. The bot form posts
    a string, so reading only lists would make every refusal from that route fall back to the
    generic wording. The items are returned untouched, so `validate` still sees a bad element."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith('['):
            import json
            try:
                value = json.loads(text)
            except ValueError:
                return None
        else:
            value = [x for x in re.split(r'[,;\s]+', text) if x]
    return list(value) if isinstance(value, (list, tuple)) else None


def refused(value):
    """The listed names a scoped bot may never hold, so the owner can be told which ones."""
    return sorted({x for x in (_names(value) or []) if isinstance(x, str) and x in REFUSED})


def validate(value):
    """Only an absent field means unscoped. Explicit null, patterns, brokers and escape tools
    are invalid. Returns a tuple: what a turn carries must not be editable in place."""
    if (not isinstance(value, (list, tuple)) or len(value) > 256
            or any(not isinstance(x, str) or not _NAME.fullmatch(x) or x in REFUSED for x in value)):
        raise ValueError('invalid_tool_allowlist')
    return tuple(sorted(set(value)))


def from_setting(value):
    """The bot form and `POST /chatbots*` carry strings, so the stored list has a text shape too:
    a JSON array, or names separated by commas, semicolons or spaces. A BLANK value clears the
    scope and returns None (unscoped); `"[]"` is a real scope of zero tools, not a blank one.
    An explicit null stays invalid, exactly as for `validate`: the form sends "", never None, so a
    None here is a caller mistake and closing the bot down to zero tools is the safe answer.
    Raises ValueError like `validate`."""
    if isinstance(value, str):
        if not value.strip():
            return None
        names = _names(value)
        if names is None:
            raise ValueError('invalid_tool_allowlist')
        value = names
    return validate(value)


def invalid_message(value):
    """Owner-facing reason a list was rejected, naming refused tools when there are any."""
    import localefmt
    names = refused(value)
    if names:
        joined = ', '.join(names)
        return localefmt.chu(
            f"Bot bị giới hạn công cụ không được dùng: {joined}. Các công cụ này tạo việc chạy về sau "
            "ngoài giới hạn của bot, hoặc cho bot chạy lệnh trên máy.",
            f"A scoped bot cannot hold: {joined}. These tools create work that runs later outside the "
            "bot's scope, or give the bot a shell.")
    return localefmt.chu("Danh sách công cụ không hợp lệ", "Invalid tool allowlist")


# One inbox notice per bot and reason per process. `inbox.add` dedups too, but only after loading
# the whole inbox under its lock, and these run on the event loop on every single turn in this state.
_WARNED = set()


def _warn_once(key) -> bool:
    if key in _WARNED:
        return False
    _WARNED.add(key)
    return True


def _warn_no_scope(bot, account_id, account, channel):
    """A scoped bot whose message cannot be tied to one of its own accounts gets zero tools.
    That is the safe outcome, but the owner must be able to see why, once per bot and reason."""
    import localefmt
    if not account_id:
        why = 'no_account'
        vi = ("tin nhắn đến không mang mã tài khoản (thường gặp ở bot Telegram dùng token), nên "
              "không xác định được tin đến từ tài khoản nào")
        en = ("the message carried no account id (usual for Telegram token bots), so its account "
              "could not be confirmed")
    elif not account:
        why = 'unknown_account'
        vi, en = "tài khoản nhận tin không còn tồn tại", "the receiving account no longer exists"
    elif account.get('channel') != channel:
        why = 'wrong_channel'
        vi, en = "tài khoản nhận tin thuộc kênh khác", "the receiving account belongs to another channel"
    else:
        why = 'not_linked'
        vi, en = "tài khoản nhận tin chưa gắn với bot này", "the receiving account is not linked to this bot"
    if not _warn_once(f"{bot.get('id')}:{why}"):
        return why
    name = str(bot.get('name') or bot.get('id'))
    try:
        import inbox
        inbox.add(localefmt.chu(
            f"Bot {name} đang bị giới hạn công cụ nhưng {vi}. Để an toàn, lượt trả lời này chạy với "
            "0 công cụ. Gắn đúng tài khoản cho bot, hoặc bỏ giới hạn công cụ nếu bot không cần.",
            f"Bot {name} is tool-scoped but {en}. To stay safe this reply ran with zero tools. Link "
            "the right account to the bot, or remove the tool scope if the bot does not need it."),
            kind='system', title=localefmt.chu(f"Bot {name} chạy không có công cụ",
                                               f"Bot {name} ran with no tools"),
            source='bot_tool_scope', dedup=f"bot_tool_scope:{bot.get('id')}:{why}")
    except Exception:
        pass
    return why


def _warn_invalid(bot):
    """A stored list that no longer validates (for example one saved before a tool was refused)
    closes the bot to zero tools; tell the owner which names to remove."""
    import localefmt
    if not _warn_once(f"{bot.get('id')}:invalid"):
        return
    name = str(bot.get('name') or bot.get('id'))
    try:
        import inbox
        inbox.add(localefmt.chu(
            f"Bot {name} chạy với 0 công cụ vì danh sách công cụ đã lưu không hợp lệ. "
            + invalid_message(bot.get('tool_allowlist')),
            f"Bot {name} ran with zero tools because its saved tool list is invalid. "
            + invalid_message(bot.get('tool_allowlist'))),
            kind='system', title=localefmt.chu(f"Bot {name} chạy không có công cụ",
                                               f"Bot {name} ran with no tools"),
            source='bot_tool_scope', dedup=f"bot_tool_scope:{bot.get('id')}:invalid")
    except Exception:
        pass


def from_bot(bot, account_id, channel):
    """Turn fields for one bot reply. The account must belong to the bot and to this channel,
    otherwise a scoped bot gets an empty scope instead of falling back to everything."""
    import channel_accounts
    import chatbot_store
    account = channel_accounts.get_account(account_id) if account_id else None
    valid = bool(account_id in chatbot_store.account_ids_of(bot)
                 and account and account.get('channel') == channel)
    allowlist, bad = None, False
    if 'tool_allowlist' in bot:
        try:
            allowlist = validate(bot['tool_allowlist'])
        except ValueError:
            allowlist, bad = (), True
        if not valid:
            allowlist = ()
        # ONE notice per turn even when both go wrong: the saved list is what the owner has to fix
        # first, and two inbox items for one turn read like two separate faults.
        if bad:
            _warn_invalid(bot)
        elif not valid:
            _warn_no_scope(bot, account_id, account, channel)
    return {'account_id': account_id if valid else '', 'bot_id': str(bot['id']),
            'tool_allowlist': allowlist}


def current():
    """The scope of the running turn: None when unscoped, else the exact allowed names."""
    import turn_context
    turn = turn_context.current() or {}
    if turn.get('tool_allowlist') is None:
        return None
    try:
        return validate(turn['tool_allowlist'])
    except ValueError:
        return ()


def effective(requested=None):
    """Intersect a caller's requested names or patterns with the host scope. A caller can only
    narrow the host scope, never widen it."""
    host = current()
    if requested is not None:
        requested = list(requested) if isinstance(requested, tuple) else requested
        if (not isinstance(requested, list) or len(requested) > 256
                or any(not isinstance(x, str) or not _PATTERN.fullmatch(x) for x in requested)):
            raise ValueError('invalid_tool_allowlist')
    if host is None:
        return requested
    if requested is None:
        return host
    return tuple(name for name in host if any(fnmatch.fnmatchcase(name, p) for p in requested))


def permitted(name):
    allowed = current()
    return allowed is None or name in allowed


def native_engine_blocked():
    """CLI engines carry native tools (shell, file, web) that never pass through the hub, so a
    scoped turn must not start one until sandbox confinement can be proven."""
    return current() is not None


def _warn_cli_engine():
    """A refused engine means the customer gets NOTHING, every turn, and only the bot log says why.
    The zero-tool cases raise an inbox notice; this one, which stops the bot completely, must too."""
    import turn_context
    turn = turn_context.current() or {}
    bot_id = str(turn.get('bot_id') or '')
    if not bot_id or not _warn_once(f"{bot_id}:cli_engine"):
        return
    import localefmt
    try:
        import inbox
        inbox.add(localefmt.chu(
            "Bot bị giới hạn công cụ nhưng engine đang dùng là engine CLI (Claude Code, Codex, Grok, "
            "Antigravity), nên lượt trả lời bị từ chối và khách KHÔNG nhận được gì. Chọn một engine API "
            "cho bot này ở trang Mô hình, hoặc bỏ giới hạn công cụ nếu bot không cần.",
            "This bot is tool-scoped but the engine in use is a CLI engine (Claude Code, Codex, Grok, "
            "Antigravity), so the reply was refused and the customer received nothing. Point this bot at "
            "an API engine on the Models page, or remove the tool scope if the bot does not need it."),
            kind='system', title=localefmt.chu("Bot giới hạn công cụ không trả lời được",
                                               "A tool-scoped bot cannot reply"),
            source='bot_tool_scope', dedup=f"bot_tool_scope:{bot_id}:cli_engine")
    except Exception:
        pass


def native_refusal():
    """The one error event a scoped turn gets in place of a CLI engine run. One wording for all
    four CLI engines, so none of them drifts: Codex, Grok, Antigravity and Claude (the last through
    claude_scope_guard, because its engine file is pinned). Also tells the owner once per bot,
    because the customer sees nothing at all on such a turn."""
    import localefmt
    _warn_cli_engine()
    return {"type": "error", "content": localefmt.chu(
        "Bot giới hạn công cụ cần engine API; engine CLI chưa có sandbox phù hợp.",
        "Scoped bots require an API engine until CLI sandbox confinement is available.")}
