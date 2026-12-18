# Changelog

## 0.3.0

- Install once with uv tool install; ftc is an alias for find-that-chat. A quoted question runs a terminal search. Reserved first words remain subcommands; search -- disambiguates a literal reserved question.
- Default terminal and Python search() answers from saved progress, briefly updating exact words (about one second after the first word scan). It no longer spends 20 seconds advancing meaning indexing. refresh() remains the full update.
- Explicit scan command with foreground progress and background start/status/stop. Background jobs run at low priority, keep private count-only logs, stop cleanly and resume saved progress. No permanent service or automatic update checks.
- Search app with recent chats, type-ahead results, paged conversation reading, keyboard controls, settings and remembered system/light/dark appearance. Product page uses the same components and styles with invented sample data.
- The reader identifies each chat’s project folder, shows message dates and offers a resume command or a Markdown download of one indexed conversation.
- Existing vector, ranking, masking, model and index formats are preserved.

## 0.2.0

- Terminal search and a quiet local Python API, sharing retrieval and presentation with the web page.
- Resumable real-size indexing, cached model verification, auto coverage gate and token-budget inference batches.

## 0.1.0

- Local web search for saved Claude Code and Codex conversations.
