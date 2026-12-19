# aclarai-obsidian
Obsidian integration for aclarai, including generated syntheses, topic pages, reviewed Markdown edits and rollback.

## Local publisher v1

On Python 3.11+ use the client wheelhouse or, once published, install
`python -m pip install aclarai-obsidian==0.2.0`. The workspace host
serializes publication in a disposable scratch directory. Keep the private
state directory outside the scratch directory on the same filesystem. Do not
sync the journal, which contains note backups and exact pending text.

Publisher stages files outside the scratch directory. Managed references use
a hash of authority, origin and ID. Body changes and citations are tracked
separately from titles. A conflicting manual change stops replacement.
Publication assumes a verified inventory from the provider. Never pass unverified
stock content. Automatic deletion is intentionally disabled.

review() provides a unified diff and digest bound to the proposed group.
apply() requires that digest plus a live verification callback. It journals
the whole group before touching files. Each replacement checks the previous
bytes and uses an atomic rename. The group is recoverable across interruption,
although a concurrent reader can see intermediate files. Keep editors idle
during the short replacement interval. The next publisher instance either
finalizes a completed journal or compensates the partial writes. If compensation
would overwrite an independent edit, it stops for manual reconciliation with
the saved before/after copies. rollback() restores only the exact annotated
passages. Preserve the external state through the rollback period.

Run `python -m pytest tests` and the coordinated host's components/tests suite for
coverage of approval, edit conflict detection and interrupted groups.

The `legacy_blocks`, `index_pages` and `summary_pages` modules support existing services. They do not grant approval to modify a note.
