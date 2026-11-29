import unittest
from unittest.mock import patch
from importlib.util import find_spec

import numpy as np

from composer_a import composer as a
from composer_b.render_vocals import melody_schedule, sing_syllable, VOCAL_RATE


class VocalTests(unittest.TestCase):
    def test_lyrics_follow_pitch_timing_rests_and_expression(self):
        score = a.demo_score(1)
        score['tempo'] = 120
        score['bars'][0]['melody'] = [dict(pitches=[60], ticks=4, dynamic='p'),
                                     dict(pitches=[], ticks=4),
                                     dict(pitches=[62], ticks=4, accent=True),
                                     dict(pitches=[60], ticks=4)]
        score['lyrics'] = ['Christ-mas light']
        schedule = melody_schedule(a.to_abc(score))
        self.assertEqual([e['syllable'] for e in schedule], ['Christ', 'mas', 'light'])
        self.assertEqual([e['pitch'] for e in schedule], [60, 62, 60])
        self.assertEqual([e['start'] for e in schedule], [0, 1, 1.5])
        self.assertEqual([e['duration'] for e in schedule], [.5]*3)
        self.assertEqual([e['velocity'] for e in schedule], [48, 60, 48])

    @unittest.skipUnless(find_spec('pyworld') and find_spec('scipy'), 'Optional vocal packages not installed')
    def test_resynthesis_changes_fundamental_and_duration(self):
        import pyworld as pw

        t = np.arange(VOCAL_RATE)/VOCAL_RATE
        x = np.ascontiguousarray(sum(np.sin(2*np.pi*180*k*t)/k for k in range(1,12))*.08)
        f0, times = pw.dio(x, VOCAL_RATE)
        f0 = pw.stonemask(x, f0, times, VOCAL_RATE)
        sp = pw.cheaptrick(x, f0, times, VOCAL_RATE)
        ap = pw.d4c(x, f0, times, VOCAL_RATE)
        with patch('composer_b.render_vocals.syllable_features', return_value=(f0,sp,ap)):
            sung = sing_syllable(dict(syllable='light', pitch=69, duration=.5, velocity=76))
            joyful = sing_syllable(dict(syllable='light', pitch=69, duration=.5, velocity=76), joyful=True)
        self.assertEqual(len(joyful), len(sung))
        self.assertFalse(np.allclose(joyful, sung))
        self.assertTrue(np.all(np.isfinite(joyful)))
        self.assertLess(np.max(np.abs(joyful)), 1)
        self.assertEqual(len(sung), VOCAL_RATE//2)
        self.assertTrue(np.all(np.isfinite(sung)))
        measured, _ = pw.harvest(np.ascontiguousarray(sung), VOCAL_RATE, f0_floor=300, f0_ceil=600)
        self.assertGreater(np.count_nonzero(measured), 10)
        self.assertAlmostEqual(float(np.median(measured[measured>0])), 440, delta=5)
        self.assertGreater(np.max(np.abs(sung)), .01)
        self.assertLess(np.max(np.abs(sung)), 1)


if __name__ == '__main__':
    unittest.main()
