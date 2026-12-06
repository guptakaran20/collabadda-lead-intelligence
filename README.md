# CollabAdda Lead Intelligence

Internal lead-finding tool for an influencer-marketing agency. It finds Indian consumer brands (D2C, beauty, fashion, F&B, electronics, fintech), reads their public websites for contacts, finds decision makers, scores every lead and shows it all in a dashboard.

- `lead-agent/`: Python backend (agents, API on port 8000, SQLite database)
- `dashboard/`: Next.js dashboard (port 3000)
- `PLAN.md`: roadmap · `SECURITY.md`: safety rules

## Run on a new computer

You need **Python 3.12+** (built on 3.14), **Node.js 20+** and **Git**. Docker is optional (only for Reacher email verification).

### 1. Clone

```powershell
git clone https://github.com/guptakaran20/collabadda-lead-intelligence.git
cd collabadda-lead-intelligence
```

### 2. Backend (one-time setup)

```powershell
cd lead-agent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
Copy-Item .env.example .env
```

Open `.env` and fill in what you have. Every value is optional (see the comments in the file):
- `GEMINI_API_KEY`: free AI scoring, https://aistudio.google.com/apikey
- `IG_USER_ID` and `IG_ACCESS_TOKEN`: Instagram via the official Meta API

macOS/Linux: use `python3 -m venv .venv`, `.venv/bin/python` instead of `.\.venv\Scripts\python.exe`, and `cp` instead of `Copy-Item`.

### 3. Dashboard (one-time setup)

```powershell
cd ..\dashboard
npm install
```

On Windows, if PowerShell blocks `npm`, use `npm.cmd install`.

### 4. Start (every time, in two terminals)

Terminal 1, backend:
```powershell
cd lead-agent
.\.venv\Scripts\python.exe -m leadagent serve
```

Terminal 2, dashboard:
```powershell
cd dashboard
npm run dev
```

Open http://localhost:3000. The database (`lead-agent/data/leads.db`) is created automatically on first start and starts empty.

### 5. Get data

On the dashboard, go to **Agents → Run pipeline**, pick **Full (recommended)** and press **Run pipeline**. To run it automatically, add a schedule under **Schedules** (hourly, daily or weekly). Schedules only run while the backend is running.

To add your own brand list, put CSV files in `lead-agent/data/seeds/` (columns: `name,website,instagram`) and tick **Brands CSV import**.

Command line instead of the dashboard:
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
