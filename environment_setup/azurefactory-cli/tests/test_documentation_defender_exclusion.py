"""The setup docs say what to do when Microsoft Defender quarantines the packaged Factory API (video 20a, 2026-12-29).

Defender's machine-learning detection (Trojan:Win32/Bearfoos.B!ml) quarantined the unsigned
aifactory-config.exe in the middle of an init-factory run. The fix a reader can apply is a one-file exclusion
with Add-MpPreference, never turning Defender off. Each page names the exe at the path that page installs it to.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
QUICKSTART = ROOT / "documentation" / "v2" / "quickstarts" / "01-install-esaf.md"
TUTORIAL_GUIDE = ROOT / "environment_setup" / "install_tutorial_guide" / "README.md"
CONFIG_WIZARD = ROOT / "environment_setup" / "install_config_wizard" / "readme.md"

PAGES = [
    (QUICKSTART, r'Add-MpPreference -ExclusionPath "$HOME\aifactory-config\aifactory-config\aifactory-config.exe"'),
    (TUTORIAL_GUIDE, r'Add-MpPreference -ExclusionPath "$env:LOCALAPPDATA\ESAF Tutorials\ApiHost\aifactory-api.exe"'),
    (CONFIG_WIZARD, r'Add-MpPreference -ExclusionPath "$HOME\aifactory-config\aifactory-config\aifactory-config.exe"'),
]


@pytest.mark.parametrize("page,command", PAGES, ids=lambda p: getattr(p, "name", "cmd"))
def test_page_excludes_only_the_api_exe_and_shows_how_to_check(page, command):
    text = page.read_text(encoding="utf-8")
    assert command in text, f"{page.name}: one-file exclusion command"
    assert "Get-MpPreference | Select-Object ExclusionPath" in text, f"{page.name}: check command"
    assert "Run as administrator" in text, f"{page.name}: needs an elevated window"
    assert "Bearfoos" in text, f"{page.name}: names the detection readers see"
    assert "Protection history" in text, f"{page.name}: how to restore a quarantined file"
    assert "Set-MpPreference -DisableRealtimeMonitoring" not in text, f"{page.name}: never turn Defender off"


def test_quickstart_note_sits_in_start_the_factory_api():
    """release/v1.25 has no Option C section: the note follows the wizard's own start steps."""
    text = QUICKSTART.read_text(encoding="utf-8")
    start = text.index("## Start the Factory API")
    section = text[start:text.index("\n## ", start + 1)]
    assert "Add-MpPreference -ExclusionPath" in section


def test_config_wizard_readme_keeps_crlf():
    raw = CONFIG_WIZARD.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n"), "readme.md is CRLF"
