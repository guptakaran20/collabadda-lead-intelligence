# CollabAdda Lead Intelligence

Internal lead-finding tool for an influencer-marketing agency. It finds Indian consumer brands (D2C, beauty, fashion, F&B, electronics, fintech), reads their public websites for contacts, finds decision makers, scores every lead and shows it all in a dashboard.

- `lead-agent/`: Python backend (agents, API on port 8000, SQLite database)
- `dashboard/`: Next.js dashboard (port 3000)
- `PLAN.md`: roadmap · `SECURITY.md`: safety rules

## Run on a new computer

Pick one: **A. Docker** (easiest, any OS), **B. Windows** or **C. macOS** (run directly).

### A. Docker (Windows, macOS or Linux)

Needs only [Docker Desktop](https://www.docker.com/products/docker-desktop/) (running) and Git.

```bash
git clone https://github.com/guptakaran20/collabadda-lead-intelligence.git
cd collabadda-lead-intelligence
cp lead-agent/.env.example lead-agent/.env      # Windows PowerShell: Copy-Item lead-agent\.env.example lead-agent\.env
docker compose up -d --build
```

Open http://localhost:3000. The first build takes 5-10 minutes (it downloads Chromium).

| Task | Command |
|---|---|
| Stop | `docker compose down` |
| Start again | `docker compose up -d` |
| Update after `git pull` | `docker compose up -d --build` |
| Logs | `docker compose logs -f backend` |
| With Reacher email verifier | `docker compose --profile reacher up -d` |
| Other ports (if 3000/8000 are busy) | `DASHBOARD_PORT=3100 BACKEND_PORT=8100 docker compose up -d` |

Leads are stored in the Docker volume `leads-data`, so they survive restarts and rebuilds. `docker compose down -v` deletes them.

### B. Windows (no Docker)

Needs **Python 3.12+** (built on 3.14), **Node.js 20+** and **Git**.

One-time setup:
```powershell
git clone https://github.com/guptakaran20/collabadda-lead-intelligence.git
cd collabadda-lead-intelligence\lead-agent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
Copy-Item .env.example .env
cd ..\dashboard
npm.cmd install
```

Every time, in two terminals:
```powershell
# Terminal 1 (from lead-agent)
.\.venv\Scripts\python.exe -m leadagent serve
```
```powershell
# Terminal 2 (from dashboard)
npm.cmd run dev
```

### C. macOS (no Docker)

Install the tools once with [Homebrew](https://brew.sh):
```bash
brew install python@3.13 node git
```

One-time setup:
```bash
git clone https://github.com/guptakaran20/collabadda-lead-intelligence.git
cd collabadda-lead-intelligence/lead-agent
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
cp .env.example .env
cd ../dashboard
npm install
```

Every time, in two terminal tabs:
```bash
# Tab 1
cd collabadda-lead-intelligence/lead-agent && .venv/bin/python -m leadagent serve
```
```bash
# Tab 2
cd collabadda-lead-intelligence/dashboard && npm run dev
```

Linux is the same as macOS, but install Python/Node with your package manager.

### Keys (all optional)

Edit `lead-agent/.env` (comments in the file explain each one):
- `GEMINI_API_KEY`: free AI scoring, https://aistudio.google.com/apikey
- `IG_USER_ID` and `IG_ACCESS_TOKEN`: Instagram via the official Meta API

Restart the backend after changing it (Docker: `docker compose restart backend`).

Open http://localhost:3000. The database (`lead-agent/data/leads.db`) is created automatically on first start and starts empty.

### Get data

On the dashboard, go to **Agents → Run pipeline**, pick **Full (recommended)** and press **Run pipeline**. To run it automatically, add a schedule under **Schedules** (hourly, daily or weekly). Schedules only run while the backend is running.

To add your own brand list, put CSV files in `lead-agent/data/seeds/` (columns: `name,website,instagram`) and tick **Brands CSV import**.

Command line instead of the dashboard (macOS: `.venv/bin/python` instead of `.\.venv\Scripts\python.exe`; Docker: `docker compose exec backend python -m leadagent ...`):
```powershell
cd lead-agent
.\.venv\Scripts\python.exe -m leadagent pipeline --help
.\.venv\Scripts\python.exe -m leadagent stats
```

### Optional: email verification

Email verification is **off** by default, and nothing contacts mail servers until you turn it on in **Agents → Email verification**. It needs outbound port 25 and is capped at 500 checks a day. For the Reacher backend, start Docker first:
```powershell
cd lead-agent
docker compose -f docker/reacher/docker-compose.yml up -d
```

### Tests

```powershell
cd lead-agent
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

## Safety

- Localhost only: there is no login, so do not expose ports 8000/3000 to the internet.
- No login-based scraping of Instagram or LinkedIn, no proxies, no CAPTCHA bypass. Instagram uses the official Graph API only.
- `.env` (keys) and `lead-agent/data/` (personal data) are git-ignored. Never commit them.

## CI

GitHub Actions (`.github/workflows/ci.yml`) runs on every push and PR: backend unit tests, dashboard typecheck and build, and a gitleaks secret scan. Dependabot opens weekly dependency-update PRs.
