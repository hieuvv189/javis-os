"""A tool-scoped bot turn never starts the Claude engine, guarded from outside the engine file.

`bot_tool_scope` limits a bot to an exact list of hub tools. Claude Code also carries NATIVE tools
(Bash, file read and write, web fetch) that never pass through the hub, so a scoped turn on that
engine would read and write far outside its list. Until that confinement can be proven, such a turn
refuses with a sentence naming the fix (run the bot on an API engine).

Lives in its own module on purpose: `server/claude_sdk_engine.py` is pinned byte for byte to the
source the native trial path was qualified with (`improvement_claude.PROFILE_SOURCES`, the evidence
file under docs/superpowers/evidence), so, like claude_secret_hook.py and claude_exit_reason.py,
this wraps `ClaudeSDK.query` from outside. `claude_cli` installs it where it builds every Claude
engine, so chat, Telegram, loops, reminders, Kanban work and bots all get it. `claude_warm` runs its
own loop instead of calling `query`, so it asks `blocked()` itself.
"""
from __future__ import annotations

import functools

_MARK = "_javis_scope_guard"


def blocked() -> bool:
    """True when the running turn is tool-scoped, so no CLI engine may start for it.

    Deliberately without a try/except: a broken guard must not allow the turn. An import error
    here reaches the engine's own error path, which is loud and fails closed, instead of handing
    a scoped bot a shell."""
    import bot_tool_scope
    return bot_tool_scope.native_engine_blocked()


def refusal() -> dict:
    """The one error event a scoped turn gets in place of a Claude run, worded in one place for
    every CLI engine (bot_tool_scope.native_refusal)."""
    import bot_tool_scope
    return bot_tool_scope.native_refusal()


def _already_wrapped(fn, mark) -> bool:
    """Is `mark` anywhere in the wrapper chain? `ClaudeSDK.query` carries several wrappers
    (claude_exit_reason too) and each wraps the one before it, so the outermost function does not
    carry the marks underneath it. Reading only the outermost would make every install() here wrap
    again on the next engine build, and the chain would grow one pair of layers per turn."""
    seen = 0
    while fn is not None and seen < 50:
        if getattr(fn, mark, False):
            return True
        fn = getattr(fn, "__wrapped__", None)
        seen += 1
    return False


def install() -> bool:
    """Wrap `ClaudeSDK.query` once. Idempotent across the whole wrapper chain."""
    import claude_sdk_engine as eng
    cls = eng.ClaudeSDK
    if _already_wrapped(cls.query, _MARK):
        return True
    original = cls.query

    # functools.wraps copies the wrapped function's __dict__, so the marks of wrappers already
    # installed ride along on the new outermost function. Their own install() reads only the
    # outermost, and would otherwise re-wrap each time this one goes on top of them.
    @functools.wraps(original)
    async def query(self, prompt):
        if blocked():
            yield refusal()
            return
        stream = original(self, prompt)
        try:
            async for ev in stream:
                yield ev
        finally:
            await stream.aclose()

    setattr(query, _MARK, True)
    query.__wrapped__ = original
    cls.query = query
    return True
