# transcribe: technical description

How the tool works, what was measured and why it is built this way. For installing and using it, see the [README](../README.md); a Russian user guide is in [ИНСТРУКЦИЯ.md](../ИНСТРУКЦИЯ.md).

Turns recordings of any meeting (video or audio: meetings, calls, interviews, webinars,
lectures) into a full, readable transcript and, on request, a dense summary that keeps every
idea, task and date.

- **Transcript**: runs locally with Whisper (`faster-whisper`, model `large-v3-turbo`) on the
  NVIDIA GPU, or on the CPU if no GPU is available. Nothing leaves the machine. A 3-hour
  recording takes about 10 minutes on the GPU.
- **Live on macOS**: with one meeting language (English, German, Russian, French, Polish)
  [TinyASR](https://github.com/dkaraush/tinyasr) recognizes each stream on the CPU as it comes in;
  the live text is final sentence by sentence and Whisper is not loaded. Measured on an M2 with one
  synthetic 31 s Russian call in real time (one run): final text 0.9-3.4 s after the end of a
  phrase against 2.6-17 s with MLX Whisper, 0.4 against 1.7 GB of memory, 30% against 25% of one
  CPU core (Whisper also uses the GPU). English names inside Russian speech come out worse
  ("Кибернитс" for Kubernetes), and `terms.txt` helps less than with Whisper; the full processing
  afterwards still uses Whisper. `--live-engine whisper` turns TinyASR off. The library is built by
  `macos/build-tinyasr.sh` (needs Rust); without it Whisper is used.
- **Live with Whisper on Apple Silicon**: several languages, `--live-engine whisper`, or no TinyASR:
  macOS 14 and later use MLX Whisper for drafts and live final fragments with the default model. The first live launch downloads its 1.6 GB checkpoint.
  Custom models, multilingual mode with automatic language switching, and `--cpu` use
  CTranslate2. Full processing of the recording uses the file transcription pipeline.
- **Speakers** (optional): voice separation with [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)
  (pyannote segmentation 3.0 + NVIDIA NeMo TitaNet-small embeddings) on the CPU, in parallel
  with Whisper, labels paragraphs "Speaker 1", "Speaker 2", ... (in the meeting's language).
- **Summary**: made by an AI the user has installed, chosen at the start: Claude Code
  (`claude -p`), ChatGPT through the OpenAI Codex CLI (`codex exec`), Gemini CLI, GitHub
  Copilot CLI or Qwen Code (text on stdin from an empty folder, with the tool's own switches for
  no extensions, MCP or custom instructions; `ai_engines.cli_command`), or a local model server
  with an OpenAI-style API (Ollama, LM Studio, Jan, GPT4All, llama.cpp, vLLM, ...; default
  ports in `ai_engines.LOCAL_SERVERS`, asked side by side). Only tools with their own command
  line and account login are used, never API keys. The cloud tools get the transcript under
  the user's account, so the summary is only for meetings whose content the
  rules the user works under allow (the organization's AI usage rules for a work account, and
  the provider's terms): typically no personal data beyond what is needed and never health or
  other special categories, no credentials, no confidential client material. A local model
  keeps the text on the computer. Anything else gets the local transcript only.

Nothing is tied to one person's account. The transcript needs no account, and the models are
downloaded without login. The summary uses the login of whoever runs the tool, with that
person's own setup kept out (`app\ai_engines.py`): Claude Code with `--tools "" --strict-mcp-config
--setting-sources project --no-session-persistence`, Codex with `--ignore-user-config
--ignore-rules --ephemeral --sandbox read-only` in an empty folder; no session keeps the
transcript.

## Install and update

Windows 10/11 or macOS, and `git` (`winget install --id Git.Git` on
Windows). [`uv`](https://docs.astral.sh/uv/) is installed by `windows\setup.cmd` with
`winget install --id astral-sh.uv` when it is missing (winget may ask you to accept its
agreements; the script accepts nothing for you):

```
git clone https://github.com/sbaranau/transcribe.git C:\bin\transcribe
C:\bin\transcribe\windows\setup.cmd
```

`setup.cmd` puts a private Python 3.12, the packages (with the NVIDIA CUDA libraries) and the
models (`app\download_models.py`: Whisper and the voice separation models) into `app\`, about
4 GB, and then makes three shortcuts with their own icons in the tool folder
(`app\shortcuts.py`; a `.cmd` file cannot have an icon of its own): "Расшифровать запись"
(blue page with a sound wave, `windows\drop-files-here.cmd`; recordings can be dragged onto it),
"Расшифровка встречи на лету" (red microphone, `windows\live-transcribe.cmd`, console minimized)
and "Установка и обновление" (grey gear, `windows\setup.cmd`). The shortcuts hold absolute paths
and are not in git (`/*.lnk`). The icons are drawn by `app\icons\make_icons.py` (numpy, no
image library) into `.ico` and `.png` files; the live window uses the same microphone icon.

Update with `git -C C:\bin\transcribe pull`, and run `windows\setup.cmd` again when
`app\requirements.txt` or the models changed; models already there are not downloaded again.
`setup.cmd` stops at once if the tool is running (the environment's `python.exe` is locked):
`uv venv --clear` would otherwise delete the packages and then fail on that file.
The environment and the shortcuts are bound to the folder path: after moving the folder, run
`windows\setup.cmd` again.
Installs from before 2026-11-12 had the `.cmd` files (and, earlier, `python\`, `venv\` and
`models\`) at the top level; after pulling, run `windows\setup.cmd` once: it makes the
shortcuts, re-creates the Send To entry if asked (the old one points to a file that is gone),
and moves an old top-level `models\` into `app\models`.
A Russian guide is in [ИНСТРУКЦИЯ.md](../ИНСТРУКЦИЯ.md).

## Usage

Drag recordings in Explorer onto the "Расшифровать запись" shortcut (or double-click it and
drag a file into the window). It writes `<name>.txt` and `<name>.srt` and asks, in Russian, with numbered answers
(Enter = "don't know" / "no"): the language (Russian, English, German, French, Polish, several
languages, or detect), whether to separate speakers and how many there are (or estimate),
whether an AI should check the text (only with speakers), whether to make a summary, and, if
either is wanted, which of the AI tools found on the computer to use.

If no AI is found, it offers to skip the check and summary (the transcript is made anyway) or to enter
the path to `claude.exe` / `codex.cmd` (or their folder) or the address of a local model server.
A working path is stored in `app\ai.local.ini` (not in git) and found again next time; delete the
file to search afresh.

**Live**: the "Расшифровка встречи на лету" shortcut transcribes a meeting while it happens, without a video
recording; see "Live mode" below.

**Interface language**: English, German or Russian (`app\ui_text.py`, one table of about 130 texts):
the live window, the console questions, and the names of the Windows shortcuts and Send To entry.
It is, in this order: `--ui-language en|de|ru` (remembered), the last choice
(`app\ui.local.ini`, `[ui] language`), the language of shortcuts already in the tool folder (so an
installation from before 2026-11-13 stays Russian on an English Windows), the system's display
language, else
English. The window has a selector at the top right before the recording starts; a change rebuilds
the window around the already loaded model. Any change renames the existing shortcuts and entries
(`shortcuts.rename_existing`), so there is never a second set. The transcript, the speaker labels
and the summary follow the meeting's language, not this one; progress messages and errors stay in
English.

Optionally the drop script is in the Explorer **Send To** menu (right-click a recording, Send
To, "Расшифровать", with the same icon). `windows\setup.cmd` asks whether to add it;
`windows\send-to-menu.cmd add|remove|status` changes it later. Only the tool's own shortcut in
the user's SendTo folder is touched.

From a terminal, for options the questions do not cover or for many files without questions:

```
C:\bin\transcribe\windows\transcribe.cmd "meeting.mp4" --language ru
C:\bin\transcribe\windows\transcribe.cmd "meeting.mp4" --language ru --speakers 3 --check --summary --srt
C:\bin\transcribe\windows\transcribe.cmd "meeting.mp4" --ask             (the questions, as when dragging)
C:\bin\transcribe\windows\transcribe.cmd "meeting.txt" --check --summary (check and summarize an existing transcript)
C:\bin\transcribe\windows\transcribe.cmd --help
```

Options: `--language ru|de|en|...|multi` (default: detected from the first 30 seconds; `multi`
detects the language for every 30-second window), `--speakers [N]` (label speakers; N if the
number is known), `--ask`, `--check`, `--summary`, `--translate en|de|ru`,
`--check-translation`, `--ai claude|codex|local` (default: the first one found), `--srt`,
`--terms FILE`, `--no-terms`, `--no-filter`, `--out-dir DIR`, `--cpu`, `--model`,
`--ui-language en|de|ru`, `--force`.

## macOS

On macOS, run `macos/setup.command`. It installs a private Python 3.12, the pinned packages and
the models under `app/`, just like the other installers. Afterwards, double-click
`macos/Transcribe recording.command` and drop a recording into its Terminal window, or use
`macos/Live transcription.command`. Live mode uses TinyASR, or MLX Whisper on Apple Silicon with macOS 14
or later, and file transcription uses the CPU. A required translation model is
downloaded as soon as both the meeting language and translation language are selected, before the
recording can start.

CoreAudio does not expose speaker loopback recording to SoundCard. Consequently the macOS live
window records microphones only. A separately installed CoreAudio loopback device may be chosen
from the microphone list if system audio is needed. macOS will ask for microphone access the first
time Terminal records; allow it in System Settings > Privacy & Security > Microphone.

## Live mode

`windows\live-transcribe.cmd` (`transcribe.cmd --live`) opens a window (`app\live_gui.py`, tkinter,
no extra package) on the engine in `app\live.py`:

- **Before**: language, microphone (default preselected, or none), output devices to listen to
  (all checked); the Whisper model loads in the background meanwhile.
- **During**: recording light and timer; level meters for the microphone and the computer sound
  (with "тишина" after 15 s of silence; the microphone meter shows the level after the gain); a
  yellow banner when the other side is heard but the microphone has stayed below -52 dB for 20 s;
  the text with timestamps and the labels "Вы" / "Собеседники" (coloured), auto-scrolling unless
  the user scrolled up ("↓ К концу" then); the unfinished phrase of each side as a grey italic
  draft, refreshed about every 2 s; Stop, open folder, copy text, text size.
- **After**: the full processing as check boxes (transcribe again, speakers and how many, check,
  summary, which of the AI tools found, or a path; delete the sound), run as a child process
  (`transcribe.py` with the matching options) whose output goes into the window, and buttons to
  open the results. While it runs, the settings are locked and Run becomes "Stop processing",
  which ends the process tree (`taskkill /T` on Windows, the process group on macOS), so an AI
  tool it started stops too; finished files stay, a `.partial` transcript is removed, the sound
  is kept. Close is at the bottom right. Closing the window while recording or processing asks,
  then stops properly.

Engine: the microphone and, through WASAPI loopback on Windows, the chosen output devices (so the other side
of a Teams or Zoom call is heard whichever device the call plays on) are read with
[soundcard](https://github.com/bastibe/SoundCard) (BSD-3-Clause), each in its own thread in 0.25 s
blocks; the microphone sets the pace, a loopback block that is not there yet is silence (loopback
delivers zeros on time when nothing plays), a device that fails is dropped. The microphone and the
summed computer sound stay **two streams**:

- the microphone gets an automatic gain (speech level of the last 20 s brought to about -20 dB,
  at most +30 dB, changing gradually): Teams' automatic microphone sensitivity can turn the system
  level down during a call, which made the user's own words disappear under the other side in the
  first version (a real call had no trace of them in the mixed recording);
- each stream is cut into pieces of 20-29 s at the quietest moment near a pause (silent pieces are
  skipped) and transcribed on its own by one worker thread (beam 5, the same filter as for files);
  the segments of both are written to `meeting.live.txt` in time order, a segment being held back
  until neither stream can still produce an earlier one, labelled "Вы" for the microphone when both
  streams are recorded;
- the voices of the other side (or of everyone, with the microphone only) are told apart phrase by
  phrase (`OnlineVoices`): the phrase's TitaNet embedding is compared with the voices heard so far,
  joined to the most alike at cosine 0.42 or more, and starts a new voice only when the phrase is
  2.5 s or longer ("Собеседник 1", "Собеседник 2", ...; "Говорящий N" with one stream). On three
  AMI meetings (4 people) this found exactly 4 voices with 92% of the words right on whole-file
  phrases, and inside the live engine 4, 5 and 3 voices with 82, 73 and 93% of the speech time
  right; stricter thresholds (0.6-0.7) made 6-36 voices; cutting phrases at word pauses did not
  help;
- echo: runs of 3+ words of a microphone segment that match what the computer played within 2 s
  are removed (speakers instead of a headset); a segment that is 60%+ echo with nothing left of its
  own is dropped;
- `meeting.wav` gets both as two channels (left: microphone after the gain, right: computer); with
  the microphone only (a room), one channel;
- the full processing of such a two-channel recording (`call_recording`: two channels and
  `meeting.live.txt` next to it) keeps who is who: Whisper hears both channels mixed, a word is
  "Вы" when the microphone channel is above -40 dB and twice (6 dB) as loud as the computer
  channel, and only the computer channel is separated by voice ("Собеседник 1", "2", ...; the
  number given counts you too, so one voice fewer is looked for). Without `--speakers` the text is
  still split into "Вы" / "Собеседники". Tested with synthetic calls (headset and loudspeaker echo:
  your phrases always "You") and with 3 minutes of a 4-person AMI meeting as the other side plus
  two phrases of "you": both phrases "You", no word of the others taken for yours, the others in 4
  voices;
- when no piece is waiting, the stream with the most new sound is drafted (beam 1) at most every
  2 s.

On a synthetic call (other side at -25 dB with -40 dB background noise, own voice at -45 dB as with
a turned-down microphone), the words of the own side found went from 66% (one mixed stream, no
gain) to 97% with a headset, and from 59% to 97% with loudspeakers (echo at -35 dB); the other
side stayed at 96%. `--live --console --ask` is the same without the window
(Enter stops). Default folder: `Documents\Transcripts\<yyyy-mm-dd hh-mm>`, or `--out-dir`. The
window remembers the last language and microphone in `app\ui.local.ini` (not in git).

Piece length, measured by replaying recordings through the engine and comparing the live text
with a full transcription of the same file (agreement = 2 x matching words / all words, so misses
and extra words both count): an 84 s Russian call / a 17 min AMI meeting gave 42% / 88.9% with
8-25 s pieces, 74% / 92.3% with 15-28 s, 91% / 93.0% with 20-29 s; giving Whisper the end of the
previous text as a prompt added nothing measurable. Short pieces lose the context of a phrase, which
is why the first version's live text was clearly worse than the full transcription; the drafts are
what make long pieces bearable.

Tested by driving the window with speech played through the speakers, and on a real call by the
author. Not yet tested: a long meeting, a computer without an NVIDIA GPU. Speakers are separated
only in the full processing afterwards; participants should be told that the meeting is
transcribed.

## Screenshots

In the live window, "Screenshots of" picks a screen (or all screens) before the start; the
"Screenshot" button then captures it (`app\screenshots.py`):

- Capture: GDI `BitBlt` with `CAPTUREBLT` from the screen, in physical pixels: the capturing
  thread switches to per-monitor DPI awareness (`SetThreadDpiAwarenessContext`) for the call, so
  screens with different scaling (a 4K screen at 150% next to a 1080p one at 100%) are captured
  whole, while the window keeps its own DPI handling. PNG is written with numpy and zlib, in a
  thread; no image package. Measured on a 4K screen: 0.3 s capture, 0.3 s PNG, about 260 KB.
- If the window overlaps the chosen screen, it is withdrawn for 350 ms during the capture, so the
  screenshot shows the call; on a second screen it stays put.
- Name and time: `screenshots/<hh-mm-ss>.png` (`-2`, `-3` within one second) from the session's
  clock at the click, the same clock as the transcript's timestamps.
- Placement: a screenshot belongs after the last paragraph that started at or before it. The
  window shows a clickable mark "📷 hh:mm:ss" there as soon as the next paragraph starts (the
  final text comes 20-30 s later than the screen), the rest at Stop. `write_markdown` applies
  the same rule to any transcript in that folder: `meeting.live.md` at Stop (and
  `meeting.live.<lang>.md` for a live translation), and after the full processing
  `meeting.md`, `meeting.checked.md`, `meeting.<lang>.md`, `meeting.<lang>.checked.md`, with the
  paragraphs of the new transcript.
- "Export to HTML" (`markdown_to_html`, `export_html`) turns every transcript Markdown file of
  the folder (`meeting.checked.md`, `meeting.md`, `meeting.live.md` and their translations) into
  a self-contained `.html` beside it and opens the first: the screenshots embedded as `data:`
  URIs, labels in the window's colours, light and dark theme. It reads the Markdown, not the
  transcript, so hand edits of the `.md` are kept; only the tool's own Markdown is understood
  (paragraph heads, pictures, notes), anything else becomes plain paragraphs.
- Screenshots are never sent to an AI. Windows only for now.

Tested in the window with a synthetic capture (window withdrawn for each capture, marks after the
right paragraphs, two in one second, meeting.live.md) and through the full processing with a
translation (meeting.md and meeting.de.md with the screenshots between the new paragraphs).

## Translation

`--translate en|de|ru` (a question with `--ask`, a check box in the live window's after panel)
writes `<name>.<lang>.txt`; in the live window, "Translate into" adds a second column with the
translation and `meeting.live.<lang>.txt`. `app\translator.py`:

- Models: [Opus-MT](https://github.com/Helsinki-NLP/Opus-MT) of the University of Helsinki
  (Marian transformer-base, about 75 M parameters; CC-BY 4.0 for ru-en and en-de, Apache-2.0 for
  en-ru, de-en, pl-en and fr-en), in the ONNX export of the `Xenova/opus-mt-*` repositories, pinned
  to a revision, full precision (about 440 MB per direction), downloaded on first use into
  `app\models\translation\` (`download_models.py --translation` fetches all six). Polish and
  French are translated from only (`translator.SOURCES`), into German and Russian through English:
  there is no ONNX export of en-pl or en-fr in that format. There is no
  base model for German<->Russian, so it goes through English; the large `opus-mt-tc-big-de-zle`
  has no ready ONNX export and would need PyTorch to convert.
- Runtime: ONNX Runtime (CPU) and `tokenizers`, both already installed with faster-whisper; no new
  package. The decoding (encoder, merged decoder with cache, beam search with 4 beams, the pad
  token suppressed, length-normalized scores) is in `MarianOnnx`. The exports' `tokenizer.json`
  has a `Precompiled` normalizer without a character map, which `tokenizers` refuses; it is
  dropped on load and the text NFKC-normalized instead.
- Text: split into sentences, each translated on its own; the `[hh:mm:ss] Label:` prefix stays,
  the tool's labels are translated ("Говорящий 2" -> "Speaker 2"), names stay. The source
  language is the meeting's if given, else told from letters and common words (`detect`); in the
  live mode per phrase, short ones taking the language of the phrase before.
- Measured on meeting-style sentences (16 CPU threads, otherwise idle): 0.25 s per sentence with
  greedy decoding, 0.35 s with 4 beams after removing per-step copies (0.72 s before); about 15
  minutes for a 3-hour meeting, twice that through English. The 8-bit export
  (`*_quantized.onnx`, a quarter of the size) was not faster and made more errors ("Anna is
  preparing the release of the first release of the year" for "Anna bereitet die Release Notes
  bis Mittwoch vor"), so it is not used. Typical errors of the full model: terms ("Release" ->
  "освобождение"), "Линукс" -> "Linucs", dates with prepositions ("до двенадцатого" ->
  "before 12:00").

`--check-translation` (`app\translation_checker.py`, `app\translation_check_prompt.md`): the AI
gets every paragraph as `ORIGINAL:` / `TRANSLATION:` and returns fixes, each the paragraph number,
words copied from the translation and the words to put instead. A fix is applied only if its words
are found in that paragraph's translation (any whitespace) and the replacement is at most three
times as long plus 80 characters; the prefix with time and label cannot be changed. The result is
`<name>.<lang>.checked.txt` with a first line counting the fixes; the machine translation stays.
Tested with Claude on a synthetic 10-paragraph Russian meeting translated into English: all 8
errors fixed (meaning, dates, "Linucs", "base migration" -> "database migration"), nothing else
touched, no suggestion skipped. The order of the steps is check, translation (from the checked
text), translation check, summary.

## Summary AI

Only tools that are installed and logged in are offered: `verify_engines` runs `claude auth
status` (JSON, `loggedIn`; the account's e-mail is shown next to Claude, so a work and a personal
login cannot be mixed up) and `codex login status`, about half a second each, without sending
anything to the AI; a version without these commands is offered with "login not checked".
`app\ai_engines.py` finds the AI tools (Claude Code and Codex on PATH or at a remembered path;
local servers at a remembered address or the default ports 11434 for Ollama and 1234 for LM
Studio) and calls them. Everything goes through stdin, so no transcript text passes a command
line. Local models get the transcript at once if it is up to 20,000 characters; a longer one is
cut into parts at paragraph ends, each part is turned into notes (`app\summary_notes_prompt.md`),
and the summary is made from the notes. For Ollama the native API is used so the context window
can be set (16,384 tokens); `app\ai.local.ini` `[local]` takes `model`, `chunk_chars` and
`context`.
Tested: Claude and ChatGPT (Codex CLI 0.167) on a synthetic meeting; the local path against
fake Ollama- and LM Studio-style servers only.

## Text check

`--check` (with speaker labels only) has the AI put in names and fix text with the wrong
speaker, into `<name>.checked.txt`; the summary is then made from that file. The AI does not
rewrite the transcript: it returns JSON (`app\check_prompt.md`) with names per label (sure or
not) and fixes, each a quote from one paragraph plus the label of the person who really said
it. `app\checker.py` applies them: a quote must be found in that paragraph word for word (any
whitespace), otherwise the fix is dropped; the paragraph is split around it; then neighbouring
pieces with the same speaker are joined when the first does not end a sentence, which repairs
sentences cut between two labels. Labels become names ("Name (?)" when not sure); a name given
to two labels is used for neither. The words, their order and the timestamps never change,
`<name>.txt` stays as it was, and the first line of the checked file lists what was applied.
Cloud AIs get the whole transcript at once (up to 200,000 characters per request), local models
parts of `chunk_chars`.

Tested on a synthetic meeting with the typical mistakes (a question cut between two labels, the
end of a turn given to the next speaker, a question inside someone else's answer, names given
by introduction and by address): Claude and ChatGPT both found all of them and the three names;
bad suggestions (quote not in the text, unknown label, wrong timestamp) are skipped.

## Speakers

`--speakers` runs the voice separation on the CPU in a thread while Whisper transcribes, then
assigns every word to the speaker who talks most during it; a speaker change starts a new
paragraph and subtitle. Speakers are numbered by first appearance.

How the speakers are found (`diarize`, `refine_speakers`):

1. sherpa-onnx splits the speech into voice groups with a low clustering threshold
   (`SPEAKER_THRESHOLD` 0.85), so one person often ends up in many groups: 80 on a 3-hour
   recording with 4 people.
2. Each group gets an average voice embedding from up to 30 s of its longest turns; groups at
   least `SAME_PERSON_SIMILARITY` (0.72) alike are joined, step by step.
3. Persons with less than 2% of the speech are taken as fragments and folded into the most
   alike person, except, when the number of speakers is given, that many of the most talkative
   persons (so someone who joined late or said little stays separate).
4. With a given number, the most alike persons are joined until that number is left.
5. Inside every turn longer than 3 s, the voice is checked every 0.75 s over 1.5 s windows; a
   stretch at least 0.2 more alike another person's average voice goes to that person
   (`check_voice_inside_turns`). This splits off short interjections the segmentation missed.

sherpa-onnx's own fixed-count mode is not used: on the 4-person recording it merged two people
and kept a 0.4% noise group. Measured: on that recording the steps give 4 persons (61, 20, 10,
9% of the speech) whether the number is given or not; on the sherpa-onnx reference recordings
(one with 4 speakers, three with 2) every count is right in both modes. Joining at any value
from 0.70 to 0.75 gave the same 4 persons; different people on the reference recordings are
0.12-0.43 alike. TitaNet-small was chosen over WeSpeaker ResNet34, CAM++ and ERes2Net, which
counted the reference speakers worse; a segmentation window shift of 0.25 instead of 0.1 gave
the same counts at about a third of the time.

Word-level accuracy against reference speaker timing, on three AMI meetings (ES2004a, IS1009a,
TS3003a; 4 people each, 55 minutes): with the number of speakers given, 98.2% of the words go to
the right person, and 88.7% of the words in turns under 2 s (82.1% without step 5). Without the
number, 97.6% and 87.7%; on TS3003a two people were joined. Tried and dropped: window shift
0.1 (no better, twice as slow) and joining thresholds of 0.75-0.85 (worse). Give the number
when it is known, and check the labels where people talk at once.

Existing results are kept: a recording whose `<name>.txt` exists is not transcribed again (so
hand corrections survive; with `--summary` only a missing summary is made from that `.txt`),
and an existing `<name>.summary.html` is not redone. `--force` overwrites. The transcript is
written to `<name>.txt.partial` and renamed when complete, so an interrupted run leaves no
half transcript behind.

## Hallucination filter

Whisper was trained on subtitled video and sometimes invents text in silence or noise. Each
window is decoded without the previous text (`condition_on_previous_text=False`), so one error
does not spread, and the transcript is filtered: short segments with known invented phrases
("Продолжение следует", "Субтитры сделал ...", "Thanks for watching", "Untertitel im Auftrag
...") are dropped, a phrase repeated four or more times in a row inside a segment is collapsed
to one, and a segment of three or more words that repeats the previous one word for word is
dropped. The tool prints what it removed (`Filtered: ...`); `--no-filter` keeps everything.

## Terms

Names and jargon Whisper should spell right go one per line into `terms.txt` in the tool folder,
next to `README.md` (optional). It is not in git, so company product names and colleague names
never reach the repository; to share it, send the file. `--terms FILE` adds a file for one
meeting. The terms are passed to Whisper as `hotwords` for every 30-second window, `--terms`
files first, then `terms.txt`. Whisper reads
at most 223 tokens (roughly 60-100 terms) and drops the rest; the tool prints the token count
and warns when the list is too long. Add only terms that actually come out wrong: hints for
words that are never said can occasionally leak into the text.

## Output

Each recording gets a subfolder named after it, next to the recording
(`D:\rec\meeting.mp4` -> `D:\rec\meeting\meeting.txt`, ...), unless `--out-dir` says otherwise.
For a `.txt` input, the summary is written next to that `.txt`.

- `<name>.txt`: the full transcript in paragraphs. Each paragraph starts with its
  `[hh:mm:ss]` timestamp, so a passage can be found in the recording. A new paragraph starts
  at the first sentence end after about 30 seconds (at the latest after 90 seconds), after
  a pause of 2 seconds or more, or (with `--speakers`) when the speaker changes; then the
  timestamp is followed by the speaker label.
- `<name>.srt`: subtitles timed by word timestamps; a Whisper segment is split where its words
  are a second or more apart, so a subtitle or paragraph never spans a long pause. Players pick them up automatically only
  from the recording's folder, so load them by hand (VLC: Subtitle > Add Subtitle File), or move
  the `.srt` next to the recording.
- `<name>.checked.txt` (with `--check`): the transcript with names and corrected speaker labels.
- `<name>.<lang>.txt` (with `--translate`): the local translation, same paragraphs and timestamps;
  `<name>.<lang>.checked.txt` with `--check-translation`.
- `<name>.summary.html` (made from the checked text if there is one): In short, Main ideas (every idea, proposal, argument and number, grouped
  by topic), Decisions, Tasks (what, who, due, timestamp), Dates and deadlines (every date
  reference, relative ones kept as said), Open questions, Topics by time. Every bullet has a
  timestamp; empty sections are left out except the dates. Written entirely in the meeting's
  language, headings included, without introductions or repetition. Check it against the
  transcript before passing it on. The prompt is in `app\summary_prompt.md`; the first line names
  the AI that made it.

Recognition makes mistakes with names and technical terms, and the speaker labels with
overlapping speech, similar voices and people who say very little.

## Folder layout

The top level holds only the shortcuts and the guides; the scripts are in `windows/` and `macos/`, everything else is in `app\`.

| Path | Content |
|---|---|
| "Расшифровать запись", "Расшифровка встречи на лету", "Установка и обновление" (`.lnk`) | shortcuts with icons, made by `windows\setup.cmd` (not in git) |
| `windows\drop-files-here.cmd` | drag-and-drop entry point with the questions |
| `windows\live-transcribe.cmd` | live transcription during a meeting |
| `windows\setup.cmd` | installs `uv` with winget if missing; builds `app\python\`, `app\venv\` and `app\models\`; makes the shortcuts; asks about the Send To menu; moves an old top-level layout into `app\` |
| `windows\send-to-menu.cmd` | add or remove the Send To menu entry |
| `windows\transcribe.cmd` | command-line entry point |
| `README.md`, `ИНСТРУКЦИЯ.md` | short description; user guide in Russian |
| `docs/TECHNICAL.md`, `docs/THIRD_PARTY.md`, `docs/screenshots/` | this file; licenses of the models and packages; the README's screenshots |
| `LICENSE` | MIT |
| `terms.txt` | your terms for Whisper (optional, not in git) |
| `app\transcribe.py` | the tool |
| `app\live.py`, `app\live_gui.py` | live mode: capture, mixing, transcription in pieces; its window |
| `app\ai_engines.py` | finding and calling the AI for the check and the summary |
| `app\checker.py`, `app\check_prompt.md` | the text check: applying the AI's findings; the instructions it gets |
| `app\summary_prompt.md` | the instructions the AI gets for the summary |
| `app\summary_notes_prompt.md` | notes per part of a long transcript, for local models |
| `app\download_models.py` | model download |
| `app\shortcuts.py` | Windows shortcuts with icons: in the tool folder and in Send To |
| `app\ui_text.py` | the interface texts in English, German and Russian, and how the language is chosen |
| `app\translator.py` | local translation (Opus-MT in ONNX), also during the live mode |
| `app\screenshots.py` | screenshots during the live mode and the transcript as Markdown with them |
| `app\screen_video.py`, `macos/screen-recorder/` | macOS: the screen video during the live mode (a ScreenCaptureKit helper in Swift, built by setup and the release) and the sound added to it after Stop |
| `app\translation_checker.py`, `app\translation_check_prompt.md` | the AI check of a translation; the instructions it gets |
| `app\live_tiny.py`, `macos/build-tinyasr.sh` | macOS: live text with TinyASR; builds its library from a pinned commit |
| `app\icons\` | `transcribe`, `live`, `setup` as `.ico` (Windows) and `.png` (window icon); `make_icons.py` draws them |
| `app\requirements.txt` | pinned packages (`av` must stay below 15 for faster-whisper 1.2.1) |
| `app\ai.local.ini`, `app\ui.local.ini` | where the summary AI was found, if a path was entered; the interface language, the live window's last meeting language and microphone (not in git) |
| `app\python\` | private Python 3.12 (installed by uv) |
| `app\venv\` | virtual environment with the packages and the NVIDIA CUDA libraries |
| `app\models\large-v3-turbo\` | the Whisper model, so it works offline |
| `app\models\diarization\` | the voice separation models |
| `app\models\translation\` | the translation models, downloaded on first use |
