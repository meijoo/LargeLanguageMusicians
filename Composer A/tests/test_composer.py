import copy
import json
import os
import ssl
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import composer


class ComposerTests(unittest.TestCase):
    def test_failed_draft_reports_stage_timing_and_raw_reply(self):
        events = []
        with self.assertRaisesRegex(ValueError, 'invalid music in draft'):
            composer.compose('A pop song.', bars=32, retries=0, development=False,
                             completion=lambda messages: '{}', on_event=events.append)
        self.assertEqual([event['status'] for event in events],
                         ['request_started', 'response_received', 'validation_failed'])
        self.assertTrue(all(event['phase'] == 'draft' for event in events))
        self.assertEqual(events[1]['raw_response'], '{}')
        self.assertGreaterEqual(events[1]['elapsed_seconds'], 0)
        self.assertIn('title', events[2]['error'])

    def test_expression_is_validated_and_preserved_by_exports(self):
        from music21 import midi

        score = composer.demo_score(1)
        score['bars'][0]['melody'] = [dict(pitches=[pitch], ticks=4) for pitch in (72, 74, 76, 72)]
        melody = score['bars'][0]['melody']
        melody[0]['dynamic'] = 'p'
        melody[1]['accent'] = True
        melody[2]['dynamic'] = 'mf'
        composer.validate_score(score, 1)
        self.assertIn('!p!', composer.to_abc(score))
        self.assertIn('!>!', composer.to_abc(score))
        direct = midi.MidiFile()
        direct.readstr(composer.to_midi(score))
        self.assertEqual([event.velocity for event in direct.tracks[0].events if event.isNoteOn()],
                         [48, 60, 76, 76])
        with tempfile.TemporaryDirectory() as directory:
            composer.export(score, directory, {})
            metadata = json.loads((Path(directory) / 'composition.render.json').read_text())
            self.assertEqual(metadata['voice_note_velocities'][0], [48, 60, 76])
        for field, value in [('dynamic', 'loud'), ('dynamic', []), ('accent', 1)]:
            invalid = copy.deepcopy(score)
            invalid['bars'][0]['melody'][0][field] = value
            with self.assertRaises(ValueError):
                composer.validate_score(invalid, 1)

    def test_meter_validation_and_legacy_scores(self):
        legacy = composer.demo_score(1)
        del legacy['time_signature']
        composer.validate_score(legacy, 1)
        for signature in ['0/4', '33/4', '3/3', '3/32', '3/0', '3/4\nK:G', None]:
            with self.subTest(signature=signature), self.assertRaises(ValueError):
                composer.demo_score(1, signature)
        with self.assertRaisesRegex(ValueError, 'Expected time_signature 3/4'):
            composer.validate_score(legacy, 1, '3/4')
        wrong = composer.demo_score(1, '3/4')
        wrong['bars'][0]['melody'][0]['ticks'] = 16
        with self.assertRaisesRegex(ValueError, 'duration'):
            composer.validate_score(wrong, 1)

    def test_meter_request_and_repair_preserve_requested_meter(self):
        replies = iter([composer.demo_score(1), composer.demo_score(1, '7/8')])
        calls = []
        def completion(messages):
            calls.append(copy.deepcopy(messages))
            return json.dumps(next(replies))
        score, _ = composer.compose('An irregular dance.', bars=1,
                                    time_signature='7/8', completion=completion, development=False)
        self.assertEqual(score['time_signature'], '7/8')
        self.assertIn('14 ticks', calls[0][-1]['content'])
        self.assertIn('Expected time_signature 7/8', calls[1][-1]['content'])

    def test_meter_exports_preserve_bar_lengths_and_midi_time_signature(self):
        for signature in ['2/4', '3/4', '6/8', '7/8', '5/4', '12/8', '1/16']:
            with self.subTest(signature=signature), tempfile.TemporaryDirectory() as tmp:
                score = composer.demo_score(2, signature)
                numerator, denominator, bar_ticks = composer.meter_details(signature)
                composer.validate_score(score, 2, signature)
                for bar in score['bars']:
                    for part in ('melody', 'harmony'):
                        self.assertEqual(sum(event['ticks'] for event in bar[part]), bar_ticks)
                folder = composer.export(score, tmp, {})
                self.assertIn(f'M:{signature}\n', (folder / 'composition.abc').read_text())
                midi = (folder / 'composition.mid').read_bytes()
                self.assertIn(b'\xff\x58\x04' + bytes([numerator, denominator.bit_length() - 1]), midi)
                # Decode both tracks and verify their absolute end times.
                pos = 14
                for _ in range(2):
                    length = int.from_bytes(midi[pos+4:pos+8], 'big')
                    cursor, end, tick = pos + 8, pos + 8 + length, 0
                    while cursor < end:
                        delta = 0
                        while True:
                            byte = midi[cursor]
                            cursor += 1
                            delta = (delta << 7) | (byte & 127)
                            if byte < 128:
                                break
                        tick += delta
                        status = midi[cursor]
                        cursor += 1
                        if status == 255:
                            kind, size = midi[cursor:cursor+2]
                            cursor += 2 + size
                            if kind == 47:
                                self.assertEqual(tick, 2 * bar_ticks * 120)
                        else:
                            cursor += 1 if status & 240 == 192 else 2
                    pos = end
                with wave.open(str(folder / 'composition.wav')) as audio:
                    self.assertAlmostEqual(audio.getnframes() / audio.getframerate(),
                        2 * numerator * 4 / denominator * 60 / score['tempo'] + 2, delta=0.15)

    def test_unc_cli_environment_aliases(self):
        settings = {'OPENAI_API_KEY': 'legacy-key', 'AZURE_OPENAI_API_KEY': 'azure-key',
                    'OPENAI_MODEL': 'legacy-model', 'AZURE_OPENAI_DEPLOYMENT': 'azure-model',
                    'OPENAI_ENDPOINT': 'https://legacy.example',
                    'AZURE_OPENAI_ENDPOINT': 'https://azureaiapi.cloud.unc.edu'}
        with patch.dict(os.environ, settings, clear=True), patch('composer.load_dotenv'), \
             patch('composer.compose', return_value=(composer.demo_score(1), [])) as generate, \
             patch('composer.export', return_value=Path('/tmp')):
            composer.main(['-p', 'piano', '-o', '/tmp', '--bars', '1'])
            self.assertEqual(generate.call_args.args[2:5],
                ('azure-model', 'azure-key', 'https://azureaiapi.cloud.unc.edu/openai/v1'))

    def test_native_macos_tls_fallback_keeps_key_off_arguments(self):
        import urllib.request
        import urllib.error
        error = urllib.error.URLError(ssl.SSLCertVerificationError('untrusted chain'))
        request = urllib.request.Request('https://example.com/responses', data=b'{}',
                                        headers={'Authorization': 'Bearer synthetic-key'})
        with patch('composer.sys.platform', 'darwin'), \
             patch('urllib.request.urlopen', side_effect=error), \
             patch('composer.subprocess.run') as native:
            native.return_value = subprocess.CompletedProcess([], 0, '{"output":[]}\n200', '')
            with composer.open_request(request) as response:
                self.assertEqual(json.load(response), {'output': []})
            self.assertNotIn('synthetic-key', ' '.join(native.call_args.args[0]))
            self.assertIn('synthetic-key', native.call_args.kwargs['input'])
            self.assertNotIn('--insecure', native.call_args.args[0])

    def test_unc_responses_api(self):
        import io
        response = {'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': json.dumps(composer.demo_score(1))}]}]}
        with patch('urllib.request.urlopen') as send:
            send.return_value.__enter__.return_value = io.StringIO(json.dumps(response))
            result = composer.request_completion([{'role': 'user', 'content': 'JSON music'}],
                'openai/course-deployment', 'synthetic-course-key', 'https://azureaiapi.cloud.unc.edu/openai/v1')
            self.assertEqual(json.loads(result), composer.demo_score(1))
            request = send.call_args.args[0]
            self.assertEqual(request.full_url, 'https://azureaiapi.cloud.unc.edu/openai/v1/responses')
            body = json.loads(request.data)
            self.assertEqual(body['model'], 'course-deployment')
            self.assertFalse(body['store'])
            self.assertFalse(body['background'])
            self.assertEqual(body['text']['format']['type'], 'json_object')

    def test_authentication_error_does_not_expose_key(self):
        import io
        import urllib.error
        error = urllib.error.HTTPError('https://example.com', 401, 'Unauthorized', {},
                                       io.BytesIO(b'{"error":{"message":"bad fake-secret"}}'))
        with patch('urllib.request.urlopen', side_effect=error):
            with self.assertRaisesRegex(RuntimeError, 'Authentication rejected') as raised:
                composer.request_completion([], 'test-model', 'fake-secret', 'https://example.com/v1')
        self.assertNotIn('fake-secret', str(raised.exception))

    def test_transient_disconnect_retries_identical_request(self):
        import http.client
        import io
        reply = io.StringIO(json.dumps({'choices': [{'message': {'content': '{"ok":true}'}}]}))
        messages = [{'role': 'user', 'content': 'Keep the existing negotiated plan.'}]
        original = copy.deepcopy(messages)
        with patch('composer.open_request', side_effect=[http.client.RemoteDisconnected('closed'), reply]) as send, \
             patch('composer.time.sleep') as sleep:
            self.assertEqual(composer.request_completion(messages, 'model', 'secret', 'https://example.com/v1'), '{"ok":true}')
        self.assertEqual(send.call_count, 2)
        self.assertIs(send.call_args_list[0].args[0], send.call_args_list[1].args[0])
        self.assertEqual(messages, original)
        sleep.assert_called_once_with(1)

    def test_connection_retries_are_bounded_and_do_not_echo_secrets(self):
        import http.client
        with patch('composer.open_request', side_effect=http.client.RemoteDisconnected('fake-secret')) as send, \
             patch('composer.time.sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError, 'connection failed after 3 attempts') as caught:
                composer.request_completion([], 'model', 'fake-secret', 'https://example.com/v1')
        self.assertEqual(send.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 2])
        self.assertNotIn('fake-secret', str(caught.exception))

    def test_partial_response_retries_without_committing_text(self):
        import http.client
        import io
        class Interrupted(io.StringIO):
            def read(self, *args):
                raise http.client.IncompleteRead(b'{"partial":', 20)
        reply = io.StringIO(json.dumps({'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': '{"ok":true}'}]}]}))
        with patch('composer.open_request', side_effect=[Interrupted(), reply]) as send, patch('composer.time.sleep'):
            result = composer.request_completion([], 'model', 'secret', 'https://example.com/openai/v1')
        self.assertEqual(result, '{"ok":true}')
        self.assertEqual(send.call_count, 2)

    def test_authentication_and_certificate_errors_are_not_retried(self):
        import urllib.error
        failures = [urllib.error.HTTPError('https://example.com', 401, 'Unauthorized', {}, None),
                    urllib.error.URLError(ssl.SSLCertVerificationError('untrusted'))]
        for failure in failures:
            with self.subTest(failure=failure), patch('composer.open_request', side_effect=failure) as send, \
                 patch('composer.time.sleep') as sleep:
                with self.assertRaises(RuntimeError):
                    composer.request_completion([], 'model', 'secret', 'https://example.com/v1')
                self.assertEqual(send.call_count, 1)
                sleep.assert_not_called()

    def test_macos_missing_certificates_uses_system_bundle(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch('composer.sys.platform', 'darwin'), \
             patch('composer.ssl.create_default_context') as create, \
             patch('composer.Path.is_file', return_value=True):
            context = create.return_value
            context.get_ca_certs.return_value = []
            self.assertIs(composer.create_ssl_context(), context)
            context.load_verify_locations.assert_called_once_with(cafile='/etc/ssl/cert.pem')
            context.reset_mock()
            os.environ['SSL_CERT_FILE'] = '/custom/ca.pem'
            composer.create_ssl_context()
            context.load_verify_locations.assert_not_called()

    def test_ssl_context_verifies_certificates_and_hostnames(self):
        context = composer.create_ssl_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_dotenv_values_and_precedence(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            first, second = Path(tmp) / 'first.env', Path(tmp) / 'second.env'
            first.write_text('# settings\nexport OPENAI_API_KEY="fake-key" # comment\nOPENAI_MODEL=first\nUNRELATED=ignored\n')
            second.write_text('OPENAI_API_KEY=other\nOPENAI_MODEL=second\nOPENAI_BASE_URL=https://example.com/v1\n')
            os.environ['OPENAI_MODEL'] = 'exported'
            composer.load_dotenv([first, second])
            self.assertEqual(os.environ['OPENAI_API_KEY'], 'fake-key')
            self.assertEqual(os.environ['OPENAI_MODEL'], 'exported')
            self.assertEqual(os.environ['OPENAI_BASE_URL'], 'https://example.com/v1')
            self.assertNotIn('UNRELATED', os.environ)

    def test_cli_uses_dotenv_key_and_model(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            path = Path(tmp) / '.env'
            path.write_text("OPENAI_API_KEY='fake-key'\nOPENAI_MODEL=dotenv-model\n")
            score = composer.demo_score(1)
            original = composer.load_dotenv
            with patch('composer.load_dotenv', side_effect=lambda: original([path])), \
                 patch('composer.compose', return_value=(score, [])) as generate, \
                 patch('composer.export', return_value=Path(tmp)):
                composer.main(['-p', 'piano', '-o', tmp, '--bars', '1'])
            self.assertEqual(generate.call_args.args[2:4], ('dotenv-model', 'fake-key'))

    def test_single_agent_joint_generation(self):
        calls = []
        def completion(messages):
            calls.append(copy.deepcopy(messages))
            return json.dumps(composer.demo_score(4))
        score, log = composer.compose('gentle piano', bars=4, completion=completion, development=False)
        self.assertEqual(len(calls), 1)
        self.assertEqual([m['role'] for m in calls[0]], ['system', 'user'])
        self.assertIn('melody, harmony', calls[0][0]['content'])
        self.assertEqual(len(log), 3)
        self.assertTrue(all(bar['melody'] and bar['harmony'] for bar in score['bars']))

    def test_repair_stays_in_same_conversation_and_is_bounded(self):
        calls = []
        def completion(messages):
            calls.append(copy.deepcopy(messages))
            return 'bad json' if len(calls) == 1 else json.dumps(composer.demo_score(1))
        composer.compose('piano', bars=1, completion=completion, development=False)
        self.assertEqual(len(calls[1]), 4)
        self.assertEqual(sum(m['role'] == 'system' for m in calls[1]), 1)
        self.assertIn('Validation failed', calls[1][-1]['content'])
        with self.assertRaisesRegex(ValueError, 'after 2 attempts'):
            composer.compose('piano', retries=1, completion=lambda _: '{}', development=False)

    def test_reject_invalid_music(self):
        mutations = [lambda s: s['bars'][0]['melody'][0].update(ticks=15),
                     lambda s: s['bars'][0]['harmony'][0].update(pitches=[]),
                     lambda s: s['bars'][0]['melody'][0].update(pitches=[60, 64]),
                     lambda s: s['bars'][0]['harmony'][0].update(pitches=[48, 48]),
                     lambda s: s.update(tempo=True),
                     lambda s: s.update(title='bad\nK:G'),
                     lambda s: s['bars'][0].update(chord='bad"label'),
                     lambda s: s['bars'][0]['melody'][0].update(pitches=[128]),
                     lambda s: s.update(bars=[])]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                score = composer.demo_score(1)
                mutation(score)
                with self.assertRaises(ValueError):
                    composer.validate_score(score, 1)

    def test_http_request_and_response(self):
        class Response:
            def __enter__(self):
                import io
                return io.StringIO(json.dumps({'choices': [{'message': {'content': '{"ok":true}'}}]}))
            def __exit__(self, *args):
                pass
        with patch('urllib.request.urlopen', return_value=Response()) as mock:
            result = composer.request_completion([{'role': 'user', 'content': 'music'}], 'test-model', 'fake-key', 'https://example.com/v1')
            self.assertEqual(json.loads(result), {'ok': True})
            req = mock.call_args.args[0]
            self.assertEqual(req.full_url, 'https://example.com/v1/chat/completions')
            self.assertEqual(json.loads(req.data)['model'], 'test-model')

    def test_exports_and_midi_event_timing(self):
        score = composer.demo_score(4)
        # Include a rest, a repeated pitch, and an accidental to exercise encoders.
        score['bars'][0]['melody'] = [dict(pitches=[61], ticks=4), dict(pitches=[], ticks=4), dict(pitches=[61], ticks=8)]
        with tempfile.TemporaryDirectory() as tmp:
            folder = composer.export(score, tmp, {'mode': 'test'})
            self.assertEqual(json.loads((folder / 'composition.json').read_text()), score)
            abc = (folder / 'composition.abc').read_text()
            self.assertIn('^C4 z4 ^C8', abc)
            self.assertIn('[=C,=E,=G,]16', abc)
            with wave.open(str(folder / 'composition.wav')) as audio:
                self.assertEqual(audio.getnchannels(), 2)
                self.assertEqual(audio.getsampwidth(), 2)
                self.assertAlmostEqual(audio.getnframes() / audio.getframerate(), 4 * 4 * 60 / score['tempo'] + 2, delta=0.15)
                self.assertTrue(any(audio.readframes(audio.getnframes())))
            data = (folder / 'composition.mid').read_bytes()
            self.assertEqual(struct.unpack('>4sIHHH', data[:14]), (b'MThd', 6, 1, 2, 480))
            pos = 14
            for channel in range(2):
                self.assertEqual(data[pos:pos+4], b'MTrk')
                size = int.from_bytes(data[pos+4:pos+8], 'big')
                end = pos + 8 + size
                cursor, time, active, notes = pos + 8, 0, set(), 0
                while cursor < end:
                    delta = 0
                    while True:
                        byte = data[cursor]
                        cursor += 1
                        delta = (delta << 7) | (byte & 127)
                        if byte < 128:
                            break
                    time += delta
                    status = data[cursor]
                    cursor += 1
                    if status == 255:
                        kind, length = data[cursor:cursor+2]
                        cursor += 2 + length
                        if kind == 47:
                            self.assertFalse(active)
                            self.assertEqual(time, 4 * 4 * 480)
                    elif status & 240 == 192:
                        cursor += 1
                    elif status & 240 == 176:
                        cursor += 2
                    else:
                        pitch, velocity = data[cursor:cursor+2]
                        cursor += 2
                        self.assertEqual(status & 15, channel)
                        if status & 240 == 144:
                            self.assertNotIn(pitch, active)
                            active.add(pitch)
                            notes += 1
                        else:
                            self.assertIn(pitch, active)
                            active.remove(pitch)
                self.assertGreater(notes, 0)
                pos = end
            self.assertEqual(pos, len(data))

    def test_cli_from_another_directory(self):
        script = Path(composer.__file__).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable, str(script), '-p', 'piano', '-o', 'output', '--bars', '2', '--demo'], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(list((Path(tmp) / 'output' / 'A_1').iterdir())), 6)

    def test_missing_key_fails_clearly(self):
        with self.assertRaisesRegex(ValueError, 'OPENAI_API_KEY'):
            composer.compose('piano', api_key=None, development=False)


if __name__ == '__main__':
    unittest.main()
