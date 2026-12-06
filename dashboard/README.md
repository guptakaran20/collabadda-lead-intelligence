# CollabAdda Lead Intelligence dashboard

Next.js 16 (App Router, TypeScript) + Tailwind CSS v4 + Recharts + TanStack Table v8 + lucide-react.
Reads the lead-agent FastAPI JSON API (`/api/*`, defined in `lead-agent/leadagent/web/api.py`).

## Run

1. Backend (from `lead-agent/`), serves HTML pages and the `/api` routes:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn leadagent.web.app:app --port 8000
   ```
2. Dashboard (from `dashboard/`):
   ```powershell
   npm install
   npm run dev        # http://localhost:3000
   npm run build; npm start   # production
   ```

`/api/*` is proxied to `API_URL` (default `http://127.0.0.1:8000`):
```powershell
$env:API_URL="http://127.0.0.1:8001"; npm run dev
```
