# Bass Boost Studio

A build-to-earn pipeline for bass-boosted music videos. Pulls royalty-free
tracks from **NoCopyrightSounds (NCS)**, **Pixabay Music**, and the **YouTube
Audio Library**, applies a tuned parallel-bass boost chain, renders a
1920×1080 video with beat-synced visuals, auto-generates the thumbnail,
title, description (with required attribution), and tags using Claude, and
uploads as public to a connected YouTube channel (currently
[808 Highway](https://youtube.com/@808highway)).

> The first full mix rendered + uploaded by this pipeline:
> <https://youtu.be/x-yIc1V8DdM>

## Why "build-to-earn"

Most bass-boost channels upload copyrighted tracks and earn $0 because
Content ID routes all ad revenue to the rights-holder label. A handful of
channels (MrSpidera-class, car-music compilation channels) only use tracks
from labels that license to creators — NCS, Uppbeat, Pixabay Music, YouTube
Audio Library — and *keep* their ad revenue. This pipeline enforces that
constraint at ingest: if a track isn't in the licensed library, it can't be
used.

Every track in `library/` carries a `<file>.license.json` sidecar that
captures:

- `source` — which catalog it came from
- `license` — e.g. `NCS-Creator-License`, `CC0`, `YT-Audio-Library`
- `attribution_required` — whether the description must credit the artist
- `attribution_text` — pre-formatted credit block to concatenate

The metadata generator reads these and assembles the description. If a
track's attribution is missing, the pipeline refuses to render that mix.

## The bass-boost chain (V3: parallel-bass)

Earlier versions ran a full-band compressor after a static +8 dB low-shelf.
Two problems emerged from reference analysis and user feedback:

1. **Vocals ducked on every kick.** A full-band compressor triggered by the
   boosted bass compressed vocals + mids too — listenable on speakers, not
   on headphones.
2. **"Bass forward" is a contrast effect, not more sub.** `research/auto_learn.py`
   analyzed median spectrum deltas between originals and boosted-YouTube
   uploads for Dance Monkey / Faded / Alone: sub was +1.4 dB (basically
   unchanged), mids were **−6.7 dB**. The perceived lift comes from cutting
   the mids, not boosting the bass.

So the current chain splits the signal:

```
               ┌─ [dry]  full-band, uncompressed (preserves vocal dynamics)
[input] split ┤                       └─ vocal dip −2 dB @ 350 Hz
               │                       └─ mid-scoop −4 dB @ 700 Hz (Q=1.0)
               └─ [bass] lowpass 250 Hz → +4.5 dB shelf @ 85 Hz → asubboost →
                                          parallel compressor (3:1)
 amix → brickwall limiter (8:1) → loudnorm I=−12 TP=−1 LRA=11
```

Plus an optional **sub-bass synthesis** pass (see `src/sub_synth.py`) that
detects kick onsets via librosa and layers a 50 Hz sine on each hit — this
is the chest-thump frequency phone speakers can't reproduce from the
original mix alone.

All parameters live in `config.yaml` under `boost:` — no code edits needed
to re-tune.

## Visuals

`src/visualize.py` composes the final 1920×1080 video:

- **Background:** a loop picked from `assets/manual_loops/` (buckets like
  `train_`, `car_pov_`, `cyberpunk_`, `sunset_`) or fetched from Pexels.
- **Center logo:** vinyl-disk PNG rotating slowly (6°/min default).
- **Intro card:** title card at the start (configurable duration + blur bg).
- **Corner overlay:** channel name, always visible.
- **Track lower-third:** per-track "Artist — Title" banner at each track
  boundary in mix mode.
- **Drop pulse:** zoom bump on detected drops (`src/drops.py`) — ramp-in
  before the drop, hold on hit, ramp-out after. Restrained by default
  (5% zoom peak).

## Architecture

```
              ┌────────────┐
              │  discover  │   scrapers: NCS, Pixabay, (YT-AL stub)
              │  (weekly)  │   → library/<source>/<track>.mp3 + .license.json
              └─────┬──────┘
                    ▼
┌─────────────┐  ┌──────┐   ┌─────────┐   ┌───────────┐   ┌───────────┐
│   library/  │─▶│ mix  │──▶│  boost  │──▶│ visualize │──▶│ thumbnail │
│ (licensed)  │  │xfade │   │(V3 chain)│   │(1920x1080)│   │   (PIL)   │
└─────────────┘  └──────┘   └─────────┘   └─────┬─────┘   └─────┬─────┘
                                                │               │
                                                ▼               ▼
                                          ┌─────────────────────────┐
                                          │  metadata (Claude)      │
                                          │  title / desc / tags /  │
                                          │  chapter timestamps     │
                                          └────────────┬────────────┘
                                                       ▼
                                           review_queue/<ts>/   ──▶  scripts/approve.py
                                                                     (YouTube Data API v3)
                                                                     ──▶  uploaded/<ts>/
```

## Layout

```
src/
  config.py       paths.py
  library.py      discover.py      # licensed-only track library + scrapers
  boost.py        sub_synth.py     # V3 parallel-bass chain + kick-synced sub layer
  drops.py                         # drop-region detection for drop_pulse
  mix.py                           # track selection + crossfaded concat + chapter map
  visualize.py    thumbnail.py     # 1920x1080 renderer + PIL thumbnail composer
  metadata.py                      # Claude-generated title/desc/tags/chapters
  main.py                          # orchestrator
  upload.py                        # YouTube Data API v3 upload (public default)
  review.py                        # review_queue/ entry helpers
  visuals_fetch.py                 # Pexels fallback
  visuals_manual.py                # buckets under assets/manual_loops/
  visuals_veo.py                   # optional Google Veo 2 generator (see docs/VEO_SETUP.md)
scripts/
  discover_refresh.py   # run the scrapers; update library/
  preview.py            # render a short preview (cheap smoke test)
  approve.py            # walk review_queue/, approve (upload) / reject / skip
  oauth_setup.py        # one-time Google OAuth flow for YouTube upload
  generate_logo.py      # regenerate assets/channel_logo.png
  veo_prep.py           # Veo 2 prep (optional)
research/
  experimental_pipeline.yaml  # sandbox config for A/B tuning
  render_experimental.py      # renders short previews using the sandbox config
  auto_learn.py               # spectrum-delta analysis vs. reference uploads
  ab_genres.py                # A/B across language/genre buckets
library/
  ncs/       pixabay/       manual/    # licensed tracks + sidecar json
assets/
  manual_loops/     images/     fonts/
  channel_logo.png  channel_banner.jpg  ABOUT_PAGE.md
output/     review_queue/     uploaded/     credentials/
config.yaml     .env.example
```

## Quickstart

```bash
cd bass-boost-studio
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[upload]'

cp .env.example .env
# Fill ANTHROPIC_API_KEY, YT_API_KEY, PEXELS_API_KEY, TELEGRAM_*.

# 1. Populate the licensed library (scrapes NCS + Pixabay):
python -m scripts.discover_refresh

# 2. Smoke test — render a short preview:
python scripts/preview.py

# 3. Full run — renders a mix and queues it to review_queue/:
python -m src.main
```

## Connecting a YouTube channel

Uploads use the YouTube Data API v3 via an OAuth Desktop client.

```bash
# One-time: download client_secret.json from Google Cloud Console → OAuth
# Desktop client, save as credentials/client_secret.json.

# Run the consent flow — a browser will open. Pick the channel you want
# uploads to land on.
python scripts/oauth_setup.py
```

This produces `credentials/token.json`, which auto-refreshes thereafter.
Re-run `oauth_setup.py` only if the `SCOPES` list changes or the refresh
token is revoked.

If your OAuth consent screen is in "Testing" mode, refresh tokens expire
after 7 days. Set the consent screen to "In production" in Cloud Console
to get long-lived refresh tokens.

## Approving + uploading

```bash
# Walk the queue interactively.
python scripts/approve.py

# Upload a specific queued entry (public by default):
python scripts/approve.py 20260429_033958

# Upload as unlisted to stage first:
python scripts/approve.py 20260429_033958 --unlisted

# Reject:
python scripts/approve.py 20260429_033958 --reject
```

On upload the entry directory is moved from `review_queue/` to `uploaded/`
and annotated with `youtube_video_id.txt`. Thumbnails are uploaded
separately after the video insert returns an id.

## Research / tuning

`research/` is a lab bench isolated from the production config:

- `research/auto_learn.py` — downloads reference songs, computes spectrum
  deltas between originals and boosted-YouTube uploads, writes
  `research/analysis/auto_learn_<date>.json`.
- `research/experimental_pipeline.yaml` — experimental boost params; mirrors
  `config.yaml` but can diverge.
- `research/render_experimental.py` — renders a short preview using the
  experimental params, writes to `research/previews/exp_<ts>.mp4`.
- `research/ab_genres.py` — renders A/B pairs across language/genre
  buckets to confirm a chain change works beyond a single song.

Workflow: change `experimental_pipeline.yaml` → run `render_experimental`
→ listen → note in the yaml's `notes:` block → if confirmed, copy the
winning values into `config.yaml` manually.

## Non-goals

- Uploading copyrighted tracks. The discovery step refuses non-licensed sources.
- Real-time streaming. This is batch: render → review → publish.
- Originating music. We remix, boost, and visualize; we do not compose.

## Policy notes

- **NCS license:** free use on YouTube with mandatory attribution (artist
  name, track title, NCS release link). Baked into `metadata.py`.
- **Pixabay Music:** CC0 / Pixabay content license — no attribution
  required, but we include it anyway as a good-citizen signal.
- **YouTube Audio Library:** some tracks require attribution, some don't.
  The YT-AL scraper is stubbed — Google does not expose a clean API, so
  until we decide to invest in scraping it, treat this source as manual:
  drop files into `library/manual/` with a hand-written `license.json`.
- **Synthetic-media disclosure:** not set on Bass Boost mixes because the
  output is not AI-generated — the source music is licensed and we add EQ
  + visuals. (The Shorts-bot uses a separate upload path and sets the
  disclosure flag there.)

## Credentials — what lives in `credentials/`

- `client_secret.json` — OAuth Desktop client from Google Cloud Console.
  Gitignored.
- `token.json` — generated by `scripts/oauth_setup.py`; auto-refreshed by
  `src/upload.py`. Gitignored.

Never commit either file.

## License

Your pipeline code: choose whatever you want (MIT is fine). The audio
content flowing through it carries its own licenses — those are documented
per-file in `library/*/*.license.json`.