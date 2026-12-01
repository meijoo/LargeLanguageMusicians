# A/B implementation snapshot — December 1, 2026

This directory preserves the A/B code discussed in the project report, including local development changes based on repository commit `67c1acd3`. It is a source snapshot, not a claim that the same files are on `main`. File hashes are in [../data/code-snapshot.json](../data/code-snapshot.json).

Both agents are complete instrumental composers. They share a section-based numeric-score engine and local SoundFont rendering. No credentials, raw model histories, generated results folders, or SoundFont binary are included here. The separate Composer C experiment is not part of this snapshot.

From this directory, create an environment and install dependencies:

```sh
python3 -m venv .venv-composer
source .venv-composer/bin/activate
python -m pip install -r "Composer B/requirements.txt"
python -m composer_b.setup_audio
```

Create a local `.env` in this directory with the existing UNC subscription configuration. Use the exact deployment alias available for your key; `gpt-6.1-luna` was the proposed model, not a verified available deployment.

```dotenv
OPENAI_API_KEY=your_unc_subscription_key
OPENAI_MODEL=your_enabled_deployment_alias
OPENAI_ENDPOINT=https://azureaiapi.cloud.unc.edu
```

Azure aliases (`AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT`, `AZURE_OPENAI_ENDPOINT`) take precedence. Use one naming scheme consistently. Never commit `.env`.

Run a complete independent composition or a fresh negotiation:

```sh
python -m composer_a --prompt "Write a pop song with a catchy melody and soulful bridge." --bars 16
python -m composer_b --prompt "Write a pop song with a catchy melody and soulful bridge."
python -m composer_b.negotiate --prompt "Write a pop song with a catchy melody and soulful bridge." --bars 16 --debug
```

The negotiation defaults to 16 bars in 4/4, fresh independent drafts, shared-direction negotiation, then targeted score edits within six global discussion turns. A fallback after no agreement is explicitly labelled; it is not a negotiated success. `--no-fallback` disables this playable fallback. `--debug` retains diagnostic histories locally. Generation, repair, and review calls are additional to the six discussion turns and can incur provider cost.

Key files:

- `composition_sections.py`: section assembly, integer note durations, targeted repairs, and edits.
- `composition_development.py`: musical planning and self-review instructions.
- `Composer A/composer.py`: independent A composer and score/export functions.
- `Composer B/agent.py`: complete B composer with an AutoGen interface.
- `Composer B/shared_brief.py`: shared base and musical-direction negotiation.
- `Composer B/negotiate.py`: orchestration, consent checks, export, and labelled fallback.
- `Composer B/render_audio.py`: conversion and SoundFont rendering.

Existing offline tests can be run with:

```sh
python -m unittest discover -s "Composer A/tests"
python -m unittest discover -s "Composer B/tests"
```

Original project: https://github.com/meijoo/LargeLanguageMusicians
