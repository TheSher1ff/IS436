# AcqDis Live
Local: `pip install -r requirements.txt && DASHBOARD_PASSWORD=yourpass SECRET_KEY=anything python app.py` -> http://localhost:5000 , dashboard at /dashboard, QR at /qr
Deploy (Render/Railway/Replit): start `gunicorn -w 2 -b 0.0.0.0:$PORT app:app`; set DASHBOARD_PASSWORD, SECRET_KEY, PUBLIC_URL (your https URL), and DATA_DIR to a persistent disk/volume path (SQLite file acqdis.db lives there).
Before presenting: dashboard > Clear sample (or Reset demo), then print /qr.png?dl=1.
