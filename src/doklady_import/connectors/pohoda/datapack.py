"""Pohoda XML v2 ``dataPack`` builder (file-based import, no mServer).

Element names follow the official Stormware import examples
(api.stormware.cz – Podporovaná data pro import):

* address book: ``adb:addressbook`` + ``adb:addressbookHeader/identity``
  with ``typ:address`` and ``adb:addressbookAccount``
* invoices: ``inv:invoice`` with ``inv:invoiceHeader``
  (``invoiceType`` = ``receivedInvoice``, totals in ``inv:invoiceSummary``)

Every ``dataPackItem`` carries the local record UUID in ``id`` so the import
response can be correlated. Amounts use two decimals and the document is
declared ``windows-1250`` as Pohoda requires. The response of a file import
lists results per item – see :mod:`doklady_import.connectors.pohoda.response`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from xml.etree import ElementTree as ET

from doklady_import.core.api import InvoiceData, SupplierData
from doklady_import.core.config import PohodaSettings

NS_DATA_PACK = "http://www.stormware.cz/schema/version_2/dataPack.xsd"
NS_TYPE = "http://www.stormware.cz/schema/version_2/type.xsd"
NS_ADDRESSBOOK = "http://www.stormware.cz/schema/version_2/addressBook.xsd"
NS_INVOICE = "http://www.stormware.cz/schema/version_2/invoice.xsd"


@dataclass(frozen=True)
class DataPackOptions:
    """Tunable mapping between the server payload and Pohoda codes."""

    invoice_type_code: str = "001"
    payment_type_map: Mapping[str, str] = field(
        default_factory=lambda: {
            "splatna": "draft",
            "zaplacena": "draft",
            "inkasem": "draft",
            "hotove": "cash",
        }
    )
    default_payment_type: str = "draft"
    # forces the accounting date on every document (period-shift retry)
    accounting_date_override: date | None = None
    # write accountingType="withoutAccounting" when no code is selected
    # (otherwise the accounting element is omitted and Pohoda applies its
    # own per-company default)
    accounting_without_fallback: bool = False
    # value of the classificationVATType element written with every selected
    # VAT classification code (inland | nonSubsume)
    classification_vat_type: str = "inland"

    @classmethod
    def from_settings(cls, settings: PohodaSettings) -> DataPackOptions:
        return cls(
            invoice_type_code=settings.invoice_type_code,
            payment_type_map=settings.payment_type_map,
            default_payment_type=settings.default_payment_type,
            accounting_without_fallback=settings.accounting_without_fallback,
            classification_vat_type=settings.classification_vat_type,
        )


def _el(ns: str, name: str) -> ET.Element:
    return ET.Element(f"{{{ns}}}{name}")


def _sub(parent: ET.Element, ns: str, name: str) -> ET.Element:
    return ET.SubElement(parent, f"{{{ns}}}{name}")


def _text(parent: ET.Element, ns: str, name: str, value: str) -> ET.Element:
    element = _sub(parent, ns, name)
    element.text = value
    return element


def _amount(value: Decimal | None) -> str:
    if value is None:
        return "0.00"
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _addressbook(supplier: SupplierData) -> ET.Element:
    addressbook = _el(NS_ADDRESSBOOK, "addressbook")
    addressbook.set("version", "2.0")
    header = _sub(addressbook, NS_ADDRESSBOOK, "addressbookHeader")
    identity = _sub(header, NS_ADDRESSBOOK, "identity")
    address = _sub(identity, NS_TYPE, "address")
    _text(address, NS_TYPE, "company", supplier.name or supplier.ico or "?")
    if supplier.ico:
        _text(address, NS_TYPE, "ico", supplier.ico)
    if supplier.dic:
        _text(address, NS_TYPE, "dic", supplier.dic)
    account = next((row for row in supplier.bank_accounts if row.account), None)
    iban = next((row.iban for row in supplier.bank_accounts if row.iban), None)
    if account or iban:
        accounts = _sub(addressbook, NS_ADDRESSBOOK, "addressbookAccount")
        item = _sub(accounts, NS_ADDRESSBOOK, "accountItem")
        if account and account.account:
            number, _, bank_code = account.account.partition("/")
            _text(item, NS_ADDRESSBOOK, "accountNumber", number)
            if bank_code:
                _text(item, NS_ADDRESSBOOK, "bankCode", bank_code)
        elif iban is not None:
            _text(item, NS_ADDRESSBOOK, "accountNumber", iban)
        _text(item, NS_ADDRESSBOOK, "defaultAccount", "true")
    return addressbook


def _payment_type(invoice: InvoiceData, options: DataPackOptions) -> str:
    method = (invoice.payment_method or "").lower()
    return options.payment_type_map.get(method, options.default_payment_type)


def _accounting_date(invoice: InvoiceData, options: DataPackOptions) -> date:
    """Accounting-period date: KH date unless the period policy overrides it."""
    return (
        options.accounting_date_override
        or invoice.kh_date
        or invoice.issue_date
        or date.today()
    )


def _invoice(invoice: InvoiceData, options: DataPackOptions) -> ET.Element:
    root = _el(NS_INVOICE, "invoice")
    root.set("version", "2.0")
    header = _sub(root, NS_INVOICE, "invoiceHeader")
    _text(header, NS_INVOICE, "invoiceType", "receivedInvoice")
    accounting = _accounting_date(invoice, options)
    _text(
        header,
        NS_INVOICE,
        "date",
        invoice.issue_date.isoformat() if invoice.issue_date else accounting.isoformat(),
    )
    _text(header, NS_INVOICE, "dateTax", accounting.isoformat())
    _text(header, NS_INVOICE, "dateAccounting", accounting.isoformat())
    if invoice.due_date:
        _text(header, NS_INVOICE, "dateDue", invoice.due_date.isoformat())
    partner = _sub(header, NS_INVOICE, "partnerIdentity")
    if invoice.supplier.erp_remote_id:
        _text(partner, NS_TYPE, "ids", invoice.supplier.erp_remote_id)
    else:
        address = _sub(partner, NS_TYPE, "address")
        _text(address, NS_TYPE, "company", invoice.supplier.name or "")
        if invoice.supplier.ico:
            _text(address, NS_TYPE, "ico", invoice.supplier.ico)
    if invoice.variable_symbol:
        _text(header, NS_INVOICE, "symVar", invoice.variable_symbol)
    payment = _sub(header, NS_INVOICE, "paymentType")
    _text(payment, NS_TYPE, "paymentType", _payment_type(invoice, options))
    label = invoice.invoice_number or str(invoice.id)
    _text(header, NS_INVOICE, "text", f"Doklady Import: {label}")
    if invoice.erp_accounting_code:
        acc = _sub(header, NS_INVOICE, "accounting")
        _text(acc, NS_TYPE, "ids", invoice.erp_accounting_code)
    elif options.accounting_without_fallback:
        acc = _sub(header, NS_INVOICE, "accounting")
        _text(acc, NS_TYPE, "accountingType", "withoutAccounting")
    if invoice.erp_classification_vat_code:
        vat_class = _sub(header, NS_INVOICE, "classificationVAT")
        _text(vat_class, NS_TYPE, "ids", invoice.erp_classification_vat_code)
        _text(
            vat_class,
            NS_TYPE,
            "classificationVATType",
            options.classification_vat_type,
        )
    if invoice.document_url:
        _text(
            header,
            NS_INVOICE,
            "intNote",
            f"Doklady Import: {label}\n{invoice.document_url}",
        )
    summary = _sub(root, NS_INVOICE, "invoiceSummary")
    _text(summary, NS_TYPE, "priceWithoutVAT", _amount(invoice.total_without_vat))
    _text(summary, NS_TYPE, "priceVAT", _amount(invoice.total_vat))
    _text(summary, NS_TYPE, "priceTotal", _amount(invoice.total_price))
    return root


def build_data_pack(
    suppliers: list[SupplierData],
    invoices: list[InvoiceData],
    options: DataPackOptions | None = None,
) -> str:
    """Serialise one import batch; suppliers must precede their invoices."""
    opts = options or DataPackOptions()
    ET.register_namespace("", NS_DATA_PACK)
    ET.register_namespace("typ", NS_TYPE)
    ET.register_namespace("adb", NS_ADDRESSBOOK)
    ET.register_namespace("inv", NS_INVOICE)
    pack = _el(NS_DATA_PACK, "dataPack")
    pack.set("version", "2.0")
    seen: set[str] = set()
    for supplier in suppliers:
        if supplier.id is None or str(supplier.id) in seen:
            continue
        seen.add(str(supplier.id))
        _item(pack, str(supplier.id)).append(_addressbook(supplier))
    for invoice in invoices:
        _item(pack, str(invoice.id)).append(_invoice(invoice, opts))
    body = ET.tostring(pack, encoding="unicode")
    return f'<?xml version="1.0" encoding="windows-1250"?>\n{body}'


def _item(pack: ET.Element, correlation_id: str) -> ET.Element:
    item = _sub(pack, NS_DATA_PACK, "dataPackItem")
    item.set("id", correlation_id)
    item.set("invalid", "false")
    item.set("version", "2.0")
    return item


def element_name(element: ET.Element) -> str:
    """Local name of an element with the namespace stripped."""
    return element.tag.rsplit("}", 1)[-1]
