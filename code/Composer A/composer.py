"""One composer creates complete, layered scores with sampled-instrument audio."""
import argparse
from copy import deepcopy
import http.client
import json
import io
import os
import re
from pathlib import Path
import shlex
import ssl
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from composition_results import reserve_result
from composition_development import MUSICAL_BRIEF, REVIEW_BRIEF, plan_music, instrument_pan
from composition_sections import instrumental_score


def load_dotenv(paths=None):
    """Load supported settings without executing shell code or replacing exports."""
    if paths is None:
        script_dir = Path(__file__).resolve().parent
        paths = [Path.cwd() / '.env', script_dir / '.env', script_dir.parent / '.env']
    supported = {'OPENAI_API_KEY', 'OPENAI_MODEL', 'OPENAI_BASE_URL', 'OPENAI_ENDPOINT',
                 'AZURE_OPENAI_API_KEY', 'AZURE_OPENAI_DEPLOYMENT', 'AZURE_OPENAI_ENDPOINT',
                 'COMPOSER_SOUNDFONT'}
    for path in dict.fromkeys(Path(p).resolve() for p in paths):
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
            line = line.strip()
            if line.startswith('export '):
                line = line[7:].lstrip()
            name, separator, value = line.partition('=')
            name = name.strip()
            if not separator or name not in supported or name in os.environ:
                continue
            try:
                parts = shlex.split(value, comments=True, posix=True)
            except ValueError:
                raise ValueError(f'Invalid quoting in {path.name} at line {number}') from None
            os.environ[name] = ' '.join(parts)


SYSTEM_PROMPT = """You are one expert composer responsible for the ENTIRE composition:
melody, harmony, phrasing, instrumentation, and self-review. Do not delegate.
Compose melody and harmony together, with coherent motifs, varied rhythms, smooth
voice leading, chord tones on strong beats, and a convincing final cadence.
Follow the user's musical description. Return ONLY a JSON object with this schema:
{"title":"...","key":"C major","time_signature":"4/4","tempo":100,"melody_program":0,
"harmony_program":0,"bars":[{"chord":"C","melody":[{"pitches":[60],"ticks":4}],
"harmony":[{"pitches":[48,52,55],"ticks":16}]}]}
Use the requested time_signature throughout. One tick is a sixteenth note.
Each part in EACH bar must total numerator * 16 / denominator ticks
(for example: 4/4 = 16, 3/4 = 12, 6/8 = 12, 7/8 = 14).
Melody events have one MIDI pitch or [] for rests. Harmony
events have 1-6 distinct simultaneous MIDI pitches or [] for rests; use single
notes for arpeggiated accompaniment as well as chords. Pitches are
integers 21-108, ticks positive integers no larger than a bar. Melody and harmony
may rest for entire bars for intros, breaks and entrances; each must sound somewhere
in the song. All bars, including silent ones, must fill the meter. Choose actual
sounding harmony notes, not just chord labels. Programs are
General MIDI integers 0-127. Tempo is an integer 40-240. Key is descriptive;
all MIDI pitches are absolute, including accidentals. Review all bars yourself
before responding. Use exactly the requested number of bars. No markdown.
For a full arrangement, add a top-level "layers" list with up to four extra
instrument parts in addition to melody and harmony. Each layer has this schema:
{"name":"Bass","program":33,"percussion":false,"bars":[[{"pitches":[36],"ticks":16}]]}.
Each layer has exactly the same number of bars as the main score; every bar is
a list of events totaling the required bar ticks. Each event has 0-6 pitches;
[] is a rest. Pitched layers use MIDI notes 21-108 and programs 0-127.
Use at most one percussion layer: percussion=true, program=0, pitches are GM
drum keys 35-81 (36 kick, 38 snare, 42 closed hi-hat, 46 open hi-hat,
49 crash, 45/47 toms). Simultaneous drum hits are a pitches list, not new voices.
Include a distinct bass line, a genre-appropriate percussion groove and an
additional instrumental color or countermelody for full-band, cinematic or beat
driven prompts, unless the user requests a solo, sparse or percussion-free piece.
Develop syncopation, rhythmic variation, contrasting sections, drum fills and
changes in texture rather than repeating identical blocks for the whole song.
Layers can rest for entire bars to create entrances and breakdowns, but each
layer must sound somewhere. Keep the arrangement coherent and playable.
Do not add layers that contradict the user's instrumentation requests."""

SYSTEM_PROMPT += """\nFor expressive playback, any event may also include optional
\"dynamic\":\"p\" (ppp, pp, p, mp, mf, f, ff, fff) and \"accent\":true.
A dynamic persists within that instrument until the next marking; an accent
applies only to that event. Write section dynamics and phrase accents when requested."""

SYSTEM_PROMPT += '\nGenerate instrumental music only. Never include a lyrics field or sung words.'


EXPRESSION_VELOCITIES = dict(ppp=24, pp=36, p=48, mp=60, mf=76, f=92, ff=108, fff=120)
SYSTEM_PROMPT += '\n' + MUSICAL_BRIEF
SYSTEM_PROMPT += '\nEvents may include "articulation":"staccato" for short, detached attacks; omit for normal sustain.'


def validate_expression(event):
    if not isinstance(event, dict):
        return  # The surrounding event validator supplies the diagnostic.
    if 'articulation' in event and event['articulation'] != 'staccato':
        raise ValueError('articulation must be staccato when provided')
    if 'dynamic' in event and (not isinstance(event['dynamic'], str)
                               or event['dynamic'] not in EXPRESSION_VELOCITIES):
        raise ValueError('Event dynamic must be ppp, pp, p, mp, mf, f, ff, or fff')
    if 'accent' in event and type(event['accent']) is not bool:
        raise ValueError('Event accent must be boolean')


def meter_details(time_signature):
    """Return numerator, denominator, and sixteenth-note ticks in one bar."""
    if not isinstance(time_signature, str) or not re.fullmatch(r'[1-9][0-9]?/(?:1|2|4|8|16)', time_signature):
        raise ValueError('Time signature must be N/D with N from 1-32 and D one of 1, 2, 4, 8, 16')
    numerator, denominator = map(int, time_signature.split('/'))
    if numerator > 32:
        raise ValueError('Time signature numerator must be from 1-32')
    return numerator, denominator, numerator * 16 // denominator


def validate_score(score, bars, time_signature=None, *, allow_silent_parts=False):
    if not isinstance(score, dict):
        raise ValueError('Composition must be a JSON object')
    actual_meter = score.get('time_signature', '4/4')  # Older scores use 4/4.
    _, _, bar_ticks = meter_details(actual_meter)
    if time_signature is not None:
        meter_details(time_signature)
        if actual_meter != time_signature:
            raise ValueError(f'Expected time_signature {time_signature}, got {actual_meter}')
    for field in ('title', 'key'):
        value = score.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > 200 or any(ord(c) < 32 for c in value):
            raise ValueError(f'{field} must be a nonempty single line (at most 200 characters)')
    for field, low, high in [('tempo', 40, 240), ('melody_program', 0, 127), ('harmony_program', 0, 127)]:
        if type(score.get(field)) is not int or not low <= score[field] <= high:
            raise ValueError(f'{field} must be an integer from {low} to {high}')
    if not isinstance(score.get('bars'), list) or len(score['bars']) != bars:
        raise ValueError(f'Expected exactly {bars} bars')
    for i, bar in enumerate(score['bars'], 1):
        if not isinstance(bar, dict) or not isinstance(bar.get('chord'), str) or not bar['chord'].strip() or len(bar['chord']) > 40 or any(c in bar['chord'] for c in '\n\r"\\'):
            raise ValueError(f'Bar {i}: invalid chord label')
        for part in ('melody', 'harmony'):
            events = bar.get(part)
            if not isinstance(events, list) or not events or len(events) > bar_ticks:
                raise ValueError(f'Bar {i}: {part} needs 1-{bar_ticks} events')
            total = 0
            audible = False
            for event in events:
                validate_expression(event)
                if not isinstance(event, dict) or type(event.get('ticks')) is not int or not 1 <= event['ticks'] <= bar_ticks:
                    raise ValueError(f'Bar {i}: invalid {part} duration')
                pitches = event.get('pitches')
                if not isinstance(pitches, list) or any(type(p) is not int or not 21 <= p <= 108 for p in pitches) or len(set(pitches)) != len(pitches):
                    raise ValueError(f'Bar {i}: invalid {part} pitches')
                if pitches and not (len(pitches) == 1 if part == 'melody' else 1 <= len(pitches) <= 6):
                    raise ValueError(f'Bar {i}: invalid {part} voicing')
                audible |= bool(pitches)
                total += event['ticks']
            if total != bar_ticks:
                raise ValueError(f'Bar {i}: {part} must total {bar_ticks} ticks in {actual_meter} (got {total})')
    for part in ('melody', 'harmony'):
        if not allow_silent_parts and not any(event['pitches'] for bar in score['bars'] for event in bar[part]):
            raise ValueError(f'{part} must contain sounding notes somewhere in the song')
    layers = score.get('layers', [])
    if not isinstance(layers, list) or len(layers) > 4:
        raise ValueError('layers must be a list of at most four additional parts')
    drums = 0
    for layer in layers:
        if not isinstance(layer, dict) or not isinstance(layer.get('name'), str) or not re.fullmatch(r'[A-Za-z0-9 _-]{1,40}', layer['name']):
            raise ValueError('Each layer needs a simple name (1-40 letters, digits, spaces, _ or -)')
        if type(layer.get('percussion')) is not bool or type(layer.get('program')) is not int or not 0 <= layer['program'] <= 127:
            raise ValueError('Each layer needs a boolean percussion and program 0-127')
        drums += layer['percussion']
        if layer['percussion'] and layer['program'] != 0:
            raise ValueError('Percussion layers use program 0 (standard GM drum kit)')
        if not isinstance(layer.get('bars'), list) or len(layer['bars']) != bars:
            raise ValueError(f'Layer {layer["name"]}: expected exactly {bars} bars')
        audible = False
        low, high = (35, 81) if layer['percussion'] else (21, 108)
        for index, events in enumerate(layer['bars'], 1):
            if not isinstance(events, list) or not 1 <= len(events) <= bar_ticks:
                raise ValueError(f'Layer {layer["name"]}, bar {index}: needs 1-{bar_ticks} events')
            total = 0
            for event in events:
                validate_expression(event)
                if not isinstance(event, dict) or type(event.get('ticks')) is not int or not 1 <= event['ticks'] <= bar_ticks:
                    raise ValueError(f'Layer {layer["name"]}, bar {index}: invalid duration')
                pitches = event.get('pitches')
                if not isinstance(pitches, list) or len(pitches) > 6 or any(type(p) is not int or not low <= p <= high for p in pitches) or len(set(pitches)) != len(pitches):
                    raise ValueError(f'Layer {layer["name"]}, bar {index}: pitches must be distinct MIDI keys {low}-{high}, at most six')
                total += event['ticks']
                audible |= bool(pitches)
            if total != bar_ticks:
                raise ValueError(f'Layer {layer["name"]}, bar {index}: expected {bar_ticks} ticks, got {total}')
        if not audible and not allow_silent_parts:
            raise ValueError(f'Layer {layer["name"]} must contain sounding notes')
    if drums > 1:
        raise ValueError('Use one percussion layer with simultaneous hits for the shared drum kit')
    if 'lyrics' in score:
        from composer_b.lyrics import validate_lyric_bars
        validate_lyric_bars(score['lyrics'],
                            [sum(bool(event['pitches']) for event in bar['melody'])
                             for bar in score['bars']])
    return score


def create_ssl_context():
    context = ssl.create_default_context()
    # python.org macOS builds can lack their own bundle even when macOS has one.
    # Preserve explicit certificate configuration and normal trust on other systems.
    if (sys.platform == 'darwin' and not context.get_ca_certs()
            and not os.environ.get('SSL_CERT_FILE') and not os.environ.get('SSL_CERT_DIR')
            and Path('/etc/ssl/cert.pem').is_file()):
        context.load_verify_locations(cafile='/etc/ssl/cert.pem')
    return context


def open_request(request):
    try:
        return urllib.request.urlopen(request, timeout=120, context=create_ssl_context())
    except urllib.error.URLError as exc:
        if sys.platform != 'darwin' or not isinstance(exc.reason, ssl.SSLCertVerificationError):
            raise
        # Apple's curl uses native certificate handling, including intermediate
        # discovery. Keep secrets on stdin, never in process arguments or logs.
        config = ['url = ' + json.dumps(request.full_url), 'request = ' + json.dumps(request.get_method())]
        if request.data is not None:
            config.append('data = ' + json.dumps(request.data.decode('utf-8')))
        config.extend('header = ' + json.dumps(f'{name}: {value}') for name, value in request.header_items())
        try:
            result = subprocess.run(['/usr/bin/curl', '--disable', '--silent', '--show-error',
                                     '--max-time', '120', '--write-out', '\n%{http_code}',
                                     '--config', '-'], input='\n'.join(config),
                                    capture_output=True, text=True, timeout=130)
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError('macOS HTTPS request could not complete') from None
        if result.returncode:
            raise RuntimeError('macOS HTTPS connection failed; check network access and trusted certificates') from None
        body, _, status = result.stdout.rpartition('\n')
        if not status.isdigit():
            raise RuntimeError('macOS HTTPS client returned an invalid response')
        response = io.BytesIO(body.encode('utf-8'))
        if not 200 <= int(status) < 300:
            raise urllib.error.HTTPError(request.full_url, int(status), 'Request failed', {}, response)
        return response


def request_completion(messages, model, api_key, base_url):
    responses_api = base_url.rstrip('/').endswith('/openai/v1')
    body = ({'model': model.removeprefix('openai/'), 'input': messages,
             'text': {'format': {'type': 'json_object'}}, 'store': False, 'background': False}
            if responses_api else {'model': model, 'messages': messages,
                                   'response_format': {'type': 'json_object'}})
    payload = json.dumps(body).encode()
    route = '/responses' if responses_api else '/chat/completions'
    request = urllib.request.Request(base_url.rstrip('/') + route, data=payload,
                                    headers={'Authorization': 'Bearer ' + api_key, 'Content-Type': 'application/json'})
    try:
        for attempt in range(3):
            try:
                with open_request(request) as response:
                    result = json.load(response)
                break
            except urllib.error.HTTPError:
                # Authentication and other HTTP errors are handled below.
                raise
            except (http.client.RemoteDisconnected, http.client.IncompleteRead,
                    ConnectionResetError, BrokenPipeError, TimeoutError,
                    urllib.error.URLError) as exc:
                if isinstance(getattr(exc, 'reason', None), ssl.SSLCertVerificationError):
                    raise
                if attempt == 2:
                    raise RuntimeError('Model connection failed after 3 attempts. The connection closed or timed out; partial negotiation logs are preserved.') from None
                print(f'Temporary model connection failure; retrying the same request ({attempt + 2}/3).',
                      file=sys.stderr, flush=True)
                time.sleep(2 ** attempt)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            # Never echo the provider's message: it may include part of the key.
            raise RuntimeError('Authentication rejected (HTTP 401). Check that the key belongs to the configured endpoint. UNC course keys require OPENAI_ENDPOINT=https://azureaiapi.cloud.unc.edu. Exported shell variables override .env.') from None
        raise RuntimeError(f'Model request failed (HTTP {exc.code}); check your key, model, and endpoint') from None
    except (urllib.error.URLError, TimeoutError) as exc:
        if isinstance(getattr(exc, 'reason', None), ssl.SSLCertVerificationError):
            raise RuntimeError('HTTPS certificate verification failed. Configure SSL_CERT_FILE with a trusted CA bundle for your Python installation or network.') from None
        raise RuntimeError(f'Model connection failed: {exc.reason if hasattr(exc, "reason") else "timeout"}') from None
    try:
        if responses_api:
            content = ''.join(part['text'] for item in result['output']
                              if item.get('type') == 'message'
                              for part in item.get('content', []) if part.get('type') == 'output_text')
        else:
            content = result['choices'][0]['message']['content']
        if not isinstance(content, str):
            raise ValueError()
        return content
    except (KeyError, IndexError, TypeError, ValueError):
        raise RuntimeError('Model endpoint returned no text completion') from None


def compose(prompt, bars=16, model='gpt-4o-mini', api_key=None,
            base_url='https://api.openai.com/v1', retries=2, completion=None,
            time_signature='4/4', development=True, on_event=None, section_bars=4):
    _, _, bar_ticks = meter_details(time_signature)
    if not prompt.strip() or not 1 <= bars <= 64 or not 0 <= retries <= 5:
        raise ValueError('Use a nonempty prompt, 1-64 bars, and 0-5 repair retries')
    if completion is None:
        if not api_key:
            raise ValueError('Set OPENAI_API_KEY for model generation, or use --demo for an offline smoke test')
        completion = lambda messages: request_completion(messages, model, api_key, base_url)
    original_completion = completion
    phase, request_number = 'planning' if development else 'draft', 0
    def notify(**event):
        if on_event is not None:
            on_event(dict(phase=phase, request=request_number, **event))
    def completion(messages):
        nonlocal request_number
        request_number += 1
        started = time.monotonic()
        notify(status='request_started')
        try:
            raw = original_completion(messages)
        except Exception as error:
            notify(status='request_failed', elapsed_seconds=round(time.monotonic()-started, 2),
                   error_type=type(error).__name__)
            raise
        notify(status='response_received', elapsed_seconds=round(time.monotonic()-started, 2),
               raw_response=raw)
        return raw
    messages = [{'role': 'system', 'content': SYSTEM_PROMPT},
                {'role': 'user', 'content': f'Compose exactly {bars} bars in {time_signature}; each part per bar totals {bar_ticks} ticks. Request: {prompt}'}]
    if development:
        design, planning = plan_music(prompt, completion, bars=bars, time_signature=time_signature, retries=retries)
        messages.extend([dict(role='user', content='Validated musical design:\n' + json.dumps(design))])
        if section_bars:
            if section_bars not in (4, 8):
                raise ValueError('section_bars must be 4 or 8 (0 selects the legacy whole-score workflow)')
            from composition_sections import SectionComposer, SectionError
            def set_stage(name):
                nonlocal phase
                phase = name
            engine = SectionComposer(completion, validate_score, bars=bars, meter=time_signature,
                bar_ticks=bar_ticks, retries=retries, identity='Composer A', stage=set_stage)
            score = engine.compose(prompt, design, section_bars=section_bars)
            review_status, review_error = 'complete', None
            try:
                _, score = engine.revise(score, REVIEW_BRIEF, independent=True)
            except SectionError as error:
                review_status, review_error = 'failed_retained_valid_draft', str(error)
                notify(status='self_review_rejected', error=review_error)
                print('Composer A self-review edits were invalid; retaining the validated section score.', flush=True)
            score['development'] = dict(design=design, planning_messages=planning,
                workflow=['plan', 'numbered_sections', 'targeted_self_review'], section_bars=section_bars,
                review_status=review_status, review_error=review_error, section_trace=engine.trace)
            return score, messages + engine.history
    review_status, review_failures = 'not_requested', []
    for phase in (('draft', 'self_review') if development else ('draft',)):
        if phase == 'self_review':
            draft, draft_messages = deepcopy(score), deepcopy(messages)
            review_status = 'complete'
            messages.append(dict(role='user', content=REVIEW_BRIEF))
        for attempt in range(retries + 1):
            content = completion(messages)
            messages.append(dict(role='assistant', content=content))
            try:
                score = validate_score(instrumental_score(json.loads(content)), bars, time_signature)
                break
            except (ValueError, TypeError) as exc:
                notify(status='validation_failed', error=str(exc))
                if phase == 'self_review':
                    review_failures.append(dict(error=str(exc), raw_response=content))
                if attempt == retries:
                    if phase == 'self_review':
                        score, messages = draft, draft_messages
                        review_status = 'failed_retained_valid_draft'
                        notify(status='self_review_rejected', error=str(exc))
                        print('Composer A self review failed validation after repairs; retaining the validated draft. Details saved in development metadata.', flush=True)
                        break
                    raise ValueError(f'Composer returned invalid music in {phase} after {attempt + 1} attempts: {exc}') from None
                messages.append(dict(role='user', content=f'Validation failed: {exc}. Return the complete corrected JSON composition. Preserve the musical design.'))
    if development:
        score['development'] = dict(design=design, planning_messages=planning,
                                    workflow=['plan', 'draft', 'self_review'], review_status=review_status,
                                    review_validation_errors=review_failures)
    return score, messages


def print_progress(event):
    label = 'Composer A ' + event['phase'].replace('_', ' ')
    if event['status'] == 'request_started':
        print(f'{label}: waiting for model response (request {event["request"]})', flush=True)
    elif event['status'] == 'response_received':
        print(f'{label}: response received in {event["elapsed_seconds"]:.1f}s', flush=True)
    elif event['status'] == 'validation_failed':
        print(f'{label}: validation failed: {event["error"]}', flush=True)


def demo_score(bars=16, time_signature='4/4'):
    """Fixed musical fixture, NOT an AI or prompt-conditioned composition."""
    _, _, bar_ticks = meter_details(time_signature)
    chords = [('C', [48, 52, 55], [72, 74, 76, 79]),
              ('Am', [45, 52, 57], [76, 72, 69, 72]),
              ('F', [41, 48, 53], [69, 72, 77, 76]),
              ('G', [43, 50, 55], [74, 71, 67, 71])]
    score = dict(title='Together in C', key='C major', time_signature=time_signature, tempo=108,
                 melody_program=0, harmony_program=0, bars=[])
    for i in range(bars):
        label, harmony, melody = chords[i % 4]
        if i == bars - 1:
            label, harmony, melody = 'C', [48, 52, 55], [72]
        durations = [bar_ticks] if len(melody) == 1 else [4, 2, 2, 8]
        if len(melody) > 1 and bar_ticks != 16:
            durations = [4] * (bar_ticks // 4) + ([bar_ticks % 4] if bar_ticks % 4 else [])
            melody = [melody[j % len(melody)] for j in range(len(durations))]
        score['bars'].append(dict(chord=label,
            melody=[dict(pitches=[p], ticks=d) for p, d in zip(melody, durations)],
            harmony=[dict(pitches=harmony, ticks=bar_ticks)]))
    return validate_score(score, bars)


def abc_pitch(pitch):
    # Explicit naturals prevent accidental carry within a measure; K:C is intentional.
    names = ['=C', '^C', '=D', '^D', '=E', '=F', '^F', '=G', '^G', '=A', '^A', '=B']
    name = names[pitch % 12]
    octave = pitch // 12 - 1
    return name + ("," * (4 - octave) if octave < 4 else "'" * (octave - 4))


def score_parts(score):
    """Ordered instrument parts shared by notation and MIDI encoders."""
    return [dict(name=part.title(), program=score[part + '_program'], percussion=False,
                 bars=[bar[part] for bar in score['bars']]) for part in ('melody', 'harmony')] + score.get('layers', [])


def to_abc(score):
    parts = score_parts(score)
    lines = ['X:1', 'T:' + score['title'], 'C:Composer A', 'M:' + score.get('time_signature', '4/4'), 'L:1/16',
             f'Q:1/4={score["tempo"]}', '%%score (' + ' '.join(str(i) for i in range(1, len(parts)+1)) + ')']
    for voice, part in enumerate(parts, 1):
        lines.append(f'V:{voice} name="{part["name"]}"')
    lines.extend(['K:C', '% Sounding pitches are explicit; intended key: ' + score['key']])
    for voice, part in enumerate(parts, 1):
        lines.extend([f'V:{voice}', f'%%MIDI program {part["program"]}'])
        if part['percussion']:
            lines.append('%%MIDI channel 10')
        measures = []
        for index, events in enumerate(part['bars']):
            notes = []
            for event in events:
                pitches = event['pitches']
                token = 'z' if not pitches else abc_pitch(pitches[0]) if len(pitches) == 1 else '[' + ''.join(map(abc_pitch, pitches)) + ']'
                expression = ('!' + event['dynamic'] + '!' if 'dynamic' in event else '')
                expression += '!>!' if event.get('accent') else ''
                expression += '.' if event.get('articulation') == 'staccato' else ''
                notes.append(expression + token + str(event['ticks']))
            measures.append(('"' + score['bars'][index]['chord'] + '"' if voice == 1 else '') + ' '.join(notes))
        lines.append(' | '.join(measures) + ' |]')
        if voice == 1 and 'lyrics' in score:
            lines.append('w: ' + ' | '.join(score['lyrics']))
    return '\n'.join(lines) + '\n'


def vlq(value):
    data = [value & 127]
    while value > 127:
        value >>= 7
        data.insert(0, (value & 127) | 128)
    return bytes(data)


def to_midi(score):
    numerator, denominator, _ = meter_details(score.get('time_signature', '4/4'))
    click_clocks = 96 // denominator
    if denominator == 8 and numerator > 3 and numerator % 3 == 0:
        click_clocks *= 3
    tracks = []
    pitched_channel = 0
    for index, part in enumerate(score_parts(score)):
        channel = 9 if part['percussion'] else pitched_channel
        if not part['percussion']:
            pitched_channel += 1
        events = []
        if channel == 0:
            events.append((0, b'\xff\x51\x03' + int(60000000 / score['tempo']).to_bytes(3, 'big')))
            events.append((0, b'\xff\x58\x04' + bytes([numerator, denominator.bit_length() - 1, click_clocks, 8])))
        events.append((0, bytes([0xC0 | channel, part['program']])))
        events.append((0, bytes([0xB0 | channel, 10, instrument_pan(index, part['program'], part['percussion'])])))
        tick = 0
        velocity = 90 if channel == 0 else 60
        for events_in_bar in part['bars']:
            for event in events_in_bar:
                velocity = EXPRESSION_VELOCITIES.get(event.get('dynamic'), velocity)
                sounding_velocity = min(127, velocity + (12 if event.get('accent') else 0))
                for pitch in event['pitches']:
                    events.append((tick, bytes([0x90 | channel, pitch, sounding_velocity])))
                    gate = .5 if event.get('articulation') == 'staccato' else 1
                    events.append((tick + round(event['ticks'] * 120 * gate), bytes([0x80 | channel, pitch, 0])))
                tick += event['ticks'] * 120
        events.sort(key=lambda item: item[0])  # stable: old note-offs precede next note-ons
        data, previous = bytearray(), 0
        for when, message in events:
            data.extend(vlq(when - previous) + message)
            previous = when
        data.extend(vlq(tick - previous) + b'\xff\x2f\x00')
        tracks.append(b'MTrk' + struct.pack('>I', len(data)) + data)
    return b'MThd' + struct.pack('>IHHH', 6, 1, len(tracks), 480) + b''.join(tracks)


def write_wav(score, path):
    """Use the shared sampled-instrument renderer; never substitute sine tones."""
    from tempfile import TemporaryDirectory
    from shutil import copyfile
    from composer_b.render_audio import render_abc_to_wav

    path = Path(path)
    with TemporaryDirectory(prefix='composer-a-audio-') as directory:
        source = Path(directory) / (path.stem + '.abc')
        source.write_text(to_abc(score), encoding='utf-8')
        rendered = render_abc_to_wav(source)
        copyfile(rendered, path)
        copyfile(source.with_suffix('.render.json'), path.with_suffix('.render.json'))


def export(score, output_dir, metadata):
    validate_score(score, len(score['bars']))
    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'composition.json').write_text(json.dumps(score, indent=2) + '\n', encoding='utf-8')
    (folder / 'composition.abc').write_text(to_abc(score), encoding='utf-8')
    (folder / 'composition.mid').write_bytes(to_midi(score))
    write_wav(score, folder / 'composition.wav')
    (folder / 'run.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')
    return folder


def main(argv=None):
    parser = argparse.ArgumentParser(description='One agent composes both melody and harmony in a chosen meter.')
    try:
        load_dotenv()
    except (ValueError, OSError) as exc:
        parser.exit(1, f'Error loading .env: {exc}\n')
    parser.add_argument('-p', '--prompt', required=True)
    parser.add_argument('-o', '--output-dir', '--output_dir', help='Parent folder for automatically numbered A results')
    parser.add_argument('--bars', type=int, default=16, choices=range(1, 65), metavar='1-64')
    parser.add_argument('--time-signature', default='4/4', help='Meter N/D, e.g. 3/4, 6/8, 7/8 (default: 4/4)')
    endpoint = os.environ.get('AZURE_OPENAI_ENDPOINT', os.environ.get('OPENAI_ENDPOINT', '')).strip()
    default_base = endpoint.rstrip('/') + '/openai/v1' if endpoint else os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1')
    parser.add_argument('--model', default=os.environ.get('AZURE_OPENAI_DEPLOYMENT', os.environ.get('OPENAI_MODEL', '' if endpoint else 'gpt-4o-mini')))
    parser.add_argument('--base-url', default=default_base)
    parser.add_argument('--retries', type=int, default=2, choices=range(6))
    parser.add_argument('--demo', action='store_true', help='Use fixed offline test music; does not interpret the prompt')
    parser.add_argument('--draft-only', action='store_true', help='Skip planning/self-review for a legacy draft-only ablation')
    args = parser.parse_args(argv)
    try:
        if not args.prompt.strip():
            raise ValueError('Prompt cannot be empty')
        if args.demo:
            score, messages = demo_score(args.bars, args.time_signature), []
        else:
            if not args.model.strip():
                raise ValueError('Set OPENAI_MODEL or AZURE_OPENAI_DEPLOYMENT to your enabled course deployment')
            api_key = os.environ.get('AZURE_OPENAI_API_KEY', os.environ.get('OPENAI_API_KEY'))
            score, messages = compose(args.prompt, args.bars, args.model, api_key, args.base_url, args.retries,
                                      time_signature=args.time_signature, development=not args.draft_only,
                                      on_event=print_progress)
        folder = export(score, reserve_result('A', args.output_dir), dict(prompt=args.prompt, mode='offline-demo' if args.demo else 'single-agent',
                        model=None if args.demo else args.model, messages=messages))
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f'Error: {exc}\n')
    print(f'Created {len(score["bars"])} bars of melody and harmony in {folder.resolve()}')
    return 0


if __name__ == '__main__':
    main()
