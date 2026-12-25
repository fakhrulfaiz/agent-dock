"""JSON in and out: what an agent `takes` and `returns`, as said in agent.yaml. See docs/use-from-your-app.md."""

from __future__ import annotations

import json
import re

import jsonschema

WORDS = {
    "text": {"type": "string"}, "number": {"type": "number"}, "whole number": {"type": "integer"}, "yes or no": {"type": "boolean"},
    "list": {"type": "array"}, "object": {"type": "object"},
}
KINDS = {"string": "text", "number": "a number", "integer": "a whole number", "boolean": "true or false", "array": "a list", "object": "an object", "null": "null"}
FENCED = re.compile(r"\s*```(?:json)?\s*\n(.*?)\n\s*```\s*", re.DOTALL)


def read(value, name: str) -> dict | None:
    """A JSON Schema, from one or from the short form `amount: number`."""
    if value is None:
        return None
    if not isinstance(value, dict) or not value or not all(isinstance(key, str) for key in value):
        raise ValueError(f"{name} in agent.yaml must name its fields, such as amount: number")
    if not isinstance(value.get("properties"), dict):
        fields, needed = {}, []
        for key, kind in value.items():
            optional = isinstance(kind, str) and kind.startswith("optional ")
            kind = kind.removeprefix("optional ").strip() if optional else kind
            if isinstance(kind, list) and kind:
                fields[key] = {"enum": kind}
            elif isinstance(kind, str) and kind in WORDS:
                fields[key] = WORDS[kind]
            else:
                raise ValueError(f"{key} of {name} in agent.yaml must be one of {', '.join(WORDS)}, with optional in front if it may be left out, or a list of choices")
            if not optional:
                needed.append(key)
        return {"type": "object", "properties": fields, "required": needed, "additionalProperties": False}
    if value.get("type") != "object":
        raise ValueError(f"{name} in agent.yaml must have type: object")
    if any(not ref.startswith("#") for ref in references(value)):
        raise ValueError(f"{name} in agent.yaml may only refer to itself with $ref")
    try:
        jsonschema.Draft202012Validator.check_schema(value)
    except jsonschema.SchemaError as error:
        raise ValueError(f"{name} in agent.yaml is no JSON Schema: {error.message}") from None
    return value


def references(value) -> list[str]:
    if isinstance(value, list):
        return [ref for one in value for ref in references(one)]
    if not isinstance(value, dict):
        return []
    return [str(value[key]) for key in ("$ref", "$dynamicRef") if key in value] + [ref for one in value.values() for ref in references(one)]


def names(schema: dict | None) -> list[str]:
    return list(schema["properties"]) if schema else []


def fields(schema: dict | None) -> list[dict]:
    """The fields for a form: `kind` is one of WORDS, `choice`, or `json` for anything else."""
    needed = (schema or {}).get("required") or []
    return [field(name, about if isinstance(about, dict) else {}, name not in needed) for name, about in ((schema or {}).get("properties") or {}).items()]


def field(name: str, about: dict, optional: bool) -> dict:
    choices = about.get("enum") if isinstance(about.get("enum"), list) else []
    kind = "choice" if choices else next((word for word, plain in WORDS.items() if plain["type"] == about.get("type")), "json")
    note = about.get("description")
    return {"name": name, "kind": kind, "optional": optional, "choices": choices, "note": note if isinstance(note, str) else ""}


def is_short(schema: dict | None) -> bool:
    """Whether the short form says all of it, so that the page can change it."""
    if schema is None:
        return True
    if any(f["kind"] == "json" or not all(isinstance(one, str) for one in f["choices"]) for f in fields(schema)):
        return False
    value = {f["name"]: f["choices"] or ("optional " if f["optional"] else "") + f["kind"] for f in fields(schema)}
    return bool(value) and read(value, "") == schema


def wrong(schema: dict, value) -> str | None:
    """What does not fit, in one sentence."""
    error = jsonschema.exceptions.best_match(jsonschema.Draft202012Validator(schema).iter_errors(value))
    if error is None:
        return None
    where = ".".join(map(str, error.absolute_path))
    if error.validator == "required":
        missing = next(name for name in error.validator_value if name not in error.instance)
        return f"{f'{where}.' if where else ''}{missing} is missing"
    if error.validator == "additionalProperties" and (known := error.schema.get("properties")) is not None:
        extra = next((name for name in error.instance if name not in known), "it")
        return f"there is no field {extra[:100]}"
    if error.validator == "type":
        kinds = error.validator_value if isinstance(error.validator_value, list) else [error.validator_value]
        return f"{where or 'it'} must be {' or '.join(KINDS.get(kind, kind) for kind in kinds)}"
    if error.validator == "enum":
        return f"{where or 'it'} must be one of {', '.join(map(str, error.validator_value))}"
    return f"{f'{where}: ' if where else ''}{error.message[:200]}"


def parsed(schema: dict, text: str, whose: str) -> dict:
    """The object in a text. A model often puts it between ```."""
    if fenced := FENCED.fullmatch(text):
        text = fenced[1]
    try:
        value = json.loads(text)
    except ValueError:
        value = None
    if not isinstance(value, dict):
        raise ValueError(f"{whose} must be a JSON object with {', '.join(names(schema))}")
    if problem := wrong(schema, value):
        raise ValueError(f"{whose} does not fit: {problem}")
    return value


def taken(agent, text: str) -> dict:
    """What `run` of the agent's process gets beside the message."""
    return {"data": parsed(agent.takes, text, f"The message to {agent.name}")} if agent.takes else {}


def for_model(schema: dict) -> str:
    """What a model is told that writes the reply."""
    return f"Your final reply must be one JSON object that fits this JSON Schema, and nothing else: {json.dumps(schema, ensure_ascii=False)}"


def returned(agent, reply: str) -> dict | None:
    if not agent.returns:
        return None
    try:
        return parsed(agent.returns, reply, "The reply")
    except ValueError as problem:
        raise ValueError(f"{problem}. It was: {reply[:300]}") from None
