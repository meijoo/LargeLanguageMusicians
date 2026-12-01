"""Numbered assembly, local repairs, and atomic peer/self-review edits."""
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from composer_a import composer as a
from composer_b.agent import ComposerResponse, NegotiatingComposerAgent
from composer_b.negotiate import run
from composer_b.tests.test_musical_development import design
from composition_sections import SectionComposer, SectionError, apply_edits


META = dict(title='Section Pop', key='C major', time_signature='4/4', tempo=110,
            melody_program=73, harmony_program=0, layers=[
                dict(id='bass', name='Bass', program=33, percussion=False),
                dict(id='drums', name='Drums', program=0, percussion=True),
                dict(id='guitar', name='Clean electric guitar', program=27, percussion=False),
                dict(id='pad', name='Warm pad', program=89, percussion=False)])


def events(pitch, ticks=16):
    return [dict(pitches=[] if pitch is None else [pitch], ticks=ticks)]


def chunk(slots, first=False):
    result = dict(bars={str(n): dict(chord='C', melody=events(None if int(n) <= 4 else 72),
        harmony=[dict(pitches=[48, 52, 55], ticks=16)], layers=dict(
            bass=events(36), drums=events(36), guitar=events(67), pad=events(None if int(n) <= 8 else 60))) for n in slots})
    if first: result['metadata'] = deepcopy(META)
    return result


def edit_reply(edits=None):
    return dict(message='A sparse intro develops into a catchy hook and soulful bridge.',
        plan=['Develop a pop hook and soulful bridge.'], accepts_peer_plan=False,
        settings={}, edits=edits or [])


class Provider:
    def __init__(self, bad_bar=False, missing_slot=False, fail_review=False):
        self.calls = []
        self.bad_bar, self.missing_slot, self.fail_review = bad_bar, missing_slot, fail_review
    def __call__(self, messages):
        data = json.loads(messages[-1]['content'])
        self.calls.append(deepcopy(data))
        stage = data.get('stage')
        if stage is None:
            return json.dumps(design(16))
        if stage.startswith('section_'):
            result = chunk(data['bar_slots'], first=data['locked_metadata'] is None)
            if stage == 'section_1_4' and self.missing_slot:
                del result['bars']['4']
                self.missing_slot = False
            if stage == 'section_1_4' and self.bad_bar:
                result['bars']['2']['layers']['guitar'] = events(67, 17)
                self.bad_bar = False
            return json.dumps(result)
        if stage.startswith('repair'):
            return json.dumps(dict(settings={}, edits=[dict(bar=data['target']['bar'], part=data['target']['part'], value=events(67))]))
        if stage == 'self_review':
            if self.fail_review: return 'bad JSON'
            return json.dumps(edit_reply([dict(bar=6, part='melody', value=events(79))]))
        raise AssertionError(stage)


class SectionCompositionTests(unittest.TestCase):
    def test_ab30_late_lyrics_do_not_activate_song_wide_lyric_validation(self):
        class LateLyrics(Provider):
            def __call__(self, messages):
                raw = super().__call__(messages)
                payload = json.loads(messages[-1]['content'])
                if payload.get('stage') == 'section_5_8':
                    data = json.loads(raw)
                    for bar in data['bars'].values(): bar['lyrics'] = 'Unwanted words'
                    return json.dumps(data)
                return raw
        provider = LateLyrics()
        score, _ = a.compose('Pop with a soulful bridge.', completion=provider)
        self.assertNotIn('lyrics', score)
        self.assertNotIn('\nw:', a.to_abc(score))
        self.assertFalse(any(c.get('stage', '').startswith('repair') for c in provider.calls))
        agent = NegotiatingComposerAgent(llm_config=False, planning_completion=LateLyrics())
        result = agent.compose('Exactly 16 bars in 4/4.')
        self.assertNotIn('lyrics', agent._symbolic_score)
        self.assertNotIn('\nw:', result.abc)

    def test_lyric_edits_are_rejected_without_changing_instrumental_notes(self):
        score = a.demo_score(1)
        before = deepcopy(score)
        with self.assertRaisesRegex(ValueError, 'Lyric edits are disabled'):
            apply_edits(score, dict(settings={}, edits=[dict(bar=1, part='lyrics', value='Unwanted words')]))
        self.assertEqual(score, before)

    def test_legacy_generation_also_discards_unwanted_lyric_annotations(self):
        from composer_b.tests.test_negotiating_composer import response_json, VALID_ABC
        score = a.demo_score(1)
        score['lyrics'] = ['Deliberately wrong syllable count']
        result, _ = a.compose('Pop.', bars=1, development=False, completion=lambda _: json.dumps(score))
        self.assertNotIn('lyrics', result)
        agent = NegotiatingComposerAgent(llm_config=False, development=False)
        with patch.object(agent, 'generate_reply', return_value=response_json(abc=VALID_ABC+'\nw: unwanted text\nW: more words')) as generate:
            result = agent.compose('Pop.')
        self.assertEqual(generate.call_count, 1)
        self.assertNotIn('\nw:', result.abc)
        self.assertNotIn('\nW:', result.abc)

    def test_a_builds_16_bar_six_part_song_and_repairs_only_one_guitar_bar(self):
        provider = Provider(bad_bar=True)
        score, _ = a.compose('Write a pop hook and soulful bridge.', completion=provider)
        self.assertEqual(len(score['bars']), 16)
        self.assertEqual(len(score['layers']), 4)  # No three-part cap.
        self.assertTrue(all(len(layer['bars']) == 16 for layer in score['layers']))
        sections = [c for c in provider.calls if c.get('stage', '').startswith('section_')]
        self.assertEqual([c['bar_slots'] for c in sections], [[str(i) for i in range(start, start+4)] for start in (1, 5, 9, 13)])
        repairs = [c for c in provider.calls if c.get('stage', '').startswith('repair_')]
        self.assertEqual(len(repairs), 1)
        self.assertEqual((repairs[0]['target']['bar'], repairs[0]['target']['part']), (2, 'guitar'))
        self.assertNotIn('current_score', repairs[0])
        self.assertEqual(score['bars'][5]['melody'], events(79))
        self.assertEqual(score['layers'][2]['bars'][1], events(67))
        self.assertEqual(score['bars'][0]['melody'], events(None))
        with TemporaryDirectory() as directory:
            a.export(score, directory, {})
            self.assertGreater((Path(directory) / 'composition.wav').stat().st_size, 1000)

    def test_missing_slot_retries_only_that_four_bar_section(self):
        provider = Provider(missing_slot=True)
        a.compose('Pop.', completion=provider)
        phases = [c.get('stage') for c in provider.calls]
        self.assertEqual(phases.count('section_1_4'), 2)
        self.assertEqual(phases.count('section_5_8'), 1)
        self.assertIn('missing', provider.calls[2]['previous_error'])

    def test_b_assembles_abc_from_same_numbered_workflow_and_then_edits_only_one_part(self):
        provider = Provider(bad_bar=True)
        agent = NegotiatingComposerAgent(llm_config=False, planning_completion=provider)
        with patch.object(agent, 'generate_reply', side_effect=AssertionError('Must not ask for a complete ABC rewrite')):
            result = agent.compose('Write exactly 16 bars in 4/4.')
        ComposerResponse.from_json(result.to_json())
        self.assertEqual(len(agent._symbolic_score['bars']), 16)
        self.assertFalse(result.accepts_peer_plan)
        self.assertEqual(agent.negotiation_turn, 0)
        before = deepcopy(agent._symbolic_score)
        patch_data = edit_reply([dict(bar=10, part='guitar', value=events(69))])
        with patch.object(agent, '_planning_completion', return_value=json.dumps(patch_data)):
            agent.respond('Make the bridge more soulful.', turn=2)
        expected = deepcopy(before)
        expected['layers'][2]['bars'][9] = events(69)
        self.assertEqual(agent._symbolic_score, expected)
        self.assertEqual(agent.negotiation_turn, 2)

    def test_invalid_review_never_replaces_a_valid_section_score(self):
        score, _ = a.compose('Pop.', completion=Provider(fail_review=True))
        self.assertEqual(score['development']['review_status'], 'failed_retained_valid_draft')
        self.assertEqual(score['bars'][5]['melody'], events(72))
        agent = NegotiatingComposerAgent(llm_config=False, planning_completion=Provider(fail_review=True))
        agent.compose('Exactly 16 bars in 4/4.')
        self.assertEqual(agent.development['review_status'], 'failed_retained_valid_draft')

    def test_out_of_scope_and_duplicate_repairs_cannot_modify_valid_material(self):
        score, _ = a.compose('Pop.', completion=Provider())
        before = deepcopy(score)
        for edits in [[dict(bar=3, part='guitar', value=events(70))],
                      [dict(bar=2, part='guitar', value=events(70))]*2]:
            with self.assertRaisesRegex(ValueError, 'permitted repair|Duplicate'):
                apply_edits(score, dict(settings={}, edits=edits), allowed={(2, 'guitar')})
        self.assertEqual(score, before)

    def test_invalid_edit_with_rejected_repairs_never_mutates_the_current_score(self):
        score, _ = a.compose('Pop.', completion=Provider())
        before = deepcopy(score)
        calls = []
        def complete(messages):
            data = json.loads(messages[-1]['content'])
            calls.append(data)
            if data['stage'] == 'self_review':
                return json.dumps(edit_reply([dict(bar=6, part='melody', value=events(79, 17))]))
            return json.dumps(dict(settings={}, edits=[dict(bar=7, part='melody', value=events(80))]))
        engine = SectionComposer(complete, a.validate_score, bars=16, meter='4/4', bar_ticks=16)
        with self.assertRaises(SectionError):
            engine.revise(score, 'Improve the hook.', independent=True)
        self.assertEqual(score, before)
        self.assertTrue(all(call['target']['bar'] == 6 for call in calls[1:]))

    def test_default_negotiation_uses_atomic_edits_and_preserves_explicit_agreement(self):
        score, _ = a.compose('Pop.', completion=Provider())
        plan = ['Develop a pop hook and soulful bridge.']
        peer_reply = ComposerResponse('Agreed.', tuple(plan), a.to_abc(score), True)
        peer = Mock(history=[], development={}, _symbolic_score=deepcopy(score), generation_stats=dict(model_calls=0, repair_attempts=0), generation_log=[])
        peer.compose.return_value = ComposerResponse('Independent.', tuple(plan), peer_reply.abc, False)
        peer.adopt_shared_score.side_effect = lambda value, design, plan: setattr(peer, '_symbolic_score', deepcopy(value))
        peer.respond.side_effect = lambda message, turn: ComposerResponse('Peer review.', tuple(plan),
            a.to_abc(peer._symbolic_score), turn == 6)
        edit = edit_reply([dict(bar=10, part='guitar', value=events(69))])
        edit.update(accepts_peer_plan=True, plan=plan)
        exported = []
        def export(value, folder, metadata):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'run.json').write_text('{}')
            exported.append(deepcopy(value))
        with TemporaryDirectory() as directory, patch.dict(os.environ, {'OPENAI_API_KEY':'mock-secret','OPENAI_MODEL':'mock-model'}, clear=True), \
             patch('composer_b.negotiate.single.load_dotenv'), \
             patch('composer_b.negotiate.single.compose', return_value=(deepcopy(score), [dict(role='system', content=a.SYSTEM_PROMPT)])), \
             patch('composer_b.negotiate.single.request_completion', return_value=json.dumps(edit)) as request, \
             patch('composer_b.negotiate.negotiate_direction', return_value=(dict(base_score='A', tempo_bpm=110, musical_plan=plan), 3)), \
             patch('composer_b.negotiate.NegotiatingComposerAgent', return_value=peer), \
             patch('composer_b.negotiate.single.export', side_effect=export):
            run('Pop.', Path(directory), debug=True)
            self.assertEqual(request.call_count, 1)
            log = json.loads((Path(directory) / 'negotiation.json').read_text())
            self.assertEqual(log['status'], 'complete')
            self.assertEqual(log['agreed_plan'], plan)
        self.assertEqual(exported[-1]['layers'][2]['bars'][9], events(69))
        self.assertEqual(exported[-1]['bars'], score['bars'])


if __name__ == '__main__':
    unittest.main()
