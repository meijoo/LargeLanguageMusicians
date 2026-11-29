"""Validate written ABC bar durations before a generated score is accepted."""

from fractions import Fraction
import re


def validate_measures(normalized_abc: str) -> None:
    """Check explicit bars, including tuplets/rests, and alignment across voices.

    Input uses the renderer's normalized voices. Inspect ABC tokens rather than
    inferred music21 measures: a converter may reinterpret a short first bar as
    a pickup or repartition uneven written measures.
    """
    from music21 import abcFormat

    sections = re.split(r'(?m)(?=^V:)', normalized_abc)
    headers, voices = sections[0], sections[1:]
    if not voices:
        raise ValueError('ABC score needs explicit voices for measure validation.')
    reference = None
    errors = []
    for index, voice in enumerate(voices, 1):
        handler = abcFormat.ABCHandler()
        try:
            handler.process(headers + '\n' + voice)
        except Exception as error:
            raise ValueError(f'Voice {index}: could not parse ABC: {error}') from error

        # music21 does not parse ABC multi-measure rests. Require explicit
        # lower-case rests rather than silently counting unsupported tokens.
        music = '\n'.join(line.split('%', 1)[0] for line in voice.splitlines()
                          if not re.match(r'^\s*[A-Za-z]:', line))
        music = re.sub(r'"[^"\n]*"|![^!\n]*!', '', music)
        if re.search(r'[ZX]', music):
            raise ValueError(f'Voice {index}: write multi-measure rests as explicit z rests in each bar.')

        meter = None
        elapsed = Fraction(0)
        duration = Fraction(0)
        has_events = False
        bars = []
        bar_notes = []

        def finish_bar():
            nonlocal elapsed, duration, has_events
            if not has_events:
                return
            number = len(bars) + 1
            if meter is None:
                raise ValueError(f'Voice {index}, bar {number}: missing metered time signature.')
            expected = Fraction(meter.barDuration.quarterLength)
            if duration != expected:
                delta = expected - duration
                detail = (f'Voice {index}, bar {number}: duration {duration} quarter notes; '
                          f'expected {expected} in {meter.ratioString}. '
                          f'{"Add" if delta > 0 else "Remove"} {abs(delta)} quarter-note beats.')
                if duration > 0:
                    factor = expected / duration
                    detail += (f' To keep all events and their relative rhythm, multiply EVERY '
                               f'note/chord/rest duration in this bar by {factor}; '
                               'do not change the global L: or already-correct voices.')
                    # Offer a literal replacement only for plain notes/chords,
                    # not tuplets or broken-rhythm groups with coupled lengths.
                    replacements = []
                    for note in bar_notes:
                        match = re.fullmatch(r"(\[[^\]]+\]|[_=^]*[A-Ga-gzx][,']*)(\d+)?(?:/(\d*))?", note.src)
                        if not match or note.activeTuplet or note.brokenRhythmMarker:
                            replacements = []
                            break
                        old = Fraction(int(match.group(2) or 1), int(match.group(3) or 2) if '/' in note.src else 1)
                        new = old * factor
                        suffix = ('' if new == 1 else str(new.numerator) if new.denominator == 1
                                  else f'{new.numerator}/{new.denominator}')
                        replacements.append(match.group(1) + suffix)
                    if replacements:
                        detail += ' Example corrected bar preserving pitches/event order: ' + ' '.join(replacements) + ' |.'
                units = {Fraction(note.activeDefaultQuarterLength).limit_denominator(1000000)
                         for note in bar_notes if note.activeDefaultQuarterLength is not None}
                if len(units) == 1 and next(iter(units)) > 0:
                    unit = next(iter(units))
                    detail += f' This equals {abs(delta) / unit} of the current L: note-length units.'
                    last = bar_notes[-1]
                    match = re.fullmatch(r"([_=^]*[A-Ga-gz][,']*)(\d*)", last.src)
                    if match and not last.activeTuplet and not last.brokenRhythmMarker:
                        old = int(match.group(2) or 1)
                        new = Fraction(old) + delta / unit
                        if new.denominator == 1 and new > 0:
                            replacement = match.group(1) + (str(int(new)) if new != 1 else '')
                            detail += f' Alternatively, changing the final {last.src} to {replacement} corrects the total without changing its pitch.'
                detail += ' Note/rest durations in quarter notes: ' + ' + '.join(
                    str(Fraction(note.quarterLength).limit_denominator(1000000)
                        * (Fraction(note.activeTuplet.tupletMultiplier()).limit_denominator(1000000) if note.activeTuplet else 1))
                    for note in bar_notes) + '.'
                errors.append(detail)
            bars.append((elapsed, duration, meter.ratioString))
            elapsed += duration
            duration = Fraction(0)
            has_events = False
            bar_notes.clear()

        for token in handler.tokens:
            if isinstance(token, abcFormat.ABCMetadata) and token.isMeter():
                if has_events:
                    raise ValueError(f'Voice {index}, bar {len(bars) + 1}: meter changes must occur at a bar boundary.')
                try:
                    meter = token.getTimeSignatureObject()
                except Exception as error:
                    raise ValueError(f'Voice {index}: invalid time signature {token.data}.') from error
            elif isinstance(token, abcFormat.ABCBar):
                if token.barType == 'repeat':
                    raise ValueError(f'Voice {index}: expand repeats into explicit bars.')
                finish_bar()
            elif isinstance(token, abcFormat.ABCNote):
                if token.inGrace:
                    continue
                length = Fraction(token.quarterLength).limit_denominator(1000000)
                if token.activeTuplet:
                    length *= Fraction(token.activeTuplet.tupletMultiplier()).limit_denominator(1000000)
                if length <= 0:
                    raise ValueError(f'Voice {index}, bar {len(bars) + 1}: notes and rests must have positive durations.')
                duration += length
                bar_notes.append(token)
                has_events = True
        finish_bar()
        if not bars:
            raise ValueError(f'Voice {index}: no complete measures.')
        if reference is None:
            reference = bars
        elif len(bars) != len(reference):
            errors.append(f'Voice {index}: has {len(bars)} bars; expected {len(reference)} to match voice 1.')
        else:
            for number, (actual, expected) in enumerate(zip(bars, reference), 1):
                if actual[2] != expected[2]:
                    errors.append(f'Voice {index}, bar {number}: meter or bar boundary does not match voice 1.')
    if errors:
        raise ValueError('\n'.join(errors))
