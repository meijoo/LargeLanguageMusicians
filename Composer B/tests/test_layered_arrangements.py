"""End-to-end instrument layers and drum-kit playback, without model requests."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

import numpy as np
from music21 import midi

from composer_a import composer
from composer_b.agent import ComposerResponse
from composer_b.render_audio import _prepare_voices, render_abc_to_wav


def layered_score():
    score = composer.demo_score(2)
    score['melody_program'] = 56
    score['harmony_program'] = 48
    score['layers'] = [
        dict(name='Drums', program=0, percussion=True, bars=[
            [dict(pitches=[36, 42], ticks=4), dict(pitches=[38, 42], ticks=4),
             dict(pitches=[36, 42], ticks=4), dict(pitches=[38, 46], ticks=4)],
            [dict(pitches=[], ticks=8), dict(pitches=[45], ticks=2),
             dict(pitches=[47], ticks=2), dict(pitches=[38, 49], ticks=4)]]),
        dict(name='Bass', program=33, percussion=False, bars=[
            [dict(pitches=[36], ticks=8), dict(pitches=[43], ticks=8)],
            [dict(pitches=[33], ticks=16)]]),
        dict(name='Countermelody', program=73, percussion=False, bars=[
            [dict(pitches=[], ticks=16)], [dict(pitches=[76], ticks=8), dict(pitches=[79], ticks=8)]])]
    return score


def read_tracks(path):
    mf = midi.MidiFile()
    mf.readstr(path.read_bytes())
    return [[(event.channel, event.pitch) for event in track.events if event.isNoteOn()]
            for track in mf.tracks if any(event.isNoteOn() for event in track.events)]


class LayeredArrangementTests(unittest.TestCase):
    def test_full_arrangement_validates_and_preserves_drum_keys_in_both_midi_encoders(self):
        score = layered_score()
        composer.validate_score(score, 2)
        abc = composer.to_abc(score)
        ComposerResponse.from_json(json.dumps(dict(message='Layered test.', plan=['Use bass and drums.'],
                                                   abc=abc, accepts_peer_plan=False)))
        with TemporaryDirectory() as directory:
            folder = composer.export(score, Path(directory) / 'a', {})
            source = Path(directory) / 'b.abc'
            source.write_text(abc)
            render_abc_to_wav(source)
            for path in [folder / 'composition.mid', source.with_suffix('.mid')]:
                tracks = read_tracks(path)
                self.assertEqual(len(tracks), 5)
                self.assertEqual(tracks[2], [(10, pitch) for bar in score['layers'][0]['bars']
                                             for event in bar for pitch in event['pitches']])
                self.assertTrue(all(channel != 10 for index, track in enumerate(tracks)
                                    if index != 2 for channel, _ in track))
            metadata = json.loads((folder / 'composition.render.json').read_text())
            self.assertEqual(metadata['voice_midi_channels'], [1, 2, 10, 3, 4])
            self.assertEqual(metadata['voice_midi_programs'], [56, 48, 0, 33, 73])
            self.assertEqual(len(set(metadata['voice_duration_quarter_beats'])), 1)
            with wave.open(str(folder / 'composition.wav')) as audio:
                self.assertEqual((audio.getnchannels(), audio.getframerate()), (2, 44100))
                samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype='<i2')
                self.assertGreater(int(np.max(np.abs(samples.astype(np.int32)))), 100)

    def test_sampled_audio_changes_with_instrument_selection(self):
        score = composer.demo_score(1)
        with TemporaryDirectory() as directory:
            piano = Path(directory) / 'piano.wav'
            flute = Path(directory) / 'flute.wav'
            composer.write_wav(score, piano)
            score['melody_program'] = score['harmony_program'] = 73
            composer.write_wav(score, flute)
            self.assertNotEqual(piano.read_bytes(), flute.read_bytes())
            self.assertIn('TinySoundFont', json.loads(flute.with_suffix('.render.json').read_text())['renderer'])

    def test_rejects_invalid_layer_timing_keys_and_duplicate_drum_kits(self):
        for damage in [
            lambda s: s['layers'][0]['bars'][0][0].update(ticks=3),
            lambda s: s['layers'][0]['bars'][0][0].update(pitches=[20]),
            lambda s: s['layers'][0].update(program=40),
            lambda s: s['layers'].append(copy.deepcopy(s['layers'][0])),
            lambda s: s['layers'][1].update(bars=[]),
            lambda s: s['layers'][1].update(name='Unsafe"name'),
        ]:
            score = layered_score()
            damage(score)
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                composer.validate_score(score, 2)

    def test_rejects_conflicting_drum_channels_and_kits(self):
        abc = composer.to_abc(layered_score())
        with self.assertRaisesRegex(ValueError, 'one percussion voice'):
            _prepare_voices(abc + '\nV:extra\n%%MIDI program 0\n%%MIDI channel 10\n=C,16 | =C,16 |]')
        with self.assertRaisesRegex(ValueError, 'standard GM drum kit'):
            _prepare_voices(abc.replace('%%MIDI program 0\n%%MIDI channel 10',
                                       '%%MIDI program 40\n%%MIDI channel 10'))


if __name__ == '__main__':
    unittest.main()
