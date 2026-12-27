#!/usr/bin/env python3
"""Full acceptance: auth boundary, P0-P4, governance paths, space isolation, cross-agent, tokens."""
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import phase_acceptance as p

results = []


def check(name, cond, detail=None, soft=False):
    results.append({'check': name, 'ok': bool(cond), 'soft': soft, 'detail': detail})
    return bool(cond)


def section(name, fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        results.append({'check': f'{name}:exception', 'ok': False, 'soft': False,
                        'detail': f'{type(exc).__name__}: {str(exc)[:300]}'})
        traceback.print_exc()


def rpc_status(tool, payload, token, expected):
    status, body = p.request('POST', '/api/rpc/' + tool, payload, token)
    return check(f'{tool}:{expected}:{status}', status == expected,
                 None if status == expected else str(body)[:200])


SUFFIX = str(int(time.time()))[-6:]
STATE = p.load_state()
CREATED = {}


def auth_boundary():
    status, _ = p.request('GET', '/api/tools', token='invalid-token')
    check('invalid_token:/api/tools:401', status == 401)
    status, _ = p.request('GET', '/health', token='invalid-token')
    check('invalid_token:/health:401', status == 401)
    status, _ = p.request('POST', '/api/rpc/memory_search', {'query': 'x'}, token='invalid-token')
    check('invalid_token:rpc:401', status == 401)


def p0_semantic():
    index = p.rpc('memory_add', {'summary': 'The vector index must be rebuilt whenever the embedding model is replaced'})
    standup = p.rpc('memory_add', {'summary': 'Team standup is scheduled at 10 am on weekdays'})
    chinese = p.rpc('memory_add', {'summary': '发布说明中每一条变更都必须标注所属的包名'})
    check('p0:add:semantic_mode', index['mode'] == 'semantic' and index['warning'] is None)
    s1 = p.rpc('memory_search', {'query': 'what happens to search indexes when the embedding model is swapped', 'limit': 3})
    check('p0:rank:paraphrase_en', s1['mode'] == 'semantic' and s1['items'][0]['id'] == index['memory']['id'],
          [x['summary'][:40] for x in s1['items']])
    s2 = p.rpc('memory_search', {'query': 'release notes package name', 'limit': 3})
    check('p0:rank:en_query_zh_memory', s2['items'][0]['id'] == chinese['memory']['id'],
          [x['summary'][:40] for x in s2['items']])
    s3 = p.rpc('memory_search', {'query': '每天几点开站会', 'limit': 3})
    check('p0:rank:zh_query_en_memory(soft)', s3['items'][0]['id'] == standup['memory']['id'],
          [x['summary'][:40] for x in s3['items']], soft=True)
    dup = p.rpc('memory_add', {'summary': 'The vector index must be rebuilt whenever the embedding model is replaced'})
    check('p0:dedup_same_id', dup['duplicate'] is True and dup['memory']['id'] == index['memory']['id'])
    rpc_status('memory_add', {'summary': 'api_key=sk-abcdefghijklmnopqrstuvwxyz'}, p.TOKEN, 400)
    rpc_status('memory_add', {'summary': 'ok', 'detail': 'password=hunter2'}, p.TOKEN, 400)


def p1_view_docs_receipts():
    p.p1()
    state = p.load_state()
    check('p1:state_ids', all(k in state for k in ('profile_id', 'document_id', 'overflow_id')))
    CREATED.update(state)


def p2_governance():
    saved = p.rpc('memory_save', {'content': f'P2 governed save smoke marker xenon {SUFFIX}', 'distilled': True})
    check('p2:save_distilled', saved['status'] == 'saved')
    dup = p.rpc('memory_save', {'content': f'P2 governed save smoke marker xenon {SUFFIX}', 'distilled': True})
    check('p2:save_duplicate', dup['status'] == 'duplicate' and dup['memory_id'] == saved['memory']['id'])
    distilled = p.rpc('memory_save', {'content': 'Long conversation excerpt. ' * 30})
    check('p2:llm_distilled', distilled['status'] == 'saved' and distilled['mode'] == 'llm_distilled',
          distilled.get('memory', {}).get('summary', '')[:120])

    # conflict -> keep_old
    old1 = p.rpc('memory_save', {'content': f'The release train is named Hurricane {SUFFIX}a', 'distilled': True})
    new1 = p.rpc('memory_save', {'content': f'The release train is named Typhoon {SUFFIX}a', 'distilled': True})
    check('p2:conflict_frozen', new1['status'] == 'frozen' and new1['review']['kind'] == 'memory_conflict', new1.get('status'))
    p.rpc('review_resolve', {'review_id': new1['review']['id'], 'action': 'keep_old'})
    s = p.rpc('memory_search', {'query': f'release train name {SUFFIX}a', 'limit': 3})
    check('p2:keep_old_wins', s['items'] and s['items'][0]['id'] == old1['memory']['id'], [x['summary'] for x in s['items']])
    check('p2:keep_old_new_archived',
          all(x['id'] != new1['memory']['id'] for x in p.rpc('memory_search', {'query': f'Typhoon {SUFFIX}a', 'limit': 8})['items']))

    # conflict -> merge (different subject so the nearest candidate is unambiguous)
    old2 = p.rpc('memory_save', {'content': f'The monthly close deadline is the 3rd business day {SUFFIX}', 'distilled': True})
    new2 = p.rpc('memory_save', {'content': f'The monthly close deadline is the 5th business day {SUFFIX}', 'distilled': True})
    check('p2:conflict_frozen_2', new2['status'] == 'frozen', new2.get('status'))
    merged = p.rpc('review_resolve', {'review_id': new2['review']['id'], 'action': 'merge',
                                      'merged_summary': f'The monthly close deadline is the 4th business day {SUFFIX}'})
    check('p2:merge_created', merged['merged_memory_id'] not in (None, old2['memory']['id'], new2['memory']['id']))
    s = p.rpc('memory_search', {'query': f'monthly close deadline {SUFFIX}', 'limit': 3})
    check('p2:merge_wins', s['items'] and s['items'][0]['id'] == merged['merged_memory_id'], [x['summary'] for x in s['items']])

    # conflict -> adopt_new
    p.rpc('memory_save', {'content': f'The backup retention period is 30 days {SUFFIX}', 'distilled': True})
    new3 = p.rpc('memory_save', {'content': f'The backup retention period is 45 days {SUFFIX}', 'distilled': True})
    check('p2:conflict_frozen_3', new3['status'] == 'frozen', new3.get('status'))
    p.rpc('review_resolve', {'review_id': new3['review']['id'], 'action': 'adopt_new'})
    s = p.rpc('memory_search', {'query': f'backup retention period {SUFFIX}', 'limit': 3})
    check('p2:adopt_new_wins', s['items'] and s['items'][0]['id'] == new3['memory']['id'], [x['summary'] for x in s['items']])

    sensitive = p.rpc('memory_save', {'content': 'api_key=sk-exampleSensitiveValue123456'})
    check('p2:sensitive_pending', sensitive['status'] == 'pending' and sensitive['review']['kind'] == 'sensitive_content')
    rpc_status('memory_update', {'memory_id': saved['memory']['id'], 'summary': 'token=abc123'}, p.TOKEN, 400)
    rpc_status('memory_update', {'memory_id': saved['memory']['id'], 'summary': '   '}, p.TOKEN, 400)
    forgotten = p.rpc('memory_forget', {'memory_id': saved['memory']['id']})
    check('p2:forget', forgotten['memory']['status'] == 'deleted')
    check('p2:forgotten_not_searchable',
          all(x['id'] != saved['memory']['id'] for x in p.rpc('memory_search', {'query': f'xenon {SUFFIX}', 'limit': 8})['items']))
    archived = p.rpc('runtime_archive', {'memory_ids': [CREATED['overflow_id']]})
    check('p2:runtime_archive_explicit', archived['archived'] == [CREATED['overflow_id']], archived)
    resolved = p.rpc('review_list', {'status': 'resolved'})['items']
    check('p2:resolved_reviews_auditable',
          {x['resolution'] for x in resolved if x['kind'] == 'memory_conflict'} == {'keep_old', 'merge', 'adopt_new'},
          sorted({x['resolution'] for x in resolved}))


def spaces_tokens_cross_agent():
    try:
        p.rpc('space_create', {'name': 'shared:qa', 'kind': 'project'})
    except AssertionError:
        pass  # already exists
    qa = p.rpc('memory_save', {'content': f'QA space fact {SUFFIX}: the staging database is refreshed every Sunday',
                               'distilled': True, 'space': 'shared:qa'})
    check('space:admin_writes_qa', qa['status'] == 'saved', qa.get('status'))
    ro = p.rpc('token_create', {'agent': 'full-read-only', 'read_only': True, 'allowed_spaces': ['*']})['token']
    writer = p.rpc('token_create', {'agent': 'full-writer', 'read_only': False, 'allowed_spaces': ['*']})['token']
    general = p.rpc('token_create', {'agent': 'full-general-only', 'read_only': False, 'allowed_spaces': ['shared:general']})['token']
    qa_only = p.rpc('token_create', {'agent': 'full-qa-only', 'read_only': True, 'allowed_spaces': ['shared:qa']})['token']
    rpc_status('token_create', {'agent': 'full-writer'}, p.TOKEN, 400)

    for tool, payload in [
        ('memory_add', {'summary': 'ro write attempt'}),
        ('memory_save', {'content': 'ro save attempt', 'distilled': True}),
        ('doc_add', {'title': 'ro doc', 'content': 'ro doc body'}),
        ('entity_add', {'name': 'ro entity'}),
        ('skill_create', {'name': 'ro skill', 'content': 'x'}),
        ('consolidation_run', {}),
        ('runtime_archive', {}),
        ('token_create', {'agent': 'ro token'}),
    ]:
        rpc_status(tool, payload, ro, 403)
    rpc_status('memory_update', {'memory_id': qa['memory']['id'], 'summary': 'ro update'}, ro, 403)
    rpc_status('memory_forget', {'memory_id': qa['memory']['id']}, ro, 403)
    rpc_status('review_resolve', {'review_id': 1, 'action': 'reject'}, ro, 403)
    check('ro:read_allowed', isinstance(p.rpc('memory_search', {'query': 'staging'}, token=ro)['items'], list))
    p.rpc('turn_receipt', {'view_revision': 1, 'session_id': 'ro-session'}, token=ro)  # read receipts allowed by design

    for tool, payload in [('review_list', {}), ('review_resolve', {'review_id': 1, 'action': 'reject'}),
                          ('token_create', {'agent': 'writer-token'})]:
        rpc_status(tool, payload, writer, 403)
    check('writer:admin_review_hidden', True)

    # general-only agent cannot see or touch qa
    g_items = p.rpc('memory_search', {'query': 'staging database refreshed', 'limit': 8}, token=general)['items']
    check('general_only:qa_invisible',
          all(x['id'] != qa['memory']['id'] and x['space'] == 'shared:general' for x in g_items))
    rpc_status('memory_save', {'content': f'QA space fact {SUFFIX}: the staging database is refreshed every Sunday',
                               'distilled': True, 'space': 'shared:general'}, general, 200)
    rpc_status('memory_save', {'content': f'QA space fact {SUFFIX}: the staging database is refreshed every Sunday',
                               'distilled': True, 'space': 'shared:qa'}, general, 403)
    rpc_status('entity_link_memory', {'memory_id': qa['memory']['id'], 'entity': 'LeakProbe'}, general, 403)
    rpc_status('runtime_archive', {'memory_ids': [qa['memory']['id']]}, general, 403)
    rpc_status('memory_forget', {'memory_id': qa['memory']['id']}, general, 403)
    general_view = p.rpc('context_get_view', {}, token=general)
    # token lifecycle: list, rotate, revoke
    listed_tokens = p.rpc('token_list', {})['items']
    check('token:list_contains_ro', any(t['agent'] == 'full-read-only' for t in listed_tokens))
    rotated = p.rpc('token_rotate', {'agent': 'full-read-only'})
    status_old, _ = p.request('GET', '/api/tools', token=ro)
    status_new, _ = p.request('GET', '/api/tools', token=rotated['token'])
    check('token:rotate_invalidates_old', status_old == 401 and status_new == 200)
    p.rpc('token_revoke', {'agent': 'full-read-only'})
    status_revoked, _ = p.request('GET', '/api/tools', token=rotated['token'])
    check('token:revoke_invalidates', status_revoked == 401)
    check('general_only:view_spaces', general_view['searchable']['memory_spaces'] == ['shared:general'])

    # qa-only agent cannot see general runtime/profile/docs
    qa_view = p.rpc('context_get_view', {}, token=qa_only)
    check('qa_only:view_spaces', qa_view['searchable']['memory_spaces'] == ['shared:qa'])
    check('qa_only:no_general_profile', 'P1 profile' not in qa_view['runtime']['user_md'])
    check('qa_only:profile_empty', p.rpc('memory_get_profile', {}, token=qa_only)['items'] == [])
    check('qa_only:doc_search_empty', p.rpc('doc_search', {'query': 'checkout'}, token=qa_only)['items'] == [])
    rpc_status('doc_read', {'document_id': CREATED['document_id']}, qa_only, 403)
    q_items = p.rpc('memory_search', {'query': 'P1 working fact', 'limit': 8}, token=qa_only)['items']
    check('qa_only:search_only_qa_space', all(x['space'] == 'shared:qa' for x in q_items))
    rpc_status('memory_add', {'summary': 'qa only tries general', 'space': 'shared:general'}, qa_only, 403)

    # cross-agent write/read and receipt isolation
    wrote = p.rpc('memory_add', {'summary': f'Writer agent fact {SUFFIX}: deploy window is Saturday 02:00'}, token=writer)
    check('cross_agent:writer_saved', wrote['duplicate'] is False and wrote['memory']['source_agent'] == 'full-writer')
    found = p.rpc('memory_search', {'query': 'when is the deploy window', 'limit': 3})
    check('cross_agent:admin_reads_writer', found['items'] and found['items'][0]['id'] == wrote['memory']['id'])
    receipt = p.rpc('turn_receipt', {'view_revision': 1, 'session_id': 'writer-session'}, token=writer)
    writer_list = p.rpc('turn_receipt_list', {}, token=writer)['items']
    admin_list = p.rpc('turn_receipt_list', {})['items']
    check('receipts:isolated_per_agent',
          any(x['id'] == receipt['id'] for x in writer_list) and not any(x['id'] == receipt['id'] for x in admin_list))


def p3_entities():
    p.p3()


def p4_skills():
    p.p4()
    skills = p.rpc('skill_list', {})['items']
    target = next(x for x in skills if x['name'] == 'p4-release-notes')
    check('p4:adopted_version_is_current', target['version'] == 2 and target['current_version_id'] == 2)
    rolled = p.rpc('skill_rollback', {'skill_id': target['id'], 'target_version_id': 1})
    check('p4:rollback', rolled['current_version_id'] == 1)
    after = next(x for x in p.rpc('skill_list', {})['items'] if x['id'] == target['id'])
    check('p4:rollback_reflected', after['version'] == 1 and '# Release notes\nWrite one bullet per change.' == after['content'])
    rpc_status('skill_rollback', {'skill_id': target['id'], 'target_version_id': 999999}, p.TOKEN, 400)
    rpc_status('skill_adopt', {'skill_id': target['id'], 'draft_version_id': 999999}, p.TOKEN, 400)


for name, fn in [('auth', auth_boundary), ('p0', p0_semantic), ('p1', p1_view_docs_receipts),
                 ('p2', p2_governance), ('spaces', spaces_tokens_cross_agent),
                 ('p3', p3_entities), ('p4', p4_skills)]:
    section(name, fn)

hard = [r for r in results if not r['soft']]
failed = [r for r in hard if not r['ok']]
soft = [r for r in results if r['soft']]
print(json.dumps({
    'summary': 'passed' if not failed else 'failed',
    'hard_total': len(hard), 'hard_passed': len(hard) - len(failed), 'failed': failed,
    'soft': [{'check': r['check'], 'ok': r['ok']} for r in soft],
}, ensure_ascii=False))
