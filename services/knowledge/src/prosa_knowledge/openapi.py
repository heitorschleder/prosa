"""Render an OpenAPI 3 document as markdown the chunker can split: a section per operation and schema.

The corpus keeps the upstream JSON verbatim; this runs when the document is loaded. Each operation
becomes a `### METHOD /path` section under its first tag, so a passage is one endpoint with its
parameters, body and responses. `$ref`s are written as the schema's name and never expanded: the
schema has its own section under "Schemas", and a cyclic or dangling reference cannot recurse.
"""

from __future__ import annotations

from typing import Any

_METHODS = ("get", "post", "put", "patch", "delete", "head", "options", "trace")


def render_openapi(spec: dict[str, Any]) -> str:
    info = spec.get("info", {})
    out: list[str] = [f"# {info.get('title', 'API')}"]
    if info.get("description"):
        out.append(info["description"])

    schemes = spec.get("components", {}).get("securitySchemes", {})
    if schemes:
        out.append("## Authentication")
        out.append("\n".join(f"- `{name}`: {_scheme(s)}" for name, s in schemes.items()))

    default_security = spec.get("security", [])
    tag_text = {t["name"]: t.get("description", "") for t in spec.get("tags", [])}
    by_tag: dict[str, list[str]] = {name: [] for name in tag_text}
    for path, item in spec.get("paths", {}).items():
        for method in _METHODS:
            if method in item:
                op = item[method]
                tag = (op.get("tags") or ["Other"])[0]
                params = _merge_parameters(item.get("parameters", []), op.get("parameters", []))
                by_tag.setdefault(tag, []).append(_operation(method, path, op, params, default_security))

    for tag, operations in by_tag.items():
        if not operations:
            continue
        out.append(f"## {tag}")
        if tag_text.get(tag):
            out.append(tag_text[tag])
        out.extend(operations)

    schemas = spec.get("components", {}).get("schemas", {})
    if schemas:
        out.append("## Schemas")
        for name, schema in schemas.items():
            out.append(_schema(name, schema))
    return "\n\n".join(out) + "\n"


def _scheme(s: dict[str, Any]) -> str:
    if s.get("type") == "apiKey":
        where = f"`{s.get('name')}` {s.get('in', 'header')}"
    elif s.get("type") == "http":
        where = f"HTTP {s.get('scheme', '')}".rstrip()
    else:
        where = str(s.get("type", ""))
    return f"{where}. {s['description']}" if s.get("description") else where


def _merge_parameters(path_level: list[dict[str, Any]], own: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Path-item parameters apply to every operation; the operation's own win on (name, in)."""

    def key(p: dict[str, Any]) -> tuple[str, str]:
        return (p["$ref"], "") if "$ref" in p else (p["name"], p.get("in", ""))

    merged = {key(p): p for p in path_level}
    merged.update({key(p): p for p in own})
    return list(merged.values())


def _operation(
    method: str,
    path: str,
    op: dict[str, Any],
    params: list[dict[str, Any]],
    default_security: list[dict[str, Any]],
) -> str:
    lines = [f"### {method.upper()} {path}"]
    for key in ("summary", "description"):
        if op.get(key):
            lines += ["", op[key]]
    security = op.get("security", default_security)
    names = [name for requirement in security for name in requirement]
    lines += ["", "Authentication: " + (", ".join(f"`{n}`" for n in names) if names else "none")]
    if params:
        lines += ["", "Parameters:"]
        for p in params:
            if "$ref" in p:
                lines.append(f"- {_ref_name(p)}")
                continue
            flags = p.get("in", "")
            if p.get("required"):
                flags += ", required"
            desc = f" {p['description']}" if p.get("description") else ""
            lines.append(f"- `{p['name']}` ({flags}): {_type(p.get('schema', {}))}{desc}")
    body = _content_schema(op.get("requestBody", {}))
    if body:
        lines += ["", f"Request body: {body}"]
    responses = op.get("responses", {})
    if responses:
        lines += ["", "Responses:"]
        for code, response in responses.items():
            if "$ref" in response:
                lines.append(f"- `{code}`: {_ref_name(response)}.")
                continue
            line = f"- `{code}`: {response.get('description', '').rstrip('.')}."
            schema = _content_schema(response)
            if schema:
                line += f" Body: {schema}."
            lines.append(line)
            for header, h in response.get("headers", {}).items():
                lines.append(f"  - header `{header}`: {h.get('description', '')}")
    return "\n".join(lines)


def _ref_name(obj: dict[str, Any]) -> str:
    return f"`{obj['$ref'].rsplit('/', 1)[-1]}`"


def _content_schema(holder: dict[str, Any]) -> str:
    if "$ref" in holder:
        return _ref_name(holder)
    for media in holder.get("content", {}).values():
        if "schema" in media:
            return _type(media["schema"])
    return ""


def _type(schema: dict[str, Any]) -> str:
    if "$ref" in schema:
        return _ref_name(schema)
    kind = schema.get("type", "object")
    if isinstance(kind, list):  # OpenAPI 3.1: ["string", "null"]
        kind = " or ".join(str(k) for k in kind)
    if kind == "array":
        return f"array of {_type(schema.get('items', {}))}"
    text = f"{kind}, {schema['format']}" if schema.get("format") else str(kind)
    if schema.get("enum"):
        text += ", one of " + ", ".join(f"`{v}`" for v in schema["enum"])
    return text


def _schema(name: str, schema: dict[str, Any]) -> str:
    lines = [f"### {name}"]
    if schema.get("description"):
        lines += ["", schema["description"]]
    props = schema.get("properties", {})
    if props:
        lines.append("")
        lines += [f"- `{p}`: {_type(s)}" for p, s in props.items()]
    else:
        lines += ["", _type(schema)]
    return "\n".join(lines)
