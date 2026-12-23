# aclarai-obsidian

This library renders [aclarai](https://github.com/robbiemu/aclarai) conversations and verified evidence as Markdown. It also protects handwritten notes when the client refreshes generated pages or applies a reviewed edit. Obsidian and its plugins are optional for reading the output.

## Publish a chat collection

The default client includes this package. To use the library directly on Python 3.11+, install from the extracted aclarai 0.6.1 kit in a fresh environment.

```sh
python -m pip install --no-index --find-links ./wheels aclarai-obsidian==0.5.1
```

`render_chats(digests)` returns a map from filenames to UTF-8 bytes. It creates an index, an attributed transcript and digest for each conversation, and pages for shared topics. Each excerpt links back to a turn. The renderer escapes markup and normalizes display whitespace. Keep originals separately for exact formatting.

For the full vault, the host passes the result of `aclarai_reasoning.synthesize_chats(digests)` as `library` to `render_chats(digests, library=pages)`. This adds summaries, concepts and subjects to the index and links numbered citations to transcript turns. The publisher checks identifiers, source revisions, offsets and internal links. It cannot verify the interpretation.

The host locks the workspace and checks the private preview before calling `publish_chats(vault, digests, state, library=pages, dry_run=False)`. A first publish requires a new `aclarai/` subfolder. Later publication checks the receipt and file identities before swapping the entire intact folder. Previous output stays in private state. Extra files and user edits block updates. Keep your own pages outside the generated folder.

Use physical paths on one local filesystem on macOS or Linux with private permissions, hard links and atomic directory swaps. Pause editors and sync while publishing. Repeat an interrupted command with the same workspace and destination. If ownership cannot be verified, preserve all copies and publish to a new destination.

## Reader workspaces and reviewed edits

The workspace host serializes publication in a disposable scratch directory. Keep the private
state directory outside the scratch directory on the same filesystem. Do not
sync the journal, which contains note backups and exact pending text.

`Publisher` stages files outside the scratch directory. Managed references use
a hash of authority, origin and ID. Body changes and citations are tracked
separately from titles. A conflicting manual change stops replacement.
Publication assumes a verified inventory from the provider. Never pass unverified
stock content. Automatic deletion of source checkpoints is intentionally disabled.

In a new reader workspace the host selects `Publisher(..., private_references=True)` for those checkpoints. After reconciling the inventory it calls `publish_library(vault, pages, state)` to install the complete rendered set in the bound scratch directory under `Aclarai Generated/`. A receipt protects that directory from replacement after manual edits. Older workspaces keep their original scratch references and use a separate private preview. Delivery to a real vault has its own approval step.

`review()` provides a unified diff and digest bound to the proposed group.
`apply()` requires that digest plus a live verification callback. It journals
the whole group before touching files. Each replacement checks the previous
bytes and uses an atomic rename. The group is recoverable across interruption,
although a concurrent reader can see intermediate files. Keep editors idle
during the short replacement interval. The next publisher instance either
finalizes a completed journal or compensates the partial writes. If compensation
would overwrite an independent edit, it stops for manual reconciliation with
the saved before/after copies. `rollback()` restores only the exact annotated
passages. Preserve the external state through the rollback period.

## Keep a Hindsight collection current

The host's `sync` command previews a complete view, records approval for the selected source and destination, and can refresh it in the foreground. Start at **`Aclarai Updates/Aclarai-Updates.md`**. The index groups subjects, topics, concepts and syntheses. Each reference has a `live-` filename, so its links stay separate from the `ref-` files of a one-time delivery.

The host supplies verified, consolidated pages to `render_updates(scope, pages)`. It checks source citations and allowed markup before rendering. `update_target(vault)` identifies the existing physical vault and its `.obsidian` directory. `publish_updates` defaults to a dry run. The host holds a lock, checks the approval and supplies a final verification callback. An unchanged set needs no swap. A missing receipt, manual edit, unexpected file or replaced folder blocks automatic refresh.

Keep the private workspace and vault on one local filesystem. Pause competing writers. A verified empty selection leaves an index. Suspension replaces the intact managed set with a notice. Older copies remain private, including material later withdrawn at the source. Backups and other synchronized copies need their own retention policy.

### When macOS marks a file as tracked

After publication, iCloud Drive can mark a file as tracked without changing its contents. Earlier versions could then report an edit and stop the next refresh. With 0.5.1, try the same command again using the original workspace, vault and receipts.

For the managed `aclarai/` and `Aclarai Updates/` folders, the check accepts a later status change time when the only macOS flag is `UF_TRACKED`. It still verifies each file’s identity, size, modification time, permissions and exact contents. Changes during a read still stop the operation. Keep the files downloaded locally. This check cannot prevent conflicts between devices or writers.

## Installing a reviewed Hindsight folder

For a settled Hindsight workspace with incorporation disabled, use the host's `delivery-plan`, `deliver` and `withdraw` commands for a
one-time transfer to an existing Obsidian vault. Keep the normal scratch
publisher outside that vault. The client must supply a current, complete
and citation-checked page set. It can call `render(scope, page)` to reproduce
the exact bytes of a new page in memory.

The separate `delivery` module accepts a physical vault root, a new relative
folder and a dedicated private state directory on the same volume. The caller
serializes writers. `plan` reads the destination metadata and returns the
approval digest. `apply` requires that digest, prepares a private backup and
installs the missing subtree with one exclusive rename. Keep other writers
and sync paused through verification. Existing paths, symbolic links,
a changed destination, a different file set or unsupported filesystem
operations stop delivery.

Use the same digest for `rollback`. It returns the entire unchanged subtree
to private storage. A changed file or an added entry stops removal. Repeating
an interrupted operation reconciles its current location. Preserve the private
receipt, backup and any unfinished staging directories. Inspect conflicts
before taking further action. A returned set is final. Use fresh private state
and a newly approved location for another set.

Run `python -m pytest tests` and the coordinated host's components/tests suite for
coverage of approval, edit conflict detection and interrupted groups.

New Neo4j references carry `aclarai-generated`. Hindsight keeps `hindsight-generated` for reviewed delivery. Both markers exclude generated pages from editorial input.

The `legacy_blocks`, `index_pages` and `summary_pages` modules support existing services. They do not grant approval to modify a note.
