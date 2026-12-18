"""
Unit tests for PlaywrightShopeeGateway helper logic:
- Guard against selecting agency CNPJ header input or Start/End Time date filters
- Filtering operational Shopee `/sp-api/` calls from Apollo config polling
- Extracting retcode/message/data from Shopee JSON API responses
"""

from app.services.playwright_shopee_driver import PlaywrightShopeeGateway


def test_ignores_agency_cnpj_header_and_date_inputs():
    """Agency selector (with CNPJ) and Start/End Time filters must never be used as scan inputs."""
    assert PlaywrightShopeeGateway._is_ignored_header_or_date_input(
        "66.528.384 MARIA DE LOURDES RODRIGUES ALVES DE MOURA"
    ) is True
    assert PlaywrightShopeeGateway._is_ignored_header_or_date_input("Start Time") is True
    assert PlaywrightShopeeGateway._is_ignored_header_or_date_input("End Time") is True
    assert PlaywrightShopeeGateway._is_ignored_header_or_date_input("Please Scan or Input") is False
    assert PlaywrightShopeeGateway._is_ignored_header_or_date_input("Please Input") is False


def test_operational_spx_api_filter_excludes_apollo_noise():
    """Config/Apollo polling endpoints must be filtered out while scan endpoints are kept."""
    assert PlaywrightShopeeGateway._is_operational_spx_api(
        "https://sp.spx.shopee.com.br/sp-api/apollo/get"
    ) is False
    assert PlaywrightShopeeGateway._is_operational_spx_api(
        "https://sp.spx.shopee.com.br/sp-api/feature"
    ) is False
    assert PlaywrightShopeeGateway._is_operational_spx_api(
        "https://sp.spx.shopee.com.br/sp-api/admin/inbound/receive_scan"
    ) is True


def test_extract_spx_api_feedback_handles_success_and_error():
    """retcode=0 indicates Shopee success; non-zero retcode surfaces Shopee error message."""
    ok_events = [
        {"url": "https://sp.spx.shopee.com.br/sp-api/inbound/scan", "json": {"retcode": 0, "message": "success", "data": {"rack_no": "A-04"}}}
    ]
    ok, msg, data = PlaywrightShopeeGateway._extract_spx_api_feedback(ok_events)
    assert ok is True
    assert msg == "success"
    assert data["rack_no"] == "A-04"

    err_events = [
        {"url": "https://sp.spx.shopee.com.br/sp-api/outbound/lookup", "json": {"retcode": 100404, "message": "Invalid pickup code"}}
    ]
    ok2, msg2, _ = PlaywrightShopeeGateway._extract_spx_api_feedback(err_events)
    assert ok2 is False
    assert msg2 == "Invalid pickup code"
