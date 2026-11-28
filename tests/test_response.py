"""Parsers of the two supported Pohoda import response shapes."""

from __future__ import annotations

from doklady_import.connectors.pohoda.response import parse_response_pack

RESPONSE_PACK = """<?xml version="1.0" encoding="windows-1250"?>
<dat:responsePack version="2.0" xmlns:dat="http://www.stormware.cz/schema/version_2/dataPack.xsd"
 xmlns:typ="http://www.stormware.cz/schema/version_2/type.xsd">
  <dat:responsePackItem id="11111111-1111-1111-1111-111111111111" status="ok">
    <typ:invoice id="12345" type="reportInvoice">
      <typ:invoiceType>receivedInvoice</typ:invoiceType>
    </typ:invoice>
  </dat:responsePackItem>
  <dat:responsePackItem id="33333333-3333-3333-3333-333333333333" status="error">
    <typ:addressbook id="0">
      <typ:addressbookType>same</typ:addressbookType>
    </typ:addressbook>
    <dat:message type="error">Adresar jiz existuje</dat:message>
  </dat:responsePackItem>
</dat:responsePack>"""

IMPORT_DETAILS = """<?xml version="1.0" encoding="windows-1250"?>
<importDetails>
  <detail id="11111111-1111-1111-1111-111111111111">
    <state>ok</state>
    <idInvoice>555</idInvoice>
  </detail>
  <detail id="44444444-4444-4444-4444-444444444444">
    <state>error</state>
    <message>Ucetni obdobi nebylo zalozeno</message>
  </detail>
</importDetails>"""


def test_response_pack_shape() -> None:
    items = parse_response_pack(RESPONSE_PACK)
    by_id = {item.correlation_id: item for item in items}
    ok = by_id["11111111-1111-1111-1111-111111111111"]
    assert ok.ok is True
    assert ok.remote_id == "12345"
    err = by_id["33333333-3333-3333-3333-333333333333"]
    assert err.ok is False
    assert err.message == "Adresar jiz existuje"


def test_import_details_shape() -> None:
    items = parse_response_pack(IMPORT_DETAILS)
    by_id = {item.correlation_id: item for item in items}
    ok = by_id["11111111-1111-1111-1111-111111111111"]
    assert ok.ok is True
    assert ok.remote_id == "555"
    err = by_id["44444444-4444-4444-4444-444444444444"]
    assert err.ok is False
    assert "Ucetni obdobi" in (err.message or "")


def test_invalid_flag_marks_failure() -> None:
    xml_text = (
        '<res><responsePackItem id="x" invalid="true"/>'
        '<responsePackItem id="y"/></res>'
    )
    by_id = {item.correlation_id: item for item in parse_response_pack(xml_text)}
    assert by_id["x"].ok is False
    assert by_id["y"].ok is True
