from bdd_framework.config.models import RedactionConfig
from bdd_framework.config.redaction import REDACTED, contains_unredacted_sensitive_data, is_sensitive_key, redact_data


def test_redaction_masks_url_credentials_query_and_fragment_in_exception_text():
    redacted = redact_data(
        RuntimeError(
            "upstream failed at "
            "https://api-user:api-password@example.test/callback;jsessionid=path-secret"
            "?token=query-secret&visible=yes"
            "#access_token=fragment-secret&state=visible; retry"
        ),
        config=RedactionConfig(),
    )

    for secret in ("query-secret", "fragment-secret", "api-user", "api-password", "path-secret"):
        assert secret not in redacted
    assert f"https://{REDACTED}@example.test/" in redacted
    assert f";jsessionid={REDACTED}" in redacted
    assert f"token={REDACTED}" in redacted
    assert f"access_token={REDACTED}" in redacted
    assert "visible=yes" in redacted
    assert "state=visible" in redacted


def test_redaction_masks_database_urls_nested_kv_and_auth_schemes():
    text = (
        "db=mysql://root:db-secret@db.internal:3306/mall\n"
        "error: token=abc123 rejected\n"
        "token=Bearer bearer-secret\n"
        "Authorization: Token token-secret\n"
    )
    redacted = redact_data(text, config=RedactionConfig())

    for secret in ("db-secret", "abc123", "bearer-secret", "token-secret"):
        assert secret not in redacted
    assert f"mysql://{REDACTED}@db.internal:3306/mall" in redacted
    assert f"error: token={REDACTED} rejected" in redacted
    assert f"token={REDACTED}" in redacted
    assert f"Authorization: {REDACTED}" in redacted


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


def test_redaction_preserves_chinese_requirement_rules_and_non_sensitive_camel_keys():
    requirement = (
        "# 密码规则\n"
        "- password: 长度 8-20 位，必须含字母和数字\n"
        "- token: 过期后提示用户重新登录\n"
    )
    redacted_text = redact_data(requirement, config=RedactionConfig())
    assert "长度 8-20 位，必须含字母和数字" in redacted_text
    assert "过期后提示用户重新登录" in redacted_text

    payload = {
        "signInDays": 7,
        "authorName": "张三",
        "design": "order",
        "sign": "real-sign-value",
        "X-Sign": "header-sign-value",
        "ticket": "ST-ticket-value",
        "jwt": "eyJ.secret.jwt",
        "credential": "cred-value",
        "sessionKey": "sess-key-value",
        "authCode": "code-value",
        "pwd": "pwd-value",
        "accessKey": "ak-value",
        "privateKey": "pk-value",
        "appKey": "appk-value",
    }
    redacted_payload = redact_data(payload, config=RedactionConfig())
    assert redacted_payload["signInDays"] == 7
    assert redacted_payload["authorName"] == "张三"
    assert redacted_payload["design"] == "order"
    for key in ("sign", "X-Sign", "ticket", "jwt", "credential", "sessionKey", "authCode", "pwd", "accessKey", "privateKey", "appKey"):
        assert redacted_payload[key] == REDACTED
        assert is_sensitive_key(key)
    for safe_key in ("signInDays", "authorName", "design", "assignTo"):
        assert not is_sensitive_key(safe_key)


def test_structured_evidence_safety_check_never_returns_sensitive_values():
    assert contains_unredacted_sensitive_data(
        {"request": {"overlapConfirmToken": "secret"}},
        config=RedactionConfig(),
    ) is True
    assert contains_unredacted_sensitive_data(
        {"request": {"overlapConfirmToken": REDACTED, "visible": "yes"}},
        config=RedactionConfig(),
    ) is False
