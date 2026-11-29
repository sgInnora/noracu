# Contributing

## Reporting a problem (no clone needed)

The most useful contribution is a report with the tool name and the steps. Two forms ask for what is needed:
[a bug](https://github.com/sgInnora/noracu/issues/new?template=bug.yml), or [an app or site that noracu reads or operates badly](https://github.com/sgInnora/noracu/issues/new?template=app-report.yml). `mac_status` gives the noracu and
macOS versions the forms ask for. For security vulnerabilities, use a
[GitHub Security Advisory](https://github.com/sgInnora/noracu/security/advisories/new), not a public issue.

## Setup

For changing the code:

```bash
git clone https://github.com/sgInnora/noracu.git
cd noracu
npm install
npm test
```

`npm test` runs the e2e suite. On macOS with Accessibility and Screen
Recording permissions granted to your terminal, all checks run; prefix with
`NORACU_CI=1` to skip hardware-dependent checks.

## Rules

- **`docs/tools.md` is generated** — never edit it by hand. After changing any
  tool name, arguments, or description in `src/server.mjs`, run
  `node scripts/gen-tools.mjs` and commit the result. CI fails on a stale
  `tools.md`.
- **Documentation is English** — README, `docs/`, commit messages, and tool
  descriptions in `src/server.mjs` (they are consumed by LLM clients).
- Keep changes minimal and focused: one concern per PR.

## Writing

Everything noracu ships is read by people, by models, or by both. `node scripts/check-copy.mjs` checks the mechanical
rules below; the rest is for review.

1. English everywhere except `docs/README.zh-CN.md`. Chinese elsewhere only inside code examples that show IME-safe
   typing (the text is data there).
2. Docs speak to the reader as "you". Text an agent reads — tool descriptions, results, errors, the `initialize`
   instructions — says "the person" for whoever is at the Mac.
3. Present tense: say what happens.
4. No comparisons with other tools and no superlatives ("the only", "the first", "best").
5. No internal material: no review notes, internal paths, or names of reviewers and models.
6. The iPhone layers are always "experimental and off by default".
7. Tool names, error codes, and the delivery and refusal words (`delivered_verified`, `user_active`, …) are API: never
   reword them in prose.
8. A tool description keeps what changes how the call is made; what only matters once something fails belongs in
   that error, which names the next call.
9. Numbers carry their unit and scope (30 s, screen points, the device and date something was seen on).
10. `npx noracu doctor` is the one spelling of the diagnostic command.
11. One home per fact: link to it instead of repeating it (the README's Docs section maps the homes).
12. An error reads `code: what happened — what to do (delivery=…, retry=…)` in at most 240 characters; a refusal only
    the person can lift says to stop and tell the person (`test/error-literals-unit.mjs` checks the error literals in `src/`).
