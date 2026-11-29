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
requires consecutive acceptance flags and identical plans. Composer A produces
the final song after agreement; A and B now use the same local SoundFont
WAV renderer, including drum-kit playback. `--full-six-turns` keeps all six turns even after early agreement.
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

The negotiation controller still supplies a shared meter and 16-bar constraint
to both composers; those session constraints take priority during negotiation.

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

Lyric-bearing scores can place a single `w:` verse beneath the melody, with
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
