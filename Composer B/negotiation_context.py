"""Shared debate guidance and computed playback facts for peer proposals."""
import json

from .render_audio import _prepare_voices


NEGOTIATION_RULES = (
    'Only explicit user requests and session constraints are requirements. Your '
    'independent draft key, tempo and form are negotiable preferences, not specifications. '
    'Once a shared direction is accepted, use the common working score and agreed '
    'direction; do not defend your old independent score as a binding requirement. '
    'Negotiate a musical arrangement, not a serialization format. Keep plan items '
    'about sounding tempo in quarter-note BPM, tonality, form, instrumentation, '
    'groove, motifs and specific musical compromises. Keep JSON/ABC, L: units, '
    'voice IDs, numeric pitch encodings and repair instructions out of the plan. '
    'Each composer keeps its own output schema while implementing the same plan. '
    'ABC octave spellings are valid on channel 10: =C,, is MIDI 36 kick, =D,, is '
    '38 snare, ^F,, is 42 hi-hat, ^A,, is 46 open hi-hat, ^C, is 49 crash. '
    'Use the supplied computed playback facts to check actual pitches and tempo. '
    'Q:1/8=176 is 88 quarter-note BPM; Q:1/4=176 is 176 quarter-note BPM. '
    'When writing a new tempo use Q:1/4=number and describe it in quarter-note BPM. '
    'Do not reject a plan because its score uses different equivalent notation. '
    'A required critique does not mean finding a new objection every turn. '
    'State remaining musical conflicts concretely; distinguish preferences from '
    'technical defects. Retain settled compromises unless a concrete problem '
    'requires changing them. If no substantive conflict remains, explicitly accept '
    'and copy the exact peer plan verbatim rather than rewriting equivalent items. '
    'Never claim consent from the peer or force agreement at the turn limit.'
)


def playback_facts(abc):
    """Read sounding pitches and tempo using the same parser as WAV rendering."""
    from music21 import converter, tempo

    normalized, programs = _prepare_voices(abc)
    score = converter.parseData(normalized, format='abc')
    marks = list(score.recurse().getElementsByClass(tempo.MetronomeMark))
    bpms = sorted({float(mark.getQuarterBPM()) for mark in marks if mark.getQuarterBPM() is not None})
    voices = []
    for index, (part, (program, channel)) in enumerate(zip(score.parts, programs), 1):
        pitches = sorted({int(p.midi) for element in part.recurse().notes for p in element.pitches})
        voices.append(dict(voice=index, program=program, percussion=channel == 9,
                           drum_keys=pitches if channel == 9 else [],
                           pitch_range=[min(pitches), max(pitches)] if pitches else [],
                           quarter_note_beats=float(part.duration.quarterLength)))
    return dict(quarter_note_bpm=bpms, voices=voices,
                note='Computed playback facts; musical quality and plan implementation still require review.')


def peer_packet(response):
    return (response.to_json() + '\n\nComputed playback facts (same parser as the renderer):\n'
            + json.dumps(playback_facts(response.abc)) + '\n\n' + NEGOTIATION_RULES)
