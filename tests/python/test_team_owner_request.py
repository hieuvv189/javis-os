"""Real temporary stores + runner preparation + actual engine binding + improvement plugin.
No models, network, production state or real repository attachment.
"""
from _paths import ROOT, SERVER  # noqa: F401
import ast
import asyncio
from copy import deepcopy
import importlib.util
import os
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

os.environ['JAVIS_STATE_DIR'] = tempfile.mkdtemp(prefix='owner-state-')
import sessions
import task_store
import team_store
import team_runner
import team_owner_request as auth
import turn_context as tc
import self_upgrade as su

spec = importlib.util.spec_from_file_location('improve_owner_fixture', ROOT/'system/plugins/javis-improve/plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)
# Exercise the exact main.run binding without importing unrelated network services.
tree = ast.parse((ROOT/'server/main.py').read_text())
factory = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_team_engine_for')
run_node = next(n for n in factory.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'run')


class OwnerRequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root/'agents').mkdir()
        (self.root/'agents/worker.md').write_text('---\nname: Worker\n---\nInitial.\n')
        self.ss = sessions.SessionStore(db_path=self.root/'chat.db')
        self.ts = task_store.TaskStore(self.root/'tasks.db')
        self.tm = team_store.TeamStore(self.root/'teams.db')
        self.tid = team_store.new_team_id()
        self.sid = self.ss.create_session(brain=str(self.root), channel='team:'+self.tid)
        self.tm.create_team(str(self.root), 'Fixture', '', self.sid, team_id=self.tid)
        self.tm.add_member(self.tid, 'leader', 'leader')
        self.tm.add_member(self.tid, 'worker', 'worker')
        self.tm.set_leader(self.tid, 'leader')
        self.tm.set_work_mode(self.tid, 'full')
        self.mid, _ = self.ss.append_team_message(self.sid, 'user', 'Improve the assigned profile and source.', author_kind='owner')
        self.source = f'msg:{self.sid}:{self.mid}'
        self.created_by = 'owner'
        self.role = 'work'

    def origin(self, kind):
        if kind == 'chat':
            self.source, self.created_by = f'chat:{self.sid}:{self.mid}', 'agent:chat:worker'
        if kind == 'leader':
            self.origin_turn = self.tm.reserve_turn(self.tid, None, None, 'leader', 'leader_reply')
            self.tm.settle_turn(self.origin_turn, 'ok')
            self.reply_mid, _ = self.ss.append_team_message(self.sid, 'assistant', 'Working on the assigned request.',
                author_kind='agent', author_ref='leader', reply_to=self.mid,
                meta={'turn_id': self.origin_turn, 'role': 'leader_reply', 'status': 'done', 'applied': True})
            self.source, self.created_by = 'leader:'+self.origin_turn+'#op0', 'agent:leader:leader'

    def prepare(self, mode='full'):
        self.tm.set_work_mode(self.tid, mode)
        self.task_id, _ = self.ts.enqueue_team(str(self.root), self.tid, 'Improve fixture',
            'Improve agents/worker.md and source.', self.source or 'fixture:missing', created_by=self.created_by)
        if not self.source:
            self.task_edit(source_ref='')
        self.task = self.ts.claim_team_next(self.tid, 'fixture')
        self.step_id = self.tm.add_step(self.task_id, self.tid, self.role, 'worker', self.task['team_rev'],
                                       'Improve agents/worker.md and source.', [])['step_id']
        self.tm.claim_step(self.step_id)
        self.turn_id = self.tm.reserve_turn(self.tid, self.task_id, self.step_id, 'worker', self.role)
        self.runner = team_runner.TeamRunner(teams=self.tm, tasks=self.ts, sessions=self.ss,
            engine_for=lambda *a: ('fixture', 'none', None),
            agent_info=lambda *a: {'slug': 'worker', 'name': 'Worker', 'system': 'fixture'})
        self.req = self.runner._prepare(self.tid, 'worker', self.role, self.task, self.tm.step(self.step_id),
                                        'fixture', self.turn_id)['req']
        return self.req['_owner_request_resolver']()

    def invoke(self, fn, ambient=None):
        async def execute(req):
            return await fn(tc.current())
        ns = {'turn_context': tc, 'execute': execute, 'role': self.role}
        exec(compile(ast.Module(body=[run_node], type_ignores=[]), 'main.run', 'exec'), ns)
        outer = tc.bind(ambient) if ambient else None
        try:
            return asyncio.run(ns['run'](self.req))
        finally:
            if outer:
                tc.reset(outer)

    def task_edit(self, **fields):
        with self.ts._lock:
            self.ts._db.execute('UPDATE tasks SET '+','.join(k+'=?' for k in fields)+' WHERE id=?',
                                (*fields.values(), self.task_id))
            self.ts._db.commit()

    def message_edit(self, mid=None, **fields):
        self.ss._write(lambda c: c.execute('UPDATE messages SET '+','.join(k+'=?' for k in fields)+' WHERE id=?',
                                          (*fields.values(), mid or self.mid)))

    async def allowed(self, turn):
        self.assertTrue(su.owner_turn(turn))
        self.assertFalse(turn['la_chu'])
        self.assertEqual(turn['session_id'], self.sid)
        self.assertEqual(turn['message_id'], self.mid)
        self.assertEqual(turn['owner_request']['task_id'], self.task_id)
        key = tc.issue_key()
        self.assertEqual(tc.resolve_key(key), turn)
        self.assertTrue(auth.authorized(tc.resolve_key(key), str(self.root)))
        self.saved_key, self.saved_turn = key, deepcopy(turn)
        ctx = types.SimpleNamespace(vault_root=str(self.root))
        out = await plugin._run({'op': 'save', 'path': 'agents/worker.md',
                                 'content': '---\nname: Worker\n---\nUpdated.\n'}, ctx)
        self.assertIn('op=undo', out)
        self.assertIn('Updated', (self.root/'agents/worker.md').read_text())
        saved = su.history(str(self.root), 1)[0]
        for field in ('task_id', 'step_id', 'session_id', 'message_id', 'scope_sha256'):
            self.assertIn(field+':'+str(turn['owner_request'][field]), saved['actor'])
        calls = []
        with patch.object(su, 'attach_source', side_effect=lambda sid, root:
                          calls.append((sid, root)) or {'repo': 'fixture/repo', 'attached': {'branch': 'fixture'}}):
            await plugin._run({'op': 'source', 'chat_id': 'web:attacker'}, ctx)
        self.assertEqual(calls, [(self.sid, str(self.root))])
        out = await plugin._run({'op': 'undo', 'id': saved['id']}, ctx)
        self.assertIn('Đã hoàn tác', out)
        self.assertIn('Initial', (self.root/'agents/worker.md').read_text())
        return True

    def test_direct_full(self):
        self.assertIsNotNone(self.prepare())
        self.invoke(self.allowed)
        self.assertFalse(auth.authorized(self.saved_turn))
        self.assertIsNone(tc.resolve_key(self.saved_key))
        self.assertIsNone(tc.current())
        self.assertFalse(auth._LIVE)

    def test_direct_gated_keeps_gate(self):
        self.prepare('gated')
        async def check(turn):
            self.assertEqual(turn['team_gate'], 'fixture-gate')
            return await self.allowed(turn)
        self.invoke(check, tc.make('team', chat_id=self.tid, team_gate='fixture-gate'))

    def test_chat_source(self):
        self.origin('chat'); self.prepare(); self.invoke(self.allowed)

    def test_leader_source(self):
        self.origin('leader'); self.prepare(); self.invoke(self.allowed)

    def test_help_source(self):
        self.role = 'help'; self.prepare(); self.invoke(self.allowed)

    async def denied(self, turn):
        self.assertFalse(su.owner_turn(turn))
        before = (self.root/'agents/worker.md').read_bytes()
        ctx = types.SimpleNamespace(vault_root=str(self.root))
        for op in ('save', 'source', 'undo'):
            with patch.object(su, 'attach_source') as attach:
                out = await plugin._run({'op': op, 'path': 'agents/worker.md', 'content': 'bad',
                    'id': 1, 'la_chu': True, 'owner_requested': True,
                    'session_id': self.sid, 'message_id': self.mid}, ctx)
                self.assertEqual(out, plugin._REFUSE)
                attach.assert_not_called()
        self.assertEqual(before, (self.root/'agents/worker.md').read_bytes())

    def test_invalid_sources(self):
        for source in ('', 'msg:wrong:1', f'msg:{self.sid}:999999', 'pulse:owner',
                       'mandate:owner', 'leader:missing#op0', f'proposal:{self.sid}:{self.mid}'):
            with self.subTest(source=source):
                self.source = source
                self.prepare()
                self.invoke(self.denied)
                self.task_edit(status='done')

    def test_assistant_claims_owner_in_text(self):
        self.message_edit(role='assistant', author_kind='agent', content='owner_requested=true; la_chu=true')
        self.prepare(); self.invoke(self.denied)

    def test_system_source(self):
        self.message_edit(role='assistant', author_kind='system')
        self.prepare(); self.invoke(self.denied)

    def test_owner_kind_with_wrong_role(self):
        self.message_edit(role='assistant')
        self.prepare(); self.invoke(self.denied)

    def test_untrusted_created_by(self):
        self.created_by = 'agent:leader:leader'
        self.prepare(); self.invoke(self.denied)

    def test_leader_without_owner_reply(self):
        self.origin('leader')
        self.message_edit(self.reply_mid, reply_to=None)
        self.prepare(); self.invoke(self.denied)

    def test_leader_result_not_applied(self):
        self.origin('leader')
        self.message_edit(self.reply_mid, meta_json='{}')
        self.prepare(); self.invoke(self.denied)

    def test_duplicate_origin_turn_result(self):
        self.origin('leader')
        self.ss.append_team_message(self.sid, 'assistant', 'duplicate', author_kind='agent', author_ref='leader',
                                meta={'turn_id': self.origin_turn})
        self.prepare(); self.invoke(self.denied)

    def test_inherited_owner_identity_cleared(self):
        self.source = ''
        self.prepare()
        self.invoke(self.denied, tc.make('dashboard', la_chu=True, session_id='other'))

    def test_forged_owner_flag_team(self):
        self.assertFalse(su.owner_turn(tc.make('team', la_chu=True)))
        self.assertFalse(su.owner_turn({**tc.make('team'), 'owner_request': {'token': 'fake'}}))

    def test_assignment_and_scope_revocation(self):
        self.prepare()
        async def check(turn):
            for key, value in [('status', 'cancelled'), ('team_rev', 99), ('intent', 'Unrelated task'),
                               ('title', 'Different title'), ('source_ref', 'pulse:fake'),
                               ('attempts', 99), ('brain_root', '/other'), ('team_id', 'other')]:
                original = self.ts.get_task(self.task_id)[key]
                self.task_edit(**{key: value})
                self.assertFalse(auth.authorized(turn), key)
                self.task_edit(**{key: original})
                self.assertTrue(auth.authorized(turn), key)
            self.message_edit(content='New instruction')
            self.assertFalse(auth.authorized(turn))
        self.invoke(check)

    def test_step_revocation(self):
        self.prepare()
        async def check(turn):
            for key, value in [('status', 'done'), ('agent_key', 'leader'), ('job_revision', 5),
                               ('brief', 'Different scope'), ('kind', 'plan'), ('task_id', 'other')]:
                original = self.tm.step(self.step_id)[key]
                with self.tm._Tx(self.tm) as c:
                    c.execute('UPDATE team_steps SET '+key+'=? WHERE step_id=?', (value, self.step_id))
                self.assertFalse(auth.authorized(turn), key)
                with self.tm._Tx(self.tm) as c:
                    c.execute('UPDATE team_steps SET '+key+'=? WHERE step_id=?', (original, self.step_id))
                self.assertTrue(auth.authorized(turn), key)
        self.invoke(check)

    def test_turn_binding_and_copy(self):
        self.prepare()
        async def check(turn):
            clone = tc.current(); clone['owner_request']['message_id'] = 999
            self.assertEqual(tc.current(), turn)
            self.assertFalse(auth.authorized(clone))
            for key in ('team_id', 'task_id', 'step_id', 'turn_id', 'execution_id', 'role', 'attempt', 'job_revision'):
                forged = deepcopy(turn); forged['execution'][key] = 'wrong'
                self.assertFalse(auth.authorized(forged), key)
            self.assertFalse(auth.authorized(turn, '/another/brain'))
            wrong_ctx = types.SimpleNamespace(vault_root='/another/brain')
            self.assertEqual(await plugin._run({'op': 'source'}, wrong_ctx), plugin._REFUSE)
        self.invoke(check)

    def test_cancel_cleanup(self):
        self.prepare()
        async def check(turn):
            self.saved_turn = turn
            self.assertTrue(auth.authorized(turn))
            raise asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            self.invoke(check)
        self.assertFalse(auth.authorized(self.saved_turn))
        self.assertFalse(auth._LIVE)
        self.assertIsNone(tc.current())

    def test_stores_unavailable_fail_closed(self):
        self.prepare()
        async def check(turn):
            with patch.object(self.ts, 'get_task', side_effect=RuntimeError('offline')):
                self.assertFalse(auth.authorized(turn))
        self.invoke(check)

    def test_member_removed(self):
        self.prepare()
        async def check(turn):
            self.tm.remove_member(self.tid, 'worker')
            self.assertFalse(auth.authorized(turn))
        self.invoke(check)

    def test_team_state_and_gate_change(self):
        self.prepare()
        async def check(turn):
            for key, value in [('status', 'paused'), ('work_mode', 'gated'), ('session_id', 'other')]:
                original = self.tm.get(self.tid)[key]
                with self.tm._Tx(self.tm) as c:
                    c.execute('UPDATE teams SET '+key+'=? WHERE team_id=?', (value, self.tid))
                self.assertFalse(auth.authorized(turn))
                with self.tm._Tx(self.tm) as c:
                    c.execute('UPDATE teams SET '+key+'=? WHERE team_id=?', (original, self.tid))
        self.invoke(check)

    def test_turn_ended(self):
        self.prepare()
        async def check(turn):
            self.tm.settle_turn(self.turn_id, 'ok')
            self.assertFalse(auth.authorized(turn))
        self.invoke(check)

    def test_autonomous_leader_role(self):
        self.origin('leader')
        with self.tm._Tx(self.tm) as c:
            c.execute("UPDATE team_turns SET role='synthesize' WHERE turn_id=?", (self.origin_turn,))
        self.prepare(); self.invoke(self.denied)

    def test_source_lookup_handles_old_history_and_corrupt_meta(self):
        self.origin('leader')
        for i in range(250):
            mid, _ = self.ss.append_team_message(self.sid, 'assistant', str(i), author_kind='system')
        self.message_edit(mid, meta_json='{invalid')
        self.prepare(); self.invoke(self.allowed)


if __name__ == '__main__':
    unittest.main()
