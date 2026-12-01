"""Shared musical planning and revision workflow for both symbolic composers."""
import json
import re


MUSICAL_BRIEF = (
    'Compose instrumental music only. Do not write lyrics or sung words. '
    'Build a recognizable hook or short motif and deliberately transform it when '
    'it returns. Give sections distinct energy, register and instrumental density. '
    'Use silence for breathing, entrances, breaks and call-and-response. Coordinate '
    'bass attacks with the kick while allowing passing tones and independent motion. '
    'Write instrument-appropriate rhythmic accompaniment and economical voice leading; '
    'avoid identical block chords, bass patterns and drums throughout unless the '
    'style calls for repetition. Place fills at selected phrase boundaries. Use '
    'section dynamics, phrase accents and staccato where appropriate. Complexity '
    'must serve the prompt: preserve intentional simplicity, solo instrumentation '
    'and any user constraints. Do not add notes merely to increase density.'
)

REVIEW_BRIEF = (
    'Perform a musical self-review before any peer debate. Identify specific bars '
    'with weak hooks, unmotivated leaps, mechanical repetition, poor voice leading, '
    'clashing registers, static texture, missing breath or groove, or an unprepared '
    'ending. Check the draft against the section plan. Distinguish deliberate '
    'repetition from accidental monotony. Revise the complete score where warranted; '
    'preserve strengths and prompt requirements, and avoid gratuitous complexity. '
    'Use the same output schema as the draft. Keep independent acceptance false. '
    'Describe concrete before/after improvements in the response rationale where '
    'your schema supports one. This is self-review, not a negotiation turn.'
)


def instrument_pan(index, program, percussion=False):
    """Keep lead/bass/drums centered and give supporting parts modest width."""
    return 64 if index == 0 or percussion or 32 <= program <= 39 else (48 if index % 2 else 80)


def validate_design(raw, bars=None, time_signature=None):
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError('Musical design must be a JSON object')
    if type(data.get('bars')) is not int or not 1 <= data['bars'] <= 64:
        raise ValueError('Design bars must be 1-64')
    if bars is not None and data['bars'] != bars:
        raise ValueError(f'Design must contain {bars} bars')
    meter = data.get('time_signature')
    if not isinstance(meter, str) or not re.fullmatch(r'(?:[1-9]|[12][0-9]|3[0-2])/(?:1|2|4|8|16)', meter):
        raise ValueError('Design needs a valid N/D time_signature')
    if time_signature is not None and meter != time_signature:
        raise ValueError(f'Design must use {time_signature}')
    for name in ('motif', 'harmony', 'groove', 'development', 'ending'):
        if not isinstance(data.get(name), str) or not data[name].strip():
            raise ValueError(f'Design needs a concrete {name}')
    sections = data.get('sections')
    if not isinstance(sections, list) or not sections:
        raise ValueError('Design needs sections')
    next_bar = 1
    for section in sections:
        if not isinstance(section, dict) or type(section.get('start_bar')) is not int or type(section.get('end_bar')) is not int:
            raise ValueError('Each section needs integer start_bar and end_bar')
        if section['start_bar'] != next_bar or not section['start_bar'] <= section['end_bar'] <= data['bars']:
            raise ValueError('Sections must cover every bar in order without gaps or overlaps')
        for name in ('name', 'texture', 'energy'):
            if not isinstance(section.get(name), str) or not section[name].strip():
                raise ValueError(f'Section needs {name}')
        next_bar = section['end_bar'] + 1
    if next_bar != data['bars'] + 1:
        raise ValueError('Sections must cover the entire song')
    return data


def plan_music(prompt, completion, *, bars=None, time_signature=None, retries=2):
    messages = [dict(role='system', content=(
        'Design the music BEFORE composing notes. Return ONLY a JSON object with '
        'bars (integer 1-64), time_signature (N/D), motif, harmony, groove, development, '
        'ending (concrete strings), and sections (list of objects with name, start_bar, '
        'end_bar, energy, texture). Sections cover all bars without gaps. Describe '
        'the hook rhythm/contour, transformations, instrument entrances/rests, harmonic '
        'rhythm, bass/drum interaction, dynamic arc and cadence. No note score yet. '
        + MUSICAL_BRIEF)), dict(role='user', content=json.dumps(dict(
            prompt=prompt, required_bars=bars, required_time_signature=time_signature)))]
    for attempt in range(retries + 1):
        raw = completion(messages)
        messages.append(dict(role='assistant', content=raw))
        try:
            return validate_design(raw, bars, time_signature), messages
        except (ValueError, TypeError) as error:
            if attempt == retries:
                raise ValueError(f'Musical planning failed after {attempt + 1} attempts: {error}') from None
            messages.append(dict(role='user', content=f'Invalid design: {error}. Return the complete corrected design JSON.'))
