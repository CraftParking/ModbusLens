FUNCTION_NAMES = {
    0x01: "Read Coils",
    0x02: "Read Discrete Inputs",
    0x03: "Read Holding Registers",
    0x04: "Read Input Registers",
    0x05: "Write Single Coil",
    0x06: "Write Single Register",
    0x0F: "Write Multiple Coils",
    0x10: "Write Multiple Registers",
}

_READ_CODES = {"Coil": 0x01, "Discrete Input": 0x02, "Holding Register": 0x03, "Input Register": 0x04}
_WRITE_SINGLE_CODES = {"Coil": 0x05, "Holding Register": 0x06}
_WRITE_MULTI_CODES = {"Coil": 0x0F, "Holding Register": 0x10}


def function_code_for(type_name, is_write, count=1):
    """Return (code, name) for a Modbus operation on the given register/coil type, based on
    what the caller already knows it just did -- not guessed from a free-form title string."""
    if is_write:
        codes = _WRITE_MULTI_CODES if count > 1 else _WRITE_SINGLE_CODES
    else:
        codes = _READ_CODES
    code = codes.get(type_name)
    if code is None:
        return None, None
    return code, FUNCTION_NAMES[code]


MULTI_WORD_FORMAT_WIDTHS = {
    "U32": 2, "S32": 2, "F32": 2,
    "U64": 4, "S64": 4, "F64": 4,
}

MULTI_WORD_FORMATS = tuple(
    f"{base}{word_order}{byte_order}"
    for base in MULTI_WORD_FORMAT_WIDTHS
    for word_order in ("", "_SWAP")
    for byte_order in ("", "_BSWAP")
)

_FORMAT_WIDTHS = {"U16": 1, "S16": 1, "BOOL": 1, "HEX": 1, **MULTI_WORD_FORMAT_WIDTHS}
_TREND_FORMATS = {"U16", "S16", "HEX", *MULTI_WORD_FORMAT_WIDTHS}


def parse_value_format(value_format):
    """Return (base, swap_words, swap_bytes, bit_field) for a tag format.

    Bit fields use `_BIT<lowest-bit>_<width>` and retain the full register width for
    Raw Hex and Bit View. Suffixes are validated here so every caller accepts exactly
    the same formats.
    """
    text = (value_format or "U16").strip().upper()
    parts = text.split("_")
    base = parts[0]
    swap_words = False
    swap_bytes = False
    bit_field = None
    index = 1
    while index < len(parts):
        part = parts[index]
        if bit_field is not None:
            raise ValueError(f"unsupported value format: {text}")
        if part == "SWAP" and not swap_words:
            swap_words = True
        elif part == "BSWAP" and not swap_bytes:
            swap_bytes = True
        elif (part.startswith("BIT") and part[3:].isdigit()
              and index + 1 < len(parts) and parts[index + 1].isdigit()):
            offset, width = int(part[3:]), int(parts[index + 1])
            bit_width = _FORMAT_WIDTHS.get(base, 1) * 16
            if base not in ("U16", "U32", "U64"):
                raise ValueError(f"bit fields require an unsigned integer format: {text}")
            if width < 1 or offset + width > bit_width:
                raise ValueError(f"bit field exceeds the {bit_width}-bit value: {text}")
            bit_field = (offset, width)
            index += 1
        else:
            raise ValueError(f"unsupported value format: {text}")
        index += 1
    return base, swap_words, swap_bytes, bit_field


def format_word_width(value_format):
    """Registers occupied by one full value, including any order/bit-field suffixes."""
    base, _swap_words, _swap_bytes, _bit_field = parse_value_format(value_format)
    return _FORMAT_WIDTHS.get(base, 1)


def is_trend_value_format(value_format):
    try:
        base, _swap_words, _swap_bytes, _bit_field = parse_value_format(value_format)
    except ValueError:
        return False
    return base in _TREND_FORMATS


def swap_register_bytes(registers):
    return [((int(register) & 0xFF) << 8) | ((int(register) >> 8) & 0xFF)
            for register in registers]


def raw_bit_pattern(registers, value_format):
    """Return the full unsigned value and bit width used by the existing Bit View.

    Byte and word order match numeric decoding. A bit-field suffix does not narrow the
    view: Raw Hex and Bit View continue to show the complete underlying register value.
    """
    _base, swap_words, swap_bytes, _bit_field = parse_value_format(value_format)
    word_width = format_word_width(value_format)
    bit_width = word_width * 16
    words = [int(register) & 0xFFFF for register in registers[:word_width]]
    words += [0] * (word_width - len(words))
    if swap_bytes:
        words = swap_register_bytes(words)
    if swap_words:
        words.reverse()
    raw = 0
    for word in words:
        raw = (raw << 16) | word
    return raw, bit_width
