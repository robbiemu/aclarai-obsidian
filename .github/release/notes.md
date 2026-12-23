# aclarai-obsidian changelog

## 0.5.1 · Refresh intact folders after macOS tracking

- Recognize a later file status time on macOS when the only flag is `UF_TRACKED`. This lets a managed chat or Hindsight folder refresh after iCloud Drive marks files as tracked.
- Keep existing receipts and require the same file identities, modification times, permissions and bytes. Private staging checks and one-time deliveries remain strict.

## 0.5.0 · A maintained Hindsight folder

- Render an index and linked references in a separate `Aclarai Updates/` folder. Distinct filenames keep a previous one-time delivery addressable.
- Bind the vault and its Obsidian marker, check staged bytes and previous receipts, and recheck the source before replacing the folder. Keep earlier sets in private state.
- Stage private writes through verified directory handles. A changed folder or untrusted staging path stops publication.

## 0.4.1 · Restored higher-tier documentation

- Render summaries, concepts and subjects in the index and connect them to original chat turns. Reject unresolved links and stale citations.
- Publish a complete reader collection to bound scratch with a receipt and retain per-group checkpoints in private state for new workspaces.

## 0.4.0 · Refreshable chat folders

- Render linked transcripts, digests, topic pages and an index. Install or refresh an intact, owned folder with a receipt and atomic directory operations.
- Preserve reviewed one-time Hindsight delivery. Mark new graph pages with `aclarai-generated` and exclude either generated marker from editing.
- Pin contracts 0.4.0.

## 0.3.0 · Reviewed folder delivery

- Render canonical generated pages without creating a publisher or recovering a pending edit.
- Preview an exact folder digest, install only a missing subtree and withdraw unchanged files after verification. Use private state on the same volume and keep other writers idle.
- Refuse editorial targets within a nested Obsidian vault. Scratch publication and grouped edit recovery remain separate.

## 0.2.0 · Coordinated beta

- Publish scoped references with stable names and protected body revisions. Preserve the last verified page during upstream holds.
- Require explicit approval, fresh citations and backups before applying a group. Restore only unchanged annotated passages.
- Centralized legacy page rendering and vault helpers. Use disposable scratch directories and retain private state through rollback.

The package version is independent of the shared interface level, which remains at 1. Use the matching [coordinated release](https://github.com/robbiemu/aclarai/releases) and its exact dependency set in a fresh environment.
