#!/usr/bin/env python3
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import phase_acceptance as p

status, health = p.request('GET', '/health')
assert status == 200, 'health endpoint failed'
assert health.get('embedding_configured'), 'embedding not configured'
assert health.get('llm_configured'), 'llm not configured'

index_memory = p.rpc('memory_add', {'summary': 'The vector index must be rebuilt whenever the embedding model is replaced'})
p.rpc('memory_add', {'summary': 'Team standup is scheduled at 10 am on weekdays'})
searched = p.rpc('memory_search', {'query': 'what happens to search indexes when the embedding model is swapped'})
assert searched['mode'] == 'semantic' and not searched['warning'], searched
assert searched['items'] and searched['items'][0]['score'] is not None
assert searched['items'][0]['id'] == index_memory['memory']['id'], \
    f"semantic ranking wrong: {searched['items'][0]['summary']}"

vector_row = p.rpc('memory_search', {'query': 'standup', 'limit': 1})
assert vector_row['mode'] == 'semantic'

print(json.dumps({'p0_semantic': 'passed',
                  'mode': searched['mode'],
                  'top_score': searched['items'][0]['score'],
                  'ranked_summary': searched['items'][0]['summary']}))
