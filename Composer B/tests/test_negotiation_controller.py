import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from composer_a import composer
from composer_b.agent import ComposerResponse
from composer_b.negotiate import run, validate_a_reply


class ControllerTests(unittest.TestCase):
    def test_early_value_error_preserves_reason_and_preparation_reply(self):
        def fail_prepare(*args, **kwargs):
            kwargs['on_event'](dict(phase='planning', request=1, status='response_received',
                                   elapsed_seconds=1.5, raw_response='{"echo":"test-secret"}'))
            raise ValueError('Musical planning failed: Design must contain 32 bars')
        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            'OPENAI_API_KEY': 'test-secret', 'OPENAI_MODEL': 'test-model'}, clear=True), \
             patch('composer_b.negotiate.single.load_dotenv'), \
             patch('composer_b.negotiate.NegotiatingComposerAgent', return_value=Mock()), \
             patch('composer_b.negotiate.single.compose', side_effect=fail_prepare):
            with self.assertRaisesRegex(RuntimeError, 'Design must contain 32 bars'):
                run('A pop song.', Path(directory), bars=32)
            text = (Path(directory) / 'negotiation.json').read_text()
            self.assertNotIn('test-secret', text)
            log = json.loads(text)
            self.assertIn('Design must contain 32 bars', log['failure_detail'])
            self.assertEqual(log['a_preparation_log'][0]['phase'], 'planning')
            self.assertIn('[redacted]', log['a_preparation_log'][0]['raw_response'])
            self.assertEqual(log['exchanges'], [])

    def exercise(self, accepts, different_plan=False, full_six_turns=False, withdraw_at_end=False, debug=True, time_signature='4/4', missing_acceptance=False, always_missing=False, repair_plan_drift=False, bars=16):
        score = composer.demo_score(bars, time_signature)
        score.update(melody_program=4, harmony_program=4)
        plan = ('Use a 16-bar piano blues with a final tonic cadence.',)
        response = ComposerResponse('Peer proposal.', plan, composer.to_abc(score), accepts)
        peer = Mock(history=[])
        peer.compose.return_value = ComposerResponse('Initial proposal.', plan, response.abc, False)
        peer.respond.return_value = (ComposerResponse('Changed plan.', ('Use a different harmony.',), response.abc, True)
                                      if different_plan else response)
        if withdraw_at_end:
            peer.respond.side_effect = [response, response, ComposerResponse(
                'I withdraw acceptance.', plan, response.abc, False)]
        wrapper = json.dumps(dict(message='My response.', plan=plan, score=score, accepts_peer_plan=accepts))
        invalid = json.loads(wrapper)
        invalid.pop('accepts_peer_plan')
        invalid = json.dumps(invalid)
        replies = ([invalid] * 3 if always_missing else
                   [invalid, wrapper, wrapper, wrapper] if missing_acceptance else None)
        if repair_plan_drift:
            broken = json.loads(wrapper)
            broken['score']['bars'][0]['melody'][0]['ticks'] = 1
            drifted = json.loads(wrapper)
            drifted['plan'] = ['Technical repair: fixed the first bar.']
            replies = [json.dumps(broken), json.dumps(drifted), wrapper, wrapper]
        def fake_export(score, output, metadata):
            output.mkdir(parents=True, exist_ok=True)
            for name in ('composition.wav', 'composition.mid', 'composition.json', 'composition.abc', 'composition.render.json', 'run.json'):
                (output / name).write_text('exported')

        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            'OPENAI_API_KEY': 'test-secret', 'OPENAI_MODEL': 'test-model'}, clear=True), \
                patch('composer_b.negotiate.single.load_dotenv'), \
                patch('composer_b.negotiate.NegotiatingComposerAgent', return_value=peer) as prepare_b, \
                patch('composer_b.negotiate.single.compose', return_value=(score, [{'role': 'system', 'content': composer.SYSTEM_PROMPT}])) as prepare_a, \
                patch('composer_b.negotiate.single.request_completion', return_value=wrapper, side_effect=replies) as generate_response, \
                patch('composer_b.negotiate.single.export', side_effect=fake_export) as export:
            destination = Path(directory)
            (destination / 'failed_attempts').mkdir()
            (destination / 'failed_attempts' / 'attempt_1.json').write_text('{}')
            if always_missing:
                with self.assertRaisesRegex(RuntimeError, 'Composer A exhausted.*accepts_peer_plan'):
                    run('jazz blues piano', destination, draft_only=True, debug=debug)
                result = json.loads((destination / 'negotiation.json').read_text())
                self.assertEqual(len(result['a_validation_errors']), 3)
                self.assertIn('accepts_peer_plan', result['failure_detail'])
                self.assertEqual(len(result['exchanges']), 2)
                self.assertEqual(export.call_count, 1)
                return
            if accepts and not different_plan and not withdraw_at_end:
                run('jazz blues piano', destination, draft_only=True, full_six_turns=full_six_turns, debug=debug, time_signature=time_signature, bars=bars)
                self.assertEqual(export.call_count, 2)
                if not debug:
                    self.assertEqual({path.name for path in destination.iterdir()}, {
                        'composition.wav', 'composition.mid', 'composition.json',
                        'composition.abc', 'composition.render.json', 'negotiation.md',
                    })
                    self.assertIn('Status: complete', (destination / 'negotiation.md').read_text())
                    return
            else:
                with self.assertRaises(RuntimeError):
                    run('jazz blues piano', destination, draft_only=True, full_six_turns=full_six_turns, debug=debug, time_signature=time_signature, bars=bars)
                self.assertEqual(export.call_count, 1)
            self.assertFalse(prepare_a.call_args.kwargs['development'])
            self.assertFalse(prepare_b.call_args.kwargs['development'])
            self.assertEqual(prepare_a.call_args.kwargs['bars'], bars)
            self.assertFalse((destination / 'single_history.json').exists())
            for name in ('initial_single', 'failed_attempts',
                         'B_conversation.json', 'single_latest_raw.txt'):
                self.assertTrue((destination / name).exists(), name)
            self.assertTrue((destination / 'initial_single' / 'A_conversation.json').exists())
            self.assertFalse((destination / 'initial_single' / 'run.json').exists())
            if accepts and not different_plan and not withdraw_at_end:
                self.assertTrue((destination / 'A_conversation.json').exists())
                self.assertFalse((destination / 'run.json').exists())
            self.assertFalse((destination / 'negotiating_history.json').exists())
            instructions = generate_response.call_args.args[0][0]['content']
            if missing_acceptance:
                repair = generate_response.call_args_list[1].args[0][-1]['content']
                self.assertIn('ALL FOUR fields', repair)
                self.assertIn('Never omit accepts_peer_plan', repair)
                self.assertEqual(generate_response.call_count, 3)
            self.assertNotIn('piano programs 0', instructions)
            self.assertIn('instrument rules apply equally to both composers', instructions)
            raw = (destination / 'negotiation.json').read_text()
            self.assertIn(f'Use {time_signature} throughout', peer.compose.call_args.args[0])
            self.assertIn('rules apply equally to both composers', peer.compose.call_args.args[0])
            self.assertIn('not the K:C header alone', peer.compose.call_args.args[0])
            self.assertIn('calculate bar durations using the declared L: unit', peer.compose.call_args.args[0])
            a_messages = json.dumps(peer.respond.call_args.args[0]) if peer.respond.called else ''
            self.assertNotIn('as required by the current piano-program instruction', a_messages)
            self.assertNotIn('test-secret', raw)
            return json.loads(raw)

    def test_explicit_mutual_agreement_exports_final(self):
        result = self.exercise(True)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(len(result['exchanges']), 5)

    def test_longer_song_uses_equal_preparation_and_shared_bar_count(self):
        result = self.exercise(True, bars=32)
        self.assertEqual(result['bars'], 32)
        self.assertTrue(result['draft_only'])
        self.assertTrue(all('32-bar' in entry['response']['plan'][0]
                            for entry in result['exchanges'] if entry['speaker'] == 'Composer A'
                            and entry['phase'] == 'independent draft'))

    def test_missing_acceptance_is_repaired_without_extra_debate_turn(self):
        result = self.exercise(True, missing_acceptance=True)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(len(result['exchanges']), 5)
        self.assertEqual(len(result['a_validation_errors']), 1)

    def test_exhausted_wrapper_repairs_preserve_clear_error_and_no_final(self):
        self.exercise(True, always_missing=True)

    def test_missing_consent_is_never_inferred_from_message(self):
        raw = json.dumps(dict(message='I accept.', plan=['Keep the song.'],
                              score=composer.demo_score(16)))
        with self.assertRaisesRegex(ValueError, 'missing:.*accepts_peer_plan'):
            validate_a_reply(raw, '4/4')

    def test_a_repairs_cannot_replace_the_musical_plan(self):
        result = self.exercise(True, repair_plan_drift=True)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(len(result['a_validation_errors']), 2)
        self.assertIn('preserve the original plan', result['a_validation_errors'][1]['error'])
        self.assertEqual(len(result['exchanges']), 5)

    def test_success_keeps_only_final_outputs_without_debug(self):
        self.exercise(True, debug=False)

    def test_negotiation_preserves_selected_meter(self):
        for signature in ['3/4', '7/8']:
            with self.subTest(signature=signature):
                result = self.exercise(True, time_signature=signature)
                self.assertEqual(result['time_signature'], signature)
                self.assertEqual(result['status'], 'complete')
                for entry in result['exchanges']:
                    self.assertIn(f'M:{signature}\n', entry['response']['abc'])

    def test_failure_preserves_diagnostics_without_debug(self):
        result = self.exercise(False, debug=False)
        self.assertEqual(result['status'], 'failed')

    def test_no_agreement_does_not_export_final(self):
        result = self.exercise(False)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(len(result['exchanges']), 8)

    def test_full_six_turns_continues_after_early_agreement(self):
        result = self.exercise(True, full_six_turns=True)
        self.assertEqual(result['status'], 'complete')
        turns = [entry for entry in result['exchanges'] if entry['phase'].startswith('turn ')]
        self.assertEqual([entry['phase'] for entry in turns], [f'turn {n}' for n in range(1, 7)])
        self.assertEqual([entry['speaker'] for entry in turns], ['Composer A', 'Composer B'] * 3)

    def test_acceptance_flags_with_different_plans_are_not_agreement(self):
        result = self.exercise(True, different_plan=True)
        self.assertEqual(result['status'], 'failed')
        self.assertNotIn('agreed_plan', result)

    def test_withdrawal_at_turn_six_clears_earlier_agreement(self):
        result = self.exercise(True, full_six_turns=True, withdraw_at_end=True)
        self.assertEqual(result['status'], 'failed')
        self.assertNotIn('agreed_plan', result)


if __name__ == '__main__':
    unittest.main()
