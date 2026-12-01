# Composer C

A separate prompt-to-song agent that generates finished music with sung lyrics
through ElevenLabs Music. It imports no code from ComposerX, Composer A or
Composer B. Direct generation uses no sheet music, ABC, MIDI or local synthesizer.
The optional negotiation command below adds two independent UNC song designers.
It uses Python's standard library, so there are no new Python dependencies.

## Configure once

Create an ElevenLabs API key with Music access and sufficient credits. Add these
lines to the existing repository-root `.env` (do not overwrite that file):

```dotenv
ELEVENLABS_API_KEY=your_elevenlabs_key
COMPOSER_C_MODEL=music_v2_5
```

The UNC/OpenAI key cannot authenticate to ElevenLabs. Your existing settings can
stay in the same `.env`; C reads only its own two settings. Exported environment
variables take precedence. The root `.env` is located relative to this script,
so C works even if launched from another directory.

## Generate

From the repository root:

```bash
source .venv-composer/bin/activate
python "Composer C/composer.py" --prompt "Write a fast upbeat Christmas pop song with original English lyrics, a catchy sung chorus, sleigh bells, bass and energetic drums." --seconds 60
```

`--seconds` is optional; otherwise the service chooses a duration. Supported
requested lengths are 3–600 seconds. Include style, mood, instruments, vocal
character, language and lyrical subject in your prompt. C adds instructions for
original sung lyrics and accompaniment; generated vocal delivery and wording
remain dependent on the music model.

Each run creates a fresh folder under `Composer C/results/C_#` containing:

- `song.mp3`: the generated track with vocals and instruments.
- `lyrics.txt`: lyrics returned with that generation, in section order.
- `song_details.json`: the provider's composition plan and song metadata.
- `prompt.txt`: your original prompt.
- `song.json`: model, requested duration, timestamps and run status; never keys.

For example, listen with `open "Composer C/results/C_1/song.mp3"` on macOS.
Music and lyrics are retrieved together through the detailed endpoint, using a
single generation request. The lyric file preserves section labels and repeated
choruses. These are the provider's composition lyrics, not an independently
verified transcription of the recording. If no lyrics are returned, the audio
is kept, `lyrics.txt` contains an availability notice, and `song.json` records
`lyrics_status: unavailable`. No existing songs are modified.

Use `--output-dir PATH` for a different results parent, `--model music_v2` for a
different supported model, or `--timeout 1200` for a longer request timeout.
Generation can take several minutes and uses your ElevenLabs credits. There is
no automatic generation retry after disconnects, because the provider may have
already processed the request. Failed runs retain their metadata and do not
publish a partial MP3.

## Offline checks

```bash
python -m unittest discover -s "Composer C/tests" -v
```

These tests mock the provider and do not spend credits. A live generation needs
your music-service key and enabled account access.

API reference: https://elevenlabs.io/docs/api-reference/music/compose-detailed

## Two designers, three recordings

```bash
python -m composer_c.negotiate --prompt "Write a fast upbeat Christmas song." --seconds 30
```

This uses your existing UNC key, deployment and endpoint plus the ElevenLabs key
in the same root `.env`. Both agents use the same UNC model with separate
conversation histories; both write complete lyrics and musical briefs.

1. Each agent independently proposes a full brief and exact section lyrics.
2. Each original proposal is sent to ElevenLabs once, creating two initial
   recordings before any peer revisions. Both use the same requested duration
   and music model as the eventual final track.
3. The agents exchange text proposals for up to six global turns. They negotiate
   genre, tempo, instruments, vocals, structure and lyrics. They do not listen to
   their recordings or claim audio-based evaluations.
4. Agreement requires consecutive explicit acceptances of the identical complete
   brief and composition plan, including lyrics. Equivalent-sounding proposals
   with changed words are not automatically treated as consent.
5. The accepted plan is sent directly to ElevenLabs once for the final recording,
   without another language-model rewrite. This is **three music generations**
   on success, using your ElevenLabs credits. Each initial draft is performed as
   its own unchanged plan. No extra regeneration is hidden in the workflow.

Every run creates `Composer C/negotiated_results/CC_#`:

```text
initial_1/song.mp3      Agent 1's original recording
initial_2/song.mp3      Agent 2's original recording
final/song.mp3          The mutually agreed song
negotiation.md          Readable discussion
negotiation.json        Full proposals, histories, repairs and recording status
agreed_brief.json       Accepted musical brief
agreed_composition_plan.json
```

Each recording folder also contains `brief.json`, `composition_plan.json`,
`planned_lyrics.txt` (the submitted lyrics), `lyrics.txt` (provider-returned
lyrics), and `song_details.json`. Keep these separate when evaluating whether
the generated performance implements the plan. No recording should be assumed
to implement every requirement just because its request succeeded.

Supply competing preferences using repeatable flags:

```bash
python -m composer_c.negotiate --prompt "Write a joyful homecoming song." --seconds 30 \
  --preference-1 "Acoustic guitar in the verses" \
  --preference-1 "Intimate warm singing" \
  --preference-2 "Driving drums in the chorus" \
  --preference-2 "A big energetic vocal hook"
```

Use equally sized preference sets for your planned experiment. Neither agent
has specialist ownership of lyrics, harmony or melody. No automatic preference
satisfaction or listener-quality scores are invented.

`--language-model` overrides the UNC deployment for both designers; `--music-model`
chooses `music_v2` or `music_v2_5` for all three performances. Chunk plans require
these v2 models. Sections are validated to total `--seconds` (default: 30).
`--max-turns` can reduce the six-turn limit, and `--output-dir` changes the parent.
`--plan-only` performs text negotiation and saves plans/lyrics without any audio
requests, and does not require an ElevenLabs key.

If no agreement is reached, the two initial recordings and discussion are kept,
and no final recording is requested. If a music request is interrupted, completed
tracks and all text plans remain. Music POSTs are never automatically retried;
starting another session creates new proposals and new generation requests.

Direct generation still works with `python "Composer C/composer.py" ...` or
`python -m composer_c ...`. ComposerX, A and B are not used by this workflow.

Plan format: https://elevenlabs.io/docs/eleven-api/guides/how-to/music/composition-plans
