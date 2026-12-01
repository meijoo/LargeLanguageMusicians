"""Instrument choices, including acoustic piano, pass through unchanged."""
import unittest
from unittest.mock import patch
from composer_b.agent import ComposerResponse, NegotiatingComposerAgent
from composer_b.tests.test_negotiating_composer import response_json, VALID_ABC

class InstrumentPolicyTests(unittest.TestCase):
    def test_acoustic_and_other_instruments_remain_as_generated(self):
        for program in (0, 1, 2, 3, 4, 6, 40, 42):
            agent = NegotiatingComposerAgent(development=False, llm_config=False)
            abc = VALID_ABC.replace('%%MIDI program 0', f'%%MIDI program {program}')
            with patch.object(agent, 'generate_reply', return_value=response_json(abc=abc)) as generate:
                result = agent.compose('Choose suitable instruments.')
            generate.assert_called_once()
            self.assertEqual(result.abc, abc.strip())
            self.assertEqual(result.plan, ComposerResponse.from_json(response_json()).plan)

    def test_piano_acceptance_is_not_changed_into_a_counterproposal(self):
        agent = NegotiatingComposerAgent(development=False, llm_config=False)
        with patch.object(agent, 'generate_reply', return_value=response_json()):
            agent.compose('A piano piece.')
        with patch.object(agent, 'generate_reply', return_value=response_json(accepts_peer_plan=True)):
            response = agent.respond('Keep this exact piano plan.', turn=2)
        self.assertTrue(response.accepts_peer_plan)
        self.assertIn('%%MIDI program 0', response.abc)

if __name__ == '__main__':
    unittest.main()
