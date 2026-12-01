"""Generated scores must obey written barlines, not just total duration."""
import unittest
from unittest.mock import patch

from composer_b.agent import ComposerResponse, InvalidComposerResponse, NegotiatingComposerAgent
from composer_b.tests.test_negotiating_composer import response_json


def abc(melody, harmony, meter='4/4', unit='1/8'):
    return (f'X:1\nT:Measure test\nM:{meter}\nL:{unit}\nQ:1/4=100\nK:C\n'
            f'V:Mel name="Melody"\n%%MIDI program 0\n{melody}\n'
            f'V:Acc name="Accompaniment"\n%%MIDI program 0\n{harmony}\n')


class MeasureValidationTests(unittest.TestCase):
    def test_accepts_simple_compound_and_asymmetric_meters(self):
        for meter, ticks in [('2/4', 4), ('3/4', 6), ('6/8', 6), ('7/8', 7), ('12/8', 12)]:
            with self.subTest(meter=meter):
                ComposerResponse.from_json(response_json(abc=abc(
                    f'C{ticks} | D{ticks} |]', f'[C,E,G,]{ticks} | z{ticks} |]', meter)))

    def test_accepts_tuplets_broken_rhythm_grace_and_tied_notes(self):
        for melody in ['(3CDE F2 G4 |]', 'C>D E<F G4 |]', '{c}C4- C4 |]']:
            with self.subTest(melody=melody):
                ComposerResponse.from_json(response_json(abc=abc(melody, '[C,E,G,]8 |]')))

    def test_rejects_short_and_long_bars_even_when_total_duration_matches(self):
        for melody in ['C6 | D10 |]', 'C10 | D6 |]']:
            with self.subTest(melody=melody), self.assertRaisesRegex(ValueError, 'Voice 1, bar 1: duration'):
                ComposerResponse.from_json(response_json(abc=abc(melody, '[C,E,G,]8 | [C,E,G,]8 |]')))

    def test_rejects_bad_middle_or_last_bar(self):
        for melody, bar in [('C8 | D6 | E10 |]', 2), ('C8 | D6 |]', 2)]:
            with self.subTest(melody=melody), self.assertRaisesRegex(ValueError, f'Voice 1, bar {bar}:'):
                ComposerResponse.from_json(response_json(abc=abc(melody, '[C,E,G,]8 | [C,E,G,]8 |]')))

    def test_rejects_different_bar_counts(self):
        with self.assertRaisesRegex(ValueError, 'Voice 2: has 1 bars; expected 2'):
            ComposerResponse.from_json(response_json(abc=abc('C8 | D8 |]', '[C,E,G,]8 |]')))

    def test_rejects_different_voice_meters_even_with_equal_bar_durations(self):
        with self.assertRaisesRegex(ValueError, 'Voice 2, bar 1: meter or bar boundary'):
            ComposerResponse.from_json(response_json(abc=abc('C6 |]', 'M:6/8\n[C,E,G,]6 |]', '3/4')))

    def test_accepts_matching_meter_changes_at_bar_boundaries(self):
        ComposerResponse.from_json(response_json(abc=abc(
            'C8 |\nM:3/4\nD6 |]', '[C,E,G,]8 |\nM:3/4\n[C,E,G,]6 |]')))

    def test_rejects_pickup_repeat_shorthand_and_multi_measure_rests(self):
        for melody in ['C2 | D8 |]', '|: C8 :|', 'C8 | Z2 |]']:
            with self.subTest(melody=melody), self.assertRaises(ValueError):
                ComposerResponse.from_json(response_json(abc=abc(melody, '[C,E,G,]8 | [C,E,G,]8 |]')))

    def test_all_bad_bars_include_exact_units_and_note_fixes(self):
        bad = abc('G2 F E D2 E | A2 G F E D2 |]', '[C,E,G,]8 | [C,E,G,]8 |]')
        with self.assertRaises(ValueError) as caught:
            ComposerResponse.from_json(response_json(abc=bad))
        detail = str(caught.exception)
        self.assertIn('Voice 1, bar 1:', detail)
        self.assertIn('Voice 1, bar 2:', detail)
        self.assertEqual(detail.count('Add 1/2 quarter-note beats'), 2)
        self.assertEqual(detail.count('1 of the current L: note-length units'), 2)
        self.assertIn('final E to E2', detail)
        self.assertIn('final D2 to D3', detail)
        ComposerResponse.from_json(response_json(abc=abc(
            'G2 F E D2 E2 | A2 G F E D3 |]', '[C,E,G,]8 | [C,E,G,]8 |]')))

    def test_one_repair_receives_all_errors_together(self):
        bad = response_json(abc=abc('G2 F E D2 E | A2 G F E D2 |]', '[C,E,G,]8 | [C,E,G,]8 |]'))
        good = response_json(abc=abc('G2 F E D2 E2 | A2 G F E D3 |]', '[C,E,G,]8 | [C,E,G,]8 |]'))
        agent = NegotiatingComposerAgent(development=False, llm_config=False)
        with patch.object(agent, 'generate_reply', side_effect=[bad, good]) as generate:
            agent.compose('A tense pirate-film score.')
        self.assertEqual(generate.call_count, 2)
        feedback = generate.call_args.kwargs['messages'][-1]['content']
        self.assertIn('Voice 1, bar 1:', feedback)
        self.assertIn('Voice 1, bar 2:', feedback)
        self.assertIn('Fix ALL listed bars', feedback)
        self.assertEqual(agent.generation_stats['repair_attempts'], 1)

    def test_bad_measure_never_commits_agent_history(self):
        agent = NegotiatingComposerAgent(development=False, llm_config=False)
        with patch.object(agent, 'generate_reply', return_value=response_json()):
            agent.compose('A piano piece.')
        before = agent.history
        with patch.object(agent, 'generate_reply', return_value=response_json(abc=abc('C7 |]', '[C,E,G,]8 |]'))):
            with self.assertRaisesRegex(InvalidComposerResponse, 'Voice 1, bar 1:'):
                agent.respond('Revise the melody.', turn=1)
        self.assertEqual(agent.history, before)
        self.assertEqual(agent.negotiation_turn, 0)

    def test_inline_voice_switches_do_not_waste_repairs(self):
        score = ('X:1\nT:Inline voices\nM:4/4\nL:1/8\nQ:1/4=176\n'
                 'V:mel name="Melody"\n%%MIDI program 73\n'
                 'V:acc name="Harmony"\n%%MIDI program 0\nK:C\n'
                 '[V:mel] C2 E2 G2 c2 | G2 E2 C4 |]\n'
                 '[V:acc] [CEG]8 | [CEG]8 |]')
        agent = NegotiatingComposerAgent(development=False, llm_config=False)
        with patch.object(agent, 'generate_reply', return_value=response_json(abc=score)) as generate:
            result = agent.compose('A festive tune.')
        self.assertEqual(result.abc, score)
        self.assertEqual(generate.call_count, 1)
        self.assertEqual(agent.generation_stats['repair_attempts'], 0)

    def test_doubled_drum_bar_gets_literal_pitch_preserving_correction(self):
        drums = '[=C,,^F,,]2 ^F,,2 [=D,,^F,,]2 ^F,,2 [=C,,^F,,]2 ^F,,2 [=D,,^F,,]2 ^F,,2'
        score = abc('C8 |]', '[CEG]8 |]') + '\nV:drums\n%%MIDI channel 10\n%%MIDI program 0\n' + drums + ' |]'
        with self.assertRaises(ValueError) as caught:
            ComposerResponse.from_json(response_json(abc=score))
        self.assertIn('multiply EVERY note/chord/rest duration in this bar by 1/2', str(caught.exception))
        self.assertIn('Example corrected bar preserving pitches/event order: [=C,,^F,,] ^F,, [=D,,^F,,]', str(caught.exception))
        fixed = score.replace(drums, drums.replace('2', ''))
        ComposerResponse.from_json(response_json(abc=fixed))

    def test_nine_eighth_note_drum_bar_gets_integer_correction_not_ninths(self):
        import re
        drums = '[=C,,^F,,]2 [=D,,^F,,]2 [=C,,^F,,]1 ^F,, [=D,,^F,,]1 [=D,,^F,,]1 ^F,,'
        score = abc('C8 |]', '[CEG]8 |]') + '\nV:drums\n%%MIDI channel 10\n%%MIDI program 0\n' + drums + ' |]'
        with self.assertRaises(ValueError) as caught:
            ComposerResponse.from_json(response_json(abc=score))
        detail = str(caught.exception)
        self.assertNotIn('8/9', detail)
        self.assertNotIn('16/9', detail)
        self.assertIn('Changing the event 2', detail)
        replacement = re.search(r'Example corrected bar preserving pitches/event order: (.*?) \|\.', detail).group(1)
        ComposerResponse.from_json(response_json(abc=score.replace(drums, replacement)))


if __name__ == '__main__':
    unittest.main()
