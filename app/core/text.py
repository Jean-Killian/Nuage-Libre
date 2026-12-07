"""Cleaning of names typed by users (files, folders).

Pure functions, no I/O. Shared by the files and folders modules, which is
why they live in the core rather than in one of them (a module never
reaches into another module's internals).
"""

import unicodedata

# Unicode categories removed from names: control characters (Cc: NUL, CR,
# LF, TAB, DEL, C1 codes...) and line/paragraph separators. CR/LF in a name
# could otherwise break the Content-Disposition header of the download
# (header injection) or the layout of the file list.
_FORBIDDEN_CATEGORIES = frozenset({"Cc", "Zl", "Zp"})
# Bidirectional controls: U+202E (RIGHT-TO-LEFT OVERRIDE) can make
# "invoice‮fdp.exe" DISPLAY as "invoiceexe.pdf", a classic trick to
# disguise a dangerous file. They have no legitimate use in a file name.
_BIDI_CONTROLS = frozenset("؜‎‏‪‫‬‭‮⁦⁧⁨⁩")


def without_invisible_characters(name: str) -> str:
    """Remove control, line/paragraph separator and bidirectional characters."""
    return "".join(
        char
        for char in name
        if unicodedata.category(char) not in _FORBIDDEN_CATEGORIES and char not in _BIDI_CONTROLS
    )
