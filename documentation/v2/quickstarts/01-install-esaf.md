[Docs](../README.md) › [Setup docs](README.md)

# Quickstart: Install the ESAF tools

In this quickstart, you install one ESAF tool, start the Factory API and check that they connect. The
**Factory API** is the one service that every tool calls. It ships inside the app, so you don't install it
separately.

> [!TIP]
> **Run it guided.** The **ESAF Tutorial Guide** types each command for you and checks every step: it also
> starts its own Factory API. Open an **ESAF** tutorial and the track **Scenarios 1-3**.
> [Download the ESAF Tutorial Guide](../../../environment_setup/install_tutorial_guide/README.md).
> It's a private preview: ask [Joakim Åström on LinkedIn](https://www.linkedin.com/in/joakimastrom/) for a
> preview code.

<a href="../10-19/10-factory-onion-architecture-v2.md">
<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="../10-19/images/10-factory-onion-architecture-v2.png">
  <img src="../10-19/images/10-factory-onion-architecture-v2.gif" width="560" loading="lazy" alt="Diagram that shows the app, CLI, Python SDK and REST as clients of the same Factory API.">
</picture>
</a>

Every tool is an L1 client of the same Factory API, so the result is the same whichever you pick. See the
[onion architecture](../10-19/10-factory-onion-architecture-v2.md).

## Prerequisites

- **Windows x64:** [Git for Windows](https://git-scm.com/downloads/win), which includes Git Bash. For the
  CLI (PowerShell) tab, also
  [PowerShell](https://learn.microsoft.com/powershell/scripting/install/installing-powershell-on-windows) 7.3
  or later.
- **Linux or macOS:** Git and Bash. Use the CLI (bash), Python SDK or REST tab. The one-call scenarios need
  the app package v0.47.100 or later. Check the
  [download table](../../../environment_setup/install_config_wizard/readme.md#download): a Linux or macOS
  package older than that starts the API, but it doesn't have the one-call scenarios yet.
- [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) and
  [Python](https://www.python.org/downloads/) 3.10 or later.
- A Git repository for your Factory's configuration, in GitHub or Azure DevOps. This is your **consumer
  repository**.

## Start the Factory API

<details>
<summary><b>Option A) Windows - Start via ESAF Tutorial Guide (Windows app only)</b></summary>
 
1. Download the [ESAF Tutorial Guide](../../../environment_setup/install_tutorial_guide/README.md)
2. From within the app, click "Start API". Wait until the pill shows **Running** with a port number.

![ESAF Tutorial Guide](../20-29/images/esaf-tutorial-app-start-api.png)
3. The **API started** dialog shows the auto-generated API key. Select **Copy key** if you need it in another
   tool, then **Close**.

The guide's API uses a new port every time it starts, so you don't type the address or the key yourself: under
[Connect your tool](#connect-your-tool), the guide's **Type connection** button types both into PowerShell for you, in one line.
Keep the guide open. The API stops when you close it.

</details>

<details>
<summary><b>Option B) Mac & Linux - Start via ESAF Wizard App (Windows, Mac OS, Linux)</b></summary>

The Factory API ships inside the **AIFactory Config Wizard**, a desktop app for Windows, Linux and macOS.

1. Download the [AIFactory Config Wizard](../../../environment_setup/install_config_wizard/readme.md#download)
   for your system.
2. Extract the archive. On Windows, keep the `_internal` folder beside `aifactory-config.exe`.
3. Open the app. On Windows, that's `aifactory-config.exe`. For the other systems, see
   [macOS](../../../environment_setup/install_config_wizard/readme.md#macos) and
   [Linux](../../../environment_setup/install_config_wizard/readme.md#linux).
4. In the left menu, select **Quick setup**, then **Start API host**. Do this before you open any other
   window in the app, so that you choose the key.
   ![ESAF Tutorial Guide](../20-29/images/esaf-wizard-tkinter-start-api.png)
5. In the **API Host Authentication** dialog, enter a private API key. You choose it. remember it for the
   next steps.
6. Copy the API address from the **API Host Started** dialog. The default is `http://127.0.0.1:8765`. The
   status bar shows it too.

Keep the app open. The API stops when you close it.

</details>

<details>
<summary><b>Option C) Windows - Start from the command line (no app window)</b></summary>

The Windows package of the AIFactory Config Wizard also runs the Factory API on its own, without a window. You need
v0.47.107 or later. Run these lines in the PowerShell window you use for the next steps.

1. Download and extract the package:

   ```powershell
   Invoke-WebRequest 'https://github.com/jostrm/azure-enterprise-scale-ml/raw/refs/heads/main/environment_setup/install_config_wizard/windows/aifactory-config-windows.zip' -OutFile "$HOME\Downloads\aifactory-config-windows.zip"
   Expand-Archive "$HOME\Downloads\aifactory-config-windows.zip" "$HOME\aifactory-config" -Force
   ```

2. Start the API with a new random key. The key stays in `$env:AIFACTORY_API_KEY` in this window; it is never shown:

   ```powershell
   $env:AIFACTORY_API_KEY = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
   $api = Start-Process "$HOME\aifactory-config\aifactory-config\aifactory-config.exe" -ArgumentList '--api-host', '--port', '8765' -PassThru
   foreach ($i in 1..30) { try { Invoke-RestMethod http://127.0.0.1:8765/health; break } catch { Start-Sleep 1 } }
   ```

   The API answers on `http://127.0.0.1:8765` and only on this computer. Keep this PowerShell window open: it holds
   the key. To stop the API, run `Stop-Process -Id $api.Id`.

3. **If Microsoft Defender quarantines the API:** the preview build isn't code-signed yet, so Defender can flag
   `aifactory-config.exe` (for example as `Trojan:Win32/Bearfoos.B!ml`, a machine-learning detection) and stop it,
   sometimes in the middle of a job. With your organization's approval, exclude only this one file. Open PowerShell
   with **Run as administrator** under your own Windows account and run:

   ```powershell
   Add-MpPreference -ExclusionPath "$HOME\aifactory-config\aifactory-config\aifactory-config.exe"
   Get-MpPreference | Select-Object ExclusionPath
   ```

   The second line must list the file. Then restore it in **Windows Security** > **Virus & threat protection** >
   **Protection history** (or extract the package again) and start the API again. The exclusion is by path, so it
   keeps working after you update the package in the same folder. Don't turn Defender off or exclude whole folders.
   If the command is refused or the exclusion disappears later, your organization manages Defender: ask your IT
   team for the exclusion.

</details>

## Create your Factory folder

Your Factory's configuration lives in an `azurefactory` folder in your consumer repository.

1. Open Bash in the root of your consumer repository. On Windows, that's Git Bash.
2. Add this repository as a submodule and create the folder:

   ```bash
   git submodule add -b release/v1.25 https://github.com/jostrm/azure-enterprise-scale-ml
   bash ./azure-enterprise-scale-ml/01-start-v125-and-above.sh
   ```

Expected output, among other lines:

```text
Initialized empty register: C:\work\team-factory\azurefactory\register.json
```

The script creates `azurefactory\register.json` with no factories in it. It changes nothing in Azure. See
[folder structure](../reference/folder-structure.md).

## Connect your tool

Choose one tool. You can add the others later; they all use the same API address, key and folder.

<details markdown="1" data-factory-tool="App" open>
<summary>App</summary>

The App tabs use **Enterprise Scale AI Factory**, the ESAF desktop app for Windows 11. It starts its own
Factory API, so you can skip "Start the Factory API" above.

1. Install the app from its [download folder](../../../environment_setup/install_config_wizard/maui).
   You need version 1.0.24 or later.
2. Open **Enterprise Scale AI Factory** from Start.
3. On **Start Guide**, under **Consumer repository root**, select **Browse repository** and pick your
   consumer repository.

</details>
<!-- /factory-tool -->

<details markdown="1" data-factory-tool="CLI (PowerShell)">
<summary>CLI (PowerShell)</summary>

Open PowerShell in the root of your consumer repository.

1. Install the CLI:

   ```powershell
   python -m pip install .\azure-enterprise-scale-ml\environment_setup\azurefactory-cli
   ```

2. Connect to the Factory API:
   - **Option A, ESAF Tutorial Guide:** in the guide, select **Type connection**, then click this PowerShell
     window within 3 seconds. The guide types one line that sets `$env:AIFACTORY_API_URL` and
     `$env:AIFACTORY_API_KEY` for its API. Press **Enter**. The line includes the key, so don't share a screenshot of it.
   - **Option B, AIFactory Config Wizard:**

     ```powershell
     $env:AIFACTORY_API_URL = 'http://127.0.0.1:8765'
     $env:AIFACTORY_API_KEY = Read-Host 'API key you entered in the app'
     ```
   - **Option C, command line:** run the next lines in the same PowerShell window that started the API. The key is
     already set there; set only the address:

     ```powershell
     $env:AIFACTORY_API_URL = 'http://127.0.0.1:8765'
     ```

3. Point the CLI at your folder and check the connection:

   ```powershell
   $env:ESAF_FOLDER = (Resolve-Path .\azurefactory).Path
   azurefactory health
   ```

</details>
<!-- /factory-tool -->

<details markdown="1" data-factory-tool="CLI (bash)">
<summary>CLI (bash)</summary>

Open Bash in the root of your consumer repository. With the ESAF Tutorial Guide (option A), use the port that its
pill shows (**Running ... on port N**) instead of `8765`, and paste the key from its **Copy key** button.
  
```bash
python3 -m pip install ./azure-enterprise-scale-ml/environment_setup/azurefactory-cli
export AIFACTORY_API_URL='http://127.0.0.1:8765'
read -r -s -p 'API key you entered in the app: ' AIFACTORY_API_KEY && export AIFACTORY_API_KEY
export ESAF_FOLDER="$PWD/azurefactory"
azurefactory health
```

In Git Bash on Windows, the API needs a Windows path:
`export ESAF_FOLDER="$(cygpath -w "$PWD/azurefactory")"`.

</details>
<!-- /factory-tool -->

<details markdown="1" data-factory-tool="Python SDK">
<summary>Python SDK</summary>

Install the SDK and set the connection once. This is PowerShell; on Linux or macOS, use the three `export`
lines from the CLI (bash) tab instead. With the ESAF Tutorial Guide (option A), select **Type connection** in the
guide and click this PowerShell window instead of the `Read-Host` line: it also sets the API address.

```powershell
python -m pip install .\azure-enterprise-scale-ml\environment_setup\azurefactory-cli
$env:AIFACTORY_API_KEY = Read-Host 'API key you entered in the app'
$env:ESAF_FOLDER = (Resolve-Path .\azurefactory).Path
```

Then save this as `check_connection.py` and run it:

```python
from azurefactory import esaf

session = esaf.connect()  # reads ESAF_FOLDER, AIFACTORY_API_URL and AIFACTORY_API_KEY
catalog = session.client.catalog_list(session.folder)
print([factory["key"] for factory in catalog["factories"]])
```

</details>
<!-- /factory-tool -->

<details markdown="1" data-factory-tool="REST (curl)">
<summary>REST (curl)</summary>

Open Bash (on Windows: Git Bash). Health needs no key:

```bash
curl --silent --show-error --fail-with-body http://127.0.0.1:8765/health
```

List the scenario routes that the API serves:

```bash
curl --silent --show-error http://127.0.0.1:8765/openapi.json \
  | grep -o '"/api/v1/esaf/[^"]*"' | sort -u
```

Every other request needs your key in the `X-API-Key` header.

</details>
<!-- /factory-tool -->

## Verify the result

Your tool reaches the API, and your folder holds no factory yet.

| Tool | Expected output |
|---|---|
| App | The status light at the bottom shows **API connected**. |
| CLI, in either shell | `azurefactory health` prints `"status": "ok"`. |
| Python SDK | The script prints `[]`. |
| REST | The second command lists seven routes that start with `/api/v1/esaf/`. |

For example, the CLI prints:

```json
{
  "status": "ok",
  "version": "1.0.0"
}
```

If something goes wrong:

| Message | Fix |
|---|---|
| `AIFACTORY_API_KEY is required`, or HTTP 401 | Set the key again. It must match the key you entered in the app. |
| `The Factory API has no /api/v1/esaf routes` | Your app package is older than v0.47.100. Download the current package. On Linux and macOS, check the download table for a package with that version. |
| `Select an absolute local factory folder without traversal.` | Set `ESAF_FOLDER` with `Resolve-Path`, as shown. |
| `ModuleNotFoundError: azurefactory` | Run the `pip install` line again with the same `python`. |

## Next step

**Back:** [Setup docs](README.md)

**Next:** [Quickstart: Create your AI Factory](02-create-factory.md)

Related:

- [Settings](../reference/settings.md): the connection settings in one table.
- [The six scenarios](../reference/scenarios.md): what you can run now.
- [Guide 18](../10-19/18-cli-and-api-and-usage.md): try the tools against a local demo service first.
