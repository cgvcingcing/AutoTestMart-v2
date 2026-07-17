from bdd_framework.config.models import RedactionConfig
from bdd_framework.config.redaction import REDACTED, contains_unredacted_sensitive_data, redact_data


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


def test_redaction_masks_sensitive_keys_inside_serialized_evidence_text():
    redacted = redact_data(
        "body={'overlapConfirmToken': 'secret-value', 'visible': 'yes'}\n"
        "exceptionFileToken: another-secret\n",
        config=RedactionConfig(max_text_length=10_000),
    )

    assert "secret-value" not in redacted
    assert "another-secret" not in redacted
    assert "'overlapConfirmToken': '***REDACTED***'" in redacted
    assert "exceptionFileToken: '***REDACTED***'" in redacted
    assert "'visible': 'yes'" in redacted


def test_structured_evidence_safety_check_never_returns_sensitive_values():
    assert contains_unredacted_sensitive_data(
        {"request": {"overlapConfirmToken": "secret"}},
        config=RedactionConfig(),
    ) is True
    assert contains_unredacted_sensitive_data(
        {"request": {"overlapConfirmToken": REDACTED, "visible": "yes"}},
        config=RedactionConfig(),
    ) is False
