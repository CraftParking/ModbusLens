def _starts_formula(value):
    index = 0
    while index < len(value) and (value[index].isspace() or ord(value[index]) < 32 or ord(value[index]) == 127):
        index += 1
    return index < len(value) and value[index] in ("=", "+", "-", "@")


def sanitize_csv_cell(value):
    if not isinstance(value, str):
        return value
    return "'" + value if _starts_formula(value) else value


def unsanitize_csv_cell(value):
    if not isinstance(value, str) or not value.startswith("'"):
        return value
    candidate = value[1:]
    return candidate if _starts_formula(candidate) else value


def sanitize_csv_row(row):
    if isinstance(row, dict):
        return {key: sanitize_csv_cell(value) for key, value in row.items()}
    return [sanitize_csv_cell(value) for value in row]


def unsanitize_csv_row(row):
    if isinstance(row, dict):
        return {key: unsanitize_csv_cell(value) for key, value in row.items()}
    return [unsanitize_csv_cell(value) for value in row]
