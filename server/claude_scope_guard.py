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

_MARK = "_javis_scope_guard"


def blocked() -> bool:
    """True when the running turn is tool-scoped, so no CLI engine may start for it."""
    try:
        import bot_tool_scope
        return bot_tool_scope.native_engine_blocked()
    except Exception:  # noqa: BLE001 - a broken guard must not silently allow the turn
        return False


def refusal() -> dict:
    """The one error event a scoped turn gets in place of a Claude run, worded in one place for
    every CLI engine (bot_tool_scope.native_refusal)."""
    import bot_tool_scope
    return bot_tool_scope.native_refusal()


def install() -> bool:
    """Wrap `ClaudeSDK.query` once. Idempotent."""
    import claude_sdk_engine as eng
    cls = eng.ClaudeSDK
    if getattr(cls.query, _MARK, False):
        return True
    original = cls.query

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
