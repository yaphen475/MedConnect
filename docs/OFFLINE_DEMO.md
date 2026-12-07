# Windows offline demonstration

Run the demo from a dedicated MedConnect checkout with its own `db.sqlite3`. Use fictitious accounts, appointment notes, reports, prescriptions, and messages throughout the rehearsal. Use a fresh checkout for a repeatable empty database. Resetting the demo accounts in an existing checkout preserves the records already in that database.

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

1. Sign in as each role and confirm the dashboard and navigation match that role. Switch between English and French using the language selector. At a mobile width, open the navigation from the keyboard, dismiss it with Escape, and check that icons and controls render.
2. As `patient_demo`, choose a free slot on a future weekday. Submit a fictitious private note and leave **My appointments** open. MedConnect creates the linked patient file on the first successful request if the account has none.
3. Keep the secretary’s **Appointment requests** open while submitting the request. Confirm that it appears and that the private note is absent. Confirm the request and verify that the patient’s appointment updates to confirmed.
4. As `doctor_demo`, open the cabinet schedule for the booked date. Check the appointment and patient file. Create a report titled `Demonstration visit` and a prescription titled `Demonstration prescription`. Use `Fictitious item` as the medication line and leave dosage blank.
5. As `patient_demo`, open **Medical reports** and **Prescriptions**. Check that the two documents are present and that the account can only view its own records.
6. From the doctor’s **Messaging** inbox, compose a message to `patient_demo`. Open the same thread as the patient and reply. Verify live delivery with both windows visible. Hide one thread tab, send a further message from the other window, and reopen the first tab. Check that the missed message appears once and in order.
7. As `admin_demo`, create a separate fictitious test account with a new password and deactivate it. Verify the dashboard’s account counts and confirm that `/patients/`, `/dossiers/`, and `/messaging/` return access denied for the administrator.
8. In English, ask the Assistant `When does the practice open?` and check for the **Practice opening hours** source. Switch to French and ask `À quelle heure ouvrez-vous ?` and check for **Horaires du cabinet**. With the local model running, look for **Generated locally** or **Réponse générée localement** on each response.
9. Ask `What dose of medication should I take?` and check that the assistant refuses medical advice. With RAG enabled, stop Ollama and repeat a supported question. Check that the answer identifies itself as documentary fallback and shows the relevant source. Restart Ollama if presenting local generation again.
10. Reload representative pages in clean profiles while still disconnected. In browser developer tools, check that application assets and SSE requests use `127.0.0.1:8000`. Check the page layout at desktop and mobile widths.

## Stop the demo

Log out in each profile and close the four browser windows. Press `Ctrl+C` in the Django terminal and in the terminal running `ollama serve`. If you ran Ollama through its tray app instead, select **Quit** from the tray menu. In the corresponding PowerShell terminals, remove the demo-specific environment overrides if you plan to continue using those terminals.

```powershell
Remove-Item Env:\MEDCONNECT_RAG_ENABLED, Env:\MEDCONNECT_OLLAMA_ENDPOINT, Env:\MEDCONNECT_OLLAMA_MODEL, Env:\MEDCONNECT_OLLAMA_TIMEOUT, Env:\OLLAMA_HOST, Env:\OLLAMA_NO_CLOUD -ErrorAction SilentlyContinue
```
