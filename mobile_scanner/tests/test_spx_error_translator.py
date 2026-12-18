"""
Unit tests for translate_spx_error utility, verifying Portuguese translations
of Shopee SPX API retcodes and raw English error messages.
"""

from app.utils.spx_error_translator import translate_spx_error


def test_translate_already_in_current_task_by_retcode():
    """Retcode 1201001 should produce a clear PT-BR duplicate-in-task message."""
    result = translate_spx_error(1201001, "Order exists already", "BR260011223344A")
    assert result == "BR260011223344A: Este pacote já foi bipado nesta tarefa."


def test_translate_already_scanned_in_other_drt_task_extracts_task_id():
    """Retcode 1201002 should preserve the DRT task identifier in Portuguese."""
    raw = "This order already been scanned in Receive Task DRT202612184VFZN"
    result = translate_spx_error(1201002, raw, "BR260099887766Z")
    assert result == "BR260099887766Z: Este pacote já foi coletado anteriormente (Tarefa DRT202612184VFZN)."


def test_translate_already_scanned_without_task_id():
    """Retcode 1201002 without DRT task ID should still translate cleanly."""
    result = translate_spx_error(1201002, "already been scanned in receive task", "")
    assert result == "Este pacote já foi coletado anteriormente."


def test_translate_order_not_found():
    """Retcode 2301002 / FleetOrder Not Found should translate to PT-BR."""
    result = translate_spx_error(2301002, "FleetOrder Not Found", "BR000000000000X")
    assert result == "BR000000000000X: Pacote não encontrado na Shopee. Verifique a etiqueta."


def test_translate_already_received_message():
    """Already received English error should map to agency inbound message."""
    result = translate_spx_error(999, "Package has already been received", "BR123")
    assert result == "BR123: Este pacote já deu entrada na agência anteriormente."


def test_translate_canceled_order():
    """Canceled order messages should clearly warn the operator."""
    result = translate_spx_error(400, "Order was cancelled by buyer", "BR456")
    assert result == "BR456: Pedido cancelado na Shopee — não pode ser recebido."


def test_translate_wrong_station():
    """Wrong station / agency mismatch should translate accurately."""
    result = translate_spx_error(500, "Order does not belong to this station", "BR789")
    assert result == "BR789: Este pacote não pertence a esta agência."


def test_translate_already_outbound():
    """Already delivered/outbound packages should inform the operator."""
    result = translate_spx_error(600, "Parcel already delivered", "BR321")
    assert result == "BR321: Este pacote já saiu/foi entregue anteriormente."


def test_translate_invalid_tracking_format():
    """Invalid tracking code errors should map to PT-BR."""
    result = translate_spx_error(400, "Invalid tracking code format", "BAD123")
    assert result == "BAD123: Código de rastreio inválido na Shopee."


def test_translate_unknown_error_fallback():
    """Unknown errors should keep a Portuguese prefix with raw message or retcode."""
    with_msg = translate_spx_error(777, "Unexpected quota exceeded", "BR999")
    assert with_msg == "BR999: Shopee recusou o pacote (Unexpected quota exceeded)."

    without_msg = translate_spx_error(888, "", "BR999")
    assert without_msg == "BR999: Shopee recusou o pacote (código 888)."
