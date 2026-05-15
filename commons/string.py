"""String utilities used across the project.

Generic helpers that don't belong to any one module. Right now there's only
``camel_to_snake``, used by the sosmed-stream mapper to translate upstream
camelCase JSON keys into the snake_case column names this project uses.
"""


def camel_to_snake(name: str) -> str:
    """Translate camelCase / PascalCase to snake_case.

    Walks the input character by character so it's obvious how each piece
    maps; we'd rather have a longer function than a regex that's hard to
    debug when an unexpected key shows up.

    Examples:
        camel_to_snake("dateCreated")    -> "date_created"
        camel_to_snake("HTTPStatusCode") -> "http_status_code"
        camel_to_snake("from_id")        -> "from_id"     (already snake)
        camel_to_snake("ID")             -> "id"
        camel_to_snake("")               -> ""
    """
    if not name:
        return ""

    out_chars: list[str] = []
    name_length = len(name)
    index = 0
    while index < name_length:
        char = name[index]

        # An uppercase letter starts a new "word" in the snake-cased output,
        # but ONLY if there's something before it to separate from. Without
        # this guard, "Foo" would become "_foo" instead of "foo".
        if char.isupper() and index > 0:
            prev_char = name[index - 1]

            # We insert a "_" between either:
            #   1. a lowercase/digit -> uppercase boundary (fooBar -> foo_bar)
            #   2. an uppercase -> uppercase-followed-by-lowercase boundary
            #      (HTTPStatus -> http_status, not h_t_t_p_status).
            needs_separator = False

            if prev_char.islower() or prev_char.isdigit():
                needs_separator = True
            elif prev_char.isupper():
                # Look ahead: if the *next* char is lowercase, this uppercase
                # starts a new word ("HTTPStatus" -> split before "S").
                if index + 1 < name_length and name[index + 1].islower():
                    needs_separator = True

            # Don't insert a duplicate "_" if the caller already had one.
            if needs_separator and out_chars and out_chars[-1] != "_":
                out_chars.append("_")

        out_chars.append(char.lower())
        index = index + 1

    return "".join(out_chars)
