def sanitize_csv_cell(value):
    if not isinstance(value, str):
        return value
    index = 0
    while index < len(value) and (value[index].isspace() or ord(value[index]) < 32 or ord(value[index]) == 127):
        index += 1
    if index < len(value) and value[index] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def sanitize_csv_row(row):
    if isinstance(row, dict):
        return {key: sanitize_csv_cell(value) for key, value in row.items()}
    return [sanitize_csv_cell(value) for value in row]
