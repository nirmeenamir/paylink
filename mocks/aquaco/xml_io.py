from typing import Any
from xml.etree import ElementTree
from xml.sax.saxutils import escape

SOAPENV_NS = "http://schemas.xmlsoap.org/soap/envelope/"
AQUA_NS = "http://aquaco.example/water"


def parse_request(raw: bytes) -> tuple[str | None, dict[str, str]] | None:
    if not raw or b"<!doctype" in raw.lower():
        return None

    try:
        root = ElementTree.fromstring(raw)
    except (ElementTree.ParseError, LookupError, UnicodeError):
        return None

    if root.tag != f"{{{SOAPENV_NS}}}Envelope":
        return None
    body = root.find(f"{{{SOAPENV_NS}}}Body")
    if body is None or not len(body):
        return None

    operation_element = body[0]
    operation = (
        operation_element.tag.rsplit("}", 1)[-1]
        if operation_element.tag.startswith(f"{{{AQUA_NS}}}")
        else None
    )
    fields = {
        child.tag.rsplit("}", 1)[-1]: (child.text or "").strip()
        for child in operation_element
        if child.tag.startswith(f"{{{AQUA_NS}}}")
    }
    return operation, fields


def build_response(operation_response: str, elements: list[tuple[str, str]]) -> bytes:
    fields = "".join(
        f"<aqua:{name}>{escape(value)}</aqua:{name}>" for name, value in elements
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<soapenv:Envelope xmlns:soapenv="{SOAPENV_NS}" xmlns:aqua="{AQUA_NS}">'
        "<soapenv:Body>"
        f"<aqua:{operation_response}>{fields}</aqua:{operation_response}>"
        "</soapenv:Body></soapenv:Envelope>"
    )
    return document.encode("utf-8")


def extract_transaction_ref(body: Any) -> str | None:
    if not isinstance(body, str):
        return None
    try:
        parsed = parse_request(body.encode("utf-8"))
    except UnicodeError:
        return None
    if parsed is None:
        return None
    return parsed[1].get("TransactionRef") or None
