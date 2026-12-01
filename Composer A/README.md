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

New A/B generations are instrumental-only. They do not request lyrics, and
unexpected lyric annotations from a model are discarded without changing notes.
Existing lyric-bearing scores remain readable by the historical rendering tools.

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

## Plan, compose, then revise

New generations use three stages within the same complete composer:

1. A separate musical-design request plans the hook, sections, energy/texture,
   harmony, bass/drum groove, motif development and ending. Section ranges are
   validated for complete coverage without gaps or overlaps.
2. The agent fills numbered four-bar sections implementing that design. Code
   assembles the full score with exactly the requested number of bars per part.
3. A separate musical self-review proposes bar-specific edits for weak hooks,
   mechanical repetition, voice leading, register conflicts, breathing space,
   sectional contrast and cadence. Both score stages have bounded validation
   repairs. This is symbolic review, not audio listening or a listener rating.

Independent runs and initial negotiation drafts use the same development
workflow. Planning and self-review do not count toward the six peer turns.
For 16 bars, expect six model requests per composer before repairs: one plan,
four small sections, and one self-review. Negotiation adds its normal peer
responses. More, shorter requests reduce the amount of notation each response
must track; total wall-clock time is not guaranteed to decrease. Design/review traces are retained in result JSON/history.
The negotiated final score retains each composer's initial preparation under
`preparation`, distinct from the mutually accepted plan.

Main melody and harmony can rest for entire bars, while still filling the meter.
Each voice must sound somewhere; unused voices should be omitted. New generations do not include lyrics. Develop deliberate
instrument entrances, breaks, bass/kick interaction and variations rather than
adding layers indiscriminately.

Playback uses written dynamics/accents and supports ABC `.C` staccato; A events
can use `"articulation":"staccato"`. Lead, bass and drums stay centered while
supporting parts get modest stereo separation. No random timing jitter is added.
To use your own compatible General MIDI SF2, set `COMPOSER_SOUNDFONT` in the shared
root `.env` to an existing local file. Both agents use that same library; the
bundled library remains the default. No replacement library is downloaded.

For longer development, use `--bars 32` with A or the negotiation command.
For standalone B include the desired length in the prompt. For a controlled
legacy ablation, `--draft-only` uses the older whole-score draft workflow; use the
same setting in both experimental conditions. The negotiation flag applies to
both composers. Normal generation enables the new workflow automatically.

```bash
python -m composer_a --prompt "Write a cinematic pirate cue with a recurring brass hook, sparse opening, driving bass and drums, contrasting middle, and a developed final return." --bars 32
python -m composer_b.negotiate --prompt "Write a cinematic pirate cue with a recurring brass hook, sparse opening, driving bass and drums, contrasting middle, and a developed final return." --bars 32
```

A musical self-review can fail technical validation even when the original draft
is valid. After its bounded repairs are exhausted, the agent now retains that
validated draft and prints a warning. The quality trace records
`review_status: failed_retained_valid_draft` and the review errors. Both composers
use this same rule in standalone and negotiated runs. Invalid initial drafts
still fail, and this fallback never supplies peer acceptance or an agreement.
Rhythm-repair hints prefer one integer-duration correction or simple binary
scaling, rather than introducing unusual denominators across an entire bar.

## Numbered sections and local edits

Default generation now uses `composition_sections.py`. Each request fills exact
GLOBAL bar slots (1–4, 5–8, etc.), with the full song design and preceding phrase
as context. The first section establishes instrument ids and programs; later
sections keep that roster. Code owns the full-length arrays for every part, so
an extra guitar bar cannot be silently appended. There is no three-part limit.
A missing/extra slot retries only that section. A bad duration/pitch in an otherwise
structured section requests a replacement for that named part and bar only.
Repairs cannot modify any other bar or global setting. Each scope has a bounded
repair budget, and malformed sections are never published as valid music.

Self-review and default negotiation now return `edits` referencing existing bar
numbers and instrument ids, plus optional tempo/key/program settings. All edits
are applied to a copy and validated before replacing the current score. An
invalid review falls back to the valid assembled draft. Peer acceptance remains
explicit and exact; technical fixes cannot supply consent. The final agreed
composition is implemented through the same edit mechanism.

Both agents now have the model write numbered note events and let code handle
notation assembly. B still exports and exchanges full ABC, JSON, MIDI and WAV;
it no longer has to type a complete ABC score during every default model reply.
Trace data includes section requests, local repairs and edit proposals in result
JSON or negotiation diagnostics. Existing result files are not rewritten.

For the planned test:

```bash
python -m composer_b.negotiate --prompt "Write a pop song with a catchy melody and soulful bridge." --bars 16
```
