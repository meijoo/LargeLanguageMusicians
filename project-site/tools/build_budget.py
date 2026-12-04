"""Export measured request waits without inferring billing or total runtime."""
import json
from hashlib import sha256
from pathlib import Path

SITE = Path(__file__).resolve().parents[1]
ROOT = SITE.parent
folders = sorted((ROOT / 'Negotiated Composition Results').glob('AB_*'), key=lambda p: int(p.name[3:]))
runs = []
for folder in folders:
    source = folder / 'negotiation.json'
    if not source.exists():
        continue
    log = json.loads(source.read_text())
    waits = {}
    # Use canonical streams; nested score histories may duplicate events.
    for label, key in [('a_preparation', 'a_preparation_log'), ('b_generation', 'b_generation_log')]:
        values = [e['elapsed_seconds'] for e in log.get(key, []) if isinstance(e.get('elapsed_seconds'), (int, float))]
        waits[label] = dict(timed_requests=len(values), seconds=round(sum(values), 2))
    if not any(v['timed_requests'] for v in waits.values()):
        continue
    runs.append(dict(run=folder.name, status=log.get('status'), **waits,
                     recorded_wait_seconds=round(sum(v['seconds'] for v in waits.values()), 2),
                     source=str(source.relative_to(ROOT)), source_sha256=sha256(source.read_bytes()).hexdigest()))
report = dict(
    definition='Sum of retained elapsed_seconds in A preparation and B generation logs; not end-to-end runtime.',
    coverage=dict(negotiated_run_folders=len(folders), runs_with_timings=len(runs)),
    limitations=[
        'All timed runs failed; these are not representative successful-song benchmarks.',
        'Untimed planning, edits, validation, rendering and other work are excluded.',
        'A timed wrapper may include transport retries; timed requests are not necessarily HTTP-attempt counts.',
        'Audio duration is playback length, not generation time.',
        'No retained token-usage or billing fields were found in saved negotiated or independent run JSON files.',
        'No complete runtime or recorded token/cost ceiling can be reconstructed from these records.'
    ], tokens=None, cost_usd=None, runs=runs)
(SITE / 'data' / 'budget-summary.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report['coverage']))
