"""Error-guided repairs are bounded, logged, and separate from peer turns."""
import unittest
from unittest.mock import patch
from composer_b.agent import NegotiatingComposerAgent, InvalidComposerResponse
from composer_b.tests.test_negotiating_composer import response_json, VALID_ABC

class RepairTests(unittest.TestCase):
    def test_bad_bar_is_repaired_with_exact_feedback_and_logged(self):
        agent = NegotiatingComposerAgent(development=False, llm_config=False)
        bad = response_json(abc=VALID_ABC.replace('C2 E2 G2 c2 |', 'C4 E4 G4 c4 |', 1))
        with patch.object(agent, 'generate_reply', side_effect=[bad, response_json()]) as generate:
            agent.compose('Keep a lyrical violin melody.')
        self.assertEqual(generate.call_count, 2)
        feedback = generate.call_args.kwargs['messages'][-1]['content']
        self.assertIn('Voice 1, bar 1:', feedback)
        self.assertIn('expected 4', feedback)
        self.assertIn('unaffected passages', feedback)
        self.assertEqual(agent.history[1]['content'], bad)
        self.assertEqual(agent.generation_stats['repair_attempts'], 1)
        self.assertEqual(agent.generation_log[-1]['invalid_responses'][0]['raw_response'], bad)
        self.assertEqual(agent.negotiation_turn, 0)

    def test_limit_is_two_repairs_and_failure_preserves_state(self):
        agent = NegotiatingComposerAgent(development=False, llm_config=False)
        with patch.object(agent, 'generate_reply', return_value=response_json()):
            agent.compose('Original score.')
        before = (agent.history, agent.latest_response, agent.negotiation_turn)
        with patch.object(agent, 'generate_reply', return_value='bad JSON') as generate:
            with self.assertRaises(InvalidComposerResponse):
                agent.respond('Improve phrasing.', turn=2)
        self.assertEqual(generate.call_count, 3)
        self.assertEqual((agent.history, agent.latest_response, agent.negotiation_turn), before)
        self.assertEqual(agent.generation_log[-1]['repair_attempts'], 2)

    def test_repair_does_not_add_a_negotiation_turn(self):
        agent = NegotiatingComposerAgent(development=False, llm_config=False)
        with patch.object(agent, 'generate_reply', return_value=response_json()):
            agent.compose('Opening.')
        with patch.object(agent, 'generate_reply', side_effect=['bad JSON', response_json()]):
            agent.respond('Revise bar 4.', turn=2)
        self.assertEqual(agent.negotiation_turn, 2)
        self.assertEqual(agent.generation_log[-1]['turn'], 2)
        self.assertEqual(agent.generation_log[-1]['model_calls'], 2)

    def test_request_errors_are_not_sent_back_for_repair(self):
        agent = NegotiatingComposerAgent(development=False, llm_config=False)
        with patch.object(agent, 'generate_reply', side_effect=RuntimeError('Connection failed')) as generate:
            with self.assertRaises(RuntimeError):
                agent.compose('A song.')
        generate.assert_called_once()
        self.assertEqual(agent.generation_stats['repair_attempts'], 0)

    def test_zero_retries_and_invalid_limits(self):
        agent = NegotiatingComposerAgent(development=False, llm_config=False, repair_retries=0)
        with patch.object(agent, 'generate_reply', return_value='invalid') as generate:
            with self.assertRaises(InvalidComposerResponse):
                agent.compose('A song.')
        generate.assert_called_once()
        for value in (-1, 6, True):
            with self.assertRaises(ValueError):
                NegotiatingComposerAgent(development=False, llm_config=False, repair_retries=value)

if __name__ == '__main__':
    unittest.main()
