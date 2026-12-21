# Wedding Planner

A multi-user wedding planning application for managing RSVPs, table assignments, budgets, vendors and tasks. The interface is in Spanish. A local SQLite database keeps each event's records and access permissions separate.

![Guest dashboard with seven fictional guests](docs/guest-list.png)

## How it works

- FastAPI serves the HTML interface and JSON endpoints. Vanilla JavaScript modules handle search, filtering and the seating plan.
- Each authenticated request carries a session and an active wedding context. Membership and section permissions determine what a user can read or edit.
- SQLite migrations add multi-user support and identity management. The standalone initializer creates the schema for an empty installation.
- The local mail transport writes messages to a private folder. Production configuration, email delivery and deployment require separate review.

**Stack** · Python 3.11, FastAPI, Pydantic, Uvicorn, SQLite, HTML, CSS and JavaScript. Tests use unittest, HTTPX and Node's test runner.

## Run locally

From the repository root, create and activate an isolated environment.

```sh
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS or Linux instead
# source .venv/bin/activate
python -m pip install -r requirements.txt
python init_local.py
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

1. Open [the login screen](http://127.0.0.1:8000/login) and choose **Crear cuenta**. Use fictional information and a fresh test password.
2. Sign in with that account. In **Mi boda y accesos**, create a wedding, then select **Abrir boda**.
3. Add guests under **Invitados**, assign tables under **Mesas** and explore the budget, suppliers and task list.

Run the initializer once. On subsequent launches start Uvicorn directly. The initializer refuses to overwrite an existing file. To use another database, set `WEDDING_DB_PATH` to a new file path before both initialization and server startup. Local defaults use file-based mail and allow access without email verification. Keep the demo bound to loopback. Database files, message archives, environment files and access codes must remain private.

## Results and tests

The local browser check registered a synthetic account, signed in, created an event and added seven fictional guests. The Python suite covers authorization, identity, schema migration and business rules. The JavaScript suite covers guest lists, budgets, suppliers and seating geometry.

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -p "test_*.py"
node --test tests/*.test.mjs
```

The portfolio check passed 84 Python tests and 16 JavaScript tests using Node 24. One migration test requires a temporary filesystem that supports hard links. HTTPX produced deprecation warnings during the Python run.

## Authorship

This project was filed under Debora Melamed's personal projects. The available source does not provide a contributor breakdown. The local initializer, synthetic screenshot and English setup guide were added for this portfolio edition. No private wedding records are included.
