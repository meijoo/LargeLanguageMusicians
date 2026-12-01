"""Offline checks for independent designers and exactly three performances."""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from composer_c import negotiate as n
from composer_c.tests.test_composer_c import detailed_response, AUDIO


def proposal(title='Night Lights', accepts=False):
    return dict(message='Acoustic verses build to an energetic chorus.',
        brief=dict(title=title, genre='pop', tempo_bpm=140, key='C major', mood='joyful',
            vocal_style='expressive singing', instruments=['guitar', 'bass', 'drums'],
            language='English', lyric_theme='Coming home for the holidays'),
        composition_plan=dict(chunks=[dict(text='[Verse]\nSnow is falling on the street', duration_ms=15000,
            positive_styles=['pop', '140 BPM', 'C major', 'English singing'], negative_styles=[], context_adherence='high'),
            dict(text='[Chorus]\nShine together through the night', duration_ms=15000,
            positive_styles=['energetic sung chorus'], negative_styles=[], context_adherence='high')]),
        accepts_peer_plan=accepts)


class NegotiationTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'OPENAI_API_KEY': 'unc-private-secret', 'OPENAI_MODEL': 'course-deployment',
            'OPENAI_ENDPOINT': 'https://unc.example', 'ELEVENLABS_API_KEY': 'music-private-secret'}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        loader = patch.object(n.music, 'load_env')
        loader.start()
        self.addCleanup(loader.stop)

    def test_agreement_generates_three_exact_plans_and_isolated_initial_drafts(self):
        first, second = proposal('First draft'), proposal('Second draft')
        first['composition_plan']['chunks'][0]['text'] = '[Verse]\nFirst original lyrics'
        accepted = deepcopy(second)
        accepted['accepts_peer_plan'] = True
        replies, conversations = iter([first, second, accepted, accepted]), []
        def complete(messages):
            conversations.append(deepcopy(messages))
            return json.dumps(next(replies))
        with TemporaryDirectory() as directory, patch.object(n.music.urllib.request, 'urlopen', side_effect=lambda *a, **kw: detailed_response()) as send:
            folder = n.run('A holiday song.', preferences_1=['Acoustic verses'], preferences_2=['Energetic drums'], output_dir=directory, completion=complete)
            self.assertEqual(send.call_count, 3)
            bodies = [json.loads(call.args[0].data) for call in send.call_args_list]
            self.assertEqual([b['composition_plan'] for b in bodies], [first['composition_plan'], second['composition_plan'], accepted['composition_plan']])
            for body in bodies:
                self.assertFalse({'prompt', 'music_length_ms', 'force_instrumental'} & body.keys())
                self.assertEqual(body['model_id'], 'music_v2_5')
            for label in ('initial_1', 'initial_2', 'final'):
                self.assertEqual((folder / label / 'song.mp3').read_bytes(), AUDIO)
                self.assertTrue((folder / label / 'planned_lyrics.txt').exists())
                self.assertTrue((folder / label / 'lyrics.txt').exists())
            self.assertEqual(len(conversations), 4)
            self.assertEqual([len(c) for c in conversations[:2]], [2, 2])
            for c in conversations[:2]: self.assertIsNone(json.loads(c[-1]['content'])['peer_proposal'])
            self.assertNotIn('First original lyrics', json.dumps(conversations[1]))
            self.assertEqual(json.loads(conversations[0][-1]['content'])['own_preferences'], ['Acoustic verses'])
            self.assertEqual(json.loads(conversations[1][-1]['content'])['own_preferences'], ['Energetic drums'])
            log = (folder / 'negotiation.json').read_text()
            self.assertNotIn('unc-private-secret', log)
            self.assertNotIn('music-private-secret', log)
            self.assertEqual(json.loads(log)['status'], 'complete')
            self.assertEqual(json.loads((folder / 'agreed_brief.json').read_text()), accepted['brief'])

    def test_no_agreement_keeps_two_initial_recordings_and_makes_no_final_request(self):
        with TemporaryDirectory() as directory, patch.object(n.music.urllib.request, 'urlopen', side_effect=lambda *a, **kw: detailed_response()) as send:
            with self.assertRaises(n.NoAgreementError):
                n.run('A song.', output_dir=directory, completion=lambda _: json.dumps(proposal()))
            folder = Path(directory) / 'CC_1'
            self.assertEqual(send.call_count, 2)
            self.assertFalse((folder / 'final').exists())
            log = json.loads((folder / 'negotiation.json').read_text())
            self.assertEqual(log['status'], 'no_agreement')
            self.assertEqual(len(log['exchanges']), 8)
            self.assertTrue((folder / 'initial_1' / 'song.mp3').exists())
            self.assertTrue((folder / 'initial_2' / 'song.mp3').exists())

    def test_accepting_changed_lyrics_or_brief_is_not_valid_consent(self):
        peer = proposal()
        for mutate in [lambda d: d['brief'].update(tempo_bpm=90),
                       lambda d: d['composition_plan']['chunks'][0].update(text='[Verse]\nChanged words')]:
            changed = deepcopy(peer)
            changed['accepts_peer_plan'] = True
            mutate(changed)
            with self.assertRaisesRegex(ValueError, 'EXACT peer'):
                n.validate_proposal(json.dumps(changed), 30, peer)
        with self.assertRaisesRegex(ValueError, 'absent peer'):
            n.validate_proposal(json.dumps(proposal(accepts=True)), 30)

    def test_repairs_are_bounded_and_do_not_contact_music_api(self):
        agent = n.SongAgent('One', [], [], lambda _: '{}')
        with patch.object(n.music.urllib.request, 'urlopen') as send, self.assertRaisesRegex(RuntimeError, 'exhausted'):
            agent.request('A song.', 30)
        send.assert_not_called()
        self.assertEqual(agent.requests[0]['model_calls'], 3)
        self.assertEqual(len(agent.history), 1)

    def test_plan_only_needs_no_music_key_and_makes_no_audio_requests(self):
        del os.environ['ELEVENLABS_API_KEY']
        replies = iter([proposal(), proposal(), proposal(accepts=True), proposal(accepts=True)])
        with TemporaryDirectory() as directory, patch.object(n.music.urllib.request, 'urlopen') as send:
            folder = n.run('A song.', output_dir=directory, plan_only=True, completion=lambda _: json.dumps(next(replies)))
            send.assert_not_called()
            self.assertTrue((folder / 'final' / 'composition_plan.json').exists())
            self.assertFalse((folder / 'final' / 'song.mp3').exists())
            self.assertEqual(json.loads((folder / 'negotiation.json').read_text())['status'], 'planned')

    def test_audio_failure_is_not_retried_and_keeps_completed_recording(self):
        replies = iter([proposal('First'), proposal('Second')])
        with TemporaryDirectory() as directory, patch.object(n.music.urllib.request, 'urlopen', side_effect=[detailed_response(), ConnectionResetError('closed')]) as send:
            with self.assertRaisesRegex(RuntimeError, 'Saved session'):
                n.run('A song.', output_dir=directory, completion=lambda _: json.dumps(next(replies)))
            self.assertEqual(send.call_count, 2)
            folder = Path(directory) / 'CC_1'
            self.assertTrue((folder / 'initial_1' / 'song.mp3').exists())
            self.assertTrue((folder / 'initial_2' / 'composition_plan.json').exists())
            self.assertFalse((folder / 'initial_2' / 'song.mp3').exists())

    def test_unc_adapter_uses_responses_without_leaking_keys(self):
        reply = {'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(proposal())}]}]}
        with patch.object(n.urllib.request, 'urlopen', return_value=io.StringIO(json.dumps(reply))) as send:
            text = n.language_completion([{'role': 'user', 'content': 'Propose a song.'}], n.language_config())
        self.assertEqual(json.loads(text), proposal())
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, 'https://unc.example/openai/v1/responses')
        body = json.loads(request.data)
        self.assertEqual(body['model'], 'course-deployment')
        self.assertFalse(body['store'])
        self.assertNotIn('music-private-secret', str(request.headers))
        self.assertNotIn('unc-private-secret', str(body))

    def test_invalid_timings_and_models_fail_before_music_request(self):
        invalid = deepcopy(proposal()['composition_plan'])
        invalid['chunks'][0]['duration_ms'] = 14000
        with TemporaryDirectory() as directory, patch.object(n.music.urllib.request, 'urlopen') as send:
            with self.assertRaisesRegex(ValueError, 'sum'):
                n.music.generate_audio('A song.', Path(directory) / 'song.mp3', api_key='key', seconds=30, composition_plan=invalid)
            with self.assertRaisesRegex(ValueError, 'require'):
                n.music.generate_audio('A song.', Path(directory) / 'song.mp3', api_key='key', model='music_v1', composition_plan=proposal()['composition_plan'])
            send.assert_not_called()

    def test_final_failure_keeps_agreement_and_never_retries_generation(self):
        replies = iter([proposal(), proposal(), proposal(accepts=True), proposal(accepts=True)])
        with TemporaryDirectory() as directory, patch.object(n.music.urllib.request, 'urlopen',
                side_effect=[detailed_response(), detailed_response(), ConnectionResetError('closed')]) as send:
            with self.assertRaisesRegex(RuntimeError, 'Saved session'):
                n.run('A song.', output_dir=directory, completion=lambda _: json.dumps(next(replies)))
            self.assertEqual(send.call_count, 3)
            folder = Path(directory) / 'CC_1'
            self.assertTrue((folder / 'agreed_composition_plan.json').exists())
            self.assertTrue((folder / 'initial_1' / 'song.mp3').exists())
            self.assertTrue((folder / 'initial_2' / 'song.mp3').exists())
            self.assertFalse((folder / 'final' / 'song.mp3').exists())

    def test_azure_aliases_and_explicit_model_override(self):
        with patch.dict(os.environ, {'AZURE_OPENAI_API_KEY': 'alias-secret',
                'AZURE_OPENAI_DEPLOYMENT': 'alias-model', 'AZURE_OPENAI_ENDPOINT': 'https://azure.example/openai/v1/'}):
            config = n.language_config('explicit-model')
            self.assertEqual(config['key'], 'alias-secret')
            self.assertEqual(config['model'], 'explicit-model')
            self.assertEqual(config['base'], 'https://azure.example/openai/v1')


if __name__ == '__main__':
    unittest.main()
