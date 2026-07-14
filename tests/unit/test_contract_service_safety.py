import pytest

from bdd_framework.application.contract_service import run_contract_checks


@pytest.mark.parametrize(
    "base_url",
    [
        "https://user:password@example.test/api",
        "https://example.test/api?token=secret",
        "https://example.test/api#access_token=secret",
    ],
)
def test_contract_service_rejects_unsafe_cli_base_url_without_leaking_value(
    workspace_factory,
    base_url,
):
    workspace_factory()

    with pytest.raises(ValueError, match="Schemathesis base URL") as raised:
        run_contract_checks(base_url=base_url)

    message = str(raised.value)
    assert "password" not in message
    assert "secret" not in message
    assert raised.value.__cause__ is None
