"""Reproduce descriptive comparisons from the survey dashboard's rounded summary statistics."""
import json
from hashlib import sha256
from pathlib import Path

SITE = Path(__file__).resolve().parents[1]
ROOT = SITE.parent
scores = {'prompt_following': [3.65, 3.70, 3.35],
          'coherence': [3.48, 3.80, 3.70], 'enjoyment': [2.80, 3.19, 3.15]}
standard_deviations = {'prompt_following': [0.89, 1.08, 1.12],
                       'coherence': [1.05, 0.97, 0.97], 'enjoyment': [1.19, 1.02, 1.06]}
runs = [('A', 'A_17', 'Single Composition Results'),
        ('B', 'B_13', 'Single Composition Results'),
        ('AB', 'AB_21', 'Negotiated Composition Results')]
artifacts = []
for condition, run, directory in runs:
    folder = ROOT / directory / run
    path = folder / 'composition.render.json'
    render = json.loads(path.read_text())
    artifacts.append(dict(condition=condition, run=run,
        render={k: render[k] for k in ('renderer', 'soundfont', 'soundfont_sha256',
            'sample_rate', 'channels', 'pcm_bits', 'duration_seconds', 'gain_db')},
        source_hashes={str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
            for p in (path, folder / 'composition.json', folder / 'composition.abc')}))
report = dict(source='dashboard-export-11-46-pm-2026-12-03.pdf, pages 2–6; composer mapping confirmed by project author.',
    design='Retrospective listener evaluation of three selected development outputs; no documented held-out split.',
    means={k: dict(A=v[0], B=v[1], AB=v[2], AB_minus_A=round(v[2]-v[0],2),
                  AB_minus_B=round(v[2]-v[1],2)) for k,v in scores.items()},
    standard_deviations={k: dict(zip(('A','B','AB'),v)) for k,v in standard_deviations.items()},
    rating_count_per_question=54, consent=dict(responses=57, agreed=55, declined=2),
    question_mapping=dict(A=['Q23','Q9','Q10'], B=['Q26','Q27','Q28'], AB=['Q32','Q33','Q34']),
    favorite_votes=dict(A=14,B=23,AB=18,total=55),
    limitations=['Means and standard deviations are rounded dashboard values.',
        'Raw respondent-level ratings and randomization records are unavailable; paired comparisons cannot be reconstructed.',
        'Aggregate means alone do not establish statistical significance or causation.',
        'The favorite question category counts total 55, while a separate summary reports 57; use explicit category counts and disclose the discrepancy.',
        'Consent counts do not establish respondent-level exclusion or overlap across questions.'],
    artifacts=artifacts)
(SITE / 'data' / 'evaluation-summary.json').write_text(json.dumps(report, indent=2)+'\n')
print('Exported survey comparisons and verified render metadata.')
