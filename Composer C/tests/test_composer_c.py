"""Offline provider/configuration tests. Never make real API requests."""
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import urllib.error


SCRIPT = Path(__file__).resolve().parents[1] / 'composer.py'
spec = importlib.util.spec_from_file_location('composer_c_standalone', SCRIPT)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
AUDIO = b'ID3' + b'\x00' * 200

DETAILS = {
    'composition_plan': {'sections': [
        {'section_name': 'Verse 1', 'lines': ['Snow is falling softly', 'Lights are shining bright']},
        {'section_name': 'Chorus', 'lines': ['Sing together tonight']},
        {'section_name': 'Chorus', 'lines': ['Sing together tonight']}]},
    'song_metadata': {'title': 'Winter Lights'},
}


def detailed_response(audio=AUDIO, details=None, reverse=False):
    details = DETAILS if details is None else details
    parts = [b'Content-Type: application/json\r\n\r\n' + json.dumps(details).encode(),
             b'Content-Type: audio/mpeg\r\nContent-Disposition: attachment; filename="song.mp3"\r\n\r\n' + audio]
    if reverse:
        parts.reverse()
    body = b''.join(b'--test-boundary\r\n' + part + b'\r\n' for part in parts) + b'--test-boundary--\r\n'
    response = io.BytesIO(body)
    response.headers = {'Content-Type': 'multipart/mixed; boundary="test-boundary"'}
    return response


class ComposerCTests(unittest.TestCase):
    def test_shared_env_reads_only_own_keys_and_preserves_exports(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {'ELEVENLABS_API_KEY': 'exported'}, clear=True):
            env = Path(directory) / '.env'
            env.write_text('OPENAI_API_KEY=unc-key\nELEVENLABS_API_KEY=file-key\n'
                           'export COMPOSER_C_MODEL="music_v2" # comment\n')
            c.load_env(env)
            self.assertEqual(os.environ['ELEVENLABS_API_KEY'], 'exported')
            self.assertEqual(os.environ['COMPOSER_C_MODEL'], 'music_v2')
            self.assertNotIn('OPENAI_API_KEY', os.environ)

    def test_streams_mp3_with_vocal_request_and_optional_duration(self):
        with TemporaryDirectory() as directory, patch.object(c.urllib.request, 'urlopen', return_value=detailed_response()) as send:
            path = Path(directory) / 'song.mp3'
            c.generate_audio('A joyful Christmas pop song.', path, api_key='test-secret', seconds=60)
            self.assertEqual(path.read_bytes(), AUDIO)
            self.assertFalse(path.with_suffix('.mp3.part').exists())
            request = send.call_args.args[0]
            self.assertTrue(request.full_url.startswith('https://api.elevenlabs.io/v1/music/detailed?'))
            body = json.loads(request.data)
            self.assertEqual(body['music_length_ms'], 60000)
            self.assertFalse(body['force_instrumental'])
            self.assertIn('SUNG lyrics', body['prompt'])
            self.assertNotIn('test-secret', request.data.decode())
            self.assertEqual(send.call_args.kwargs['timeout'], 900)

    def test_omitted_duration_leaves_choice_to_model(self):
        with TemporaryDirectory() as directory, patch.object(c.urllib.request, 'urlopen', return_value=detailed_response()) as send:
            c.generate_audio('A folk song.', Path(directory) / 'song.mp3', api_key='key')
            self.assertNotIn('music_length_ms', json.loads(send.call_args.args[0].data))

    def test_numbered_results_and_metadata_never_include_key(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {'ELEVENLABS_API_KEY': 'private-secret'}, clear=True), \
             patch.object(c, 'load_env'), patch.object(c.urllib.request, 'urlopen', side_effect=lambda *a, **kw: detailed_response()):
            first = c.run('First song', output_dir=directory)
            second = c.run('Second song', output_dir=directory)
            self.assertEqual((first.name, second.name), ('C_1', 'C_2'))
            self.assertEqual({p.name for p in first.iterdir()}, {'song.mp3', 'song.json', 'prompt.txt', 'lyrics.txt', 'song_details.json'})
            text = (first / 'song.json').read_text()
            self.assertNotIn('private-secret', text)
            self.assertEqual(json.loads(text)['status'], 'complete')
            self.assertEqual((first / 'prompt.txt').read_text(), 'First song\n')
            lyrics = (first / 'lyrics.txt').read_text()
            self.assertIn('Winter Lights', lyrics)
            self.assertIn('[Verse 1]\nSnow is falling softly', lyrics)
            self.assertEqual(lyrics.count('Sing together tonight'), 2)
            self.assertEqual(json.loads(text)['lyrics_status'], 'available')

    def test_missing_key_fails_without_creating_results_or_calling_api(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True), \
             patch.object(c, 'load_env'), patch.object(c.urllib.request, 'urlopen') as send:
            destination = Path(directory) / 'results'
            with self.assertRaisesRegex(ValueError, 'ELEVENLABS_API_KEY'):
                c.run('A song.', output_dir=destination)
            self.assertFalse(destination.exists())
            send.assert_not_called()

    def test_provider_errors_are_sanitized_and_not_retried(self):
        error = urllib.error.HTTPError(c.API_URL, 401, 'bad private-secret', {}, io.BytesIO(b'private-secret'))
        with TemporaryDirectory() as directory, patch.dict(os.environ, {'ELEVENLABS_API_KEY': 'private-secret'}, clear=True), \
             patch.object(c, 'load_env'), patch.object(c.urllib.request, 'urlopen', side_effect=error) as send:
            with self.assertRaisesRegex(RuntimeError, 'rejected the key') as caught:
                c.run('A song.', output_dir=directory)
            self.assertNotIn('private-secret', str(caught.exception))
            self.assertEqual(send.call_count, 1)
            folder = Path(directory) / 'C_1'
            self.assertEqual(json.loads((folder / 'song.json').read_text())['status'], 'failed')
            self.assertFalse((folder / 'song.mp3').exists())

    def test_interrupted_stream_is_not_published(self):
        class Interrupted(io.BytesIO):
            headers = {"Content-Type": "multipart/mixed; boundary=test-boundary"}
            reads = 0
            def read(self, size=-1):
                self.reads += 1
                if self.reads == 1:
                    return AUDIO
                raise http.client.IncompleteRead(b'partial', 500)
        with TemporaryDirectory() as directory, patch.object(c.urllib.request, 'urlopen', return_value=Interrupted()) as send:
            path = Path(directory) / 'song.mp3'
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                c.generate_audio('A song.', path, api_key='key')
            self.assertFalse(path.exists())
            self.assertFalse(path.with_suffix('.mp3.part').exists())
            self.assertEqual(send.call_count, 1)

    def test_json_error_body_cannot_be_saved_as_mp3(self):
        with TemporaryDirectory() as directory, patch.object(c.urllib.request, 'urlopen', return_value=detailed_response(audio=b'{"error":"failed"}')):
            path = Path(directory) / 'song.mp3'
            with self.assertRaisesRegex(RuntimeError, 'MP3'):
                c.generate_audio('A song.', path, api_key='key')
            self.assertFalse(path.exists())
            self.assertFalse(path.with_suffix('.mp3.part').exists())

    def test_invalid_inputs_fail_before_network(self):
        with TemporaryDirectory() as directory, patch.object(c.urllib.request, 'urlopen') as send:
            for kwargs in [dict(prompt=''), dict(prompt='x' * 4100), dict(seconds=2), dict(seconds=601), dict(model='chat-model'), dict(timeout=0)]:
                settings = dict(prompt='A song.', path=Path(directory) / 'song.mp3', api_key='key')
                settings.update(kwargs)
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    c.generate_audio(**settings)
            send.assert_not_called()

    def test_v2_chunk_lyrics_preserve_order_and_unicode(self):
        details = {'composition_plan': {'chunks': [
            {'text': '[Intro]'}, {'text': '[Verse]\nLumière dans la nuit'},
            {'text': '[Chorus]\nWe sing tonight'}]}}
        self.assertEqual(c.lyrics_text(details), '[Intro]\n\n[Verse]\nLumière dans la nuit\n\n[Chorus]\nWe sing tonight\n')

    def test_multipart_can_return_audio_before_metadata(self):
        audio, details = c.read_detailed_response(detailed_response(reverse=True))
        self.assertEqual(audio, AUDIO)
        self.assertEqual(details, DETAILS)

    def test_missing_lyrics_preserves_song_and_reports_unavailability(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {'ELEVENLABS_API_KEY': 'key'}, clear=True), \
             patch.object(c, 'load_env'), patch.object(c.urllib.request, 'urlopen', return_value=detailed_response(details={'composition_plan': {'chunks': [{'text': '[Instrumental]'}]}})):
            folder = c.run('A song.', output_dir=directory)
            self.assertEqual((folder / 'song.mp3').read_bytes(), AUDIO)
            self.assertIn('did not supply lyrics', (folder / 'lyrics.txt').read_text())
            self.assertEqual(json.loads((folder / 'song.json').read_text())['lyrics_status'], 'unavailable')

    def test_truncated_multipart_does_not_publish_audio(self):
        response = detailed_response()
        truncated = io.BytesIO(response.getvalue().replace(b'--test-boundary--\r\n', b''))
        truncated.headers = response.headers
        with TemporaryDirectory() as directory, patch.object(c.urllib.request, 'urlopen', return_value=truncated):
            path = Path(directory) / 'song.mp3'
            with self.assertRaisesRegex(RuntimeError, 'incomplete'):
                c.generate_audio('A song.', path, api_key='key')
            self.assertFalse(path.exists())

    def test_invalid_metadata_does_not_publish_audio(self):
        response = detailed_response()
        broken = io.BytesIO(response.getvalue().replace(json.dumps(DETAILS).encode(), b'{invalid json}'))
        broken.headers = response.headers
        with TemporaryDirectory() as directory, patch.object(c.urllib.request, 'urlopen', return_value=broken):
            path = Path(directory) / 'song.mp3'
            with self.assertRaisesRegex(RuntimeError, 'malformed song details'):
                c.generate_audio('A song.', path, api_key='key')
            self.assertFalse(path.exists())

    def test_bad_prompt_reason_and_provider_suggestion_are_shown_and_saved(self):
        body = {'detail': {'status': 'bad_prompt', 'message': 'Prompt rejected: private-secret',
                           'data': {'prompt_suggestion': 'A playful pop song about an overbooked actor.'}},
                'debug_headers': {'key': 'private-secret'}}
        error = urllib.error.HTTPError(c.API_URL, 400, 'Bad Request', {}, io.BytesIO(json.dumps(body).encode()))
        with TemporaryDirectory() as directory, patch.dict(os.environ, {'ELEVENLABS_API_KEY': 'private-secret'}, clear=True), \
             patch.object(c, 'load_env'), patch.object(c.urllib.request, 'urlopen', side_effect=error) as send:
            with self.assertRaisesRegex(RuntimeError, 'bad_prompt') as caught:
                c.run('A song about an actor.', output_dir=directory)
            self.assertIn('Provider prompt suggestion:', str(caught.exception))
            self.assertNotIn('private-secret', str(caught.exception))
            self.assertNotIn('debug_headers', str(caught.exception))
            metadata = (Path(directory) / 'C_1' / 'song.json').read_text()
            self.assertIn('bad_prompt', metadata)
            self.assertNotIn('private-secret', metadata)
            self.assertEqual(send.call_count, 1)

    def test_400_can_report_request_settings_instead_of_assuming_moderation(self):
        body = {'detail': {'status': 'invalid_model', 'message': 'Model not available.'}}
        error = urllib.error.HTTPError(c.API_URL, 400, 'Bad Request', {}, io.BytesIO(json.dumps(body).encode()))
        text = c.error_message(error)
        self.assertIn('invalid_model', text)
        self.assertIn('Model not available.', text)

    def test_non_json_provider_error_stays_generic(self):
        error = urllib.error.HTTPError(c.API_URL, 400, 'Bad Request', {}, io.BytesIO(b'<html>private-secret</html>'))
        self.assertEqual(c.error_message(error), 'ElevenLabs Music request failed (HTTP 400).')


if __name__ == '__main__':
    unittest.main()
