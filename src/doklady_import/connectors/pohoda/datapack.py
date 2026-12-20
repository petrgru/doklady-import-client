"""Pohoda XML v2 ``dataPack`` builder (file-based import, no mServer).

The namespaces are the ones Stormware actually serves and Pohoda's MSXML
validator enforces them strictly, so a mismatch is a hard failure and not a
warning:

* the envelope is ``data.xsd`` (``dat:``) – the ``dataPack.xsd`` URL 404s, so
  Pohoda cannot bind the prefixes and reports the first ``type.xsd`` element
  (``typ:address``) as "used in the schema but not declared";
* the address book is ``addressbook.xsd`` – lowercase, because the file served
  under the capitalised URL declares the lowercase ``targetNamespace``;
* invoices are ``invoice.xsd``, common types (address, amounts) ``type.xsd``.

The envelope also needs the mandatory ``id``/``application``/``note``
attributes (its ``id`` is the batch reference, written back into the response
file); ``dataPackItem`` must not carry ``invalid`` (the type allows ``id`` and
``version`` only). Amounts use two decimals and live in
``invoiceSummary/homeCurrency`` buckets – ``priceNone`` for 0 %, then
``priceLow*``/``priceHigh*``/``price3*`` for the lowest, highest and middle
positive VAT rates – because ``typeCurrencyHome`` has no generic total
elements. Every ``dataPackItem`` carries the local record UUID in ``id`` so the
import response can be correlated (see
:mod:`doklady_import.connectors.pohoda.response`). The document is declared
``windows-1250`` as Pohoda requires.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from xml.etree import ElementTree as ET

from doklady_import.core.api import InvoiceData, SupplierData
from doklady_import.core.config import PohodaSettings

NS_DATA = "http://www.stormware.cz/schema/version_2/data.xsd"
NS_TYPE = "http://www.stormware.cz/schema/version_2/type.xsd"
NS_ADDRESSBOOK = "http://www.stormware.cz/schema/version_2/addressbook.xsd"
NS_INVOICE = "http://www.stormware.cz/schema/version_2/invoice.xsd"

# the application name the import log shows in the "Aplikace" column
APPLICATION_NAME = "Doklady Import"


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


# `invoiceSummary/homeCurrency` is a `typ:typeCurrencyHome` `all` of buckets:
# `priceNone` (0 %), `priceLow`/`priceHigh`/`price3` (reduced / basic /
# intermediate rate) each with their `…VAT` and `…Sum` siblings. There is no
# generic total element, so the per-rate breakdown has to be bucketed.
_VAT_BUCKETS = ("none", "low", "high", "3")
_RATE_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)")


def _parse_rate(label: object) -> float | None:
    """Numeric VAT rate of a label; `None` for "MPO"/blank (reverse charge)."""
    if not isinstance(label, str):
        return None
    match = _RATE_RE.match(label)
    return float(match.group(1).replace(",", ".")) if match else None


def _home_currency(invoice: InvoiceData) -> ET.Element:
    """`invoiceSummary/homeCurrency` bucketed from the per-rate VAT breakdown.

    Zero-rate and "MPO" (reverse-charge) lines go to `priceNone`; the lowest
    positive rate to `priceLow`, the highest to `priceHigh`, the rest to
    `price3`. Without a breakdown the totals fall back to the basic rate (or
    `priceNone` when there is no VAT).
    """
    buckets: dict[str, list[Decimal]] = {
        name: [Decimal("0"), Decimal("0"), Decimal("0")] for name in _VAT_BUCKETS
    }

    def add(name: str, base: Decimal, vat: Decimal, total: Decimal) -> None:
        target = buckets[name]
        target[0] += base
        target[1] += vat
        target[2] += total

    positive: list[tuple[float, Decimal, Decimal, Decimal]] = []
    for item in invoice.vat_items:
        base = _decimal(item.get("base_price"))
        vat = _decimal(item.get("tax_price"))
        total = _decimal(item.get("total_price"))
        rate = _parse_rate(item.get("vat_rate"))
        if rate is None or rate <= 0:
            add("none", base, vat, total)
        else:
            positive.append((rate, base, vat, total))

    if positive:
        by_rate: dict[float, list[tuple[Decimal, Decimal, Decimal]]] = {}
        for rate, base, vat, total in positive:
            by_rate.setdefault(rate, []).append((base, vat, total))
        distinct = sorted(by_rate)
        lowest, highest = distinct[0], distinct[-1]
        for rate, group in by_rate.items():
            name = "high" if rate == highest else "low" if rate == lowest else "3"
            for base, vat, total in group:
                add(name, base, vat, total)
    elif invoice.total_vat and invoice.total_vat > 0:
        add(
            "high",
            invoice.total_without_vat or Decimal("0"),
            invoice.total_vat,
            invoice.total_price or Decimal("0"),
        )
    elif invoice.total_without_vat and invoice.total_without_vat > 0:
        add(
            "none",
            invoice.total_without_vat,
            Decimal("0"),
            invoice.total_price or Decimal("0"),
        )

    home = _el(NS_INVOICE, "homeCurrency")
    for name in _VAT_BUCKETS:
        base, vat, total = buckets[name]
        if base == 0 and vat == 0 and total == 0:
            continue
        base_name = f"price{name.capitalize() if name != '3' else '3'}"
        _text(home, NS_TYPE, base_name, _amount(base))
        if name == "none":
            continue  # 0 % lines carry no VAT to report
        _text(home, NS_TYPE, f"{base_name}VAT", _amount(vat))
        _text(home, NS_TYPE, f"{base_name}Sum", _amount(total))
    return home


def _decimal(value: object) -> Decimal:
    """A JSON vat_item amount as Decimal; unparsable values are 0."""
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (ArithmeticError, ValueError):  # malformed payload line -> 0
        return Decimal("0")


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
    # `partnerIdentity` is a `typ:address`, so a previously synced supplier is
    # referenced by its numeric Pohoda id (`typ:id`, a positive integer); the
    # non-numeric/absent remote id falls back to the plain address form.
    remote = invoice.supplier.erp_remote_id
    if remote and remote.isdigit() and int(remote) >= 1:
        _text(partner, NS_TYPE, "id", remote)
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
    summary.append(_home_currency(invoice))
    return root


def build_data_pack(
    suppliers: list[SupplierData],
    invoices: list[InvoiceData],
    options: DataPackOptions | None = None,
    *,
    batch_ref: str | None = None,
    ico: str | None = None,
) -> str:
    """Serialise one import batch; suppliers must precede their invoices.

    The envelope `id` is the batch reference (Pohoda writes it back into the
    response file); `ico` is the accounting unit the batch is meant for, when
    the local Pohoda settings know it.
    """
    opts = options or DataPackOptions()
    ET.register_namespace("dat", NS_DATA)
    ET.register_namespace("typ", NS_TYPE)
    ET.register_namespace("adb", NS_ADDRESSBOOK)
    ET.register_namespace("inv", NS_INVOICE)
    pack = _el(NS_DATA, "dataPack")
    pack.set("version", "2.0")
    pack.set("id", batch_ref or f"client-{date.today():%Y%m%d}")
    pack.set("application", APPLICATION_NAME)
    pack.set("note", f"Import of {len(invoices)} document(s)")
    if ico:
        pack.set("ico", ico)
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
    """One batch row; `dataPackItemType` allows the `id` + `version` only."""
    item = _sub(pack, NS_DATA, "dataPackItem")
    item.set("id", correlation_id)
    item.set("version", "2.0")
    return item


def element_name(element: ET.Element) -> str:
    """Local name of an element with the namespace stripped."""
    return element.tag.rsplit("}", 1)[-1]
