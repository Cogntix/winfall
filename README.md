<div align="center">

<img src="docs/winfall-icon.png" width="96" alt="WinFall">

# WinFall

**Talk, it clicks.** A hands-free voice and screen assistant for Windows 10 and 11.

[![Download WinFall-Setup.exe](https://img.shields.io/badge/Download-WinFall--Setup.exe-6C54F5?style=for-the-badge&logo=windows)](https://github.com/Cogntix/winfall/releases/latest/download/WinFall-Setup.exe)
[![Download source](https://img.shields.io/badge/Download-Full%20source-101828?style=for-the-badge&logo=github)](https://github.com/Cogntix/winfall/releases/latest/download/WinFall-source.zip)

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Tests](https://github.com/Cogntix/winfall/actions/workflows/windows.yml/badge.svg)](https://github.com/Cogntix/winfall/actions)
![Windows 10 | 11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4)

A product of [Cogntix LLC](https://cogntix.com) · free and open source under the MIT licence

</div>

---

## What it is

WinFall listens while you work. Say *"open Notepad and write a shopping list"*, *"check the weather in Colombo"* or *"open a Google Doc and draw a house with a sun"* and it does it with your mouse and keyboard, one checked step at a time. There is no button to press and no wake word.

A small glass button at the top of your screen shows what it's doing: listening, thinking, working, waiting for your OK, or done. You can keep talking while it works ("make it red", "use Edge instead", "stop") and it follows you straight away.

It works with the AI model you choose: OpenRouter, OpenAI, Anthropic Claude, Google Gemini, Groq, DeepSeek, or a local model in Ollama or LM Studio. Your keys stay in Windows Credential Manager on your PC, and there is no telemetry.

WinFall is a Windows take on the ideas of [Freefall](https://github.com/walidboulanouar/freefall) (macOS, MIT).

## Download and install

1. Download **[WinFall-Setup.exe](https://github.com/Cogntix/winfall/releases/latest/download/WinFall-Setup.exe)** (about 30 MB).
2. Run it. It installs for your account only: no admin rights, and no separate Python needed.
3. A short setup connects your AI model (it must pass a live test), picks a voice service, and tests your microphone.

The installer is signed by **Cogntix LLC**. The certificate is Cogntix's own, so Windows may show *"Windows protected your PC"* the first time. Click **More info**, then **Run anyway**. To have Windows show "Cogntix LLC" as the publisher on your own PCs, run `Trust-Cogntix-LLC.bat` from the [release](https://github.com/Cogntix/winfall/releases/latest) once.

To uninstall, use Windows Settings > Apps > Installed apps > WinFall.

## Features

- **Hands-free voice.** WinFall is always listening, with no wake word. It checks each sentence and ignores conversation, TV and noise.
- **Real time.** Your words appear live as you speak, and new instructions interrupt the current step.
- **Two modes.** **Drive** does the task for you. **Guide** shows you where to click and explains, and never acts.
- **Drawing.** It can draw in Paint, Google Docs (Insert > Drawing), Google Drawings, Whiteboard or any canvas, using circles, shapes, lines and smooth freehand strokes.
- **Your Chrome profile.** Chrome and web links open signed in to your own profile.
- **Multi-monitor aware.** It follows the screen you're using and reuses windows that are already open.
- **Fast.** Your model plans each task and a quick model of the same provider does the routine steps. Waits end as soon as the screen settles.
- **Safe by default.**
  - It asks first before sending, deleting, paying or typing passwords.
  - Say "stop", press Esc twice, or take the mouse to stop it at once.
  - Its own windows never appear in screenshots.

## Using it

| Do this | What happens |
|---|---|
| Just talk | It works out what's meant for it and starts when you pause |
| Keep talking while it works | It follows your new instruction at once |
| Say "stop", press Esc twice, or move the mouse | Stops immediately |
| Click the glass button | Every action: Stop, Start/Stop listening, Drive/Guide, Open WinFall, Settings, Move, Hide, Quit |
| Click the red badge on the button | Stops the current task |
| Drag the button | Put it anywhere, on any screen |
| Say "yes" or "no" | Answers "Allow this step?" |
| Ctrl+Alt+W | Opens the WinFall window |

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
winfall key set openrouter
```

### Project layout

```
winfall/
  app.py         start-up, hands-free voice, one task at a time
  agent.py       screenshot -> model -> safety gate -> action -> repeat
  listen.py      microphone, voice detection, live and final transcripts
  providers.py   streaming clients for every model provider
  pill.py        the glass button (its own layered window and thread)
  chrome.py      Chrome profiles
  safety.py      allow / ask first / refuse
  ui.py          setup, WinFall window, Settings
  win32.py hooks.py uia.py capture.py executor.py opener.py commands.py prompt.py
installer/       the Windows setup, launcher and uninstaller (C, built with Zig)
tests/           offline tests
```

## Contributing

Contributions are welcome. Star the repo, open an [issue](https://github.com/Cogntix/winfall/issues) for bugs and ideas, or send a pull request. Fork the repo, create a branch, make your change with a test, run `python -m pytest -q`, and open a pull request against `main`. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Privacy

Screenshots and your spoken words go only to the model and voice service **you** pick, using your own keys. Only speech is sent, never silence. WinFall's own windows are kept out of screenshots. Nothing is sent to Cogntix.

## Licence

[MIT](LICENSE) © 2026 Cogntix LLC. You may use, copy, modify and distribute WinFall freely.
