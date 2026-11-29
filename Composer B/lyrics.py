"""Validate a single lyric verse aligned to the melody's written bars."""
import re


def validate_lyric_bars(lyrics, note_counts):
    if not isinstance(lyrics, list) or len(lyrics) != len(note_counts):
        raise ValueError(f'Lyrics need exactly {len(note_counts)} bar strings.')
    for bar, (line, expected) in enumerate(zip(lyrics, note_counts), 1):
        if (not isinstance(line, str) or not line.strip()
                or any(ord(char) < 32 or char in '|:[]' for char in line)):
            raise ValueError(f'Lyrics bar {bar}: use one nonempty single-line lyric string.')
        syllables = re.findall(r'[^\s-]+', line)
        if len(syllables) != expected:
            raise ValueError(f'Lyrics bar {bar}: {len(syllables)} syllables for {expected} '
                             'sounding melody events; skip rests and split multisyllable words with hyphens.')
        if not re.search(r'[A-Za-z]', line):
            raise ValueError(f'Lyrics bar {bar} must contain sung words.')


def abc_lyric_bars(normalized_abc, required=False):
    """Read one w: verse with explicit | separators under the first voice."""
    from music21 import abcFormat

    sections = re.split(r'(?m)(?=^V:)', normalized_abc)
    if len(sections) < 2:
        if required:
            raise ValueError('Lyrics require a melody voice.')
        return None
    lines = re.findall(r'(?m)^w:[ \t]*(.*)$', sections[1])
    if not lines:
        if required:
            raise ValueError('Include original Christmas lyrics as w: text under the melody, '
                             'with one | separated lyric group per bar.')
        return None
    lyrics = [line.strip() for line in ' '.join(lines).split('|')]
    if lyrics and not lyrics[-1]:
        lyrics.pop()
    handler = abcFormat.ABCHandler()
    handler.process(sections[0] + '\n' + sections[1])
    counts, count, has_events = [], 0, False
    for token in handler.tokens:
        if isinstance(token, (abcFormat.ABCNote, abcFormat.ABCChord)):
            has_events = True
            if not re.match(r'[zx]', token.src):
                count += 1
        elif isinstance(token, abcFormat.ABCBar) and has_events:
            counts.append(count)
            count, has_events = 0, False
    if has_events:
        counts.append(count)
    validate_lyric_bars(lyrics, counts)
    return lyrics


def lyric_sheet(title, bars):
    """Rejoin syllables for a readable lyric sheet, grouped by four-bar phrase."""
    phrases = []
    for start in range(0, len(bars), 4):
        phrases.append('\n'.join(re.sub(r'\s*\*', '', line).replace('-', '')
                                  for line in bars[start:start + 4]))
    return title + '\n\n' + '\n\n'.join(phrases) + '\n'
