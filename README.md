<div align="center">

<img src="docs/winfall-icon.png" width="96" alt="WinFall">

# WinFall

**Talk, it clicks.** A hands-free voice and screen assistant for Windows 10 and 11.

[![Download WinFall-Setup.exe](https://img.shields.io/badge/Download-WinFall--Setup.exe-6C54F5?style=for-the-badge&logo=windows)](https://github.com/Cogntix/winfall/releases/latest/download/WinFall-Setup.exe)
[![Download source](https://img.shields.io/badge/Download-Full%20source-101828?style=for-the-badge&logo=github)](https://github.com/Cogntix/winfall/releases/latest/download/WinFall-source.zip)

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Tests](https://github.com/Cogntix/winfall/actions/workflows/windows.yml/badge.svg)](https://github.com/Cogntix/winfall/actions)
![Windows 10 | 11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4)
![Version 1.0.0](https://img.shields.io/badge/version-1.0.0-6C54F5)

A product of [Cogntix LLC](https://cogntix.com) · free and open source under the MIT licence

</div>

---

## Contents

[What it is](#what-it-is) · [Download](#download-and-install) · [Things to say](#things-to-say) · [How it works](#how-it-works) · [The voice pipeline](#the-voice-pipeline) · [The action models](#the-action-models) · [Drawing](#drawing) · [Stopping](#stopping-it) · [The glass button](#the-glass-button) · [Models](#use-any-model) · [Commands](#command-grammar) · [What leaves your PC](#what-leaves-your-pc) · [Safety](#safety) · [Build](#build-from-source) · [FAQ](#faq)

## What it is

WinFall listens while you work. Say *"open Notepad and write a shopping list"*, *"check the weather in Colombo"* or *"draw an elephant in Paint"* and it does it with your mouse and keyboard, one checked step at a time. There is no button to press and no wake word.

A small glass button at the top of your screen shows what it's doing: listening, thinking, working, waiting for your OK, or done. When a task is done, confetti bursts around it. You can keep talking while it works ("make it red", "use Edge instead", "stop") and it follows you straight away.

It works with the AI model you choose: OpenRouter, OpenAI, Anthropic Claude, Google Gemini, Groq, DeepSeek, or a local model in Ollama or LM Studio. Your keys stay in Windows Credential Manager on your PC, and there is no telemetry.

WinFall is a Windows take on the ideas of [Freefall](https://github.com/walidboulanouar/freefall) (macOS, MIT). Thank you, Walid Boulanouar, for sharing it open source.

<p align="center">
  <img src="docs/winfall-celebration.gif" width="420" alt="The WinFall glass button when a task is done: a green ring, gold rays, stars and confetti burst out around it and fall away.">
</p>

## Download and install

1. Download **[WinFall-Setup.exe](https://github.com/Cogntix/winfall/releases/latest/download/WinFall-Setup.exe)** (about 30 MB).
2. Run it. It installs for your account only: no admin rights, and no separate Python needed.
3. A short setup connects your AI model (it must pass a live test), picks a voice service, and tests your microphone.

Windows may show *"Windows protected your PC"* the first time, because WinFall is new and its certificate is Cogntix's own. Click **More info**, then **Run anyway**.

To uninstall, use Windows Settings > Apps > Installed apps > WinFall.

## Things to say

Just talk. WinFall works out what is meant for it and starts when you pause.

| You want to | Say |
|---|---|
| **Open things** | "Open Notepad" · "Open the Downloads folder" · "Open Spotify" · "Open youtube.com" · "Open Settings and turn on dark mode" |
| **Write** | "Open Notepad and write a shopping list: milk, eggs and bread" · "Write a thank-you note to my team in Word" · "Type hello world" |
| **Search the web** | "Check the weather in Colombo" · "Search Google for the best biryani near me" · "Find the latest news about the Sri Lanka cricket team" |
| **Email and messages** | "Open Gmail and write an email to Sam saying I'll be late" (it asks before sending) · "Reply to the last email with thanks" |
| **Draw** | "Draw an elephant in Paint" · "Open Paint and draw a red house" · "Draw a butterfly" · "Open a Google Doc and draw a house with a sun" · "Sketch a giraffe in Whiteboard" |
| **Files** | "Make a new folder on the desktop called Invoices" · "Rename this file to report-final" · "Show my recent files" |
| **Browser** | "New tab" · "Close this tab" · "Next tab" · "Go back" · "Refresh" · "Zoom in" · "Scroll down" · "A little more" · "Scroll to top" |
| **Media** | "Play lo-fi music on YouTube" · "Pause the video" · "Turn the volume up" |
| **Windows** | "Show desktop" · "Switch window" · "Take a screenshot" · "Open Task Manager" · "Turn on Bluetooth" |
| **Learn something (Guide mode)** | "How do I change my wallpaper?" · "Where is the print button?" · "Show me how to add a column in Excel" (it points and explains, never clicks) |
| **While it works** | "Make it bigger" · "Use Edge instead" · "No, the other one" · "Wait" · "Stop" |
| **Answer its questions** | "Yes" · "No" (when it asks *"Allow this step?"*) |

**Instant commands** run in about a millisecond, with no model at all: "scroll down", "scroll up 3", "again", "a little more", "next tab", "new tab", "close tab", "zoom in", "go back", "refresh", "copy", "paste", "undo", "select all", "show desktop", "switch window", "press ctrl+s", "click", "double click", "right click", "type hello", "open Notepad".

| Do this | What happens |
|---|---|
| Just talk | It works out what's meant for it and starts when you pause |
| Keep talking while it works | It follows your new instruction at once |
| Say "stop", press Esc twice, or move the mouse | Stops immediately |
| Click the glass button | Every action: Stop, Start/Stop listening, Drive/Guide, Open WinFall, Settings, Move, Hide, Quit |
| Click the red badge on the button | Stops the current task |
| Drag the button | Put it anywhere, on any screen |
| Ctrl+Space (hold) | Push to talk, when *Listen hands-free* is off |
| Ctrl+Alt+W | Opens the WinFall window |

## How it works

<p align="center">
  <img src="docs/winfall-how-it-works.png" alt="How WinFall works: you speak; the ears turn speech into text and ignore talk that isn't for WinFall; the router runs instant commands and Paint drawings straight away and sends anything else to the planner; the planner model sees a screenshot and the app's controls and writes one command per line; each line passes the safety gate; the executor uses the mouse and keyboard; your PC changes, a fresh screenshot goes back to the planner, and when the task is done the glass button celebrates. Saying stop, Esc twice, moving the mouse or the red badge stops it at once.">
</p>

```mermaid
flowchart LR
    MIC["Microphone<br/>always on"] --> VAD["Voice detector<br/>30 ms frames"]
    VAD --> EARS{"The ears<br/>speech to text<br/>is this for me?"}
    EARS -- "not for me" --> X(("ignored"))
    EARS -- "stop" --> STOP["Stop everything"]
    EARS -- "request" --> R{"Router"}
    R -- "instant command" --> GATE
    R -- "draw X in Paint" --> DRAW["Paint fast path<br/>no model round-trips"]
    R -- "anything else" --> PLAN["Planner model<br/>one command per line"]
    SCR["Screenshot<br/>+ app controls"] --> PLAN
    DRAW --> GATE
    PLAN -- "each line as it streams" --> GATE{"Safety gate<br/>allow / ask / refuse"}
    GATE --> EXE["Executor<br/>mouse, keyboard,<br/>UI Automation"]
    EXE --> PC["Your Windows PC"]
    PC -- "screen settles" --> SCR
    PC -- "done" --> ORB["Glass button<br/>summary + confetti"]
```

One task runs at a time. Everything WinFall does, whether it comes from the model, an instant command or a built-in drawing, goes through the same safety gate and the same executor, and every step is written to a local log (`%LOCALAPPDATA%\WinFall\runs`).

## The voice pipeline

The microphone stays open while WinFall is listening. Nothing is sent until you actually speak.

```mermaid
sequenceDiagram
    autonumber
    actor You
    participant Mic as Microphone (16 kHz)
    participant Seg as Voice detector
    participant STT as Speech to text
    participant Ears as Is this for me?
    participant App as WinFall

    You->>Mic: "Draw an elephant in Paint"
    Mic->>Seg: 30 ms frames
    Seg->>Seg: speech = louder than the room + WebRTC VAD
    loop about once a second while you talk
        Seg->>STT: audio so far
        STT-->>App: live words, shown under the glass button
        App->>App: "stop" in the live words? stop at once
    end
    Seg->>STT: whole sentence (after a 0.85 s pause)
    STT-->>Ears: final text
    Ears->>Ears: command verbs ("open", "draw", "type"...)? yes<br/>unclear? one quick question to the model
    Ears-->>App: a request for WinFall
    App->>App: busy? it becomes a new instruction for the running task<br/>idle? it starts a new task
```

- **Cutting out sentences.** A frame counts as speech when it is clearly louder than the room's noise floor (which adapts) and the WebRTC voice detector agrees. A sentence starts after 4 of 6 frames are speech, keeps 0.3 s from before the start, and ends after about 0.85 s of quiet (or 25 s).
- **Speech to text.** "Auto" uses your model's own provider: Gemini Flash-Lite on Gemini and OpenRouter, `gpt-4o-mini-transcribe` on OpenAI, `whisper-large-v3-turbo` on Groq. On OpenRouter, a model that can hear does it in one call that also judges whether the speech is for WinFall. Anthropic and local models use Windows speech on your PC. You can also pick Whisper running on this PC (`local:http://127.0.0.1:8178/v1`): WinFall then only sends audio to 127.0.0.1.
- **"Is this for me?"** Phrases that start with a command verb ("open", "draw", "type", "search"...) or address WinFall by name are for it. Conversation, calls, TV and music are ignored. When unsure, one short yes/no question goes to your model.
- **Speak your language.** Settings > Voice > Language passes your language to speech to text and tells the planner how to read you.
- **Replies.** Answers are written under the glass button.

## The action models

WinFall is an *action model* system: a vision-language model looks at your screen and writes actions, and WinFall carries them out. It uses up to three kinds of model, all from the provider you choose.

| Role | What it does | Model |
|---|---|---|
| **Planner** | Reads the task, the screenshot and the app's controls; writes the next commands, one per line | The model you pick (for example `openrouter:google/gemini-3.1-flash-lite`, `anthropic:claude-sonnet-5-5`) |
| **Quick model** | Takes over routine steps once a plan is going (typing the next line, pressing the next button) | Same provider's fast model: Claude Haiku, Gemini Flash-Lite. Turn off in Settings > Model |
| **Ears** | Speech to text and "is this for me?" | See [the voice pipeline](#the-voice-pipeline) |
| **None at all** | Instant commands and built-in drawings | No model call, no key, about a millisecond |

```mermaid
sequenceDiagram
    autonumber
    participant A as Agent
    participant C as Screen capture
    participant U as UI Automation
    participant M as Planner / quick model
    participant G as Safety gate
    participant E as Executor
    participant W as Windows

    A->>C: screenshot of the screen you're using (max 1024 px wide)
    A->>U: buttons, fields and links of the app in front (#1, #2, ...)
    A->>M: task + screenshot + controls + what happened so far
    M-->>A: open "Paint"   (streamed)
    A->>G: check line
    G-->>A: allow
    A->>E: open "Paint"
    E->>W: start Paint (it was found in the Start menu)
    M-->>A: press #7       (next line, already streaming)
    A->>G: check line
    G-->>A: allow
    A->>E: press #7 (the Pencil button, checked again before pressing)
    A->>C: wait until the screen settles, new screenshot
    A->>M: next turn ...
    M-->>A: done "I drew an elephant in Paint"
```

**Why it feels quick**

- **Commands run as they stream.** The first click happens while the model is still writing the second line.
- **Waits end when the screen settles.** After an action WinFall watches the screen and moves on as soon as it has been still for about 0.2 s, instead of fixed delays.
- **App controls, not just pixels.** UI Automation lists the controls of the app in front, so the model can say `press #7` instead of guessing coordinates. The control is checked again right before it is pressed.
- **The quick model** does routine steps; the planner comes back when something goes wrong.
- **Instant commands and the Paint fast path** need no model at all.

**When the model has a bad moment** (1.0): requests that time out, drop or hit a busy server are retried up to 3 times; reasoning models are asked to think briefly so each step starts fast; there is room for long replies (4,096 tokens); and an empty reply is asked again instead of ending the task.

## Drawing

Say *"draw an elephant in Paint"* (or just *"draw an elephant"*) and WinFall draws it without asking the model anything:

```mermaid
flowchart TD
    A["'Draw an elephant in Paint'"] --> B{"Paint in front?"}
    B -- no --> C["open Paint, wait up to 10 s"]
    B -- yes --> D
    C --> D["press Win+Up: maximise"]
    D --> E["press the Pencil (and a colour, e.g. 'red')<br/>through UI Automation"]
    E --> F["find the white canvas<br/>largest plain white rectangle on screen"]
    F --> G{"Built-in drawing?"}
    G -- "elephant, house, cat, car, tree,<br/>flower, fish, butterfly, bird ..." --> H["scale it into the canvas"]
    G -- "giraffe, robot, castle ..." --> I["one request to your model:<br/>a line sketch on a 100 x 100 grid<br/>(saved, so next time is instant)"]
    I --> H
    H --> J["draw stroke by stroke<br/>every stroke through the safety gate"]
    J --> K["done: 'I drew an elephant in Paint.' + confetti"]
    F -. "no canvas found" .-> M["hand over to the planner<br/>with a note of what was tried"]
```

<p align="center">
  <img src="docs/winfall-elephant.png" width="460" alt="The built-in elephant line drawing: side view with a curled trunk, big ear, tusk, four legs with toenails and a tail.">
</p>

Built-in drawings: **elephant, house, sun, tree, flower, heart, star, cat, fish, car, boat, smiley, butterfly, bird, cloud, mountain, rainbow, rocket.** Anything else is sketched by your model once and remembered in `%LOCALAPPDATA%\WinFall\sketches`.

In other apps (Google Docs, Google Drawings, Whiteboard, any web canvas) the planner draws with the `draw` and `sketch` commands: `sketch "elephant" 300 220 700 480` draws a whole picture in one line, and `draw` lines, circles, rectangles and arcs add details.

## Stopping it

You can always stop WinFall, whatever it is doing:

```mermaid
flowchart LR
    V["Say 'stop', 'please stop',<br/>'cancel that', 'that's enough'"] --> S
    K["Esc twice within 1 s"] --> S
    M["Move the mouse or type"] --> S
    B["Red badge on the glass button"] --> S
    S(("Stop")) --> A["close the model request<br/>even mid-thinking"]
    S --> P["cut the pen stroke or typing<br/>short, mid-way"]
    S --> R["release held keys<br/>and mouse buttons"]
    S --> T["task ends: 'Stopped'"]
```

"Stop" is heard in the live words while you're still speaking, so it acts before you finish the sentence. "Don't stop" and longer sentences that only mention stopping are not treated as stop.

## The glass button

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Listening: you speak
    Listening --> Thinking: you pause
    Thinking --> Working: first action
    Working --> Asking: risky step
    Asking --> Working: "yes" or Allow
    Asking --> Idle: "no"
    Working --> Done: task finished
    Done --> Idle: confetti, then rest
    Working --> Error: stopped or failed
    Error --> Idle
    Idle --> Muted: stop listening
    Muted --> Idle: start listening
```

The button is its own click-through-safe window on its own thread, so it stays smooth while WinFall works. WinFall's own windows, the button, its caption and the celebration are all kept out of screenshots.

## Features

- **Hands-free voice.** Always listening, no wake word, and it ignores conversation, TV and noise.
- **Real time.** Your words appear live as you speak, and new instructions interrupt the current step.
- **Two modes.** **Drive** does the task for you. **Guide** shows you where to click and explains, and never acts.
- **Instant drawings in Paint.** Ready drawings, plus model sketches of anything else, remembered.
- **Drawing anywhere.** Paint, Google Docs (Insert > Drawing), Google Drawings, Whiteboard or any canvas.
- **Your Chrome profile.** Chrome and web links open signed in to your own profile.
- **Multi-monitor aware.** It follows the screen you're using and reuses windows that are already open.
- **A celebration when it's done.** Confetti around the glass button (Settings > Safety to turn it off).
- **Reliable with every model.** Retries, short thinking for reasoning models, and recovery from empty replies.
- **Any model, your keys.** Keys stay in Windows Credential Manager. No telemetry.

## Use any model

Pick a provider and model in setup or Settings > Model. The model must be able to see images (WinFall reads the screen). Model lists come live from each provider, newest first.

| Provider | Planner (example) | Quick model | Voice (auto) |
|---|---|---|---|
| OpenRouter (recommended) | `google/gemini-3.1-flash-lite` (default), `anthropic/claude-haiku-5.5`, `qwen/qwen2.5-vl-72b-instruct`, any vision model | Gemini Flash-Lite or Claude Haiku | Gemini Flash-Lite, or your model if it can hear |
| Google Gemini | `gemini-3.1-flash-lite`, `gemini-3.5-flash-lite` | `gemini-3.1-flash-lite` | Gemini |
| Anthropic | `claude-sonnet-5-5`, `claude-haiku-5-5` | `claude-haiku-5-5` | Windows speech |
| OpenAI | `gpt-6-luna`, `gpt-6.1-terra` | none | `gpt-4o-mini-transcribe` |
| Groq | `meta-llama/llama-4-scout-17b-16e-instruct` | none | `whisper-large-v3-turbo` |
| Ollama, LM Studio, any OpenAI-compatible server | for example `qwen2.5vl:7b` | none | Windows speech, or Whisper on your PC |

## Command grammar

This is what the planner writes. One command per line; each line runs as soon as it is complete.

```
click X Y [right|middle] [x2]   double X Y        move X Y        drag X1 Y1 X2 Y2
scroll X Y DX DY                type "text"       press KEY[+KEY] hold KEY | release KEY
hold mouse | release mouse      wait MS
press #N    type #N "text"    focus #N            (app control N from UI Automation)
open "Notepad"   open "Downloads"   open "https://example.com"
draw X Y X Y X Y ...            (one smooth pen stroke)
draw line X1 Y1 X2 Y2 | draw rect X Y W H | draw circle CX CY R | draw ellipse X Y W H | draw arc CX CY R START END
sketch "elephant" X Y W H       (a whole picture fitted into the box)
point X Y "label" | point #N    circle X Y R    arrow X1 Y1 X2 Y2    highlight X Y W H    clear   (Guide mode)
say "short reply"    note "..."    done "summary"
```

Coordinates are screenshot pixels; WinFall maps them to your screen, on any monitor and any scaling.

## What leaves your PC

| What | Goes to | When |
|---|---|---|
| Your speech (only speech, never silence) | The voice service you pick, or nowhere with Windows speech / local Whisper | While you speak |
| Screenshots of the screen you're using | Your model provider | Once per planning step, while a task runs |
| Names of the app's buttons and fields | Your model provider | With each screenshot. Password values are never read |
| Text of your request | Your model provider | Per task |
| Anything | Cogntix | Never. No telemetry, no account |

A local model (Ollama, LM Studio) with Windows speech keeps everything on your PC.

## Safety

- **Asks first before what you can't undo:** sending, deleting, paying, closing windows with unsaved work, and typing passwords. Answer "yes" or "no", or click. Settings > Safety turns confirmations off.
- **Refuses** risky system commands (for example formatting drives or running scripts you didn't ask for).
- **Stop any time:** say "stop", press Esc twice, move the mouse, or click the red badge.
- **Your input wins.** Taking the mouse or keyboard stops it.
- **Out of screenshots.** WinFall's own windows never appear in what is sent to the model.
- **Local logs only.** Step timings and actions are logged on your PC; nothing is uploaded.

## Build from source

You need Python 3.11 or later.

```powershell
git clone https://github.com/Cogntix/winfall.git
cd winfall
python -m pip install -e ".[dev]"
python -m pytest -q             # offline tests
python -m winfall.gui           # run the app (Windows)
```

Build the installer (runs on Windows, macOS or Linux; needs `pip install ziglang`):

```bash
python installer/build.py       # -> dist/WinFall-Setup.exe
```

See [installer/README.md](installer/README.md) for how the installer works and how to sign it.

### Command line

```powershell
winfall doctor                                   # what's missing, in plain words
winfall run --mode guide --text "how do I change my wallpaper"
winfall run --mode drive --text "open notepad and type hello"
winfall run --mode drive --text "draw an elephant in paint"
winfall key set openrouter
```

### Project layout

```
winfall/
  app.py         start-up, hands-free voice, one task at a time
  listen.py      microphone, voice detector, live and final transcripts, "is this for me?"
  addressing.py  command verbs, stop phrases
  instant.py     instant commands (no model)
  agent.py       screenshot -> model -> safety gate -> action -> repeat
  providers.py   streaming clients for every provider, retries
  prompt.py      what the planner is told
  commands.py    the command grammar
  safety.py      allow / ask first / refuse
  executor.py    runs commands; sketch
  drawjob.py     "draw X in Paint" as fixed steps
  sketches.py    built-in line drawings, and sketches from the model
  canvas.py      finds the white drawing area on screen
  uia.py         app controls through UI Automation
  capture.py     screenshots, waiting for the screen to settle
  win32.py       mouse and keyboard (SendInput), stop mid-stroke
  hooks.py       Esc twice, push to talk, taking over
  pill.py        the glass button (its own layered window and thread)
  celebrate.py   the confetti burst around the button
  opener.py chrome.py voice.py ui.py gui.py cli.py config.py models.py net.py art.py
installer/       the Windows setup, launcher and uninstaller (C, built with Zig)
tests/           offline tests
docs/            pictures for this page
```

## FAQ

**It said the model is not responding.** Update to 1.0: it retries, keeps reasoning models brief and asks again after an empty reply. If it still happens, check your internet connection and your provider's credit, or pick a vision model such as Gemini Flash or Claude Sonnet in Settings > Model.

**Does it work without internet?** With Ollama or LM Studio and Windows speech, yes.

**It drew in the wrong place.** Make sure Paint's canvas is visible and not covered. Say "stop", then try again; WinFall looks for the largest plain white area.

**Can I use push to talk instead?** Yes: turn off *Listen hands-free* in Settings and hold Ctrl+Space while you speak.

**Where are my keys?** In Windows Credential Manager, under WinFall. They are never written to files.

## Contributing

Contributions are welcome. Star the repo, open an [issue](https://github.com/Cogntix/winfall/issues) for bugs and ideas, or send a pull request. Fork the repo, create a branch, make your change with a test, run `python -m pytest -q`, and open a pull request against `main`. See [CONTRIBUTING.md](CONTRIBUTING.md) and the [changelog](CHANGELOG.md).

## Licence

[MIT](LICENSE) © 2026 Cogntix LLC. You may use, copy, modify and distribute WinFall freely.
