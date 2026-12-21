# Changelog

## Unreleased

### A recorder of the speakers that starts on a busy machine no longer cuts a reading off

- On Linux, a program that starts recording what the speakers play (a screen recorder on the output's monitor)
  could end the reading on a busy machine: PipeWire lists a new recording stream for a moment as linked to no source
  (`Source: 4294967295`), and a look that saw it took it for a microphone in use, held speech and let go a second
  later. A stream linked to no source yet records nothing and is no longer counted. Once it is linked, a stream on
  an input is a microphone as before, and one on a monitor is not.

### A microphone the listener overrode does not hold speech again

- When the listener starts speech with a key while a microphone is in use (Previous, or Play on a reply kept
  unheard), speech wins as before. The use of the microphone that was there is now let go until it has stopped once,
  as a use that lasts past the ten-minute ceiling is: it does not hold speech again while it goes on, whatever the
  controller's own pauses. Before, a controller that went more than three seconds without a look (its first reading
  lists the voices before it starts, which takes seconds on a busy machine) forgot what it had seen, found the same
  microphone in use at its next look, and took it for a new use: the reading the listener had started was cut off
  after all. A use that begins after the microphone has stopped is held as ever.

### Windows engine voices follow the default output too

- While an engine's Windows output stream is open, a small watcher asks Windows for the
  default playback endpoint every 250 ms. The endpoint's Core Audio ID is read through
  `ctypes` and the standard library, with no new package. When it differs from the one the
  stream opened on, the next piece is played through a newly opened stream on the current
  default; the old stream is closed and sounddevice's device list is read again first. A
  sentence already in flight stays on the old output, as on the Mac, and the next sentence
  follows the change. The change is noticed within about a quarter of a second even during
  a long sentence.
- If Core Audio cannot give the ID, the default's host API and device name from
  sounddevice's list are used instead (not its index, which can change when the list is
  read again). A list that cannot be read means the output does not move. The macOS
  Core Audio way and the Linux per-sentence players are unchanged; no watcher runs there.
- Windows's own voices already hand each sentence's WAV to `winsound.PlaySound`, which
  opens the current default for that sound; they have no long-lived stream to reopen, so
  no change was needed there.
- Tests on the Windows runner use a stand-in device list to show that a name stays the
  same through reordering and changes with another host API or device, that the watcher
  notices a moved default, and that the server closes the old stream, refreshes the list
  once and opens the new device. The real Core Audio probe is checked on a PC with an
  output. Hearing the change on speakers and headphones is for the owner's round.

### Kokoro on Windows

- `vc setup kokoro` now works on 64-bit x86 Windows. The lock file
  `kokoro-requirements-windows.txt` pins the 76 Python packages with the
  SHA-256 of their win_amd64 wheels for Python 3.12; `kokoro_supported()`
  accepts x86-64 Windows and refuses other Windows architectures with a plain
  reason.
- Setup downloads about 437 MB: the engine's Python runtime (about 22 MB), the
  speech packages (about 89 MB) and the Kokoro model with its English voice
  Emma (about 326 MB). It installs into the same private engine folder and takes
  about 1 GB on disk. The licences are the unchanged ones documented in
  `docs/engines.md`: Kokoro-82M and the converted model are Apache-2.0, misaki
  is Apache-2.0, phonemizer-fork and espeak-ng are GPL-3.0-or-later,
  espeakng-loader names no licence on its PyPI page, and ONNX Runtime, spaCy,
  its English data and sounddevice are MIT (NumPy BSD-3-Clause with bundled
  permissive licences). Setup names these before downloading anything.
- The pronunciation data's short-path fallback no longer calls `os.getuid()`
  on Windows: the per-user temporary folder and a plain account name are used
  there. The Windows eSpeak data is copied into the same short
  `espeak-ng-data` folder layout Kokoro uses on the other systems.
- The `engines on Windows` workflow can lock the Windows list, and its new
  `kokoro` job runs `vc setup kokoro`, fetches the model and `bf_emma`, has the
  server speak into the null sink (`VC_ENGINE_SINK=null`) and checks that it
  reports one sentence synthesized and spoken. Ears and real output devices
  remain for the owner's round.

### Windows endpoints are owner-only named pipes

- On Windows a controller, an engine's server and the reader keys no longer listen on a
  loopback TCP or UDP port. Each endpoint is a named pipe under
  `\\.\pipe\voice-companion-...`, derived from the private home and the session's endpoint
  path. Its DACL lets in only the current user's SID and SYSTEM; the random token in the
  endpoint file remains as a second check on each request or key. Endpoint files now name
  the pipe and token instead of a host and port.
- Connections and requests use overlapped Win32 I/O through `ctypes`, with the standard
  library only. A silent client times out at the first-request deadline and does not hold a
  controller's loop; an engine server still handles each connection apart. Reader keys are
  separate messages on a message-mode pipe, so one key cannot run into the next.
- On macOS and Linux the Unix socket and datagram transport is unchanged. The Windows
  suite proves a request through the pipe, reads the pipe's DACL back with
  `GetSecurityInfo` (only the current user and SYSTEM), shows that a silent client does not
  hold the loop, and runs `vc doctor`, the bridge and the reader-key hand-over through it.
  A second user on a real machine and the WSL bridge from a distro are for the owner's round;
  CI and private-home runs are the evidence here.

### The keys on Windows

- Windows has global shortcuts for the voice's keys. Ctrl+Alt+Shift+R is Play/pause and, twice
  quickly, Stop; Ctrl+Alt+Shift+V turns the whole engine off and on; Ctrl+Alt+Shift+Period is
  Stop; Ctrl+Alt+Shift+Left and Right are Previous and Next sentence, and twice quickly a
  paragraph; Ctrl+Alt+Shift+Up and Down are Faster and Slower. The helper sends the controller
  the same commands as on the Mac, with the moment Previous or Next was pressed, so the
  controller's own rule tells one press from two. Faster and Slower step the speed as `vc faster`
  and `vc slower` do and tell a reading that is sounding in the keys' session to take the new rate
  at once.
- The helper registers the shortcuts with `RegisterHotKey` through `ctypes`, on the thread that
  drains its `WM_HOTKEY` messages: nothing is installed or hooked, a key another program holds
  is logged and asked for again every two seconds, and the key is let go when the helper ends.
  It is started with the first reading or the `hello` of a reader front end, opens no console
  window, and stays when its controller ends. `vc media --probe` registers the shortcuts, says
  which took and lets them go again.
- The hardware media keys stay with Windows's own media controls. They are never taken from a
  player the user started, whether before or after our reading; the shortcuts do the same
  actions. `vc doctor` says which shortcuts are live and that the media keys remain with
  Windows, where it used to say that the media keys were not on Windows yet.
### Windows's own voices read without a wait between sentences

- A reading with one of Windows's own voices is said through one helper for the whole reading, as a
  Siri voice is on the Mac. The helper keeps one PowerShell worker with the voice loaded
  (`windows_voices.py --stream`, `windows_voices.ps1 -Action serve`) and makes the next sentence while
  the current one plays. On the PC measured, the silences between three sentences fell from about a
  second each (the next sentence's PowerShell run, 0.91 to 1.01 s, and the helper's start, 0.12 s) to
  about 10 ms; the sound was written to WAV files, nothing was played.
- The stream reports `began` and `spoke` as the Mac's does. The silence before a sentence's first words
  is not yet sound: an ask to stop in it leaves the sentence neither said nor reported. Pause, stop,
  Previous and Next end the reading's helper at once; Play starts the sentence it was in again. A cut
  is asked to stop after the sentence being said. `VC_SPEECH_STREAM=0` brings back one process a
  sentence.
- The PowerShell worker is in a job object and ends with its helper, even when the helper is ended at
  once, so a paused, stopped or replaced reading leaves no voice process behind. The helper's sound
  folder is removed when it ends; folders left by a helper ended in the middle of a sentence are
  removed by the next helper once they are ten minutes old, as before.

### The engine runs on Windows: a controller starts, reads and plays

- Voice Companion's engine runs on Windows as it does with an engine on Linux. `vc` starts from `.cmd`
  launchers beside the shell ones (`bin/vc.cmd`, `bin/vc-python.cmd`), and what Windows does differently lives in
  one module, `voice_companion/platforms.py`: file locks, whether a process lives (`OpenProcess` and
  `GetExitCodeProcess`; `os.kill(pid, 0)` would end it there), ending a process, a detached child, replacing a
  file that is being read (tried again for about a second), the machine's start time (`GetTickCount64`), UTF-8
  on the console, and reading a pipe from a thread.
- A controller starts detached from the command that started it and outlives a captured command; it serves the
  same commands as on the Mac and Linux. Its endpoint, as an engine server's, is a loopback port on 127.0.0.1
  with a random token in the endpoint file under `VC_HOME`, checked on every request. Two controllers obey the
  one voice of the machine, and a killed holder frees it: on Windows the lock is byte 0 of `voice.lock` and the
  record is written from byte 1 on. Session names keep NTFS's forbidden marks, trailing dots and spaces, and
  device names (`CON`, `NUL`, `COM1`...) out.
- A reading goes to its end with an engine voice (Piper, Kokoro, eSpeak NG) played through
  PortAudio/sounddevice, the stream opened through WASAPI's own sample-rate conversion, so that Piper's
  22,050 Hz and Kokoro's 24,000 Hz play on a 48,000 Hz device. Where a process cannot be paused, Pause ends the
  sentence's process and Resume says the sentence again; a sentence is one voice process (there is no speech
  stream on Windows yet). The three short sounds play through `winsound`, in a small helper of Python's own.
- Voices are the engines only for now: `vc setup piper` and `vc setup kokoro` say they are not set up on
  Windows yet, and eSpeak NG needs `espeak-ng` on PATH. Media keys, the pause while a dictation is in use and
  the Quick Action answer "not on Windows yet"; `vc --clipboard` copies through PowerShell.
- The test workflow's Windows job runs on `windows-latest` with Python 3.8 and 3.14, its temporary folder
  named `vc 日本語 home`, and runs the new platform tests and the suites that do not need a POSIX shell. A
  reading to its end, the one voice and a killed holder, the detached child, the endpoint token, UTF-8 on a
  code page 932 console and the `.cmd` launchers are proved there.

### Windows: the suite runs there and Piper speaks

- Piper can be set up on 64-bit x86 Windows: `vc setup piper` downloads its Python runtime (pinned by SHA-256),
  the speech packages from the Windows wheels (pinned in piper-requirements-windows.txt, locked on the Windows
  runner) and the voice en_GB-alba-medium, and the engine's first test loads the model and makes sound. Kokoro
  is not set up on Windows yet; eSpeak NG on Windows still needs the espeak-ng program on PATH.
- Play keys for reader front ends work on Windows: a bridge that answers Play listens on a loopback UDP endpoint
  whose endpoint file in the state folder holds the port and a token, and controllers hand Play to it there too.
- A controller or voice server started by a harness hook asks to break away from the hook's job object
  (CREATE_BREAKAWAY_FROM_JOB), and starts without the flag where the job does not allow leaving it.
- On Windows the arrival chime is Windows's own notification sound (winsound, by name); the three short sounds
  still play their WAV files through winsound.
- The shared `vc` command on Windows is a .cmd launcher over a small Python script in VC_HOME/bin: Python reads
  plugin-root as UTF-8, chooses the plugin's copy or the standalone reader's, and starts its bin/vc.cmd with
  VC_LAUNCH_ROOT. Messages quote a Windows path the way cmd reads it.
- The whole test suite runs on Windows (Python 3.8 and 3.14): the stand-ins for the voice, the sound player, the
  desktop player, the volume writer and the espeak-ng program are Python on every platform (tests/standins.py),
  and the tests run with the engine where they do not need a POSIX shell. A test run's last line now says how
  many tests ran and how many were skipped.
- Faults the Windows suite found and fixed: archive members with a root or a drive ("/tmp/x", "C:x") were not
  refused when unpacking the Python runtime; a record written by hand in voice.lock could not be cleared on
  Windows; the bridge did not wait for a reader front end's Play key while reading its pipe; a controller's
  loopback port nobody listens on gave a timeout instead of "no controller" to the key helper; `vc doctor`
  ignored the microphone stand-in file on Windows; a VC_SOUND or VC_ESPEAK stand-in written in Python is run
  through the interpreter on every platform; a VC_SOUND player written in Python too; a stream's last reports
  could be lost on Windows when its process ended before the pipe reader thread had read them, saying sentences
  twice; pausing a stream on Windows closed its pipe before ending its process, so the paused stream said its
  next sentence; the shared vc shim wrote a POSIX shell script on Windows; Python 3.8's tarfile on Windows
  could not unpack an archive's links; the arrival chime was missing on Windows; a Windows launcher's path was
  quoted the POSIX way.
- Tests that raced on slow runners now wait for the moment they mean instead of a time: the switch going off
  after "VC off.", a retiring engine server finishing its reading, the bridge telling a change of state at most
  once a second, a stand-in voice's complete line before it is stopped, the replaced reading's sentence.
- On Windows the tests that stand the controller still suspend it with NtSuspendProcess; the file-mode test
  denies writes with icacls; the render time limit is 0.75 s there (the shared runner once took 0.52 s).

### Windows's own voices, and two holes the review found

- On Windows the voices built into Windows are the default voices, as `say` voices are on the Mac: `vc voice` shows
  each language's Windows voice and where to add more, `vc voice LANG` lists them, `vc voice NAME` chooses one,
  `vc voice others NAME` gives other sessions one, and `vc test` speaks with one. The modern OneCore voices
  (Windows.Media.SpeechSynthesis: David, Zira and Mark on an English machine, and whatever installed languages have)
  are synthesised by built-in Windows PowerShell 5.1 to a WAV file, and Python's winsound plays it sentence by
  sentence; there is no new dependency. A language without a Windows voice still goes to an installed engine.
- A reading on Windows pauses, resumes and stops as on the Mac: one helper process per sentence, ended by pause or
  stop and begun again by resume; 192 words a minute is WinRT's SpeakingRate 1.0. Pause markers [[slnc N]] are
  silences; the Windows voice lists are kept in system-voices.json, with a registry stamp.
- The Windows shared `vc` command starts the chosen copy's Python with voice_companion\cli.py directly instead of
  starting the copy's bin\vc.cmd again, so an argument passes through cmd at most once (shim version 3). A text
  holding `"`, `&`, `|`, `%`, `^`, `!` and Japanese reaches the reader whole, with no command run.
- A controller and an engine's server wait at most 100 ms for a request's first line; a connection that sends
  nothing no longer holds the controller's serving loop (or an engine server's handler for 5 s).

### Windows, fourth step: the console window, Piper's first setup, and an install with its own Python

- A program the engine starts in the background on Windows no longer opens a console window. A venv's
  Scripts\python.exe is a launcher that starts the real interpreter as a child; started with DETACHED_PROCESS
  it had no console, so Windows gave the child a new one with a window. Detached programs now use
  CREATE_NO_WINDOW and keep CREATE_NEW_PROCESS_GROUP and the breakaway fallback; their children inherit the
  hidden console, and they still outlive the command or console that started them.
- vc setup piper works on a Windows PC with only Windows's own voices: before an engine exists, the missing
  sounddevice environment is no longer taken for a missing sound output (the engine's first test after the
  install proves it). vc doctor counts Windows's voices as the speech engine, says sound is played through
  them, and lists each language's Windows voice and Piper hint as vc voice does.
- install.ps1 installs for one user on Windows with Windows PowerShell 5.1 and no administrator rights. It
  copies the engine to %VC_HOME%\engine, downloads and verifies the pinned Python 3.12.16 runtime into
  %VC_HOME%\python, writes the shared %VC_HOME%\bin\vc.cmd (shim version 4), and changes no setting or sound.
  -AddToPath adds only %VC_HOME%\bin to the user PATH; -Uninstall removes it and -Uninstall -KeepData keeps
  settings, voices and the runtime. vc-python.cmd and the shim prefer the bundled Python, never the Microsoft
  Store alias, and point to install.ps1 in one line when no Python is installed.
- The Windows tests that make symbolic links skip with their reason only where Windows refuses a link (no
  Developer Mode), and still run on the runner. The ghost-holder test now forces the stale-lock moment instead
  of racing it; the engine's behaviour was right and is unchanged.

### The shared `vc` command on Windows runs an add-on, and Git Bash finds the Python

- On Windows the shared `vc` command (the shim `vc.cmd` starts, `vc-shim.py`) runs the command-line entry point
  of whichever copy answers: an add-on root has `vc_agents\cli.py`, an engine copy has `voice_companion\cli.py`,
  and where a root carries both the add-on's is used. It runs the chosen entry with the same Python that
  started the shim. The shim version goes from 4 to 5, so the next `install.ps1` run (or any caller of
  `state.ensure_cli_shim()`) rewrites it; a copy of the older shim cannot write over the new one.
- `bin/vc-python` works when a hook's `sh` runs in Git Bash on Windows: under `uname -s` `MINGW*` or `MSYS*` it
  makes the same choice as `bin\vc-python.cmd` (`%VC_HOME%\venv\Scripts\python.exe`, then
  `%VC_HOME%\python\python.exe`, then the first Python on PATH that is not under `WindowsApps`, then `py -3`),
  starts `python.exe` directly, takes `VC_HOME` written `C:/...` or `/c/...`, and keeps spaces and non-ASCII
  paths. With no Python it prints the `install.ps1` line and exits 127, or runs the `VC_NO_PYTHON` script, as
  the POSIX launcher does. macOS and Linux take the same path as before.
- The test workflow has a `test-windows-2022` job beside `test-windows`: Windows Server 2022, the Windows 10
  generation, with Python 3.12 and the same steps (the unit tests, then Windows's own voices), while
  `windows-latest` stays on 3.8 and 3.14. The job reports its result without turning the run red until the
  faults it found are fixed.
- Tests: the Windows shim test covers an add-on root, an engine root, both CLIs in one root and a `vc_agents`
  folder without `cli.py`; `GitBashLauncherTest` runs the real `bin/vc-python` through Git's `sh.exe` and
  `bash.exe`, with private homes and `C:/` and `/c/` spellings.

### Windows pauses speech while a program uses the microphone

- On Windows speech pauses while another program uses the microphone, with the rule the Mac has: it stops at
  once and drops what waits, takes nothing new while the microphone is in use, holds nothing for about a
  second after it is free, treats a use that was there at the controller's first look as background until it
  has stopped once, and lets go after the ten-minute ceiling. `vc doctor` prints the rule and names any app
  in use.
- The reader uses the standard library's `winreg` only and opens no microphone: it reads the user's microphone
  consent records (the store behind Settings > Privacy & security > Microphone) under
  `HKCU\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone`. An app
  is using the microphone while its `LastUsedTimeStart` is not zero and its `LastUsedTimeStop` is zero.
  Packaged apps are named by their package family name and desktop apps by their executable's file name, from
  the `#`-encoded path in the key; keys nested under one belong to the same app. A record with no start, a
  missing or non-numeric time or another stop is not in use, and a store that cannot be read means it cannot
  tell and never holds speech.
- `VC_MIC` takes the stand-in's line `app <name>` for a named app on every system, and the controller names it
  as an app with no process id. Tests inject store trees and a `winreg` stand-in, write a scratch key under
  `HKCU\Software` and read it back (removed afterwards), and cover a named app's hold and release, the
  stand-in's lines and the doctor lines. A real app recording, Windows's own stop-time updates and Windows 10
  without the store remain for the owner's round.

### The Windows shim names no front end, and Windows Server 2022 is a blocking job

- The Python helper behind the shared `vc` command on Windows runs `<chosen root>\bin\vc.py` when that file
  exists and `<chosen root>\voice_companion\cli.py` otherwise, with the chosen interpreter and the same
  arguments. The engine no longer names the add-on's `vc_agents`; the add-on ships `bin/vc.py` and vendors
  this engine. The shim version goes from 5 to 6.
- Unpacking an archive on Windows: `tarfile` extracts only files and directories there, and a link goes
  through `_make_link`, which copies the file when Windows refuses the symlink or hardlink privilege. Python
  3.12's `data_filter` no longer raises `EINVAL` under a temporary folder with Unicode characters and spaces.
- The priority-order tests wait for Windows' 15 ms clock step to pass after enqueueing readings that must
  count as already waiting when the replay starts (`PriorityCase.wait_for_tick()`), so their two fixtures no
  longer race the clock.
- The `test-windows-2022` job is blocking again: its `continue-on-error` is removed now that the faults it
  found (a link under a Unicode path, and three orderings of `test_priorities_list`) are fixed.

### A reader's reading is a session of its own

- A reading that a reader front end starts (`vc say`, the Quick Action, an app through the bridge, web pages
  included) plays in the reader's own session, `vc-say`, and no longer in the session that has the voice. It is
  one-time: when it finishes, is stopped or is replaced by a new `read`, it leaves the list. Previous and Next find
  nothing of it, as on an empty list, and reading it again is a new reading. A paused reading has not ended: Play
  takes it up.
- The fault this ends: a page read aloud sat in the queue of the session that had the voice. A reply of that
  session waited behind it without a sound, and stopping the page dropped the reply with it, so Previous went to
  the reply before.
- Who has the voice is not touched: it is the same session before, during and after the reading. While the reading
  sounds the keys act on it. When it has ended they are with the session they were with before: the pinned one,
  else the one last written in, else nobody.
- A reply, an update, a prompt line or a ping that comes while a reader's reading sounds waits for the voice in its
  own controller and gives the arrival sound, once. It is said when the reading finishes, is paused or is stopped,
  and it is in its own session's list. The speak tool's reading keeps the session with the voice, as before.
- A text has left the list before the bridge writes `finished` or `stopped`, so whoever hears of its end finds
  nothing of it. Between two batches of a text that reads on, the keys stay with the text.
- The protocol number is 12, it was 11: the answer of `history` no longer lists a reader's reading that has ended
  (its fate is in the new `ended`), and `end` takes a reader's reading out of the list. A bridge of number 11 would
  take a stopped reading for one that was read. A controller of number 11 is asked to retire at the next reading,
  and an app refuses an older engine and says to update it.

### Kokoro's voices load again

- No Kokoro voice loaded since voices are added one at a time (83bb0d0): a reading in one fell back to another
  voice, the log said `module 'catalogue' has no attribute 'create'`, and a new Kokoro install failed at the engine's
  first test, which is the same command. A voice's server runs as a file, so Python put the server's folder first on
  its path, ahead of the packages a model needs. spaCy, which Kokoro's English needs and which is prepared when the
  model loads, asked for the package `catalogue` and was given the engine's own `engines/catalogue.py`, the list of
  voices that can be added.
- The server and the client of a voice now take their own folder off the path before anything else is imported, so
  no module of the engine answers to a bare name there, whatever a model's packages are called. Piper was not
  affected, and loads as before.
- Two tests keep it so: one runs the server and the client as the engine does, beside a package named `catalogue`,
  and looks at what Python would find for every module name of their folder; one checks that no module beside a
  program of the engine is named like one of Python's own.

### The Mac's voices are listed once, not at every start

- The lists of the Mac's voices (`say -v ?` and AVFoundation's) are kept between starts in
  `~/.voice-companion/system-voices.json`. Every `vc` command, controller and voice menu that needed a voice asked
  macOS again, about a second each time and seconds on a busy Mac: `vc voice --json` took 1.0 s and takes 0.14 s
  once the lists are kept, and a new controller begins its first reading 0.6 s sooner. Each list is asked only when
  a process needs it, and kept on its own.
- A kept list is used while nothing has changed where macOS keeps its voices: the asset folders under
  `/System/Library/AssetsV2`, three levels deep (a downloaded voice is a folder there, made when its download begins
  and removed with the voice), the `Speech/Voices` folders, the Applications folders and the voice settings. Looking
  takes a few milliseconds. A list asked within two minutes of a change there is kept for 15 seconds only, as a
  download may still be under way, and no list is kept longer than ten minutes.
- So a voice downloaded or removed in System Settings is used, or no longer offered, by the next process at once,
  and by a controller that runs within 15 seconds, as before; a change macOS makes anywhere else within ten minutes.
- Nothing is kept off macOS, where the voices are the engines' own files and listing them takes no time, and keeping
  the lists never makes the home folder. `VC_SYSTEM_VOICES` names another file: the test runner points every test of
  a run at one, so the suite asks macOS once instead of over five hundred times.

### `vc on` when playback is slow to answer

- `vc on` always says what it did, and never leaves the voice off. It waited two seconds for the controller to take
  the switch and did not catch the wait running out: a new controller that was still listing the voices (seconds on a
  busy machine) made it end with a traceback and print nothing. It now waits up to 6 seconds (less where a front end
  sets the client's patience), and when the controller has not turned the switch on by then, it turns it on itself and
  says `Voice Companion is on. Playback did not answer in time, so you may not hear "VC on."`. A controller that gets
  to the command later finds the switch on and plays what waits.
- A key typed as a command (`vc play`, `pause`, `stop`, `previous`, `next`) whose controller does not answer in time
  says `Playback did not answer in time. Try again in a moment.` instead of a traceback, and `vc` alone leaves out
  what plays when the controller does not answer.
- The microphone's first look, in which what is already in use is taken for background listening, lasts two
  seconds of looking: time in which the controller stood still while looks were wanted counts as 0.4 s at most. A
  controller that prepared its first reading for three seconds on a busy machine used the first look up without
  looking, and a dictation in use from the start was found after it and held the reading as if a person dictated.
- `vc next`, and the bridge's `key` Play or Next, that start a controller because none runs wait for its first answer
  as `vc on` does: before it answers it says where things stand or reads a reply, and the first time it loads what it
  reads with, seconds on a busy machine. `vc next` ended with a traceback then, and the bridge said that the playback
  controller was not there.

### The voice of the other sessions, per language

- The other sessions have a voice per language, as the main session has: the setting `others_voices` (language to
  voice). A line of another session in a language is read by that language's entry where it is set and can read it,
  else by the main session's voice for that language. Before, one voice read the lines of its own language, and every
  other language silently had the main session's voice.
- `vc voice others NAME` sets the voice for that voice's language; `vc voice others` says, per language that has one,
  what the other sessions speak in, and that every other language has the main session's voice; `vc voice others
  auto` gives every language the main session's voice again, `vc voice others LANG auto` one language, as does
  `vc config others_voice.LANG auto` (`vc config others_voice.LANG NAME` sets one).
- An `others_voice` of an older copy is carried over once, by the first reading of the settings: it becomes the entry
  of its voice's language, and the old key goes. Removing a voice or an engine clears the entries that name it
  (`others_voice.LANG`).
- `vc voice --json` gives each language's `others` (the voice id or null, and its label); the one `others` at the top
  is gone.
- The protocol number is 11, it was 10: the list of voices a menu reads changed (only the voices you have, the other
  sessions' voice per language, each engine's `samples`). Nothing a controller takes or answers changed; a controller
  of number 10 is asked to retire at the next reading. The number is the one the bridge's `hello` gives, so an app
  can refuse an older engine and say to update it.

### Voices one at a time: the catalogue, `vc voice add` and `vc voice remove`

- Voice Companion ships no engine and no voice. `vc setup piper` downloads the engine with one voice, Alba (about
  183 MB, was 309 MB with three voices); `vc setup kokoro` the engine, its model and one voice, Emma (about 481 MB,
  was 510 MB with all 54). What setup and its dry run print, and the licences they name, follow from that one voice.
- `vc voice catalogue [ENGINE] [LANGUAGE] [--json]` lists every voice of Kokoro and Piper that can be added: its id,
  name, language, quality and size, its page (for Piper the MODEL_CARD beside its files, for Kokoro the model's card),
  the words of its licence where they are known, the kind of its terms (`open`, `restricted`, `unknown`), and whether
  it is here; and of each engine the page where its voices can be heard first (`samples`), what setting it up takes
  before its first voice, and its licences. Piper's list is its catalogue, `voices.json` in its voice repository,
  fetched when it is asked for, at most once an hour, and kept in `engines/piper-voices.json` with its age and
  revision; when the network is away the copy is used, and the list says how old it is.
- `vc voice add ID` downloads that one voice (for Piper its two files only), with setup's progress lines, and installs
  its engine first, with that voice, where it is not installed. A voice whose terms are restricted or not known asks
  once before it downloads and names its page: yes at a terminal, `--yes` elsewhere. Lessac and Claude are no longer
  retired: like every voice of the catalogue they can be added, after their terms ("for research use only (Blizzard
  2013 licence)"; "its origin and terms are unclear: read its page"); every other voice not read at its source says
  "see its page". A pinned voice is checked by SHA-256, any other by the size and MD5 the catalogue gives. A signal to
  end deletes what was half-downloaded.
- `vc voice remove ID` deletes one voice and sets back to auto every setting that named it; the engine stays, also with
  no voice left (`vc setup NAME --remove` removes it).
- `vc voice`, `vc voice --json` and the voice menus list of an engine only the voices you have, not its catalogue:
  Piper's whose files are here; Kokoro's in its record (`voices` in its `installed.json`) or named by a setting. An
  engine installed before keeps everything it uses: Piper's files are its voices, and a Kokoro without the record
  keeps the voices a setting names and each language's default. `auto` reads with a voice you have. `vc voice --json`
  gives each engine's `samples`; a voice's `label` names its quality when it is not medium ("Piper Cori, High, en-GB").
- `vc setup piper` on an installed Piper no longer adds the voices of this copy's table; `vc voice add` adds a voice.
  A low or extra-low Piper voice (16000 Hz) is brought to the rate the server plays. The setup's first test, and the
  server's first voice, are the voice that is here.

### The main session and the other sessions, the licences before a download, and an engine removed cleanly

- The session the voice is with is the main session; every other one is one of the other sessions. `vc voice
  others`, `vc voice` and `vc help` say "the main session's voice" where they said "the same voice".
- `vc voice --json` also gives `others`, the voice of the other sessions: the id of its row, or null when they
  have the main session's voice, and its line, so that a menu reads no prose. A voice is `installed` only when it
  can read now: a Piper voice whose files are not here yet is not. A Piper voice offered no more is listed where
  a setting still reads with it.
- Voice Companion ships neither Kokoro nor Piper. `vc setup kokoro` and `vc setup piper` say, before they
  download anything, that the engine is not part of Voice Companion and that you use it under its own licences,
  then what is downloaded, from where and under which licence, and the address of the full list in
  `docs/engines.md`. A licence its source does not state is not named: the line gives the page to read it.
  The facts are one table, which `vc voice --json` gives as each engine's `downloads` and `licenses` and each
  engine voice's `license` and `source`.
- `vc setup kokoro --remove` and `vc setup piper --remove` remove that engine and nothing else. A reading in one
  of its voices ends as a skip ends it, and what waits goes on in the voice `auto` gives; the record that it is
  installed goes first, so no sentence starts it again on the way. Its server stops, that one alone, through its
  own socket, and by the process id it gives if it does not leave. Its folder goes (its Python runtime, packages,
  model and voices), with its log and what a failed setup left. `voice`, `voice.LANG` and `others_voice` that
  name one of its voices go back to auto (`others_voice` stayed before). It says what it deleted and how much disk
  that freed, and exits with 1 and a sentence when something could not be deleted. It deletes through a link only the engine's own
  folder (one that holds its record or the Python runtime setup unpacks); any other link, and `downloads`,
  `NAME.before` or the log when it is a link, goes alone, and the path of what it led to is said. `vc voice --json`
  gives the disk that removing an installed engine frees (`disk_bytes`), which counts nothing behind such a link. Before, it stopped the servers of every engine, left
  `others_voice` naming a voice that was gone, and did not say what it freed.

### A recording of what plays is no microphone

- On Linux a program that records what plays, from the monitor of a sink (a screen recorder that takes the
  system's sound, or `parec` on `@DEFAULT_MONITOR@`), no longer holds speech back. It counted as a microphone in
  use, so a reading stopped the moment such a recording began; found on a real Ubuntu 26.04 desktop. A program
  that records from a microphone or another input source holds speech as before. While something records, the
  look asks `pactl list short sources` once more to tell a monitor from an input; when that call fails, the look
  cannot tell, as a failed look could not before.

### A voice menu, slower speeds that are slower, and new voices found at once

- A voice downloaded while a playback controller runs is used from the next reading. The controller asked
  macOS for the installed voices once and kept the list for its life, up to an hour with nothing to read, so
  a new Siri voice went unheard until it was restarted. The lists are asked again once they are 15 seconds old.
- `vc voice --json` gives a voice menu what it shows: per language the voice in use, whether `voice.LANG` or
  the voice of all chose it, and the voices that could read it, best first; per engine whether it is
  installed, or can be on this machine and how much it downloads.
- A slow speed is as slow as it asks with the Mac's voices. The AVFoundation rate was a straight line, which
  gave 120 words a minute a third more time where it needs 1.7 times, and 0.5× was barely slower than 0.75×.
  The rate now follows a table measured without sound on four voices (`scripts/dev/av_rate_table.py`), down to
  about half the normal speed, the slowest these voices go.
- `vc faster` and `vc slower` step through 0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75 and 2: finer below
  the normal speed, and down to half of it.

### Lessac and Claude are offered no more

Lessac's recordings, Lessac Technologies' data for the Blizzard Challenge 2013, are licensed under its Research
Licence Agreement, which allows research use only and rules out any commercial use. Claude's model card names no
dataset and no speaker, so the rights in its recordings cannot be traced to their source.

- `vc setup piper` downloads three voices, about 309 MB instead of 435 MB, and Piper takes about 0.6 GB of disk
  instead of 0.7 GB. `vc voice piper` lists Alba, Cori and Davefx.
- Alba reads an English text when Piper chooses the voice; it was Lessac. Davefx reads a Spanish text; it was
  Claude. The voice table gives Davefx as a man's voice; it gave every Piper voice as a woman's.
- Where the files of Lessac or Claude are already on the machine and a setting names it, it reads on as before,
  at the level measured for it. Where its files are not there, it is like any voice that cannot speak: the
  automatic choice reads instead.
- Nothing deletes their files. Setting Piper up again with `--force` moves every voice file the new copy does not
  pin into it, so no voice is taken away.

### What a newcomer meets on Linux

A stranger installed the plugin on a plain Ubuntu, following only the README, and wrote down where they tripped.

- A voice setup checks that sound can be played before it downloads anything. Where it cannot, it says so,
  names the package that brings a sound player, and downloads nothing. A try that failed keeps what it had
  downloaded, so the next one fetches nothing again. The progress of a download names its voice.
- `vc say`, `vc test` and `vc doctor` say so when nothing can be read: no voice installed, or no sound output.
  `vc doctor` shows a speech that failed as a problem. The last error shows its date and goes with the next
  reading that plays. The engine's log says "no sound output" in words.
- Where `vc` is on no PATH, a message that names a `vc` command gives its full path.
- `./install.sh --uninstall` stops everything that runs when no plugin copy is left; `vc helpers stop` names
  what it stopped.
- `vc help` on Linux lists the speech engines of Linux and none of the Mac's commands.
- pip's cache stays in the engine's own folder and goes when a setup has finished.
- `vc doctor` says which version is the engine copy's and which the plugin's.
- `vc setup reader` says that the reader app is not public yet, and prints no address.
- `pw-play` is called with the arguments its current version takes (not yet tried against a running PipeWire).
- The README says that Linux needs a speech engine, which route a Linux person takes, and the sizes the setups
  themselves print.

### The keys of a reader app do what its notes promise

- Play from the app. A reader app decides what its own Play does: while a reading of the voice sounds or is
  paused, a press is the voice's whatever is selected (Play does what its name says), and the app sends the
  bridge's `key` play. The controller asked the reader front ends first all the same, the app that had just
  pressed the key was asked back, and it read its selection in place of what sounded (the first test of the
  Ubuntu reader on a real desktop; the Mac app's menu and panel did the same). Now a `key` play, and the bridge's
  own `toggle` and `resume`, reach the controller with `ask` false: no front end is asked, and Play pauses what
  sounds, continues what is paused, else reads the reply the last ping announced, else plays the sound for
  nothing. The media key, Control-Option-R and `vc play` ask a reader front end first, as before.
- Paragraphs in an app's text. Two quick presses of Previous and Next move by a paragraph, and a paragraph began
  only where a reply's long pause stands. An app's sentences carry none, so two quick presses of Next left the
  app's reading (`stopped`, `interrupted`), and two of Previous near its top went into the reading before it. A
  sentence of a `read` or an `append` may now say `"paragraph": true`: the pause between two paragraphs of a
  reply (700 ms) stands before it, and the two quick presses stop there. A mark on the first sentence of a `read`
  adds nothing; the first sentence of an `append` may have it. A label keeps its own silences and passes the mark
  to the sentence after it. A value other than true, false or null is an `error` that names the sentence. The
  `hello` says `"paragraphs": true`.
- No key leaves a text an app is reading, as the bridge's own `back` and `forward` never did: a `read` and the
  `append`s after it are one text. Previous at its first sentence says that sentence again, and Next at the last
  sentence handed over does nothing while the voice reads on. Two quick presses move by its paragraphs: with no
  later paragraph known the second press of Next does nothing more, and from the first paragraph two presses of
  Previous go to the start of the text. Before, two quick presses of Previous at the first sentence were told as
  `stopped` and then `sentence`, and the app had already hidden its highlight. Only Stop, the end of the text, or
  another reading that takes the voice end it. A reply of an agent, and a text that has ended, keep every rule.
- A text whose last batch the voice read to its end is `finished`, whatever a key skipped or left inside it: a
  press of Next from one batch into the next left the earlier one skipped, and the end of the whole text was
  told as `stopped`, `interrupted`, so the app never asked for the sound of the end. A text the voice came back
  into after its end and left before its end again is still `stopped`, and so is one with a batch that failed.
- The protocol number is 10, it was 9: a controller of number 9 takes `ask` and `paragraph` without a word, asks
  the app back and finds no paragraph in its text.
- The notes said that a front end that takes the Play key is asked only when nothing plays. Since "a selection
  and Play wins" it is asked about every Play of the media key, and the notes say so now.

### A reader front end names a block instead of reading it

- In an agent's reply the voice says "Table on screen." where a table stands and reads none of its cells. The
  reader app read the cells of every table it met, one cell after another (the owner, 2026-12-14: "not as what I
  expected"). A sentence of the bridge's `read` and `append` may now be a `label` in place of a `text`: `table`,
  `code`, `diagram` or `formula`. The voice says the label of that block as it does in a reply, a little quieter,
  with a silence before and after it, in the language of the reading, and with "Pause if you want to look." the
  first few times, once in a reading. The `hello` lists the names it takes (`labels`).
- The label carries its id: `sentence` is written with it when the voice comes to the label, so that the front
  end can show which block is meant. Previous and Next do not stop at it.
- The protocol number is 9, it was 8: a cue may carry a `source`, which a controller of number 8 dropped without a
  word. A cue of a reply carries none, as before.

### The plugin's copy answers where a plugin and the standalone reader are both installed

- The shared command `~/.voice-companion/bin/vc` chose the standalone reader's copy of the engine whenever it
  was installed, and a plugin's copy only without it. A reader app that was installed before the plugin then
  talked to its own copy: it saw none of the plugin's commands, so it could not show what an agent's sessions
  read or move the voice between them, and two copies of the engine did the speaking. Now the copy a plugin
  recorded in `plugin-root` answers while its folder is there, and the standalone copy only without it,
  whichever was installed first (the owner, 2026-12-14). The standalone copy stays in place and answers again
  when the plugin is removed.
- The script's number is 2. A copy never writes over a script with a higher number, so an older copy cannot bring
  the old order back; `state.answering_root()` says the same as the script, and `vc doctor` shows which copy
  answers.

### The command line: what a review found

- On Linux the key helper goes by the same rule as the Mac one (`sounding.key_session`), so `vc keys --session
  NAME` works there, and a pin whose session has had no controller for about ten seconds is dropped.
- `vc keys` says what the keys really act on when another session is being read or is paused, and what the pin
  is for: the session the keys act on whenever nothing else is read or paused.
- Zero, a negative number or a number too large to hold as `speed` in the settings file reads as 1. The last of
  them ended every command with a traceback, and the first two read as the slowest speed.
- `vc speed 1.5` and `vc speed 1,5x` work: a number alone from 0.5 to 4 is a multiple, since words a minute are
  never so few, and a comma may be the decimal mark.
- `vc faster` and `vc slower` say where they stop when the multiple is beyond their last step, and that
  `vc speed Nx` goes on from there.
- `vc setup` with a name it does not know lists the names with their quotes in place.
- The renderer treats the narrow no-break space (U+202F) as a space, as it treats the ordinary one.

### One voice at a time: what a review found

- **A paused reading stays within reach of the keys.** A pause lets the voice go, and what waited in another
  controller is said meanwhile and makes its session the last one. The keys then acted on that session: once
  it had ended, the state said "Ready." though a reading was still paused, Play said there was nothing to
  play, and a later reply of the paused session waited behind it where no key reached it. With nothing
  sounding the keys now act on the reading that was paused last, in whichever controller it is
  (`sounding.key_session`). The record of a controller says since when its reading is paused (`paused_since`).
- **Nothing slips into a take.** A `read` of the bridge and `vc say --now` end what sounds first and hand their
  text over after it, to a controller that may have to be started. A reply that had waited elsewhere could
  start in that gap, say a word and be cut off, and the take dropped it. Whoever takes the voice for the
  listener now says so before it ends anything (`sounding.take_begins`, the file `voice.taking`), a controller
  that asks another one to give way says so as well, and until the take has come nothing that comes by itself
  starts. What waited is said after the listener's reading. A take that never comes is forgotten after three
  seconds.
- **The sound of an end is played with the voice.** A `cue` for `end` that came after the voice was let go
  played over whatever another controller was saying by then. It now takes the voice for the sound when the
  voice is free, and is not played when another controller has it, when the listener is taking it, or when a
  reading waits in the same controller and is about to start.
- **`on` to a voice that is on takes no voice.** It counted as the listener's own action, so a reply that
  waited in the session it reached cut off the reading that sounded elsewhere.
- **A front end is told of every change of the state,** not only of its sentence: while one reading goes on
  the sentence stays the same, and the readings that wait behind it, the speed and the session still change.
- **`stopped` says `interrupted` for a reading the listener stopped,** also when a reply that had waited
  elsewhere is said a moment later. `replaced` is for a reading whose place another one took: the lock's
  record says whether the listener's action took the voice (`asked`).
- **A record nobody stands behind does not keep the voice.** A controller that died leaves its record in the
  lock file, and a reader of it goes by whether that process still runs. With the process number gone to
  another process, what waited elsewhere waited until some other reading took the voice. A controller that
  waits now asks the lock itself once a second and takes such a record out.
- **`on` said while "VC off." is still heard leaves the voice on.** The switch goes off when that line has been
  said, and an `on` that came before its end changed nothing, so the voice went off after the listener had
  switched it on again. The last word counts now, and "VC on." is said after it.
- **A reply that is about to start is not said to wait.** The record of a controller said for an instant that a
  reading waits while nothing plays, between taking a reply and starting it. A front end that looked in that
  instant showed "has a reply waiting" for a second while the reply was being read.
- The voice is let go also when a start raised an error in the look of the serving loop, and a record of a
  controller whose pid file is no text no longer ends `vc` and `vc state` with a traceback.

### The first press of Play after a login reaches the app that reads the selection

- The key helper sends a key it catches to the controller of the session the keys act on, and with none running
  the press was lost. After a login, a restart, or a controller's idle exit (an hour) that is the first press of
  Play or Control-Option-R, the one a new user tries first, and the keys came alive only after something had been
  read once. Now the helper hands that press to the reader front ends directly, as a controller does with
  nothing to play (`readers.hand_over`). A front end that reads its selection starts a controller with its
  `read`, as it does today.
- No controller is started to hear a key, and nothing is said. With no front end listening, with the voice off,
  or when the front end passes because nothing is selected, the press does nothing more; a front end that wants
  the sound for nothing asks for it with `cue`. Previous, Next and a double press with no controller still do
  nothing. With a controller, nothing changes.
- The same in the MPRIS player on Linux.

### `vc setup reader` installs the Mac app

- `vc setup reader` (macOS only; elsewhere it says so in one sentence) fetches the repository of the Mac app that
  reads what you select, github.com/BeardBourne/voice-companion-desktop-app, into `reader-app` in the Voice
  Companion folder, replacing the copy there was, and runs its `install.sh --yes` there: what that script says
  afterwards about updating and removing the app is about a folder that stays. `--app-dir DIR` and `--no-launch`
  are passed on, and `VC_HOME` is as it is. The exit status is the script's: 0 done, 1 failed. An option `vc`
  does not take, or one that lacks its value, is refused in one line with status 1, before anything is fetched.
- The repository is private for now, so the fetch uses your own git access and never asks for a password. When it
  fails the command says in one sentence that access to that repository is needed. `--dry-run` says what would run
  and starts nothing, and `--remove` and `--force` are refused: the command installs.
- One line in `vc help` beside the other setup commands.

### The key helper is started at the hello of a front end that answers Play

- The program that catches the media keys and Control-Option-R was started only with the first sentence a controller
  spoke, so after a login or a restart the keys were not caught until something had been read once. A bridge `hello`
  that names `keys` now starts it too, after its answer: the same launch as a reading's, with no sound and no
  controller. A helper that runs is left alone, a launch that came to nothing is not repeated for a minute, and
  the same keys named again ask for nothing. A `hello` without keys asks for nothing.
- One piece of code starts it for both (`keyhelper.py`): the controller's methods for it moved there unchanged.
- On Linux the MPRIS player is started the same way, and the shared one stays when no controller answers, as the
  Mac helper does. It used to leave ten seconds after the controller it followed had gone, which would have
  ended it before the first reading.
- A key the helper catches goes to the controller of the session the keys act on. What Play does when none runs
  is told in "The first press of Play after a login reaches the app that reads the selection", above.

### The sound for the end of a text is asked for, never guessed

- The bridge no longer plays the sound `end` when it writes `finished`. The Mac app sends a new `read` right after
  `finished` whenever its text goes on, so the sound chimed in the middle of a text. Only the front end knows that
  its text has ended. `{"cmd":"cue","name":"end"}` plays it now, as `{"cmd":"cue","name":"nothing"}` plays the other.
  The controller that read the text plays it, not over a reading that has begun there meanwhile, and keeps the voice
  until the sound has been heard.
- The bridge's `hello` lists the cue names it takes, `"cues":["nothing","end"]`, so that a front end asks only for
  what exists. A bridge from before it sends none, and a front end then asks for no sound.
- The protocol number is 8, it was 7. Nothing a controller takes or answers changed. The number is the one the
  hello gives, so a front end can tell a bridge that plays the end by itself from one that waits to be asked. A
  controller of number 7 is asked to retire at the next reading. No copy with number 7 was released.

### The bridge, for a front end that shows and steers everything that sounds

- `read` takes an optional `title`: what is being read, in the front end's words, such as the name of the
  app the text is in. It is kept with the reading and with what is appended to it, and the state shows it:
  "Reading Slack." Without one the state says "a selection". No text of a reading is written to a file.
- `{"cmd":"key","name":"play"|"previous"|"next"|"stop"}` does what that media key does, on whatever is
  sounding, as `vc play`, `vc previous`, `vc next` and `vc stop` do: for buttons on screen that steer an
  agent's reply as well as the bridge's own reading. `play` is the key that pauses and plays; `stop` is that
  key pressed twice. Play and Next get a controller when none runs. `pause`, `resume`, `toggle`, `back` and
  `forward` keep their meaning: they act on the bridge's own reading and never leave it.
- `{"cmd":"cue","name":"nothing"}` plays the sound that says there is nothing to read, for a front end that
  looked and found nothing.
- `{"cmd":"state"}` is answered with `{"event":"state", ...}`, the object of `vc state --json`. A front end
  that has asked once is told again whenever any part of it changes, at most about once a second, whatever
  changed it. One that never asks is never told, so an older front end sees no event it does not know.
- The `hello` lists the new commands, and its protocol number is 8 (see the sound of the end above, and "One voice
  at a time" below).

### The state: what the voice is doing now, in one sentence from one place

- `vc state` prints one sentence, and `vc state --json` one object: `voice` (`on` or `off`), `sounding`
  (null, or the reading that sounds or is paused: its `session`, a `title` to show, `paused`, and `by`,
  `reader` or `agent`), `waiting` (the sessions whose readings wait, each with `name` and `count`), `speed`
  and `rate`, and `sentence`. The sentence is the first that is true of "Voice off.", "Reading TITLE.",
  "Paused: TITLE.", "NAME has a reply waiting." or "NAME has N replies waiting.", and "Ready." `vc` alone shows
  it among its lines. `vc state` is a command for programs, and is not in `vc help`.
- The title of a reader's reading is the one its front end gave, or "a selection"; the title of an agent's
  reading is the name of its session, or of the session a line speaks for, or "a reply". A title is never
  text of the reading.
- Nothing new is written for it. The state is read from the switch, the settings, the names in the records
  of the sessions (`status/`) and the record each controller keeps of its own session
  (`control/KEY.media.json`). That record gained `by`, `label` and `sender` for the reading that plays or is
  paused, and its `waiting` no longer counts a batch that goes on with a reading, which is no reply that
  waits. `enqueue` takes `by` and `label`; `vc say` and the bridge say `by` `reader`.
- What waits is counted for the session it speaks for, wherever it waits: a ping of another session waits in
  the controller of the session with the voice, and the state names the session that sent it. The record of a
  controller says so in `waiting_by`.
- One rule says which session a key acts on (`sounding.key_session`): the one whose reading sounds; with
  nothing sounding, the session whose reading was paused last, else the session the keys are
  pinned to, else the session that read last. The media-key helper had most of this rule in its own code; it
  is written once now, and `vc play`, `vc pause`, `vc stop`, `vc previous` and `vc next` go by it too while a
  reading sounds or is paused, so `vc play` takes up a paused reading in whichever session it is. What the
  sentence names is what the keys steer.

### Three short sounds: something arrived and waits, a reading has ended, nothing to read

- `arrived`: something came for the listener and waits, because another controller has the voice. It is
  played once, when the reading comes, and its words follow when the reading that sounds ends or is paused. A
  reading that takes the place of one that waited already, as a newer update or a newer ping of the same
  session does, gives none; neither does a reading the listener asked for, or a step, which never waits.
- `end`: the text that a reader front end handed over through the bridge has ended. The front end asks for it
  with `cue`, and the bridge never plays it by itself (see the first entry). Never for an agent's reply, and
  never over a reading that has begun in the same controller meanwhile. The controller keeps the voice until the
  sound has been heard, so what waited in another controller is said after it.
- `nothing`: Play was pressed and there is nothing to read: no reading to continue, no reader front end took
  the key, and no reply waits. A front end may ask for it too.
- The three are small WAV files of the package (`voice_companion/sounds`), sine tones made by
  `scripts/make_sounds.py`. The engine plays them the way it plays the chime for a message that arrived,
  which stays as it was: never while the voice is off or a microphone is in use, never two at once, and
  nothing where no player is there. A new controller command, `cue`, plays one by name.

### One voice at a time, between the controllers of every session

- Every session has a playback controller of its own, and nothing tied the controllers together. While a
  reader app read a selection in a session of its own, a ping or a reply that reached the controller of the
  session with the voice was spoken at once, on top of it. Now at most one controller on the machine has a
  reading sounding. A controller takes a lock in the state folder (`voice.lock`, with `flock`) before it
  starts a speech process, and lets it go when nothing of it sounds any more: its readings have ended and
  nothing waits there, or the listener paused it. The kernel frees the lock of a controller that dies.
- A controller that has something to say while another one has the voice does not start. The reading waits
  in line there, the controller asks again about ten times a second, and it starts when the voice is free.
  The answer of `enqueue` says `voice` `elsewhere`, and so does `status` meanwhile. A step, which is said at
  once or never, is not taken (`why` is `elsewhere`), and the heartbeat keeps quiet.
- What comes by itself never takes the voice from another controller: a reply, an update, a prompt line, a
  ping, a step, the heartbeat line. What the listener does takes it: Play on a paused reading, Previous,
  Next and the other keys that start speech, a `read` of the reader bridge, `vc say --now`, the switch. The
  controller that acts for the listener tells the one that has the voice `interrupt`, and starts.
- A pause frees the voice, and what waited in another controller is said. Play on the paused reading takes
  the voice back.
- What waited starts a beat after the voice is free, a quarter of a second, and not the instant it is: a
  pause between two voices, in which a reader app that ends its reading to read the next selection, or a
  pause that is taken back at once, lets nothing in between. A reading that comes while the voice is free
  starts at once, and one that comes within the beat gives no `arrived` sound.
- What only waited for the voice is not lost to a stop. `say.stop` sends `interrupt` with `unless_waiting`,
  which leaves a controller alone in which nothing plays or is paused and whose readings only wait for the
  controller that has the voice. The reading the listener asked for (`take`) goes first in line where it is
  read, and what waited is said after it: a ping that waited while the app read is still said after the next
  selection, or after `vc say --now`.
- A batch of the reader bridge says that its reading reads on (`reads_on`). The next batch is in line
  before the last one ends, and the controller keeps the voice for 0.8 seconds after a last sentence, so a
  batch that comes a moment late still goes before what waits elsewhere.
- `vc pause`, `vc stop`, `vc previous` and `vc next` act on the reading that sounds, whichever session it is
  in, and `say.stop` (the bridge's `read`, `vc say --now`, the speak tool's stop) ends it too. `vc say`
  without `--now`, and `vc test`, say so when their text waits for the voice.
- `vc off` is said by one controller, the one that is sounding first; the others are only told to stop. What
  still waits in a controller when the voice goes off is dropped.
- A bridge whose reading was ended because a reading in another controller took the voice says `stopped`
  with `replaced`.
- The protocol number is 7. A controller of number 6 does not know the rule and would speak over the one
  that has the voice, so it is asked to retire at the next reading. New in `enqueue`: `take` (the listener
  asked for the reading now) and `reads_on`; new in `interrupt`: `unless_waiting`.

### Two quick presses of Next go to the paragraph after the one the listener was in

- The second press counted from where the first had moved to. From the last sentence of a paragraph the
  first press already began the next paragraph, so two presses skipped it and began the one after. Both keys
  now count from where the listener was before the first press: Next twice goes to the start of the
  paragraph after the one it was in, as Previous twice goes to the start of the one before, and from the last
  paragraph to the next reading. A third quick press of Next goes a paragraph further.

### `vc keys` is in `vc help`

- The command that pins the media keys to a session had no line in the help or the README. `vc keys --session
  NAME` pins them until that session is gone, `vc keys --last` lets them follow the last reading again, and
  `vc keys` alone says which. No behaviour changed.

### `vc off` writes the switch when the controller that answered is of another version

- A controller of another version is ended, not asked to say "VC off.". `vc off` took its answer for an
  announcement, left the switch on, and still printed "Voice Companion is off." The switch is written now
  whenever no controller of this version has taken the announcement.

### The speed is a multiple of the normal speed too: `vc speed 1.5x`, `vc faster`, `vc slower`

- A new setting, `speed`, is a multiple of the normal speed (default 1). `vc speed 1.5x` (also `1.5×` and
  `x1.5`) sets it, from 0.5 to 4 times. `vc faster` and `vc slower` step through 0.75, 1, 1.25, 1.5, 1.75 and
  2, and stop at the ends; from a multiple that is no step they go to the step beside it.
- `vc speed 204` still sets the normal speed in words a minute (the setting `rate`, 90 to 400) and leaves the
  multiple alone. `vc speed` alone says both: "1.25× (255 words a minute; normal speed 204)", and so does
  `vc config` (`speed=1.25`, which also takes `1.25x`).
- The speed a voice is given is the normal speed times the multiple, held to 90 to 400, wherever the setting's
  speed was used: the reading `vc say` and `vc test` make, the standing line and the switch's announcement of the
  controller, a controller started by Next, the reader bridge (a `read` or a `rate` with no speed), the
  speed of a language (`rate.es` times the multiple) and the preview script. A front end that gives
  `client.enqueue` the speed of the setting takes it from `state.speech_rate(config)`.
- A reading that is going on is not touched, as it never was by `vc speed NUMBER`: what is read next takes the
  new speed.
- The bridge's `hello` keeps `rate`, the normal speed, and gains `speed`, the multiple.

### `vc help` says what two quick presses of Previous and Next do

- The help said a reading; the keys move by a paragraph. Previous twice goes to the start of the paragraph
  before this one; from the first paragraph, to the last paragraph of the reading before it, and in the
  first reading to its start. Next twice goes to the start of the next paragraph; from the last paragraph,
  to the next reading. The line for Previous once no longer promises "the sentence again": it is the
  sentence before, as it has been since 2026-12-12. No behaviour changed. The README and the docs say the
  same, in the same words for both keys.

### Characters no voice should be given are dropped first, in every language

- The guard on incoming text drops private-use characters (U+E000 to U+F8FF and the two planes above:
  an app draws an icon with one, as Slack does its bullet, U+E506) and the invisible marks U+FEFF, U+200B,
  U+200C, U+2060 and U+00AD, before the renderer puts in its own marks, which live in the same range. An
  icon before a word leaves no pause and no "this". The object placeholder U+FFFC and the no-break space
  U+00A0 are plain spaces. The zero-width joiner U+200D stays: an emoji sequence is made with it.
- The marks go before a pair of square brackets is opened up, so a zero-width mark between two brackets
  no longer hides the pair from the guard. A forged item or heading mark of the renderer is dropped too.

### Japanese says こちら where text is left out

- The word for a literal, a path or an address that a voice cannot read is こちら in Japanese,
  for one and for several (it was これ and これら): 詳しくは こちら を見てください。 The rules that
  turn the word with a place after it into ここ and この中 take all three, so a theme that still
  says これ keeps working.

### A selection + Play is a user action; the pin is only the default focus

- Every Play/⌃⌥R press asks a listening reader front end first: a selection starts reading at
  once (`pass` with `taken`), wherever the voice was, and the engine does nothing more. With no
  selection the front end passes, and Play pauses, continues, or reads the pinged reply.
- The keys follow whatever sounds: with `vc keys --session` pinned, a different session that is
  playing (a ping, a reply, the app's selection read) is steered while it sounds, and the keys
  fall back to the pin once it is over.
- A front end may name its own session in a `read` (`session`), so its readings never land in an
  agent's session. A takeover is not announced.

### Control-Option-R and Control-Option-V, for when another app owns the media keys

The owner's report: after music or a video played, the media Play key goes to that app, not
to Voice Companion, so a reading could not be started or paused from the keyboard.

- The Now Playing helper also registers two Carbon hot keys on its own application: Control-
  Option-R runs exactly what Play/pause runs through the helper (one press pauses, continues
  or starts a reading, two quick presses stop), and Control-Option-V turns the whole engine
  off and on again. They reach Voice Companion whatever macOS made Now Playing.
- A shortcut another program already holds is left with that program and the other is still
  registered; the helper's log names which took.
- The double press window is the media helper's (0.45 s), shared with the media key.
- The switch announces itself: Control-Option-V, and `vc off`, say "Voice off." before the master
  switch goes off (a switch that silenced itself could not announce anything) and "Voice on."
  after it goes on. With no controller to say it, the helper writes the switch silently.

### The demonstrative takes the noun, in every language

Where a noun stands beside a left-out literal, the language's demonstrative
takes its place: "the file `x`" is "this file" (was "the file this"), ファイル
`x` is このファイル (was ファイル これ), and Spanish and Chinese keep their
este archivo and 这个文件. A copula or a preposition between keeps the words
alone ("the file is this"), and a hiragana particle or inflection keeps the
bare これ in Japanese.

### A reply too short to tell keeps the language it was spoken in

"Listo." and "3.5" hold no evidence of a language, so detection took them for
English: the Spanish one was heard in an English accent, and a bare 了解。 had
no voice at all, because an English voice stays silent on kana. `detect` and
`prepare.languages_of` now take a fallback, and the reply hook passes the
language the session was last in.

### A single change is enough for a hash

A token of seven or more hex characters with both a letter and a figure is now
left out in every language, as an address is: "Commit 820878f fixes it" says
"this". There is no finer line to draw, because a short hash and a word joined
to a number (ed25519, abc1234) have the same shape, and prose carries far more
hashes.

### Japanese keeps the voice the ear chose

The basic Kyoko is the voice Japanese gets, ahead of the Siri and Enhanced
voices the ladder rates higher: by the owner's ear (2026-12-12) both say
English words — install, issue, cache — far less clearly, and agent replies
are full of them. Nothing suggests a 'better' Japanese voice any more, and the
fallback after a failure is a different voice again.

### The Spanish of a test sentence is recognised as Spanish

- "Ejecuta `make test` y abre `config.json` antes de subir." was read by an
  English voice: the Spanish function-word list had no "de" and no "la", so
  short sentences rarely reached their two words. de, la, a, un, no and o are in
  it now, and such a sentence is Spanish.

### Every language reads a plain literal as it stands

- The owner's rule of 2026-12-12: what a voice can read as words it reads as it
  stands — the Spanish, Japanese or Chinese voice lends its own accent to "make
  test", "deploy" or "npm install", which beats every table. Only what a voice
  cannot say (a path, an address, a hash) is "this". The Japanese katakana word
  table (121 entries) and the pass that rewrote Latin words in Japanese prose
  leave; the packs' word tables stay as an empty mechanism.
- Kept, because they are about the word "this" and not about English: the
  languages' own "this"/"these", the Spanish article rule (este archivo), the
  Chinese 这/这里 family, and the joining words for runs of skipped pieces.

### A place or a number after a Chinese placeholder, and ここの in Japanese

- A battery of a dozen Chinese and eight Japanese sentences with paths and
  flags in every position found these: a place right after a placeholder is
  "here" (这个里 is 这里, 里面 is 这里面, 中 is 这里); a number of them is 这 plus
  the number (这些两 个目录 is 这两个目录); the spaces a Latin literal leaves
  between Chinese characters go; and in Japanese これ内の / これの中の are ここの /
  この中の.
- The 这 rule of the morning stays: a "这" phrase after a placeholder takes its
  place (these two are one rule family: a placeholder gives way to the phrase
  that already points).

### Chinese says "这两个地方", not "这些，这两个地方"

- A run of left-out pieces is said 这些, and an agent often follows it with a
  "这" phrase of its own ("…和 `tests/` 这两个地方"), so a listener heard "这些,
  这两个地方". A "这" phrase right after a placeholder takes its place now:
  "改动在这两个地方", "文件在这个目录里", "放在这里". Simplified and Traditional.

### Each engine decides how long a part may be

- Every engine cut a sentence past 220 characters at its clauses. Piper and
  eSpeak NG make speech faster than they play, so their parts run to 400 now:
  fewer cuts, fewer audible joins; Kokoro, the heaviest, keeps 220 so the first
  words are heard sooner. A part under 40 characters rides with its neighbour
  instead of costing a synthesis of its own.

### A short pause is a comma for a neural voice

- The engine server dropped every pause under 400 ms for Piper and Kokoro, and
  with it the pause after a left-out piece — the only audible mark of what was
  left out — and the beat after a colon. A short pause never cuts the phrase
  (that sounded chopped); where no comma, stop or colon stands next to it, a
  comma takes its place and the voice breaks there of its own accord. Breaks of
  400 ms and up stay inserted silence.
- Not built yet: measuring each voice's own break at a comma and inserting only
  the difference (the calibration the research notes propose).

### Checks without a listener, and English says "minus"

- tests/test_invariants.py checks the promises that no rule may break, over
  hand-made cases and the whole corpus: a warning is said, a minus is said, no
  forbidden mark reaches a voice, no determiner stands beside a placeholder.
  It runs on every push and needs no voice.
- The first run found that English prose let the voice decide a minus sign:
  "-6.4 percent" is "minus 6.4 percent" now, as the other languages already said
  it. A hyphen after a letter or a figure (GPT-4, 10-12) is still no sign.
- scripts/dev/voice_checks.py is the second layer: a voice is asked for its
  speech as data (no sound), each corpus text's length is compared with the
  engine's estimate, and pieces the voice marks as words without a letter or
  digit are listed as marks it may name. docs/checks.md describes both layers
  and the speech-recognition round trip not built yet, with its blind spot.

### A bracket that holds a figure and a word is said

- "(48 of 50)" was left out, and "tests pass (48 of 50)" lost the figure it turns
  on. A bracket holding a figure together with a word is content now, said as a
  comma clause: "Tests pass, 48 of 50."; «Las pruebas pasan (48 de 50).» is "Las
  pruebas pasan, 48 de 50."; （約5秒） likewise. A bare figure (a citation, a step
  number) and words alone are still left out, and the renderer's own pause
  markers never count as the figures.

### Spanish says "este archivo" for a literal after its noun

- "Edita el archivo `config.json`" was heard as "Edita el archivo esto". Spanish puts
  the noun first, so the article before the noun becomes the matching demonstrative
  and "esto" goes: "Edita este archivo", "Abre esta carpeta", "Revisa estos
  archivos", "este archivo de configuración" (the noun phrase may be up to three
  words). El, la, los and las give este, esta, estos and estas; the capital follows
  the article's.
- Through the contractions: "del `README.md`" is "de esto", "al `server.py`" is "a
  esto"; an article with no noun before the literal gives way, as English's "the"
  does. Without an article nothing changes ("Abre `config.json`" is still "Abre
  esto"), since a bare noun's gender is not known.
- One known cost: a feminine noun that takes "el" (el águila) would be shown as
  "este águila"; rare in agent replies, and better than "el águila esto".

### A heading or quoted lead line is a sentence of its own

- The keys step by sentences cut at stops; a line the renderer sets off with a long
  silence but writes without a stop, such as a heading or a quoted lead line, was
  glued to the sentence after it and stepped over in one. A pause of 450 ms or more
  (between list items, quoted lines, paragraphs, before headings) now begins a
  sentence too, so every bullet and every heading is its own step.

### Previous and Next lose every timing rule but one

- Previous is always the sentence before this one, wherever in the sentence the
  listener is: no more "this sentence again" after two seconds, which made a
  walk back change meaning under the finger. A sentence from its start is
  Previous once and Next once.
- Two quick presses of Previous move by a paragraph, not by a reply, and two of
  Next likewise: the paragraph before or after, from its start, across replies.
  A paragraph begins after the renderer's 700 ms pause (900 before a heading);
  a text with none is one paragraph. Only the 0.25 s double press is timing.
- The explicit `reply_back` and `reply_forward` commands are as they were, for
  front ends that step by a reading.

### Two taps within a quarter second are one gesture

- Pressing Previous or Next twice moves by a reply, and any two presses closer
  than 0.45 s were taken as one gesture. A normal walking rhythm of taps is
  often that close, so walking back a sentence at a time turned every second tap
  into a reply jump, which felt like never reaching the paragraph before. The
  window is 0.25 s now: a deliberate double tap still moves by a reply, and
  walking-tempo taps each move a sentence (VC_DOUBLE_PRESS still overrides it).

### Spanish says a range of figures with "a"

- "Tarda 3-5 minutos" was heard as "tres cinco minutos": the Spanish voice skips
  the hyphen. A hyphen, wave or dash between two rising figures is a range now:
  3 a 5, 2020 a 2024, 10:00 a 11:00 — and 3~5, with or without spaces. After
  "entre" the word is "y": entre 2020 y 2024 subió.
- A falling pair (96-91, a score) and a chain (a phone number, an address) keep
  their hyphens, as before.

### Words of other languages join a run of literals

- Several literals left out in a row ("`src/`, `tests/` y `docs/`") are said once as
  "these", as in English; joining words of other languages now count too: y, e, o, u
  (Spanish), et, ou (French), und, oder (German), e, ou (Portuguese), e, o (Italian),
  と, や, か (Japanese), 和, 与, 或 (Chinese, 與 in Traditional), 와, 과, 또는 (Korean).
  Before, "Revisa `src/`, `tests/` y `docs/`" was heard as "estos y esto".
- A joining word inside a word joins nothing ("playa y `x/`" is "playa y esto").

### A speed for one language

- `vc config rate.es 140` says Spanish readings at 140 words a minute while
  every other language keeps `rate`. `vc config` lists the speeds set, and
  setting one back to `rate`'s own speed removes its line. For a listener who is
  learning a language and cannot yet follow it at the setting's speed.
- A reading is said at its language's speed when its front end asks for the
  setting's speed; a speed a front end gives of its own (the reader app's, a
  command's) is kept. The language of the reading decides, so Spanish texts
  and their labels all slow down together.
- The speeds are checked like `rate`: a whole number from 90 to 400; anything
  else is left out when the settings are read.

### A high quality Spanish voice: Claude

- Piper offers Claude (es_MX-claude-high, one speaker, high quality, Apache-2.0,
  from HirCoir's Piper-TTS-Spanish space), pinned at the revision of the other
  voices with its files' size and SHA-256. A Spanish text gets it by default;
  Davefx (es-ES, CC0) stays as the second Spanish voice.
- Its loudness, measured with scripts/dev/piper_level.py without sound, is
  already at Lessac's level (-19.9 dBFS, peak -3.6), so it plays at 0 dB.
- `vc setup piper` on an installed engine adds Claude alone, about 63 MB.
- Sharvard, added earlier today, is taken out: its dataset has two talkers, one
  male and one female, in one model, which a listener hears as a male voice.

### Japanese, Chinese and Spanish word lists

- Everything Voice Companion says of its own comes from one word list per
  language, of which only the English one existed. The default theme now
  carries `ja.json`, `zh.json` and `es.json` with the same keys as the English
  list, translated: the prompt and step lines, the pings, where things stand,
  the first-run line, the durations and the rest. A front end does not pass a
  language to the list yet, so the files are data for it and nothing said
  changes.
- Japanese is written in です・ます form, Chinese in standard Simplified
  Chinese, and Spanish without addressing the listener. Counts use each
  language's forms (3個, 3个, tres), and every field of the English lines
  stands in the same order.
- The wording is new and has no native speaker behind it yet: it should be
  checked by one before it is trusted.

### Piper learns a Spanish voice, Davefx

- Piper spoke English only. The table now holds es_ES-davefx-medium, a Spanish
  voice pinned by revision, size and SHA-256 like the others, and a Spanish
  text gets it by default once Piper is installed. An installed engine adds
  it alone with `vc setup piper`.
- Its gain is measured with the same script as the English voices: its speech
  reads 3.0 dB louder than Lessac, so the gain is -3.0 dB, which keeps its
  peak, at -0.2 dBFS without the gain, safely below full scale.

### Spanish readings get their cues

- A Spanish reading said nothing of its own after a block: the labels, the two
  hints and the duration had no Spanish words. A Spanish reply now says "Tabla
  en pantalla.", "Código en pantalla.", "Diagrama en pantalla." and "Fórmula en
  pantalla." after a block, "Pausa si quieres mirar." with the first label,
  "Pulsa Siguiente dos veces para saltar." with a part that can be skipped, and
  a duration as "un minuto" or "unos 2 minutos", as the Japanese and Chinese
  words say it.
- The wording is new and has no native speaker behind it yet: it should be
  checked by one before it is trusted.

### The IT words of the Japanese pack are said in katakana in the prose too

- "エヌピーエム test を実行" reached the voice with "test" in Latin, which Kyoko
  reads as English. The pack's list of IT words, until now said in katakana only
  in a plain literal in code marks, is said in katakana in the prose as well:
  about a hundred words common in agent replies, from branch and deploy to
  database and kubernetes, plus the acronyms a reply writes most (API, HTTP,
  URL, JSON, SQL and the like). A lowercase entry matches its word in any case,
  an acronym as written.
- A word that touches a letter, a figure, a point or a hyphen (test.py,
  test-run, sha256) is no word of the list, and a path or an address is left
  out before the words run, as it was. Code marks say the words as before.
- The list is a judgment call: a wrong loanword is worse than Latin text, so it
  keeps to words a Japanese listener would clearly hear wrong and is easy to
  trim.

### Chinese figures: ranges say 到, thousands join, units are said in words

- Between two figures that rise, a range mark now says 到: 3-5, 3~5 and 3〜5
  are 3到5, in the same shapes as the Japanese range rule (spaces around the
  mark allowed, figures of one or two digits). A falling pair (96-91) is a
  score and stays, so does a chain (1-2-3), and a hyphen between a Han
  character and a figure (苏-27) is no range.
- A hyphen right before a figure is said 负 as before, except after a Han
  character, where it joins a name to its number: 苏-27 and 行为-3820 were
  heard as 苏负27 and 行为负3820 and now stay as written. There it is a minus
  only where a unit, a percent sign, 万 or 亿, or a decimal follows the
  figure: 净利润为-3820万美元 is still 净利润为负3820万美元.
- A comma that groups three figures is never said, so the voice does not
  pause at it: 12,500 is 12500, 1,234,567 is 1234567. A comma with one or two
  figures after it (3,5) stays.
- After a figure, ms, °C, kg and km are said in words: 350ms is 350毫秒, 30°C
  is 30摄氏度. MB, GB and KB stay as letters, and a unit without a figure, or
  with a Latin letter before the figure (x5ms), stays.

### Spanish numbers and units are said in words

- Spanish writes the decimal with a comma, and a voice reads 3,5 its own way.
  A figure, a comma, one or two figures, with no space around the comma, now
  says coma: 3,5 is 3 coma 5, 12,50 is 12 coma 50. A comma with a space after
  it is a list separator and stays, and so does a figure grouped with exactly
  three digits after the comma (12,500); one written with points before the
  comma (1.234,56) is left as it is.
- A figure followed by % or ％ says por ciento: 12 % is 12 por ciento.
- After a figure, ms, s, min, h, hs, km/h, MB, GB, KB, kg, km, m and °C are
  said in Spanish words, with the singular for 1: 1 segundo, 2 segundos,
  1 grado Celsius, 90 kilómetros por hora. The figure must stand right before
  the unit and no letter before it, so 5ms works, x5s and ssh do not, and a
  unit without a figure stays. Versions and the points of thousands
  (1.234.567) are left to the voice, and abbreviations and thousands written
  with a comma are out of scope.

### A tilde right before a figure says the language's word for "about"

- ~3s, ~5秒 and ~3 s reached the voice with the tilde, which each voice reads
  its own way or skips. A tilde directly followed by a figure and with no
  figure right before it now says the word for about: "about" in English (a
  word-list line), 約 in Japanese, 约 in Chinese (約 in Traditional) and
  aproximadamente in Spanish. A language without the word leaves the mark to
  the voice.
- A tilde between two figures is a range and stays: in Japanese the range rule
  runs first, so 3~5 is still 3から5 and a tilde between a word and a figure
  (令和~5年) still a range, and the wave dash 〜 Japanese writes is never
  touched. A tilde with no figure right after it stays too, and where the word
  for about already stands before the tilde (约~5) it is not said twice.

### The voice follows you to headphones turned on in the middle of a reading

The owner's report: a reading kept playing on the speakers after Bluetooth
headphones were turned on, because it had started before they became the
Mac's output, and the quiet spell at its end was its first chance to move.

- Between two pieces of a reading, the sound output is closed and opened again
  on the Mac's current default when the default has moved since it opened, so
  the rest of the reading is heard on the new device, at most one sentence
  later. The device list is read again at once, so a headset that has just
  appeared is known to PortAudio.
- Nothing moves while the default stays: two audio-system reads per piece,
  no threads and no listeners, and elsewhere it is never asked.
- This is the macOS path. A Linux desktop through paplay or pw-play opens its
  player for every sentence, so it takes the default as it is then anyway.

### A long Japanese or Chinese sentence is made part by part too

- The engine server cut a sentence of more than about 220 characters at a comma, a
  semicolon or a colon with a space after it. Japanese and Chinese write 、，；：
  with none, so a long sentence of theirs was made in one go, and 220 of its
  characters take several times as long to say as 220 Latin ones. The full-width
  marks end a clause now, with or without a space after them, and a Japanese,
  Chinese or Korean character counts three against the limit.
- A part is the sentence as it was written: no space is put between two parts
  that had none. English is cut as before, and 12,500 and 3,5 stay whole.

### A hash or a long id in the prose is "this"

- "Commit a1b289a adds the fix; see 123e4567-e89b-12d3-a456-426614174000." reached
  the voice character by character. A hash or a long id that stands alone in the
  prose is left out now, as an address or a path is: "Commit this adds the fix, see
  this." Several in a row are "these", and the word before gives way as it does
  there. In code marks such a literal was "this" already.
- Three shapes: seven or more hex characters that change between a letter and a
  figure at least twice (a1b289a, a digest), a UUID, and twenty or more letters,
  figures, `_` and `-` that change between a letter and a figure at least four
  times (the id of a call, a key).
- What a word or a word joined to a number can be stays as it was: ed25519,
  deadbeef, 20261212, sha256sum, x86_64, 1080p, utf8mb4, a phone number, a date,
  a version. Every language follows the rule, as it does for addresses.

### A number with two or more points says "point" in the prose too

- v2.4.1, 10.15.7 and 192.168.1.10 in the prose were left to the voice, and each
  engine read them its own way. They say "point" between their parts now, as a
  literal in code marks does: "v 2 point 4 point 1", "python 3 point 12 point 1".
  A stop after one is still the stop. A decimal (3.14), a time and a ratio are as
  they were, and so is what is left out as "this".
- Chinese says 点 between the parts, as Japanese does (點 in Traditional
  Chinese), from a new word of the pack, `point`. A pack without one leaves the
  points to the voice: Spanish writes the thousands of a number with points.

### A dash with spaces is a comma beside a figure too

- A dash with spaces around it (` - `, ` -- `, an en dash, an em dash) was a comma
  only between two letters, so "Step 1 - install the tool." and "It failed — 3
  tests are red." reached the voice with the dash. It is a comma now unless a figure
  follows it and either a figure stands before it (3 - 5, $20 - $5: a range or a
  subtraction) or it is a single hyphen (n - 1 may be a minus). A figure on one
  side only is no range: "Step 1, install the tool."
- After "this" the comma comes before its pause, as it does where the comma is
  written: "See `src/x.py` — the fix is there." is "See this, the fix is there."
- A dash after a stop parts nothing and stays, also with a closing quote between
  them, as in a quote and its source: "Great value." — Dana.
- Other languages take the same rule where it reaches them, the en dash; a hyphen
  or an em dash with spaces was a pause there already.
- The engine server no longer cuts a phrase at a dash between two figures, so 3 – 5
  is said in one go.

### A short text in another language is read in it

- A text in the Latin script was English unless it held three common words of
  another language. A short one now needs two different ones, and none of
  English's: "Edita el archivo `config.json` y ejecuta `npm test`." is Spanish and
  "Le test est vert." French. One such word ("Los Angeles timezone fixed."), a word
  said twice ("Come, come.") or a letter ("Müller's fix merged.") still leaves a
  text English.
- Only whole words count: the letters of `y_i` in a formula, or of a hex digest,
  are no word of any language.
- The tests of language detection run again; the other tests of other languages
  stay skipped.

### The Play key reads the selection in the reader app

The owner asked for the media Play key to start a reading in the reader app,
in place of its shortcut.

- A front end of the bridge can take the Play key for the times the voice has
  nothing to read: it names `"keys": ["play"]` in its `hello`. Then Play,
  pressed with nothing playing, paused or waiting, is handed to it (the event
  `play`) instead of being done here. It reads what the user selected, or
  answers `pass` when nothing is selected, and Play does what it did before:
  it reads the reply the last ping announced.
- The bridge listens for the key on a datagram socket of its own and leaves an
  entry in `readers/` of the state folder, so that the controller of any
  session finds it. Only the name of the key and the session are sent. A
  bridge that ends removes both; a controller removes those of a bridge that
  was killed.
- While a microphone holds speech back, Play with a reader front end listening
  wins over the hold, as it does when there is a reply to read.
- The key reaches the engine only while its Now Playing helper is the app that
  macOS sends the media keys to. After music or a video played in another app,
  Play goes there, and the front end's own shortcut starts a reading.
- An older controller never hands the key over, and an older bridge ignores
  `keys`: Play then does what it did.

### No gap every half second on Bluetooth headphones

The owner's report: on Bluetooth headphones the Piper voice stopped for a
moment every half second, while the MacBook's speakers played it smoothly.

- On macOS PortAudio keeps the sound of a blocking stream in a ring of its
  own, and the device takes it from there one bite at a time. The player asked
  for half-second bites, but the ring's size comes from the latency and the
  device's own buffer, not from the bite. The headphones got a ring of 8192
  frames, less than one bite of 11025, so every bite ended in an eighth of a
  second of silence, and `engine-underruns.log` counted one every half second.
  The speakers' larger buffer gave a ring of 16384 frames, which is why they
  were smooth.
- The device now chooses the bite, at most a third of the ring, and a latency
  of 0.1 s sets the ring: 8192 frames at the voices' rates, a third of a
  second. It outlasts the longest wait a busy interpreter was measured to
  cause (20 ms while a sentence is made, 100 ms while Piper loads a voice),
  and on the speakers the voice starts about half a second sooner than with
  their old ring.
- The end of a sentence is timed from the latency PortAudio reports instead
  of the old half-second bite, so the next sentence follows the voice's own
  pause rather than up to half a second after it.
- Other systems keep the settings they had.
- A stand-in for PortAudio's ring, which takes one bite at a time and plays
  nothing, shows the old settings leaving a hole in every bite on such a device
  and none with the new ones.
### The reader app can pause, step and change the speed

For the reader app's small floating controller: back, pause, forward and speed.

- `vc bridge` takes `pause`, `resume`, `toggle`, `back`, `forward` and `rate`.
  They steer the reading going on as the media keys do. `back` and `forward`
  move a sentence at a time and never leave the bridge's own readings: back at
  the first sentence says it again, and forward at the last sentence handed
  over goes nowhere, so the reader app never ends up in an agent's reply.
- `rate` gives the bridge's readings a new speed at once: the sentence being
  said starts again at it. A `read` may carry a `rate` of its own; null is the
  speed of the setting, as before. The speed of agent replies is not touched.
- The bridge's `hello` lists its `commands`, the speed of the setting and the
  range of speeds, so that a front end shows only the controls it can use.
- The controller takes `within` in `sentence_back` and `sentence_forward`, and
  a new command `rate`. The control protocol is 6: a controller of 5 would step
  out of the readings it was told to keep to, so it is asked to retire at the
  next reading.

### Cori, a second British voice for Piper

The owner's request: a woman's British English voice on the same engine as
Alba, a little different from it, for the voice of other sessions.

- Piper offers Cori, `piper:en_GB-cori-medium`: the voice of Cori Samuel, a
  LibriVox reader, from NVIDIA's Hi-Fi TTS dataset (CC BY 4.0), pinned at the
  revision of the other voices. Alba is a Scottish speaker and Cori an English
  one, so the two differ a little.
- Cori plays at +3.5 dB, measured with the new `scripts/dev/piper_level.py`,
  which gives Alba's +6 back too: her speech lands between Lessac's and
  Alba's, and her peaks stay under full scale.
- `vc setup piper` on an installed engine adds the voices it lacks, here
  Cori's 63 MB, and nothing else; `--force` still installs it all again. A
  Piper voice whose files are not on the machine is not used: `vc voice` says
  to run `vc setup piper`, and the text keeps the voice it had.
- A fresh setup downloads about 305 MB with the three voices.

### Other sessions can speak in a voice of their own

The owner's request: one voice for the session you are in, another for the
pings of every other session, with every engine.

- `vc voice others NAME` sets the voice of the lines of other sessions: their
  pings, the line of what waits there, and the reply Play reads after a ping.
  `vc voice others` says which voice that is, and `vc voice others auto` gives
  them the same voice again; `auto` is the default, so nothing changes until it
  is set. The setting is `others_voice`, also in `vc config`, and `vc doctor`
  checks it.
- Any voice will do: one `say` speaks, a Siri voice, or a Piper, Kokoro or eSpeak
  voice. It reads the lines of its own language and wins over a voice chosen for
  that language; a line in another language keeps the voice it had.
- A line names the session it speaks for in `sender`, which only a ping did
  before, and the controller of another session reads it in that voice. The
  lines an `interrupt` hands over keep it. The control protocol is 5: a
  controller of 4 would read every line in the one voice, so it is asked to
  retire at the next reading.
- The next sentence is prepared ahead only when the same voice reads it, voices
  per language included.

### The click inside a word is gone

The owner's report: with the British Piper voice, a "bss" fell inside a word
now and then, not between them. Every byte handed to the device was clean and
the buffer size did not help; what listened for it was the playback itself.

- The sound device is fed in PortAudio's blocking mode: its own code copies the
  frames, so Piper synthesizing the next sentence can no longer stall the
  device (a busy interpreter paints the old Python callback late by tens of
  milliseconds, sometimes more). The device's ring holds half a second of
  sound, and a write that finds it empty while a piece is still being fed is
  counted in `engine-underruns.log` -- the callback's status flags never
  reported that hole.
- Each piece is ramped four milliseconds at both ends, so two joined pieces
  cannot tick.

### A fall back to the plainest voice is not silent

The owner's report: a broken engine fell back to the system voice without a
word, and the degradation went unnoticed for minutes.

- When a voice fails and the plainest voice of the language takes over, the
  controller leaves `last-fallback.json` with the voice, the fallback and the
  reason. The plugin's Stop hook takes the note once and tells the agent, who
  tells the user; `vc test` reports it as before.

### Linux

Voice Companion speaks on Linux now, where there is no `say` command:

- **Piper** and **eSpeak NG** join Kokoro as engines. `auto` takes the first
  installed of Piper, Kokoro, eSpeak NG. Piper offers English (US and UK)
  voices here; eSpeak NG needs only its program and speaks every language in
  its table, robotically. It is offered on Linux so far.
- Kokoro's installer runs on Linux x86_64 and arm64 (glibc 2.28 or newer). Its
  packages are locked per platform (`kokoro-requirements-linux.txt`).
- The engine server plays through PortAudio when it is there, otherwise
  through `paplay` or `pw-play`, so `libportaudio2` is optional.
- The media keys are an MPRIS player (`media_linux.py`), the microphone hold
  asks PulseAudio or PipeWire through `pactl`, and `vc say --selection --now`
  reads the primary selection (bind it to a key; `wl-clipboard` or `xclip`).
- macOS is unchanged: every change is behind a platform branch.

### Each session's list is its own replies

The owner's request of 2026-12-01: after the voice moves to another session, the
keys should go through that session's replies. They went through the replies the
voice read there, and a reply of another session that Play read after its ping
joined them.

- `list`, a new command, makes the list the replies a front end sends, oldest
  first, unheard: the keys start from the newest. A front end sends them when the
  voice moves to its session. While a reply of the list plays, is paused or waits,
  the list stays (`why` busy). An older controller answers `unknown command`.
- Play after a ping reads the reply live: it no longer joins the list of the
  session that has the voice.

### Pauses as a ladder, a colon that is heard, and numbered items that say their number

The owner's request of 2026-12-01: structure should be heard. Measured with the
British Siri voice, a comma pauses about 0.2 s and a full stop 0.8 s; the colon,
made a comma so that the voice does not say its name, had lost its 0.6 s.

- The pauses are a ladder: list items and quoted lines 450 ms, paragraphs 700
  (were 450, the same as items), 900 before a heading and 450 after it (were 650
  and 650), a skipped block 900 (was 600).
- A colon between words is a comma and 250 ms. A label in bold that opens an item
  or a paragraph ("**Push:** it works") is a comma and 400 ms. A colon before a
  block is a full stop: the sentence no longer hangs on a comma before the label.
- A line in bold and nothing else ("**What changed**") is a heading.
- The label of a block has 600 ms before it (was 300) and 1200 after it (was 700).
  A cue segment may ask for its own `before`.
- A numbered item says its number: "1. Migrate the schema." It was dropped in
  English, and "step 2" later in the reply pointed at nothing.

### The current reply before other sessions' pings, and cuts them; updates said to their end

The owner's request of 2026-12-01, as the plugin's pings grow from a sentence to
the first paragraph of a reply: three pings that waited ahead of the current
session's reply could hold it back for a minute.

- What waits is said in this order: prompt lines, then final replies, then
  pings, then updates. Pings went before final replies. They still go before
  updates, which a long turn keeps sending.
- An update no longer cuts the update that plays: that one is said to its end,
  and only the newest of those that come meanwhile waits. A final reply still
  cuts an update, and nothing cuts a final reply.
- A final reply cuts a ping that plays, after its sentence, as it cuts an update:
  a ping of a paragraph could keep the current session's reply waiting for half a
  minute. Play still reads the reply the ping announced.
- An `enqueue` of a ping may name the session it speaks for in `sender`. A newer
  ping of that session takes the place of the one that waits, and the answer
  says `replaced`; when that one was merged into the line of pings past three,
  the line counts the session once and announces the newer reply. A ping that
  names no session stands for itself, as before.

### A line for the answers offered under a question

The owner's request of 2026-11-29: a listener should hear the answers a question
offers as buttons without looking at them. A new line of the word list,
`prompt.choices` ("Choices: {choices}, or {last}."), says them after the
question: `choices` holds every answer but the last, with commas between them,
and `last` is the last, after "or". A front end hands each answer in the agent's
words without a comma of its own, since the commas tell the answers apart: "Yes,
read them" said with its comma would sound like two answers. The rulebook makes
speech of the line as of any text, and says its colon as a pause, as it does in
"Question:".

### A reading that follows another is heard with it

Found in the review of the line of choices: in Brief mode the plugin says that line
after the agent's spoken version, as a reading of its own, and a prompt line or a
ping that came while the spoken version played was said between the two, so the
choices sounded like the answers to the other session's question. Now an `enqueue`
of a final reply may name in `follows` the reading it is said right after:

- It goes first in line while that reading plays or is paused, right after it
  while it waits, and nothing that comes later goes between them: a prompt line or
  a ping that ranks higher waits for both. A replay of that reading does not give
  way to it, as it does not to the reading's own rest (`continues`).
- When that reading is over and something else was said after it, the reply is
  not said: the answer says `added` false, `why` "late" and `listed`, since it is in
  the list after the reading it follows. With nothing said since, it is said at once.
- `client.enqueue` takes `follows`. The protocol needed no number: a controller that
  does not know the field puts the reply in line as any final reply, as before.
- docs/architecture.md says so under "Kinds and priorities".

### Confirm's replies are lists, and the agent judges the rest

The owner's request of 2026-11-29: a reply such as "Yes, go ahead." was no
confirmation, because Confirm matched a few fixed replies exactly. The words of
Confirm change with it:

- Two lines of the word list replace the fixed replies: `confirm.confirm_words`
  ("yes, y, go ahead, do it, go on, correct, right, you're right, you are right,
  you're correct, you are correct") and `confirm.decline_words` ("cancel, no, never
  mind"), lists with commas between them, and `confirm.and` ("and"), the word that
  may join two replies of one list. A reply made only of the phrases of one list
  settles a restated request at once; the front end hands any other to the agent.
  `confirm.go_ahead`, `confirm.yes`, `confirm.yes_word`, `confirm.cancel` and
  `confirm.skip` ("go on without confirm") are gone: a message that needs no
  read-back says so in its own words.
- A front end's setting may be a list of phrases (the kind "phrases"): `vc config
  NAME "one, two"` sets it, and `vc config` shows it with commas. An empty list,
  or one of nothing but marks, reads as the default, which may come from a
  function, such as a line of the word list in the language in use.
  `state.default_config()` gives every setting at its default.
- The commas of Japanese, Chinese and Arabic (、，､﹐،) separate the phrases of a
  list as the comma does, so "はい、うん" is two phrases. A list typed without
  quotes, `vc config confirm-words yes, sure`, is one value: the words after a
  setting of phrases are its value. Every other setting still takes one word, and
  refuses a second one.
- `vc config` tells a front end when it saved one of the front end's settings
  (`Profile.changed`), so that the plugin drops what Confirm holds when
  `vc config confirm off` turns it off, as `vc confirm off` does.
- The speak tool's server has an unlock tool, `unlock`, with one argument,
  `answer`: `go` or `drop`. A front end that holds the agent's tools until the
  user confirms a request asks the agent to call it, sees the call before it runs,
  and lets the tools run again; the tool only answers ("Done: the request goes
  ahead." or "Done: the request is dropped."). Its description names no host and
  none of the front end's rules, and it is called only when Voice Companion asks.

### Steps and labels at the voice's own speed

At the owner's word (2026-11-29): a step, the heartbeat's line among them, and a
label such as "Code on screen." are said at the rate of the reading instead of
1.15 times as fast. They stay a little quieter where the voice can be made
quieter, so a `say` voice now says them just like the text.
A piece said quieter also tells the speech process its volume in VC_VOLUME,
which `say` ignores, so a stand-in voice can still tell a label or a step from
the text.

### Playback fixes from the review of the night build

Found by the review of the night build, each
with a test that failed before:

- Next during a reading that plays live only (an update, a step, a ping, a prompt
  line) skips it and plays what waits. When a reply had been cut off before, by a
  new message, a double press or a microphone, Next went back into that reply at
  its next sentence and read on from there, and a second press then dropped what
  waited. Previous still goes back into the list.
- Next past the newest reading during a replay ends the run as the end of the list
  does: what waited (another session's prompt line, a ping) is said. It was dropped.
- A microphone hold that the controller could not watch end, because the Mac slept
  or the controller stood still for more than three seconds, is over once the
  looks after that gap have found no microphone in use for two and a half seconds
  (the built-in dictation needs a second to be recognised again, and then counts as
  ever). The hold was forgotten without a release, and every reading was refused
  until a key or a new use of the microphone.
- Next after a hold, pressed once or twice, reads the final reply kept unheard
  meanwhile from its start. It began at the second sentence, a reply of one
  sentence was never read (Next said where things stand instead), and a double
  press skipped the reply.
- `vc say`, the Quick Action, the speak tool and the reader bridge read in the
  session that has the voice even when its controller is not running, and start
  it. They read in a controller of their own (`vc-say`) then, and the next ping
  or reply of that session started the owner's controller beside it: two voices
  at once, and the keys reached only one of them. That controller now reads only
  while nobody has the voice, or while a reading begun there then is still going
  and the owner's controller does not run, so `vc say` waits behind it; and
  `--now`, the bridge and the speak tool's `stop_speaking` stop what plays there
  as well as in the session that has the voice.

### Prompt lines and Confirm, after the review of the night build

- `interrupt` takes an optional `keep`, a list of kinds of reading that are left
  waiting and said at once. The hush of a new message passes `["prompt"]`: another
  session's prompt line that waited behind the reply it ends is still said, where
  it was dropped and that session's wait was never heard. A double press, `vc
  stop`, `off` and a microphone keep nothing. A controller that does not know the
  field ends everything, as before; no new protocol number.
- A kept prompt line that is being said when the hush comes is said to its end,
  where it was cut: a prompt line is said in full. One the listener paused still
  ends, since kept paused it would hold back the reply to the new message.
- `interrupt` with `keep` and `hand_over` gives the kept readings back instead of
  saying them: the answer lists them in `handed` (id, text, kind, language, voice,
  rate), the one being said first and whole, and nothing more is said in that
  controller. A front end whose voice moved to another session adds them to that
  session's controller, so that two controllers never talk at once and the media
  keys stay with the session the user typed in. A controller that does not know the
  field hands nothing and ends everything, as before.
- New lines in the word list: `prompt.approval_plain` ("Approval needed."), for a
  notice of the host that names no tool and announces a wait nothing else did; the
  approval actions `prompt.action_read` ("read a file"), `prompt.action_search`
  ("search the files"), `prompt.action_web_search` ("search the web"),
  `prompt.action_plan` ("start planning"), `prompt.action_skill` ("use a skill")
  and `prompt.action_server_tool` ("use {tool}", a tool server's tool by the name
  the host shows); and `confirm.yes_word` ("yes"), which confirms a restated
  request as well as "go ahead" and "y" (decision 21).

### Where things stand says only what is known (review of the night build)

- A record written before the Mac started is left out of Next's line and removed,
  as one nobody wrote for a day is: no session outlives a restart.
- No hook tells of a turn stopped with Esc. A session that works and has sent no
  event for ten minutes is now said to have sent "No news for about forty
  minutes." (a new line, `status.quiet`), with its last step, instead of
  "Working for ...", and among the other sessions it is no longer counted as
  working.
- One other session that waits says what it waits for: "Web app waits for you.
  Approval needed: run the migrations." Several are named as before, and several
  sessions of one name are counted, where they used to be named once as if they
  were one: "Docs and two web app sessions wait for you." (a new line,
  `status.same_name`, "{count} {name} sessions").
- Two new lines for the front ends: `ping.failed` ("{session} stopped on an
  error.") for a turn that ended on an error, and `ping.home_folder` ("home
  folder"), the name of a session in the home folder, whose folder name is the
  login name and sounded like a person replying.
- The pointer to the current session is written through a temporary file of each
  writer's own. Two writers at once (a hook moving the voice, a controller
  starting a reading) shared one name, and one of the renames failed. A
  controller whose pointer cannot be written still reads: the reading it had
  just taken from the queue, or a replay, was lost.

### The heartbeat after Esc, the sound of a message, and the speak tool's answer

From the review of the night build:

- A turn stopped with Esc fires no event, so its heartbeat said "Still working."
  twenty seconds later while the agent sat idle. A front end can now arm the
  heartbeat with `watch`, a file the agent writes to, and `ends_on`, the texts it
  writes there when a turn is stopped. Before the line is said, the controller
  looks at what the file gained since the turn was first armed, and a turn that
  shows one of those texts is over: nothing is said, and a late renewal of it
  arms nothing. New optional fields; the protocol is unchanged. The texts are
  matched as given, so a front end names each one whole: an agent may copy a
  stopped turn's line, with a newline at its end, into what it writes for the
  next turn, and a text that matched that copy would end the next turn's
  heartbeat unheard.
- `chime` on an arming plays the plan's short sound when the user's message is
  received: Tink, at 0.3 of full volume, through `afplay` or the program in
  `VC_SOUND`. Never with the voice off, in a session without the voice or while a
  microphone is in use. With `VC_SAY` set and no `VC_SOUND`, nothing plays: a
  test that stands in for the voice is silent here too.
- The speak tool answers a reading it took with "Done: Voice Companion has the
  text. Nothing more is needed for it." instead of how many characters were read
  with which voice, which drew a comment on screen after every Brief call in the
  trial runs. It is a statement, not an order: an order in a tool's result can
  read as an injection, and a reading the user asked for in the middle of other
  work must not end the turn. `vc say` still says what it reads.

### `vc` after the review of the night build

- A command line that cannot be run as typed gets one line that points to
  `vc help`: "`on` takes nothing after it.", "`speed` does not take `now`.",
  which names only the words the command does not take. It used to get
  argparse's usage, which listed the hidden commands too. `-h` and `--help` show
  the help wherever they are, also after the `--session` that a front end puts
  first, and a shortened `--he` is refused like any other word: no command has
  a help option of its own.
- `vc play`, `pause`, `stop`, `previous` and `next` say "Voice Companion is off.
  Type `vc on` to turn it on." while the voice is off. `previous` and `next`
  printed the bare word "disabled", and `stop` said that what comes next would
  play.
- `vc help` says that Next, with nothing newer, says where things stand, and
  that `vc voice` without a name shows the voice each language gets.
- `cli.TYPED` is how a command is typed where it runs, `vc` unless a front end
  sets it: the help and every line that names a command use it, so a front end
  inside an agent's session can have them say `/vc`. `cli.turn_on` is the
  master switch's `on`, for a front end that turns the voice on from another
  command too.
- `bin/vc-python` never runs `/usr/bin/python3` on a Mac without the Command
  Line Tools, where it is only a stub that asks to install them and fails, and
  did so for every hook. It looks for another `python3` on the `PATH`, and with
  none it says how to install the tools and exits 127, as a shell does for a
  command it cannot find. A front end whose output nobody sees, such as an
  agent's hook, names a shell script of its own in `VC_NO_PYTHON`, which then
  runs in Python's place, in the same process and with the same input, to tell
  the user in its own way.
- docs/architecture.md no longer describes a `cues` switch: the labels have
  none.

### Replay is a plain playlist

At the owner's word: "if it goes to A, then it play
from A to the end, no B remembered, keep things simple"):

- Previous or Next moves to a reading in the list, or to a sentence in it, and
  playback goes on from there through the list in order to its end. Then the
  voice stops.
- Nothing remembers where the voice was before. Whatever plays or is paused when
  a replay starts ends there (`interrupted`), whatever its kind: a final reply is
  read from its start when the list comes to it, and an update, a prompt line, a
  step or a ping is gone. A replay used to set the live reading aside and hand
  back to it when the replay ended with nothing new, and a paused reading stayed
  paused beside a replay; both are gone, with the state the controller kept for
  them. A replay whose voice cannot start leaves the voice free, and what waits
  goes on.
- What already waited when the run began is not new, so it does not end the run:
  a prompt line, a ping or an update that waited is said when the list has played
  to its end. Before, a prompt line or a ping that waited ended the run at the
  first pause, and the reply the key had cut off was not read again.
- A reading of the list that still waits to be read is not replayed when the list
  comes to it: it has never been heard. The run ends there, and the reading is read
  live in its turn, after a prompt line or a ping that waits; a new reply then waits
  for its end, as it would have anyway, where it used to cut it off.
- Unchanged: anything new plays at once by priority and ends the run for good, in
  the reading that was playing when the key was pressed as anywhere in the list;
  `end` of a reading that is being replayed ends the run, and what waits goes on.
  The list holds final replies and what the user asked to have read (`vc say`,
  the Quick Action), not updates, steps or prompt lines.
- A reader bridge whose reading a key ends for another front end's reading says
  `stopped` with `replaced`, and follows its reading again when the list comes
  back to it. Before, it waited while its reading was set aside.
- The reader bridge's next batch names the batch it goes on from (`continues`, a
  new field of `enqueue`, see protocol.py), and a replay of that batch does not
  give way to it. While the list read a batch again after a key, the next batch
  cut it as anything new does, and the sentences left of it were never read.
- A replay of a Siri voice is spoken through one stream, as a live reading is, so
  its sentences no longer tick. With the playlist this matters more: the reading
  that was playing when a key was pressed is now read again as a replay.
- A key that reads the live reading again from a sentence, and whose voice cannot
  start, leaves the voice free: what waits goes on. It waited for the next command.

### The README follows the work of the last days

The README says what the engine does now, where it still said what it did before:

- `vc next` with nothing newer says where things stand, and so does the key; with
  nobody's record to read it says "Nothing is running.".
- What `vc say` and the Quick Action read is a final reply, so it is in the list.
  While a microphone is in use `vc say` keeps the text in the list, says so, and
  succeeds. The microphone ends a paused reading too, and `vc` names the program
  that holds speech.
- A replay gives way to anything new; the keys walk the list of final replies.
- There is no chat-app setup for the speak tool any more: the lines about a chat
  tool are gone from the README, the uninstall text and the architecture page.
  An agent calls the tool only when asked.
- The privacy list names the per-session records that front ends write, and the
  development tree names the controller, the standing line and the microphone.
- The engine is free, with no time limit.

### Fewer commands

`vc` is simpler, at the owner's word. The commands are `on`, `off`, `play`,
`pause`, `stop`, `previous`, `next`, `voice [NAME]`, `speed [NUMBER]`, `say`,
`test`, `setup [kokoro | quick-action]`, `doctor` and `help`. `vc` alone shows the
state and says nothing aloud; `vc help` lists the commands and the media keys.

- `play` and `stop` are the media keys as commands: `play` is what `resume` was,
  and `stop` is what a double press of play/pause does. It ends whatever plays and
  drops what waits (it was `interrupt`).
- `voice NAME` uses a voice, where it was `config voice NAME`. A word that names no
  voice lists the voices it matches (a language such as `en`, a part of a name, an
  engine such as `kokoro`), so that the list is one command from the choice. `voice`
  alone lists the voice each language gets (it was `voices`). `speed NUMBER` sets the
  words a minute (it was `config rate`); `speed` alone says it.
- Gone: `status` (it is `vc` alone), `history`, `replay N`, `back`, `forward`
  (Previous and Next always work), `resume`, `interrupt`, `toggle` and `voices`. A
  word that is no command says so and points to `vc help`. The controller still
  understands the same words on its socket, as the protocol says: the media keys and
  other front ends use them. Only the commands are gone.
- `config` stays out of `vc help`, for the few switches that need an escape hatch
  (the media keys, the title in Now Playing, a voice for one language).
- `cues` and `mic_pause` are not settings any more. The labels of blocks are always
  said, and a microphone in use always stops speech. A config file of an earlier
  version may still hold them; they are not read.
- A front end lists its own commands in `vc help` with `cli.command_line`; they come
  right after the lines for `vc` and `vc help`. `cli.command_names()` lists the
  commands, so that a test can tell help from what exists. `cli.turn_off()` is the
  master switch, for a front end that says something more when it is turned off.
- The first-run line says "twice quickly": one press of play/pause only pauses. On a
  Mac without the media keys it says to type `slash V C stop` instead
  (`first_run.no_keys`). `moved`, "Voice Companion is here.", left the word list with
  `here` and `move`.

### Pings, Play after a ping, and where things stand

The voice follows the session the user last sent a message in; every other session pings through it.
What the engine adds for that:

- A ping may carry the reply it announces (`client.enqueue(..., kind="ping",
  reply=...)`). Play, with nothing playing, paused or waiting, reads the reply the
  last ping said announced, whichever session it came from, and puts it in the
  list as a final reply. The merged line of pings past three announces the reply
  of the newest one it took in. A ping dropped before it was said announced
  nothing.
- Next, with nothing playing, nothing waiting and nothing newer in the list, says
  where things stand: one line made by rules from the word list (`status.` lines)
  and from the records a front end keeps in `VC_HOME/status` (`standing.py`): how
  the current session stands (working for how long and its last step, what waits
  for the user, or done), then how many other sessions work and which wait for
  the user. It is said as a prompt line and kept out of the list; the answer to
  the key holds it as `standing`, and `vc next` prints it. `vc next` starts a
  controller for the session with the voice when none runs. Next with nothing in
  the list skips a ping or an update that plays, as it did with a list.
- `client.start` starts a controller without waiting for it, for a front end that
  wants the keys to reach a session before its first reading.
- The protocol number is 4: a controller of number 3 would take a ping's reply
  without a word, and Play would find nothing.
- Gone: `ownership.find`, which only `vc move` used, and the line `moved` ("Voice
  Companion is here."): the voice moves silently. New lines: `ping.finished`,
  `ping.waits` and the `status.` lines.
- `ownership.py` says who takes a voice nobody has: a session that starts may,
  with `is_owner`; a session that only has something to say asks with
  `claim=False` and takes nothing, so it pings.

### The heartbeat, and the words of steps

- A playback controller says "Still working." after a silence inside a turn: a
  front end arms the new `heartbeat` command when a turn starts, renews it as
  the turn goes on and ends it when the turn ends. The line comes after twenty
  seconds with nothing said, as a step (faster and quieter, said once for a long
  silence), and never while anything plays, waits or is paused, while a
  microphone is in use, after a prompt line until the front end renews it, while
  the voice is off, or in a session that does not have the voice. `interrupt`
  ends it, and so does an arming that is not renewed for ten minutes. A late
  renewal of a turn that was ended arms nothing. `status` says whether it is
  armed. A controller that does not know the command refuses it: the protocol
  number stays 3.
- The word list has the lines of a step in the agent's own words: `step.command`
  ("{action}.", a command's description in the "-ing" form) and `step.task`
  ("{task}.", a step of the task list), with the lines for words that cannot be
  said: `step.command_plain` ("Running a command."), `step.web_search_plain`
  ("Searching the web.") and `step.helper_starts_plain` ("A helper starts.").

### Brief's line, and a speak tool that adds nothing to a session

For the plugin's Brief mode, where the agent is asked once at the end of a turn
for a spoken version of its reply and hands it to the speak tool.

- `brief.unavailable` joins the word list: "Brief mode is not working in this
  session, so replies are read as written. Start a new session to use it." A
  front end says it once, before the reply, in a session where no spoken version
  came when it was asked. The request to the agent is not in the word list: it is
  not said, it names the tool the way one harness shows it, and a theme must never
  change what the agent is asked. It is the front end's own text.
- The speak tool's server gives no instructions when a client connects. What a
  server says then goes into the system prompt of every session that has it, and
  the plugin now declares this server in every session, also in Read mode, where
  the agent is told nothing. The tool's description still says to call it only
  when the user or Voice Companion asks.
- The speak tool reads as a final reply, so Previous and Next reach it. While a
  microphone is in use, a final reply goes into the list unheard; `vc say`, the
  speak tool and every other caller of `say.read_aloud` now count that as taken
  ("Kept in the list, where Previous reaches it: ..."), where they said "Not read"
  and the speak tool returned an error that an agent would retry or explain.

### Kinds and priorities, and gentle cuts

A reading is one of five kinds now, with the names of the plan of record:
`final`, `update` (was `mid`), `prompt` (was `alert`), `step` and `ping`. The
kind decides what waits first and what a reading cuts:

- A final reply drops the updates and steps that wait and cuts an update or a
  step that plays. An update does the same.
- A prompt line is said at once and in full. It cuts an update or a step, never
  a final reply, which it follows.
- A step is said the moment it comes, or never: the newest wins, a step that
  cannot be said at once is turned away with the reason, and the same words twice
  in a row are said once. It is said a little faster and quieter, as a cue. A step
  that waits for the cut of the one that plays is dropped when the listener
  pauses and when a replay starts, and a replay ends a step the listener paused:
  Play took it up again after the replay.
- A replay gives way to anything new (the owner's rule). A reading of any kind
  that comes while a replay plays (a final reply, an update, a prompt line, a step,
  a ping) cuts it gently, and neither the replay, nor the list it would have gone
  on with, nor the reading it set aside is taken up again. A step is taken while a
  replay plays, where it was turned away as `playing`; a new final reply no longer
  waits for the list to play on to the newest reading.
- A ping waits for the pause between two readings and never cuts one. Pings that
  pile up are said in turn; past three, the rest merge into one line ("Two more
  sessions finished.").
- Updates, prompt lines, steps and pings play live only: they are not in the
  history, and the keys never come back to them, as the plan has it ("updates and
  steps play live and never come back under Previous or Next"). The list holds
  final replies, which `vc say`, the Quick Action and the reader bridge are too
  (see below). Kept in the list, an update that a final reply had dropped was said
  after it when Previous went back past the final reply's first sentence.

A double press of play/pause (`interrupt`) ends whatever plays, a replay and the
reading it set aside included, and drops what waits; what comes after it plays
as usual.

Every cut is gentle: the sentence being said finishes, a pause of 300 ms, then
the reading that cut it. A Siri voice, spoken through one stream, is asked to
stop after its sentence with a signal the speech helper listens for. The helper
now says `began` when the words of a chunk begin, and the controller counts a
chunk as started (`moves`, `trail`) only then: it counted the chunk after the
cut as started, although the stream stopped before it.

`enqueue_if_idle` and `client.enqueue(..., only_if_idle=True)` are gone: a step
does what they did. Every answer of `enqueue` says `added`, and a kind the
controller does not know is refused. A step waits at most a second for a
controller of another version to leave: it waited for that one's whole reading,
up to two minutes, and was then said long after its moment; it is turned away now
with `why` "version". A controller that does not say in time who it is is sent no
step (`why` "busy"), since one of another version would read it as a final reply.
An answer that never came is `unanswered`: `vc say` and the reader bridge count a
controller that is alive but slow as having the text, and every other `ok` false
as a failure. They reported a reading the controller had refused (switched off a
moment before) as read. The protocol number is 3, so a controller
of number 2, which read any kind it did not know as a final reply, is asked to
retire.

### A microphone in use stops speech, and nothing waits for it

The owner's rule: while the user speaks, what plays would be talked over, and
what waits or comes meanwhile is stale by the time they have finished.

- When a microphone comes into use, what plays ends at once, a replay and the
  reading it set aside included, and what waits is dropped. It was paused, and
  what waited played when the microphone was free; a step that waited for a cut
  was said after the hold. A reading the listener paused ends too (see below).
- While it is in use, nothing new is taken: `enqueue` answers `added` false with
  `why` "held", for every kind and not only for a step. A final reply still goes
  into the history, unheard (`dropped`), and the keys start from it, so Previous
  says it once the user has spoken; the answer says `listed`. An update, a prompt
  line, a step or a ping is dropped. `vc say` and the reader bridge are not read
  either, as the final replies they read as (see below): what they read is listed
  unheard, as a reply is, and `vc say` says so ("Kept in the list, where Previous
  reaches it: a microphone is in use, and nothing is read while it is."), where it
  reported a reading.
- When it is free again, nothing plays: nothing was kept for that moment.
- `vc doctor`, `vc config` and `vc status` say that speech stops, not pauses.

### `vc say`, the Quick Action and the reader bridge read as final replies

What the user asks to have read is read as a final reply, where it was read as a prompt line:

- It is in the list that Previous and Next go through, and it cuts an update or a
  step that plays and drops the ones that wait, as a final reply does. The Quick
  Action runs `vc say --now`, so it reads the same way. `say.read_aloud` reads as a
  final reply by default, and the reader bridge sends `final`.
- A prompt line is no longer listed. It plays live only, as an update, a step and a
  ping do, and the keys stay with the last reply that was heard instead of coming
  back to a prompt line. Its id is remembered, so one sent again is a duplicate.
  This reverses the earlier choice to keep prompt lines in the list, which was made
  only because `vc say` and the bridge were prompt lines.
- The reader bridge's readings go in the order the readings came, as final replies
  do. A reply of another front end that waits for the batch that plays is read
  before a batch that is appended after it; as prompt lines the batches went ahead
  of it.
- These need no new protocol number: no command, field or answer changed
  (protocol.py says why).

### A microphone in use ends a paused reading too

The owner: "the microphone interrupts anything". A reading the listener had paused
stayed paused through a hold, and Play took it up while the microphone was still in
use. A pause is no shelter now: when a microphone comes into use, everything that
plays or is paused ends, a replay and the reading it set aside included, and what
waits is dropped. A reading it ended is still in the list, so the previous key brings
it back, and Previous and Next still win over the hold. Play has nothing to take up
during it. A reading paused with a signal (`VC_RESUME_MODE`, not the default) has its
process ended with it.

### A new controller waits a moment for the lock of one that leaves

A controller that leaves takes its socket away a moment before it lets go of
its lock. A copy that waited for a controller of another version to leave
starts its own as soon as the socket is gone, and that one gave up at once if
the lock was still held: the reading failed six seconds later with "controller
unavailable". A new controller now asks for the lock again for a second.

### A stream says where it is again

With a Siri voice the controller took the sentence just finished for the one
being said, one sentence late. A pause and a resume said the finished sentence
again, the previous and next keys moved from the wrong sentence, and a front end
that follows the voice marked each sentence late. The chunk being said is now
the one after the last the stream reported.

### The word list

Every fixed line Voice Companion says in words of its own is in one file,
`voice_companion/themes/default/en.json`, read by `words.say(key, **fields)`:
the rulebook's "this", "these" and its other words, the labels of blocks and
their hints, how long a reading takes, and the lines the plan needs next (the
prompt lines, the ping, the step words, the first-run line, the line when
the voice moves, the Confirm words). A theme is a file of its own that
replaces some of the lines; only the default exists. docs/words.md says what
every key is for. What the rulebook and the cues say is unchanged.

A line that begins with a field begins with a capital letter, unless the first
word of the field has a capital inside it: "iOS tools replied" keeps the name,
where it became "IOS tools replied". The sound test's sentence (`vc test`) is a
line of the list too, `test.sound`, and so is the "this" the renderer says for
a lone `<`, `>`, `<<` or `>>`, which was written into the code and ignored a
theme.

### The words of Confirm

Confirm, the dictation check that a front end for coding agents offers, matches
what the user replies against four lines of the word list: `confirm.go_ahead` ("go ahead")
and `confirm.yes` ("y") confirm a restated request, `confirm.cancel` drops it,
and `confirm.skip` ("go on without confirm"), at the very end of a message,
skips the read-back for that message. `confirm.yes` and `confirm.skip` are new;
an empty Enter cannot confirm, so the one letter takes its place. They are
matched, never said, and docs/words.md says how: capitals and the marks that
dictation adds do not count.

### The words of an approval line, and a line for an address

The prompt line for a permission is "Approval needed: {action}." and its action is what the
call does, in plain words and never a path or a command. For a shell command it is the agent's
own description of it, as the agent wrote it. Where there is none, and for any other tool, the
front end says what kind of work it is, in six new lines of the word list:
`prompt.action_command` ("run a command"), `prompt.action_edit` ("edit a file"),
`prompt.action_write` ("write a file"), `prompt.action_web` ("open a web page"),
`prompt.action_network` ("connect to the network", for the sandbox asking to let a command
reach an address) and `prompt.action_tool` ("use a tool"). A seventh line, `prompt.page` ("A
tool asks you to open a web page."), is for a tool server that asks the user to open an
address; `prompt.form` stays for a form.

### Code read as words brings no pause

A literal in code marks that the voice reads as words (`make test`, `codex`)
is read like the words around it now, with no pause before or after it. Only
what is left out brings a pause: "this", or "these", with the short pause after
it. The spaces written around a code span are layout: one stays where it keeps
two words apart, but not between two Japanese or Chinese letters, where it
would be heard as a comma, nor before a mark that closes.

### The Chat tab's speak tool setup is gone

`vc setup chat` and its entry in the Claude app's settings file are removed,
and so is the speak tool's standing order to call it after every reply: in the
sessions where a hook reads the replies too, an agent that obeyed it made every
reply heard twice. A chat is read like any other app, by selecting the text.
The speak tool (`vc mcp`) stays, and speaks only when asked.

### Tests of other languages are skipped

Languages other than English are out of scope until the plan in issue 7 of
the service repository is done, so their tests are skipped for now.

### A reading through one process is said once

With one process for a whole reading, the controller judged the process
before it took the process's reports of what it had said. A reading said
through to its end then looked cut short, and it was started again from the
next sentence: the later sentences were said twice or more, the last one most
often. The reports are now taken first, each time the controller looks.

### One process speaks a whole reading

A Siri voice opens one audio device per sentence, and each device open and
close was heard as a tick at every sentence end. The speech helper now speaks
a run of chunks through one process: one device for the reading, one tick at
most. Say voices and replays keep the per-sentence way for now, and
`VC_SPEECH_STREAM=0` brings it back for Siri voices too.

### The labels of the parts of a reply move to the plugin

The words of the parts of an agent reply (brief, answer, update, final) are
the front end's own now; this module holds the words of the labels of the
rulebook's blocks, the hints and the speaking-time estimate. A front end
composes its label with the new `cues.duration`.

### Blocks are skipped, not described

A table, a block of code, a diagram and a formula are for the eye. The sentence
before one is read and the block is skipped; nothing counts its rows or says
"Here's 14 lines of Python" any more. A block that no sentence introduced is
skipped in silence. When blocks are all a text holds, one short line says what it
is ("Here's a table."), so that the voice is never simply dead.

- A fence that holds one simple command says its head, the program and its
  subcommand and never an option: `npm install --save-dev vitest` is "N P M
  install", and it completes a lead-in such as "Run this:".
- A formula in a sentence is said as "a formula" and a formula block is skipped.
  A footnote marker is left out and the note is read without it. Struck-out text
  is left out. The boxes of a checklist are said by state: "Done: write tests.
  To do: update docs, ship."
- A list item that ends like a sentence now introduces a block, and so does a
  sentence that ends with a Japanese or Chinese stop.

### Signs of figures

- A minus sign is said. In Chinese it became a pause, so 净利润为-3820万美元 was
  heard as a profit; it is 负 now (負 in Traditional Chinese), and the pack of
  each language has its word. A language without a pack leaves the sign to the
  voice instead of making a pause of it.
- In every language, English included, a bracket that holds only a figure with a
  sign or a unit, such as (-6.4%) or (12 MB), is content and is said, with its
  sign. A bare figure in brackets is still an aside.
- `$(120) million` is said as a negative amount. It came out as "$ million".

### Text an English voice cannot read

- In an English text, a run of Japanese, Chinese, Korean or other non-Latin text is
  said as "this", with a short pause after it, and several in a row (joined by
  commas, "and" or "or") as "these". No script is named any more: "The Japanese
  labels are 要点, 詳細 and 最終回答" is heard as "The Japanese labels are these."
  The article, demonstrative or possessive right before it gives way to it, so
  "Open the 設定 menu" is heard as "Open this menu."

### A literal that is not plain words is "this"

A literal in code marks is read as words when every token of it is a word, a
number, a word with a number right after it or a number with a word right after
it (`make test`, `summary_min_chars`, `48s`, `v0.1.0`). Anything else is "this",
with a short pause, and several in a row are "these". The rulebook no longer says
what a literal is. `src/auth/session.py`, `--force`, a hash and
`npm install --save-dev vitest` are all heard as "this". "A link to", "the ...
file", "the ... flag", "version" and the longer pause for a symbol are gone.

- A web address or a path in the prose is left out the same way. Words with a
  slash (and/or, TCP/IP, km/h, 24/7, input/output) stay as they were.
- Every other language follows the same rule, with the word of its pack for "this"
  and "these".
- The pause after "this" moves after a Japanese or Chinese comma, as it already did
  after an ASCII one.
- The repair of "a" and "an" before an acronym is gone with the names that needed
  it, so "an SQL query" is read as it is written.

### Marks a voice says by name

A voice may say the name of a mark that the text means as a pause. Measured with no
sound on the British Siri voice (en-GB-C), "It only asks; it never moves it." takes
2.49 s and "He asks: why?" a second more than the same text with a comma. So no
voice is handed such a mark.

- A semicolon between two clauses is a comma, and one that ends the text is its
  full stop. A semicolon with no space after it (a;b), a full-width one and the one
  that ends a character reference (&copy;) stay.
- A colon followed by a space is a comma: "He asks: why?" is "He asks, why?", and
  the labels of a checklist read "Done, write tests. To do, update docs, ship."
  A time (12:30), a ratio (16:9), a pair (a:b), a full-width colon and a colon
  before a pause, a block or the end of the text stay, since a voice says no mark
  at the end of what it is handed.
- A dash between two words with a space on each side (` - `, an en dash, an em dash
  or ` -- `) is a comma. That voice leaves next to no pause at such a hyphen. A
  hyphen in a word, a minus before a figure and a range (`3 - 5`, 2020 to 2024
  with an en dash) are read as they were.
- Brackets, bullets and a dash with no spaces take one pause from that voice
  whatever they are, which is a pause and not a name, so they have no rule. The
  signs said on purpose (percent, and, plus, equals, the units, the money signs,
  ÷ and @) are no fault.

### Long runs of white space

- A hundred thousand spaces in a row render in a few hundredths of a second. More
  than twenty patterns began with white space, so each was tried at every place in the
  run and read on to its end: twenty thousand spaces took more than three seconds,
  and a hundred thousand took minutes. Each now starts only where a run starts, and
  reads the same text it did. The same holds for tabs, no-break spaces and blank
  lines. The path rule took seconds on twenty thousand plus signs for the same
  reason: `+` now joins the characters that a path cannot begin after, so a path
  that begins right after a plus that follows `<` or `>` is no longer taken.

### For developers

- `scripts/dev/voice_marks.py` asks an Apple voice for its speech as data and reads
  the pieces it treats as words, to find out whether it says the name of a mark.
  It plays no sound and runs no `say`, and it says so and stops where the speech
  bindings of macOS are missing (`/usr/bin/python3` has them). `--sweep` measures
  about seventy marks in six sentences, each through the rules.
- `voice_companion/defects.py` no longer looks for a vague "this code" or a wrong
  article, which the rules cannot make now; a doubled word counts only when the
  rulebook made it.
- A setting that takes a few words says them plainly when it refuses another:
  "final takes brief or full, not 'loud'." (two choices: A or B; more: A, B or C)

### Cues

- After a sentence that introduced a block, a short label: "Table on screen."
  "Code on screen." "Diagram on screen." "Formula on screen." and then 700 ms of
  silence. The labels are said a little faster and quieter than the text, so that a
  listener can tell them from it. `say` cannot be made quieter, so there a label is
  only faster; a Siri voice and a neural engine are quieter too.
- The first three times a reading has a label, "Pause if you want to look." follows
  it. The hint returns when the media keys have gone unused for fourteen days.
- `vc config cues off` turns all of it off.
- A cue is not a sentence of the reading. The previous and next keys step over it,
  it is not counted in `vc status`, and it is not in `vc history` or in the Now
  Playing title. Next, from the sentence before a cue, goes to the sentence after
  it; the 700 ms of silence is not said when a key jumps there.
- `voice_companion/cues.py` is for front ends. It holds the words in English,
  Japanese and Simplified Chinese (a language without words gets no cues), the
  labels of the parts of a reply (brief, detail with its length, update, final
  reply), the two hints, and an estimate of speaking time. `cues.label` and
  `cues.hint` give the words.
- The hint to skip says "Press next twice to skip." (次へを2回押すと、スキップできます。
  / 按两次“下一个”可以跳过。): one press of next goes to the next sentence and two
  quick presses go to the next reading, and a detail is the rest of its reading.
- A reading travels with flagged `segments` beside its text. A cue offers its hint
  as `hint` and `with_hint`; the controller says it while it is due and counts it
  when it is said, so a front end keeps no count.

### The controller's number is 2

- A controller of the old number takes the `segments` of a reading without a word,
  reads its text and says no cue, and nothing replaced it while the number was the
  same. The number is 2 now, so such a controller is asked to retire at the next
  reading, and one of this version reads the reading with its cues.
- The engine servers stay at 1. An old server drops `volume` and plays a cue at
  full level, with every word. A new number would make copies that differ by it
  retire each other's server and load the model again whenever they took turns.

### For front ends

- `client.enqueue(..., only_if_idle=True)` adds a reading only when nothing is
  playing, paused, held or waiting, and the answer says `added` and, when it is
  false, `why`. It is one command, `enqueue_if_idle`, so no other reading can come
  between the look and the adding. A microphone in use declines it too. A
  controller from before it refuses it, which reads as "not added".
- A setting can be one of a few words: `state.add_settings` takes a tuple of words
  as its kind, checks the default, reads anything else as the default and
  `vc config` refuses any other word.

### The reader bridge

- `vc bridge` is for a program that reads on its own and stays connected, such as an app
  that finds the text a user selected, hands it over from there on and marks the sentence
  being spoken. It reads and writes JSON lines on standard input and output. A `read`
  starts a reading from a batch of sentences and ends the one before it; an `append` adds
  sentences that follow without a gap; `stop` and `quit` end the bridge's own reading
  and no other. It answers with `sentence`, `paused`, `resumed`, `finished`, `stopped` (with
  the reason `stop`, `interrupted`, `replaced` or `off`) and `error`. A `read`, with the
  `append`s that follow it, ends with exactly one `finished` or `stopped`.
- A text segment may carry a `source`, any number or string. The controller keeps it for
  every chunk of the segment, and `status` says where the voice is: the reading in play
  (the id the front end gave it), the chunk, how many chunks, the source of that chunk and
  whether it is paused. With `since`, `status` also hands back the chunk starts after a
  number, so that a front end that looks a few times a second misses none.
- `{"cmd":"end","readings":[...]}` ends the readings that are named and leaves every other
  reading alone. `interrupt` still ends everything.
- None of this raised the controller's number, which is still 2: no copy with that number
  has been released or installed.

### A microphone in use pauses speech

- While a program records from the microphone, speech pauses at once and what
  arrives is held, alerts and questions too. About a second after the microphone is
  free, the paused reading is ended, not resumed (it stays in the history, and the
  previous key brings it back) and the held readings play in order. Pressing play
  while it is in use makes speech go on.
- `vc config mic-pause off` turns it off. `vc status` and `vc doctor` say when speech
  is held and by whom. Every hold and its reason are written to the log.
- It looks five times a second, only while something plays, waits or is held, and
  needs no permission: it reads the default input device and the audio system's
  list of programs, and never opens a microphone.
- The Mac's built-in dictation is recognised by its speech service having its input
  flag on and being busy, twice running. The flag alone is never taken for a
  microphone: it is on for the whole of every reading by our own voice. That rule
  rests on two dictations and a short sample of playback, and the log is there to
  collect more. A program that already uses the microphone when the controller first
  looks is ignored until it has stopped once, and no hold lasts longer than ten
  minutes.

### `vc voices`

- `vc voices en` listed German voices first. It looked for "en" anywhere in the name,
  the language and the identifier of a voice, and "Enhanced" and "eloquence" have it:
  on one Mac 100 of the 155 voices it listed were not English. A filter that is a
  language some voice speaks (`en`, `ja`, `en-GB`, `zh-Hant`) now lists the voices of
  that language and no others. Any other filter is still a part of a name.

### `vc doctor`

- With the master switch off it printed "PROBLEM  master switch is on" and then "Run `vc on`.",
  which read as if being on were the problem. It says "PROBLEM  the voice is switched off",
  with the same hint, and "ok  the voice is switched on" when it is on.

### Tests

- The one test that failed now and then was
  `test_replaying_the_reading_that_is_playing_starts_it_again_once`. It replayed as
  soon as the stand-in for `say` had written its process id, and under load the
  first process was stopped before it had written its text. It waits for the text
  now.
- A test could die in its clean-up with "Directory not empty: control". A controller
  cleaned up twice, and the second pass wrote the state for Now Playing again after its
  socket and its pid file were gone, while a test that had waited only for the socket
  was removing the folder. A controller cleans up once now, and the clean-up that the
  tests share waits for the processes of the controllers to be gone, and not only for
  their sockets. Two test modules that started controllers did not wait for them at all.
- `test_a_microphone_in_use_from_the_first_look_never_holds_speech` failed on a slower
  machine, a runner on GitHub. The stand-in voice read for four seconds, and the test needed
  nearly all of them: a controller with nothing to say looks at nobody, so when the reading
  ended before the microphone was in use again, speech was never held. Thirty milliseconds
  more for each request of the test was enough to fail it. The reading now lasts longer than
  the test can, and the test tries again until the controller has looked while the
  microphone was quiet and once more while it was in use.

## 0.1.0

The first release of the engine and the reader as a project of their own. Until
now the engine lived inside voice-companion-for-agents, the plugin that reads a
coding agent's replies aloud. That plugin now carries a pinned copy of this
engine.

### Reading text

- `install.sh` installs the reader for one user and removes it again. It asks
  before it adds the Quick Action, tells you how to give it a key in System
  Settings, and changes no setting of your Mac. It makes no sound.
- A Quick Action, "Read with Voice Companion", reads the selected text in any
  app.
- `vc say` reads text from its arguments, the clipboard or a pipe. `--now`
  stops what is being read first.
- `vc mcp` is a tool server with a `speak` tool for chat apps, which run
  nothing of yours; `vc setup chat` registers it with the Claude app.
- `vc doctor` checks the installation and says which copy of the engine
  answers `vc`.

### Voices and languages

- Each text is read by a voice of its own language, detected on the machine.
- Per language the best installed voice is chosen: Siri, then Premium,
  Enhanced and basic. `vc voices` shows the result; `vc config voice.ja NAME`
  overrides it.
- Phrase packs for Japanese, Chinese (Simplified and Traditional), Korean,
  Spanish, French, German, Portuguese and Italian.
- In those languages too, an aside in brackets is left out unless it warns.
  In Japanese and Chinese a sentence ends at `。` and never at `.`, and a
  space, which the voices run straight over, is spoken as a short break.
- Japanese has more rules of its own, each measured on the Siri voice and on
  Kyoko. A date and the weekday in brackets after it are said. A range says
  から. A minus sign, and the triangle that stands for it in accounts, say
  マイナス. Money and unit signs are said in words, a decimal keeps its point,
  and marks that only decorate are left out.
- An English voice cannot read other scripts: one engine said "Chinese
  letter" for every character, another skipped them. In an English text
  full-width forms are read as their plain twins, and key signs such as ⌘ say
  their names.
- `vc setup` adds Siri voices and the media keys in a private Python
  environment.
- `vc setup kokoro` installs Kokoro, an open neural voice, as an optional
  engine with 41 voices in six languages. Engine voices are chosen like any
  other voice, for example `kokoro:bf_emma`. Every file it downloads is
  checked against a SHA-256 kept in this repository.
- A voice is used only for a language it can read; setting one for the wrong
  language is refused with the reason.

### Speech rules

- Paths, commands, flags, settings, versions, addresses, links, requests,
  comparisons, units and counts are spoken as words.
- Code blocks and tables are replaced by the sentence that introduces them.
- Expressions that cannot be read are called "this" instead of being
  mislabelled.
- Text is read, never obeyed: speech commands written in a text are opened
  up, no pause is longer than two seconds, control characters are dropped.
- A dash between two parts of a sentence is a break for every voice.

### Control

- Media keys: pause, resume and interrupt on play/pause. Previous and next
  move by a sentence when pressed once and by a reading when pressed twice
  quickly. `vc previous` and `vc next` do the same from a key of your own.
- Readings form a list: after going back, the later ones follow by
  themselves, and the next key works after a reading has ended.
- `vc` commands: `status`, `on`, `off`, `pause`, `resume`, `interrupt`,
  `history`, `replay`, `config`, `voices`, `say`, `test`, `doctor`, `setup`.

### For programs that sit on the engine

- `prepare.py` is the one function a front-end calls to turn text into what a
  voice says. Today it runs the local rules. The rulebook is a pure function
  and nothing but `prepare` calls it.
- `cli.Profile` lets a front-end add settings, commands, notes to `vc status`
  and checks to `vc doctor`. The settings are kept in the same file, and a
  copy that does not know one never drops it.
- `vc helpers retire|stop [--root FOLDER]` asks the helpers of one copy of the
  engine to leave, for an installer that replaces or removes it.

### Two copies on one Mac

- The controller's socket has a protocol number (1). A copy sends commands
  only to a controller of its own number. One of another number, or none, is
  asked to retire; a controller of the asking copy takes its place once it has
  gone. `interrupt` and `off` always work. Engine servers do the same.
- `~/.voice-companion/bin/vc` runs the standalone reader when it is installed
  and the plugin recorded in `plugin-root` otherwise. It carries a number, and a
  copy never writes over one with a higher number.
- The Now Playing app starts its helper through that script, and is only
  replaced by a bundle with a higher version.
- `./install.sh --uninstall` removes the reader and leaves a plugin's copy
  working, with the settings, the Quick Action and the chat tool.

### Care

- Text reaches the speech process on standard input, never on a command line.
- A failed voice is retried once with a plain voice of the same language, and
  the reason is shown by `vc status`.
- An update lets the current reading finish before the new code takes over.
