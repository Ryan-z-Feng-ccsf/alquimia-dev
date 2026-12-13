# Commits

- Commit only when the user explicitly asks. Never commit, amend or push on your own.
- `.githooks/commit-msg` enforces this format. A new clone enables it once with
  `git config core.hooksPath .githooks`.
- Use this format for every commit in the repository, whatever the scope:

```
feat(mcp): expose auxiliary output in react

- Send GetAuxiliaryOutput vectors in CreateEngineProcessSnapshot() from
  the C engine process.
- Expose mineral_saturation_index in the react state, returning null with a
  reason when an engine does not fill a field.

Notes: <optional — why, follow-ups, related eval results>
```

- Types: `feat`, `fix`, `refactor`, `test`, `docs`, `build`, `ci`, `chore`.
- Scopes, lowercase: `mcp`, `onnx`, `drivers`, `cmake`, `ci`, `benchmarks`, `alquimia`.
- Subject: imperative, at most 72 characters, no final period.
- Body: concise bullets grouped by change, not one section per file. Bullets start uppercase,
  end with a period and wrap at ~72 characters. Omit the body for trivial changes.
- An optional final `Notes:` paragraph.
