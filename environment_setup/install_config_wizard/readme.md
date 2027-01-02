# Enterprise Scale AI Factory

For new setups, [download](#download) the AI Factory Configuration Wizard for
Windows, Linux or macOS and follow the
[new-first end-to-end setup guide](../../documentation/v2/20-29/24-end-2-end-setup.md).
The wizard includes configuration and an embedded API. New multi-factory
configurations use an **Azure Factory register**; existing single-`aifactory`
repositories remain supported without automatic migration.

The **AI Factory Configuration Wizard** is a guided, form-based desktop tool that simplifies the initial setup of an Enterprise Scale AI Factory. Instead of manually editing configuration files, the wizard walks you through every required parameter, validates your inputs in real time, and generates a correctly populated `.env.template` (GitHub Actions) or `variables.yaml` (Azure DevOps) file — ready to be used directly in your CI/CD pipeline.

![AI Factory Configuration Wizard](images/aifactory-config-wizard-01.png)

## Why use the Wizard?

- **Reduces misconfiguration risk** — mandatory fields are marked and validated before the file is generated
- **Speeds up first-time setup** — no need to read through a large configuration file to find what to change
- **ITSM-friendly** — core teams can generate the correct configuration directly from a service ticket and trigger the pipeline on behalf of the requesting team. Or get the "initial full configuration", where the ITSM tickets only contain the *project specifics* such as *which resources a team wants to order* e.g. have enabled=true (checkboxes in Wizard)

<a id="download"></a>

## Download

The archives below contain the Tkinter wizard and embedded API for Windows
x86-64, Linux x86-64 and macOS Apple Silicon (arm64). They are committed in the
`windows`, `linux` and `macos` folders beside this readme. The macOS archive is
not an Intel/universal build. Windows is built with every release; Linux and
macOS are rebuilt monthly, so each row names its own version.
[SHA256SUMS.txt](SHA256SUMS.txt) and
[release-manifest.json](release-manifest.json) give each archive's version,
source commit, the accelerator commit the wizard pins, architecture and build
provenance.
Access to the private API source repository is not required.

| Platform | File | Package |
|---|---|---|
| Windows x64 | [aifactory-config-windows.zip](https://github.com/jostrm/azure-enterprise-scale-ml/raw/refs/heads/main/environment_setup/install_config_wizard/windows/aifactory-config-windows.zip) | v0.47.109, complete executable and `_internal` folder |
| Linux x86-64 | [aifactory-config-linux.tar.gz](https://github.com/jostrm/azure-enterprise-scale-ml/raw/refs/heads/main/environment_setup/install_config_wizard/linux/aifactory-config-linux.tar.gz) | v0.47.36, self-contained executable |
| macOS arm64 | [aifactory-config-macos.tar.gz](https://github.com/jostrm/azure-enterprise-scale-ml/raw/refs/heads/main/environment_setup/install_config_wizard/macos/aifactory-config-macos.tar.gz) | v0.47.36, self-contained executable |

Compare a download with `Get-FileHash .\aifactory-config-windows.zip -Algorithm SHA256`
(Windows) or `shasum -a 256 <archive>` (macOS/Linux) against `SHA256SUMS.txt`.

### ⚠️ Security warning on first run

The app is not yet signed with a commercial certificate. Your OS may show a
warning the first time you run it. Verify the download and follow your
organization's software approval policy; do not disable endpoint protection.

**Windows — "Windows protected your PC" (SmartScreen)**
If the application is blocked, obtain approval through your organization's
normal process before running it.

**Windows — Microsoft Defender quarantines `aifactory-config.exe`**
Because the app isn't code-signed yet, Defender can flag the executable (for example as
`Trojan:Win32/Bearfoos.B!ml`, a machine-learning detection) and stop it, also while it runs the
Factory API in the middle of a job. With your organization's approval, exclude only this one file.
Open PowerShell with **Run as administrator** under your own Windows account and run (change the
path if you extracted the package somewhere else):

```powershell
Add-MpPreference -ExclusionPath "$HOME\aifactory-config\aifactory-config\aifactory-config.exe"
Get-MpPreference | Select-Object ExclusionPath
```

The second line must list the file. Then restore it in **Windows Security** > **Virus & threat
protection** > **Protection history** (or extract the package again). The exclusion is by path, so
it keeps working after you update the package in the same folder. Don't turn Defender off or
exclude whole folders. If the command is refused or the exclusion disappears later, your
organization manages Defender: ask your IT team for the exclusion.

**macOS — "cannot be opened because it is from an unidentified developer"**
1. Right-click (or Control-click) the app
2. Select **Open**
3. Click **Open** in the dialog

**Linux** — no warning expected; you may need to make the file executable:
```bash
chmod +x aifactory-config
./aifactory-config
```
## Documentation

[Quickstart Documentation](https://jostrm.github.io/azure-enterprise-scale-ml/)
- Full parameter reference: [https://jostrm.github.io/azure-enterprise-scale-ml/parameters/](https://jostrm.github.io/)
- Recommended for all that wants to setup an AI Factory: Core team or project team.

[Full Documentation](../../documentation/readme.md) 
- All AI Factory concepts ( not full parameter reference)
- Recommended only for advanced core team.

# Prerequisites — AIFactory Config Wizard

The wizard is distributed as a **self-contained executable** built with PyInstaller.  
In most cases you do **not** need Python installed — just download, extract, and run.

---

## Windows

| Requirement | Details |
|-------------|---------|
| **OS** | Windows 10 (1903+) or Windows 11 |
| **Architecture** | x86-64 (64-bit). ARM devices running Windows 11 also work via x64 emulation. |
| **Visual C++ Runtime** | Usually pre-installed. If the app fails to start, install [Microsoft Visual C++ Redistributable](https://aka.ms/vs/17/release/vc_redist.x64.exe). |
| **Python** | **Not required.** Python is bundled inside the `.exe`. |

### Run
1. Download [`aifactory-config-windows.zip`](https://github.com/jostrm/azure-enterprise-scale-ml/raw/refs/heads/main/environment_setup/install_config_wizard/windows/aifactory-config-windows.zip).
2. Extract the archive (right-click → *Extract All…*).
3. Open the extracted `aifactory-config` folder and double-click **`aifactory-config.exe`**.
   Keep the `_internal` folder beside it; copying only the executable will not work.

> **Windows SmartScreen warning?** The binary is unsigned. Use your organization's
> approval process rather than changing Windows security settings.

### Windows CLI tutorial: start the packaged API

The packaged wizard includes its Python runtime and API. A private backend source
checkout is **not** required. The separate CLI needs Python and PowerShell 7.3+.

1. Open **Quick setup > Start API host**.
2. Enter a private API key in the masked authentication dialog, unless you already
   supplied `AIFACTORY_API_KEY` to the wizard process.
3. Copy the **actual API host URL** from the success dialog or status bar. Keep the
   wizard open. Configure the CLI with that URL and the same private key.
4. Run the CLI's `health`, `doctor`, and authenticated `catalog list` commands
   before preparing a configuration. Stop if a compatibility or authorization
   check fails; do not fall back to another running API.

This release defaults to `http://127.0.0.1:8765` and supports `--api-port`.
To select an available loopback port, launch the extracted wizard from PowerShell
before opening **Quick setup > Start API host**:

```powershell
.\aifactory-config.exe --api-port 0
```

Use `--api-port 18765` to request a specific port instead. Always copy the actual
URL shown after startup. If the requested port is unavailable, stop this setup
and choose another port; do not connect the CLI to an unverified API.

Set `AIFACTORY_API_URL` in the CLI's PowerShell session to the URL displayed by
this wizard. Never put API keys in source files, screenshots, recordings,
receipts, or Git. CLI compatibility must be checked against this exact release;
the previous custom Windows package's workflow results do not apply.

### Quickstart: the six scenarios with ESAF, one call each

From v0.47.100 the packaged API serves the ESAF routes: each AI Factory scenario is one call, and the API
prepares, checks and confirms every review for you. With the API started from **Quick setup > Start API host**
(above), connect the Python SDK once from a PowerShell window in the root of this repository:

```powershell
python -m pip install -e .\environment_setup\azurefactory-cli
$env:AIFACTORY_API_URL = 'http://127.0.0.1:8765'
$env:AIFACTORY_API_KEY = Read-Host 'API key you entered in the wizard'
$env:ESAF_FOLDER = (Resolve-Path (Read-Host 'Your azurefactory folder')).Path
python -c "from azurefactory import esaf; s = esaf.connect(); print([f['key'] for f in s.client.catalog_list(s.folder)['factories']])"
```

Use the URL the wizard shows if it differs from the default. The last line only reads: it prints the folder's
factories. Then each scenario is one call, and **each call changes Azure**:

```python
from azurefactory import esaf

esaf.init_factory()                                      # 1 Init AI Factory (the folder's saved draft)
esaf.add_scale_set("002", "dev", cidr="10.141.0.0/16")   # 2 Add a scale set (its VNet range)
esaf.upsert_project("002", "dev")                        # 3 Add or update a project
esaf.delete_project("002", "dev")                        # 4 Delete a project
esaf.delete_scale_set("002", "dev")                      # 5 Delete a scale set
esaf.delete_factory()                                    # 6 Delete the AI Factory
```

From v0.47.101, `init-factory` also takes the first scale set's settings and project 001's settings in the
same call, for example your own VNet or subnets and the service switches: one file,
`azurefactory esaf init-factory --request-json create-factory.json`. See
[Quickstart: Create your AI Factory](../../documentation/v2/quickstarts/02-create-factory.md#describe-your-factory).

From v0.47.102, the wizard's **ON/OFF: App & Integration** page has an **AI Gateway** group for the APIM and
Kong gateway variables (`ENABLE_APIM`, `ENABLE_KONG`, `apimGateway*`, `kongGateway*`). The packaged API accepts
the same variables as settings.

From v0.47.103, the packaged API has the project-team routes: use cases, My project and
`POST /api/v1/esaf/export-allowed-projects`, which returns a validated read-only configuration bundle for a
project team. The wizard explains what is relevant or blocked and why, and shows example text in empty fields.

From v0.47.104, creating a Factory no longer stops on a hash or pin difference: when a published accelerator
helper, the submodule pin or the `release/v1.25` branch head differs from the one the app was reviewed against,
the wizard and the API log a warning and run the published code. v0.47.101 to v0.47.103 refused to create a
Factory from the `release/v1.25` head; use v0.47.104 or later.

From v0.47.105, the wizard's own API host no longer fails when its port is taken (for example 8765 held by
another wizard or API host): a **Choose other port** dialog takes another port, `0` for any free port, or Cancel.
The packaged Factory API is the same as in v0.47.104.

From v0.47.106, the packaged API has the iac switch: `azurefactory esaf init-factory --iac terraform` deploys the
scale set's common part with Terraform through GitHub Actions (`infra-common-terraform.yml`, accelerator
`release/v1.26` or later); Bicep stays the default. It also has the API-2-Pipelines project route for Azure DevOps
and GitHub Enterprise repositories (`github_repository` = `[HOST/]OWNER/REPO`).

From v0.47.107, `aifactory-config.exe --api-host --port 8765` starts the Factory API without a window and without
redirected output; v0.47.106 and older showed an "Unable to configure formatter 'default'" error instead. See
[Quickstart 01, Option C](../../documentation/v2/quickstarts/01-install-esaf.md#start-the-factory-api).

From v0.47.109, logging is part of the factory settings: how long logs are kept (7 to 730 days), a central hub Log
Analytics workspace, and which services send diagnostic logs. New configurations also send Azure OpenAI and Document
Intelligence logs; saved configurations keep their values. `POST /api/v1/esaf/update-logging` changes the logging of a
factory or project that already exists, without a full deployment. See
[Logging and diagnostic settings](../aifactory/bicep/modules/diagnostics/readme.md).

Every parameter, jobs, errors and the CLI equivalents (`azurefactory esaf ...`) are in the
[ESAF usage guide](../azurefactory-cli/docs/esaf/readme.md).

---

## macOS

| Requirement | Details |
|-------------|---------|
| **OS** | macOS 12 Monterey or later recommended (macOS 11 Big Sur minimum). |
| **Architecture** | Apple Silicon (arm64). This release does not include an Intel (x86-64) or universal macOS binary. |
| **Python** | **Not required.** Python is bundled inside the binary. |
| **Tkinter** | Bundled via PyInstaller. No separate install needed. |

### Run
```bash
# 1. Extract the archive downloaded from the Download table
tar -xzf aifactory-config-macos.tar.gz

# 2. Allow execution
chmod +x aifactory-config

# 3. Launch
./aifactory-config
```

> **Gatekeeper warning?**  macOS may block the binary because it is not notarized.  
> Run once from Terminal:  
> ```bash
> xattr -d com.apple.quarantine ./aifactory-config
> ```  
> Then launch normally.

---

## Linux

| Requirement | Details |
|-------------|---------|
| **OS** | Any modern x86-64 Linux distribution (Ubuntu 22.04 LTS or later recommended). |
| **Architecture** | x86-64 (64-bit). |
| **Python** | **Not required.** Python is bundled inside the binary. |
| **Tkinter / Tcl/Tk system libs** | The runtime Tk shared libraries must be present on the host. Install with: |

```bash
# Debian / Ubuntu
sudo apt-get install -y python3-tk

# Fedora / RHEL / CentOS
sudo dnf install -y python3-tkinter

# Arch Linux
sudo pacman -S tk
```

### Run
```bash
# 1. Extract the archive downloaded from the Download table
tar -xzf aifactory-config-linux.tar.gz

# 2. Allow execution
chmod +x aifactory-config

# 3. Launch (requires a desktop environment / display)
./aifactory-config
```

> Running on a headless server without a display? Set `DISPLAY` or use a virtual framebuffer (`Xvfb`), though the wizard is designed for interactive desktop use.

---

# HOW TO

These guides assume the following starting point:

- **Role**: Developer who has cloned the repository and activated the `azure-enterprise-scale-ml` submodule, per the [Update AI Factory](../../documentation/v2/20-29/26-update-AIFactory.md) instructions.
- **Software installed on your laptop**:
  - Bash terminal
  - Azure CLI
  - GitHub CLI
  - Python
- **Prerequisites**: see [Prerequisites — AIFactory Config Wizard](#prerequisites--aifactory-config-wizard) above.

---

## HOW TO: Set it up the first time (import settings)

This is for the **first person** in your team to configure the AI Factory. You import a ready-made `.env` file so you don't have to set ~100 parameters by hand.

**1) Download the wizard and run it**

- Download for your platform from the [Download](#download) table and run it.
- Your OS may warn you the first time you run an unsigned app — this is expected. See [Security warning on first run](#-security-warning-on-first-run) for how to allow it on Windows / macOS / Linux.

**2) Import settings (page 2 of the wizard)**

On the **2nd page** of the Configuration Wizard, you can **Import** settings from an `.env` file. This avoids manually setting the many enterprise-wide parameters that only need to be set once.

- Click **IMPORT** and select your `.env` file to load the settings.
- If the settings are already present, someone else has already done this step — you can skip to [HOW TO: Add a project](#how-to-add-a-project-2ndnth-person).

**3) Save the state and the `.env`**

- **Save State** — saves all AI Factory projects and scalesets locally and under the wizard's metadata folder in Git (so the whole team can fetch the correct state).
- **Save `.env`** (or **Save Variables.yaml** for Azure DevOps) — overwrites the actual file at the repository root that the pipeline uses as its basis.

**4) Apply the configuration (back in VS Code)**

You will see the edited `.env` file at the repository **root**. This file is used to update the GitHub Actions variables/secrets in GitHub. Run the bootstrap script at the root that starts with `10-`:

```bash
bash 10-GH-create-or-update-github-variables.sh
```

> For Azure DevOps, use the generated `variables.yaml` instead of the `.env` file.

---

## HOW TO: Add a project (2nd/Nth person)

Use this when the first-time setup has already been done by someone else (settings already imported), and you want to add a new project.

**1) Download the wizard and run it** (see [Download](#download)).

**2) Create a NEW project**

The easiest way is to clone an existing project:

1. Go to **page 9**, where you see the current project number (for example `003`).
2. Change the project number from `003` to `004`.
3. **Save State** and **Save `.env`**.

Done — you now have an identical project `004`, copied from project `003`. You can then edit project `004` to enable/disable whichever services it should have, if different from `003`.

- **Save State** saves the projects and scalesets locally and under the wizard's metadata folder in Git.
- **Save `.env`** (or **Save Variables.yaml** for Azure DevOps) overwrites the actual file used as the basis for your pipeline execution.

**3) Apply the configuration (back in VS Code)**

```bash
bash 10-GH-create-or-update-github-variables.sh
```

### Where is the project state stored? (two options)

The wizard always keeps state **locally** and in **Git**. You can choose how to organize that state in Git:

**Option 1 — One main branch (recommended for teams)**

- All AI Factory projects are saved as metadata (with their states) and checked into your Git repository on a single main branch.
- Every user fetches the correct, shared state from that branch.
- Best when the core team or a single source of truth manages all project settings centrally.

**Option 2 — One branch per project setting**

- In addition to the local and Git wizard state, you can create a **branch per project setting** that you manage on your own.
- Useful when individual teams or owners want to manage and review their own project's settings in isolation (for example via pull requests) before merging.

---

## HOW TO: Add a Scaleset

A scaleset (compute scale set) is managed as part of the wizard state, alongside projects.

**1) Download the wizard and run it** (see [Download](#download)).

**2) Add the scaleset in the wizard**

- Open the scaleset configuration in the wizard and add/edit the scaleset for the relevant project.
- **Save State** — saves the projects **and** scalesets locally and under the wizard's metadata folder in Git.
- **Save `.env`** (or **Save Variables.yaml** for Azure DevOps) — overwrites the actual file used as the basis for your pipeline execution.

**3) Apply the configuration (back in VS Code)**

```bash
bash 10-GH-create-or-update-github-variables.sh
```

> **TODO** — detailed scaleset wizard screenshots and field-by-field guidance to be added.

---
