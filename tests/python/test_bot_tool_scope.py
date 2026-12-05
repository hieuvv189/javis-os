"""Per-bot tool allowlists: the host decides the scope, the model can only narrow it.

Every identity here is invented; no external call is made.
"""
from _paths import ROOT, SERVER  # noqa: F401
import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ['JAVIS_STATE_DIR'] = tempfile.mkdtemp(prefix='scope-test-')
os.environ['BRAINS_DIR'] = tempfile.mkdtemp(prefix='scope-brains-')
import bot_tool_scope as scope  # noqa: E402
import turn_context as turns  # noqa: E402
import mcp_client  # noqa: E402
import mcp_hub  # noqa: E402

BOT = 'bot_example'
ACCOUNT = 'acct_example'
TOOL = 'example_lookup'


def turn(**changes):
    """A bot reply turn, built the way main.py builds one: `turn_context.make` knows nothing about
    bots, the host adds the scope fields afterwards from the stored bot record (`scope.from_bot`)."""
    values = {'account_id': ACCOUNT, 'bot_id': BOT, 'tool_allowlist': (TOOL,)}
    values.update(changes)
    if values.get('tool_allowlist') is not None:
        values['tool_allowlist'] = scope.validate(values['tool_allowlist'])
    built = turns.make('zalo_personal', 'user-a', 'private', 'user-a')
    built.update(values)
    return built


def legacy_turn():
    """A bot turn from before tool scopes: a bot id and no allowlist field at all."""
    return turn(tool_allowlist=None, bot_id='legacy')


class ScopeTests(unittest.TestCase):
    def tearDown(self):
        self.assertIsNone(turns.current())

    def test_validation_empty_absent_invalid(self):
        self.assertEqual(scope.validate([]), ())
        self.assertEqual(scope.validate(['b', 'a', 'a']), ('a', 'b'))
        self.assertEqual(scope.validate(('b', 'a')), ('a', 'b'))
        for value in (None, '*', ['*'], ['javis_run_tool'], ['javis_query'], [1], ['x'] * 257):
            with self.subTest(value=str(value)[:30]), self.assertRaises(ValueError):
                scope.validate(value)

    def test_tools_that_escape_the_turn_are_refused(self):
        for name in sorted(scope.ESCAPES):
            with self.subTest(name=name), self.assertRaises(ValueError):
                scope.validate([TOOL, name])
        message = scope.invalid_message([TOOL, 'javis_schedule', 'javis_terminal'])
        self.assertIn('javis_schedule', message)
        self.assertIn('javis_terminal', message)
        self.assertNotIn(TOOL, message)
        self.assertTrue(scope.invalid_message(['*']))

    def test_store_names_the_refused_tool(self):
        """Including from the string shape the HTTP routes really hand the store: reading only lists
        here would send the owner the generic wording on every refusal that comes from the form."""
        import chatbot_store as store
        for value in (['javis_task'], 'javis_task', 'javis_task, example_lookup', '["javis_task"]'):
            with self.subTest(value=value):
                bot, error = store.create_bot({'name': 'Scoped', 'agent_slug': 'test',
                                               'brain': 'test', 'tool_allowlist': value})
                self.assertIsNone(bot)
                self.assertIn('javis_task', error)
                self.assertFalse(store.update_bot('nobody', {'tool_allowlist': value})[0])

    def test_scoped_bot_without_account_warns_owner_once(self):
        import inbox
        bot = {'id': BOT, 'name': 'Example', 'tool_allowlist': [TOOL]}
        with patch.object(inbox, 'add') as add, \
             patch('chatbot_store.account_ids_of', return_value=[ACCOUNT]):
            self.assertEqual(scope.from_bot(bot, '', 'telegram')['tool_allowlist'], ())
            self.assertEqual(add.call_count, 1)
            self.assertEqual(add.call_args.kwargs['kind'], 'system')
            self.assertEqual(add.call_args.kwargs['dedup'], f'bot_tool_scope:{BOT}:no_account')
            with patch('channel_accounts.get_account', return_value=None):
                scope.from_bot({'id': 'legacy'}, '', 'telegram')
            self.assertEqual(add.call_count, 1)
            scope.from_bot(dict(bot, tool_allowlist=['javis_job']), '', 'telegram')
            self.assertEqual({c.kwargs['dedup'] for c in add.call_args_list},
                             {f'bot_tool_scope:{BOT}:no_account', f'bot_tool_scope:{BOT}:invalid'})

    def test_store_persists_scope_and_rejects_invalid_atomically(self):
        import chatbot_store as store
        base = {'name': 'Scoped', 'agent_slug': 'test', 'brain': 'test'}
        legacy, error = store.create_bot(base)
        self.assertFalse(error)
        self.assertNotIn('tool_allowlist', store.get_bot(legacy))
        scoped, error = store.create_bot(dict(base, tool_allowlist=[]))
        self.assertFalse(error)
        self.assertEqual(store.get_bot(scoped)['tool_allowlist'], [])
        ok, error = store.update_bot(scoped, {'tool_allowlist': [TOOL]})
        self.assertTrue(ok, error)
        self.assertEqual(store.get_bot(scoped)['tool_allowlist'], [TOOL])
        # A bare name in a string is a legitimate one-name scope since the form posts strings
        # (`from_setting`), so what has to stay refused is a pattern, a null and an escape tool.
        for invalid in (None, ['*'], '*', 'javis_run_tool'):
            self.assertIsNone(store.create_bot(dict(base, tool_allowlist=invalid))[0])
            self.assertFalse(store.update_bot(scoped, {'name': 'changed', 'tool_allowlist': invalid})[0])
            self.assertEqual(store.get_bot(scoped)['name'], 'Scoped')
        self.assertNotIn('tool_allowlist', store.get_bot(legacy))

    def test_form_strings_set_and_clear_the_scope(self):
        """The bot form and `POST /chatbots*` send strings, never lists: `dict(await request.form())`
        gives str for every field. A list-only setter means the only working way to scope a bot is
        hand-editing the store, and the 400 it answers throws away the whole patch - the name and the
        level the owner was saving with it."""
        import chatbot_store as store
        self.assertEqual(scope.from_setting(f'[" {TOOL} "]'.replace(' ', '')), (TOOL,))
        self.assertEqual(scope.from_setting(f'{TOOL}, other_lookup'), (TOOL, 'other_lookup'))
        self.assertEqual(scope.from_setting('[]'), ())
        for blank in ('', '   '):
            self.assertIsNone(scope.from_setting(blank), blank)
        # An explicit null is NOT a blank form field; it stays invalid, as it is for `validate`.
        for bad in (None, 'javis_terminal', '["*"]', '[', '{\"a\": 1}'):
            with self.assertRaises(ValueError, msg=bad):
                scope.from_setting(bad)
        bot, error = store.create_bot({'name': 'Form', 'agent_slug': 'test', 'brain': 'test',
                                       'tool_allowlist': f'{TOOL}'})
        self.assertFalse(error)
        self.assertEqual(store.get_bot(bot)['tool_allowlist'], [TOOL])
        self.assertTrue(store.update_bot(bot, {'tool_allowlist': f'["{TOOL}", "other_lookup"]'})[0])
        self.assertEqual(store.get_bot(bot)['tool_allowlist'], [TOOL, 'other_lookup'])
        # A blank value CLEARS the scope: the inbox notice tells the owner to remove a scope the bot
        # does not need, so there has to be a way to. Cleared means the field is GONE - an empty list
        # is a real scope of zero tools.
        self.assertTrue(store.update_bot(bot, {'name': 'Cleared', 'tool_allowlist': ''})[0])
        self.assertNotIn('tool_allowlist', store.get_bot(bot))
        self.assertEqual(store.get_bot(bot)['name'], 'Cleared')
        unscoped, error = store.create_bot({'name': 'Blank', 'agent_slug': 'test', 'brain': 'test',
                                            'tool_allowlist': ''})
        self.assertFalse(error)
        self.assertNotIn('tool_allowlist', store.get_bot(unscoped))

    def test_the_create_route_takes_the_scope(self):
        """`POST /chatbots` lists its fields one by one, so a field missing there can never be set
        at creation."""
        import inspect
        import main
        self.assertIn('tool_allowlist', inspect.signature(main.chatbots_create).parameters)
        self.assertIn('tool_allowlist', __import__('chatbot_store')._PATCHABLE)

    def test_scope_needs_the_real_account_of_the_bot(self):
        bot = {'id': BOT, 'accounts': [ACCOUNT], 'tool_allowlist': [TOOL]}
        with patch('chatbot_store.account_ids_of', return_value=[ACCOUNT]), \
             patch('channel_accounts.get_account', return_value={'channel': 'zalo_personal'}):
            resolved = scope.from_bot(bot, ACCOUNT, 'zalo_personal')
            self.assertEqual(resolved, {'account_id': ACCOUNT, 'bot_id': BOT, 'tool_allowlist': (TOOL,)})
            self.assertEqual(scope.from_bot(bot, 'acct_other', 'zalo_personal')['tool_allowlist'], ())
            self.assertEqual(scope.from_bot(bot, ACCOUNT, 'telegram')['tool_allowlist'], ())

    def test_unscoped_bot_unchanged_and_broken_config_closed(self):
        with patch('channel_accounts.get_account', return_value=None):
            self.assertIsNone(scope.from_bot({'id': 'legacy'}, '', '')['tool_allowlist'])
            self.assertEqual(scope.from_bot({'id': 'broken', 'tool_allowlist': None}, '', '')['tool_allowlist'], ())

    def test_metadata_cannot_set_identity_or_scope(self):
        t = turns.from_meta('zalo_personal', {'user_id': 'user-a', 'account_id': 'forged',
            'bot_id': 'forged', 'tool_allowlist': ['*'], 'la_chu': True}, False)
        self.assertFalse(t['la_chu'])
        # `make` copies no scope field out of the metadata at all: only the host adds them, from the
        # stored bot record, after the message has been tied to one of that bot's own accounts.
        self.assertFalse({'account_id', 'bot_id', 'tool_allowlist'} & set(t))
        token = turns.bind(t)
        try:
            self.assertIsNone(scope.current())
            self.assertTrue(scope.permitted('anything'))
            self.assertFalse(scope.native_engine_blocked())
        finally:
            turns.reset(token)

    def test_copy_cannot_widen_and_requested_can_only_narrow(self):
        token = turns.bind(turn())
        try:
            key = turns.issue_key()
            # A reader of the turn gets a shallow copy, so a mutable list in there could be widened
            # for the next reader. The scope is a tuple: there is nothing to append to.
            live = turns.current()
            self.assertIsInstance(live['tool_allowlist'], tuple)
            with self.assertRaises(AttributeError):
                live['tool_allowlist'].append('shell')
            live['tool_allowlist'] = (TOOL, 'shell')  # only this reader's own copy
            self.assertEqual(turns.resolve_key(key)['tool_allowlist'], (TOOL,))
            self.assertEqual(scope.current(), (TOOL,))
            self.assertEqual(scope.effective(['shell', TOOL]), (TOOL,))
            self.assertEqual(scope.effective(['exa*']), (TOOL,))
            self.assertEqual(scope.effective(['shell']), ())
            self.assertEqual(scope.effective(), (TOOL,))
            self.assertTrue(scope.native_engine_blocked())
        finally:
            turns.reset(token)
        self.assertIsNone(turns.resolve_key(key))
        self.assertFalse(scope.native_engine_blocked())
        self.assertTrue(scope.permitted('anything'))

    def test_scope_never_edits_the_qualified_native_sources(self):
        """server/claude_sdk_engine.py and server/turn_context.py are pinned byte for byte to the
        source the native trial path was qualified with, so this change wraps them from outside
        (claude_scope_guard) and carries the scope in a plain turn field instead of editing them."""
        import hashlib
        import json
        evidence = json.loads((ROOT / 'docs' / 'superpowers' / 'evidence'
                               / '2026-10-25-m5-native-qualification-cli310.json').read_text('utf-8'))
        hashes = evidence['source_hashes']
        for name in ('claude_sdk_engine.py', 'turn_context.py'):
            with self.subTest(name=name):
                digest = hashlib.sha256((SERVER / name).read_bytes()).hexdigest()
                self.assertEqual(digest, hashes[name])


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_is_scoped(self):
        import mcp_store

        async def discovered(*args, **kwargs):
            return [], {}

        def builtins(*args, **kwargs):
            return ([{'fn': TOOL, 'description': 'safe'}, {'fn': 'shell', 'description': 'shell'}],
                    {TOOL: {'call': lambda args: None}, 'shell': {'call': lambda args: None}})
        mcp_hub.invalidate_cache()
        with patch.object(mcp_store, 'resolved', return_value=[]), \
             patch.object(mcp_client, 'discover_resolved', discovered), \
             patch.object(mcp_hub, '_builtin_tools', builtins), \
             patch.object(mcp_hub.scout, 'available', return_value=False):
            broad, broad_routes = await mcp_hub.discover_all('suggest', include_plugins=False, force_lazy=True)
            self.assertIn('javis_run_tool', [x['fn'] for x in broad])
            token = turns.bind(legacy_turn())
            try:
                legacy, legacy_routes = await mcp_hub.discover_all('suggest', include_plugins=False, force_lazy=True)
                self.assertEqual([x['fn'] for x in legacy], [x['fn'] for x in broad])
            finally:
                turns.reset(token)
            token = turns.bind(turn())
            try:
                for requested in (None, [TOOL, 'shell']):
                    tools, routes = await mcp_hub.discover_all('suggest', include_plugins=False,
                                                               force_lazy=True, tool_allowlist=requested)
                    self.assertEqual([x['fn'] for x in tools], [TOOL])
                    self.assertEqual(set(routes), {TOOL})
            finally:
                turns.reset(token)
            token = turns.bind(turn(tool_allowlist=[]))
            try:
                tools, routes = await mcp_hub.discover_all('suggest', include_plugins=False, force_lazy=True)
                self.assertEqual((tools, routes), ([], {}))
            finally:
                turns.reset(token)
        mcp_hub.invalidate_cache()

    async def test_native_engines_deny_before_startup(self):
        """A CLI engine carries native tools (shell, files, web) that never reach the hub, so a
        scoped turn must not start one. Claude goes through its real factory: the engine file is
        pinned, so the check is a wrapper (claude_scope_guard) that `claude_engine` installs among
        several others, and only the whole chain proves a scoped turn really refuses."""
        import claude_cli
        from grok_cli import GrokCLI
        from antigravity_cli import AntigravityCLI
        claude = claude_cli.claude_engine(system_prompt='x', cwd=os.environ['BRAINS_DIR'], tag='chat:scope')
        token = turns.bind(turn())
        try:
            engines = [claude] + [t.__new__(t) for t in (claude_cli.CodexCLI, GrokCLI, AntigravityCLI)]
            for engine in engines:
                with self.subTest(engine=type(engine).__name__):
                    events = [event async for event in engine.query('prompt')]
                    self.assertEqual([e['type'] for e in events], ['error'])
        finally:
            turns.reset(token)

    async def test_warm_claude_path_refuses_too(self):
        """The warm path runs its own loop instead of `ClaudeSDK.query`, so the wrapper above never
        sees it and it has to ask the guard itself."""
        import claude_warm
        token = turns.bind(turn())
        try:
            events = [event async for event in claude_warm.query(None, 'prompt', 'key')]
        finally:
            turns.reset(token)
        self.assertEqual([e['type'] for e in events], ['error'])

    async def test_guard_is_idempotent_and_keeps_the_engine_working_unscoped(self):
        import claude_scope_guard
        from claude_sdk_engine import ClaudeSDK
        self.assertTrue(claude_scope_guard.install())
        wrapped = ClaudeSDK.query
        self.assertTrue(claude_scope_guard.install())
        self.assertIs(ClaudeSDK.query, wrapped)
        self.assertFalse(claude_scope_guard.blocked())
        sentinel = [{'type': 'text', 'content': 'ran'}]

        async def original(self, prompt):
            for event in sentinel:
                yield event

        try:
            ClaudeSDK.query = original
            claude_scope_guard.install()
            instance = ClaudeSDK.__new__(ClaudeSDK)
            self.assertEqual([e async for e in instance.query('p')], sentinel)
            token = turns.bind(turn())
            try:
                self.assertEqual([e['type'] async for e in instance.query('p')], ['error'])
            finally:
                turns.reset(token)
        finally:
            ClaudeSDK.query = wrapped

    async def test_engine_builds_never_stack_wrappers(self):
        """`claude_engine` runs once per turn and several wrappers go on `ClaudeSDK.query`, each
        wrapping the one before it. A wrapper that reads its mark only on the OUTERMOST function
        stops recognising itself as soon as another wrapper lands on top, re-wraps on the next turn,
        and the chain grows a pair of layers per turn for the life of the process."""
        import claude_cli
        from claude_sdk_engine import ClaudeSDK

        def depth():
            fn, n = ClaudeSDK.query, 0
            while fn is not None and n < 100:
                fn, n = getattr(fn, '__wrapped__', None), n + 1
            return n

        kwargs = dict(system_prompt='x', cwd=os.environ['BRAINS_DIR'], tag='chat:scope')
        claude_cli.claude_engine(**kwargs)
        settled = depth()
        for _ in range(3):
            claude_cli.claude_engine(**kwargs)
        self.assertEqual(depth(), settled)
        import claude_scope_guard
        self.assertTrue(claude_scope_guard._already_wrapped(ClaudeSDK.query, claude_scope_guard._MARK))
        import claude_exit_reason
        self.assertTrue(claude_scope_guard._already_wrapped(ClaudeSDK.query, claude_exit_reason._MARK))

    async def test_plugin_handler_outside_scope_never_runs(self):
        import plugins_host

        async def forbidden(*args):
            self.fail('plugin handler executed outside scope')
        call = plugins_host._make_call({'handler': forbidden, 'name': 'other_plugin'}, None, 'full')
        token = turns.bind(turn())
        try:
            self.assertEqual(await call({}), 'ERROR: bot_tool_scope_denied')
        finally:
            turns.reset(token)

    async def test_cached_route_denied_at_call_time(self):
        async def forbidden(args):
            self.fail('outside tool executed')
        token = turns.bind(turn())
        try:
            for name in ('shell', 'javis_query', 'javis_run_tool', 'zalo_send_image'):
                result = await mcp_client.call_route({name: {'call': forbidden}}, name, {})
                self.assertIn('scope_denied', result)
        finally:
            turns.reset(token)

    async def test_raw_jsonrpc_cannot_bypass_discovery(self):
        token = turns.bind(turn())
        try:
            result = await mcp_hub._handle_one({'id': 1, 'method': 'tools/call',
                'params': {'name': 'shell', 'arguments': {}}}, 'full', tool_allowlist=['shell'])
            self.assertTrue(result['result']['isError'])
        finally:
            turns.reset(token)

    async def test_concurrent_turns_do_not_share_scope(self):
        async def run(name):
            token = turns.bind(turn(tool_allowlist=[name]))
            try:
                await asyncio.sleep(0.01)
                return scope.current()
            finally:
                turns.reset(token)
        self.assertEqual(await asyncio.gather(run('a'), run('b')), [('a',), ('b',)])


if __name__ == '__main__':
    unittest.main(verbosity=2)
