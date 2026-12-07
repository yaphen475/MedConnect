# MedConnect

MedConnect is a modular Django 5.2 LTS application using SQLite and Django Templates.

For a complete four-role rehearsal, see the [Windows offline demonstration guide](docs/OFFLINE_DEMO.md).

## Setup

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate
```

## Development demo users

Enter a development-only password to create or reset the four demo accounts:

```powershell
$demoPassword = Read-Host "Demo account password" -AsSecureString
try {
    $env:MEDCONNECT_DEMO_PASSWORD = [System.Net.NetworkCredential]::new('', $demoPassword).Password
    python manage.py seed_demo_users
} finally {
    Remove-Item Env:\MEDCONNECT_DEMO_PASSWORD -ErrorAction SilentlyContinue
    $demoPassword.Dispose()
}
```

The command creates `admin_demo`, `doctor_demo`, `secretary_demo`, and `patient_demo`. It only runs when `DEBUG=True` and never grants staff or superuser status.

## Run

```powershell
python manage.py runserver
```

Open `http://127.0.0.1:8000/login/` and authenticate with a demo username and the configured password.

## Optional local chatbot generation (US-19)

The assistant starts in documentary FAQ mode. To enable local generation on Windows, first install Ollama manually from PowerShell while online. Use an Ollama release that supports the explicit `:local` model source, such as v0.40.21. [Ollama for Windows](https://docs.ollama.com/windows) · [Ollama release](https://github.com/ollama/ollama/releases/tag/v0.40.21)

```powershell
winget install --id Ollama.Ollama --exact --source winget
```

Open a new PowerShell window so `ollama` is on PATH. Quit the Ollama tray app if it already started the server. In the first terminal, start a loopback-only server with cloud features disabled and leave it running. [Ollama local-only configuration](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features)

```powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
$env:OLLAMA_NO_CLOUD = "1"
ollama serve
```

In a second terminal, pull the model once while online. Ollama stores the weights outside the repository by default. From the MedConnect directory, activate the existing virtual environment and start Django with generation enabled. [Qwen2.5 model tags](https://ollama.com/library/qwen2.5/tags)

```powershell
ollama pull qwen2.5:1.5b
ollama list
.venv\Scripts\Activate.ps1
$env:MEDCONNECT_RAG_ENABLED = "1"
$env:MEDCONNECT_OLLAMA_ENDPOINT = "http://127.0.0.1:11434"
$env:MEDCONNECT_OLLAMA_MODEL = "qwen2.5:1.5b"
$env:MEDCONNECT_OLLAMA_TIMEOUT = "30"
python manage.py runserver
```

The endpoint accepts `127.0.0.1`, `localhost` (mapped to IPv4 loopback), or `[::1]` with an optional port. Set the model to an installed local name and tag. Django adds Ollama's `:local` source suffix and sends the current question, language, authenticated role, and numbered sentences from matching passages to `/api/chat`. The response schema limits selections to references from that request. Django checks those references and builds the displayed answer and citations from the original documents. Relevance still depends on retrieval and sentence selection. [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)

Django logs failure categories such as `timeout`, `invalid_selection_json`, and `unknown_sentence_ref`. The logs contain category names only. If a cold CPU start hits the socket timeout, set `$env:MEDCONNECT_OLLAMA_TIMEOUT = "60"` and restart Django.

For an offline demonstration, finish the model pull and Python setup before disconnecting. Open the Assistant from a signed-in demo account, then try “When does the practice open?” and “À quelle heure ouvrez-vous ?” with the corresponding UI languages. Verify that **Generated locally** appears with the opening-hours source. Try a two-topic question and a medical refusal. Stop Ollama and repeat a supported question to verify the **documentary fallback** label. Django serves Bootstrap, Bootstrap Icons, and the icon fonts from the repository’s static files.

To return to FAQ mode, stop Django with Ctrl+C and restart it in the same terminal with generation disabled. The model stays available for later use.

```powershell
$env:MEDCONNECT_RAG_ENABLED = "0"
python manage.py runserver
```

## Custom styles

Edit `styles/accounts.scss` for shared layout, authentication, and UI controls, and `styles/modules.scss` for module-specific styles. Shared theme properties, breakpoints, and the focus outline live in `styles/_theme.scss`.

From the project directory, use Node.js 20.19 or newer and npm to install the locked Dart Sass development dependency and compile both stylesheets.

```powershell
npm.cmd ci
npm.cmd run build:css
```

Use `npm.cmd run watch:css` during development to rebuild automatically. On macOS and Linux, use `npm` in place of `npm.cmd` in these commands. Include `static/css/accounts.css` and `static/css/modules.css` with their SCSS changes. Django serves these generated files at the existing paths, so running the app requires only the Python setup above.

The upstream Bootstrap 5.3.3 stylesheet and JavaScript bundle, and Bootstrap Icons 1.11.3 stylesheet and fonts, are distributed with their MIT notices in [`static/vendor/`](static/vendor/). The Bootstrap directory also includes the notice for Popper 2.11.8. The SCSS build compiles MedConnect’s styles independently of these files.

## Live updates

Open messaging threads receive new messages over Server-Sent Events. The
appointment request queue, cabinet agenda, and patient appointment list listen
for appointment changes and refresh automatically. The streams use Django's
`StreamingHttpResponse` and poll SQLite once per second; no message broker or
additional package is required.

Because SSE connections stay open, production deployments should use a server configuration that supports streaming responses and enough concurrent connections.

## Security boundary

Django superuser status is not authorization to access private medical records or messages. Future clinical modules must enforce their own explicit role and object-level permissions independently of `is_superuser`.

The original Product Backlog remains available in `MedConnect_Product_Backlog.pdf` and `docs/BACKLOG.md`.
