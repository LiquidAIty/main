---
name: liquidaity-codebase-map
description: Map LiquidAIty's source before editing or making structural claims. Use the installed Codebase Memory CLI before grep, trace callers/imports, qualify coverage, then direct-read current source. Covers Entity/Relationship pairs, blast radius, and CBM limits.
---

# LiquidAIty Codebase Map

For repository development in `C:/Projects/LiquidAIty/main`, use the installed one-shot CLI:
`codebase-memory-mcp cli`, project `C-Projects-LiquidAIty-main`. CBM MCP is for product Cards and
their saved grants, not for this repository workflow. The installed watcher refreshes source; never
run `index_repository`, restart CBM, inspect its cache/database, or launch another frontend.

## Start before grep

Use the smallest useful graph query for the question:

- owners or symbols by name: `search_graph` with a name pattern;
- exact callers/callees or affected neighborhood: `trace_path` for a returned qualified name;
- source for a graph-returned symbol: `get_code_snippet`;
- negative, exhaustive, deletion, rename, or coverage claims: `check_index_coverage` for every
  material evidence path;
- generated/interactive queries only when their edges are needed and the task calls for them.

Use the CLI's own `--help` for exact flags. Do not paste stale flags from older notes. For the typical
flow:

```powershell
codebase-memory-mcp cli search_graph --project C-Projects-LiquidAIty-main --name-pattern "<pattern>" --include-connected true --limit 30
codebase-memory-mcp cli trace_path --project C-Projects-LiquidAIty-main --function-name "<qualified-name>" --direction both --depth 2 --include-tests true
codebase-memory-mcp cli get_code_snippet --project C-Projects-LiquidAIty-main --qualified-name "<qualified-name>"
codebase-memory-mcp cli check_index_coverage --project C-Projects-LiquidAIty-main --paths "<path>" --diagnostics full
```

Only use a qualified name returned by CBM for `trace_path` or `get_code_snippet`.

## When direct search is appropriate

CBM is a directional map, not architecture truth. A zero result, stale generation, `metadata_changed`,
`parse_partial`, `parse_unusable`, skipped/excluded file, or truncated page is not absence proof.

After the CBM pass, use `grep`, glob, and direct reads for exact strings, Markdown, prompts, grants,
manifests, generated code, dynamic registrations, excluded files, and every reported missed-coverage
range. Quote a returned qualified name or path; do not grep the whole repository because the graph
was empty.

`metadata_changed` means the automatic watcher is changing the derived index. Direct-read the material
file and continue; do not narrate or reindex it unless it actually blocks the claim.

## Source truth

- Before editing a first-party `.ts`, `.tsx`, `.py`, or integration-owning `.js`, read its leading
  `Entity:` / `Relationship:` pairs and the complete relevant source body.
- `Entity` names the shared Feature. `Relationship` states what this exact file contributes. Keep an
  accurate pair unchanged; update it only when meaning changes. Do not invent Feature names from filenames.
- Trace both directions for a deletion or rename: inbound/outbound references, exports, routes, tests,
  prompts, config, and dynamic dispatch. Repair surviving neighbors and verify residue.
- Report CBM findings as a map, and confirm the material relationship in current source. Never call a
  graph score or a passing fixture runtime proof.

When a nontrivial task is delegated, the Primary runs CBM and gives exact qualified names, paths,
generation/freshness limits, coverage gaps, and unresolved questions to any read-only scout. Scouts
read current source and do not run CBM or write files.
