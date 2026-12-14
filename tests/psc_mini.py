"""A small Papyrus-to-Python translator for offline tests of single functions (trace-world lane, 13 Dec 2026).

It runs the production text of the functions named, nothing else: script variables, properties and every function not
named are looked up in the namespace the test supplies. It covers the plain subset those functions are written in
(if / elseif / else / while, typed locals, && || !, casts, string + anything). It is not the game: what a native does
is whatever the test's stand-in object does.

    ns = load(psc_text, ("CheckCodsworthApproach",), {"completed": False, ...})
    ns["CheckCodsworthApproach"](player)
"""
import os
import re

TYPES = ("bool", "int", "float", "string", "Actor", "ObjectReference", "WorldSpace", "Cell", "Form", "Quest",
         "Activator", "Message", "Scene", "GlobalVariable", "ScriptObject", "InputEnableLayer", "FO4SF_MapMarkers",
         "FO4SF_Min00Quest", "FO4SF_Codsworth01Quest", "Var", "FO4SF_ConfirmedLoadDoor", "FO4SF_LoadDoorQuest", "Location")
DEFAULTS = {"bool": "False", "int": "0", "float": "0.0", "string": "_S('')"}
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def source_root():
    """The folder the script sources are read from: the repository, or another checkout of it (a base commit's files
    unpacked somewhere) named by FO4SF_TRACE_WORLD_SRC, which is how a check is shown to fail on the build before."""
    return os.environ.get("FO4SF_TRACE_WORLD_SRC") or REPO


def read_script(*parts):
    with open(os.path.join(source_root(), "scripts", *parts), encoding="utf-8") as fh:
        return fh.read()


class _S(str):
    """A Papyrus string: + with anything makes a string."""

    def __add__(self, other):
        return _S(str.__add__(self, _text(other)))

    def __radd__(self, other):
        return _S(_text(other) + str(self))


def _text(value):
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def _split_strings(line):
    """[(is_string, text)] of a line, with the quotes kept on the string parts."""
    return [(i % 2 == 1, part) for i, part in enumerate(re.split(r'("(?:[^"\\]|\\.)*")', line))]


def _strip_comment(line):
    out = []
    for is_string, part in _split_strings(line):
        if not is_string and ";" in part:
            out.append(part.split(";", 1)[0])
            break
        out.append(part)
    return "".join(out).rstrip()


def _expr(text):
    out = []
    for is_string, part in _split_strings(text):
        if is_string:
            out.append("_S(" + part + ")")
            continue
        part = part.replace("&&", " and ").replace("||", " or ")
        part = re.sub(r"!(?!=)", " not ", part)
        part = re.sub(r"\bas\s+[A-Za-z_][\w]*(\[\])?", "", part)
        part = re.sub(r"\b[Tt]rue\b", "True", part)
        part = re.sub(r"\b[Ff]alse\b", "False", part)
        part = re.sub(r"\b[Nn]one\b", "None", part)
        part = re.sub(r"\bnew\s+\w+\[([^\]]+)\]", r"([None] * int(\1))", part)
        part = re.sub(r"\b(\w+)\.Length\b", r"len(\1)", part)
        out.append(part)
    return "".join(out).strip()


def function_text(text, name):
    clean = re.sub(r"\{[^}]*\}", "", text)
    match = re.search(
        rf"(?m)^(?:[\w\[\]]+[ \t]+)?(?:Function|Event)[ \t]+{re.escape(name)}\(([^)]*)\)[^\n]*\n(.*?)^End(?:Function|Event)\b",
        clean, re.S)
    if match is None:
        raise AssertionError(f"missing Papyrus function: {name}")
    return match.group(1), match.group(2)


def translate(text, name):
    args_raw, body = function_text(text, name)
    args = []
    for raw in args_raw.split(","):
        raw = raw.strip()
        if not raw:
            continue
        if "=" in raw:
            left, right = raw.split("=", 1)
            args.append(left.split()[-1] + "=" + _expr(right))
        else:
            args.append(raw.split()[-1])
    local_names = {a.split("=")[0] for a in args}
    lines, depth, assigned = [], 1, []
    decl = re.compile(r"^(" + "|".join(TYPES) + r")(\[\])?\s+(\w+)\s*(?:=\s*(.*))?$")
    for raw in body.splitlines():
        line = _strip_comment(raw).strip()
        if not line:
            continue
        low = line.lower()
        pad = "    " * depth
        if low.startswith("if "):
            lines.append(pad + "if " + _expr(line[3:]) + ":")
            depth += 1
        elif low.startswith("elseif "):
            lines.append("    " * (depth - 1) + "elif " + _expr(line[7:]) + ":")
        elif low == "else":
            lines.append("    " * (depth - 1) + "else:")
        elif low in ("endif", "endwhile"):
            depth -= 1
        elif low.startswith("while "):
            lines.append(pad + "while " + _expr(line[6:]) + ":")
            depth += 1
        elif low == "return":
            lines.append(pad + "return None")
        elif low.startswith("return "):
            lines.append(pad + "return " + _expr(line[7:]))
        else:
            found = decl.match(line)
            if found:
                kind, is_array, var, value = found.groups()
                local_names.add(var)
                default = "None" if is_array else DEFAULTS.get(kind, "None")
                lines.append(pad + var + " = " + (_expr(value) if value is not None else default))
                continue
            target = re.match(r"^(\w+)\s*(=|\+=|-=)(?!=)", line)
            if target and target.group(1) not in local_names:
                assigned.append(target.group(1))
            lines.append(pad + _expr(line))
    head = [f"def {name.split('.')[-1]}({', '.join(args)}):"]
    if assigned:
        head.append("    global " + ", ".join(sorted(set(assigned))))
    if not lines:
        lines = ["    pass"]
    return "\n".join(head + lines)


def load(text, names, namespace):
    """Translate the functions named and exec them in namespace (a dict the test fills with the script's variables,
    properties and stand-ins). Returns the namespace."""
    namespace.setdefault("_S", _S)
    for name in names:
        exec(translate(text, name), namespace)  # noqa: S102  (our own script text, run by its own test)
    return namespace
