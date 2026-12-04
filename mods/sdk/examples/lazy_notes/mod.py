"""Lazy mod with an explicitly approved isolated-data operation."""


def init(api):
    # This hook runs only after Load now is selected in the Mods screen and the
    # filesystem.write permission has been granted there.
    try:
        api.require("filesystem.write")
    except PermissionError:
        return
    api.write_data("note.txt", "Hello from a lazy mod\n")
