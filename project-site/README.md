# Music, in dialogue

Static GitHub Pages research writeup for LargeLanguageMusicians. No build step or credentials are required to serve the site.

```sh
python3 -m http.server 8080 --directory project-site
```

Open http://localhost:8080. The public deployment serves this directory's contents at the root of the repository's `gh-pages` branch.

The report distinguishes the submitted research plan, development artifacts, and unmeasured perceptual outcomes. Do not replace pending results with inferred or invented ratings. Recorded model labels and settings differ across the exploratory runs.

`data/results-summary.json` contains a whitelisted inventory and source hashes; raw conversations and provider errors are intentionally excluded. `data/ab31-score.json` omits generation histories and retains musical notes, the agreed plan, and agreement status. Audio previews are consistent MP3 conversions of existing WAVs, with no new music generation. They are illustrative outputs from different harness versions, not a controlled comparison.

The [deployed A/B implementation snapshot](https://github.com/meijoo/LargeLanguageMusicians/tree/gh-pages/code) is maintained separately on the `gh-pages` branch. See its README for setup. The website source in this folder links to that existing snapshot; the A/B source copies are not included in this branch's website commit. The project repository contains the original ComposerX and other experiments.

To refresh the inventory from a full project checkout, run `python3 project-site/tools/build_evidence.py`. Re-encode previews with the same ffmpeg settings for both files. Review the text and counts before redeploying.
