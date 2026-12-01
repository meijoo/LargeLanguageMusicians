# Composer B

Composer B is the complete composer formerly named negotiating_composer. It
composes all musical roles together and can critique, revise, and negotiate with
Composer A. Its AutoGen agent returns a complete ABC score, rationale, implemented
plan, and an explicit acceptance flag. It retains conversation history and uses
strict structured output. No specialist melody or harmony agents are created.

Generated responses are checked before they enter conversation history: every
written bar must fill its meter, and voices must have the same bar count and
matching meters and bar boundaries. Validation counts sounding chords, rests,
tuplets, and broken rhythms. Incomplete bars (including pickups), repeat
shorthand, and unsupported multi-measure rests are rejected with voice/bar
diagnostics. This validates generated music; the standalone audio renderer
still preserves existing scores as written, including uneven endings.

Run from the repository root:

```bash
source .venv-composer/bin/activate
python -m composer_b --prompt "Write a jazz and blues inspired piano song."
```

Each independent run creates `Single Composition Results/B_#` with a fresh number.
It saves ABC, JSON, MIDI, WAV, and rendering metadata. The WAV uses local General
MIDI SoundFont instruments. Each voice keeps its instrument, pitches, timing,
and rests. No API call is made for audio rendering.

To negotiate a song between Composer A and Composer B:

```bash
python -m composer_b.negotiate --prompt "Write a jazz and blues inspired piano song."
python -m composer_b.negotiate --prompt "Write a gentle waltz." --time-signature 3/4
```

Each session creates `Negotiated Composition Results/AB_#`. Successful sessions
keep only `composition.wav`, `composition.mid`, `composition.json`,
`composition.abc`, `composition.render.json`, and the readable discussion in `negotiation.md`. Add `--debug`
to retain initial drafts, `A_conversation.json` (A’s conversation and run metadata),
`B_conversation.json` (B’s conversation), raw replies,
and JSON negotiation logs after success. The redundant `single_history.json` is
never generated. Diagnostics are always retained while
generation is running and if it fails; cleanup happens only after success.
Existing result folders are not changed. A speaks on odd
turns, B on even turns, up to six global negotiation turns. Mutual agreement
requires consecutive acceptance flags and identical plans. The composers jointly update one shared working score after agreeing on a
direction. The accepted score is exported with the shared local SoundFont WAV
renderer, including drum-kit playback. `--full-six-turns` keeps all six turns even after early agreement.
Failed sessions retain their logs and allocated number, preserving every attempt.

`-o PATH` overrides the result parent for either command; a new `B_#` or `AB_#`
child is still created automatically. A and B counts are independent. Never reuse
an older folder to start a new session.

For a new installation:

```bash
python -m pip install -r "Composer B/requirements.txt"
python -m composer_b.setup_audio
cp -n "Composer B/.env.example" .env
```

The root `.env`, existing virtual environment, and `.composerx-audio` cache retain
their existing locations. Configure your UNC key, exact deployment alias in
`OPENAI_MODEL`, and `OPENAI_ENDPOINT=https://azureaiapi.cloud.unc.edu`. Azure
aliases take precedence, shell values override `.env`, and `--model` overrides
the configured model for an independent B run.

Python imports use the small root launchers to support folder names with spaces:

```python
from composer_b.agent import NegotiatingComposerAgent
agent = NegotiatingComposerAgent(name="Composer B")
draft = agent.compose("A hopeful piano piece")
# Later: agent.respond(peer_message, turn=2), agent.finalize(agreed_plan)
```

```bash
python -m unittest discover -s "Composer B/tests" -v
```

The original ComposerX directory is unchanged. Historical result logs are retained
verbatim when moved, so they can contain the former composer names and paths.

## Instrument selection

B chooses General MIDI instruments from your musical prompt. Explicit requests
are followed; otherwise the model chooses instruments suited to the style and
mood. Acoustic piano is permitted, and no automatic electric-piano substitution
is applied. Negotiation gives both composers the same instrument guidance and
does not force Composer A to use piano. Existing results are preserved.

## Validation repairs

B now allows two error-guided repair attempts after an invalid response, matching
A's default allowance. Each retry includes the previous model reply and exact
validation error and asks to preserve the prompt, musical intent, unaffected
passages, instrument restriction, and any agreed plan. Repairs use the same
conversation and do not consume additional negotiation turns. API errors and
audio-rendering failures are not model repair triggers.

Use `--repair-retries 0` to disable independent-run repairs, or choose 0–5. The
negotiation controller uses B's default two repairs and has no outer blind retry
loop. Successful independent `composition.json` files include `generation_stats`
and `generation_log`. Exhausted attempts save `failed_response.txt` and
`failed_repairs.json`. Negotiation logs include B's statistics and repair records;
the readable discussion retains the call/repair counts even without `--debug`.
The counters describe logical model requests, not SDK-level network retries.

## Prompt-led musical settings

For independent Composer B runs, the model chooses tempo, meter, key, length,
and form from the musical prompt whenever you leave a setting unspecified.
Its instructions contain no fixed tempo or meter example and no default bar
count. Explicit requests take priority, and B explains its choices in its
message and plan. These choices are generated by the model, not randomized
or forced to differ on every run. Existing scores are unchanged.

The negotiation controller supplies a shared meter and bar count to both
composers (16 bars by default, adjustable with `--bars`). Those constraints
take priority during negotiation.

## Richer arrangements and percussion

Full-band, cinematic and beat-driven requests encourage 4–6 voices: melody,
harmony, a distinct bass, percussion and additional instrumental color. Solo,
sparse and explicit instrumentation requests take precedence. The composer is
asked to vary grooves, add fills and develop contrasting sections.

Use one drum-kit voice with `%%MIDI channel 10` and `%%MIDI program 0`.
Its pitches are absolute GM drum keys (36 kick, 38 snare, 42 closed hi-hat,
46 open hi-hat, 49 crash); use explicit accidentals so the tune's key signature
does not change drum selection. Combine simultaneous hits in ABC chords. The
renderer selects the SoundFont percussion bank, so these are drum sounds.
Both standalone and negotiated outputs support these arrangements.

For different instrument levels, place `%%MIDI control 7 N` in each ABC voice,
with `N` from 0 to 127. The renderer preserves this channel volume in both MIDI
and WAV and records the values in `voice_midi_volumes` in the rendering metadata.
Use one fixed channel volume per voice.

Written ABC dynamics (`!ppp!` through `!fff!`, including `!mp!` and `!mf!`)
and accents (`!>!` or `!accent!`) also affect note velocities in MIDI and WAV.
Dynamics persist within a voice, while accents apply to one event. The rendering
metadata lists the resulting explicit note velocities for each voice.

New A/B generation and negotiation are instrumental-only. Lyric edit requests
are rejected and unexpected section lyric annotations are discarded. This avoids
late-added lyrics invalidating earlier instrumental sections, as happened in AB_30.
Composer C remains a separate sung-song workflow.

Historical lyric-bearing scores can place a single `w:` verse beneath the melody, with
`|` separating lyric bars and spaces/hyphens separating syllables. Validation
checks one syllable per sounding melody event, skipping rests. `*` can extend
a word onto another note. The SoundFont WAV remains instrumental backing.

## Synthetic sung vocal editions

On macOS, install the optional vocal dependencies in the Python 3.11 composer
environment and render existing lyric-bearing results:

```bash
python -m pip install -r "Composer B/requirements-vocals.txt"
python -m composer_b.render_vocals "Single Composition Results/A_12" "Single Composition Results/B_10" "Negotiated Composition Results/AB_17"
```

Each input gets a new numbered result folder. Its `composition.wav` includes
electronic synthetic singing, using the score's lyric syllables, pitches,
durations and velocities. `composition.vocals.wav` isolates the vocal track;
`composition.instrumental.wav` retains the original backing. Existing results
are preserved. The macOS Samantha voice supplies syllable timbre, while WORLD
resynthesis sets the melody and stretches vowels. This sounds synthetic rather
than like a recorded singer. Vocal editions retain the original six-turn
discussion; this rendering step does not generate another negotiation.

Add `--joyful` for buoyant note shaping, restrained pitch lifts and vibrato,
and a slightly brighter timbre. The melody register and written section
dynamics are retained, including the softer middle. These remain electronic
synthetic vocals.

Negotiation compares musical plans independently of JSON/ABC encoding. Each
proposal includes computed playback facts: quarter-note BPM, instrument programs,
pitch ranges and actual drum keys. For example, `Q:1/8=176` is 88 quarter-note
BPM, and MIDI kick 36 is ABC `=C,,` (38 snare `=D,,`, 42 hi-hat `^F,,`,
46 open hi-hat `^A,,`, 49 crash `^C,`). Equivalent notation is not a reason
to reject a plan. Agents retain settled compromises and can accept without
inventing another critique. Technical repairs preserve the original full musical
plan and explicit acceptance decision; a repair cannot substitute a repair
checklist or change consent. Missing or invalid fields still require correction.
The six-turn limit and explicit mutual-acceptance requirement remain in effect.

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

## Shared direction before bar edits

Normal negotiation first asks the two composers to agree on a common reference.
Only the original user prompt and session meter/bar count are requirements;
each independent draft's key, tempo and form are labelled negotiable preferences.
They choose draft A or B as the base (its actual key, sections and instrument
roster), agree a quarter-note tempo, and propose a musical plan with contributions
from both. Each composer has a separate brief-discussion history. Two consecutive
explicit acceptances of the identical brief are required.

Both then receive the selected numeric score and shared design. After every bar
turn, the current score is passed to the next composer, so they edit the same bar
numbers and sections instead of defending two incompatible arrangements. The
accepted key and tempo stay fixed during implementation; later edits cannot
silently reopen those decisions. This reduces the G-major/96-BPM versus
B-flat/88-BPM deadlock seen in AB_29 without automatically choosing either side.

Brief discussion and score editing share the existing six-GLOBAL-turn budget;
there are no hidden extra debate turns. On final mutual plan acceptance, the
current validated score is rendered directly; no extra model rewrite follows it.
`composition.json` records `mutual_agreement: true`, the shared direction and the
final agreed plan. The readable discussion includes the brief phase.

If the turn limit ends without final agreement, normal mode still saves a
playable **unagreed fallback** in `fallback/composition.wav`, with its source and
`mutual_agreement: false` in JSON. Before a shared brief exists this is A's valid
independent draft; after brief agreement it is the accepted base/tempo snapshot,
not later unaccepted edits. It is not labelled a negotiated success and should
be excluded from negotiated-success ratings in the experiment. Discussion and
initial diagnostics remain available. No additional model call is used to
invent a fallback consensus.

For strict experimental runs, add `--no-fallback`: lack of agreement produces no
final recording and exits with code 2. `--draft-only` retains the legacy workflow
for the existing ablation. API/validation failures remain failures and may still
prevent a recording; fallback applies to completed debates without consensus.
