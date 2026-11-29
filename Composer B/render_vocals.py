"""Render an explicitly synthetic sung lyric track against an existing score.

macOS supplies the syllable timbre; WORLD resynthesizes voiced frames at the
score's actual pitches and durations. This is an electronic singing demo,
not a natural singer or an imitation of any person's voice.
"""
import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import wave

import numpy as np

from composition_results import reserve_result
from .audio_runtime import RUNTIME_ROOT
from .lyrics import abc_lyric_bars
from .render_audio import _apply_expression, _prepare_voices

VOCAL_RATE = 24000
FRAME_MS = 5.0


def melody_schedule(abc):
    from music21 import converter, harmony

    normalized, _ = _prepare_voices(abc)
    bars = abc_lyric_bars(normalized, required=True)
    score = converter.parseData(normalized, format='abc')
    for label in list(score.recurse().getElementsByClass(harmony.Harmony)):
        label.activeSite.remove(label)
    _apply_expression(score, normalized)
    marks = score.metronomeMarkBoundaries()
    bpms = {mark.getQuarterBPM() for _, _, mark in marks}
    if len(bpms) != 1:
        raise ValueError('Vocal rendering currently requires one constant tempo.')
    seconds_per_beat = 60 / next(iter(bpms))
    notes = list(score.parts[0].flatten().notes)
    syllables = re.findall(r'[^\s-]+', ' '.join(bars))
    if len(notes) != len(syllables) or any(n.isChord for n in notes):
        raise ValueError('Sung lyrics require one syllable per monophonic melody event.')
    return [dict(syllable=syllable, pitch=int(note.pitch.midi),
                 start=float(note.offset) * seconds_per_beat,
                 duration=float(note.quarterLength) * seconds_per_beat,
                 velocity=note.volume.velocity or 76)
            for note, syllable in zip(notes, syllables)]


def read_wave(path):
    with wave.open(str(path)) as source:
        if source.getsampwidth() != 2:
            raise ValueError('Expected 16-bit PCM WAV.')
        rate, channels = source.getframerate(), source.getnchannels()
        data = np.frombuffer(source.readframes(source.getnframes()), dtype='<i2')
    return rate, data.astype(np.float64).reshape(-1, channels) / 32768


def write_wave(path, samples, rate):
    data = np.asarray(samples)
    if data.ndim == 1:
        data = data[:, None]
    if not np.all(np.isfinite(data)) or np.max(np.abs(data)) >= 1:
        raise ValueError('Vocal audio must be finite and below clipping.')
    with wave.open(str(path), 'wb') as output:
        output.setparams((data.shape[1], 2, rate, 0, 'NONE', 'not compressed'))
        output.writeframes(np.rint(data * 32767).astype('<i2').tobytes())


@lru_cache(maxsize=256)
def syllable_features(syllable, voice):
    import pyworld as pw

    text = re.sub(r'[^A-Za-z\x27]', '', syllable).lower()
    # Split syllables need their sung pronunciation, not letter-name readings.
    text = {'christ': 'kriss', 'mas': 'muss', 'dows': 'dohs'}.get(text, text)
    if not text:
        raise ValueError(f'No pronounceable lyric syllable: {syllable!r}')
    cache = RUNTIME_ROOT / 'vocal-cache'
    cache.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256((voice + '\0' + text).encode()).hexdigest()
    source = cache / (digest + '.wav')
    valid = False
    if source.exists():
        with wave.open(str(source)) as check:
            valid = check.getnframes() > 0
    if not valid:
        subprocess.run(['/usr/bin/say', '-v', voice, '-r', '170', '-o', str(source),
                        '--file-format=WAVE', '--data-format=LEI16@24000', text],
                       check=True, capture_output=True, timeout=30)
    rate, audio = read_wave(source)
    x = np.ascontiguousarray(audio.mean(axis=1))
    if rate != VOCAL_RATE or len(x) < 100 or np.max(np.abs(x)) < .001:
        raise RuntimeError('The local speech service returned empty audio; allow access to the macOS voice.')
    sounding = np.flatnonzero(np.abs(x) > np.max(np.abs(x)) * .015)
    x = np.ascontiguousarray(x[max(0, sounding[0]-240):min(len(x), sounding[-1]+241)])
    f0, times = pw.harvest(x, rate, f0_floor=65, f0_ceil=650, frame_period=FRAME_MS)
    f0 = pw.stonemask(x, f0, times, rate)
    if np.count_nonzero(f0) < 3:
        f0, times = pw.dio(x, rate, f0_floor=65, f0_ceil=650, frame_period=FRAME_MS)
        f0 = pw.stonemask(x, f0, times, rate)
    if np.count_nonzero(f0) < 3:
        raise RuntimeError(f'Could not identify a singable vowel in {syllable!r}.')
    spectrum = pw.cheaptrick(x, f0, times, rate)
    aperiodicity = pw.d4c(x, f0, times, rate)
    return f0, spectrum, aperiodicity


def sing_syllable(event, voice='Samantha', joyful=False):
    import pyworld as pw
    from scipy.interpolate import interp1d

    f0, spectrum, aperiodicity = syllable_features(event['syllable'], voice)
    frames = max(8, round(event['duration'] * 1000 / FRAME_MS))
    voiced = np.flatnonzero(f0 > 0)
    # Preserve consonant boundaries while extending the voiced vowel region.
    left, right = int(voiced[0]), int(voiced[-1])
    if left == right or left == 0 or right == len(f0)-1:
        positions = np.linspace(0, len(f0)-1, frames)
    else:
        onset = min(left, max(1, int(frames*.25)))
        tail = min(len(f0)-1-right, max(1, int(frames*.25)))
        positions = np.interp(np.arange(frames), [0, onset, frames-1-tail, frames-1],
                              [0, left, right, len(f0)-1])
    nearest = np.rint(positions).astype(int)
    hz = 440 * 2 ** ((event['pitch']-69)/12)
    t = np.arange(frames) * FRAME_MS / 1000
    depth, speed = (.005, 5.8) if joyful else (.0035, 5)
    vibrato = 1 + depth * np.sin(2*np.pi*speed*t) * np.clip((t-.15)/.2, 0, 1)
    lift = 1 + .006 * np.exp(-t/.055) if joyful else 1
    sung_f0 = np.where(f0[nearest] > 0, hz*vibrato*lift, 0).astype(np.float64)
    sp = np.ascontiguousarray(interp1d(np.arange(len(f0)), spectrum, axis=0)(positions))
    if joyful:
        # A restrained brightening, without moving the melody into a high register.
        frequencies = np.linspace(0, VOCAL_RATE/2, sp.shape[1])
        sp *= np.clip((np.maximum(frequencies, 500)/500)**.08, 1, 1.25)
    ap = np.ascontiguousarray(interp1d(np.arange(len(f0)), aperiodicity, axis=0)(positions))
    y = pw.synthesize(np.ascontiguousarray(sung_f0), sp, ap, VOCAL_RATE, FRAME_MS)
    target = round(event['duration'] * VOCAL_RATE)
    y = np.pad(y, (0, max(0, target-len(y))))[:target]
    peak = np.max(np.abs(y))
    if peak < 1e-6:
        raise RuntimeError('Vocal synthesis returned silence.')
    # Keep note velocities audible and retain softer phrase endings.
    rms = np.sqrt(np.mean(y*y))
    y *= min(.38/peak, (.075*(event['velocity']/76)**1.2)/max(rms, 1e-8))
    ramp = min(240, len(y)//8)
    y[:ramp] *= np.linspace(0, 1, ramp)
    y[-ramp:] *= np.linspace(1, 0, ramp)
    if joyful:
        phase = np.linspace(0, 1, len(y))
        y *= (.94 + .12*np.sin(np.pi*phase)) * np.clip((1-phase)/.07, 0, 1)
    else:
        y *= np.linspace(1, .82, len(y))
    return y


def render_vocal_edition(source, voice='Samantha', joyful=False, new_result=True):
    from scipy.signal import resample_poly

    source = Path(source).resolve()
    if source.name.split('_')[0] not in ('A', 'B', 'AB'):
        raise ValueError('Choose an A_#, B_#, or AB_# result folder.')
    events = melody_schedule((source / 'composition.abc').read_text())
    rate, backing = read_wave(source / 'composition.wav')
    vocal = np.zeros(round(len(backing)/rate*VOCAL_RATE))
    for index, event in enumerate(events):
        if event['syllable'] == '*':
            raise ValueError('This vocal demo requires explicit syllables rather than melisma placeholders.')
        sound = sing_syllable(event, voice, joyful=joyful)
        start = round(event['start'] * VOCAL_RATE)
        vocal[start:start+len(sound)] += sound[:len(vocal)-start]
        if (index+1) % 20 == 0:
            print(f'{source.name}: sung {index+1}/{len(events)} syllables', flush=True)
    high_rate = resample_poly(vocal, rate, VOCAL_RATE)
    high_rate = np.pad(high_rate, (0, max(0, len(backing)-len(high_rate))))[:len(backing)]
    # A subtle stereo room tail; the centered dry vocal remains intelligible.
    stereo = np.column_stack([high_rate, high_rate])
    for delay, level, channel in ((.045,.10,0),(.065,.10,1),(.110,.05,0),(.130,.05,1)):
        offset = round(delay * rate)
        stereo[offset:, channel] += high_rate[:-offset] * level
    mix = backing*.65 + stereo
    scale = min(1.0, .96/np.max(np.abs(mix)))
    folder = reserve_result(source.name.split('_')[0], source.parent) if new_result else source
    if new_result:
        shutil.copytree(source, folder, dirs_exist_ok=True)
    (folder / 'composition.wav').replace(folder / 'composition.instrumental.wav')
    write_wave(folder / 'composition.vocals.wav', stereo, rate)
    write_wave(folder / 'composition.wav', mix*scale, rate)
    metadata_path = folder / 'composition.render.json'
    metadata = json.loads(metadata_path.read_text())
    metadata['vocal_rendering'] = dict(
        method='macOS syllable timbre + WORLD pitch/duration resynthesis',
        character='Electronic synthetic singing; not natural recorded vocals.',
        voice=voice, style='joyful' if joyful else 'gentle', source_result=str(source), sung_syllables=len(events),
        instrumental_gain=.65, mix_scale=scale, note_schedule=events,
        vocal_file='composition.vocals.wav', instrumental_file='composition.instrumental.wav')
    metadata['renderer'] += ' + WORLD synthetic singing'
    metadata_path.write_text(json.dumps(metadata, indent=2)+'\n')
    if (folder / 'negotiation.md').exists():
        with (folder / 'negotiation.md').open('a') as discussion:
            discussion.write('\nVocal edition: this preserves the six original negotiation turns '
                             'and their final composition. The WAV now includes electronic '
                             'synthetic singing aligned to the lyric syllables and melody; '
                             'separate vocal and original instrumental WAVs are included.\n')
    print(f'Vocal edition saved: {folder}', flush=True)
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results', nargs='+', type=Path)
    parser.add_argument('--voice', default='Samantha')
    parser.add_argument('--joyful', action='store_true', help='Brighter timbre and buoyant note shaping.')
    args = parser.parse_args()
    for result in args.results:
        render_vocal_edition(result, args.voice, joyful=args.joyful)


if __name__ == '__main__':
    main()
