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
`python app.py` opens the full Reel Remix website at http://127.0.0.1:5000, plus link import:
1. **Sound:** paste the reel link you want the sound from (or drop a file).
2. **Photography:** paste an Instagram photo dump link and every photo and clip in the post is added in order. You can also add more links, or drop in your own files.
3. **Captions:** transcribed automatically from the audio. See "Website version" below.
4. Click **Render reel**, then download the video.

The earlier server-rendering interface is still at http://127.0.0.1:5000/classic.

**Instagram login:** Instagram often blocks downloads unless you're logged in. Under "Use my Instagram login from", pick the browser where you're signed in to Instagram. The link is downloaded with gallery-dl or yt-dlp using that browser's cookies, which never leave your computer.

**Custom fonts:** create a `fonts/` folder next to `app.py`, drop `.ttf`/`.otf` files in it, and type the font's name in the Font field.

## A note on rights
The audio and photographs belong to their creators. Get permission before posting a remix publicly, and credit the creators (e.g. "🎵 @lucassjones · 📷 @ryanresatka"). For audio, consider using Instagram's own "Use audio" feature when you post.

## Website version
`docs/index.html` is a standalone, browser-only version of Reel Remix. It does the same remix in the page with canvas, Web Audio and MediaRecorder, with a live 9:16 preview, and renders an MP4 (or WebM) in real time. Instagram doesn't let websites fetch its posts, so on the public site the link fields are switched off and point to the local app. Opened through `python app.py`, the same page imports links.

Automatic captions: when you add audio on the website, the words are transcribed on your device in two passes, the way services like Any2Text and WhisperX work:
1. **Timing:** whisper-tiny with word timestamps (`docs/models/`, about 60 MB) times every word.
2. **Words (Best mode):** Whisper large-v3-turbo (loaded from the Hugging Face hub, run on WebGPU where available, about 550–730 MB the first time, then cached) writes the transcript, and `docs/captions.js` aligns its words to pass 1's timings.

Captions are then timed **one per line of the poem** (the default): the poem box fills with the transcript, split where the reader pauses, or you paste the poem's exact text, and each line is aligned to when it's spoken. "By length" mode instead splits at sentence ends and pauses into balanced lines under a character limit.

**WhisperAI or another transcription service:** export its transcript as `.srt` and use **Import .srt**. Its words go through the same pipeline: poem lines, glossary and timing. A glossary of names and terms corrects near-misses, and captions export and import as `.srt`. Fast mode uses pass 1 alone. Nothing is uploaded. The site is published with GitHub Pages from the `docs/` folder.
