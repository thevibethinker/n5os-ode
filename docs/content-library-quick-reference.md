---
created: 2025-11-17
last_edited: 2026-12-02
version: 3.0
provenance: ode-core D5.1; corrected against current CLI and offline fixtures
---
# Content Library Quick Reference

The local SQLite library is stored in `N5/data/content_library.db` under the
installed workspace. `N5OS_WORKSPACE` can select another workspace explicitly.
The first ingest creates an empty schema. Existing incompatible schemas require
a separately reviewed migration; the tools do not migrate them automatically.

## Ingest a text file

```bash
python3 N5/scripts/content_ingest.py /path/to/article.md --type article --dry-run
python3 N5/scripts/content_ingest.py /path/to/article.md --type article --tags "topic:research,audience:team"
```

The source stays in place by default. `--move` explicitly moves it to a canonical
folder under `Knowledge/content-library/` and refuses an existing destination.
`--dry-run` writes no database, source or log changes. Re-ingesting the same
source path skips its existing record. `--no-normalize` preserves raw body text
in the stored representation. `--quiet` returns JSON and still exits nonzero on
failure.

The ingester reads UTF-8 text; a content-type label does not add binary PDF,
audio or video extraction. Its accepted labels are article, deck, paper, book,
framework, social-post, inspiration, link, snippet, podcast, video, quote,
personal and transcript. Use a label only for records authorized in this
workspace. Labels do not grant transfer permission.

Comma-separated ingestion tags use `key:value`. A plain value uses the category
key. Prefer distinct keys when using the dictionary-shaped item API. Tags are
stored in the canonical tags table and can be searched after ingestion.

Normalization uses local heuristics and extracts the first useful paragraph;
it makes no AI call. HTML companion extraction additionally needs the optional
Trafilatura package. This script does not wire web-saving tools or semantic
search automatically.

## Search and inspect

```bash
python3 N5/scripts/content_library.py search --query "trial" --json
python3 N5/scripts/content_library.py search --content-type article --tags topic:research audience:team
python3 N5/scripts/content_library.py search --query "demo" --tags audience:team
python3 N5/scripts/content_library.py search --limit 50
python3 N5/scripts/content_library.py get ITEM_ID --json
python3 N5/scripts/content_library.py tags
python3 N5/scripts/content_library.py list-types
python3 N5/scripts/content_library.py stats
```

All supplied tag filters must match. `--content-type` accepts the stored label;
`--type` is a legacy alias with a narrower fixed choice list. There are no
`add`, `list`, `deprecate` or `sync` CLI commands. The Python API provides
`add` and `deprecate` for explicitly authorized code use.

The separate display CLI supports JSON, a table, or brief lines:

```bash
python3 N5/scripts/content_query.py --search "trial" --type article --tag topic:research --format json
python3 N5/scripts/content_query.py --limit 20 --format brief
```

Optional media columns are returned as null when the database has no media
extension. The core distribution does not install a media ingestion pipeline.

## Storage

`items.content_type` is the current type; `items.type` is a legacy field.
`source_file_path` records the ingested file. The separate `tags` table stores
item ID, key and value. Runtime records are private to the installed workspace;
public Ode contains no database or company records.
