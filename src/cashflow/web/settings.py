"""The signed-in tenant's model brain settings page.

Renders only what the tenant needs to see: whether Qa is connected, the
provider, the model, the masked key (last four characters) and when it was
last checked. The key itself is never passed in here, so it cannot leak
through the page.
"""

from __future__ import annotations

import html

from .. import tenant_brain

MAX_REASON = 400


def _esc(value) -> str:
    return html.escape(str(value or ""), quote=True)


def _reason(brain: tenant_brain.BrainSummary) -> str:
    text = (brain.reason or brain.last_error or "").strip()
    if not text:
        text = "No tenant model brain is connected."
    return " ".join(text.split())[:MAX_REASON]


def _status_card(brain: tenant_brain.BrainSummary | None) -> str:
    if brain is None:
        return (
            "<section class='card'>"
            "<p class='eyebrow'>Model brain</p>"
            "<h2>Not connected</h2>"
            "<p class='lede'>No tenant model brain is connected. Qa works "
            "deterministically from Qafloor tools and does not use any host "
            "or founder key.</p>"
            "<p class='notice'>Connect a Nous Portal key or your own API key "
            "below to let Qa use your model for reasoning and drafts.</p>"
            "</section>"
        )

    if brain.connected:
        chip = "<span class='status-chip'>Connected</span>"
        detail = (
            f"<p>{chip} Qa uses this brain for its model lane. Last checked "
            f"<span class='mono'>{_esc(brain.last_checked_at or 'unknown')}</span>.</p>"
            f"<dl class='figures'>"
            f"<div class='row'><dt>Provider</dt><dd>{_esc(brain.provider_name)}</dd></div>"
            f"<div class='row'><dt>Model</dt><dd>{_esc(brain.model)}</dd></div>"
            f"<div class='row'><dt>Key (masked)</dt><dd class='mono'>{_esc(brain.masked_key)}</dd></div>"
            f"<div class='row'><dt>Base URL</dt><dd class='mono'>{_esc(brain.base_url)}</dd></div>"
            f"</div>"
        )
    else:
        chip = "<span class='status-chip'>Not connected</span>"
        detail = (
            f"<p>{chip} {_esc(_reason(brain))}</p>"
            f"<dl class='figures'>"
            f"<div class='row'><dt>Provider</dt><dd>{_esc(brain.provider_name)}</dd></div>"
            f"<div class='row'><dt>Model</dt><dd>{_esc(brain.model)}</dd></div>"
            f"<div class='row'><dt>Key (masked)</dt><dd class='mono'>{_esc(brain.masked_key)}</dd></div>"
            f"<div class='row'><dt>Last checked</dt><dd class='mono'>"
            f"{_esc(brain.last_checked_at or 'never')}</dd></div>"
            f"</div>"
            "<p class='helper'>The key is stored encrypted. It is not shown, "
            "logged or returned anywhere. Fix the connection and check again.</p>"
        )

    return (
        "<section class='card'>"
        "<p class='eyebrow'>Model brain</p>"
        f"<h2>{_esc('Connected' if brain.connected else 'Not connected')}</h2>"
        f"{detail}"
        "<p class='helper'>Your key is encrypted at rest. Qafloor never shows "
        "it, logs it or returns it. Only the last four characters appear here.</p>"
        "</section>"
    )


def _form(brain: tenant_brain.BrainSummary | None, csrf_token: str) -> str:
    provider_value = brain.provider if brain is not None else tenant_brain.PROVIDER_NOUS
    model_value = brain.model if brain is not None else tenant_brain.NOUS_MODEL
    base_value = brain.base_url if brain is not None else tenant_brain.NOUS_BASE_URL
    provider_name_value = brain.provider_name if brain is not None else "Nous Portal"
    key_required = "" if brain is not None else " required"
    helper_key = (
        "Leave blank to keep the saved key. Enter a new key to replace it."
        if brain is not None
        else "This is the only time the key is typed. It is encrypted on save."
    )
    return (
        "<section class='card'>"
        "<p class='eyebrow'>Connect</p>"
        "<h2>Choose how Qa uses your model</h2>"
        "<p class='lede'>Two ways only: your Nous Portal key, or your own API "
        "key with a provider and base URL. Local models are not supported. "
        "Qa never uses a host or founder key.</p>"
        f"<form method=\"post\" action=\"/settings\" class=\"settings-form\">"
        f"<input type=\"hidden\" name=\"csrf_token\" value=\"{_esc(csrf_token)}\">"
        "<fieldset>"
        "<legend>Connection</legend>"
        "<label class='radio'><input type='radio' name='mode' value='nous'"
        + (" checked" if provider_value == tenant_brain.PROVIDER_NOUS else "")
        + "> <span>Nous Portal key</span></label>"
        "<label class='radio'><input type='radio' name='mode' value='custom'"
        + (" checked" if provider_value == tenant_brain.PROVIDER_CUSTOM else "")
        + "> <span>My own API key (provider + key)</span></label>"
        "</fieldset>"
        "<label for='api_key'>Your key</label>"
        f"<input id='api_key' name='api_key' type='password' autocomplete='new-password'"
        f" maxlength='{tenant_brain.MAX_KEY_CHARS}'{key_required} "
        f"placeholder='Leave blank to keep the saved key'>"
        f"<p class='helper'>{_esc(helper_key)}</p>"
        "<div class='settings-grid'>"
        "<div>"
        "<label for='provider_name'>Provider name</label>"
        f"<input id='provider_name' name='provider_name' maxlength='{tenant_brain.MAX_PROVIDER_NAME_CHARS}' "
        f"value='{_esc(provider_name_value)}'>"
        "</div>"
        "<div>"
        "<label for='model'>Model</label>"
        f"<input id='model' name='model' maxlength='{tenant_brain.MAX_MODEL_CHARS}' "
        f"value='{_esc(model_value)}'>"
        "</div>"
        "</div>"
        "<label for='base_url'>Base URL</label>"
        f"<input id='base_url' name='base_url' type='url' maxlength='{tenant_brain.MAX_BASE_URL_CHARS}' "
        f"value='{_esc(base_value)}'>"
        "<p class='helper'>Must be https, except localhost or 127.0.0.1 over http "
        "for local testing. The key is sent only to this URL.</p>"
        "<button class='btn btn--primary' type='submit'>Save and check</button>"
        "</form>"
        "</section>"
    )


def _actions(brain: tenant_brain.BrainSummary | None, csrf_token: str) -> str:
    if brain is None:
        return ""
    return (
        "<section class='card card--quiet'>"
        "<div class='actions'>"
        f"<form method='post' action='/settings/test'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
        "<button class='btn' type='submit'>Check connection</button>"
        "</form>"
        f"<form method='post' action='/settings/remove'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
        "<button class='btn btn--plain' type='submit'>Disconnect</button>"
        "</form>"
        "</div>"
        "</section>"
    )


def settings_page(brain: tenant_brain.BrainSummary | None, csrf_token: str,
                  notice: str = "", error: str = "",
                  voice_masked: str = "") -> str:
    """The settings page body: status, connect form, check and disconnect."""
    notice_html = (
        f"<p class='notice'>{_esc(notice)}</p>" if notice else ""
    )
    error_html = (
        f"<p class='notice' role='alert'>{_esc(error)}</p>" if error else ""
    )
    if voice_masked:
        voice_state = (
            "<p class='helper'>Stored: <span class='mono'>"
            f"{_esc(voice_masked)}</span>. It is encrypted at rest.</p>"
        )
    else:
        voice_state = (
            "<p class='helper'>No voice key stored. Voice uses the shared "
            "demo key.</p>"
        )
    return (
        "<section class='card card--chat'>"
        "<p class='eyebrow'>Qa settings</p>"
        "<h1>Your model brain</h1>"
        "<p class='lede'>Qa runs on your brain, not on a Qafloor or founder "
        "key. Choose one of the two ways below. Your key stays with your "
        "tenant and is encrypted at rest.</p>"
        f"{notice_html}{error_html}"
        f"{_status_card(brain)}"
        f"{_form(brain, csrf_token)}"
        f"{_actions(brain, csrf_token)}"
        "</section>"
        "<section class='card card--quiet'>"
        "<p class='eyebrow'>Voice</p>"
        "<h2>Your voice key</h2>"
        "<p class='lede'>Optional. Use your own OpenRouter key for voice so "
        "your spend is yours. Leave it unused to share the demo key. "
        "It is stored encrypted.</p>"
        f"{voice_state}"
        "<form method='post' action='/settings'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
        "<input type='hidden' name='mode' value='voice_key'>"
        "<label for='voice_key'>OpenRouter key for voice</label>"
        "<input id='voice_key' name='api_key' type='password' "
        f"autocomplete='new-password' maxlength='{tenant_brain.MAX_KEY_CHARS}' "
        "placeholder='Paste a key to replace the saved one'>"
        "<button class='btn btn--primary' type='submit'>Save voice key</button>"
        "</form>"
        "<form method='post' action='/settings'>"
        f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
        "<input type='hidden' name='mode' value='voice_key_clear'>"
        "<button class='btn btn--plain' type='submit'>Remove voice key</button>"
        "</form>"
        "</section>"
        "<section class='card card--quiet'>"
        "<h2>What Qa can and cannot do</h2>"
        "<ul>"
        "<li>Qa can reason, choose one listed action and draft wording. "
        "Qafloor tools own every figure.</li>"
        "<li>Qa cannot approve, reject or send. Only the director can approve "
        "a pack, in the Qafloor portal, bound to a pack id and content hash.</li>"
        "<li>Sending is simulated and happens only after approval.</li>"
        "<li>Local models are not supported. There is no local option here.</li>"
        "</ul>"
        "<p class='helper'><a href='/chat'>Back to Qa chat</a></p>"
        "</section>"
    )