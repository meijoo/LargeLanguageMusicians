# Composer A

Composer A is the independent composer formerly named ComposerSingle. One model
writes melody and playable harmony together as a validated JSON score. It uses
configurable time signatures (4/4 by default), integer sixteenth-note durations,
and 1–64 bars (16 by default). Invalid
scores can be repaired by the same model up to the configured retry limit.
Temporary disconnects, interrupted reads and connection timeouts retry the same
model request up to three total attempts, waiting one then two seconds. These
transport retries do not consume validation repairs or negotiation turns.
Authentication and certificate failures are reported without retrying.

Run from the repository root with the existing environment and root `.env`:

```bash
source .venv-composer/bin/activate
python -m composer_a --prompt "Write a jazz and blues inspired piano song."
python -m composer_a --prompt "Write a gentle waltz." --time-signature 3/4
python -m composer_a --prompt "Write a lively jig." --time-signature 6/8
```

Every run saves into a new `Single Composition Results/A_#` folder. A and B have
independent counters. Existing folders are never reused, and deleted numbers
below the current maximum are not filled. `-o PATH` selects a different parent
folder; the numbered A folder is still created inside it.

Each result contains `composition.json`, `.abc`, `.mid`, `.wav`,
`composition.render.json`, and `run.json`. The stereo 44.1 kHz WAV uses the same
local General MIDI SoundFont renderer as B, including a two-second release tail.
There is no sine-tone fallback. If audio dependencies are missing, run
`python -m composer_b.setup_audio` in the active environment.
`--bars`, `--model`, and `--retries` retain their existing meanings. `--demo`
produces a fixed offline fixture rather than interpreting the prompt.

`--time-signature N/D` supports numerators 1–32 and denominators 1, 2, 4, 8,
or 16, including 2/4, 3/4, 6/8, 7/8, and 12/8. Every bar uses the chosen meter;
mixed meters and tuplets are not supported. Durations remain sixteenth-note
ticks (12 per bar in 3/4 or 6/8, 14 in 7/8). Tempo remains quarter notes per
minute in every meter. The JSON score, ABC, MIDI meter event, and WAV length
all use this time signature. Older JSON scores without `time_signature` retain
their original 4/4 interpretation. Select the meter explicitly with the flag;
the default remains 4/4 even if the prompt mentions a different meter.

```bash
python -m composer_a --prompt "Offline test" --demo -o /tmp/composer-check
python -m unittest discover -s "Composer A/tests" -v
```

UNC settings are read from `.env`: `OPENAI_API_KEY`, `OPENAI_MODEL`, and
`OPENAI_ENDPOINT=https://azureaiapi.cloud.unc.edu`. Azure-named aliases take
precedence. Shell variables override file values. Audio export requires the same local music21, NumPy, TinySoundFont and SF2
assets as Composer B. The original ComposerX directory is unchanged.

## Layered arrangements

Events may include `dynamic` (`ppp`, `pp`, `p`, `mp`, `mf`, `f`, `ff`, or `fff`)
and boolean `accent`. Dynamics persist within a part; accents affect one event.
ABC, MIDI and sampled WAV exports preserve these expressive markings.

When lyrics are requested, the optional `lyrics` field contains one string per
bar with one syllable per sounding melody event (rests are skipped). Spaces and
hyphens separate syllables; `*` extends a word onto another note. ABC exports
include an aligned `w:` verse. The WAV renderer plays instrumental backing.

The main melody and harmony can be joined by up to four additional `layers`: bass,
percussion, countermelody, pads or other instrumental colors. Each layer specifies
`name`, `program` (0–127), `percussion` (boolean), and `bars` (one event list per
bar). Events use the same `pitches` and sixteenth-note `ticks` fields. Every layer
bar fills the meter, with rests allowed for entrances and breakdowns. Old scores
without layers still work. Unpitched percussion uses GM drum keys 35–81 on MIDI
channel 10, with program 0; simultaneous hits belong in a single event.

Full-band and cinematic prompts now request bass, grooves, fills and additional
instrumental texture. Explicit solo or sparse requests take precedence.

```bash
python -m composer_a --prompt "Write a dramatic pirate score with brass, strings, bass, driving drums, cymbal crashes and contrasting sections."
```
