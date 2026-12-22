# Reel Remix

A local web app that takes the **audio** from one Instagram reel, combines it with
**photography** from other reels/posts, and adds **subtle, customizable captions**.
It outputs a 1080×1920 MP4 that's ready to post as a reel.

## Setup
Requires Python 3.10+ and [ffmpeg](https://ffmpeg.org) (with libass, which standard builds include).

```bash
pip install -r requirements.txt
python app.py        # then open http://127.0.0.1:5000
```

## Using it
1. **Audio**: paste the reel link you want the sound from, or upload a file. You can set a start time, a max length and a fade-out.
2. **Photography**: paste one or more reel/post links, one per line. Photo carousels, single photos and video reels all work, and you can also upload your own files. Shots are spread evenly across the audio, or you can set seconds per shot. Other options: crossfades, a slow zoom on photos, and fill vs. fit (blurred backdrop) framing.
3. **Captions**: write one caption per line. Untimed lines are spread evenly over the video. To time a line, write `0:03-0:07 your text`. ` / ` makes a line break. You can style the font, size, color, opacity, position, margin, letter spacing, shadow and fade, choose uppercase/italic/bold, or add a soft background box. The live preview matches the render.
4. Click **Create reel**. Then preview it and download it from `outputs/`.

**Instagram login:** Instagram often blocks downloads unless you're logged in. Open the "Instagram login" section and pick the browser where you're signed in, or upload a `cookies.txt`.

**Custom fonts:** create a `fonts/` folder next to `app.py`, drop `.ttf`/`.otf` files in it, and type the font's name in the Font field.

## A note on rights
The audio and photographs belong to their creators. Get permission before posting a remix publicly, and credit the creators (e.g. "🎵 @lucassjones · 📷 @ryanresatka"). For audio, consider using Instagram's own "Use audio" feature when you post.

## Website version
`docs/index.html` is a standalone, browser-only version of Reel Remix. It does the same remix in the page with canvas, Web Audio and MediaRecorder, with a live 9:16 preview, and renders an MP4 (or WebM) in real time. A web page isn't allowed to download from Instagram, so the website works from files you drop in. Use the Python app above when you want to paste reel links.

Automatic captions: when you add audio on the website, the words are transcribed on your device in two passes, the way services like Any2Text and WhisperX work:
1. **Timing:** whisper-tiny with word timestamps (`docs/models/`, about 60 MB) times every word.
2. **Words (Best mode):** Whisper large-v3-turbo (loaded from the Hugging Face hub, run on WebGPU where available, about 550–730 MB the first time, then cached) writes the transcript, and `docs/captions.js` aligns its words to pass 1's timings.

Captions are then split at sentence ends and pauses into balanced lines under a character limit. A glossary of names and terms corrects near-misses, and captions export and import as `.srt`. Fast mode uses pass 1 alone. Nothing is uploaded. The site is published with GitHub Pages from the `docs/` folder.
