# Padosi: demo runbook

Paytm Build for India AI Hackathon, Track 1 (Merchant Growth AI).
One line: after a customer pays at a shop with Paytm, the success screen asks **"Next stop?"**. The AI picks an open partner shop within about 500 m and issues a one-time pass. Paying at the partner proves the visit, and both owners see it.

## 1. Start everything (one command)

```powershell
cd C:\Users\Asus\Downloads\Padosi
powershell -ExecutionPolicy Bypass -File .\start-all.ps1 -Reset
```

What it does:
- starts Docker Desktop if needed, and the Postgres/PostGIS container `padosi-postgis` on :5433
- opens one window each for search :8001, agent :8002, backend :3000 and merchant dashboard :3100 (skips any already running)
- waits for every `/health` to be OK (the backend must report `"status":"ok"`, not `degraded`)
- with `-Reset` only: calls `POST /demo/reset`, so Casserts' "Today" numbers are regenerated up to the current time. **Reset rule:** reset only right before a demo or rehearsal. A reset wipes partner approvals, pauses and passes, so never reset while someone is testing.

Health only: `.\start-all.ps1 -Status`

Phone: connect it over USB, then:

```powershell
adb reverse tcp:3000 tcp:3000
```

## 2. The scripted demo (about 3 minutes)

| # | Screen | What you do | What the audience sees |
|---|---|---|---|
| 1 | Laptop: dashboard http://localhost:3100 (Casserts, Mulund) | Show the hero and the "sent to my shop" count | Today's referred sales; badge "Demo shop · simulated Paytm payments" |
| 2 | Phone: Padosi app | Log in (any 6-digit OTP) → Pay ₹420 at **Spice Route** (M90004) | Paytm-style success screen with **"Next stop?"** |
| 3 | Phone | Tap the **Dessert** chip | Thinking orbs with live stages: finding nearby → checking open → picking perk |
| 4 | Phone | **Casserts** comes first ("2.4 min walk, free topping on any sundae") → tap it | One-time pass with a QR code (`PDS-xxxxxx`) |
| 5 | Phone | **Pay at Casserts** | "Visit confirmed": the pass is redeemed by a real payment |
| 6 | Laptop: dashboard | Refresh | Casserts "sent to my shop" +1, sales +₹380, the commission matches the transactions |
| 7 | Laptop: dashboard | AI recommendation → Review change → Approve → (demo) partner approves | "Awaiting partner approval" → **Live** |
| 8 | Phone: My passes tab | Show the redeemed pass | The pass history (`GET /me/passes`). The app is customer-only; owners use the dashboard |

Backup line if the LLM is slow: the backend falls back to its own PostGIS pick after 40 s, so the loop never breaks. Say "fallback pick" only if asked.

## 3. Credits (put them on the closing slide and in the app's About screen)
- Map and shop data © OpenStreetMap contributors (ODbL)
- Restaurant enrichment: Zomato Mumbai and Swiggy public Kaggle datasets
- **All Paytm payment data in this demo is simulated.** No real transactions or customer data.

## 4. Decisions already made
- **Dashboard for the demo:** the Next.js one (`padosi-ai/merchant-web`). The HTML prototype (`padosi-ai/dashboard`) is reference only.
- **Passes are pilot-only** (`PASSES_PILOT_ONLY=true`): shops outside the pilot are still suggested city-wide, but they don't get a pass (`409 not_pass_ready`), because a shop that hasn't joined can't honour a perk.
- **All payments go through the agent**; the backend's local pick is the fallback.

## 5. Troubleshooting

**Docker Desktop won't start: "remove ...\dockerInference" or "...\engine.sock: The file cannot be accessed by the system".**
Stale Windows socket files from an earlier Docker run can't be deleted (Error 1920). Quit Docker Desktop, then rename the folders that hold them (Docker recreates them on start):

```powershell
Get-Process "Docker Desktop","com.docker.backend" -ErrorAction SilentlyContinue | Stop-Process -Force
```

```powershell
$ts = Get-Date -Format HHmmss; foreach ($d in "$env:LOCALAPPDATA\Docker\run", "$env:LOCALAPPDATA\docker-secrets-engine") { if (Test-Path $d) { Rename-Item $d "$(Split-Path $d -Leaf).stale-$ts"; New-Item -ItemType Directory $d | Out-Null } }
```

Then start Docker Desktop again. A Windows restart also clears it, and you can delete the `*.stale-*` folders after that.

**Backend `/health` says `"db":"down"`:** Docker or the `padosi-postgis` container isn't running. Re-run `start-all.ps1`.

**Today is empty on the dashboard:** `curl -X POST http://localhost:3000/demo/reset`.
