# MedConnect

MedConnect is an ENSIM academic prototype for a single medical practice. It uses Django 5.2, SQLite and server-rendered templates. The patient, medical secretary, doctor and technical administrator have distinct dashboards and permissions. Use fictitious data throughout. The demonstration prescriptions have no medical or legal value.

## Run the demonstration

Follow the [Windows offline runbook](docs/OFFLINE_DEMO.md) for Python dependencies, SQLite migrations, a privately chosen password, four independent browser sessions, and service startup and shutdown. It also covers installing Ollama and preparing `qwen2.5:1.5b` while online. The application starts in documentary FAQ mode by default. Local RAG is optional.

Use the [French presentation guide](docs/DEMO_FR.md) for the speaking points, actions and expected results during the four-role demonstration.

## Validate the delivery

After the runbook’s dependency setup, run the following from the directory containing `manage.py`.

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
npm.cmd run build:css
```

Use `npm.cmd run watch:css` when editing the SCSS. See the [architecture and module map](docs/MODULES.md) for the location of the style source, local vendor assets, and the behavior of the assistant and real-time updates.

## Delivery references

- [Final delivery audit](docs/DELIVERY_AUDIT.md) records the evidence for each story, the final checks and the remaining demo limitations.
- [Reference backlog](docs/BACKLOG.md) and [original backlog PDF](MedConnect_Product_Backlog.pdf) define the project scope.

The shipped settings are for loopback development use with `DEBUG=True`, a public development signing key and SQLite stored in `db.sqlite3`. Keep the database and model files outside the delivered source material and use a new local demo password.
