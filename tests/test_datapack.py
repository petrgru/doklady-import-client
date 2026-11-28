"""dataPack XML builder: official element names, correlation ids, amounts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID
from xml.etree import ElementTree as ET

from doklady_import.connectors.pohoda.datapack import (
    NS_ADDRESSBOOK,
    NS_DATA_PACK,
    NS_INVOICE,
    NS_TYPE,
    DataPackOptions,
    build_data_pack,
)
from doklady_import.core.api import InvoiceData, SupplierBankAccountData, SupplierData

SUPPLIER = SupplierData(
    id=UUID("33333333-3333-3333-3333-333333333333"),
    name="Dodavatel a.s.",
    ico="12345678",
    dic="CZ12345678",
    bank_accounts=[SupplierBankAccountData(account="123456/0100", iban=None)],
)

INVOICE = InvoiceData(
    id=UUID("11111111-1111-1111-1111-111111111111"),
    invoice_number="2026001",
    variable_symbol="2026001",
    issue_date=date(2026, 1, 10),
    due_date=date(2026, 1, 24),
    kh_date=date(2026, 1, 31),
    payment_method="splatna",
    total_price=Decimal("12100"),
    total_vat=Decimal("2100"),
    total_without_vat=Decimal("10000"),
    supplier=SUPPLIER,
)


def _root(xml_text: str) -> ET.Element:
    return ET.fromstring(xml_text)


def _first_item(root: ET.Element) -> ET.Element:
    item = root.find(f"{{{NS_DATA_PACK}}}dataPackItem")
    assert item is not None
    return item


def _text(element: ET.Element, ns: str, name: str) -> str | None:
    child = element.find(f"{{{ns}}}{name}")
    return child.text if child is not None else None


def test_envelope_and_item_ordering() -> None:
    xml_text = build_data_pack([SUPPLIER], [INVOICE])
    assert xml_text.startswith('<?xml version="1.0" encoding="windows-1250"?>')
    root = _root(xml_text)
    assert root.tag == f"{{{NS_DATA_PACK}}}dataPack"
    items = root.findall(f"{{{NS_DATA_PACK}}}dataPackItem")
    assert [item.get("id") for item in items] == [str(SUPPLIER.id), str(INVOICE.id)]


def test_addressbook_item() -> None:
    root = _root(build_data_pack([SUPPLIER], []))
    addressbook = _first_item(root).find(f"{{{NS_ADDRESSBOOK}}}addressbook")
    assert addressbook is not None
    address = addressbook.find(
        f"{{{NS_ADDRESSBOOK}}}addressbookHeader/{{{NS_ADDRESSBOOK}}}identity"
        f"/{{{NS_TYPE}}}address"
    )
    assert address is not None
    assert _text(address, NS_TYPE, "company") == "Dodavatel a.s."
    assert _text(address, NS_TYPE, "ico") == "12345678"
    assert _text(address, NS_TYPE, "dic") == "CZ12345678"
    item = addressbook.find(
        f"{{{NS_ADDRESSBOOK}}}addressbookAccount/{{{NS_ADDRESSBOOK}}}accountItem"
    )
    assert item is not None
    assert _text(item, NS_ADDRESSBOOK, "accountNumber") == "123456"
    assert _text(item, NS_ADDRESSBOOK, "bankCode") == "0100"
    assert _text(item, NS_ADDRESSBOOK, "defaultAccount") == "true"


def test_invoice_item_is_received_invoice_with_totals() -> None:
    root = _root(build_data_pack([], [INVOICE]))
    invoice = _first_item(root).find(f"{{{NS_INVOICE}}}invoice")
    assert invoice is not None
    header = invoice.find(f"{{{NS_INVOICE}}}invoiceHeader")
    assert header is not None
    assert _text(header, NS_INVOICE, "invoiceType") == "receivedInvoice"
    assert _text(header, NS_INVOICE, "date") == "2026-01-10"
    assert _text(header, NS_INVOICE, "dateTax") == "2026-01-31"
    assert _text(header, NS_INVOICE, "dateAccounting") == "2026-01-31"
    assert _text(header, NS_INVOICE, "dateDue") == "2026-01-24"
    assert _text(header, NS_INVOICE, "symVar") == "2026001"
    payment = header.find(
        f"{{{NS_INVOICE}}}paymentType/{{{NS_TYPE}}}paymentType"
    )
    assert payment is not None and payment.text == "draft"
    summary = invoice.find(f"{{{NS_INVOICE}}}invoiceSummary")
    assert summary is not None
    assert _text(summary, NS_TYPE, "priceTotal") == "12100.00"
    assert _text(summary, NS_TYPE, "priceVAT") == "2100.00"
    assert _text(summary, NS_TYPE, "priceWithoutVAT") == "10000.00"


def test_payment_type_cash_for_hotove() -> None:
    root = _root(build_data_pack([], [INVOICE.model_copy(update={"payment_method": "hotove"})]))
    invoice = _first_item(root).find(f"{{{NS_INVOICE}}}invoice")
    assert invoice is not None
    payment = invoice.find(
        f"{{{NS_INVOICE}}}invoiceHeader/{{{NS_INVOICE}}}paymentType"
        f"/{{{NS_TYPE}}}paymentType"
    )
    assert payment is not None and payment.text == "cash"


def test_accounting_date_override_shifts_period() -> None:
    options = DataPackOptions(accounting_date_override=date(2026, 2, 1))
    xml_text = build_data_pack([], [INVOICE], options)
    assert "2026-02-01" in xml_text
    assert "2026-01-31" not in xml_text


def test_duplicate_suppliers_imported_once() -> None:
    xml_text = build_data_pack([SUPPLIER, SUPPLIER], [INVOICE])
    assert f'"{SUPPLIER.id}"' in xml_text
    assert xml_text.count(str(SUPPLIER.id)) == 1
