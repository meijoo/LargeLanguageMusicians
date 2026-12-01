"""Export only whitelisted research evidence, without raw histories or credentials."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

SITE = Path(__file__).resolve().parents[1]
ROOT = SITE.parent
DATA = SITE / 'data'
DATA.mkdir(parents=True, exist_ok=True)


def read(path):
    return json.loads(path.read_text()) if path.exists() else {}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


runs = []
for folder in sorted((ROOT / 'Negotiated Composition Results').glob('AB_*'), key=lambda p: int(p.name[3:])):
    log_path, score_path = folder / 'negotiation.json', folder / 'composition.json'
    log, score = read(log_path), read(score_path)
    runs.append(dict(run=folder.name,
        status=log.get('status', 'complete' if score else 'unknown'),
        status_basis='log' if log else 'final score present' if score else 'no retained status',
        failure_type=log.get('failure_type'),
        model=log.get('model'), bars=log.get('bars', len(score.get('bars', [])) or None),
        final_wav_present=(folder / 'composition.wav').exists(),
        mutual_agreement=score.get('mutual_agreement'),
        fallback_wav_present=(folder / 'fallback' / 'composition.wav').exists(),
        source_hashes={p.name: digest(p) for p in (log_path, score_path) if p.exists()}))

summary = dict(snapshot_date='2026-12-01', type='exploratory development inventory',
    caution='Changing configurations; these are not controlled evaluation trials or listener-quality scores.',
    counts=dict(saved_folders=len(runs), final_wavs=sum(r['final_wav_present'] for r in runs),
        status=dict(Counter(r['status'] for r in runs))),
    proposed_evaluation=dict(prompts=3, trials_per_prompt=3, global_turn_limit=6,
        proposed_model='gpt-6.1-luna', ratings_available=False,
        targets=dict(balanced_preference_success_fraction=.8, per_agent_preference_fraction=.5,
            enjoyment_minimum=3, enjoyment_at_least_baseline=True)),
    runs=runs,
    audio_sources=[dict(label='Earlier independent Composer A draft',
        source='Negotiated Composition Results/AB_29/initial_single/composition.wav',
        sha256=digest(ROOT / 'Negotiated Composition Results/AB_29/initial_single/composition.wav')),
        dict(label='Agreed final AB_31',source='Negotiated Composition Results/AB_31/composition.wav',
        sha256=digest(ROOT / 'Negotiated Composition Results/AB_31/composition.wav'))])
(DATA / 'results-summary.json').write_text(json.dumps(summary, indent=2) + '\n')
final = read(ROOT / 'Negotiated Composition Results/AB_31/composition.json')
fields = ('title', 'key', 'time_signature', 'tempo', 'melody_program', 'harmony_program',
          'layers', 'bars', 'shared_direction', 'mutual_agreement', 'agreed_plan')
(DATA / 'ab31-score.json').write_text(json.dumps({key: final[key] for key in fields if key in final}, indent=2) + '\n')
(DATA / 'ab31-trace.txt').write_text((ROOT / 'Negotiated Composition Results/AB_31/negotiation.md').read_text())
print(json.dumps(summary['counts']))
