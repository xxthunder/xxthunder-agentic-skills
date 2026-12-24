"""Public, read-only interface of the backlog and board scripts for other tools.

It may change with any commit, so a consumer pins one commit. The functions that
write are not part of it.

Errors a caller expects: `BacklogError` for content the functions cannot read and for a
failing git call; `OSError` for a file that cannot be opened or a missing git;
`UnicodeDecodeError` for a file that is not UTF-8.

The directory that `remote_backlog` yields exists only inside its `with` block. So
`item_files`, `epics`, `parent_of` and `Item.path` work only there. The other fields of an
`Item`, its text included, stay valid after the block.
"""
from asf.backlog import BacklogError, Item, epics, is_epic, item_files, parent_of, parse_item, remote_backlog
from asf.board import Card, RegistryEntry, read_order, read_registry

__all__ = [
    "BacklogError",
    "Card",
    "Item",
    "RegistryEntry",
    "epics",
    "is_epic",
    "item_files",
    "parent_of",
    "parse_item",
    "read_order",
    "read_registry",
    "remote_backlog",
]
