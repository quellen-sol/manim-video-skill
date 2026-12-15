# Long videos: chapters, joining and a small copy

For explainers longer than about 5 minutes, or any request for "as long as it takes", "a full
derivation" or a lecture-length video. Learned on a 10-chapter, 40-minute narrated physics video
(derivations, computed data, numerical methods), rendered on a 20-thread host with Kokoro on
another machine. Everything in SKILL.md still applies to each chapter; this page adds what a long
video needs on top.

## Shape of the project

```
my-video/
├── storyboard.md            the whole video: goal, colour legend, chapter table, every beat
├── verification.md          every number shown or spoken: how it was checked, what was not
├── compute/                 scripts that produce the data the scenes show (fixed seeds), outputs
├── shared/                  style module (colours, sizes, title/card helpers) + shared data
├── chapters/
│   ├── 01-first-idea/       a normal job: scene.py, job.json ("shared": "../../shared"), assets/
│   ├── 02-next-idea/
│   └── ...
└── out/                     written by --join: joined.mp4, joined-small.mp4, join/ (reports)
```

- **One job per chapter**, one `Scene` per job, 2 to 7 minutes each. Short chapters keep each
  render, preview and fix cheap; the skill's cap of **6 previews applies per chapter**.
- **Shared code without copying:** set `"shared": "../../shared"` (a path relative to the job) in
  each chapter's `job.json`. The container mounts that directory read-only at `/shared`, puts it on
  `PYTHONPATH` (`from style import *` works) and sets `MANIM_SHARED_DIR=/shared` for data files.
  Copying a style module into every chapter goes stale: one re-render used an old copy. On the host
  route, set `PYTHONPATH` to the shared directory yourself.
- **Data from real computation:** when the video shows numbers or simulations, compute them in
  `compute/` first (the render image has numpy and scipy:
  `render-in-container.sh --doctor` lists versions; or a project venv on the host), save JSON or
  NPZ, and let scenes read them. Never type a computed number by hand into a scene. Keep
  `verification.md` as you go: each number, the script or reference that checks it, and a list of
  what was **not** verified.

## Plan the whole video before any chapter

- Write the storyboard for every chapter first, with the **bridge** at each chapter's start and end:
  the question the previous chapter left open, and the question this one hands on. Long videos fall
  apart at the seams, not inside chapters.
- One colour legend for the whole video, used by every chapter through the shared style module.
- **Length from words:** plan with words / 2.5 seconds per chapter. Measured on ten Kokoro
  (`af_heart`) chapters: the rendered chapter came out at 0.94 to 1.02 times that estimate (the
  whole video 0.99), because the voice speaks a little faster than 2.5 words/s and the holds and
  transitions fill the difference. `render-in-container.sh JOB --lint` prints each chapter's words
  and estimate; add a words column to the chapter table and sum it.
- Recap at the end of each chapter in one or two sentences, and a whole-video recap at the end.

## The loop, per chapter

1. `render-in-container.sh JOB --lint`: narration ids used by the scene against the script (also
   run automatically before every render; a missing id stops the render before it starts).
2. `render-in-container.sh JOB --geometry`: a dry run that executes every line of the scene in
   about a minute without drawing. Run it before every long render: it catches scene exceptions
   (a crash two-thirds into a 9-minute render costs the whole render) and geometry failures.
3. Preview, watch, judge, fix, as in SKILL.md Steps 3 to 6.
4. Final, then **check the final at full size**: the 8 even stills are not enough. Pull
   `--frames --at T1,T2,...` at every beat you changed after the last preview and at the most
   formula-dense beats. 480p previews hide boxes that cut neighbouring glyphs, labels under moving
   pointers and cramped two-line text; full size showed one of these in 5 of the first 5 finals.

**Render queue:** narrated (manim-voiceover) chapters render serially whatever `workers` says, so
the wall time of a long video is the queue. Run several chapters at once on a big host, but keep
at most two Kokoro-narrated renders at a time against one CPU Kokoro server (each synthesizes its
clips; later renders reuse `out/media/voiceovers`, so never delete a job's `out/`). Raise
`"timeout"` in job.json for chapters over about 8 minutes of final render time (the default is 7200 s).
Never start a render with `&` and forget it: wait for every render you start.

## Join the chapters

```bash
render-in-container.sh --join my-video chapters/01-first-idea chapters/02-next-idea ...   # in order
render-in-container.sh --join my-video --small 10        # every job under my-video, path order
```

It takes each chapter's newest `out/*-final.mp4` (`--quality preview` joins previews for a quick
check) and writes `my-video/out/joined.mp4` and `my-video/out/join/join-report.md`:

- video stream-copied when all chapters share the same parameters (finals of one skill version
  do), otherwise re-encoded to the first chapter's size and rate;
- audio rebuilt per chapter, cut to each chapter's own video length, so narration cannot drift at
  seams (a plain stream-copy join drifts about 2 ms per seam from AAC priming), and silent chapters
  get silence instead of a gap;
- checks: joined duration against the sum of the chapters, audio length against video length,
  `qa_check.py` on the joined file (short blank stretches between chapters are expected), the
  loudness on both sides of each seam, and stills at -1.0, -0.1, +0.1 and +1.0 s around each seam
  in `join/seams/sheet_NN.png` (one row per seam). Look at the seam sheet.

End each chapter on a short fade to black and start the next with its title card, so the seams
read as chapter breaks.

## A small copy for sharing

`--small MB` (with `--join`, or `JOB_DIR --small MB` for one video) re-encodes to fit the limit:
speech audio as mono Opus (12 kbps by default; about 10.5 kbps measured), video as AV1 at 960x540
and 15 fps with the bitrate computed from the duration, re-encoded lower if it comes out too big.
It writes `small-legibility.png`: the six most text-dense moments, source (scaled to the same size)
on the left and the small copy on the right. **Look at it**: if any formula is unreadable, use a
larger MB, a larger `--height` on the tool, or say that the size cannot be met.

Measured: 40 minutes of formula-heavy video fit in 9.7 MB (AV1 about 18 kbps, Opus 10.5 kbps) with
all text legible at 540p; dark gradients band slightly. AV1 in MP4 plays in current Chrome, Edge,
Firefox, VLC and mpv; the Windows Media Player app needs the free AV1 Video Extension; older Apple
devices cannot decode AV1. Say so when you deliver it.

## Deliver

The joined final, its duration, size and sha256; the small copy with its codec and the legibility
verdict; per chapter the previews used, bugs fixed and rubric score; `verification.md`'s summary
including what was not verified; and known blemishes, if any, with their times.

A fix pass after delivery re-renders only the chapters that changed (the voiceover cache keeps the
unchanged clips), joins again and makes a new small copy. To replace a delivered file, check that
it still has the hash you delivered, copy the new one next to it as `NAME.part`, then rename it over
the old one. On Windows the rename fails while a player has the old file open: then rename the
`.part` to `NAME-2.mp4` instead, never close the viewer's player, and say which file holds which
version.
