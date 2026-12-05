# LargeLanguageMusician

A research project exploring whether negotiation between two complete AI composers improves music compared with independent generation. Inspired by [ComposerX (Deng et al., 2024)](https://arxiv.org/abs/2404.18081).

**[Live project writeup and results](https://meijoo.github.io/LargeLanguageMusicians/)**

- **Composer A and B** each create complete instrumental compositions, including melody, harmony, rhythm, and instrumentation. They can negotiate a shared piece over at most six total discussion turns.
- **Composer C** explores song-design negotiation with UNC language models and audio generation through ElevenLabs Music.
- **ComposerX/** contains the original reference framework.

## Quick start

```bash
python3 -m venv .venv-composer
source .venv-composer/bin/activate
python -m pip install -r "Composer B/requirements.txt"
python -m composer_b.setup_audio
```

Configure `OPENAI_API_KEY`, `OPENAI_MODEL`, and `OPENAI_ENDPOINT` in a repository-root `.env` using your UNC subscription settings. Composer C audio generation additionally requires `ELEVENLABS_API_KEY`. Keep keys out of Git.

```bash
# Independent compositions
python -m composer_a --prompt "Write an upbeat Christmas song."
python -m composer_b --prompt "Write an upbeat Christmas song."

# A/B negotiation
python -m composer_b.negotiate --prompt "Write an upbeat Christmas song." --bars 16

# Composer C song generation
python -m composer_c --prompt "Write an upbeat Christmas song." --seconds 30
```

A/B independent outputs go to `Single Composition Results/A_#` or `B_#`; negotiated outputs go to `Negotiated Composition Results/AB_#`. Successful outputs include playable WAV files. Composer C saves MP3 recordings under `Composer C/results/`.

See the detailed guides for [Composer A](<Composer A/README.md>), [Composer B](<Composer B/README.md>), and [Composer C](<Composer C/README.md>).
