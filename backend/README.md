# AutoParts Pro — Backend (Phase B1)

Modular Python + Flask REST API foundation for **AutoParts Pro**.

## Directory Structure

```text
backend/
  app/
    __init__.py        # Flask application factory (create_app)
    config.py          # Environment-based configuration
    extensions.py      # SQLAlchemy, Flask-Migrate, Flask-CORS instances
    models/            # ORM models (Phase B2)
    routes/            # API blueprints (currently /api/health)
    services/          # Business logic services (Phase B2+)
    utils/             # Shared helpers & centralized error handlers
  migrations/          # Alembic / Flask-Migrate migration repository
  tests/               # Pytest verification suite
  .env.example         # Sample environment configuration
  requirements.txt     # Python dependencies
  run.py               # WSGI / local development entrypoint
```

## Setup

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

## Running the Server

```powershell
python run.py
```

Default URL: `http://localhost:5000/api/health`

## Running Tests

```powershell
pytest
```
