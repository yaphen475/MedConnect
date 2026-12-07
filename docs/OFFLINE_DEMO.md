# Windows offline demonstration

Run the demo from a dedicated MedConnect checkout with its own `db.sqlite3`. Use fictitious accounts, appointment notes, reports, prescriptions, and messages throughout the rehearsal. Use a fresh checkout for a repeatable empty database. Resetting the demo accounts in an existing checkout preserves the records already in that database. The shipped settings are for loopback development use.

## Prepare while online

Install Python 3.10 or later, Node.js 20.19 or later for the SCSS build, and a browser. Open PowerShell in the MedConnect directory containing `manage.py` and run the following.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd ci
npm.cmd run build:css
```

MedConnect ships Bootstrap 5.3.3, the Bootstrap bundle with Popper 2.11.8, and Bootstrap Icons 1.11.3 with both icon font formats. Django serves these files from `static/vendor`. The SCSS build compiles only the application’s styles. Keep the upstream license notices with the distributed files. [Bootstrap release](https://github.com/twbs/bootstrap/releases/tag/v5.3.3) · [Bootstrap Icons release](https://github.com/twbs/icons/releases/tag/v1.11.3) · [Popper release](https://github.com/popperjs/popper-core/releases/tag/v2.11.8)

For local RAG, install Ollama manually while online. Use an Ollama release that supports the `:local` model source, such as v0.40.21. Open a new PowerShell terminal after installation. If the Ollama tray app is running, quit it before starting your own server. In the first terminal, start the loopback server and keep the terminal open. [Ollama for Windows](https://docs.ollama.com/windows) · [Local-only configuration](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features)

```powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
$env:OLLAMA_NO_CLOUD = "1"
ollama serve
```

In a second terminal, pull the model once while online and verify that the tag is installed. The model weights live in Ollama’s model directory outside the repository. [Qwen2.5 model tags](https://ollama.com/library/qwen2.5/tags)

```powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
ollama pull qwen2.5:1.5b
ollama list
```

## Prepare or reset the demo accounts

Run these commands from the dedicated MedConnect checkout. The seed command creates or resets `admin_demo`, `doctor_demo`, `secretary_demo`, and `patient_demo`. It sets their roles, activates the accounts, and applies the password you enter. Choose a new password reserved for this demo.

```powershell
.\.venv\Scripts\python.exe manage.py migrate
if ($LASTEXITCODE -ne 0) { throw "Database migration failed." }
$demoPassword = Read-Host "Demo account password" -AsSecureString
try {
    $env:MEDCONNECT_DEMO_PASSWORD = [System.Net.NetworkCredential]::new('', $demoPassword).Password
    .\.venv\Scripts\python.exe manage.py seed_demo_users
    if ($LASTEXITCODE -ne 0) { throw "Demo account setup failed." }
} finally {
    Remove-Item Env:\MEDCONNECT_DEMO_PASSWORD -ErrorAction SilentlyContinue
    $demoPassword.Dispose()
}
```

## Start the offline session

Disconnect Wi-Fi and Ethernet after the preparation above. Keep the browser and both services on the same PC. To use the local model, run `ollama serve` with the loopback settings above if it is stopped. Check that the installed tag is present, then start Django in a separate terminal. Allow time for the first CPU inference.

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" |
    Select-Object -ExpandProperty models | Select-Object -ExpandProperty name
$env:MEDCONNECT_RAG_ENABLED = "1"
$env:MEDCONNECT_OLLAMA_ENDPOINT = "http://127.0.0.1:11434"
$env:MEDCONNECT_OLLAMA_MODEL = "qwen2.5:1.5b"
$env:MEDCONNECT_OLLAMA_TIMEOUT = "60"
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --noreload
```

For documentary FAQ mode, stop Django with `Ctrl+C`, then restart it with generation disabled. This mode works with Ollama stopped.

```powershell
$env:MEDCONNECT_RAG_ENABLED = "0"
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --noreload
```

## Open four independent browser sessions

This example opens four Microsoft Edge profiles with separate authentication cookies. Each run creates new profile directories in the temporary folder. Sign in with the username printed for each window and the password entered during setup. Keep the profile windows separate during the demo.

```powershell
$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
if (-not (Test-Path -LiteralPath $edge)) { throw "Set `$edge to the installed msedge.exe path." }
$profileRoot = Join-Path $env:TEMP ("MedConnect-demo-" + [guid]::NewGuid().ToString("N"))
foreach ($username in @("patient_demo", "secretary_demo", "doctor_demo", "admin_demo")) {
    $profile = Join-Path $profileRoot $username
    Write-Host "Sign in as $username"
    Start-Process -FilePath $edge -ArgumentList @(
        "--user-data-dir=`"$profile`"", "--no-first-run", "--no-default-browser-check",
        "http://127.0.0.1:8000/login/"
    )
}
```

## Rehearse the four-role workflow

Follow the [French presentation guide](DEMO_FR.md) for role-by-role actions and expected results. MedConnect creates the linked patient file on the first successful appointment request if the account has none. To start with fictional visits, records, prescriptions, and conversations already in place, use the [populated demo dataset](#populate-the-demo-database). Keep the two participating windows visible side by side when demonstrating live updates. A hidden tab resumes its stream when it becomes visible again.

- Reload representative pages in clean browser profiles after disconnecting. Check that application assets and event streams use `127.0.0.1:8000`. At a mobile width, open the navigation from the keyboard and dismiss it with Escape.
- With the local model enabled, ask an opening-hours question on the presentation machine before the demo. Check the **Generated locally** label and the opening-hours citation. Stop Ollama and repeat the question to check the labeled documentary fallback. Restart Ollama for local inference or switch Django to FAQ mode before presenting.
- Use the [validation commands](../README.md#validate-the-delivery) to check Django, run the tests, detect pending migrations and build the styles.

## Populate the demo database

Use a fresh development database for the clinical dataset. Run `migrate`, then set the private demo password for this PowerShell process. The command creates missing logins, preserves passwords already present, and adds records for the four standard roles plus `patient_avery_demo`, `patient_morgan_demo` and `patient_lucas_demo`. These patient accounts let you compare appointments, documents and conversations without sharing access. On an existing database, the command adds records and preserves unrelated data. To replace an old database, stop Django, verify a backup outside the repository, and validate the clean database before switching it in.

```powershell
.\.venv\Scripts\python.exe manage.py migrate
if ($LASTEXITCODE -ne 0) { throw "Database migration failed." }
$demoPassword = Read-Host "Password for new demo accounts" -AsSecureString
try {
    $env:MEDCONNECT_DEMO_PASSWORD = [System.Net.NetworkCredential]::new('', $demoPassword).Password
    .\.venv\Scripts\python.exe manage.py seed_demo_data
    if ($LASTEXITCODE -ne 0) { throw "Demo data setup failed." }
} finally {
    Remove-Item Env:\MEDCONNECT_DEMO_PASSWORD -ErrorAction SilentlyContinue
    $demoPassword.Dispose()
}
```

On an empty database, the dataset includes 24 patient profiles, 52 appointments, 20 reports, 15 prescriptions and 63 messages in nine conversations. Appointment dates are relative to the first seed date. Related reports, prescriptions and conversations retain their chronology on subsequent runs. For a presentation that needs fresh upcoming dates, seed a newly migrated database. On a weekend, bookings for the current schedule use the next open day.

For a complete clinical example, use `patient_demo` to view Emma Laurent’s seasonal allergy follow-up. Her previous consultation, saline item and doctor conversation correspond to the same clinical episode. Prescription items contain no doses or administration instructions. Patient contact details use fictional email domains and a French telephone block reserved for fiction. [Arcep numbering plan](https://www.arcep.fr/uploads/tx_gsavis/22-1583.pdf?v=1678698700#page=83)

## Stop the demo

Log out in each profile and close the four browser windows. Press `Ctrl+C` in the Django terminal and in the terminal running `ollama serve`. If you ran Ollama through its tray app instead, select **Quit** from the tray menu. In the corresponding PowerShell terminals, remove the demo-specific environment overrides if you plan to continue using those terminals.

```powershell
Remove-Item Env:\MEDCONNECT_RAG_ENABLED, Env:\MEDCONNECT_OLLAMA_ENDPOINT, Env:\MEDCONNECT_OLLAMA_MODEL, Env:\MEDCONNECT_OLLAMA_TIMEOUT, Env:\OLLAMA_HOST, Env:\OLLAMA_NO_CLOUD -ErrorAction SilentlyContinue
```
