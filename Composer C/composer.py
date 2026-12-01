"""Independent prompt-to-song agent backed by ElevenLabs Music (stdlib only)."""
import argparse
import http.client
import json
import os
import re
from pathlib import Path
import shlex
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email import policy
from email.parser import BytesFeedParser


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RESULTS = Path(__file__).resolve().parent / 'results'
API_URL = 'https://api.elevenlabs.io/v1/music/detailed'
DEFAULT_MODEL = 'music_v2_5'
MAX_PROMPT = 4100


def load_env(path=None, *, include_unc=False):
    """Read only C's settings from the shared root .env, never execute its text."""
    path = Path(path) if path is not None else ROOT / '.env'
    if not path.is_file():
        return
    supported = {'ELEVENLABS_API_KEY', 'COMPOSER_C_MODEL'}
    if include_unc:
        supported |= {'OPENAI_API_KEY', 'OPENAI_MODEL', 'OPENAI_ENDPOINT', 'OPENAI_BASE_URL',
                      'AZURE_OPENAI_API_KEY', 'AZURE_OPENAI_DEPLOYMENT', 'AZURE_OPENAI_ENDPOINT'}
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
            raise ValueError(f'Invalid quoting for {name} in {path.name}, line {number}.') from None
        os.environ[name] = ' '.join(parts)


def song_prompt(prompt):
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError('Supply a nonempty song prompt.')
    result = (prompt.strip() + '\n\nGenerate a complete song with original SUNG lyrics '
              'and a clearly audible singing voice, with instrumental accompaniment '
              'appropriate to the requested style. Develop a memorable vocal hook, '
              'coherent verses and chorus, and a satisfying ending. Follow the requested '
              'language and instrumentation. Return performed music with singing, '
              'not spoken narration or an instrumental-only track.')
    if len(result) > MAX_PROMPT:
        raise ValueError(f'Prompt is too long; leave room for vocal instructions (maximum {MAX_PROMPT} total characters).')
    return result


def reserve_folder(parent):
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    used = [int(p.name[2:]) for p in parent.iterdir()
            if p.name.startswith('C_') and p.name[2:].isdigit()]
    index = max(used, default=0) + 1
    while True:
        destination = parent / f'C_{index}'
        try:
            destination.mkdir()
            return destination
        except FileExistsError:
            index += 1


def error_message(error, *, api_key=''):
    # Show selected request-validation fields, never raw bodies or auth errors.
    if isinstance(error, urllib.error.HTTPError):
        messages = {
            401: 'ElevenLabs rejected the key. Set ELEVENLABS_API_KEY in the root .env.',
            402: 'ElevenLabs requires additional credits or billing access.',
            403: 'ElevenLabs denied access. Check Music API permissions and account access.',
            422: 'ElevenLabs rejected the generation settings or prompt.',
            429: 'ElevenLabs rate or credit limit reached. Check your account before retrying.',
        }
        summary = messages.get(error.code, f'ElevenLabs Music request failed (HTTP {error.code}).')
        if error.code not in (400, 422):
            return summary
        try:
            body = json.loads(error.read(16384))
        except (ValueError, OSError, AttributeError):
            return summary
        detail = body.get('detail', body.get('error', {})) if isinstance(body, dict) else {}
        if isinstance(detail, str):
            detail = {'message': detail}
        if not isinstance(detail, dict):
            return summary
        fields = []
        for name in ('status', 'code', 'message'):
            if isinstance(detail.get(name), str):
                fields.append(detail[name])
        suggestion = detail.get('data', {})
        if isinstance(suggestion, dict) and isinstance(suggestion.get('prompt_suggestion'), str):
            fields.append('Provider prompt suggestion: ' + suggestion['prompt_suggestion'])
        if fields:
            text = '\n'.join(fields)
            if api_key:
                text = text.replace(api_key, '[redacted]')
            text = re.sub(r'(?i)Bearer\s+\S+|\bsk_[A-Za-z0-9_-]+', '[redacted]', text)
            text = ''.join(c for c in text if c == '\n' or c.isprintable())[:2000]
            summary += '\n' + text
        return summary
    return 'Music generation connection failed or was interrupted. Check the saved run status and your provider account before starting another generation.'


def lyrics_text(details):
    """Read the provider's lyrics in section order; never generate substitute words."""
    plan = details.get('composition_plan', {})
    if not isinstance(plan, dict):
        return None
    sections = plan.get('sections') or plan.get('chunks') or []
    blocks = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        lines = section.get('lines')
        if isinstance(lines, list):
            words = '\n'.join(line for line in lines if isinstance(line, str)).strip()
            name = section.get('section_name')
            if words:
                blocks.append((f'[{name}]\n' if isinstance(name, str) and name else '') + words)
        elif isinstance(section.get('text'), str) and section['text'].strip():
            blocks.append(section['text'].strip())
    # Stage labels alone are not lyrics (e.g. an instrumental intro/outro).
    import re
    if not re.sub(r'\[[^\]]*\]', '', '\n'.join(blocks)).strip():
        return None
    metadata = details.get('song_metadata', {})
    title = metadata.get('title') if isinstance(metadata, dict) else None
    return ((title.strip() + '\n\n') if isinstance(title, str) and title.strip() else '') + '\n\n'.join(blocks) + '\n'


def read_detailed_response(response):
    content_type = response.headers.get('Content-Type', '')
    if not content_type.lower().startswith('multipart/mixed'):
        raise RuntimeError('The music service did not return a detailed multipart MP3 response.')
    parser = BytesFeedParser(policy=policy.default)
    parser.feed(('Content-Type: ' + content_type + '\r\nMIME-Version: 1.0\r\n\r\n').encode())
    while True:
        chunk = response.read(65536)
        if not chunk:
            break
        parser.feed(chunk)
    message = parser.close()
    if not message.is_multipart() or any(part.defects for part in message.walk()):
        raise RuntimeError('The detailed music response was incomplete or malformed.')
    audio, details = None, {}
    for part in message.iter_parts():
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        if part.get_content_type() == 'application/json':
            try:
                details = json.loads(payload)
            except (ValueError, UnicodeError):
                raise RuntimeError('The service returned malformed song details.') from None
            if not isinstance(details, dict):
                raise RuntimeError('The service returned invalid song details.')
        elif payload.startswith(b'ID3') or (len(payload) > 1 and payload[0] == 255 and payload[1] & 224 == 224):
            audio = payload
    if audio is None:
        raise RuntimeError('The music service did not return recognizable MP3 audio.')
    return audio, details


def validate_composition_plan(plan, seconds=None):
    if not isinstance(plan, dict) or set(plan) != {'chunks'} or not isinstance(plan['chunks'], list) or not 1 <= len(plan['chunks']) <= 30:
        raise ValueError('A v2 composition plan needs 1-30 chunks.')
    total, vocal_text = 0, []
    for chunk in plan['chunks']:
        fields = {'text', 'duration_ms', 'positive_styles', 'negative_styles', 'context_adherence'}
        if not isinstance(chunk, dict) or not {'text', 'duration_ms', 'positive_styles'} <= chunk.keys() or chunk.keys() - fields:
            raise ValueError('Each chunk needs text, duration_ms and positive_styles, with only supported chunk fields.')
        if not isinstance(chunk['text'], str) or not chunk['text'].strip():
            raise ValueError('Chunk text must contain a section label or lyrics.')
        if type(chunk['duration_ms']) is not int or not 3000 <= chunk['duration_ms'] <= 120000:
            raise ValueError('Chunk duration_ms must be 3000-120000.')
        for field in ('positive_styles', 'negative_styles'):
            items = chunk.get(field, [])
            if not isinstance(items, list) or len(items) > 50 or any(not isinstance(item, str) or not item.strip() for item in items):
                raise ValueError(f'{field} must contain at most 50 nonempty style strings.')
        if not chunk['positive_styles']:
            raise ValueError('Include musical styles in each chunk.')
        if chunk.get('context_adherence', 'high') not in ('low', 'medium', 'high'):
            raise ValueError('context_adherence must be low, medium or high.')
        total += chunk['duration_ms']
        vocal_text.append(re.sub(r'\[[^\]]*\]|\{[^}]*\}', '', chunk['text']).strip())
    if not 3000 <= total <= 600000 or (seconds is not None and total != seconds * 1000):
        raise ValueError('Chunk durations must sum to the requested song length (3-600 seconds).')
    if not any(vocal_text):
        raise ValueError('A sung song plan must include actual lyrics, not only section labels.')
    return plan


def generate_audio(prompt, path, *, api_key, model=DEFAULT_MODEL, seconds=None, timeout=900, composition_plan=None):
    """Retrieve music and its lyric plan in one generation request."""
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError('Add ELEVENLABS_API_KEY to the existing root .env. The UNC/OpenAI key cannot authenticate to ElevenLabs.')
    if model not in {'music_v1', 'music_v2', 'music_v2_5'}:
        raise ValueError('Choose music_v1, music_v2, or music_v2_5 for --model.')
    if seconds is not None and (type(seconds) is not int or not 3 <= seconds <= 600):
        raise ValueError('--seconds must be an integer from 3 to 600.')
    if type(timeout) is not int or timeout < 1:
        raise ValueError('--timeout must be a positive number of seconds.')
    if composition_plan is not None:
        if model not in ('music_v2', 'music_v2_5'):
            raise ValueError('Chunk-based composition plans require music_v2 or music_v2_5.')
        validate_composition_plan(composition_plan, seconds)
        body = dict(composition_plan=composition_plan, model_id=model)
    else:
        body = dict(prompt=song_prompt(prompt), model_id=model, force_instrumental=False)
        if seconds is not None:
            body['music_length_ms'] = seconds * 1000
    request = urllib.request.Request(
        API_URL + '?' + urllib.parse.urlencode({'output_format': 'mp3_44100_128'}),
        data=json.dumps(body).encode('utf-8'),
        headers={'xi-api-key': api_key.strip(), 'Content-Type': 'application/json', 'Accept': 'multipart/mixed'},
        method='POST')
    path = Path(path)
    partial = path.with_suffix('.mp3.part')
    context = ssl.create_default_context()
    if sys.platform == 'darwin' and not context.get_ca_certs() and not os.environ.get('SSL_CERT_FILE') and not os.environ.get('SSL_CERT_DIR') and Path('/etc/ssl/cert.pem').is_file():
        context.load_verify_locations(cafile='/etc/ssl/cert.pem')
    try:
        # No automatic POST retry: an interrupted request may already have generated
        # a billable song. Never silently request a second song.
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            audio, details = read_detailed_response(response)
        text = lyrics_text(details)
        saved_details = {field: details[field] for field in ('composition_plan', 'song_metadata') if field in details}
        saved_details['lyrics_available'] = text is not None
        with partial.open('xb') as output:
            output.write(audio)
        path.with_name('lyrics.txt').write_text(text or 'The music service did not supply lyrics for this track.\n', encoding='utf-8')
        path.with_name('song_details.json').write_text(json.dumps(saved_details, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        partial.replace(path)
    except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as error:
        partial.unlink(missing_ok=True)
        raise RuntimeError(error_message(error, api_key=api_key)) from None
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return path


def run(prompt, *, output_dir=DEFAULT_RESULTS, model=None, seconds=None, timeout=900):
    load_env()
    model = model or os.environ.get('COMPOSER_C_MODEL') or DEFAULT_MODEL
    key = os.environ.get('ELEVENLABS_API_KEY', '')
    # Fail before allocating a result or making a paid request if configuration
    # or the prompt is invalid.
    song_prompt(prompt)
    if not key.strip():
        raise ValueError('Add ELEVENLABS_API_KEY to the existing root .env. Composer C needs a music-service key; keep your UNC settings unchanged.')
    if model not in {'music_v1', 'music_v2', 'music_v2_5'} or (seconds is not None and (type(seconds) is not int or not 3 <= seconds <= 600)) or type(timeout) is not int or timeout < 1:
        raise ValueError('Invalid model, duration (3–600 seconds), or timeout (positive seconds).')
    folder = reserve_folder(output_dir)
    metadata = dict(agent='Composer C', provider='ElevenLabs Music', model=model,
                    prompt=prompt, requested_seconds=seconds, status='generating',
                    started_at=datetime.now(timezone.utc).isoformat())
    def save():
        (folder / 'song.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (folder / 'prompt.txt').write_text(prompt.strip() + '\n', encoding='utf-8')
    save()
    try:
        generate_audio(prompt, folder / 'song.mp3', api_key=key, model=model, seconds=seconds, timeout=timeout)
    except BaseException as error:
        metadata.update(status='interrupted' if isinstance(error, KeyboardInterrupt) else 'failed',
                        error_type=type(error).__name__)
        if isinstance(error, RuntimeError):
            metadata['error_message'] = str(error).replace(key, '[redacted]')
        save()
        raise
    details = json.loads((folder / 'song_details.json').read_text())
    metadata.update(status='complete', audio='song.mp3', lyrics='lyrics.txt',
                    lyrics_status='available' if details['lyrics_available'] else 'unavailable',
                    finished_at=datetime.now(timezone.utc).isoformat())
    save()
    return folder


def main(argv=None):
    parser = argparse.ArgumentParser(description='Composer C: generate a complete audio song with sung lyrics from a prompt.')
    parser.add_argument('-p', '--prompt', required=True)
    parser.add_argument('--seconds', type=int, help='Optional song length (3–600 seconds); otherwise the music model chooses.')
    parser.add_argument('--model', choices=['music_v1', 'music_v2', 'music_v2_5'])
    parser.add_argument('-o', '--output-dir', type=Path, default=DEFAULT_RESULTS, help='Parent directory for new C_# result folders.')
    parser.add_argument('--timeout', type=int, default=900, help='API request timeout in seconds (default: 900).')
    args = parser.parse_args(argv)
    try:
        folder = run(args.prompt, output_dir=args.output_dir, model=args.model, seconds=args.seconds, timeout=args.timeout)
    except KeyboardInterrupt:
        parser.exit(130, 'Generation interrupted. Check Composer C/results for the saved run status.\n')
    except (ValueError, RuntimeError, OSError) as error:
        parser.exit(1, f'Composer C: {error}\n')
    print(f'Saved song: {folder.resolve() / "song.mp3"}')
    print(f'Saved lyrics: {folder.resolve() / "lyrics.txt"}')
    if json.loads((folder / 'song.json').read_text())['lyrics_status'] == 'unavailable':
        print('The provider supplied no lyrics; lyrics.txt contains an availability notice.', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
