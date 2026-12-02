"""Strict private profile parsing and reviewed, non-executable identity rendering."""
import copy
import json
import os
from pathlib import Path
import re
import stat
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import ode_install as io

IDENTIFIER = re.compile(r"[a-z][a-z0-9_-]{0,31}")
SLOTS = ("{{ode.owner.name}}", "{{ode.owner.handle}}", "{{ode.timezone}}", "{{ode.kind}}")
TOKEN = re.compile(r"\{\{ode\.[^{}]*\}\}")


def exact(value: object, keys: set[str], field: str) -> dict:
    io.require(type(value) is dict and set(value) == keys, "invalid fields: " + field)
    return value


def identifier(value: object, field: str) -> str:
    io.require(type(value) is str and IDENTIFIER.fullmatch(value), "invalid identifier: " + field)
    return value


def display(value: object, field: str) -> str:
    io.require(type(value) is str and 0 < len(value) <= 80 and value == value.strip(),
               "invalid display name: " + field)
    value = unicodedata.normalize("NFC", value)
    io.require(any(unicodedata.category(c).startswith("L") for c in value) and
               all(unicodedata.category(c)[0] in {"L", "M"} or c in " '-" for c in value),
               "invalid display name: " + field)
    return value


def rows(value: object, field: str, nonempty: bool = False) -> list:
    io.require(type(value) is list and int(nonempty) <= len(value) <= 100, "invalid array: " + field)
    return value


def references(value: object, allowed: set[str], field: str) -> list[str]:
    values = rows(value, field, True)
    io.require(all(type(v) is str for v in values) and len(set(values)) == len(values)
               and set(values) <= allowed, "invalid references: " + field)
    return values


def validate(profile: object) -> dict:
    io.require(type(profile) is dict, "profile must be an object")
    profile = copy.deepcopy(profile)
    company = profile.get("kind") == "company"
    expected = {"schema_version", "kind", "owner", "timezone"}
    if company:
        expected |= {"company", "members", "accounts", "approvers"}
    exact(profile, expected, "profile")
    io.require(type(profile["schema_version"]) is int and profile["schema_version"] == 1
               and profile["kind"] in {"personal", "company"}, "invalid profile version or kind")
    owner = exact(profile["owner"], {"name", "handle", "member_id"} if company else {"name", "handle"}, "owner")
    owner["name"] = display(owner["name"], "owner.name")
    identifier(owner["handle"], "owner.handle")
    io.require(type(profile["timezone"]) is str and len(profile["timezone"]) <= 100,
               "invalid timezone")
    try:
        ZoneInfo(profile["timezone"])
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError("invalid timezone") from None
    if company:
        exact(profile["company"], {"name"}, "company")
        profile["company"]["name"] = display(profile["company"]["name"], "company.name")
        members = {}
        for row in rows(profile["members"], "members", True):
            exact(row, {"id", "name"}, "member")
            member = identifier(row["id"], "member.id")
            io.require(member not in members, "duplicate member id")
            row["name"] = display(row["name"], "member.name")
            members[member] = row["name"]
        identifier(owner["member_id"], "owner.member_id")
        io.require(members.get(owner["member_id"]) == owner["name"], "owner member does not resolve")
        accounts = {}
        for row in rows(profile["accounts"], "accounts"):
            exact(row, {"alias", "permitted_members"}, "account")
            alias = identifier(row["alias"], "account.alias")
            io.require(alias not in accounts, "duplicate account alias")
            accounts[alias] = set(references(row["permitted_members"], set(members), "account members"))
        seen = set()
        for row in rows(profile["approvers"], "approvers"):
            exact(row, {"account", "members"}, "approver")
            alias = identifier(row["account"], "approver.account")
            io.require(alias in accounts and alias not in seen, "invalid approver account")
            references(row["members"], accounts[alias], "approver members")
            seen.add(alias)
        io.require(seen == set(accounts), "each account needs approvers")
    return profile


def parse(data: bytes) -> dict:
    io.require(len(data) <= 65536, "profile exceeds 64 KiB")
    try:
        return validate(io.decode(data.decode("utf-8", errors="strict")))
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError("invalid UTF-8 profile JSON") from None


def read_private(path: str, source: Path) -> dict:
    selected = Path(path).absolute()
    io.require(".." not in selected.parts and selected != source and source not in selected.parents,
               "profile must be outside source checkout")
    with io.open_tree(selected.parent) as tree:
        io.require(tree.fd is not None, "profile parent missing")
        fd = os.open(selected.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=tree.fd)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            io.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                       and stat.S_IMODE(info.st_mode) & 0o077 == 0, "profile must be private and user-owned")
            return parse(stream.read(65537))


def values(profile: dict) -> dict[str, str]:
    return dict(zip(SLOTS, [profile["owner"]["name"], profile["owner"]["handle"],
                            profile["timezone"], profile["kind"]]))


def substitute(text: str, declared: list, mapping: dict) -> str:
    found = TOKEN.findall(text)
    io.require(found == declared and all(token in SLOTS for token in found), "template slot sequence mismatch")
    residue = TOKEN.sub("", text)
    io.require("{{ode" not in residue, "malformed template slot")
    return TOKEN.sub(lambda match: mapping[match[0]], text)


def plain_segment(lines: list[str], index: int) -> None:
    """Reject formatting contexts that could give substituted prose executable meaning."""
    fence = None
    frontmatter = bool(lines and lines[0].strip() == "---")
    for number, line in enumerate(lines[:index + 1]):
        stripped = line.lstrip(" ")
        if frontmatter:
            if number > 0 and line.strip() == "---":
                frontmatter = False
            io.require(number != index, "slot in frontmatter")
            continue
        match = re.match(r" {0,3}(`{3,}|~{3,})(.*)$", line)
        if match:
            marker = match[1]
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence) and not match[2].strip():
                fence = None
            io.require(number != index, "slot in fence")
            continue
        if number == index:
            io.require(fence is None and not line.startswith(("    ", "\t"))
                       and not any(char in line for char in "`<>[]")
                       and not stripped.startswith((">", ":::", "!", "{%", "<!--")),
                       "slot is not plain prose")
        if "<" in line or line.lstrip().startswith((":::", "{%")):
            io.require(number > index, "HTML or directive precedes identity segment")


def structured(data: bytes, format_name: str, segments: list, profile: dict) -> bytes:
    if format_name == "json":
        value = io.decode(data)
    else:
        import yaml
        from yaml.tokens import AliasToken, AnchorToken, TagToken
        io.require(not any(isinstance(token, (AliasToken, AnchorToken, TagToken)) for token in yaml.scan(data)),
                   "YAML aliases, anchors and tags are forbidden")
        class UniqueLoader(yaml.SafeLoader):
            pass
        def mapping(loader, node, deep=False):
            return io.unique([(loader.construct_object(key, deep=deep), loader.construct_object(value, deep=deep))
                              for key, value in node.value])
        UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
        documents = list(yaml.load_all(data, Loader=UniqueLoader))
        io.require(len(documents) == 1, "exactly one YAML document is required")
        value = documents[0]
    seen = set()
    for segment in segments:
        exact(segment, {"path", "text", "slots"}, "structured segment")
        path = segment["path"]
        io.require(type(path) is list and path and all(type(part) is str for part in path), "invalid scalar path")
        io.require(tuple(path) not in seen, "duplicate scalar selector")
        seen.add(tuple(path))
        parent = value
        for part in path[:-1]:
            io.require(type(parent) is dict and part in parent, "missing scalar parent")
            parent = parent[part]
        io.require(type(parent) is dict and parent.get(path[-1]) == segment["text"] and type(segment["text"]) is str,
                   "canonical scalar mismatch")
        parent[path[-1]] = substitute(segment["text"], segment["slots"], values(profile))
    if format_name == "json":
        return io.encoded(value)
    return yaml.safe_dump(value, sort_keys=True, allow_unicode=True).encode()


def render(version: str, files: dict, objects: dict, source: io.Tree, profile: dict) -> tuple[dict, dict]:
    registry_data = source.read("installer/templates.json")
    registry = io.decode(registry_data)
    spec = io.decode(source.read("installer/manifest.json"))
    io.require(io.digest(registry_data) == spec.get("templates_sha256"), "template registry checksum mismatch")
    exact(registry, {"schema", "entries", "overrides"}, "template registry")
    io.require(registry["schema"] == 1, "invalid template registry")
    rendered_files = dict(files)
    rendered_objects = copy.deepcopy(objects)
    seen = set()
    for key, declaration in registry["entries"].items():
        exact(declaration, {"sha256", "format", "segments"}, "template declaration")
        is_file = key.startswith("file/")
        source_value = files.get(key[5:]) if is_file else objects.get(key)
        io.require(source_value is not None, "missing registered template: " + key)
        data = source_value[0] if is_file else io.encoded(source_value)
        io.require(io.digest(data) == declaration["sha256"], "canonical template mismatch: " + key)
        if declaration["format"] == "markdown":
            io.require(is_file and key.endswith(".md"), "invalid Markdown template target")
            lines = data.decode().splitlines(keepends=True)
            indices = set()
            for segment in declaration["segments"]:
                exact(segment, {"line", "text", "slots"}, "template segment")
                index = segment["line"]
                io.require(type(index) is int and 0 <= index < len(lines) and index not in indices,
                           "invalid template line")
                indices.add(index)
                line = lines[index]
                io.require(line == segment["text"], "canonical prose segment mismatch")
                plain_segment(lines, index)
                lines[index] = substitute(line, segment["slots"], values(profile))
            rendered_files[key[5:]] = ("".join(lines).encode(), source_value[1])
        elif declaration["format"] in {"json", "yaml"}:
            io.require(is_file and key.endswith((".json", ".yaml", ".yml")), "invalid structured template target")
            rendered_files[key[5:]] = (structured(data, declaration["format"], declaration["segments"], profile), source_value[1])
        elif declaration["format"] == "resource":
            io.require(not is_file, "invalid resource template")
            fields = set()
            for segment in declaration["segments"]:
                exact(segment, {"field", "text", "slots"}, "resource segment")
                field = segment["field"]
                io.require(field in {"condition", "instruction", "body"} and field not in fields,
                           "invalid resource selector")
                fields.add(field)
                text = source_value.get(field)
                io.require(type(text) is str and text == segment["text"], "canonical scalar mismatch")
                lines = text.splitlines(keepends=True)
                for index, line in enumerate(lines):
                    if TOKEN.search(line):
                        plain_segment(lines, index)
                rendered_objects[key][field] = substitute(text, segment["slots"], values(profile))
        else:
            raise ValueError("unsupported registered template format")
        seen.add(key)
    for key, (data, _) in rendered_files.items():
        if "{{ode" in data.decode(errors="replace"):
            raise ValueError("undeclared or surviving profile slot: file/" + key)
    for key, value in rendered_objects.items():
        io.require("{{ode" not in json.dumps(value), "undeclared or surviving resource slot: " + key)
    if profile["kind"] == "company":
        rendered_files = {key: item for key, item in rendered_files.items() if not key.startswith("Personal/")}
        contract = source.read("installer/company_contract.md")
        io.require(contract is not None and io.digest(contract) == spec.get("company_contract_sha256"),
                   "company contract checksum mismatch")
        rendered_files["Company/AGENTS.md"] = (contract, 0o644)
    return rendered_files, rendered_objects
