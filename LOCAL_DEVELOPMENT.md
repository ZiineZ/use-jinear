# Jinear Autopilot local testing

This local stack builds the modified Jinear PWA, the upstream Jinear core, and the Autopilot
service. It also starts PostgreSQL, Redis, MinIO, Mailpit, and a same-origin Caddy gateway.

## Start

1. Start Docker Desktop.
2. Optionally set integration values in the same PowerShell window:

   ```powershell
   $env:DEEPSEEK_API_KEY = "your-key"
   $env:GOOGLE_CLIENT_ID = "your-client-id"
   $env:GOOGLE_CLIENT_SECRET = "your-client-secret"
   $env:MICROSOFT_CLIENT_ID = "your-client-id"
   $env:MICROSOFT_CLIENT_SECRET = "your-client-secret-if-required"
   $env:MICROSOFT_TENANT = "your-school-tenant-id-or-common"
   $env:MICROSOFT_TEAMS_ENABLED = "false"
   ```

3. Run:

   ```powershell
   .\local-dev\start.ps1
   ```

4. Open `http://localhost:8080`.
5. Register a local Jinear account. Open `http://localhost:8025` to read confirmation and
   login emails captured by Mailpit.
6. Open **Now**. Capture a task in the bottom bar; scheduling and preparation run automatically.

The start script creates `.env.autopilot.local` with a random OAuth-token encryption key on
first run. Keep this file while retaining the `autopilot-data` Docker volume. Deleting or
changing the key makes already stored OAuth tokens unreadable and requires reconnecting.

On Windows, `start.ps1` prefers `OneDrive - TU Eindhoven`, then personal `OneDrive`, and
creates `Apps\Jinear Autopilot` inside it. Docker mounts only that dedicated directory. Put
source material in its `References` folder; generated launch briefs appear in `Working Briefs`.
Set `ONEDRIVE_AUTOPILOT_PATH` before starting only when a different synced directory is wanted.

Useful local endpoints:

- Jinear Autopilot app: `http://localhost:8080`
- Autopilot OpenAPI: `http://localhost:8010/docs`
- Mailpit: `http://localhost:8025`
- MinIO console: `http://localhost:9001`

The checked-in credentials are intentionally local-only. This Compose file must not be used
for a public deployment.

## Test the scheduler without Docker

```powershell
cd autopilot-service
py -3.12 -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m pytest
.venv\Scripts\uvicorn autopilot.main:app --reload --port 8010
```

Without a DeepSeek key, capture uses the deterministic fallback parser. This is intentional:
the inbox and calendar must continue to work during a model outage.

## DeepSeek

The easiest route is **Settings → Autopilot → DeepSeek planning intelligence → Add key**. The
service validates the key once, encrypts it in the local credential vault for the signed-in user,
never returns it to the browser, and starts using it immediately without a restart. The requested
model is exactly `deepseek-v4-flash`.

`DEEPSEEK_API_KEY` remains available as a server-wide alternative. If no valid key is configured,
capture and scheduling continue with the deterministic offline planner.

## Google OAuth

Create a Google OAuth web client and register this redirect URI:

```text
http://localhost:8080/api/autopilot/v1/connectors/google/callback
```

Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. During a testing-mode consent screen, add
your own Google account as a test user. The requested scopes cover Calendar, Gmail read-only,
and Drive metadata read-only. Google Calendar becomes the live source of truth, and Apple
Calendar can display the same Google account on iPhone and Mac.

## Microsoft school OAuth

Register a Microsoft Entra application with this web redirect URI:

```text
http://localhost:8080/api/autopilot/v1/connectors/microsoft/callback
```

The normal delegated permissions are `openid`, `offline_access`, `User.Read`,
`Files.ReadWrite.AppFolder`, and `Mail.Read`. The file permission is restricted to the
application's own folder under OneDrive **Apps**; do not grant broad `Files.ReadWrite` access.
Export the application ID as `MICROSOFT_CLIENT_ID`. Use the TU/e tenant ID if
the app registration is single-tenant. Some registrations also require
`MICROSOFT_CLIENT_SECRET`.

Optional Teams chat scanning adds delegated `Chat.Read`. Enable it only after the base
connection works:

```powershell
$env:MICROSOFT_TEAMS_ENABLED = "true"
```

Reconnect Microsoft from **Settings → Autopilot** after changing the flag. TU/e policy may require an
administrator to approve that scope. Leave it disabled if consent is rejected; Outlook and
OneDrive continue to work.

## Apple Calendar and iCloud

For a private iCloud-only calendar, export an `.ics` file from Calendar on a Mac and select
**Import .ics** in **Settings → Autopilot**. Autopilot expands recurring busy events for the next 90
days. Reimport the same file name to replace its snapshot.

For live use, move new fixed commitments to Google Calendar and add that Google account to
Apple Calendar. Autopilot writes flexible work blocks only to its dedicated Google calendar.

## iPhone companion

Generate and sign `ios-companion/` on a Mac as described in its README. Put the Windows or
Linux host and iPhone on the same trusted network, allow inbound TCP 8080 in the host firewall,
and enter the host's LAN address in the app. Generate the one-time code in
**Settings → Autopilot → iPhone capture**.

## Local smoke test

After connecting a throwaway or test calendar:

1. Capture a 45-minute task with an explicit deadline.
2. Run **Prepare** and open the generated working brief.
3. Run **Repair my day** and verify one block appears in the dedicated Google calendar.
4. Add a surprise Google event over that block and repair again.
5. Mark the replacement Blocked twice and verify the ticket returns to attention.
6. Import a small `.ics` export and verify its busy interval is respected.
7. Scan sources and confirm non-obligation mail is ignored while ambiguous obligations appear
   in Review suggestions.

## Stop

```powershell
.\local-dev\stop.ps1
```

Docker volumes keep local tasks and files between runs. To deliberately erase the local test
data, run `docker compose -f autopilot.local.compose.yaml down -v` yourself.
