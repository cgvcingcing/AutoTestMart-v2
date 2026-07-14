from bdd_framework.config.models import RedactionConfig
from bdd_framework.config.redaction import REDACTED, redact_data


def test_redaction_masks_url_credentials_query_and_fragment_in_exception_text():
    redacted = redact_data(
        RuntimeError(
            "upstream failed at "
            "https://api-user:api-password@example.test/callback"
            "?token=query-secret&visible=yes"
            "#access_token=fragment-secret&state=visible; retry"
        ),
        config=RedactionConfig(),
    )

    assert "query-secret" not in redacted
    assert "fragment-secret" not in redacted
    assert "api-user" not in redacted
    assert "api-password" not in redacted
    assert f"https://{REDACTED}@example.test/" in redacted
    assert f"token={REDACTED}" in redacted
    assert f"access_token={REDACTED}" in redacted
    assert "visible=yes" in redacted
    assert "state=visible" in redacted
