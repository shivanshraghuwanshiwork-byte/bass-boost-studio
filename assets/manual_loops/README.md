# Manual video loops

Drop `.mp4` files here that you generated yourself (via Gemini web app /
Veo in the consumer UI / downloads from Pexels etc.) and they'll be
rotated through the bass-boost-studio pipeline as background loops.

## Naming convention

```
<bucket>_<n>_<seed-word>.mp4
```

Examples:
- `cyberpunk_01_neon_alley.mp4`
- `car_pov_01_highway_rain.mp4`
- `anime_01_train_window.mp4`

## How the pipeline picks

`src/main.py` will (once wired) prefer these over a Pexels API call if the
bucket in `config.yaml → visuals.source` is set to `manual` — and pick a
random loop from the matching bucket. Until that wiring lands, you can
point `visuals.pexels_query` to a path instead and we'll treat it as a
local file.

---

## Veo 3.1 prompting — Google's official formula

Every prompt below follows the structure from the
[Google Cloud Veo 3.1 guide](https://cloud.google.com/blog/products/ai-machine-learning/ultimate-prompting-guide-for-veo-3-1):

```
[Cinematography] + [Subject] + [Action] + [Context] + [Style & Ambiance]
```

- **Cinematography:** shot type + angle + lens (e.g. "tracking shot, low
  angle, wide-angle lens")
- **Subject:** what's the hero of the frame (car / city / particle field)
- **Action:** what's moving (slow forward dolly / camera drift / rain
  streaking past)
- **Context:** environment + location (night highway / rooftop / desert road)
- **Style & Ambiance:** aesthetic + mood + lighting + color grading
  (cinematic, moody, cool blue tones, lens flares, shot on 35mm film)

**Format rules (per Google's guide):**
- Continuous prose, commas between elements, no field labels.
- 16:9 landscape, 8 seconds.
- Negative prompts go as positive exclusions: "empty street, no people"
  instead of "don't show people."
- Keep "seamless loop" in the Style & Ambiance section — Veo respects it.

---

## Recommended daily batch (Gemini Pro free tier: 2 videos/day)

### Priority 1 (build foundation — 5 days)

**1. `car_pov_01_night_highway_rain.mp4`**
```
POV tracking shot from inside a car, the driver's view, slow forward
motion along a rain-slicked highway at night, neon city lights glowing
in the distance through a blurred windshield with light rain streaks,
cinematic, moody, cool blue and magenta color palette, shallow depth of
field, seamless 8-second loop, no people visible inside the car, 16:9
landscape, high production value.
```

**2. `cyberpunk_01_neon_alley.mp4`**
```
Slow forward tracking shot at a low angle, a narrow cyberpunk alley at
night, steady drift forward past glowing pink and cyan neon signs
reflecting on rain-soaked pavement, dense atmosphere with light steam
rising from grates, cinematic anamorphic aesthetic, saturated neon
palette, volumetric fog, seamless 8-second loop, empty alley no people,
16:9 landscape.
```

**3. `sunset_01_desert_road.mp4`**
```
Aerial tracking shot flying low and forward, an empty two-lane desert
highway at golden hour stretching toward the horizon, slow forward
drift over the center line, warm orange and pink sky with soft lens
flares, cinematic, wide-angle lens, dusty golden grading, seamless
8-second loop, no vehicles no people, 16:9 landscape.
```

**4. `anime_01_train_window.mp4`**
```
Medium close-up, static frame, a lit train-car interior window at night
with a young person's reflection faintly visible, city lights and power
lines streaking past the glass from left to right, Studio Ghibli
aesthetic with hand-painted-feeling background, soft warm interior
lighting contrasting cool blue exterior, melancholic nostalgic mood,
seamless 8-second loop, 16:9 landscape.
```

**5. `abstract_01_particles.mp4`**
```
Wide shot with shallow depth of field, a deep midnight-blue void as the
subject, slow-moving magenta and cyan particles drifting forward with
soft bokeh, gentle specular highlights, high-end motion-graphics
aesthetic, soft glow, cinematic, seamless 8-second loop, no text no
logos, 16:9 landscape.
```

### Priority 2 (add variety — 5 more days)

**6. `car_pov_02_tunnel_lights.mp4`**
```
POV tracking shot inside a car, the driver's perspective accelerating
forward through a long urban tunnel, overhead ceiling lights streaking
past as white motion-blur streaks, cinematic, slight lens distortion,
cool blue clinical palette, low ambient hum, seamless 8-second loop, no
visible driver no people, 16:9 landscape.
```

**7. `cyberpunk_02_rooftop.mp4`**
```
Slow panning shot rotating right, a rooftop overlooking a cyberpunk
megacity at night, countless skyscrapers covered in animated neon
billboards, a distant flying vehicle crossing the skyline, atmospheric
haze, Blade Runner aesthetic, rich amber and cyan color grading, shot
as if on a 35mm anamorphic lens, seamless 8-second loop, no people in
foreground, 16:9 landscape.
```

**8. `sunset_02_coastal_drive.mp4`**
```
Tracking shot alongside a convertible's right side, following slow
forward motion along a coastal road at golden hour, palm trees
silhouetted against the warm peach sky on the left, Pacific ocean on
the right with soft surf, cinematic, warm amber and teal grading,
subtle lens flares, seamless 8-second loop, no driver visible no
people, 16:9 landscape.
```

**9. `anime_02_rainy_window.mp4`**
```
Static macro close-up, a single rain-soaked window at night, fat
droplets slowly sliding down the glass, out-of-focus city lights in
pink and cyan bokeh behind it, Makoto Shinkai aesthetic with
hand-rendered highlights on each droplet, melancholic warm interior
glow contrasting cool exterior, seamless 8-second loop, 16:9 landscape.
```

**10. `dark_club_01_strobes.mp4`**
```
Wide shot with slow push-in, a dark underground club interior as the
subject, distant silhouettes of a crowd raising hands in slow motion,
red and magenta strobe lights pulsing rhythmically with occasional
white flashes, volumetric haze, cinematic low-key lighting, desaturated
palette with saturated strobe accents, seamless 8-second loop, no
recognizable faces, 16:9 landscape.
```

### Priority 3 (genre-specific)

**11. `phonk_01_muscle_car.mp4`**
```
Low-angle tracking shot, a matte-black muscle car as the subject, slow
reveal as the twin round headlights click on and flare toward camera,
empty dark parking lot with scattered puddles reflecting the lights,
heavy grain and halation, shot as if on 16mm film, deep red and black
palette, moody aggressive tone, seamless 8-second loop, no driver
visible, 16:9 landscape.
```

**12. `bollywood_01_golden_hour.mp4`**
```
Aerial wide shot with slow forward drift, an Indian national highway
at golden hour as the subject, the road curving gently through the
landscape, distant dhaba lights flickering on, warm amber sun low on
the horizon, cinematic, sun-washed orange and cream color grading,
seamless 8-second loop, no vehicles no people visible, 16:9 landscape.
```

**13. `punjabi_01_open_field.mp4`**
```
Slow wide tracking shot moving forward through waist-high golden wheat,
an open Punjab wheat field at dusk as the subject, soft wind rippling
through the crop, golden backlight catching airborne dust particles,
distant silhouettes of trees on the horizon, cinematic, warm amber
palette with long shadows, seamless 8-second loop, no people visible,
16:9 landscape.
```

**14. `workout_01_dawn_runner.mp4`**
```
Low-angle wide tracking shot drifting forward, an empty urban street
at dawn as the subject, warm orange sky contrasting cool blue building
shadows, wisps of morning mist near the ground, cinematic, motivational
clean color grading, shot as if on a wide anamorphic lens, seamless
8-second loop, no runners no people visible, 16:9 landscape.
```

**15. `focus_01_study_desk.mp4`**
```
Static medium shot at eye level with shallow depth of field, a tidy
study desk lit by a single warm desk lamp as the subject, an open
notebook and a steaming mug on the surface, subtle steam rising gently,
rain-streaked window in the soft-focus background with distant city
lights, lo-fi aesthetic, warm teal palette, cozy nostalgic mood,
seamless 8-second loop, no people visible, 16:9 landscape.
```

---

## Negative prompts — how to phrase them

Google's guide says: **never write "no X" as a standalone instruction.**
Instead, restate as a positive exclusion embedded in the description.

| ❌ wrong | ✅ right |
|---|---|
| "no people" | "empty alley no people visible" (embed in Context) |
| "no text" | "pristine frame no text no logos" |
| "no bad lighting" | "even cinematic lighting" |

All 15 prompts above already follow this rule.

---

## After download

1. Rename the downloaded file to match the naming convention.
2. Move it to this folder.
3. Tell me you've added N new loops — I'll update the pipeline to rotate
   through them.
