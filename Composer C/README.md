# Composer C

A separate prompt-to-song agent that generates finished music with sung lyrics
through ElevenLabs Music. It imports no code from ComposerX, Composer A or
Composer B. No sheet music, ABC, MIDI, negotiation or local synthesizer is involved.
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
