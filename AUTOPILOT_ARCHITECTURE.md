# Jinear Autopilot architecture

## Product contract

Autopilot turns obligations into executable calendar blocks while keeping Jinear as the
human-readable task surface. The system is strict about capture and decisions, but it does
not fill every minute. It protects sleep and fixed commitments, schedules at most 70 percent
of available working time by default, and leaves explicit transition buffers.

The central rule is:

> Every obligation is captured and receives a disposition. Only fixed commitments and
> executable work blocks occupy the calendar.

## Data flow

```text
voice, quick capture, Share Sheet, mail, Teams
                    |
                    v
        confidence-gated capture parser
          |                         |
 high-confidence obligation   ambiguous source
          |                         |
          v                         v
       ticket                review suggestion
          |
          v
 DeepSeek task preparation and protected OneDrive app-folder search
          |
          v
 flat actions, first move, file links, OneDrive working brief
          |
          v
 deterministic OR-Tools schedule optimizer
          |
          v
 Jinear Now view, Google Autopilot calendar, iPhone Live Activity
```

DeepSeek never decides the final time slot. It extracts supported facts, proposes executable
steps, and creates a launch brief in the app-owned OneDrive folder when connected (with a
durable local fallback). The deterministic constraint solver owns the actual
schedule. This keeps hallucinated dates out of the calendar and makes scheduling behavior
testable.

## AI layer

The configured provider is the OpenAI-compatible DeepSeek Chat Completions endpoint using
`deepseek-v4-flash`. Capture, decomposition, and brief generation use its non-thinking mode
for low-latency schema extraction; the deterministic solver remains responsible for timing.

The capture parser returns a schema-validated object containing:

- whether the source actually contains an obligation
- a physical-action title
- supported deadline and target-date facts
- focused duration, priority, energy, and split policy
- a confidence score and short reasoning

Hard deadlines are accepted only when the source explicitly contains a date. Automated mail
or Teams messages below 0.90 confidence become review suggestions. Newsletters, receipts,
FYI messages, and announcements can be ignored. Manual, voice, browser, and WhatsApp Share
Sheet captures are always treated as intentional captures.

The preparation worker receives the task fields plus metadata from the dedicated OneDrive app
folder. Tickets at or above the automatic preparation threshold are prepared after capture
without blocking the capture response, then the schedule is rebuilt around the resulting flat
actions. The worker creates a first move that takes less than five minutes and a uniquely named
Markdown launch brief. It cannot read or write anywhere outside the app folder and never
overwrites an original file.

If DeepSeek is absent, slow, or rejects the requested model, deterministic local parsing and
brief generation keep capture working. The fallback is intentionally conservative.

## Scheduling layer

The optimizer uses OR-Tools CP-SAT with five-minute resolution. It enforces:

- no overlap with Google events, imported Apple events, or protected blocks
- explicit hard deadlines and earliest-start constraints
- dependency ordering
- working-hour windows and a 21:30 work ceiling
- a 70 percent daily capacity ceiling
- ten-minute task transition buffers and event buffers
- a 90-minute freeze horizon for the current and next block
- stable block identities and a movement penalty to reduce calendar churn
- 25 to 90 minute task chunks by default

Near-term blocks are committed and busy. Later proposals can remain flexible until they enter
the committed horizon. Overlapping external events are merged before solving, so a messy real
calendar cannot make the model itself infeasible.

The duration calibrator starts conservatively at 1.5 times the extracted estimate. After enough
observations it uses the user's historical completion ratios. Urgent near-deadline work uses a
more conservative personal percentile.

At a block boundary the user chooses Start, Done, 15 min, or Blocked. A second failed start
turns off automatic scheduling for that ticket and returns it to attention. It must be edited
or prepared before it can silently move again.

## Connector model

### Google

Google Calendar is the canonical live calendar. Autopilot reads selected busy calendars,
creates a dedicated `Autopilot` calendar, and upserts blocks with private task and schedule
identifiers. That makes retries idempotent and prevents its own blocks from returning as fixed
constraints.

The same consent can scan recent Gmail subjects and snippets for obligations. Source IDs are
written to a deduplication ledger before later scans can create duplicates.

### Microsoft 365

On the Windows local stack, the preferred workspace is the already-synced
`OneDrive - TU Eindhoven / Apps / Jinear Autopilot` directory. Compose mounts only that folder
read-write. `References` holds files the agent may inspect, and stable per-task Markdown files
in `Working Briefs` are the only files it updates. Text/code references can supply a bounded
excerpt; binary formats supply metadata and a protected authenticated download link. Path
resolution rejects traversal and symbolic-link escapes.

The delegated Microsoft connection uses `User.Read`, `Files.ReadWrite.AppFolder`, and
`Mail.Read`. The app-folder permission is intentionally narrower than `Files.ReadWrite`: Graph
creates a dedicated `OneDrive / Apps / {Entra application name}` folder, and the service lists,
links, and uploads working briefs only there. Files the user wants Autopilot to use can be
placed in that folder. Outlook mail uses the same confidence gate as Gmail.

Teams chat polling is optional because school tenants may block `Chat.Read`. Set
`MICROSOFT_TEAMS_ENABLED=true`, reconnect once to grant the additional scope, and leave the
flag off if TU/e rejects it. The implementation reads recent messages from the user's recent
chats; it does not request tenant-wide export permissions and cannot send messages.

### Apple and iCloud

Apple Calendar should display the Google account on iPhone and Mac. Existing iCloud-only
calendars can be exported to `.ics` and imported from **Settings → Autopilot**. Recurring events are
expanded for the local planning horizon and stored as busy constraints. This is a snapshot,
not a live private iCloud connection. No Apple ID or app-specific password is stored.

### iPhone companion

The native companion pairs with an eight-character, ten-minute, single-use code. The server
stores only a hash of the resulting random device token, and iOS stores the token in the
Keychain. The app includes voice capture, App Intents for Siri and Shortcuts, a Share Sheet
extension, current-block actions, one start notification, and a Live Activity.

## Safety boundary

The policy engine classifies tools as reversible, outward, or destructive.

- Reversible actions can be preapproved: schedule repair, task edits, app-folder metadata
  search, and uniquely named working-copy creation inside the protected OneDrive folder.
- Outward actions require approval: sending a message, submitting work, publishing, or sharing.
- Destructive actions require approval: deleting, purchasing, or overwriting an original.

Proposed outward and destructive actions appear in the Approval queue. The current alpha has
no generic shell tool, no browser scraper, no purchasing tool, and no automatic send endpoint.

OAuth tokens are encrypted at rest with a first-run local Fernet key. Device tokens and
pairing codes are stored only as SHA-256 hashes. The local fallback working-copy path is
constrained to the configured storage root. The OneDrive token has no permission to edit files
outside the app folder.

A signed-in user can add or replace their DeepSeek key from **Settings → Autopilot**. The
service validates it before saving, stores it in the same encrypted credential vault, and never
returns the plaintext key through the integrations API. Capture and preparation resolve the
user's current key per request, so switching between offline and DeepSeek planning requires no
restart.

## Information sent to DeepSeek

When configured, DeepSeek can receive:

- text captured manually or by voice
- subject, sender, and preview text from scanned mail or Teams messages
- task title, description, duration, and explicit deadline
- linked workspace file name, provider, URL, and up to 4,000 characters from supported text/code files

The default worker does not download full OneDrive files. Calendar event bodies and OAuth
tokens are never sent to the model.

## Local-alpha limitations

- Docker Desktop must be running for the complete stack.
- Google, Microsoft, and DeepSeek credentials must be supplied by the user.
- OAuth redirect URLs use local HTTP and are not suitable for public deployment.
- The iOS sources must be generated, signed, and tested on a Mac with Xcode and an iPhone.
- Apple calendar import is a snapshot. Live iCloud CalDAV is intentionally deferred.
- Background scans poll every 15 minutes and automatic preparation uses in-process background
  work. Production should use durable jobs and provider
  webhooks where the tenant permits them.
- SQLite is used for the Autopilot sidecar during local testing. The domain boundary allows a
  later PostgreSQL adapter without changing the API or solver.
- The Jinear fork remains AGPL-3.0 and must be distributed under compatible terms.

## Main project locations

- `autopilot-service/`: FastAPI, DeepSeek workers, connectors, policy, SQLite store, and solver
- `jinear-app/src/pages/workspace/autopilot/`: personal command-center PWA
- `ios-companion/`: XcodeGen project for the thin native client
- `autopilot.local.compose.yaml`: complete local stack
- `local-dev/`: start, stop, and same-origin gateway configuration
