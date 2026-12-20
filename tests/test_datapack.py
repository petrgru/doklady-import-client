"""dataPack XML builder: official element names, correlation ids, amounts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID
from xml.etree import ElementTree as ET

from doklady_import.connectors.pohoda.datapack import (
    APPLICATION_NAME,
    NS_ADDRESSBOOK,
    NS_DATA,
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
    item = root.find(f"{{{NS_DATA}}}dataPackItem")
    assert item is not None
    return item


def _text(element: ET.Element, ns: str, name: str) -> str | None:
    child = element.find(f"{{{ns}}}{name}")
    return child.text if child is not None else None


def test_envelope_and_item_ordering() -> None:
    xml_text = build_data_pack([SUPPLIER], [INVOICE], batch_ref="import-20260101-120000")
    assert xml_text.startswith('<?xml version="1.0" encoding="windows-1250"?>')
    root = _root(xml_text)
    assert root.tag == f"{{{NS_DATA}}}dataPack"
    # the mandatory dataPackType attributes; the id is the batch reference
    assert root.get("version") == "2.0"
    assert root.get("id") == "import-20260101-120000"
    assert root.get("application") == APPLICATION_NAME
    assert root.get("note") == "Import of 1 document(s)"
    items = root.findall(f"{{{NS_DATA}}}dataPackItem")
    assert [item.get("id") for item in items] == [str(SUPPLIER.id), str(INVOICE.id)]
    # dataPackItemType allows only id + version
    assert all(item.get("invalid") is None for item in items)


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
    home = summary.find(f"{{{NS_INVOICE}}}homeCurrency")
    assert home is not None
    # no vat_items breakdown -> the totals fall back to the basic-rate bucket
    assert _text(home, NS_TYPE, "priceHigh") == "10000.00"
    assert _text(home, NS_TYPE, "priceHighVAT") == "2100.00"
    assert _text(home, NS_TYPE, "priceHighSum") == "12100.00"
    assert home.find(f"{{{NS_TYPE}}}priceTotal") is None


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


def _invoice_header(root: ET.Element) -> ET.Element:
    invoice = _first_item(root).find(f"{{{NS_INVOICE}}}invoice")
    assert invoice is not None
    header = invoice.find(f"{{{NS_INVOICE}}}invoiceHeader")
    assert header is not None
    return header


def test_no_codes_means_no_accounting_or_classification_elements() -> None:
    root = _root(build_data_pack([], [INVOICE]))
    header = _invoice_header(root)
    assert header.find(f"{{{NS_INVOICE}}}accounting") is None
    assert header.find(f"{{{NS_INVOICE}}}classificationVAT") is None
    # the internal note carries the document URL when the server sent one
    assert header.find(f"{{{NS_INVOICE}}}intNote") is None


def test_document_url_goes_into_internal_note() -> None:
    invoice = INVOICE.model_copy(
        update={"document_url": "https://example.com/invoices/11111111-1111-1111-1111-111111111111"}
    )
    root = _root(build_data_pack([], [invoice]))
    header = _invoice_header(root)
    int_note = header.find(f"{{{NS_INVOICE}}}intNote")
    assert int_note is not None
    assert int_note.text is not None
    assert "https://example.com/invoices/" in int_note.text
    assert int_note.text.startswith("Doklady Import: 2026001")


def test_selected_codes_are_written_as_elements() -> None:
    invoice = INVOICE.model_copy(
        update={
            "erp_accounting_code": "013",
            "erp_classification_vat_code": "D",
        }
    )
    root = _root(build_data_pack([], [invoice]))
    header = _invoice_header(root)
    accounting = header.find(f"{{{NS_INVOICE}}}accounting")
    assert accounting is not None
    assert _text(accounting, NS_TYPE, "ids") == "013"
    assert accounting.find(f"{{{NS_TYPE}}}accountingType") is None
    vat_class = header.find(f"{{{NS_INVOICE}}}classificationVAT")
    assert vat_class is not None
    assert _text(vat_class, NS_TYPE, "ids") == "D"
    assert _text(vat_class, NS_TYPE, "classificationVATType") == "inland"


def test_without_fallback_option_writes_without_accounting() -> None:
    options = DataPackOptions(accounting_without_fallback=True)
    root = _root(build_data_pack([], [INVOICE], options))
    header = _invoice_header(root)
    accounting = header.find(f"{{{NS_INVOICE}}}accounting")
    assert accounting is not None
    assert _text(accounting, NS_TYPE, "accountingType") == "withoutAccounting"
    assert accounting.find(f"{{{NS_TYPE}}}ids") is None


def test_classification_vat_type_option_is_respected() -> None:
    options = DataPackOptions(classification_vat_type="nonSubsume")
    invoice = INVOICE.model_copy(update={"erp_classification_vat_code": "N"})
    root = _root(build_data_pack([], [invoice], options))
    header = _invoice_header(root)
    vat_class = header.find(f"{{{NS_INVOICE}}}classificationVAT")
    assert vat_class is not None
    assert _text(vat_class, NS_TYPE, "classificationVATType") == "nonSubsume"


def _home(invoice: InvoiceData) -> ET.Element:
    root = _root(build_data_pack([], [invoice]))
    invoice_el = _first_item(root).find(f"{{{NS_INVOICE}}}invoice")
    assert invoice_el is not None
    home = invoice_el.find(
        f"{{{NS_INVOICE}}}invoiceSummary/{{{NS_INVOICE}}}homeCurrency"
    )
    assert home is not None
    return home


def test_home_currency_buckets_per_vat_rate() -> None:
    invoice = INVOICE.model_copy(
        update={
            "total_price": Decimal("1050"),
            "total_vat": Decimal("50"),
            "total_without_vat": Decimal("1000"),
            "vat_items": [
                {"vat_rate": "21%", "base_price": "500", "tax_price": "105",
                 "total_price": "605"},
                {"vat_rate": "15%", "base_price": "300", "tax_price": "45",
                 "total_price": "345"},
                {"vat_rate": "MPO", "base_price": "100", "tax_price": "0",
                 "total_price": "100"},
            ],
        }
    )
    home = _home(invoice)
    # the highest positive rate is the basic-rate bucket, the lowest the reduced one
    assert _text(home, NS_TYPE, "priceHigh") == "500.00"
    assert _text(home, NS_TYPE, "priceHighVAT") == "105.00"
    assert _text(home, NS_TYPE, "priceHighSum") == "605.00"
    assert _text(home, NS_TYPE, "priceLow") == "300.00"
    assert _text(home, NS_TYPE, "priceLowVAT") == "45.00"
    assert _text(home, NS_TYPE, "priceLowSum") == "345.00"
    # MPO (reverse charge) has no VAT to report
    assert _text(home, NS_TYPE, "priceNone") == "100.00"
    assert home.find(f"{{{NS_TYPE}}}priceNoneVAT") is None


def test_home_currency_single_rate_collapses_to_high() -> None:
    invoice = INVOICE.model_copy(
        update={
            "vat_items": [
                {"vat_rate": "21%", "base_price": "10000", "tax_price": "2100",
                 "total_price": "12100"},
            ]
        }
    )
    home = _home(invoice)
    assert _text(home, NS_TYPE, "priceHigh") == "10000.00"
    assert home.find(f"{{{NS_TYPE}}}priceLow") is None


def test_home_currency_zero_vat_goes_to_none_bucket() -> None:
    invoice = INVOICE.model_copy(
        update={
            "total_price": Decimal("10000"),
            "total_vat": Decimal("0"),
            "total_without_vat": Decimal("10000"),
        }
    )
    home = _home(invoice)
    assert _text(home, NS_TYPE, "priceNone") == "10000.00"
    assert home.find(f"{{{NS_TYPE}}}priceHigh") is None


def test_partner_identity_references_synced_supplier_by_id() -> None:
    supplier = SUPPLIER.model_copy(update={"erp_remote_id": "123"})
    invoice = INVOICE.model_copy(update={"supplier": supplier})
    root = _root(build_data_pack([], [invoice]))
    header = _invoice_header(root)
    partner = header.find(f"{{{NS_INVOICE}}}partnerIdentity")
    assert partner is not None
    assert _text(partner, NS_TYPE, "id") == "123"
    # partnerIdentity is a typ:address; the address form is the fallback only
    assert partner.find(f"{{{NS_TYPE}}}address") is None


def test_partner_identity_falls_back_to_address() -> None:
    supplier = SUPPLIER.model_copy(update={"erp_remote_id": "A-42"})
    invoice = INVOICE.model_copy(update={"supplier": supplier})
    root = _root(build_data_pack([], [invoice]))
    header = _invoice_header(root)
    partner = header.find(f"{{{NS_INVOICE}}}partnerIdentity")
    assert partner is not None
    address = partner.find(f"{{{NS_TYPE}}}address")
    assert address is not None
    assert _text(address, NS_TYPE, "company") == "Dodavatel a.s."
    assert partner.find(f"{{{NS_TYPE}}}ids") is None


def test_envelope_ico_comes_from_the_caller() -> None:
    xml_text = build_data_pack([], [INVOICE], ico="06846904")
    root = _root(xml_text)
    assert root.get("ico") == "06846904"
