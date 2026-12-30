"""The Config Wizard readme says what to do when Microsoft Defender quarantines the packaged app (video 20a, 2026-12-29).

Defender's machine-learning detection (Trojan:Win32/Bearfoos.B!ml) quarantined the unsigned aifactory-config.exe
in the middle of an init-factory run. The fix a reader can apply is a one-file exclusion with Add-MpPreference,
never turning Defender off. release/v1.24 has only the Config Wizard readme of the three setup pages on main.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONFIG_WIZARD = ROOT / "environment_setup" / "install_config_wizard" / "readme.md"


def test_config_wizard_readme_excludes_only_the_exe_and_shows_how_to_check():
    text = CONFIG_WIZARD.read_text(encoding="utf-8")
    assert r'Add-MpPreference -ExclusionPath "$HOME\aifactory-config\aifactory-config\aifactory-config.exe"' in text
    assert "Get-MpPreference | Select-Object ExclusionPath" in text
    assert "Run as administrator" in text
    assert "Bearfoos" in text
    assert "Protection history" in text
    assert "Set-MpPreference -DisableRealtimeMonitoring" not in text


def test_note_sits_in_the_security_warning_section():
    text = CONFIG_WIZARD.read_text(encoding="utf-8")
    start = text.index("### ⚠️ Security warning on first run")
    section = text[start:text.index("## Documentation", start)]
    assert "Add-MpPreference -ExclusionPath" in section
