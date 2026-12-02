"""Exact readback adapter for Zo's MCP tools. No model calls or deletes."""
import ast
import hashlib
from http.client import HTTPSConnection
import json
import re


class ZoAdapter:
    def __init__(self, token, namespace):
        if not token or not namespace or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", namespace):
            raise ValueError("Zo requires an explicit account namespace and host identity token")
        self.token = token
        self.namespace = namespace

    def call(self, tool, arguments):
        connection = HTTPSConnection("api.zo.computer", timeout=30)
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": tool, "arguments": arguments}}
        try:
            connection.request("POST", "/mcp", json.dumps(body), {
                "authorization": self.token, "content-type": "application/json",
                "accept": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError(f"{tool} HTTP status {response.status}")
            raw = response.read(16 * 1024 * 1024 + 1)
            if len(raw) > 16 * 1024 * 1024:
                raise ValueError(f"{tool} response too large")
            payload = json.loads(raw)
            if payload.get("id") != 1 or "error" in payload or payload["result"].get("isError"):
                raise ValueError(f"{tool} failed")
            return payload["result"]
        finally:
            connection.close()

    @property
    def binding(self):
        # Reject even token rotation until the operator re-verifies account binding.
        return hashlib.sha256((self.namespace + "\0" + self.token).encode()).hexdigest()

    def records(self, kind):
        result = self.call("list_personas" if kind == "persona" else "list_rules", {})
        values = result.get("structuredContent")
        if values is None:
            blocks = result["content"]
            if len(blocks) != 1 or blocks[0]["type"] != "text":
                raise ValueError("ambiguous Zo list response")
            text = blocks[0]["text"]
            try:
                values = json.loads(text)
            except ValueError:
                try:
                    values = ast.literal_eval(text)
                except (SyntaxError, ValueError):
                    raise ValueError("unsupported Zo list response") from None
        if isinstance(values, dict):
            values = values["personas" if kind == "persona" else "rules"]
        if not isinstance(values, list):
            raise ValueError("unsupported Zo list response")
        result = []
        fields = ("id", "name", "prompt") if kind == "persona" else ("id", "condition", "instruction")
        for row in values:
            if isinstance(row, str):
                # Zo may return a list of model reprs. Parse only literal keyword values.
                try:
                    fields_found = {}
                    for field, literal in re.findall(
                            r"""(?:^| )([a-z_]+)=('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|None)(?= |$)""", row):
                        if field in fields_found:
                            raise ValueError("duplicate Zo field")
                        fields_found[field] = ast.literal_eval(literal)
                    row = fields_found
                except (ValueError, SyntaxError):
                    raise ValueError("unsupported Zo record encoding") from None
            if not isinstance(row, dict):
                raise ValueError("invalid Zo list record")
            values_by_field = {field: row[field] for field in fields}
            if kind == "rule" and values_by_field["condition"] is None:
                values_by_field["condition"] = ""
            if not all(isinstance(v, str) for v in values_by_field.values()) or not row["id"]:
                raise ValueError("invalid Zo resource fields")
            result.append(values_by_field)
        if len({r["id"] for r in result}) != len(result):
            raise ValueError("duplicate Zo resource id")
        return result

    def marker(self, key):
        return f"\n\n[ode:{self.namespace}:{key}]"

    def persona_ids(self):
        result = {}
        for row in self.records("persona"):
            marker = re.search(r"\n\n\[ode:" + re.escape(self.namespace) +
                               r":persona/([a-z][a-z0-9-]*)\]\Z", row["prompt"])
            if marker:
                token = "[PERSONA_ID_" + marker[1].replace("-", "_").upper() + "]"
                if token in result or not re.fullmatch(r"[a-zA-Z0-9_-]+", row["id"]):
                    raise ValueError("ambiguous routing identity")
                result[token] = "[" + row["id"] + "]"
        return result

    def request(self, op, key, **fields):
        kind = key.split("/")[0]
        records = self.records(kind)
        body_field = "prompt" if kind == "persona" else "instruction"
        marker = self.marker(key)
        matched = [r for r in records if r[body_field].endswith(marker)]
        if len(matched) > 1:
            raise ValueError("duplicate stable Zo key")
        row = matched[0] if matched else None
        current = None
        if row:
            body = row[body_field][:-len(marker)]
            if kind == "persona":
                current = {"name": row["name"], "body": body}
            else:
                if key == "rule/persona-routing":
                    for token, host in self.persona_ids().items():
                        body = body.replace(host, token)
                current = {"condition": row["condition"], "instruction": body}
        if op == "get":
            return current
        if op not in {"put", "check"} or current != fields["expected"]:
            raise ValueError("Zo resource changed before write")
        value = fields["value"]
        if kind == "persona":
            if row:
                raise ValueError("Zo cannot replace a persona prompt exactly")
            if any(r["name"] == value["name"] for r in records):
                raise ValueError("existing unowned Zo persona name")
            tool = "create_persona"
            args = {"name": value["name"], "prompt": value["body"] + marker}
        else:
            instruction = value["instruction"]
            if "[PERSONA_ID_" in instruction:
                for token, host in self.persona_ids().items():
                    instruction = instruction.replace(token, host)
                unresolved = re.findall(r"\[PERSONA_ID_([A-Z_-]+)\]", instruction)
                planned = fields.get("planned", ())
                if instruction.count("[PERSONA_ID_") != len(unresolved) or any(
                        "persona/" + slug.lower().replace("_", "-") not in planned for slug in unresolved):
                    raise ValueError("unresolved Zo routing identity")
            if not row and any(r["instruction"] == instruction and
                               r["condition"] == value["condition"] for r in records):
                raise ValueError("existing unowned Zo rule")
            args = {"condition": value["condition"], "instruction": instruction + marker}
            if row:
                args["rule_id"] = row["id"]
            tool = "edit_rule" if row else "create_rule"
        if op == "put":
            self.call(tool, args)
        return value
