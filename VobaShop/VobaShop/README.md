# VobaShop

Interne Kleinanzeigenplattform ("Mini-eBay") für Banken auf Basis von Flask, SQLite und Bootstrap.

## Funktionsumfang

- Benutzerregistrierung & Login mit sicheren Passwort-Hashes sowie E-Mail-Verifizierung (Platzhalter-Mail-Service).
- Inseratsverwaltung mit Kategorien, Status (Aktiv/Reserviert/Verkauft) und optionalen Wero-Zahlungsreferenzen.
- Bild-Uploads mit serverseitiger Validierung (Pillow) und automatischer Größenbegrenzung.
- Suche, Filter (Status/Kategorie/Preis), Sortierung sowie Pagination.
- "Meine Inserate"-Übersicht und QR-Code-Platzhalter für Wero.
- CSRF-Schutz (Flask-WTF) und Rate-Limiting (Flask-Limiter) für sensible Endpunkte.

## Projektstruktur

- `app.py` – Flask-Anwendung inkl. Modelle, Routen und Helferfunktionen.
- `config.py` – Konfigurationsklassen (Development/Production/Testing) mit `.env`-Support.
- `forms.py` – Flask-WTF Formulare (Login, Registrierung, Inserate, EmptyForm).
- `templates/` & `static/` - Bootstrap-Frontend mit Pagination, Kartenlayout etc.
- `categories.json` – zentrale Pflege der Kategorien inkl. "Veranstaltungen"-Eintrag.
- `tests/` – pytest-Setup mit App/Client-Fixtures.
- `Dockerfile` – Container-Setup mit Gunicorn.
- `.env.example` – Beispiel-Umgebungsvariablen für schnelles Onboarding.

## Voraussetzungen

- Python 3.11+
- `pip` / `venv`

## Installation & Entwicklung

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env  # Werte anpassen
$env:VOBA_SHOP_SECRET="..."; $env:VOBA_SHOP_DB_URI="sqlite:///instance/vobashop.db"
flask --app app run --debug
```

> **Hinweis:** Die SQLite-Datenbank liegt standardmäßig unter `instance/vobashop.db`. Bei Schemaänderungen (z. B. neue Spalten) diese Datei löschen oder Migrationen einsetzen.

## Tests

```powershell
.\.venv\Scripts\activate
pytest
```

Die Tests nutzen die `TestingConfig` (in-memory SQLite, CSRF deaktiviert).

## Docker / Hosting

```bash
docker build -t vobashop .
docker run -p 8000:8000 --env-file .env vobashop
```

Der Container startet Gunicorn (`gunicorn app:app`). Für Plattformen wie Heroku/Azure genügt dieses Setup – alternativ kann ein Procfile auf `web: gunicorn app:app` verweisen.

## Sicherheit & Erweiterbarkeit

- **CSRF & Rate-Limits:** Alle kritischen Formulare erhalten CSRF-Token (`Flask-WTF`), Login/Registrierung/Kontakt sind zusätzlich über `Flask-Limiter` gedrosselt.
- **Bild-Uploads:** Neben Endungsprüfung werden Dateien per Pillow geöffnet/verifiziert, wodurch nicht-bildliche Uploads zurückgewiesen werden.
- **Konfig-Schichten:** `config.py` erwartet Werte aus Environment oder `.env` (siehe `.env.example`). Der Start schlägt fehl, falls `SECRET_KEY` oder `SQLALCHEMY_DATABASE_URI` fehlen.
- **Pagination & Filter:** Die Kartenansicht enthält Pagination-Controls; Filter (Status/Preis) wurden in ein Dropdown ausgelagert. Kategorien kommen aus `categories.json` und können ohne Code-Deploy angepasst werden.

## E-Mail-Verifizierung (Platzhalter)

Aktuell ist die Pflicht zur verifizierten E-Mail **deaktiviert**, damit Inserate erstellt werden können, ohne dass ein echter Mail-Service angebunden ist. In `app.py` im Decorator `verified_required` sind die relevanten Zeilen auskommentiert. Sobald ein Mail-Gateway bereitsteht, gehst du wie folgt vor:

1. Mail-Service bzw. Verifikationslink implementieren (`send_verification_email`, echten Code in `RegistrationForm` abprüfen).
2. In `app.py` beim Decorator `verified_required` die kommentierten Zeilen aktivieren, damit unverifizierte Nutzer auf `/verification` weitergeleitet werden.
3. Optional: Environment-Variable `VOBA_SHOP_REGISTRATION_CODE` setzen, damit nur interne Codes akzeptiert werden.
4. Server neu starten – ab jetzt müssen Benutzer ihre Mail verifizieren, bevor sie Inserate erstellen können.

## Nächste Schritte / Ideen

- Echten Mail-Service (SMTP/Graph) einbinden und Verifizierungspflicht wieder aktivieren.
- Migrationen via Flask-Migrate/Alembic.
- Persistente Objekt-Storage für Uploads (S3/Azure Blob) plus CDN.
- Admin-Oberfläche für Kategorien und Moderation.
- Erweiterte Testabdeckung (z. B. Bild-Upload, Rate-Limits).
