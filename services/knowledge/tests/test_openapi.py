from typing import Any

from prosa_knowledge.chunking import chunk_markdown
from prosa_knowledge.openapi import render_openapi

SPEC: dict[str, Any] = {
    "openapi": "3.1.0",
    "info": {"title": "Vintém Payments API", "version": "v1", "description": "Amounts are minor units."},
    "tags": [
        {"name": "Payments", "description": "Pix charges and card payments."},
        {"name": "Sandbox", "description": "Act as the payer."},
    ],
    "components": {
        "securitySchemes": {
            "apiKey": {"type": "http", "scheme": "bearer", "description": "Merchant API key."},
            "adminToken": {
                "type": "apiKey",
                "in": "header",
                "name": "X-Admin-Token",
                "description": "Operator.",
            },
        },
        "schemas": {
            "RefundRequest": {
                "type": "object",
                "properties": {"amountMinor": {"type": "integer", "format": "int64"}},
            },
            "PaymentResponse": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["AUTHORIZED", "CAPTURED", "REFUNDED"]},
                    "pix": {"$ref": "#/components/schemas/Pix"},
                    "items": {"type": "array", "items": {"$ref": "#/components/schemas/PaymentResponse"}},
                },
            },
        },
    },
    "security": [{"apiKey": []}],
    "paths": {
        "/payments/{id}/refunds": {
            "post": {
                "summary": "Refund part or all of a captured payment",
                "tags": ["Payments"],
                "parameters": [
                    {
                        "in": "path",
                        "name": "id",
                        "required": True,
                        "schema": {"type": "string", "format": "uuid"},
                    },
                    {
                        "in": "header",
                        "name": "Idempotency-Key",
                        "required": True,
                        "schema": {"type": "string"},
                    },
                ],
                "requestBody": {
                    "content": {
                        "application/json": {"schema": {"$ref": "#/components/schemas/RefundRequest"}}
                    }
                },
                "responses": {
                    "200": {
                        "description": "The payment after the operation",
                        "headers": {"Idempotent-Replayed": {"description": "true on a replay"}},
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/PaymentResponse"}}
                        },
                    },
                    "default": {"description": "Error, as an RFC 9457 problem document"},
                },
            }
        },
        "/sandbox/pix/{txid}/pay": {
            "post": {"tags": ["Sandbox"], "security": [], "responses": {"204": {"description": "Paid"}}}
        },
        "/health": {"get": {"responses": {"200": {"description": "Up"}}}},
    },
}


def test_title_description_and_authentication() -> None:
    text = render_openapi(SPEC)
    assert text.startswith("# Vintém Payments API\n\nAmounts are minor units.")
    assert "## Authentication" in text
    assert "X-Admin-Token" in text and "Merchant API key." in text


def test_operation_section() -> None:
    text = render_openapi(SPEC)
    section = text.split("### POST /payments/{id}/refunds", 1)[1].split("\n### ", 1)[0]
    assert "Refund part or all of a captured payment" in section
    assert "`id` (path, required): string, uuid" in section
    assert "`Idempotency-Key` (header, required): string" in section
    assert "Request body: `RefundRequest`" in section
    assert "`200`: The payment after the operation. Body: `PaymentResponse`." in section
    assert "header `Idempotent-Replayed`: true on a replay" in section
    assert "Authentication: `apiKey`" in section


def test_operations_grouped_under_their_tag() -> None:
    text = render_openapi(SPEC)
    assert (
        text.index("## Payments") < text.index("### POST /payments/{id}/refunds") < text.index("## Sandbox")
    )
    assert "Pix charges and card payments." in text
    sandbox = text.split("### POST /sandbox/pix/{txid}/pay", 1)[1].split("\n### ", 1)[0]
    assert "Authentication: none" in sandbox
    assert text.index("## Other") < text.index("### GET /health")


def test_schemas_list_properties_and_enums() -> None:
    text = render_openapi(SPEC)
    schema = text.split("### PaymentResponse", 1)[1]
    assert "`status`: string, one of `AUTHORIZED`, `CAPTURED`, `REFUNDED`" in schema
    assert "`amountMinor`: integer, int64" in text.split("### RefundRequest", 1)[1]


def test_ref_is_named_not_expanded() -> None:
    # A self-reference and a reference to a schema that does not exist render as names.
    schema = render_openapi(SPEC).split("### PaymentResponse", 1)[1]
    assert "`pix`: `Pix`" in schema
    assert "`items`: array of `PaymentResponse`" in schema


def test_rendered_document_chunks_per_operation() -> None:
    chunks = chunk_markdown(render_openapi(SPEC), title="Vintém Payments API")
    headings = [c.heading for c in chunks]
    assert "Vintém Payments API > Payments > POST /payments/{id}/refunds" in headings
    assert "Vintém Payments API > Schemas > PaymentResponse" in headings


def _with_path(item: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"openapi": "3.1.0", "info": {"title": "T"}, "paths": {"/things/{id}": item}, **extra}


def test_ref_parameters_responses_and_bodies_render_by_name() -> None:
    spec = _with_path(
        {
            "parameters": [{"in": "path", "name": "id", "required": True, "schema": {"type": "string"}}],
            "get": {
                "parameters": [{"$ref": "#/components/parameters/Page"}],
                "requestBody": {"$ref": "#/components/requestBodies/Thing"},
                "responses": {"404": {"$ref": "#/components/responses/NotFound"}},
            },
        }
    )
    section = render_openapi(spec).split("### GET /things/{id}", 1)[1]
    assert "`id` (path, required): string" in section  # declared on the path item
    assert "- `Page`" in section
    assert "Request body: `Thing`" in section
    assert "`404`: `NotFound`." in section


def test_openapi_31_type_lists_render_as_alternatives() -> None:
    spec = _with_path({}, components={"schemas": {"S": {"properties": {"n": {"type": ["string", "null"]}}}}})
    assert "`n`: string or null" in render_openapi(spec)
