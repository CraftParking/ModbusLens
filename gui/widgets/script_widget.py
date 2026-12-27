import keyword
import re
import time

try:
    import psutil
except ImportError:
    psutil = None

from PySide6.QtCore import Qt, QTimer, QSettings, QEvent
from PySide6.QtGui import QFont, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QPlainTextEdit,
    QTextEdit, QFileDialog, QMessageBox, QSplitter, QCheckBox, QLabel, QComboBox,
    QTableWidget, QTableWidgetItem, QDialog, QGroupBox
)

from log_format import format_log_html
from modbus_meta import function_code_for
from theme import apply_dropdown_delegate, get_colors
from widgets.trend_widget import TagPickerDialog
from widgets.device_selector import DeviceSelector

HIDE_RUN_WARNING_KEY = "hide_script_run_warning"

TYPE_ALIASES = {
    "COIL": "Coil",
    "DI": "Discrete Input",
    "HR": "Holding Register",
    "IR": "Input Register",
}
WRITABLE_TYPES = ("Coil", "Holding Register")
BIT_TYPES = ("Coil", "Discrete Input")
REVERSE_TYPE_ALIASES = {full: short for short, full in TYPE_ALIASES.items()}
MIN_ADDRESS, MAX_ADDRESS = 0, 65535

TAG_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
SCRIPT_KEYWORDS = {"WRITE", "READ", "WAIT", "LOG", "LET", "REPEAT", "UNTIL", "END", "IF", "THEN", "ON", "OFF", "TRUE", "FALSE", "ASSERT", "DEVICE"}
RESERVED_TAG_NAMES = (
    SCRIPT_KEYWORDS
    | set(TYPE_ALIASES.keys())
    | {kw.upper() for kw in keyword.kwlist}
    | {"EVAL", "EXEC", "IMPORT", "OPEN", "COMPILE", "GLOBALS", "LOCALS", "GETATTR", "SETATTR", "DELATTR"}
)


def validate_tag_name(name):
    name = name.strip()
    if not name:
        return None
    if not TAG_NAME_RE.fullmatch(name):
        return (
            "Tag names can only use letters, numbers, and underscores (no spaces or "
            "other symbols), and can't start with a digit."
        )
    if name.upper() in RESERVED_TAG_NAMES:
        return f"'{name}' is a reserved word and can't be used as a tag name."
    return None

# Mirrors status_indicator.py's connected/error/connecting palette so ASSERT results read
# consistently with the rest of the app's status coloring in both themes.
ASSERT_STATUS_COLORS = {
    False: {"PASS": "#2E7D32", "FAIL": "#C62828", "ERROR": "#E65100"},
    True: {"PASS": "#81C784", "FAIL": "#EF5350", "ERROR": "#FFB74D"},
}

COMPARATORS = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    "<": lambda a, b: a < b,
}

# Safety bounds: a typo (an extra zero, a forgotten WAIT) should not be able to hang the
# UI, run forever, or blow the interpreter's stack -- it should fail with a clear message.
MAX_INSTRUCTIONS = 5000
MAX_REPEAT_COUNT = 1_000_000
MAX_WAIT_MS = 24 * 60 * 60 * 1000  # 24 hours
MAX_STEPS_PER_TICK = 200  # a loop with no WAIT still yields to the UI this often
MIN_STEP_INTERVAL_MS = 20  # write-rate floor: no matter what a script's WAIT says (or
# omits), consecutive steps are never scheduled closer together than this, so a
# WAIT 0/1 typo -- or a tight loop with no WAIT at all -- can't flood the device/network.
MAX_EXPR_DEPTH = 100

DEFAULT_SCRIPT_HELP = """# ModbusLens script - one command per line, # or // starts a comment
#
#   WRITE COIL <addr> = ON|OFF          WRITE HR <addr> = <expr>
#   READ COIL|DI|HR|IR <addr>           LOG <expr>
#   LET <name> = <expr>
#   WAIT <expr, in ms>
#   REPEAT <expr>
#       ...
#   END
#   REPEAT UNTIL <expr> <op> <expr>        (op: == != > < >= <=)
#       ...
#   END
#   IF <expr> <op> <expr> THEN <command>   (op: == != > < >= <=)
#   ASSERT <expr> <op> <expr>              (op: == != > < >= <=)
#   DEVICE <name>                          (send the lines below to that device)
#
#   ASSERT records a PASS or FAIL in the Results panel and keeps going either way --
#   it's a check, not a stop condition. A genuine error while evaluating it (e.g. a
#   read failure) still stops the script, same as any other command.
#
#   <expr> can mix numbers, variables, "strings", + - * / ( ), and
#   inline reads (HR 0, or the equivalent READ HR 0). LOG concatenates
#   strings and numbers with +.
#
#   REPEAT UNTIL checks the condition before each pass (so the body can run
#   zero times if it's already true), and stops with an error rather than
#   looping forever if it never becomes true.
#
# Example:
# LET x = HR 0 + 10
# WRITE HR 1 = x
# WAIT 500
# LOG "HR1 is now " + x
# REPEAT 3
#     WRITE COIL 0 = ON
#     WAIT 250
#     WRITE COIL 0 = OFF
#     WAIT 250
# END
#
# REPEAT UNTIL HR 0 == 100
#     WAIT 200
# END
# LOG "HR0 reached 100"
# ASSERT HR 0 == 100
"""


class ScriptError(Exception):
    pass


class Instruction:
    __slots__ = ("op", "args", "jump")

    def __init__(self, op, args=None, jump=None):
        self.op = op
        self.args = args or {}
        self.jump = jump  # REPEAT -> matching END index; END -> matching REPEAT index


def parse_type_token(token):
    key = token.strip().upper()
    if key not in TYPE_ALIASES:
        raise ScriptError(f"unknown type '{token}' (use COIL, DI, HR, or IR)")
    return TYPE_ALIASES[key]


def check_address(address):
    if not (MIN_ADDRESS <= address <= MAX_ADDRESS):
        raise ScriptError(f"address {address} out of range ({MIN_ADDRESS}-{MAX_ADDRESS})")
    return address


def parse_bit_keyword(token):
    lowered = token.strip().lower()
    if lowered in ("on", "1", "true"):
        return 1
    if lowered in ("off", "0", "false"):
        return 0
    raise ScriptError(f"invalid ON/OFF value: {token}")


# --- Expression tokenizer ---

_TOKEN_RE = re.compile(r"""
    \s*(?:
        (?P<string>"(?:[^"\\]|\\.)*")
      | (?P<hex>0[xX][0-9a-fA-F]+)
      | (?P<number>\d+\.\d+|\d+)
      | (?P<ident>\[[^\]\n]+\]\.[A-Za-z_][A-Za-z0-9_]*|[A-Za-z_][A-Za-z0-9_]*)
      | (?P<op>==|!=|>=|<=|[()+\-*/><])
    )""", re.VERBOSE)


def tokenize(text):
    tokens = []
    pos = 0
    while pos < len(text):
        if text[pos:].strip() == "":
            break
        match = _TOKEN_RE.match(text, pos)
        if not match or match.end() == pos:
            raise ScriptError(f"unexpected character near: {text[pos:pos + 10]!r}")
        pos = match.end()
        if match.group("string") is not None:
            tokens.append(("STRING", match.group("string")[1:-1]))
        elif match.group("hex") is not None:
            tokens.append(("NUMBER", int(match.group("hex"), 16)))
        elif match.group("number") is not None:
            text_val = match.group("number")
            tokens.append(("NUMBER", float(text_val) if "." in text_val else int(text_val)))
        elif match.group("ident") is not None:
            tokens.append(("IDENT", match.group("ident")))
        elif match.group("op") is not None:
            tokens.append(("OP", match.group("op")))
    return tokens


class ExpressionParser:
    """Recursive-descent parser for a small arithmetic/string expression grammar."""

    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def _peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _advance(self):
        tok = self._peek()
        if tok is None:
            raise ScriptError("unexpected end of expression")
        self.pos += 1
        return tok

    def parse(self):
        node = self._parse_expr(0)
        if self._peek() is not None:
            raise ScriptError(f"unexpected token: {self._peek()[1]!r}")
        return node

    def _parse_expr(self, depth):
        if depth > MAX_EXPR_DEPTH:
            raise ScriptError("expression is too deeply nested")
        node = self._parse_term(depth)
        while self._peek() is not None and self._peek()[0] == "OP" and self._peek()[1] in ("+", "-"):
            op = self._advance()[1]
            rhs = self._parse_term(depth + 1)
            node = ("binop", op, node, rhs)
        return node

    def _parse_term(self, depth):
        node = self._parse_factor(depth)
        while self._peek() and self._peek()[0] == "OP" and self._peek()[1] in ("*", "/"):
            op = self._advance()[1]
            rhs = self._parse_factor(depth + 1)
            node = ("binop", op, node, rhs)
        return node

    def _is_type_keyword(self, tok):
        return tok[0] == "IDENT" and tok[1].upper() in TYPE_ALIASES

    def _parse_factor(self, depth):
        tok = self._peek()
        if tok is None:
            raise ScriptError("unexpected end of expression")

        if tok == ("OP", "("):
            self._advance()
            node = self._parse_expr(depth + 1)
            closing = self._advance()
            if closing != ("OP", ")"):
                raise ScriptError("missing closing ')'")
            return node

        if tok[0] == "OP" and tok[1] == "-":
            self._advance()
            return ("neg", self._parse_factor(depth + 1))

        if tok[0] == "STRING":
            self._advance()
            return ("str", tok[1])

        if tok[0] == "NUMBER":
            self._advance()
            return ("num", tok[1])

        if tok[0] == "IDENT" and tok[1].upper() == "READ":
            self._advance()
            return self._parse_read_ref()

        if self._is_type_keyword(tok):
            # sugar: "HR 0" means the same as "READ HR 0"
            return self._parse_read_ref()

        if tok[0] == "IDENT":
            self._advance()
            return ("var", tok[1])

        raise ScriptError(f"unexpected token: {tok[1]!r}")

    def _parse_read_ref(self):
        type_tok = self._advance()
        if type_tok[0] != "IDENT":
            raise ScriptError("expected a type (COIL, DI, HR, IR) after READ")
        data_type = parse_type_token(type_tok[1])
        addr_tok = self._advance()
        if addr_tok[0] != "NUMBER":
            raise ScriptError("expected an address after the type")
        address = check_address(int(addr_tok[1]))
        return ("read", data_type, address)


def parse_expression(text):
    tokens = tokenize(text)
    if not tokens:
        raise ScriptError("expected an expression")
    return ExpressionParser(tokens).parse()


def parse_script(text):
    """Compile script source into a flat instruction list. Raises ScriptError on bad syntax."""
    instructions = []
    repeat_stack = []

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if len(instructions) >= MAX_INSTRUCTIONS:
            raise ScriptError(f"line {line_number}: script exceeds the {MAX_INSTRUCTIONS}-instruction limit")

        try:
            instructions.append(_parse_line(line))
        except ScriptError as e:
            raise ScriptError(f"line {line_number}: {e}")

        if instructions[-1].op in ("REPEAT", "REPEAT_UNTIL"):
            repeat_stack.append(len(instructions) - 1)
        elif instructions[-1].op == "END":
            if not repeat_stack:
                raise ScriptError(f"line {line_number}: END without matching REPEAT")
            start_index = repeat_stack.pop()
            instructions[-1].jump = start_index
            instructions[start_index].jump = len(instructions) - 1

    if repeat_stack:
        raise ScriptError("REPEAT without matching END")

    return instructions


def collect_variable_names(instructions):
    """Every name a LET assigns, in first-seen order -- drives the Script tab's live
    watch panel. Looks inside IF...THEN too, since its single command can itself be a LET."""
    names = []
    seen = set()
    for instr in instructions:
        target = instr.args["then"] if instr.op == "IF" else instr
        if target.op == "LET" and target.args["name"] not in seen:
            seen.add(target.args["name"])
            names.append(target.args["name"])
    return names


def _parse_line(line):
    upper = line.upper()

    if upper.startswith("WAIT "):
        return Instruction("WAIT", {"expr": parse_expression(line[5:].strip())})

    if upper.startswith("LOG "):
        return Instruction("LOG", {"expr": parse_expression(line[4:].strip())})

    if upper.startswith("LET "):
        return Instruction("LET", _parse_let_args(line[4:].strip()))

    if upper == "REPEAT" or upper.startswith("REPEAT "):
        rest = line[6:].strip() if len(line) > 6 else ""
        if not rest:
            raise ScriptError("REPEAT requires a count or 'UNTIL <condition>'")
        if rest[:5].upper() == "UNTIL":
            condition_text = rest[5:].strip()
            if not condition_text:
                raise ScriptError("REPEAT UNTIL requires a condition")
            return Instruction("REPEAT_UNTIL", _parse_condition(condition_text))
        return Instruction("REPEAT", {"expr": parse_expression(rest)})

    if upper == "END":
        return Instruction("END")

    if upper.startswith("DEVICE ") or upper == "DEVICE":
        # Rest of the line, so names with spaces work: DEVICE METER 2 (quotes optional).
        name = line[6:].strip().strip('"').strip("'").strip()
        if not name:
            raise ScriptError("DEVICE requires a device name, e.g. DEVICE METER 2")
        return Instruction("DEVICE", {"name": name})

    if upper.startswith("WRITE "):
        return Instruction("WRITE", _parse_write_args(line[6:].strip()))

    if upper.startswith("READ "):
        return Instruction("READ", _parse_read_args(line[5:].strip()))

    if upper.startswith("IF "):
        return _parse_if(line[3:].strip())

    if upper.startswith("ASSERT "):
        return _parse_assert(line[7:].strip())

    raise ScriptError(f"unrecognized command: {line}")


def _parse_let_args(rest):
    if "=" not in rest:
        raise ScriptError("LET requires '<name> = <expr>'")
    name, expr_text = rest.split("=", 1)
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ScriptError(f"invalid variable name: {name!r}")
    if name.upper() in TYPE_ALIASES:
        raise ScriptError(f"'{name}' is a reserved type name and can't be used as a variable")
    return {"name": name, "expr": parse_expression(expr_text)}


def _parse_write_args(rest):
    """Parsed independently of the eventual run target: WRITE to any of the four types
    compiles fine here, and WRITABLE_TYPES is enforced at runtime instead, since a
    Client-target script may only write Coil/Holding Register while a Server-target
    script (simulating the device itself) may write all four.

    '<TYPE> <ADDR> = <VALUE>' and '<TAG_NAME> = <VALUE>' are both accepted; a tag name
    only resolves to a type/address at run time (against whatever's on the Tags tab then),
    so its value text is stored unparsed and interpreted once the type is known."""
    if "=" not in rest:
        raise ScriptError("WRITE requires '<TYPE> <ADDR> = <VALUE>' or '<TAG NAME> = <VALUE>'")
    lhs, value_text = rest.split("=", 1)
    parts = lhs.split()
    value_text = value_text.strip()

    if len(parts) == 1:
        name = parts[0]
        if not TAG_NAME_RE.fullmatch(name) or name.upper() in TYPE_ALIASES:
            raise ScriptError(f"invalid tag name: {name}")
        return {"tag_name": name, "value_text": value_text}

    if len(parts) != 2:
        raise ScriptError("WRITE requires '<TYPE> <ADDR> = <VALUE>' or '<TAG NAME> = <VALUE>'")
    data_type = parse_type_token(parts[0])
    try:
        address = check_address(int(parts[1], 0))
    except ValueError:
        raise ScriptError(f"invalid address: {parts[1]}")

    if data_type in BIT_TYPES:
        return {"type": data_type, "address": address, "bit_value": parse_bit_keyword(value_text)}
    return {"type": data_type, "address": address, "expr": parse_expression(value_text)}


def _parse_read_args(rest):
    parts = rest.split()
    if len(parts) == 1:
        name = parts[0]
        if not TAG_NAME_RE.fullmatch(name) or name.upper() in TYPE_ALIASES:
            raise ScriptError(f"invalid tag name: {name}")
        return {"tag_name": name}
    if len(parts) != 2:
        raise ScriptError("READ requires '<TYPE> <ADDR>' or '<TAG NAME>'")
    data_type = parse_type_token(parts[0])
    try:
        address = check_address(int(parts[1], 0))
    except ValueError:
        raise ScriptError(f"invalid address: {parts[1]}")
    return {"type": data_type, "address": address}


_CONDITION_OPERATOR_RE = re.compile(
    r'"(?:[^"\\]|\\.)*"|\[[^\]\n]+\]\.[A-Za-z_][A-Za-z0-9_]*|==|!=|>=|<=|>|<'
)


def _find_condition_operator(text):
    for match in _CONDITION_OPERATOR_RE.finditer(text):
        if match.group() in COMPARATORS:
            return match
    return None


def _parse_condition(text):
    """Parse '<expr> <op> <expr>', shared by IF...THEN and REPEAT UNTIL."""
    op_match = _find_condition_operator(text)
    if not op_match:
        raise ScriptError(f"invalid condition (missing comparison operator): {text}")
    op = op_match.group()
    left_expr = parse_expression(text[:op_match.start()])
    right_expr = parse_expression(text[op_match.end():])
    return {"left": left_expr, "op": op, "right": right_expr}


def _parse_assert(rest):
    if not rest:
        raise ScriptError("ASSERT requires '<expr> <op> <expr>'")
    return Instruction("ASSERT", {**_parse_condition(rest), "text": rest})


# Either one complete "..." string literal (escapes honored, same shape _TOKEN_RE
# accepts) or one word-bounded THEN -- so finditer can walk a line left to right and
# skip over the strings where the word "then" is just data. Plain str.index() couldn't:
# it also matched the prefix of a longer identifier (a variable/tag named THENX),
# splitting a valid IF there and failing it with a confusing empty-condition error.
#
# A bracketed [DEVICE NAME] reference is skipped the same way: a device may be called
# [THEN] or [METER THEN 2], and that word is part of its name, not the keyword.
_THEN_OR_STRING_RE = re.compile(r'"(?:[^"\\]|\\.)*"|\[[^\]]*\]|\bTHEN\b', re.IGNORECASE)


def _find_then_keyword(rest):
    """Offset of the IF line's THEN keyword: the first word-bounded THEN outside any
    quoted string, or None. The then-command can never itself contain the keyword
    outside a string, so the first one is always the real one."""
    for match in _THEN_OR_STRING_RE.finditer(rest):
        if match.group().upper() == "THEN":
            return match.start()
    return None


def _parse_if(rest):
    then_pos = _find_then_keyword(rest)
    if then_pos is None:
        raise ScriptError("IF requires '<expr> <op> <expr> THEN <command>'")
    condition_part = rest[:then_pos].strip()
    then_part = rest[then_pos + 4:].strip()
    if not then_part:
        raise ScriptError("IF ... THEN is missing a command")

    condition = _parse_condition(condition_part)

    then_instruction = _parse_line(then_part)
    if then_instruction.op in ("REPEAT", "REPEAT_UNTIL", "END", "IF"):
        raise ScriptError("IF...THEN cannot contain REPEAT, END, or a nested IF")

    return Instruction("IF", {**condition, "then": then_instruction})


class ScriptRunner:
    """Drives a compiled script one instruction at a time; WAIT hands control back instead of blocking."""

    def __init__(self, modbus_getter, server_getter, target_mode, log_callback, raw_data_callback=None,
                 tags_getter=None, reserve_range=None, release_range=None, result_callback=None,
                 device=None, device_resolver=None, device_modbus_getter=None, address_converter=None,
                 register_decoder=None, register_encoder=None, tag_scaler=None, calc_value_getter=None):
        self.modbus_getter = modbus_getter
        # Multi-device: the script talks to `device` (the Script tab's Device selector) until
        # a DEVICE line switches it. device_resolver(name) -> canonical name or None;
        # device_modbus_getter(name) -> that device's DeviceView (None while offline).
        self.start_device = device
        self.device = device
        self.device_resolver = device_resolver
        self.device_modbus_getter = device_modbus_getter
        # Tag -> raw 0-based protocol offset (honours the Tags tab's 1-/0-based setting).
        self.address_converter = address_converter or (lambda tag: int(tag["address"]))
        # A tag name reads/writes the way the Tags tab does: its Count registers, decoded
        # with its Format (F32, *_SWAP, ...) and, for reads, its scaling. Without these
        # callbacks (standalone use) a tag is one raw register like HR <addr>.
        self.register_decoder = register_decoder  # (registers, format) -> [values]
        self.register_encoder = register_encoder  # (text, format, count) -> [registers]
        self.tag_scaler = tag_scaler              # (tag, registers) -> float or None
        self.calc_value_getter = calc_value_getter  # (tag) -> latest calc result or None
        self.server_getter = server_getter
        self.target_mode = target_mode  # "client" or "server"
        self.tags_getter = tags_getter or (lambda: [])
        self.log = log_callback
        self.raw_data_callback = raw_data_callback
        # Fires once per ASSERT with (status, assertion_text, detail) -- "PASS"/"FAIL"/"ERROR".
        # Default no-op keeps ScriptRunner usable standalone (e.g. in tests) with no UI behind it.
        self.result_callback = result_callback or (lambda status, text, detail: None)
        # Join the same busy/overlap interlock Tags-table writes and reads use
        # (main_window._reserve_range/_release_range) -- a script's step_timer lets
        # the Qt event loop run other timers (Tags Monitoring, Trend) between steps,
        # so without this a script WRITE can genuinely land mid-poll of the same
        # register range. Only relevant for target_mode == "client" (the shared live
        # ModbusClient); a Server-target script writes to its own local simulator
        # datastore, a separate object nothing else polls, so no reservation is
        # needed there. Default to permissive no-ops so ScriptRunner stays usable
        # standalone (e.g. in tests) without a real main window behind it.
        self.reserve_range = reserve_range or (lambda request_range: True)
        self.release_range = release_range or (lambda request_range: None)
        self.instructions = []
        self.pc = 0
        self.repeat_counters = {}
        self.variables = {}

    def load(self, instructions):
        self.instructions = instructions
        self.device = self.start_device
        self.pc = 0
        self.repeat_counters = {}
        self.variables = {}

    def finished(self):
        return self.pc >= len(self.instructions)

    def step(self):
        """Run instructions until a WAIT is hit (returns its ms), the script ends (returns
        None), or MAX_STEPS_PER_TICK instructions have run (returns 0) -- a tight loop with
        no WAIT still has to hand control back to the UI regularly instead of freezing it."""
        executed = 0
        while self.pc < len(self.instructions):
            instr = self.instructions[self.pc]
            wait_ms = self._execute(instr)
            self.pc += 1
            executed += 1
            if wait_ms is not None:
                return wait_ms
            if executed >= MAX_STEPS_PER_TICK:
                return 0
        return None

    def _execute(self, instr):
        if instr.op == "WAIT":
            ms = self._eval_int(instr.args["expr"])
            if ms < 0:
                raise ScriptError("WAIT duration must be >= 0")
            if ms > MAX_WAIT_MS:
                raise ScriptError(f"WAIT duration exceeds the {MAX_WAIT_MS}ms limit")
            return ms

        if instr.op == "LOG":
            self.log(str(self._eval(instr.args["expr"])))
            return None

        if instr.op == "DEVICE":
            if self.target_mode == "server":
                raise ScriptError("DEVICE only applies to a Client Connection script")
            name = self.device_resolver(instr.args["name"]) if self.device_resolver else None
            if name is None:
                raise ScriptError(f"unknown device '{instr.args['name']}'")
            self.device = name
            self.log(f"DEVICE {name}")
            return None

        if instr.op == "LET":
            self.variables[instr.args["name"]] = self._eval(instr.args["expr"])
            return None

        if instr.op == "REPEAT":
            if self.pc not in self.repeat_counters:
                count = self._eval_int(instr.args["expr"])
                if count < 0:
                    raise ScriptError("REPEAT count must be >= 0")
                if count > MAX_REPEAT_COUNT:
                    raise ScriptError(f"REPEAT count exceeds the {MAX_REPEAT_COUNT} limit")
                self.repeat_counters[self.pc] = count
            if self.repeat_counters[self.pc] > 0:
                self.repeat_counters[self.pc] -= 1
            else:
                del self.repeat_counters[self.pc]
                self.pc = instr.jump  # step() adds 1, landing just past END
            return None

        if instr.op == "REPEAT_UNTIL":
            if self._eval_condition(instr.args):
                self.repeat_counters.pop(self.pc, None)
                self.pc = instr.jump  # step() adds 1, landing just past END
                return None
            iterations = self.repeat_counters.get(self.pc, 0) + 1
            if iterations > MAX_REPEAT_COUNT:
                raise ScriptError(
                    f"REPEAT UNTIL exceeded the {MAX_REPEAT_COUNT}-iteration limit "
                    "without the condition becoming true"
                )
            self.repeat_counters[self.pc] = iterations
            return None

        if instr.op == "END":
            self.pc = instr.jump - 1  # step() adds 1, landing back on REPEAT
            return None

        if instr.op == "WRITE":
            data_type, address = self._resolve_type_address(instr.args)
            tag = self._find_tag(instr.args["tag_name"]) if "tag_name" in instr.args else None
            if tag is not None and tag.get("mode") == "Calc":
                raise ScriptError(f"'{tag['name']}' is a calculated tag and can't be written")
            if (tag is not None and tag.get("device") and tag["device"] != self.device
                    and self.device_modbus_getter is not None):
                # A tag is written on its own device, wherever the script currently points.
                current, self.device = self.device, tag["device"]
                try:
                    return self._execute(instr)
                finally:
                    self.device = current
            if tag is not None and self._tag_is_multi_register(tag):
                value = self._eval(parse_expression(instr.args["value_text"]))
                try:
                    registers = self.register_encoder(str(value), tag.get("format") or "U16", int(tag["count"]))
                except ValueError as e:
                    raise ScriptError(f"tag '{tag['name']}': {e}")
                self._do_write_registers(data_type, address, registers, label=tag["name"], value=value)
                return None
            if "tag_name" in instr.args:
                if data_type in BIT_TYPES:
                    value = parse_bit_keyword(instr.args["value_text"])
                else:
                    value = self._eval_int(parse_expression(instr.args["value_text"])) & 0xFFFF
            elif data_type in BIT_TYPES:
                value = instr.args["bit_value"]
            else:
                value = self._eval_int(instr.args["expr"]) & 0xFFFF
            self._do_write(data_type, address, value)
            return None

        if instr.op == "READ":
            if "tag_name" in instr.args:
                tag = self._find_tag(instr.args["tag_name"])
                if tag is None:
                    raise ScriptError(f"unknown tag '{instr.args['tag_name']}'")
                self.log(f"READ {tag['name']} = {self._read_tag(tag)}")
                return None
            data_type, address = self._resolve_type_address(instr.args)
            value = self._do_read(data_type, address)
            self.log(f"READ {data_type} {address} = {value}")
            return None

        if instr.op == "IF":
            if self._eval_condition(instr.args):
                return self._execute(instr.args["then"])
            return None

        if instr.op == "ASSERT":
            self._execute_assert(instr.args)
            return None

        raise ScriptError(f"unknown instruction {instr.op}")

    def _execute_assert(self, args):
        text = args["text"]
        try:
            left = self._eval(args["left"])
            right = self._eval(args["right"])
        except ScriptError as e:
            self.log(f"ASSERT ERROR: {text} -- {e}")
            self.result_callback("ERROR", text, str(e))
            raise
        detail = f"{left} {args['op']} {right}"
        if COMPARATORS[args["op"]](left, right):
            self.log(f"ASSERT PASS: {text}")
            self.result_callback("PASS", text, detail)
        else:
            self.log(f"ASSERT FAIL: {text} ({detail})")
            self.result_callback("FAIL", text, detail)

    def _eval_condition(self, cond):
        left = self._eval(cond["left"])
        right = self._eval(cond["right"])
        return COMPARATORS[cond["op"]](left, right)

    # --- expression evaluation ---

    def _eval_int(self, node):
        value = self._eval(node)
        if isinstance(value, str):
            raise ScriptError("expected a number here, got text")
        return int(value)

    def _eval(self, node):
        try:
            return self._eval_node(node, depth=0)
        except RecursionError:
            raise ScriptError("expression is too deeply nested")

    def _eval_node(self, node, depth):
        if depth > MAX_EXPR_DEPTH:
            raise ScriptError("expression is too deeply nested")
        kind = node[0]

        if kind == "num":
            return node[1]
        if kind == "str":
            return node[1]
        if kind == "var":
            name = node[1]
            if name in self.variables:
                return self.variables[name]
            tag = self._find_tag(name)
            if tag is not None:
                return self._read_tag(tag)
            raise ScriptError(f"undefined variable or tag '{name}'")
        if kind == "read":
            _, data_type, address = node
            value = self._do_read(data_type, address)
            if value is None:
                raise ScriptError(f"read failed for {data_type} {address}")
            return value
        if kind == "neg":
            value = self._eval_node(node[1], depth + 1)
            if isinstance(value, str):
                raise ScriptError("cannot negate text")
            return -value
        if kind == "binop":
            _, op, left_node, right_node = node
            left = self._eval_node(left_node, depth + 1)
            right = self._eval_node(right_node, depth + 1)
            return self._apply_binop(op, left, right)

        raise ScriptError(f"cannot evaluate expression node '{kind}'")

    @staticmethod
    def _apply_binop(op, left, right):
        if op == "+":
            if isinstance(left, str) or isinstance(right, str):
                return f"{left}{right}"
            return left + right
        if isinstance(left, str) or isinstance(right, str):
            raise ScriptError(f"'{op}' cannot be used with text")
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            if right == 0:
                raise ScriptError("division by zero")
            return left / right
        raise ScriptError(f"unknown operator '{op}'")

    def _find_tag(self, name):
        """The current device's tag of that name (two meters both have a V1), else the
        first tag with that name on any device. [DEVICE NAME].TAG picks a device's tag."""
        if name.startswith("[") and "]." in name:
            device, tag_name = name[1:].split("].", 1)
            device = (self.device_resolver(device.strip()) if self.device_resolver else None) or device.strip()
            return next((t for t in self.tags_getter() if t["name"] == tag_name and t.get("device") == device), None)
        matches = [tag for tag in self.tags_getter() if tag["name"] == name]
        own = [tag for tag in matches if tag.get("device") == self.device]
        return (own or matches or [None])[0]

    def _resolve_type_address(self, args):
        if "tag_name" in args:
            tag = self._find_tag(args["tag_name"])
            if tag is None:
                raise ScriptError(f"unknown tag '{args['tag_name']}'")
            try:
                return tag["type"], self.address_converter(tag)
            except ValueError as e:
                raise ScriptError(f"tag '{args['tag_name']}': {e}")
        return args["type"], args["address"]

    def _require_modbus(self):
        if self.device is not None and self.device_modbus_getter is not None:
            modbus = self.device_modbus_getter(self.device)
            if not modbus or not modbus.is_connected():
                raise ScriptError(f"{self.device} is not connected")
            return modbus
        modbus = self.modbus_getter()
        if not modbus or not modbus.is_connected():
            raise ScriptError("no device is connected")
        return modbus

    def _raw_data(self, *args):
        if not self.raw_data_callback:
            return
        if self.device is not None:
            self.raw_data_callback(*args, device=self.device)
        else:
            self.raw_data_callback(*args)

    def _require_server(self):
        server = self.server_getter()
        if not server or not server.running:
            raise ScriptError("Server is not running - start it on the Server tab first")
        return server

    def _do_write(self, data_type, address, value):
        if self.target_mode == "server":
            server = self._require_server()
            ok = server.write_value(data_type, address, value)
            self.log(f"WRITE {data_type} {address} = {value} (server) {'OK' if ok else 'FAILED'}")
            return

        if data_type not in WRITABLE_TYPES:
            raise ScriptError(f"{data_type} is read-only on a real device")
        modbus = self._require_modbus()

        # data_type is already one of the exact space strings the Tags table and
        # Address Table use ("Coil"/"Holding Register"/etc, see TYPE_ALIASES), and
        # `address` is already the raw 0-based protocol offset (scripts have no
        # separate one/zero-based addressing mode) -- both match the interlock's
        # range-dict shape with no conversion needed.
        request_range = {"operation": "write", "space": data_type, "start": address, "end": address, "tag": "Script"}
        if not self.reserve_range(request_range):
            self.log(f"WRITE {data_type} {address} = {value} SKIPPED -- safety interlock: range busy")
            return
        try:
            start_time = time.perf_counter()
            if data_type == "Coil":
                ok = modbus.write_coil(address, bool(value))
            else:
                ok = modbus.write_register(address, value)
            elapsed_ms = (time.perf_counter() - start_time) * 1000
        finally:
            self.release_range(request_range)

        self.log(f"WRITE {data_type} {address} = {value} {'OK' if ok else 'FAILED'}")
        self._raw_data(
            f"Script WRITE {data_type} {address}", value if ok else None, elapsed_ms,
            function_code_for(data_type, is_write=True),
        )

    def _tag_is_multi_register(self, tag):
        return (self.register_encoder is not None and tag["type"] in WRITABLE_TYPES
                and tag["type"] not in BIT_TYPES and int(tag.get("count") or 1) > 1)

    def _read_tag(self, tag):
        """A tag's current value the way the Tags tab shows it: its Count registers,
        decoded with its Format, scaled if scaling is on; bit types read one bit."""
        if tag.get("mode") == "Calc":
            value = self.calc_value_getter(tag) if self.calc_value_getter else None
            if value is None:
                raise ScriptError(f"calculated tag '{tag['name']}' has no value yet (start Tags monitoring)")
            return value
        if tag.get("device") and tag.get("device") != self.device and self.device_modbus_getter is not None:
            # A tag is read from its own device, wherever the script currently points.
            current, self.device = self.device, tag["device"]
            try:
                return self._read_tag(tag)
            finally:
                self.device = current
        data_type = tag["type"]
        try:
            address = self.address_converter(tag)
        except ValueError as e:
            raise ScriptError(f"tag '{tag['name']}': {e}")
        if data_type in BIT_TYPES or self.register_decoder is None:
            value = self._do_read(data_type, address)
            if value is None:
                raise ScriptError(f"read failed for tag '{tag['name']}'")
            return value
        count = max(1, int(tag.get("count") or 1))
        registers = self._read_block(data_type, address, count)
        if registers is None:
            raise ScriptError(f"read failed for tag '{tag['name']}'")
        if self.tag_scaler is not None:
            scaled = self.tag_scaler(tag, registers)
            if scaled is not None:
                return scaled
        value_format = (tag.get("format") or "U16").strip().upper()
        if value_format in ("HEX", "BOOL"):
            return int(registers[0])  # a number to compute with, not the display text
        try:
            decoded = self.register_decoder(registers, value_format)
        except Exception as e:
            raise ScriptError(f"tag '{tag['name']}': can't decode as {value_format} ({e})")
        value = decoded[0] if isinstance(decoded, list) and decoded else decoded
        if isinstance(value, float) and value.is_integer() and value_format.startswith(("U", "S")):
            value = int(value)
        return value

    def _read_block(self, data_type, address, count):
        """count registers starting at address, or None on failure."""
        if self.target_mode == "server":
            server = self._require_server()
            values = [server.read_value(data_type, address + i) for i in range(count)]
            return None if any(v is None for v in values) else values
        modbus = self._require_modbus()
        request_range = {"operation": "read", "space": data_type, "start": address,
                         "end": address + count - 1, "tag": "Script"}
        if not self.reserve_range(request_range):
            self.log(f"READ {data_type} {address} SKIPPED -- safety interlock: range busy")
            return None
        try:
            start_time = time.perf_counter()
            if data_type == "Input Register":
                data = modbus.read_input_registers(address, count)
            else:
                data = modbus.read_registers(address, count)
            elapsed_ms = (time.perf_counter() - start_time) * 1000
        finally:
            self.release_range(request_range)
        self._raw_data(f"Script READ {data_type} {address} x{count}", data, elapsed_ms,
                       function_code_for(data_type, is_write=False))
        if data is None:
            return None
        return list(data) if isinstance(data, list) else [data]

    def _do_write_registers(self, data_type, address, registers, label, value):
        if self.target_mode == "server":
            server = self._require_server()
            ok = all(server.write_value(data_type, address + i, r) for i, r in enumerate(registers))
            self.log(f"WRITE {label} = {value} (server) {'OK' if ok else 'FAILED'}")
            return
        if data_type not in WRITABLE_TYPES:
            raise ScriptError(f"{data_type} is read-only on a real device")
        modbus = self._require_modbus()
        request_range = {"operation": "write", "space": data_type, "start": address,
                         "end": address + len(registers) - 1, "tag": "Script"}
        if not self.reserve_range(request_range):
            self.log(f"WRITE {label} = {value} SKIPPED -- safety interlock: range busy")
            return
        try:
            start_time = time.perf_counter()
            ok = modbus.write_registers(address, registers)
            elapsed_ms = (time.perf_counter() - start_time) * 1000
        finally:
            self.release_range(request_range)
        self.log(f"WRITE {label} = {value} {'OK' if ok else 'FAILED'}")
        self._raw_data(f"Script WRITE {data_type} {address} x{len(registers)}", registers if ok else None,
                       elapsed_ms, function_code_for(data_type, is_write=True, count=len(registers)))

    def _do_read(self, data_type, address):
        if self.target_mode == "server":
            server = self._require_server()
            return server.read_value(data_type, address)

        modbus = self._require_modbus()

        # Same interlock join as _do_write, and for the same reason: Tag Monitoring's
        # poll worker now runs its reads on a real background thread, so a script READ
        # can genuinely land on the wire at the same instant as a Tags-table poll of the
        # same register range without this.
        request_range = {"operation": "read", "space": data_type, "start": address, "end": address, "tag": "Script"}
        if not self.reserve_range(request_range):
            self.log(f"READ {data_type} {address} SKIPPED -- safety interlock: range busy")
            return None
        try:
            start_time = time.perf_counter()
            if data_type == "Coil":
                data = modbus.read_coils(address, 1)
            elif data_type == "Discrete Input":
                data = modbus.read_discrete_inputs(address, 1)
            elif data_type == "Input Register":
                data = modbus.read_input_registers(address, 1)
            else:
                data = modbus.read_registers(address, 1)
            elapsed_ms = (time.perf_counter() - start_time) * 1000
        finally:
            self.release_range(request_range)
        self._raw_data(
            f"Script READ {data_type} {address}", data, elapsed_ms,
            function_code_for(data_type, is_write=False),
        )
        if data is None:
            return None
        value = data[0] if isinstance(data, list) else data
        return int(value)


class ScriptWidget(QWidget):
    """A small, purpose-built test-sequence language: WRITE/READ/WAIT/LOG/LET/REPEAT/REPEAT UNTIL/IF."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_window = parent
        self.runner = None
        self.running = False

        self.step_timer = QTimer(self)
        self.step_timer.setSingleShot(True)
        self.step_timer.timeout.connect(self._resume)

        self._setup_ui()

        # Qt's real placeholder text (setPlaceholderText) doesn't scroll -- its scrollbar
        # range comes from the (empty) document, not the placeholder overlay, so a
        # placeholder this long just gets clipped to the visible viewport with no way to
        # see the rest. Showing it as real, scrollable document text instead (grey until
        # the user actually starts editing) fixes that.
        self.editor.installEventFilter(self)
        self._help_visible = False
        self._show_help_placeholder()

        self._psutil_available = psutil is not None
        if self._psutil_available:
            psutil.cpu_percent(interval=None)  # first call just primes the baseline
            self.cpu_timer = QTimer(self)
            self.cpu_timer.timeout.connect(self._update_cpu_usage)
            self.cpu_timer.start(1000)

    def _button_style(self):
        if self.parent_window is not None and hasattr(self.parent_window, "_get_button_style"):
            return self.parent_window._get_button_style()
        return ""

    def _input_style(self):
        if self.parent_window is not None and hasattr(self.parent_window, "_get_input_style"):
            return self.parent_window._get_input_style()
        return ""

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        control_group = QGroupBox("Script Controls")
        toolbar = QHBoxLayout(control_group)

        toolbar.addWidget(QLabel("Target:"))
        self.target_combo = QComboBox()
        self.target_combo.setStyleSheet(self._input_style())
        self.target_combo.addItem("Client Connection", "client")
        self.target_combo.addItem("Server (Local)", "server")
        self.target_combo.setToolTip(
            "Client Connection: WRITE/READ talk to the device picked in Device (a DEVICE line switches it).\n"
            "Server (Local): WRITE/READ act directly on this app's own Server tab datastore, "
            "letting a script simulate a device instead of controlling one."
        )
        toolbar.addWidget(self.target_combo)
        apply_dropdown_delegate(self.target_combo, getattr(self.parent_window, "_theme_mode", "light"))
        self.device_selector = DeviceSelector(
            self.parent_window,
            tooltip="The device a Client Connection script starts on -- a DEVICE <name> line switches it")
        toolbar.addWidget(self.device_selector)
        self.target_combo.currentIndexChanged.connect(
            lambda _i: self.device_selector.setVisible(self._target_mode() == "client"))
        toolbar.addSpacing(10)

        self.compile_btn = QPushButton("Compile")
        self.compile_btn.setStyleSheet(self._button_style())
        self.compile_btn.clicked.connect(self._compile)
        toolbar.addWidget(self.compile_btn)

        self.run_btn = QPushButton("Run")
        self.run_btn.setStyleSheet(self._button_style())
        self.run_btn.clicked.connect(self._run)
        toolbar.addWidget(self.run_btn)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setStyleSheet(self._button_style())
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(lambda: self._stop(user_initiated=True))
        toolbar.addWidget(self.stop_btn)

        self.open_btn = QPushButton("Open...")
        self.open_btn.setStyleSheet(self._button_style())
        self.open_btn.clicked.connect(self._open_file)
        toolbar.addWidget(self.open_btn)

        self.save_btn = QPushButton("Save...")
        self.save_btn.setStyleSheet(self._button_style())
        self.save_btn.clicked.connect(self._save_file)
        toolbar.addWidget(self.save_btn)

        self.clear_console_btn = QPushButton("Clear Console")
        self.clear_console_btn.setStyleSheet(self._button_style())
        self.clear_console_btn.clicked.connect(lambda: self.console.clear())
        toolbar.addWidget(self.clear_console_btn)

        self.add_tag_btn = QPushButton("Add Tag")
        self.add_tag_btn.setStyleSheet(self._button_style())
        self.add_tag_btn.clicked.connect(self._open_tag_picker)
        toolbar.addWidget(self.add_tag_btn)

        toolbar.addStretch()

        self.cpu_label = QLabel("CPU: --")
        self.cpu_label.setToolTip("System-wide CPU usage, useful for spotting a script loop that's running hot")
        toolbar.addWidget(self.cpu_label)

        layout.addWidget(control_group)

        main_splitter = QSplitter(Qt.Horizontal)

        editor_splitter = QSplitter(Qt.Vertical)

        self.editor = QPlainTextEdit()
        self.editor.setFont(QFont("Consolas", 10))
        self.editor.setContextMenuPolicy(Qt.CustomContextMenu)
        self.editor.customContextMenuRequested.connect(self._show_editor_context_menu)
        editor_splitter.addWidget(self.editor)

        self.console = QTextEdit()
        self.console.setReadOnly(True)
        self.console.setFont(QFont("Consolas", 10))
        self.console.document().setMaximumBlockCount(5000)
        editor_splitter.addWidget(self.console)

        editor_splitter.setSizes([420, 150])
        main_splitter.addWidget(editor_splitter)

        side_splitter = QSplitter(Qt.Vertical)
        side_splitter.addWidget(self._build_variables_panel())
        side_splitter.addWidget(self._build_results_panel())
        side_splitter.setSizes([220, 220])
        main_splitter.addWidget(side_splitter)
        main_splitter.setSizes([700, 220])
        layout.addWidget(main_splitter, 1)

    def _build_variables_panel(self):
        """A live watch panel: every LET-defined variable in the compiled script, with its
        current value while running -- so a script author can see state without sprinkling
        LOG lines everywhere just to check what a variable holds mid-run."""
        panel = QWidget()
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(4)
        panel_layout.addWidget(QLabel("Variables"))

        self.variables_table = QTableWidget(0, 2)
        self.variables_table.setHorizontalHeaderLabels(["Name", "Value"])
        self.variables_table.verticalHeader().setVisible(False)
        self.variables_table.horizontalHeader().setStretchLastSection(True)
        self.variables_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.variables_table.setSelectionMode(QTableWidget.NoSelection)
        self.variables_table.setStyleSheet(self._table_style())
        panel_layout.addWidget(self.variables_table)
        return panel

    def _build_results_panel(self):
        """Structured PASS/FAIL/ERROR outcomes from ASSERT steps, as a scannable table
        alongside the console log rather than mixed in with every other log line."""
        panel = QWidget()
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(4)
        panel_layout.addWidget(QLabel("Assertion Results"))

        self.results_table = QTableWidget(0, 3)
        self.results_table.setHorizontalHeaderLabels(["Assertion", "Status", "Detail"])
        self.results_table.verticalHeader().setVisible(False)
        self.results_table.horizontalHeader().setStretchLastSection(True)
        self.results_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.results_table.setSelectionMode(QTableWidget.NoSelection)
        self.results_table.setStyleSheet(self._table_style())
        panel_layout.addWidget(self.results_table)
        return panel

    def _reset_results_panel(self):
        self.results_table.setRowCount(0)

    def _record_assert_result(self, status, text, detail):
        table = self.results_table
        row = table.rowCount()
        table.insertRow(row)
        table.setItem(row, 0, QTableWidgetItem(text))
        status_item = QTableWidgetItem(status)
        is_dark = getattr(self.parent_window, "_theme_mode", "light") == "dark"
        status_item.setForeground(QColor(ASSERT_STATUS_COLORS[is_dark][status]))
        table.setItem(row, 1, status_item)
        table.setItem(row, 2, QTableWidgetItem(detail))
        table.scrollToBottom()

    # Keys that don't modify the document -- pure navigation/modifier presses, used to
    # click or scroll around the help text (including to read/copy it) without erasing it.
    _NAV_ONLY_KEYS = {
        Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down,
        Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown,
        Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta,
        Qt.Key_CapsLock, Qt.Key_NumLock, Qt.Key_ScrollLock, Qt.Key_Escape,
    }

    def _key_event_modifies_text(self, event):
        """True for a keystroke that would actually change the document -- typing,
        Enter/Tab/Backspace/Delete, or Ctrl+V paste. False for pure navigation/selection
        keys and clipboard/select-all shortcuts (Ctrl+C, Ctrl+A, ...), so a user can
        click into the help text to scroll it, or select and copy an example out of it,
        without that being mistaken for "starting to write a script"."""
        if event.modifiers() & (Qt.ControlModifier | Qt.MetaModifier):
            return event.key() == Qt.Key_V
        return event.key() not in self._NAV_ONLY_KEYS

    def _apply_help_styling(self, active):
        self._help_visible = active
        self.editor.setStyleSheet(f"color: {self._theme_colors()['text_disabled']};" if active else "")

    def _show_help_placeholder(self):
        self.editor.setPlainText(DEFAULT_SCRIPT_HELP)
        self._apply_help_styling(True)

    def eventFilter(self, obj, event):
        if obj is self.editor:
            if event.type() == QEvent.KeyPress and self._help_visible and self._key_event_modifies_text(event):
                self.editor.clear()
                self._apply_help_styling(False)
            elif event.type() == QEvent.FocusOut and not self.editor.toPlainText().strip():
                self._show_help_placeholder()
        return super().eventFilter(obj, event)

    def _table_style(self):
        if self.parent_window is not None and hasattr(self.parent_window, "_get_table_style"):
            return self.parent_window._get_table_style()
        return ""

    def _reset_variables_panel(self, names):
        """(Re)populate the watch panel with `names`, each shown blank until LET assigns it."""
        table = self.variables_table
        table.setRowCount(len(names))
        for row, name in enumerate(names):
            name_item = QTableWidgetItem(name)
            name_item.setFlags(name_item.flags() & ~Qt.ItemIsEditable)
            table.setItem(row, 0, name_item)
            value_item = QTableWidgetItem("")
            value_item.setFlags(value_item.flags() & ~Qt.ItemIsEditable)
            table.setItem(row, 1, value_item)

    def _refresh_variables_panel(self):
        if self.runner is None:
            return
        values = self.runner.variables
        table = self.variables_table
        for row in range(table.rowCount()):
            name_item = table.item(row, 0)
            if name_item is None:
                continue
            value_item = table.item(row, 1)
            value_item.setText(str(values.get(name_item.text(), "")))

    def _log_console(self, message):
        timestamp = time.strftime("[%H:%M:%S]")
        scrollbar = self.console.verticalScrollBar()
        # Only follow new lines if already scrolled to the bottom -- otherwise scrolling up
        # to read past output gets yanked back down as soon as the script logs again.
        was_at_bottom = scrollbar.value() >= scrollbar.maximum() - 2
        mode = getattr(self.parent_window, "_theme_mode", "light")
        self.console.append(format_log_html(timestamp, message, mode))
        if was_at_bottom:
            scrollbar.setValue(scrollbar.maximum())
        # Also forward to the main window's System Logs, not just this tab's own console.
        if hasattr(self.parent_window, '_log'):
            self.parent_window._log(f"[Script] {message}")

    def _update_cpu_usage(self):
        if not self._psutil_available:
            return
        try:
            percent = psutil.cpu_percent(interval=None)
        except psutil.Error:
            self.cpu_label.setText("CPU: --")
            return
        self.cpu_label.setText(f"CPU: {percent:.1f}%")

    def _show_editor_context_menu(self, pos):
        # Right-clicking INSIDE an existing selection should preserve it (same
        # convention as most text editors) so the menu's Copy actually has
        # something to copy -- unconditionally moving the cursor to the click
        # point here previously collapsed any selection on every right-click,
        # disabling Copy entirely. Only reposition when the click lands outside
        # the current selection, same as right-clicking to place the cursor
        # somewhere new normally does.
        current = self.editor.textCursor()
        click_cursor = self.editor.cursorForPosition(pos)
        click_inside_selection = (
            current.hasSelection()
            and current.selectionStart() <= click_cursor.position() <= current.selectionEnd()
        )
        if not click_inside_selection:
            self.editor.setTextCursor(click_cursor)

        menu = self.editor.createStandardContextMenu()
        menu.addSeparator()

        tags_menu = menu.addMenu("Insert Tag")
        tags = []
        if self.parent_window is not None and hasattr(self.parent_window, "_get_monitoring_tags"):
            tags = self.parent_window._get_monitoring_tags()

        if not tags:
            no_tags_action = tags_menu.addAction("No tags configured")
            no_tags_action.setEnabled(False)
        else:
            for tag in tags:
                alias = REVERSE_TYPE_ALIASES.get(tag["type"], tag["type"])
                action = tags_menu.addAction(f"{tag['name']}  ({alias} {tag['address']})")
                action.triggered.connect(lambda checked=False, t=tag: self._insert_tag_reference(t))

        menu.exec(self.editor.mapToGlobal(pos))

    def _device_at_cursor(self):
        """The device a line at the cursor would run against: the last DEVICE line above
        it, else the Device selector's."""
        cursor = self.editor.textCursor()
        lines = self.editor.toPlainText().splitlines()[:cursor.blockNumber()]
        for line in reversed(lines):
            stripped = line.strip()
            if stripped.upper().startswith("DEVICE "):
                return self._resolve_device_name(stripped[7:].strip().strip('"').strip("'"))
        return self.device_selector.device()

    def _insert_tag_reference(self, tag):
        device = tag.get("device")
        if (device and len(getattr(self.parent_window, "tag_devices", [])) > 1
                and device != self._device_at_cursor()):
            # Put "DEVICE <name>" on its own line above, so the tag resolves on its device.
            cursor = self.editor.textCursor()
            column = cursor.positionInBlock()
            cursor.movePosition(cursor.MoveOperation.StartOfBlock)
            cursor.insertText(f"DEVICE {device}\n")
            cursor.movePosition(cursor.MoveOperation.Right, n=column)
            self.editor.setTextCursor(cursor)
        self.editor.insertPlainText(tag["name"])

    def _open_tag_picker(self):
        tags = []
        if self.parent_window is not None and hasattr(self.parent_window, "_get_monitoring_tags"):
            tags = self.parent_window._get_monitoring_tags()

        dialog = TagPickerDialog(
            tags,
            self,
            hint_text="Select a tag to insert",
            empty_hint_text="No tags configured yet",
        )
        if dialog.exec() != QDialog.Accepted:
            return
        if dialog.wants_add_tag():
            self._add_tag_and_switch()
            return
        tag = dialog.chosen_tag()
        if tag is not None:
            self._insert_tag_reference(tag)

    def _add_tag_and_switch(self):
        if self.parent_window is None or not hasattr(self.parent_window, "_add_monitoring_tag"):
            return
        self.parent_window._add_monitoring_tag()
        tab_widget = getattr(self.parent_window, "tab_widget", None)
        if tab_widget is None:
            return
        for i in range(tab_widget.count()):
            if tab_widget.tabText(i) == "Tags":
                tab_widget.setCurrentIndex(i)
                break

    def _target_mode(self):
        return self.target_combo.currentData()

    def _check_target_ready(self):
        if self._target_mode() == "server":
            server = getattr(self.parent_window, "server_widget", None)
            if server and server.running:
                return True
            QMessageBox.warning(self, "Server Not Running", "Start the Server tab before running a Server (Local) script.")
            return False

        if self.device_selector.is_connected():
            return True
        name = self.device_selector.device() or "the device"
        QMessageBox.warning(self, "Not Connected", f"Connect {name} before running a Client Connection script.")
        return False

    def _compile(self):
        """Validate the script's syntax without running it against a device."""
        try:
            instructions = parse_script(self.editor.toPlainText())
        except ScriptError as e:
            self._log_console(f"Compile failed: {e}")
            QMessageBox.warning(self, "Compile Error", str(e))
            return
        except Exception as e:
            self._log_console(f"Compile failed: {e}")
            QMessageBox.warning(self, "Compile Error", f"Could not parse script: {e}")
            return

        self._reset_variables_panel(collect_variable_names(instructions))
        self._reset_results_panel()
        self._log_console(f"Compiled OK - {len(instructions)} instruction(s)")
        QMessageBox.information(self, "Compile", f"Script compiled successfully ({len(instructions)} instruction(s)).")

    def _theme_colors(self):
        return get_colors(getattr(self.parent_window, "_theme_mode", "light"))

    def _confirm_run_on_live_system(self):
        settings = QSettings("ModbusLens", "ModbusLens")
        if settings.value(HIDE_RUN_WARNING_KEY, False, type=bool):
            return True

        c = self._theme_colors()
        box = QMessageBox(self)
        # NoIcon, not the stock Warning glyph: that stock triangle is a saturated,
        # platform-drawn yellow/orange that ignores the app's theme entirely and
        # looks out of place against its otherwise muted, flat palette.
        box.setIcon(QMessageBox.NoIcon)
        box.setWindowTitle("Run Script")
        box.setText(
            "This script can WRITE to a live Modbus device.\n\n"
            "Running it against a real, in-service system can change outputs, setpoints, "
            "or coils unexpectedly. Review the script and make sure you understand what "
            "it does before running it against live equipment."
        )
        box.setStyleSheet(f"""
            QMessageBox {{
                background-color: {c["surface"]};
            }}
            QMessageBox QLabel {{
                color: {c["text"]};
            }}
        """)
        remember_checkbox = QCheckBox("Don't remind me again")
        box.setCheckBox(remember_checkbox)
        run_btn = box.addButton("Run", QMessageBox.AcceptRole)
        cancel_btn = box.addButton("Cancel", QMessageBox.RejectRole)
        box.setDefaultButton(cancel_btn)
        button_style = self._button_style()
        if button_style:
            run_btn.setStyleSheet(button_style)
            cancel_btn.setStyleSheet(button_style)
        box.exec()

        if remember_checkbox.isChecked():
            settings.setValue(HIDE_RUN_WARNING_KEY, True)
        return box.clickedButton() is not cancel_btn

    def _run(self):
        if self.running:
            return
        if not self._check_target_ready():
            return

        try:
            instructions = parse_script(self.editor.toPlainText())
        except ScriptError as e:
            QMessageBox.warning(self, "Script Error", str(e))
            return
        except Exception as e:
            # A parser bug should not crash the app -- fail the run with a message instead.
            QMessageBox.warning(self, "Script Error", f"Could not parse script: {e}")
            return
        if not instructions:
            QMessageBox.warning(self, "Empty Script", "Nothing to run.")
            return

        target_mode = self._target_mode()
        # A Server-target script only ever touches this app's own local simulator, so the
        # live-equipment warning (meant for a real remote device) doesn't apply to it.
        if target_mode == "client" and not self._confirm_run_on_live_system():
            return

        self.runner = ScriptRunner(
            lambda: getattr(self.parent_window, "modbus", None),
            lambda: getattr(self.parent_window, "server_widget", None),
            target_mode,
            self._log_console,
            getattr(self.parent_window, "_display_raw_data", None),
            getattr(self.parent_window, "_get_monitoring_tags", None),
            getattr(self.parent_window, "_reserve_range", None),
            getattr(self.parent_window, "_release_range", None),
            self._record_assert_result,
            device=self.device_selector.device() if target_mode == "client" else None,
            device_resolver=self._resolve_device_name,
            device_modbus_getter=getattr(self.parent_window, "_device_view", None),
            address_converter=getattr(self.parent_window, "_tag_user_address_to_offset", None),
            register_decoder=getattr(self.parent_window, "_decode_register_values", None),
            register_encoder=getattr(self.parent_window, "_parse_register_values", None),
            tag_scaler=self._tag_scaled_value,
            calc_value_getter=lambda tag: getattr(self.parent_window, "monitoring_manager").calc_values.get(
                (tag.get("device", ""), tag["name"])),
        )
        self.runner.load(instructions)
        self._reset_variables_panel(collect_variable_names(instructions))
        self._reset_results_panel()
        self.running = True
        self.run_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.target_combo.setEnabled(False)
        self.device_selector.setEnabled(False)
        self.editor.setReadOnly(True)
        self._log_console(f"Script started (target: {self.target_combo.currentText()})")
        self._resume()

    def _tag_scaled_value(self, tag, registers):
        """The tag's engineering value if Tags-tab scaling is on for it, else None."""
        manager = getattr(self.parent_window, "monitoring_manager", None)
        if manager is None:
            return None
        text = manager.compute_engineering_value(tag, registers)
        try:
            return float(text) if text != "" else None
        except (TypeError, ValueError):
            return None

    def _resolve_device_name(self, name):
        """DEVICE lines match device names case-insensitively."""
        for device in getattr(self.parent_window, "tag_devices", []):
            if device["name"].strip().lower() == name.strip().lower():
                return device["name"]
        return None

    def _resume(self):
        if not self.running or self.runner is None:
            return
        try:
            wait_ms = self.runner.step()
        except ScriptError as e:
            self._log_console(f"Error: {e}")
            self._stop()
            return
        except Exception as e:
            # Anything unexpected stops the script cleanly rather than propagating out of
            # a timer callback and potentially destabilizing the rest of the application.
            self._log_console(f"Unexpected error, stopping script: {e}")
            self._stop()
            return

        self._refresh_variables_panel()

        if self.runner.finished():
            self._log_console("Script finished")
            self._stop()
            return

        self.step_timer.start(max(MIN_STEP_INTERVAL_MS, wait_ms or 0))

    def _stop(self, user_initiated=False):
        self.step_timer.stop()
        self.running = False
        self.runner = None
        self.run_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.target_combo.setEnabled(True)
        self.device_selector.setEnabled(True)
        self.editor.setReadOnly(False)
        if user_initiated:
            self._log_console("Script stopped")

    def _open_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Open Script", "", "ModbusLens Scripts (*.mls);;Text Files (*.txt);;All Files (*)")
        if not file_path:
            return
        try:
            with open(file_path, encoding="utf-8") as f:
                self.editor.setPlainText(f.read())
            self._apply_help_styling(False)
        except OSError as e:
            QMessageBox.warning(self, "Open Failed", str(e))

    def _save_file(self):
        file_path, _ = QFileDialog.getSaveFileName(self, "Save Script", "script.mls", "ModbusLens Scripts (*.mls);;Text Files (*.txt)")
        if not file_path:
            return
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(self.editor.toPlainText())
        except OSError as e:
            QMessageBox.warning(self, "Save Failed", str(e))
