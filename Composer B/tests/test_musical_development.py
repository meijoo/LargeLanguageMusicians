"""The quality workflow precedes both independent generation and peer debate."""
import copy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from composer_a import composer as a
from composer_b.agent import NegotiatingComposerAgent
from composer_b.tests.test_negotiating_composer import response_json
from composition_development import plan_music, validate_design


def design(bars=4):
    return dict(bars=bars, time_signature='4/4', motif='A rising three-note hook followed by a rest.',
                harmony='Tonic opening, moving inversions, dominant preparation and tonic close.',
                groove='Bass supports kick on strong beats; offbeat answers and a final fill.',
                development='Return the hook one octave higher with a sparser accompaniment.',
                ending='Prepare the tonic with a dominant and sustain the final melody note.',
                sections=[dict(name='Statement', start_bar=1, end_bar=bars//2, energy='gentle', texture='Lead enters after a bass intro.'),
                          dict(name='Answer', start_bar=bars//2+1, end_bar=bars, energy='stronger', texture='Wider register and drum fill, then release.')])


class MusicalDevelopmentTests(unittest.TestCase):
    def test_b_retains_valid_draft_after_exhausted_review_repairs_without_inventing_consent(self):
        agent = NegotiatingComposerAgent(llm_config=False, section_bars=0,
            planning_completion=lambda messages: json.dumps(design(16)))
        draft = response_json()
        with patch.object(agent, 'generate_reply', side_effect=[draft, 'bad JSON', 'bad JSON', 'bad JSON']):
            result = agent.compose('Exactly 16 bars in 4/4.')
        self.assertEqual(result.abc, json.loads(draft)['abc'].strip())
        self.assertFalse(result.accepts_peer_plan)
        self.assertEqual(agent.development['review_status'], 'failed_retained_valid_draft')
        self.assertEqual(len(agent.generation_log[-1]['invalid_responses']), 3)
        self.assertEqual(agent.negotiation_turn, 0)
        self.assertNotIn('bad JSON', json.dumps(agent.history))

    def test_a_retains_valid_draft_and_logs_failed_review(self):
        draft = a.demo_score(4)
        replies = iter([json.dumps(design()), json.dumps(draft), '{}', '{}', '{}'])
        score, history = a.compose('A tune.', bars=4, completion=lambda messages: next(replies), section_bars=0)
        self.assertEqual(score['bars'], draft['bars'])
        self.assertEqual(score['development']['review_status'], 'failed_retained_valid_draft')
        self.assertEqual(len(score['development']['review_validation_errors']), 3)
        self.assertEqual(len([m for m in history if m['role'] == 'assistant']), 1)

    def test_invalid_initial_drafts_still_fail_instead_of_using_review_fallback(self):
        from composer_b.agent import InvalidComposerResponse
        agent = NegotiatingComposerAgent(llm_config=False, section_bars=0,
            planning_completion=lambda messages: json.dumps(design(16)))
        with patch.object(agent, 'generate_reply', return_value='bad JSON'):
            with self.assertRaises(InvalidComposerResponse):
                agent.compose('Exactly 16 bars in 4/4.')
        replies = iter([json.dumps(design()), '{}', '{}', '{}'])
        with self.assertRaisesRegex(ValueError, 'invalid music in draft'):
            a.compose('A tune.', bars=4, completion=lambda messages: next(replies), section_bars=0)

    def test_design_sections_must_cover_the_requested_song(self):
        broken = design()
        broken['sections'][1]['start_bar'] += 1
        with self.assertRaisesRegex(ValueError, 'gaps or overlaps'):
            validate_design(json.dumps(broken), 4, '4/4')
        completion = iter([json.dumps(broken), json.dumps(design())])
        result, messages = plan_music('A lively tune.', lambda _: next(completion), bars=4, time_signature='4/4')
        self.assertEqual(result, design())
        self.assertIn('Invalid design', messages[-2]['content'])

    def test_a_plans_drafts_and_reviews_with_separate_calls(self):
        draft = a.demo_score(4)
        reviewed = copy.deepcopy(draft)
        reviewed['bars'][0]['melody'] = [dict(pitches=[], ticks=16)]
        reviewed['bars'][-1]['harmony'] = [dict(pitches=[], ticks=16)]
        replies = iter([json.dumps(design()), json.dumps(draft), json.dumps(reviewed)])
        calls = []
        def complete(messages):
            calls.append(copy.deepcopy(messages))
            return next(replies)
        result, messages = a.compose('A tune with an instrumental opening.', bars=4, completion=complete, section_bars=0)
        self.assertEqual(len(calls), 3)
        self.assertIn('BEFORE composing notes', calls[0][0]['content'])
        self.assertIn('Validated musical design', calls[1][-1]['content'])
        self.assertIn('musical self-review', calls[2][-1]['content'])
        self.assertEqual(result['development']['workflow'], ['plan', 'draft', 'self_review'])
        self.assertEqual(result['bars'][0]['melody'][0]['pitches'], [])
        self.assertEqual(len([m for m in messages if m['role'] == 'assistant']), 2)

    def test_b_uses_same_preparation_then_starts_peer_turns_at_zero(self):
        planner = lambda messages: json.dumps(design(16))
        agent = NegotiatingComposerAgent(llm_config=False, section_bars=0, planning_completion=planner)
        with patch.object(agent, 'generate_reply', side_effect=[response_json(), response_json(message='Improved phrase contrast and ending.')]) as generate:
            result = agent.compose('Write exactly 16 bars in 4/4.')
        self.assertIn('Improved phrase contrast', result.message)
        self.assertEqual(generate.call_count, 2)
        self.assertIn('musical_design', generate.call_args_list[0].kwargs['messages'][-1]['content'])
        self.assertIn('musical self-review', generate.call_args_list[1].kwargs['messages'][-1]['content'])
        self.assertEqual([r['phase'] for r in agent.generation_log], ['planning', 'composition', 'self_review'])
        self.assertEqual(agent.generation_stats['model_calls'], 3)
        self.assertEqual(agent.negotiation_turn, 0)
        with patch.object(agent, 'generate_reply', return_value=response_json()):
            agent.respond('Add a contrasting answer.', turn=2)
        self.assertEqual(agent.negotiation_turn, 2)
        self.assertEqual(agent.development['design'], design(16))

    def test_silent_bars_render_and_staccato_is_preserved(self):
        from music21 import midi
        score = a.demo_score(2)
        score['bars'][0]['melody'] = [dict(pitches=[], ticks=16)]
        score['bars'][1]['melody'] = [dict(pitches=[72], ticks=16, articulation='staccato')]
        score['bars'][1]['harmony'] = [dict(pitches=[], ticks=16)]
        a.validate_score(score, 2)
        self.assertIn('.=C\'16', a.to_abc(score))
        direct = midi.MidiFile()
        direct.readstr(a.to_midi(score))
        elapsed, starts, ends = 0, [], []
        for event in direct.tracks[0].events:
            if isinstance(event, midi.DeltaTime):
                elapsed += event.time
            elif event.isNoteOn(): starts.append(elapsed)
            elif event.isNoteOff(): ends.append(elapsed)
        self.assertEqual(ends[0] - starts[0], 960)
        with TemporaryDirectory() as directory:
            a.export(score, directory, {})
            metadata = json.loads((Path(directory) / 'composition.render.json').read_text())
            self.assertEqual(metadata['voice_midi_pans'], [64, 48])
            self.assertEqual(metadata['voice_duration_quarter_beats'], [8, 8])
            self.assertTrue((Path(directory) / 'composition.wav').stat().st_size > 1000)
        silent = copy.deepcopy(score)
        silent['bars'][1]['melody'] = [dict(pitches=[], ticks=16)]
        with self.assertRaisesRegex(ValueError, 'somewhere'):
            a.validate_score(silent, 2)

    def test_a_allows_arpeggios_and_lyric_free_instrumental_intro(self):
        score = a.demo_score(2)
        score['bars'][0]['harmony'] = [dict(pitches=[pitch], ticks=4) for pitch in (48, 55, 60, 64)]
        score['bars'][0]['melody'] = [dict(pitches=[], ticks=16)]
        score['bars'][1]['melody'] = [dict(pitches=[72], ticks=16)]
        score['lyrics'] = ['', 'Sing']
        a.validate_score(score, 2)
        from composer_b.agent import ComposerResponse
        ComposerResponse.from_json(response_json(abc=a.to_abc(score)))
        score['bars'].reverse()
        score['lyrics'].reverse()
        ComposerResponse.from_json(response_json(abc=a.to_abc(score)))

    def test_same_optional_sample_library_is_used_by_shared_renderer(self):
        from composer_b.audio_runtime import DEFAULT_SOUNDFONT, check_audio_ready
        with TemporaryDirectory() as directory:
            custom = Path(directory) / 'instruments.sf2'
            custom.symlink_to(DEFAULT_SOUNDFONT)
            with patch.dict(os.environ, {'COMPOSER_SOUNDFONT': str(custom)}):
                self.assertEqual(check_audio_ready(), custom)
                self.assertEqual(check_audio_ready(DEFAULT_SOUNDFONT), DEFAULT_SOUNDFONT)


if __name__ == '__main__':
    unittest.main()
