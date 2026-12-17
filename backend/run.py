import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    if str(app.config.get("ENV_NAME", "development")).lower() == "production":
        raise RuntimeError(
            "Flask development server cannot be used in production. "
            "Start with Gunicorn using wsgi:app."
        )
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=bool(app.config.get("DEBUG", False)))
