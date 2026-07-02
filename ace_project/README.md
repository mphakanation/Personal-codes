# A.C.E -- Adaptive Cognitive Entity

**Pass 5 complete -- Execution Layer: Desktop Automation, Weather, System Monitoring, Morning Briefing, Background Daemon**

A.C.E is now a genuinely autonomous local AI operating system. The
execution layer is fully wired: the Automation Agent controls your
desktop (propose → confirm → execute), weather and system state are
monitored continuously, a morning briefing fires at your configured
time every day without any interaction, and `daemon.py` runs A.C.E as
a true background process that survives closing the terminal -- with
Windows Task Scheduler auto-start on login.

> **Windows setup note (Automation Agent):** `pyautogui` needs a real
> display/desktop session to move the mouse or type. It installs fine
> everywhere but only *works* with an active Windows desktop in front of it.
> Test with something low-stakes first ("open notepad and type test").

---

## 1. Install Ollama (Windows)

1. Download the Windows installer from https://ollama.com/download
2. Run it. Ollama installs as a background service and starts automatically
   (you'll see an icon in the system tray).
3. Open **PowerShell** and pull a model:

   ```powershell
   ollama pull llama3.1:8b
   ```

   This is ~4.7GB and needs roughly 8GB of RAM free to run comfortably.
   If your machine is tighter on resources, use a smaller model instead:

   ```powershell
   ollama pull qwen2.5:7b
   ```

   and set `llm.model` in `config.yaml` to match whatever you pulled.

4. Confirm Ollama is listening:

   ```powershell
   ollama list
   ```

   You should see the model you just pulled.

5. Pull the embedding model -- this powers semantic memory (notes/recall):

   ```powershell
   ollama pull nomic-embed-text
   ```

   It's small (~270MB) and fast even on modest hardware.

## 2. Install Python dependencies

From the project folder, in PowerShell:

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

This now includes `pyautogui` and `pygetwindow` for the Automation Agent
(keyboard/mouse/window control). They install fine everywhere; they only
*work* when there's a real Windows desktop session in front of them --
A.C.E itself starts up fine either way and tells you on launch whether
desktop control is actually available.

## 3. Verify the connection

```powershell
python test_connection.py
```

Expected output: `OK -- Ollama is running and the model is available.`
followed by a one-line reply from the model. If it fails, the script tells
you exactly what to check (Ollama running, model pulled, host/port match).

## 4. Run A.C.E

```powershell
python main.py
```

You'll get a terminal prompt (`you>`). Type a message, get a streamed
response back. Commands:

| Command | What it does |
|---|---|
| `remember <key>: <value>` | Save a long-term preference/fact (e.g. `remember broker: Exness`) |
| `note <text>` | Save a freeform note to semantic memory (e.g. EA bug fixes, strategy ideas) |
| `recall <query>` | Search long-term + semantic memory by meaning, not exact keywords |
| `prefs` | List all stored preferences |
| `missions` | List tracked missions with status and progress |
| `mission <id>` | Show a mission's full step-by-step detail, including which agent ran each step |
| `run mission <id>` | Start (or resume) autonomous background execution of a mission |
| `execute automation <id>` | Confirm and run a previously proposed desktop automation plan |
| `briefing` | Generate the morning briefing right now (weather + missions + system) |
| `weather` | Fetch current weather for your configured city |
| `status` | Live system snapshot: CPU, RAM, disk, battery |
| `agents` | List the 7 registered agents and what each does |
| `activity` | Show recent agent activity (which agent ran, on what, with what status) |
| `clear` | Reset session (short-term) memory only -- long-term memory is untouched |
| `exit` | Quit |

Preferences, notes, missions, mission steps, and any files agents save
persist between runs (`data/ace_memory.db` and the `workspace/` folder).
Session memory does not -- that's by design, it's the active conversation
window only.

### Planning and running a mission

```
you> plan how to add a new ICT filter to SCALPMASTER
→ Planning Agent breaks it into steps and creates mission [a1b2c3d4]

you> run mission a1b2c3d4
→ queued for background execution -- you can keep chatting

[mission a1b2c3d4] step 1/5 done: Review current OB/FVG detection logic
[mission a1b2c3d4] step 2/5 done: Draft the new filter conditions
...
[mission a1b2c3d4] complete -- all 5 steps done.

you> mission a1b2c3d4
→ full step-by-step breakdown: which agent handled each step, status, and a preview of its output
```

Each step is routed the same way a direct chat message would be -- a step
that says "write a function to..." goes to the Coding Agent, "research..."
goes to the Research Agent, and anything no agent claims goes straight to
the LLM for a direct answer or guidance. If a step needs something only
a human can do (e.g. "run this on a live account for 2 weeks"), the model
is instructed to say so rather than claim it's done.

**If something fails mid-mission** (e.g. Ollama isn't running), execution
stops cleanly at that step -- nothing after it runs, nothing already done
gets re-run. Fix the issue and run `run mission <id>` again; the failed
step is automatically retried along with anything still pending.

**If A.C.E itself is interrupted** (closed terminal, crash, power loss)
while a step is mid-execution, the next time you run `python main.py` it
detects the orphaned step and tells you which mission to resume.

### Agents still work directly, outside of missions

You don't need a mission for one-off tasks -- just describe what you want
and the right agent claims it:

```
you> write a python script to parse MT5 trade logs, save as parser.py
→ Coding Agent generates the code, Security Agent clears the write, saved to workspace/parser.py

you> research file parser.py: what does this script assume about log format?
→ Research Agent reads the file from the workspace + checks semantic memory

you> is this safe: os.system("del /f /s /q C:\\")
→ Security Agent flags it directly
```

### Desktop automation -- always propose, never auto-execute

```
you> open notepad and type hello
a.c.e> Proposed plan [83f078] (not yet executed):
  1. type: 'hello from ACE'

Nothing has happened on your desktop. Run 'execute automation 83f078' to
run it for real, or ignore this to cancel.

you> execute automation 83f078
[done] Plan [83f078] complete:
  1. OK -- type: 'hello from ACE'
```

That two-step shape is not optional and there's no config flag to skip it
-- every automation request gets proposed, never run, until you type
`execute automation <id>` yourself. A few things are filtered out of any
proposed plan automatically, before you even see it:

- **Blind mouse clicks.** A.C.E can't see your screen (that needs a Vision
  Agent, not built yet), so it refuses to guess pixel coordinates for
  "click the X button"-style requests. If you give exact coordinates
  yourself ("click at 500, 300") it's allowed.
- **Destructive hotkeys** -- Alt+F4, Ctrl+Alt+Delete, Win+L -- dropped from
  every plan outright, no exceptions, since closing the wrong window
  (e.g. a live MT5 terminal) can't be undone.
- **Typed text matching a known-dangerous pattern** (the same check
  Security Agent runs on file writes).
- A hard cap of 10 actions and 500 characters of typed text per plan.

Underneath all of that, `pyautogui.FAILSAFE` stays on: slamming your mouse
into any screen corner mid-execution aborts immediately. Don't disable it.

**Test this yourself with something low-stakes first** -- "open notepad
and type a test message" -- before trusting it near anything that
matters. I verified every piece of the planning, filtering, and
error-handling logic directly (see Design notes), but I cannot verify real
mouse/keyboard behavior on your actual machine from here.

### Running A.C.E as a background service (no terminal)

```powershell
# Start the daemon (runs briefings + monitoring even when terminal is closed)
python daemon.py

# Stop it
python daemon.py --stop

# Register to auto-start at Windows login (run PowerShell as Administrator)
python daemon.py --install

# Remove the auto-start entry
python daemon.py --uninstall
```

The daemon logs everything to `logs/ace_daemon.log` and uses a PID file
(`data/ace_daemon.pid`) so `--stop` can find it cleanly. If it crashes or
is killed, the next start automatically recovers any interrupted missions.

### New config settings (config.yaml)

```yaml
weather:
  city: "Johannesburg"   # your city, Open-Meteo geocodes it (no API key)
  enabled: true

briefing:
  enabled: true
  time: "08:00"          # 24-hour HH:MM, local time
  disk_path: "C:\\"      # change to / on Linux/macOS

monitor:
  enabled: true
  interval_seconds: 60   # system health check frequency
  alert_on_high_cpu: true
  alert_on_low_battery: true
  alert_on_low_disk: true
```

---

## Project structure

```
ace_project/
├── main.py                      # interactive terminal entry point
├── daemon.py                    # headless background process + Task Scheduler integration
├── test_connection.py           # standalone health check
├── config.yaml                  # all settings: model, memory, weather, briefing, monitor
├── requirements.txt
├── data/
│   ├── ace_memory.db            # SQLite -- all persistent memory tiers
│   └── ace_daemon.pid           # PID file for daemon start/stop
├── workspace/                   # sandboxed root for agent file I/O
├── ace/
│   ├── config.py                # loads config.yaml + env var overrides
│   ├── core/
│   │   ├── orchestrator.py      # Brain: routing, memory, agent log, execute_step()
│   │   ├── llm_client.py        # Ollama chat wrapper
│   │   ├── embedding_client.py  # Ollama embeddings wrapper
│   │   ├── file_sandbox.py      # path-traversal-safe file I/O
│   │   ├── desktop_controller.py# pyautogui wrapper, guarded import
│   │   ├── system_monitor.py    # CPU/RAM/battery/disk via psutil
│   │   └── weather_client.py    # Open-Meteo weather (free, no API key)
│   ├── agents/
│   │   ├── base_agent.py
│   │   ├── planning_agent.py    # task breakdown -> tracked missions
│   │   ├── coding_agent.py      # code generation, security-gated save
│   │   ├── research_agent.py    # semantic memory + workspace file synthesis
│   │   ├── security_agent.py    # safety gatekeeper (files, hotkeys, patterns)
│   │   ├── automation_agent.py  # desktop control: propose -> confirm -> execute
│   │   ├── notification_agent.py# stub (WhatsApp -- needs live Windows session)
│   │   └── vision_agent.py      # stub (screen analysis -- needs display)
│   ├── intelligence/
│   │   ├── briefing.py          # morning briefing generator
│   │   └── scheduler.py         # background thread: briefing timer + system monitor loop
│   ├── missions/
│   │   └── mission_runner.py    # autonomous background step execution
│   └── memory/
│       ├── db.py
│       ├── session_memory.py
│       ├── long_term_memory.py
│       ├── project_memory.py
│       ├── semantic_memory.py
│       ├── auto_learn.py
│       └── memory_manager.py
└── logs/
    ├── ace.log
    └── ace_daemon.log
```
## Design notes

- **Model-agnostic by design.** `LLMClient` and `EmbeddingClient` only know
  Ollama's HTTP contract. Switching models is a config change, not a
  rewrite -- including dedicating a coding-focused model to the Coding
  Agent later if you want sharper code generation.
- **Four memory tiers, one interface.** `MemoryManager` exposes `.session`,
  `.long_term`, `.project`, and `.semantic`. Each turn, `build_context_block()`
  pulls in relevant preferences, semantically related notes (score >= 0.5,
  top 3 by default), and any in-progress missions, injecting them as a
  system message the model uses silently. Auto-learn extracts durable facts
  in the background after each turn without blocking you; disable with
  `memory.auto_learn: false`.
- **Routing is keyword-based, not a second LLM call.** Each agent's
  `can_handle()` checks for a small set of trigger phrases scoped to its
  domain. This keeps every turn fast on modest hardware -- no extra model
  round-trip just to decide who should answer. The tradeoff: phrasing that
  doesn't match a trigger falls through to direct LLM reasoning even if an
  agent could have helped. If that becomes a real problem, an LLM-based
  router is a natural upgrade later.
- **Security is a choke point, not a suggestion.** Every file write from
  every agent -- today just the Coding Agent -- goes through
  `SecurityAgent.write_workspace_file()`, which rejects path traversal
  attempts and a short list of obviously destructive content patterns
  before `FileSandbox` ever touches disk. Both were tested directly with
  real attack attempts, not just happy-path writes.
- **Agents report back to Core.** `Orchestrator._run_agent()` is the single
  place every agent invocation passes through: it logs which agent ran, on
  what, and with what `AgentStatus`, keeping the last 20 in
  `orchestrator.agent_log` (visible via the `activity` command). This is
  the seed of the audit trail the Mission System (Pass 4) and background
  autonomy (Pass 5) will build on.
- **Three agents are honest stubs.** Automation, Notification, and Vision
  register and route correctly, but `run()` returns a clear
  `AgentStatus.BLOCKED` explaining what's missing and which pass builds it,
  instead of faking desktop control, WhatsApp access, or screen analysis
  that doesn't exist yet.
- **Everything still degrades gracefully.** Every LLM-backed agent
  (Planning, Coding, Research, Security) catches `LLMConnectionError` and
  returns `AgentStatus.FAILED` with a clear message rather than crashing
  the session -- verified directly with Ollama offline. The same applies
  to the embedding model for semantic memory.
- **Mission steps are a real state machine, not just a log.** Each step
  lives in its own row (`pending` -> `running` -> `done`/`failed`/`blocked`),
  separate from the freeform `mission_events` audit trail. `execute_step()`
  on the Orchestrator is the single place that decides how a piece of work
  gets done -- route to an agent, or fall back to the LLM -- so a mission
  step and a typed chat message are handled by identical logic.
- **The runner persists after every single step**, not just at the end. If
  the process dies mid-mission, the step it was on is left at `running`;
  the next startup's `reset_interrupted_steps()` puts it back to `pending`
  automatically. A step that genuinely failed (e.g. Ollama was down) stays
  `failed` until you explicitly resume -- `run mission <id>` always retries
  failed steps first, since starting/resuming a mission means "attempt
  whatever isn't done yet." Both paths were tested directly: simulated an
  interrupted step, simulated a failed step, confirmed each resumes
  correctly without re-running completed work.
- **Execution is background-thread, not background-process.** Missions run
  on a daemon thread inside the same `python main.py` session -- you can
  keep chatting while one runs, and it reports progress directly to the
  terminal. This is *not* the OS-level background service described in the
  spec (run while the terminal is closed, wake on schedule) -- that's
  explicitly Pass 5's "operate like a background OS service" goal. What's
  here is real autonomous step execution and real persistence; what's
  missing is running with no terminal open at all.
- **Desktop control is propose-then-confirm, with no bypass.** `run()`
  never calls `desktop_controller` -- it only builds and validates a plan.
  Only `execute_plan()`, reachable solely via the CLI's `execute automation
  <id>` command, actually moves the mouse or sends keystrokes. An LLM
  response can propose a plan but can never trigger its own execution; that
  requires a human typing the confirm command. The import of `pyautogui` is
  itself guarded -- it can raise *at import time* on a machine without an
  active display (confirmed directly: it raises `KeyError: 'DISPLAY'` in
  this build's own sandbox), so `desktop_controller.py` catches that at
  module load and reports `is_available() == False` instead of taking the
  whole app down. Every safety filter (blind-click stripping, dangerous
  hotkey denylist, dangerous-content check, action-count/text-length caps)
  was tested directly with crafted plans, not just read over -- see the
  test transcripts from this pass. What's *not* verified is real mouse
  movement, clicks, or typed input actually landing correctly on a live
  Windows desktop; that needs your own low-stakes test, described above.

## What's next (later passes, per the original spec)

1. ~~Core Orchestrator + local LLM connection~~ ✓ Pass 1
2. ~~Memory system (long-term preferences, project/mission history, vector
   semantic recall)~~ ✓ Pass 2
3. ~~Agent system (Planning, Coding, Research, Security live; Automation,
   Notification, Vision registered as stubs)~~ ✓ Pass 3
4. ~~Mission system (autonomous step execution, real progress tracking,
   resume after interruption)~~ ✓ Pass 4
5. ~~Execution layer + daily intelligence~~  ✓ Pass 5 complete
   - ~~Real Automation Agent (app/keyboard/mouse control, propose-then-confirm)~~ ✓
   - ~~Weather + system resource monitoring + morning briefing~~ ✓
   - ~~Background daemon / OS service operation (no terminal needed)~~ ✓
   - Notification Agent (WhatsApp monitoring) -- stub; needs live Windows session + WhatsApp Desktop
   - Vision Agent (screen analysis) -- stub; needs real display

Each pass is additive on top of the last -- nothing gets thrown away.
