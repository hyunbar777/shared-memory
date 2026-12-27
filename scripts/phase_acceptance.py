#!/usr/bin/env python3
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent


def load_env():
    values = {}
    env_file = REPO_DIR / '.env'
    if env_file.exists():
        for line in env_file.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                values[key.strip()] = value.strip()
    return values


_ENV = load_env()
BASE = os.environ.get('BASE_URL') or (
    _ENV.get('PUBLIC_BASE_URL', 'http://127.0.0.1:18080').rstrip('/')
    + _ENV.get('PUBLIC_PATH_PREFIX', '').rstrip('/')
)
STATE = REPO_DIR / '.acceptance_state.json'
TOKEN = os.environ.get('MCP_AUTH_TOKEN') or _ENV.get('MCP_AUTH_TOKEN', '')


def request(method, path, payload=None, token=TOKEN):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header('Authorization', 'Bearer ' + token)
    if data:
        req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=180) as response:
            return response.status, json.loads(response.read() or b'{}')
    except urllib.error.HTTPError as exc:
        body = exc.read().decode()
        try:
            body = json.loads(body)
        except Exception:
            pass
        return exc.code, body


def rpc(tool, payload=None, token=TOKEN, expected=200):
    status, body = request('POST', '/api/rpc/' + tool, payload or {}, token)
    if status != expected:
        raise AssertionError(f'{tool}: expected {expected}, got {status}: {body}')
    return body


def load_state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(state):
    STATE.write_text(json.dumps(state))
    STATE.chmod(0o600)


def p1():
    state = load_state()
    profile = rpc('memory_add', {'summary': 'P1 profile: concise answers are preferred', 'type': 'profile', 'tier': 'runtime'})
    working = rpc('memory_add', {'summary': 'P1 working fact: the service database is shared_memory', 'type': 'fact', 'tier': 'runtime'})
    status, first = request('POST', '/api/context/view', {'task': 'P1 acceptance'})
    assert status == 200 and 'P1 profile' in first['runtime']['user_md']
    status, second = request('POST', '/api/context/view', {'task': 'P1 acceptance'})
    assert second['view_revision'] == first['view_revision'], 'view must be stable without changes'
    doc = rpc('doc_add', {'title': 'P1 checkout investigation', 'content': 'Checkout LCP investigation.\n\nDeclare image dimensions before loading the hero image.\n\nPayment SDK loading remains a separate topic.'})
    found = rpc('doc_search', {'query': 'checkout'})
    assert found['items'] and 'content' not in found['items'][0]
    full = rpc('doc_read', {'document_id': doc['document_id']})
    assert 'Declare image dimensions' in full['content']
    large = rpc('memory_add', {'summary': 'X' * 11000, 'type': 'fact', 'tier': 'runtime', 'priority': 'low'})
    status, overflow_view = request('POST', '/api/context/view', {'task': 'P1 overflow'})
    assert large['memory']['id'] in overflow_view['runtime']['overflow']
    receipt = rpc('turn_receipt', {'view_revision': overflow_view['view_revision'], 'session_id': 'p1-acceptance',
                                   'reads': {'documents': [doc['document_id']]}, 'writes': {'memories': [working['memory']['id']]},
                                   'skills_used': [], 'save_receipts': []})
    receipts = rpc('turn_receipt_list', {})
    assert any(x['id'] == receipt['id'] for x in receipts['items'])
    state.update({'profile_id': profile['memory']['id'], 'working_id': working['memory']['id'],
                  'document_id': doc['document_id'], 'overflow_id': large['memory']['id']})
    save_state(state)
    print(json.dumps({'p1': 'passed', 'view_revision': first['view_revision'], 'document_id': doc['document_id'],
                      'overflow_detected': True, 'receipt_id': receipt['id']}))


def p2():
    state = load_state()
    status, health = request('GET', '/health')
    llm_ready = status == 200 and bool(health.get('llm_configured'))
    saved = rpc('memory_save', {'content': 'P2 governed save smoke marker xenon 77', 'distilled': True})
    assert saved['status'] == 'saved'
    duplicate = rpc('memory_save', {'content': 'P2 governed save smoke marker xenon 77', 'distilled': True})
    assert duplicate['status'] == 'duplicate'
    sensitive = rpc('memory_save', {'content': 'api_key=sk-exampleSensitiveValue123456'})
    assert sensitive['status'] == 'pending' and sensitive['review']['kind'] == 'sensitive_content'
    conflict = None
    if llm_ready:
        distilled = rpc('memory_save', {'content': 'Long conversation excerpt. ' * 30})
        assert distilled['status'] == 'saved' and distilled['mode'] == 'llm_distilled'
        suffix = str(int(time.time()))[-6:]
        old_fact = rpc('memory_save', {'content': f'The release train is named Hurricane {suffix}', 'distilled': True})
        new_fact = rpc('memory_save', {'content': f'The release train is named Typhoon {suffix}', 'distilled': True})
        assert new_fact['status'] == 'frozen' and new_fact['review']['kind'] == 'memory_conflict'
        resolved = rpc('review_resolve', {'review_id': new_fact['review']['id'], 'action': 'adopt_new'})
        searched = rpc('memory_search', {'query': 'release train name'})
        assert searched['items'] and searched['items'][0]['id'] == new_fact['memory']['id']
        conflict = {'old_memory_id': old_fact['memory']['id'], 'new_memory_id': new_fact['memory']['id'],
                    'resolution': resolved['resolution']}
    else:
        pending = rpc('memory_save', {'content': 'Long conversation excerpt. ' * 30})
        assert pending['status'] == 'pending' and pending['review']['kind'] == 'distillation_pending'
    rpc('memory_update', {'memory_id': saved['memory']['id'], 'summary': 'P2 governed save updated'})
    forgotten = rpc('memory_forget', {'memory_id': saved['memory']['id']})
    assert forgotten['memory']['status'] == 'deleted'
    read_only = rpc('token_create', {'agent': 'p2-read-only', 'read_only': True, 'allowed_spaces': ['*']})
    rpc('memory_search', {'query': 'P2'}, token=read_only['token'])
    rpc('memory_add', {'summary': 'must fail'}, token=read_only['token'], expected=403)
    archived = rpc('runtime_archive', {})
    assert state['overflow_id'] in archived['archived']
    pending_reviews = rpc('review_list', {})['items']
    assert any(x['kind'] == 'sensitive_content' for x in pending_reviews)
    if llm_ready:
        resolved_reviews = rpc('review_list', {'status': 'resolved'})['items']
        assert any(x['kind'] == 'memory_conflict' for x in resolved_reviews)
    state.update({'read_only_test': 'passed', 'conflict': conflict})
    save_state(state)
    print(json.dumps({'p2': 'passed' if llm_ready else 'passed_with_model_tests_pending',
                      'llm_ready': llm_ready, 'deduplication': True, 'read_only_enforced': True,
                      'runtime_archived': archived['archived'], 'conflict': conflict}))


def p3():
    ids = {}
    for name in ['SystemA', 'QueueB', 'TopicC']:
        memory = rpc('memory_add', {'summary': f'P3 fact owned by {name}', 'type': 'fact'})
        ids[name] = memory['memory']['id']
        rpc('entity_link_memory', {'memory_id': ids[name], 'entity': name, 'entity_type': 'system'})
    rpc('entity_relate', {'src': 'SystemA', 'dst': 'QueueB', 'relation': 'depends_on'})
    rpc('entity_relate', {'src': 'QueueB', 'dst': 'TopicC', 'relation': 'related_to'})
    explored = rpc('entity_explore', {'entity': 'SystemA'})
    found_ids = {x['id'] for x in explored['memories']}
    assert ids['SystemA'] in found_ids and ids['QueueB'] in found_ids
    assert ids['TopicC'] not in found_ids, 'two-hop memory must not be injected'
    asked = rpc('memory_ask', {'query': 'P3 fact owned by SystemA'})
    if asked.get('answer') is None:
        assert 'llm_not_configured' in asked.get('warning', '')
    else:
        assert asked['memory_ids'] and asked['answer']
    consolidated = rpc('consolidation_run', {})
    print(json.dumps({'p3': 'passed_with_generated_answer_pending' if asked.get('answer') is None else 'passed',
                      'one_hop_verified': True, 'two_hop_excluded': True,
                      'generated_answer': asked.get('answer') is not None,
                      'cited_memory_ids': asked['memory_ids'] if asked.get('answer') else [],
                      'consolidation_run_id': consolidated['run']['id']}))


def p4():
    skill = rpc('skill_create', {'name': 'p4-release-notes', 'description': 'P4 acceptance skill',
                                 'content': '# Release notes\nWrite one bullet per change.'})
    rpc('skill_case_add', {'skill_id': skill['skill_id'], 'name': 'single', 'input': 'change A', 'expected': 'one bullet that mentions its package name'})
    rpc('skill_case_add', {'skill_id': skill['skill_id'], 'name': 'multiple', 'input': 'change A and B', 'expected': 'two bullets each mentioning its package name'})
    rpc('skill_case_add', {'skill_id': skill['skill_id'], 'name': 'package', 'input': 'change A', 'expected': 'the bullet includes the package name'})
    listed = rpc('skill_list', {})
    assert any(x['id'] == skill['skill_id'] for x in listed['items'])
    status, body = request('POST', '/api/rpc/skill_suggest', {'skill_id': skill['skill_id'],
                           'review_material': 'User correction: from now on every release note bullet must include the package name.'})
    if status == 503:
        print(json.dumps({'p4': 'schema_and_management_passed_model_evolution_pending',
                          'skill_id': skill['skill_id'], 'cases': 3, 'llm_status': 'not_configured'}))
        return
    if status != 200:
        raise AssertionError(f'skill_suggest unexpected {status}: {body}')
    suggestion = body
    backtest = rpc('skill_backtest', {'skill_id': skill['skill_id'], 'draft_version_id': suggestion['draft_version_id']})
    adopted = False
    if backtest['passed']:
        adopted = rpc('skill_adopt', {'skill_id': skill['skill_id'], 'draft_version_id': suggestion['draft_version_id']})
        assert adopted['current_version_id'] == suggestion['draft_version_id']
    print(json.dumps({'p4': 'passed' if adopted else 'passed_adopt_pending',
                      'suggestion_id': suggestion['suggestion_id'], 'cases': 3,
                      'backtest_passed': backtest['passed'], 'adopted': adopted,
                      'draft_version_id': suggestion['draft_version_id']}))


if __name__ == '__main__':
    phase = sys.argv[1]
    {'p1': p1, 'p2': p2, 'p3': p3, 'p4': p4}[phase]()
