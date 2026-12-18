"""Pure provider contract shared with the offline Kuma restore check."""

PREFIX = "Ops Board Telegram "


def provider(name, credentials, monitor_id, alias):
    match = f"monitorJSON.id == {monitor_id} and heartbeatJSON.status == "
    template = (
        "{% if " + match + "0 %}Ops Board DOWN: " + alias + ". Check Ops Board."
        "{% elsif " + match + "1 %}Ops Board RECOVERED: " + alias + "."
        "{% else %}Ops Board: review dashboard.{% endif %}"
    )
    return {
        "name": name, "type": "telegram", "isDefault": False, "applyExisting": False,
        "telegramServerUrl": "https://api.telegram.org",
        "telegramBotToken": credentials["bot_token"], "telegramChatID": credentials["chat_id"],
        "telegramUseTemplate": True, "telegramTemplate": template, "telegramTemplateParseMode": "plain",
        "telegramSendSilently": False, "telegramProtectContent": True,
    }
