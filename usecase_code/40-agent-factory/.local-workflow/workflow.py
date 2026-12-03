"""One dependency-free control plane shared by generated notebooks and PowerShell."""
from __future__ import annotations

import argparse
import ast
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import process_control


def load(entry_id):
    manifest = json.loads((Path(__file__).parent / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema") != 1:
        raise ValueError("Unsupported helper manifest. Restore the complete numbered template subtree.")
    entry = next((e for e in manifest["entries"] if e["id"] == entry_id), None)
    if entry is None:
        raise ValueError(f"Helper bundle lacks {entry_id}. Restore the complete numbered subtree from the same template version.")
    return entry


def python_path(root):
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def compatible(version, requested):
    pair = tuple(map(int, version.split(".")[:2]))
    for constraint in requested.split(","):
        match = re.fullmatch(r"(>=|<|==)?(\d+)\.(\d+)", constraint.strip())
        if not match:
            raise ValueError(f"Unsupported manifest Python requirement: {requested}")
        operator, major, minor = match.groups()
        bound = (int(major), int(minor))
        if not ({">=": pair >= bound, "<": pair < bound, "==": pair == bound,
                 None: pair == bound}[operator]):
            return False
    return True


def require_file(value, name):
    if not value:
        raise ValueError(f"{name} must name your reviewed existing local file; example placeholders are not configuration.")
    path = Path(value).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"{name} does not exist: {path}")
    return str(path)


def check(entry, root):
    missing = [p for p in entry["evidence"] if not (root / p).is_file()]
    print(f'{entry["title"]}: Python requirement {entry["python"]}; current {sys.version.split()[0]}')
    python_ready = compatible(sys.version.split()[0], entry["python"])
    if not python_ready:
        print("Python: NOT READY for Setup/runtime. Select the required interpreter with PythonExecutable or the notebook kernel selector.")
    print("Supported actions: " + ", ".join(entry["actions"]))
    print("Local .venv: " + ("present" if python_path(root).is_file() else "not created"))
    print("Tools (not invoked): " + ", ".join(f"{tool}={'present' if shutil.which(tool) else 'missing'}"
                                            for tool in ("git", "az", "pwsh")))
    if missing:
        raise ValueError("Incomplete consumer copy. Restore the complete numbered usecase subtree; missing: " + ", ".join(missing))
    print("Source entrypoints present. No installs, sign-in, network, process starts or configuration writes.")
    if entry["kind"] == "ml":
        print("Available scenarios: " + ", ".join(entry["scenarios"]))
        print(f"Run = offline {entry['engine']} rendering ({entry['pattern']}, {entry['mode']}); never executes a notebook.")
    return {"offline": True, "missing": missing, "python_compatible": python_ready}


def validate(entry, root, config=None, scenario=""):
    for relative in entry["evidence"]:
        path = root / relative
        if path.suffix == ".py" and path.is_file():
            ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    if entry["kind"] == "ml":
        name = scenario or next(iter(entry["scenarios"]), "")
        if name not in entry["scenarios"]:
            raise ValueError("Select a scenario listed for this leaf.")
        path = (root / entry["workspace"]).resolve() / "user-config/model/scenarios" / (name + ".json")
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("name") != name or value.get("task") != entry["task"]:
            raise ValueError("Scenario identity/task does not match the catalog leaf.")
        print(f"Scenario {name}: task={entry['task']}; dataset status={value.get('dataset', {}).get('status', 'configured')}.")
        print("Dataset approval is not inferred; no data was read or downloaded.")
    selected = Path(config).expanduser().resolve() if config else root / (entry.get("config") or "__not_configured__")
    if not selected.is_file():
        print("Configuration: not present. Set CONFIG_FILE/ConfigFile to an approved local file; nothing was created.")
        return {"configured": False, "offline": True}
    text = selected.read_text(encoding="utf-8-sig")
    if selected.suffix == ".json":
        value = json.loads(text)
        if not isinstance(value, dict):
            raise ValueError("Configuration JSON must contain an object.")
        fields = sorted(value)
    elif selected.suffix in (".env", ".template") or selected.name == ".env":
        fields = sorted(re.findall(r"^\s*([A-Za-z_][A-Za-z_0-9]*)\s*=", text, re.MULTILINE))
        if not fields:
            raise ValueError("Environment file contains no NAME=value settings.")
    else:
        fields = []
    placeholders = bool(re.search(r"<[^>]+>|YOUR_|your-|REPLACE_|CHANGE_ME", text))
    print(f"Configuration syntax read: {len(fields)} top-level fields; values not displayed.")
    print("Example placeholders remain." if placeholders else "No obvious placeholders; identity, access and networking are NOT verified.")
    print("Validation is static syntax only, not the application's semantic validation or proof of service access.")
    return {"configured": not placeholders, "offline": True}


def model_factory_root(workspace):
    for parent in (workspace, *workspace.parents):
        for candidate in (parent / "50-ml-model-factory",
                          parent / "aifactory-usecase-code" / "50-ml-model-factory",
                          parent / "usecase_code" / "50-ml-model-factory"):
            if ((candidate / "pyproject.toml").is_file()
                    and (candidate / "accelerator" / "src" / "ml_model_factory").is_dir()):
                return candidate
    return None


def esml_source(workspace):
    for parent in (workspace, *workspace.parents):
        for candidate in (parent / "esml-v2", parent / "usecase_code" / "esml-v2",
                          parent / "aifactory-usecase-code" / "esml-v2",
                          parent / "azure-enterprise-scale-ml" / "usecase_code" / "esml-v2"):
            if (candidate / "azure_esml").is_dir():
                return candidate
    return None


def environment(workspace):
    result = os.environ.copy()
    # Process-local only: no az account set, persisted environment, kernel registration or sign-in.
    result["PYTHONDONTWRITEBYTECODE"] = "1"
    parts = [str(workspace), str(workspace / "src"), str(workspace / "accelerator" / "src")]
    factory = model_factory_root(workspace)
    if factory is not None:
        parts.append(str(factory / "accelerator" / "src"))
    sdk = esml_source(workspace)
    if sdk is not None:
        parts.append(str(sdk))
    if result.get("PYTHONPATH"):
        parts.append(result["PYTHONPATH"])
    result["PYTHONPATH"] = os.pathsep.join(parts)
    return result


def load_environment(path, env):
    """Simple dotenv values only; never execute or interpolate configuration."""
    for number, line in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\s*=\s*(.*)", line)
        if not match:
            raise ValueError(f"Invalid environment assignment on line {number}; use NAME=value.")
        key, value = match.groups()
        if "${" in value or "`" in value:
            raise ValueError(f"Environment interpolation is unsupported (line {number}); supply an explicit value.")
        if value[:1] in ("'", '"'):
            quote = value[0]
            end = value.rfind(quote)
            if end == 0 or value[end + 1:].strip().strip().split("#", 1)[0].strip():
                raise ValueError(f"Invalid quoted environment value on line {number}.")
            value = value[1:end]
        else:
            value = value.split(" #", 1)[0].strip()
        env[key] = value
    return env


def setup(entry, root, executable, notebook):
    requested = entry["python"]
    version = subprocess.run([executable, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                             check=True, capture_output=True, text=True).stdout.strip()
    if not compatible(version, requested):
        raise ValueError(f"Python {requested} required; select its executable explicitly (received {version}).")
    venv = python_path(root)
    if (root / ".venv").exists() and not venv.is_file():
        raise ValueError("Existing .venv is incomplete; inspect it rather than overwriting.")
    if not venv.is_file():
        subprocess.run([executable, "-m", "venv", str(root / ".venv")], check=True, cwd=root)
    actual = subprocess.run([str(venv), "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                            check=True, capture_output=True, text=True).stdout.strip()
    if actual != version:
        raise ValueError("Existing .venv uses another Python; preserve it and select the correct interpreter.")
    dependency = (model_factory_root(root) if entry.get("model_factory_requirement")
                  else (root / entry["requirements"]).resolve())
    if dependency is None:
        raise ValueError("Restore the 50-ml-model-factory sibling under usecase_code or aifactory-usecase-code.")
    if not dependency.exists():
        raise ValueError("Dependency manifest missing; restore the entire numbered template subtree.")
    args = ((["-e"] if entry.get("editable", True) else []) + [str(dependency)]
            if dependency.is_dir() else ["-r", str(dependency)])
    subprocess.run([str(venv), "-m", "pip", "install", *args], cwd=root, check=True)
    if notebook:
        subprocess.run([str(venv), "-m", "pip", "install", "ipykernel"], cwd=root, check=True)
    print("Installed only into local .venv. Select that interpreter in VS Code; no global kernel registered.")
    print("Optional training/cloud/test extras are NOT installed implicitly; follow the selected template's dependency instructions.")


def command(entry, root, *, config=None, target="", sources=None, source="", question="",
            output=None, runtime=None, scenario="", entry_script="", remote_scenario=""):
    workspace = (root / entry["workspace"]).resolve()
    if entry["kind"] == "mcp-samples":
        import mcp_samples
        return mcp_samples.command(workspace, config, runtime, entry_script, question)
    if entry["kind"] in ("healthmodel-samples", "esml-samples"):
        import operator_samples
        return operator_samples.command(entry["kind"], workspace, config=config, runtime=runtime,
                                        sources=sources, output=output, entry_script=entry_script)
    if entry["run"] == ["function-health"]:
        return [str(Path(__file__).parent / "function_probe.py"), "--workspace", str(workspace)], workspace
    if entry["kind"] == "ml":
        if scenario not in entry["scenarios"]:
            raise ValueError("Select one manifest-listed Scenario; task/leaf mismatches are rejected.")
        if not output:
            raise ValueError("Output must be an explicit new local directory for rendered artifacts.")
        args = [str(Path(__file__).parent / "ml_render.py"), "--entry", entry["id"],
                "--workspace", str(workspace), "--scenario", scenario, "--output", str(Path(output).resolve())]
        if remote_scenario:
            args += ["--remote-scenario", remote_scenario]
        if entry["esml"] or entry["engine"] in ("databricks", "azureml-databricks"):
            args += ["--config", require_file(config, "ConfigFile")]
        if not entry["esml"] and entry["engine"] != "databricks":
            args += ["--runtime", require_file(runtime, "RuntimeFile")]
        return args, workspace
    values = {"target": target, "source": source, "question": question}
    required = {name for item in entry["run"] for name in re.findall(r"{(\w+)}", item)}
    for name in required:
        if name in ("config", "sources"):
            values[name] = require_file(config if name == "config" else sources, name)
        elif name == "output":
            if not output:
                raise ValueError("Output must be a new local directory outside the replaceable template.")
            values[name] = str(Path(output).resolve())
        elif not values.get(name):
            raise ValueError(f"Supply explicit {name} for this operation.")
    args = [item.format(**values) for item in entry["run"]]
    if entry.get("agents"):
        prefix = json.loads(Path(values["config"]).read_text(encoding="utf-8-sig")).get("agent_prefix", "aif")
        for suffix in entry["agents"]:
            args += ["--agent", f"{prefix}-{suffix}"]
    if entry_script:
        if entry["id"] != "foundry-examples" or entry_script not in (
                "agent_04_prompt_rag_responses_api.py", "agent_05_fabric_data_agent.py"):
            raise ValueError("EntryScript is not an allowed current Foundry example.")
        args[0] = entry_script
    return args, workspace


def execute(entry, root, action="Check", *, allow_azure=False, allow_write=False, allow_install=False,
            executable=None, notebook=False, port=8765, config=None, **options):
    root = Path(root).resolve()
    if action not in entry["actions"]:
        raise ValueError(f"{action} not supported for {entry['id']}; supported: {', '.join(entry['actions'])}")
    cloud = entry["cloud"]
    if action == "Run" and entry["kind"] == "mcp-samples":
        import mcp_samples
        cloud = mcp_samples.cloud_required(options.get("entry_script", ""))
    if action == "Run" and entry["kind"] in ("healthmodel-samples", "esml-samples"):
        import operator_samples
        cloud = operator_samples.cloud_required(entry["kind"], options.get("entry_script", ""))
    if action in ("Start", "Run") and cloud and not allow_azure:
        raise ValueError("AllowAzure is required: review identity, data access, charges and private network reachability first.")
    if action not in ("Check", "Validate") and not allow_write:
        raise ValueError("AllowWrite is required for local installs/logs/process state/output/test caches.")
    if action == "Setup" and not allow_install:
        raise ValueError("AllowInstall is required for explicit .venv creation/package downloads.")
    if action == "Check":
        return check(entry, root)
    if action == "Validate":
        return validate(entry, root, config, options.get("scenario", ""))
    if action == "Setup":
        return setup(entry, root, executable or sys.executable, notebook)
    if action == "Stop":
        return process_control.stop(root)
    venv = python_path(root)
    if not venv.is_file():
        raise ValueError("Local .venv is missing. Run Setup with AllowInstall and AllowWrite first; global Python is never used for runtime.")
    workspace = (root / entry["workspace"]).resolve()
    env = environment(workspace)
    if action == "Run" and entry.get("environment_file"):
        env = load_environment(require_file(config, "ConfigFile (reviewed environment file)"), env)
    if action == "Start":
        if not 1024 <= port <= 65535:
            raise ValueError("Port must be 1024..65535.")
        args = [str(venv), "-B", str(Path(__file__).parent / "serve.py"), "--adapter", entry["server"]["adapter"],
                "--workspace", str(workspace), "--config", require_file(config, "ConfigFile"), "--port", str(port)]
        args, env = process_control.python_command(args, env)
        return process_control.start(root, args, workspace, env, port, entry["server"]["health"])
    if action == "Test":
        for gate in ("AIF49_LIVE", "AIF_HEALTHMODEL_LIVE", "AIF_HEALTHMODEL_LIVE_WRITE",
                     "AIF48_LIVE_EVALUATIONS", "AIF48_ALLOW_PAID",
                     "AIF48_SERVICE_TESTS", "AIF48_GRAPH_SERVICE_TESTS", "AIF48_GRAPH_SOURCE_READ_APPROVED"):
            env[gate] = "0"
        scratch = root / ".quickstart-runtime" / "tests"
        scratch.mkdir(parents=True, exist_ok=True)
        (scratch.parent / ".gitignore").write_text("*\n", encoding="utf-8")
        env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(scratch)
        args = entry["tests"]
    else:
        args, workspace = command(entry, root, config=config, **options)
    subprocess.run([str(venv), "-B", *args], cwd=workspace, env=env, check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--entry", required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--action", default="Check")
    for flag in ("allow-azure", "allow-write", "allow-install", "notebook"):
        parser.add_argument("--" + flag, action="store_true")
    for flag in ("config", "runtime", "sources", "output", "executable"):
        parser.add_argument("--" + flag)
    for flag in ("target", "source", "question", "scenario", "entry-script", "remote-scenario"):
        parser.add_argument("--" + flag, default="")
    parser.add_argument("--port", type=int, default=8765)
    args = vars(parser.parse_args(argv))
    entry_id, root, action = args.pop("entry"), args.pop("root"), args.pop("action").capitalize()
    try:
        entry = load(entry_id)
        execute(entry, root, action, **args)
        return 0
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Quickstart: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
