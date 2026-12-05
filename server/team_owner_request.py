"""Host-only provenance for owner-requested team improvements.

This is an execution-scoped delegation, not owner identity. Only javis_improve
consumes it. Model arguments, role names and prompt quotations cannot mint it.
"""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import re
import secrets
import threading

_LOCK = threading.RLock()
_LIVE = {}


def resolve(teams, tasks, sessions, team_id, task_id, step_id, agent_key, role, turn_id):
    """Read authoritative stores, never the model's task/source copies. Fail closed."""
    try:
        team = teams.get(team_id) or {}
        task = tasks.get_task(task_id) or {}
        step = teams.step(step_id) or {}
        turn = teams.turn(turn_id) or {}
        if (role not in ('work', 'help') or team.get('status') != 'active'
                or not teams.is_active_member(team_id, agent_key)
                or task.get('team_id') != team_id or task.get('lane') != 'team'
                or task.get('brain_root') != team.get('brain_id')
                or task.get('status') != 'team_running'
                or step.get('task_id') != task_id or step.get('team_id') != team_id
                or step.get('agent_key') != agent_key or step.get('kind') != role
                or step.get('status') != 'running' or step.get('job_revision') != task.get('team_rev')
                or turn.get('team_id') != team_id or turn.get('task_id') != task_id
                or turn.get('step_id') != step_id or turn.get('agent_key') != agent_key
                or turn.get('role') != role or turn.get('status') not in ('reserved', 'running')):
            return None
        sid = team.get('session_id') or ''
        src = task.get('source_ref') or ''
        origin = None
        direct = re.fullmatch(r'(msg|chat):([^:]+):(\d+)', src)
        leader = re.fullmatch(r'leader:([A-Za-z0-9_]+)#op\d+', src)
        if direct and direct[2] == sid:
            mid = int(direct[3])
            if direct[1] == 'msg' and task.get('created_by') not in ('owner', 'user'):
                return None
            if direct[1] == 'chat' and not str(task.get('created_by') or '').startswith('agent:chat:'):
                return None
        elif leader:
            origin = teams.turn(leader[1]) or {}
            # Only a completed reply to a stored owner message. An autonomous leader
            # or a work result cannot bootstrap new owner authorization.
            if (origin.get('team_id') != team_id or origin.get('role') != 'leader_reply'
                    or origin.get('status') != 'ok' or origin.get('task_id') or origin.get('step_id')
                    or task.get('created_by') != 'agent:leader:' + str(origin.get('agent_key') or '')):
                return None
            reply = sessions.team_message_for_turn(sid, leader[1]) or {}
            meta = reply.get('meta') or {}
            if (reply.get('author_kind') != 'agent' or reply.get('role') != 'assistant'
                    or reply.get('author_ref') != origin.get('agent_key')
                    or meta.get('role') != 'leader_reply' or meta.get('applied') is not True
                    or meta.get('status') != 'done'):
                return None
            mid = int(reply.get('reply_to') or 0)
        else:
            return None
        message = sessions.team_message(sid, mid) or {}
        if (message.get('session_id') != sid or message.get('id') != mid
                or message.get('role') != 'user' or message.get('author_kind') != 'owner'
                or not str(message.get('content') or '').strip()):
            return None
        # Freeze the actual instructions too: editing a task/step or the origin
        # message invalidates an in-flight delegation even if revision was not bumped.
        scope = {'request': message['content'], 'task_title': task.get('title'),
                 'task_intent': task.get('intent'), 'step_brief': step.get('brief'),
                 'work_mode': team.get('work_mode'), 'source_ref': src}
        digest = hashlib.sha256(json.dumps(scope, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        return {'team_id': team_id, 'task_id': task_id, 'step_id': step_id, 'turn_id': turn_id,
                'agent_key': agent_key, 'role': role, 'job_revision': task['team_rev'],
                'attempt': task.get('attempts'), 'brain_root': team['brain_id'],
                'session_id': sid, 'message_id': mid, 'source_ref': src,
                'origin_turn_id': origin.get('turn_id') if origin else None,
                'scope_sha256': digest}
    except Exception:  # store missing/corrupt/unavailable is not permission
        return None


@contextmanager
def activate(resolver, turn):
    """Mint only for a live host request; revoke on success, error or cancellation."""
    out = dict(turn)
    out.pop('owner_request', None)
    token = None
    try:
        proof = resolver() if callable(resolver) else None
        execution = out.get('execution') or {}
        if proof and all(execution.get(k) == proof.get(k) for k in
                         ('team_id', 'task_id', 'step_id', 'turn_id', 'role', 'job_revision', 'attempt')):
            token = secrets.token_urlsafe(32)
            record = {**proof, 'execution_id': execution.get('execution_id')}
            if not record['execution_id']:
                token = None
            else:
                with _LOCK:
                    _LIVE[token] = (deepcopy(record), resolver)
                out['owner_request'] = {**record, 'token': token}
                out['session_id'], out['message_id'] = proof['session_id'], proof['message_id']
        yield out
    finally:
        if token:
            with _LOCK:
                _LIVE.pop(token, None)


def authorized(turn, brain_root=None):
    """Revalidate both provenance and assignment at each improvement call."""
    if not isinstance(turn, dict) or turn.get('kenh') != 'team':
        return False
    proof = turn.get('owner_request')
    if not isinstance(proof, dict):
        return False
    with _LOCK:
        entry = _LIVE.get(str(proof.get('token') or ''))
    if not entry:
        return False
    record, resolver = entry
    if {k: v for k, v in proof.items() if k != 'token'} != record:
        return False
    execution = turn.get('execution') or {}
    if any(execution.get(k) != record.get(k) for k in
           ('team_id', 'task_id', 'step_id', 'turn_id', 'role', 'job_revision', 'attempt', 'execution_id')):
        return False
    if (turn.get('chat_id') != record['team_id'] or turn.get('session_id') != record['session_id']
            or turn.get('message_id') != record['message_id']):
        return False
    if brain_root is not None:
        if not str(brain_root).strip() or Path(brain_root).resolve() != Path(record['brain_root']).resolve():
            return False
    try:
        fresh = resolver()
        return fresh == {k: v for k, v in record.items() if k != 'execution_id'}
    except Exception:
        return False
