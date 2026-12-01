"""Prompt instructions for cases without recorded alerts."""

NO_RECORDED_ALERTS = (
    "No alerts were recorded for this case. Use the recorded case window and available evidence. "
    "Do not state or imply that an alert occurred."
)


def add_no_alert_notice(prompt, alerts):
    if alerts:
        return prompt
    return f"{NO_RECORDED_ALERTS}\n\n{prompt}"
