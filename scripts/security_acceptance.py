#!/usr/bin/env python3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import phase_acceptance as p

profile = p.rpc('memory_get_profile', {})
view = p.rpc('context_get_view', {})
assert isinstance(profile['items'], list) and view['runtime']['user_md']
limited = p.rpc('token_create', {'agent': 'empty-space-security-test', 'read_only': True, 'allowed_spaces': []})
searched = p.rpc('memory_search', {'query': ''}, token=limited['token'])
assert searched['items'] == [], 'empty space whitelist must deny all spaces'
limited_view = p.rpc('context_get_view', {}, token=limited['token'])
assert limited_view['searchable']['memory_spaces'] == []
assert 'P1 profile' not in limited_view['runtime']['user_md']
limited_profile = p.rpc('memory_get_profile', {}, token=limited['token'])
assert limited_profile['items'] == []
print({'security': 'passed', 'empty_whitelist_denies_all': True, 'runtime_space_filter': True})
