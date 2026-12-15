# Wedding video (projector) — groundwork

## Format
- Default: 1920x1080, 16:9, 30 fps, H.264 + AAC stereo, SDR. Most hall projectors and screens are 16:9.
- Before the final export, confirm with the hall: projector resolution (1920x1080, 1920x1200 = 16:10, or old 4:3),
  how the file is played (laptop / USB stick into the projector / the DJ's computer), and whether the sound goes
  through the DJ's speakers.
- If the hall is 16:10, keep 16:9 and let it letterbox (thin black bars) rather than stretching.
- Keep text and faces inside the 10% safe area: some projectors crop the edges.
- Projectors wash out dark scenes: lift shadows a little, avoid near-black details, keep captions big (44px+ at 1080p).
- Deliver: the MP4, a second copy on a USB stick, and a copy on a phone.

## projector-test.html
20 s HyperFrames test card (1920x1080): edge/5%/10% safe frames, a circle (stretch check), colour bars,
a 0–100 grey scale (washed-out check), Hebrew text sizes, left/right speaker tones (0–4 s, 4–8 s) and a
flash + beep every 2 s from 8 s (sync check). Needs assets/test.wav (stereo, L 440 Hz 0–4 s, R 660 Hz 4–8 s,
1 kHz beeps at 8,10..18 s), rubik-hebrew fonts and gsap.min.js. The tones are quieter than a finished mix:
don't set the hall volume by them.

## Pipeline for animated couple characters
1. Character sheets first (front / three-quarter / full body) from 2–3 clear photos of each person, in one
   locked style. Approve them before anything else.
2. Stills per shot from the sheets (image model with references), checked for face drift.
3. Animate each still (image-to-video), 2–4 tries per shot, one simple action per shot.
4. Assemble in HyperFrames at 1920x1080: music/narration first, cut to it, titles drawn in HTML (never in the
   generated image).
Engines: Higgsfield (claude.ai connector, mcp.higgsfield.ai, OAuth; Soul ID for consistent characters; routes to
Kling / Veo / Seedance), or HeyGen through HyperFrames media-use (nano-banana-2.1 stills with references,
heygen-video-1). Keep photos of the couple out of this public repo.

## Engine notes (Dec 2026 research)
- Seedance 2.0/2.5 refuse reference images with real human faces (ByteDance inference layer, applies on every
  host). Stylized character sheets (animated look) are the normal route anyway; don't try to sneak real faces past
  a filter. Kling 3.0 is the alternative for cross-shot consistency.
- MiniMax H3: open weights for ComfyUI (Comfy-Org/MiniMax-H3), ~768p, up to ~15 s, native stereo audio, local =
  no per-clip cost and no hosted filter, but needs a strong GPU (this cloud box has none; a Mac is unverified)
  and commercial use of outputs needs a MiniMax licence.
- Cheapest good order: stills first (cheap), a free HyperFrames animatic from stills + music, then pay for video
  only on approved shots.

## Higgsfield prices seen (Dec 2026 quotes, credits)
- 5 s video, 16:9: Seedance 2.5 1080p 80 · 720p 35 · 480p draft 15 · MiniMax H3 (2K) 10.
- Images: Seedream 5.5 2K 1.5 · Nano Banana Pro 2K 2.
- So test H3 against Seedance on the same approved keyframe before choosing the engine for the whole film.
