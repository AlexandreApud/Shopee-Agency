"""
Unit tests for Shopee SPX session capture helper functions ensuring
broken or unauthenticated states are never saved as valid sessions.
"""

from scripts.capture_shopee_session import (
    _has_required_spx_cid_cookie,
    _is_authenticated_spx_url,
    _is_valid_current_user_payload,
)


def test_is_authenticated_spx_url_rejects_login_and_oauth_urls():
    """Login, OAuth, and non-Shopee URLs must not be treated as authenticated portal pages."""
    assert _is_authenticated_spx_url("https://sp.spx.shopee.com.br/login") is False
    assert _is_authenticated_spx_url("https://accounts.google.com/o/oauth2/auth") is False
    assert _is_authenticated_spx_url("https://sp.spx.shopee.com.br/inbound-management/receive-task") is True


def test_has_required_spx_cid_cookie():
    """Detects presence of either `spx_cid` or `spx_sp_cid` non-empty cookies."""
    assert _has_required_spx_cid_cookie([]) is False
    assert _has_required_spx_cid_cookie([{"name": "spx_cid", "value": ""}]) is False
    assert _has_required_spx_cid_cookie([{"name": "spx_cid", "value": "BR"}]) is True
    assert _has_required_spx_cid_cookie([{"name": "spx_sp_cid", "value": "BR"}]) is True


def test_is_valid_current_user_payload():
    """Only `retcode == 0` with populated operator identity should confirm authentication."""
    assert _is_valid_current_user_payload(None) is False
    assert _is_valid_current_user_payload({"retcode": 10001, "message": "not login"}) is False
    assert _is_valid_current_user_payload({"retcode": 0, "data": {}}) is False
    assert _is_valid_current_user_payload({"retcode": 0, "data": {"email": "op@agencia.com"}}) is True
