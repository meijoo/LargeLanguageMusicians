import unittest
from composer_a import composer as a
from composer_b.lyrics import abc_lyric_bars, lyric_sheet, validate_lyric_bars
from composer_b.render_audio import _prepare_voices, _apply_expression
from music21 import converter, harmony


class LyricsTests(unittest.TestCase):
    def test_syllables_align_to_notes_and_skip_rests(self):
        score = a.demo_score(1)
        score['bars'][0]['melody'] = [dict(pitches=[72], ticks=4, dynamic='p'),
                                     dict(pitches=[], ticks=4),
                                     dict(pitches=[74], ticks=4, accent=True),
                                     dict(pitches=[72], ticks=4)]
        score['lyrics'] = ['Christ-mas light']
        a.validate_score(score, 1)
        abc = _prepare_voices(a.to_abc(score))[0]
        self.assertEqual(abc_lyric_bars(abc, required=True), ['Christ-mas light'])
        parsed = converter.parseData(abc, format='abc')
        for label in list(parsed.recurse().getElementsByClass(harmony.Harmony)):
            label.activeSite.remove(label)
        _apply_expression(parsed, abc)
        self.assertEqual([n.volume.velocity for n in parsed.parts[0].recurse().notes], [48, 60, 48])
        self.assertIn('Christmas light', lyric_sheet('Song', score['lyrics']))

    def test_invalid_lyrics_are_rejected(self):
        for lyrics in ([], ['Too many words'], ['* *'], ['Snow\nw:bad']):
            with self.subTest(lyrics=lyrics), self.assertRaises(ValueError):
                validate_lyric_bars(lyrics, [2])
        abc = _prepare_voices(a.to_abc(a.demo_score(1)))[0]
        with self.assertRaisesRegex(ValueError, 'Include original'):
            abc_lyric_bars(abc, required=True)


if __name__ == '__main__':
    unittest.main()
