"""Parser of the Pohoda XML import response.

A file import writes a per-item response back. Two shapes are accepted and
tolerated on purpose (installations differ by Pohoda version):

* ``responsePackItem`` – the mServer ``responsePack`` style
* ``importDetails/detail`` – the file-import style described at
  api.stormware.cz (Podrobnosti zpracovani XML)

An item is considered imported when it carries no ``error``-typed message
and is not flagged ``invalid="true"``. The ERP record id/code is taken from
the first identifier-like child element (``idAddressBook``, ``idInvoice``,
``id``/``ids``).
"""

from __future__ import annotations

from dataclasses import dataclass
from xml.etree import ElementTree as ET

from doklady_import.connectors.pohoda.datapack import element_name

_ID_ELEMENTS = (
    "idaddressbook",
    "idinvoice",
    "idorder",
    "idintdoc",
    "iddoc",
    "ids",
    "id",
    "code",
    "value",
)
# record elements carry the new/existing ERP id in their ``id`` attribute
_RECORD_ELEMENTS = {
    "invoice",
    "addressbook",
    "order",
    "receivedinvoice",
    "intelledoc",
    "magazine",
    "maxidoc",
    "offer",
}
_ERROR_TYPES = {"error", "fatalerror", "fatal", "err"}


@dataclass(frozen=True)
class ResponseItem:
    """Outcome of one dataPackItem, correlated by ``id``."""

    correlation_id: str
    ok: bool
    message: str | None = None
    remote_id: str | None = None


def parse_response_pack(xml_text: str) -> list[ResponseItem]:
    root = ET.fromstring(xml_text)
    items: list[ResponseItem] = []
    for element in root.iter():
        name = element_name(element)
        if name in ("responsePackItem", "detail", "item"):
            items.append(_one(element))
    return items


def _one(element: ET.Element) -> ResponseItem:
    correlation_id = element.get("id") or ""
    state_error = (element.get("invalid") or "").lower() == "true"
    status_attr = (element.get("status") or "").lower()
    if status_attr in _ERROR_TYPES:
        state_error = True
    error_text: str | None = None
    other_text: str | None = None
    for child in element.iter():
        name = element_name(child).lower()
        text = (child.text or "").strip()
        if name == "message" and text:
            kind = (child.get("type") or "info").lower()
            if kind in _ERROR_TYPES:
                error_text = error_text or text
            else:
                other_text = other_text or text
        elif name in ("state", "status") and text:
            if text.lower() in _ERROR_TYPES:
                state_error = True
            else:
                other_text = other_text or text
    message = error_text or (other_text if state_error else None) or (
        "doklad označen za neplatný" if state_error and not other_text else None
    )
    ok = not state_error
    return ResponseItem(
        correlation_id=correlation_id,
        ok=ok,
        message=message,
        remote_id=_remote_id(element),
    )


def _remote_id(element: ET.Element) -> str | None:
    for child in element.iter():
        if child is element:
            continue
        name = element_name(child).lower()
        if name in _RECORD_ELEMENTS:
            record_id = child.get("id") or ""
            if record_id and record_id != "0":
                return record_id
        text = (child.text or "").strip()
        if name in _ID_ELEMENTS and text and "<" not in text:
            return text
    return None
