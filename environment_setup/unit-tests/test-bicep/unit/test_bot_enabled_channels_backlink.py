"""Offline: a bot service drops a deleted channel from properties.enabledChannels; that is not a changed parent.

aif-156 (2026-12-07, video 11 Scenario 6, worker run 2834): the project deletion deleted the bot's DirectLineChannel
child. The bot service's GET then listed enabledChannels ["webchat", "msteams"] instead of the reviewed
["webchat", "directline", "msteams"], so the post-deletion check stopped with project-retained-parent-changed after two
hours of throttled reads. enabledChannels names each channel child by its channel name; only the names of channels the
run deleted may go.

aif-156 (2026-12-08, recovery continuation 2837, worker run 2838): the worker deleted MsTeamsChannel and the bot's
properties.configuredChannels went from ["webchat", "directline", "msteams"] to ["webchat", "directline"]; the same
check stopped again. configuredChannels is the second list that names channel children, under the same rule.
"""

from .test_factory_lifecycle import fl

BOT = ("/subscriptions/f0fe8b33-73bf-41e4-9997-e3920d793c06/resourceGroups/aif56-esml-project001-sdc-dev-001-rg"
       "/providers/Microsoft.BotService/botServices/bot-001-sdc-dev-4i3cl-001")
DIRECT_LINE = BOT + "/channels/DirectLineChannel"
TEAMS = BOT + "/channels/MsTeamsChannel"


def bot(*channels, **properties):
    return {"id": BOT, "name": "bot-001-sdc-dev-4i3cl-001", "type": "Microsoft.BotService/botServices",
            "kind": "azurebot",
            "properties": {"displayName": "bot-001", "enabledChannels": list(channels), "msaAppType": "UserAssignedMSI",
                           **properties}}


def bot_configured(enabled, configured, **properties):
    body = bot(*enabled, **properties)
    body["properties"]["configuredChannels"] = list(configured)
    return body


def compare(live, frozen, removed):
    gone = {value.lower() for value in removed}
    return (fl.fingerprint_body(fl._without_deleted_children(fl._without_removed_backlinks(live, gone), gone))
            == fl.fingerprint_body(fl._without_deleted_children(fl._without_removed_backlinks(frozen, gone), gone)))


def test_a_deleted_channel_left_out_of_enabled_channels_matches():
    assert compare(bot("webchat", "msteams"), bot("webchat", "directline", "msteams"), {DIRECT_LINE})


def test_every_deleted_channel_may_go():
    assert compare(bot("webchat"), bot("webchat", "directline", "msteams"), {DIRECT_LINE, TEAMS})


def test_a_channel_the_run_did_not_delete_still_counts():
    assert not compare(bot("webchat", "directline"), bot("webchat", "directline", "msteams"), {DIRECT_LINE})
    assert not compare(bot("webchat", "directline", "msteams", "slack"), bot("webchat", "directline", "msteams"),
                       {DIRECT_LINE})


def test_a_changed_setting_still_counts():
    assert not compare(bot("webchat", "msteams", displayName="other"), bot("webchat", "directline", "msteams"),
                       {DIRECT_LINE})


def test_without_a_deleted_channel_nothing_is_stripped():
    frozen = bot("webchat", "directline", "msteams")
    assert fl._without_removed_backlinks(frozen, {BOT.lower() + "/channels/other"}) == frozen


def test_a_deleted_channel_left_out_of_configured_channels_matches():
    live = bot_configured(["webchat"], ["webchat", "directline"])
    frozen = bot_configured(["webchat", "msteams"], ["webchat", "directline", "msteams"])
    assert compare(live, frozen, {TEAMS})


def test_a_configured_channel_the_run_did_not_delete_still_counts():
    frozen = bot_configured(["webchat", "msteams"], ["webchat", "directline", "msteams"])
    assert not compare(bot_configured(["webchat"], ["webchat"]), frozen, {TEAMS})
    assert not compare(bot_configured(["webchat"], ["webchat", "directline", "slack"]), frozen, {TEAMS})
