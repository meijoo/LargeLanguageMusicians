"""Numbered score sections and atomic edits shared by the two full composers."""
from copy import deepcopy
import json
import re

from composition_development import MUSICAL_BRIEF, REVIEW_BRIEF


EVENTS = ('Events are {"pitches":[MIDI integers],"ticks":positive integer}, [] pitches '
          'means a rest. A tick is a sixteenth note. Every part in every bar totals '
          'the specified ticks_per_bar. Optional event fields: dynamic (ppp..fff), '
          'accent (boolean), articulation (staccato). Melody events are monophonic; '
          'harmony and extra parts may have 1-6 pitches. Pitched notes are 21-108; '
          'percussion uses absolute GM drum keys 35-81 with program 0. '
          'Each part can rest for whole bars. These runs are INSTRUMENTAL ONLY: '
          'do not generate lyrics, sung words, lyric fields or lyric edits. ')
METADATA = ('metadata contains exactly title, key, time_signature, tempo, melody_program, '
            'harmony_program, layers. tempo is integer quarter-note BPM 40-240, programs '
            'are GM 0-127. layers is a list of 0-4 objects with id (unique letters/digits/_), '
            'name (simple letters/digits/spaces/_/-), program, percussion (boolean). '
            'At most one percussion part. Choose the instruments yourself from the prompt; '
            'this is not a three-part limit. The instrument roster stays fixed after the first section. ')
SECTION_SCHEMA = ('Return JSON with bars, an object keyed by EXACTLY the requested GLOBAL '
    'bar numbers as strings. Each bar contains chord (label), melody (event list), '
    'harmony (event list), layers (object keyed by every extra instrument id, each '
    'an event list). Do not include lyrics. Include metadata for the first '
    'section only. Later sections return bars only. Do not return arrays of bars, '
    'repeat shorthand, or bars outside the supplied slots. ' + METADATA + EVENTS)
EDIT_SCHEMA = ('Return JSON with exactly message (musical reasoning), plan (nonempty list '
    'of concrete musical decisions), accepts_peer_plan (boolean), settings (object), '
    'edits (list). Each edit has bar (GLOBAL integer), part (melody, harmony, an extra '
    'instrument id, or chord), and value (event list, or chord label for chord). '
    'Return only changed parts/bars, not a replacement score. Use [] edits when no '
    'change is needed. settings can change tempo, key, melody_program, harmony_program, '
    'or layer_programs (object of existing part id to GM program). Otherwise settings={}. '
    'Do not add/remove instrument parts. Copy a peer plan verbatim when accepting; '
    'never invent mutual consent. ' + EVENTS)


class SectionError(ValueError):
    def __init__(self, message, trace):
        super().__init__(message)
        self.trace = deepcopy(trace)


def parts(score):
    return ['melody', 'harmony'] + [layer['id'] for layer in score.get('layers', [])]


def instrumental_score(score):
    """Drop unexpected lyric annotations without changing any written music."""
    if not isinstance(score, dict):
        return score
    result = deepcopy(score)
    result.pop('lyrics', None)
    for bar in result.get('bars', []) if isinstance(result.get('bars'), list) else []:
        if isinstance(bar, dict): bar.pop('lyrics', None)
    return result


def score_payload(score):
    return {key: deepcopy(value) for key, value in instrumental_score(score).items()
            if key in ('title', 'key', 'tempo', 'time_signature', 'melody_program', 'harmony_program', 'bars', 'layers')}


def make_scaffold(metadata, count, meter, bar_ticks):
    required = {'title', 'key', 'time_signature', 'tempo', 'melody_program', 'harmony_program', 'layers'}
    if not isinstance(metadata, dict) or set(metadata) != required or metadata['time_signature'] != meter:
        raise ValueError('Return the complete metadata with the requested time_signature.')
    layers = metadata['layers']
    if not isinstance(layers, list) or len(layers) > 4:
        raise ValueError('metadata.layers must be a list of 0-4 additional instruments.')
    ids, names = set(), set()
    for layer in layers:
        if not isinstance(layer, dict) or set(layer) != {'id', 'name', 'program', 'percussion'}:
            raise ValueError('Each layer needs exactly id, name, program, percussion.')
        name = layer['id']
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,30}', name) or name in ids | {'melody', 'harmony', 'chord', 'lyrics'}:
            raise ValueError('Layer ids must be unique simple identifiers, not reserved part names.')
        if not isinstance(layer['name'], str) or layer['name'] in names:
            raise ValueError('Extra instrument names must be unique strings.')
        ids.add(name)
        names.add(layer['name'])
    score = deepcopy(metadata)
    rest = lambda: [dict(pitches=[], ticks=bar_ticks)]
    score['bars'] = [dict(chord='N.C.', melody=rest(), harmony=rest()) for _ in range(count)]
    for layer in score['layers']:
        layer['bars'] = [rest() for _ in range(count)]
    return score


def section_score(base, data, start, end):
    if not isinstance(data, dict) or set(data) - {'bars', 'metadata'}:
        raise ValueError('Return only bars and, for the first section, metadata.')
    slots = data.get('bars')
    expected = {str(i) for i in range(start, end + 1)}
    if not isinstance(slots, dict) or set(slots) != expected:
        actual = set(slots) if isinstance(slots, dict) else set()
        raise ValueError(f'Return exactly bar slots {sorted(expected, key=int)}; '
                         f'missing {sorted(expected-actual)}, extra {sorted(actual-expected)}.')
    result = instrumental_score(base)
    layer_ids = set(parts(base)) - {'melody', 'harmony'}
    for number, bar in slots.items():
        if not isinstance(bar, dict) or not {'chord', 'melody', 'harmony', 'layers'} <= set(bar) or set(bar) - {'chord', 'melody', 'harmony', 'layers', 'lyrics'}:
            raise ValueError(f'Bar {number}: include chord, melody, harmony and layers; this score is instrumental.')
        if not isinstance(bar['layers'], dict) or set(bar['layers']) != layer_ids:
            raise ValueError(f'Bar {number}: layers must contain exactly {sorted(layer_ids)}.')
        index = int(number) - 1
        result['bars'][index] = {field: deepcopy(bar[field]) for field in ('chord', 'melody', 'harmony')}
        for layer in result['layers']:
            layer['bars'][index] = deepcopy(bar['layers'][layer['id']])
        # Ignore stray model-added lyric annotations rather than turning them
        # into missing-lyric errors in already validated instrumental sections.
    return result


def apply_edits(score, data, *, allowed=None):
    """Apply to a copy; invalid or out-of-scope edits never mutate a valid score."""
    if not isinstance(data, dict) or not isinstance(data.get('edits'), list) or not isinstance(data.get('settings'), dict):
        raise ValueError('Return edits (list) and settings (object).')
    result, seen = instrumental_score(score), set()
    for edit in data['edits']:
        if not isinstance(edit, dict) or set(edit) != {'bar', 'part', 'value'}:
            raise ValueError('Each edit needs exactly bar, part, value.')
        number, part = edit['bar'], edit['part']
        if part == 'lyrics':
            raise ValueError('Lyric edits are disabled: return instrumental note edits only.')
        if type(number) is not int or not 1 <= number <= len(score['bars']) or not isinstance(part, str) or part not in parts(score) + ['chord']:
            raise ValueError('Edit must name an existing global bar and part.')
        target = (number, part)
        if target in seen or (allowed is not None and target not in allowed):
            raise ValueError('Duplicate edit or an edit outside the permitted repair target.')
        seen.add(target)
        if part in ('melody', 'harmony', 'chord'):
            result['bars'][number-1][part] = deepcopy(edit['value'])
        else:
            next(layer for layer in result['layers'] if layer['id'] == part)['bars'][number-1] = deepcopy(edit['value'])
    settings = data['settings']
    if allowed is not None and settings:
        raise ValueError('A bar repair cannot change global settings.')
    if set(settings) - {'tempo', 'key', 'melody_program', 'harmony_program', 'layer_programs'}:
        raise ValueError('Unsupported settings edit.')
    for field, value in settings.items():
        if field == 'layer_programs':
            if not isinstance(value, dict) or set(value) - {layer['id'] for layer in result.get('layers', [])}:
                raise ValueError('layer_programs must refer only to existing instruments.')
            for layer in result.get('layers', []):
                if layer['id'] in value:
                    layer['program'] = value[layer['id']]
        else:
            result[field] = value
    return result


def error_target(error, score):
    text = str(error)
    match = re.match(r'Lyrics bar (\d+):', text)
    if match:
        return int(match[1]), 'lyrics'
    match = re.match(r'Bar (\d+): (?:invalid )?(melody|harmony)', text)
    if match:
        return int(match[1]), match[2]
    match = re.match(r'Bar (\d+): invalid chord', text)
    if match:
        return int(match[1]), 'chord'
    match = re.match(r'Layer (.*), bar (\d+):', text)
    if match:
        layer = next((l for l in score.get('layers', []) if l['name'] == match[1]), None)
        if layer:
            return int(match[2]), layer['id']
    return None


class SectionComposer:
    def __init__(self, completion, validate, *, bars, meter, bar_ticks, retries=2, identity='Composer', stage=None):
        self.complete, self.validate = completion, validate
        self.bars, self.meter, self.bar_ticks, self.retries = bars, meter, bar_ticks, retries
        self.identity, self.stage = identity, stage
        self.trace, self.history = [], []
        self.design = None
        self.locked_settings = None

    def ask(self, phase, system, payload):
        if self.stage:
            self.stage(phase)
        messages = [dict(role='system', content=f'You are {self.identity}, one complete composer. ' + system),
                    dict(role='user', content=json.dumps(dict(stage=phase, **payload)))]
        entry = dict(phase=phase, request=deepcopy(payload))
        self.trace.append(entry)
        raw = self.complete(messages)
        entry['raw_response'] = raw
        self.history.extend(messages + [dict(role='assistant', content=raw)])
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            raise ValueError('Return one valid JSON object, not prose or fenced code.') from None

    def checked(self, score, *, partial=False):
        return self.validate(score, self.bars, self.meter, allow_silent_parts=partial)

    def repair(self, score, error, *, partial=False, phase='repair'):
        current, detail = deepcopy(score), error
        for _ in range(self.retries):
            target = error_target(detail, current)
            if target is None:
                raise SectionError(str(detail), self.trace)
            number, part = target
            value = (current.get('lyrics', [''] * self.bars)[number-1] if part == 'lyrics' else
                     current['bars'][number-1][part] if part in ('melody', 'harmony', 'chord') else
                     next(l for l in current['layers'] if l['id'] == part)['bars'][number-1])
            try:
                patch = self.ask(phase, 'Fix ONLY the named invalid part/bar. Return JSON '
                    '{"settings":{},"edits":[{"bar":N,"part":"id","value":corrected_value}]}. '
                    'Preserve the pitches and musical intent where possible. Do not rewrite other bars. ' + EVENTS,
                    dict(error=str(detail), target=dict(bar=number, part=part, value=value),
                         bar_context=current['bars'][number-1], ticks_per_bar=self.bar_ticks))
                current = apply_edits(current, patch, allowed={(number, part)})
                return self.checked(current, partial=partial)
            except (ValueError, TypeError) as next_error:
                detail = next_error if error_target(next_error, current) else ValueError(f'{detail}. Invalid repair response: {next_error}')
        raise SectionError(str(detail), self.trace)

    def compose(self, prompt, design, *, section_bars=4):
        self.design = deepcopy(design)
        score, metadata = None, None
        for start in range(1, self.bars + 1, section_bars):
            end, error = min(self.bars, start + section_bars - 1), None
            for attempt in range(self.retries + 1):
                try:
                    data = self.ask(f'section_{start}_{end}', SECTION_SCHEMA + MUSICAL_BRIEF,
                        dict(prompt=prompt, design=design, total_bars=self.bars, time_signature=self.meter,
                             ticks_per_bar=self.bar_ticks, bar_slots=[str(i) for i in range(start, end+1)],
                             locked_metadata=metadata, preceding_bars=score['bars'][max(0, start-3):start-1] if score else [],
                             preceding_parts={layer['id']: layer['bars'][max(0, start-3):start-1] for layer in score.get('layers', [])} if score else {},
                             previous_error=str(error) if error else None))
                    if score is None:
                        base = make_scaffold(data.get('metadata') if isinstance(data, dict) else None,
                                             self.bars, self.meter, self.bar_ticks)
                        self.checked(base, partial=True)
                    else:
                        base = score
                        if isinstance(data, dict) and 'metadata' in data and data['metadata'] != metadata:
                            raise ValueError('Later sections cannot change the locked instrument roster or metadata.')
                    candidate = section_score(base, data, start, end)
                    try:
                        self.checked(candidate, partial=True)
                    except ValueError as invalid:
                        candidate = self.repair(candidate, invalid, partial=True, phase=f'repair_section_{start}_{end}')
                    score = candidate
                    if metadata is None:
                        metadata = deepcopy(data['metadata'])
                    break
                except SectionError:
                    raise
                except (ValueError, TypeError) as invalid:
                    error = invalid
                    if attempt == self.retries:
                        raise SectionError(f'Section {start}-{end}: {invalid}', self.trace) from None
        try:
            self.checked(score)
        except ValueError as invalid:
            raise SectionError(str(invalid), self.trace) from None
        return score

    def revise(self, score, instruction, *, peer=None, agreed_plan=None, independent=False):
        error = None
        for _ in range(self.retries + 1):
            try:
                data = self.ask('self_review' if independent else 'negotiation_edits', EDIT_SCHEMA + MUSICAL_BRIEF,
                    dict(instruction=instruction, current_score=score_payload(score), peer_proposal=peer,
                         musical_design=self.design,
                         agreed_settings=self.locked_settings,
                         agreed_plan=agreed_plan, error=str(error) if error else None,
                         independent=independent, ticks_per_bar=self.bar_ticks))
                if not isinstance(data, dict) or set(data) != {'message', 'plan', 'accepts_peer_plan', 'settings', 'edits'}:
                    raise ValueError('Return exactly message, plan, accepts_peer_plan, settings and edits.')
                if not isinstance(data['message'], str) or not data['message'].strip() or not isinstance(data['plan'], list) or not data['plan'] or any(not isinstance(p, str) or not p.strip() for p in data['plan']):
                    raise ValueError('Return a nonempty message and musical plan list.')
                if type(data['accepts_peer_plan']) is not bool or (independent and data['accepts_peer_plan']):
                    raise ValueError('Use explicit boolean consent; independent self-review must use false.')
                candidate = apply_edits(score, data)
                if self.locked_settings and any(candidate.get(field) != value for field, value in self.locked_settings.items()):
                    raise ValueError('Key and tempo were already mutually agreed in the shared-direction phase. '
                                     'Keep agreed_settings unchanged and revise only the musical implementation.')
                try:
                    self.checked(candidate)
                except ValueError as invalid:
                    if error_target(invalid, candidate) is None:
                        raise
                    candidate = self.repair(candidate, invalid, phase='repair_edits')
                return data, candidate
            except SectionError:
                raise
            except (ValueError, TypeError) as invalid:
                error = invalid
        raise SectionError(f'Edits failed validation: {error}', self.trace)
