import json
import unittest
from unittest.mock import patch

from composer_b.agent import ComposerResponse, NegotiatingComposerAgent
from composer_b.composer_protocol import repair_commitment, validate_repair_commitment
from composer_b.negotiation_context import playback_facts, peer_packet
from composer_b.tests.test_negotiating_composer import response_json, VALID_ABC


class NegotiationContextTests(unittest.TestCase):
    def test_tempo_is_compared_in_quarter_note_units(self):
        slow = VALID_ABC.replace('Q:1/4=100', 'Q:1/8=176')
        fast = VALID_ABC.replace('Q:1/4=100', 'Q:1/4=176')
        self.assertEqual(playback_facts(slow)['quarter_note_bpm'], [88.0])
        self.assertEqual(playback_facts(fast)['quarter_note_bpm'], [176.0])

    def test_facts_show_actual_drum_octaves(self):
        abc = VALID_ABC + '\nV:drums\n%%MIDI program 0\n%%MIDI channel 10\n[=C,,^F,,]2 =D,,2 ^A,,2 ^C,2 | ' + '=C,,8 | ' * 15 + ']'
        facts = playback_facts(abc)
        self.assertEqual(facts['voices'][-1]['drum_keys'], [36, 38, 42, 46, 49])
        self.assertTrue(facts['voices'][-1]['percussion'])
        packet = peer_packet(ComposerResponse.from_json(response_json(abc=abc)))
        self.assertIn('Computed playback facts', packet)
        self.assertIn('Each composer keeps its own output schema', packet)
        self.assertIn('no substantive conflict remains', packet)

    def test_repair_rejects_rewritten_plan_and_invented_consent(self):
        initial = response_json()
        commitment = repair_commitment(initial)
        for raw in [response_json(plan=['Fixed bar 1.']), response_json(accepts_peer_plan=True)]:
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, 'preserve the original'):
                validate_repair_commitment(ComposerResponse.from_json(raw), commitment)

    def test_b_repairs_score_without_replacing_musical_plan(self):
        agent = NegotiatingComposerAgent(development=False, llm_config=False)
        bad = response_json(abc=VALID_ABC.replace('C2 E2 G2 c2 |', 'C4 E4 G4 c4 |', 1))
        drifted = response_json(plan=['Technical repair: shortened bar 1.'])
        with patch.object(agent, 'generate_reply', side_effect=[bad, drifted, response_json()]):
            result = agent.compose('A festive arrangement.')
        self.assertEqual(list(result.plan), json.loads(bad)['plan'])
        self.assertEqual(agent.generation_stats['repair_attempts'], 2)
        self.assertIn('preserve the original plan', agent.generation_log[-1]['invalid_responses'][1]['error'])

    def test_missing_or_invalid_fields_do_not_invent_commitments(self):
        self.assertEqual(repair_commitment('not JSON'), {})
        self.assertEqual(repair_commitment('{"plan":[],"accepts_peer_plan":"true"}'), {})
        self.assertEqual(repair_commitment('{"plan":["Keep the groove."]}'), {'plan': ['Keep the groove.']})


if __name__ == '__main__':
    unittest.main()
