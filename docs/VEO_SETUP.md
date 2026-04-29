# Veo Setup (optional visuals source)

Veo is an **alternative** to the default Pexels background loop. Pexels is
free and good enough for most channels; Veo lets you generate on-brand loops
that no one else has.

## 1. Get a Gemini API key

1. Go to https://aistudio.google.com/apikey
2. Create a key (a Google Cloud project will be created implicitly)
3. Add to your local `.env`:
   ```
   GEMINI_API_KEY=AIza...
   ```

## 2. Install the optional dependency

```
pip install -e ".[veo]"
```

This only installs `google-genai` when you opt in — default installs stay lean.

## 3. Pricing (verify before enabling — Google updates this)

- **Veo 2** (what we use): ~$0.35-0.50 per generated second. An 8s clip ~= $3-4.
- **Veo 3 / Veo 3 Fast**: cheaper per second but bundles audio we don't need.

Check current pricing at https://ai.google.dev/gemini-api/docs/pricing — it
drifts.

## 4. Recommended workflow — generate once, reuse forever

Do NOT call Veo on every mix. Instead:

```
python -m scripts.veo_prep
```

This generates 3-5 reusable 8s loops into `assets/veo_loops/` for a one-time
cost of ~$15-30. Every mix after that picks a cached loop at zero API cost.

Edit the `PROMPTS` list in `scripts/veo_prep.py` to match your channel vibe
before running.

## 5. SynthID watermark (disclose it)

Every Veo output carries an **invisible SynthID watermark** identifying it as
AI-generated. You cannot remove it. YouTube may auto-label the video as
"Altered or synthetic content" — this is fine and expected; do not hide it.

## 6. Commercial use

Google's Gen AI ToS currently permits commercial use of Veo output (including
monetized YouTube uploads). **Verify the current ToS at
https://ai.google.dev/gemini-api/terms before monetizing** — policy has moved
fast in 2025-2026.

## 7. Enable Veo in config

Once the Pexels agent lands `visuals.source` in `config.yaml`:

```yaml
visuals:
  source: veo                    # pexels | veo
  veo_prompt: "cinematic cyberpunk Tokyo alley at night, seamless loop, no text, no people"
  veo_duration_sec: 8
```
