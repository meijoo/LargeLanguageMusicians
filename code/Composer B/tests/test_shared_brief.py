"""Shared references prevent independent draft preferences becoming hard rules."""
from copy import deepcopy
import json
import io
import os
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from composer_a import composer as a
from composer_b.agent import ComposerResponse, NegotiatingComposerAgent
from composer_b.negotiate import NoAgreementError, run
from composer_b.shared_brief import negotiate, validate
from composer_b.tests.test_musical_development import design


PLAN = ["Use Composer B's B-flat arrangement at 92 BPM, between A's 96 and B's 88.",
        "Retain the soulful bridge with more forward momentum."]


def proposal(base='B', tempo=92, accepts=False):
    return dict(message='I concede the base choice while compromising on the tempo.',
                brief=dict(base_score=base, tempo_bpm=tempo, musical_plan=PLAN), accepts_peer_brief=accepts)


class SharedBriefTests(unittest.TestCase):
    def test_separate_brief_histories_accept_a_compromise_in_three_global_turns(self):
        candidates = {'A':dict(key='G major', tempo_bpm=96), 'B':dict(key='Bb major', tempo_bpm=88)}
        replies = iter([proposal(), proposal(accepts=True), proposal(accepts=True)])
        calls, records = [], []
        def completion(speaker, messages):
            calls.append((speaker, deepcopy(messages)))
            return json.dumps(next(replies))
        accepted, used = negotiate('Pop with a soulful bridge.', candidates, completion, records.append, bars=16, meter='4/4')
        self.assertEqual(used, 3)
        self.assertEqual(accepted['base_score'], 'B')
        self.assertEqual([c[0] for c in calls], ['A', 'B', 'A'])
        self.assertEqual([len(c[1]) for c in calls], [2, 2, 4])
        self.assertIn('OPTIONAL PROPOSALS', calls[0][1][0]['content'])
        self.assertIn('draft_preferences_not_requirements', calls[0][1][-1]['content'])

    def test_changed_brief_is_not_acceptance_and_six_turns_never_force_agreement(self):
        peer = proposal()
        with self.assertRaisesRegex(ValueError, 'exact latest'):
            validate(json.dumps(proposal(tempo=100, accepts=True)), peer)
        with self.assertRaises(ValueError):
            validate(json.dumps(proposal(accepts=True)))
        records = []
        accepted, used = negotiate('Pop.', {}, lambda *args: json.dumps(proposal()), records.append, bars=16, meter='4/4')
        self.assertIsNone(accepted)
        self.assertEqual(used, 6)
        self.assertEqual(len(records), 6)

    def simulate(self, *, brief_agrees=True, bar_agrees=True, strict=False, full=False):
        scores = {}
        for label, shift, key, bpm in [('A', 7, 'G major', 96), ('B', -2, 'Bb major', 88)]:
            score = a.demo_score(16)
            score.update(key=key, tempo=bpm, development=dict(design=design(16)))
            for bar in score['bars']:
                for part in ('melody', 'harmony'):
                    for event in bar[part]: event['pitches'] = [pitch+shift for pitch in event['pitches']]
            scores[label] = score
        peer = Mock(history=[], development=dict(design=design(16)), _symbolic_score=deepcopy(scores['B']),
                    generation_stats=dict(model_calls=0, repair_attempts=0), generation_log=[])
        peer.compose.return_value = ComposerResponse('Independent B-flat proposal.', ('My independent B-flat choice.',), a.to_abc(scores['B']), False)
        adopted = []
        def adopt(value, shared_design, plan):
            adopted.append(deepcopy(value))
            peer._symbolic_score = deepcopy(value)
            peer.development['design'] = deepcopy(shared_design)
        peer.adopt_shared_score.side_effect = adopt
        def respond(message, turn):
            self.assertEqual(peer._symbolic_score['key'], 'Bb major')
            self.assertEqual(peer._symbolic_score['tempo'], 92)
            return ComposerResponse('Review on the shared B-flat score.', tuple(PLAN), a.to_abc(peer._symbolic_score), bar_agrees)
        peer.respond.side_effect = respond
        briefs = iter([proposal(), proposal(accepts=True), proposal(accepts=True)] if brief_agrees else [proposal()]*6)
        requests, exported = [], []
        def complete(messages, *args):
            requests.append(deepcopy(messages))
            payload = json.loads(messages[-1]['content'])
            if payload.get('stage') == 'negotiation_edits':
                self.assertEqual(payload['current_score']['key'], 'Bb major')
                edits = [] if bar_agrees else [dict(bar=1, part='melody', value=[dict(pitches=[99], ticks=16)])]
                return json.dumps(dict(message='Review the shared base.', plan=PLAN,
                    accepts_peer_plan=bar_agrees, settings={}, edits=edits))
            return json.dumps(next(briefs))
        def export(value, folder, metadata):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'run.json').write_text(json.dumps(metadata))
            (folder / 'composition.json').write_text(json.dumps(value))
            (folder / 'composition.wav').write_bytes(b'fake offline WAV fixture')
            exported.append((folder.name, deepcopy(value), metadata))
        with TemporaryDirectory() as directory, patch.dict(os.environ, {'OPENAI_API_KEY':'mock-secret', 'OPENAI_MODEL':'mock-model'}, clear=True), \
             patch('composer_b.negotiate.single.load_dotenv'), \
             patch('composer_b.negotiate.single.compose', return_value=(deepcopy(scores['A']), [dict(role='system', content=a.SYSTEM_PROMPT)])), \
             patch('composer_b.negotiate.single.request_completion', side_effect=complete), \
             patch('composer_b.negotiate.NegotiatingComposerAgent', return_value=peer), \
             patch('composer_b.negotiate.single.export', side_effect=export):
            caught = None
            try:
                run('Pop with a catchy melody and soulful bridge.', Path(directory), debug=True,
                    export_fallback=not strict, full_six_turns=full)
            except NoAgreementError as error:
                caught = error
            log = json.loads((Path(directory) / 'negotiation.json').read_text())
            fallback_exists = (Path(directory) / 'fallback' / 'composition.wav').exists()
            final_exists = (Path(directory) / 'composition.wav').exists()
        return log, requests, exported, adopted, caught, fallback_exists, final_exists, scores

    def test_ab29_conflicting_draft_choices_now_share_one_selected_score(self):
        log, requests, exported, adopted, error, fallback, final, scores = self.simulate()
        self.assertIsNone(error)
        self.assertEqual(log['status'], 'complete')
        self.assertEqual(log['brief_turns_used'], 3)
        self.assertEqual(len(requests), 3)  # Brief only; no unnecessary final rewrite.
        self.assertTrue(final)
        self.assertFalse(fallback)
        self.assertEqual(exported[-1][1]['bars'], scores['B']['bars'])
        self.assertEqual(exported[-1][1]['tempo'], 92)
        self.assertTrue(exported[-1][1]['mutual_agreement'])
        self.assertTrue(all(score['key']=='Bb major' and score['tempo']==92 for score in adopted))

    def test_full_six_turn_mode_shares_budget_across_brief_and_bar_discussion(self):
        log, requests, *_ = self.simulate(full=True)
        turns = [e['turn'] for e in log['brief_exchanges'] if 'proposal' in e]
        turns += [int(e['phase'].split()[-1]) for e in log['exchanges'] if e['phase'].startswith('turn ')]
        self.assertEqual(turns, [1,2,3,4,5,6])
        self.assertEqual(log['status'], 'complete')

    def test_no_brief_consensus_produces_labelled_independent_fallback(self):
        log, _, exported, _, error, fallback, final, scores = self.simulate(brief_agrees=False)
        self.assertIsNone(error)
        self.assertTrue(fallback)
        self.assertFalse(final)
        self.assertEqual(log['status'], 'no_final_agreement_fallback_saved')
        self.assertFalse(exported[-1][1]['mutual_agreement'])
        self.assertEqual(exported[-1][2]['mode'], 'unagreed-fallback')
        self.assertEqual(exported[-1][1]['bars'], scores['A']['bars'])
        self.assertNotIn('agreed_plan', log)

    def test_unaccepted_bar_edits_never_enter_the_brief_only_fallback(self):
        log, _, exported, _, _, fallback, final, scores = self.simulate(bar_agrees=False)
        self.assertTrue(fallback)
        self.assertFalse(final)
        self.assertEqual(exported[-1][1]['bars'], scores['B']['bars'])
        self.assertFalse(exported[-1][1]['mutual_agreement'])
        self.assertEqual(exported[-1][1]['tempo'], 92)

    def test_strict_no_fallback_mode_keeps_disagreement_as_failure(self):
        log, _, exported, _, error, fallback, final, _ = self.simulate(brief_agrees=False, strict=True)
        self.assertIsInstance(error, NoAgreementError)
        self.assertFalse(fallback)
        self.assertFalse(final)
        self.assertEqual(len(exported), 1)
        self.assertEqual(log['status'], 'failed')

    def test_adopting_a_shared_score_does_not_invent_a_new_acceptance(self):
        agent = NegotiatingComposerAgent(development=False, llm_config=False)
        score = a.demo_score(16)
        agent.adopt_shared_score(score, design(16), PLAN)
        self.assertFalse(agent.latest_response.accepts_peer_plan)
        self.assertEqual(agent._symbolic_score, score)
        self.assertEqual(agent._section_engine().locked_settings, dict(key=score['key'], tempo=score['tempo']))

    def test_bar_edits_cannot_silently_reopen_agreed_key_or_tempo(self):
        from composition_sections import SectionComposer
        score = a.demo_score(16)
        bad = dict(message='Change direction.', plan=PLAN, accepts_peer_plan=False, settings=dict(tempo=120), edits=[])
        good = dict(message='Implement the accepted direction.', plan=PLAN, accepts_peer_plan=False, settings={}, edits=[])
        replies, payloads = iter([bad, good]), []
        def complete(messages):
            payloads.append(json.loads(messages[-1]['content']))
            return json.dumps(next(replies))
        engine = SectionComposer(complete, a.validate_score, bars=16, meter='4/4', bar_ticks=16)
        engine.locked_settings = dict(key=score['key'], tempo=score['tempo'])
        _, result = engine.revise(score, 'Improve the bridge.')
        self.assertEqual(result['tempo'], score['tempo'])
        self.assertIn('already mutually agreed', payloads[1]['error'])

    def test_cli_labels_agreed_output_and_fallback_differently(self):
        from composer_b import negotiate as controller
        for result, expected in [(None, 'Saved agreed song:'), (Path('/tmp/session/fallback'), 'Saved unagreed fallback:')]:
            with patch('sys.argv', ['negotiate', '--prompt', 'Pop.', '--bars', '16']), \
                 patch.object(controller, 'reserve_result', return_value=Path('/tmp/session')), \
                 patch.object(controller, 'run', return_value=result), redirect_stdout(io.StringIO()) as output:
                controller.main()
                self.assertIn(expected, output.getvalue())
                self.assertIn('composition.wav', output.getvalue())


if __name__ == '__main__':
    unittest.main()
