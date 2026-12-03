# Contributing

Thanks for your interest! This started as an academic major project, so the scope is kept small on purpose
(one room, one camera, 4 fans + 4 lights — see "Keep it simple" in [CLAUDE.md](CLAUDE.md)).

1. Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and the "Rules that must never be broken" in [CLAUDE.md](CLAUDE.md).
2. Open an issue before large changes.
3. Run the tests for the part you changed (commands in [README.md](README.md) / [CLAUDE.md](CLAUDE.md)) and add tests for new logic.
4. Never commit secrets: `.env`, `secrets.h`, `local.properties`, device keys or Supabase keys.

## Security

Please report security problems privately (GitHub → Security → *Report a vulnerability*) rather than in a public issue.

## Mains safety

Develop with LED / low-voltage loads. Anything connected to mains must be wired or checked by a qualified electrician.
By contributing you agree that your contribution is licensed under the [MIT License](LICENSE).
