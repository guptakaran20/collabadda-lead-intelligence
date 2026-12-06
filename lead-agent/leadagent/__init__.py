from pathlib import Path as _P

try:  # load secrets (GEMINI_API_KEY ...) from the project's .env for CLI, web app and job subprocesses
    from dotenv import load_dotenv as _ld
    _ld(_P(__file__).resolve().parent.parent / ".env", override=False)
except ImportError:
    pass
