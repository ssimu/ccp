# How ccp works (and what not to touch)

[한국어](how-it-works.md) · **English**

## Claude: one config dir per account

`CLAUDE_CONFIG_DIR` separates everything, including authentication. Run claude with an empty directory and it says `Not logged in`.
A profile is `~/.claude-profiles/<name>/`. Inside it, only `.claude.json` (auth + MCP) is real; everything else is a symlink back to `~/.claude`.

| | What |
|---|---|
| Separate | `.claude.json` |
| Shared (symlink) | `settings.json` `skills` `plugins` `commands` **`projects` (conversation history)** |

- ⚠ **Never symlink `.claude.json`.** Auth and MCP live in the same file; linking it makes two profiles see the same account.
- ⚠ **Always share `projects`.** The whole point of switching when a quota runs out is continuing the conversation.
- Continuing is done as a **copy** (`--resume <transcript file> --fork-session`). Opening the same session ID from two accounts makes both write one transcript,
  and a session that was sent to the background is an empty shell (title only) until its first prompt — resuming it with `-r` drops the whole history (seen 2026-09-21).
  After you pick an account, ccp lists this folder's conversations (plus other worktrees of the same repo) in a picker that works like the account menu (`ccp_pick.py`, clears the screen first; without a terminal it reads a number from stdin); `ccp_link.py sessions` builds the list from the head and tail of each transcript
  (a hundred multi-MB transcripts in ~0.2 s), skips shells, and only marks sessions held by another profile (`sessions/*.json`) or continued elsewhere (`continued-in`).
  `ccp <profile> --take [ID]` does the same without asking.
- ⚠ Inside a profile session `CLAUDE_CONFIG_DIR` stays in the environment and child processes inherit it. When you pick "default", ccp `unset`s it in a subshell first.
- MCP servers are stored in `.claude.json`, so they must be registered and authenticated **per profile** (`claude mcp add --scope user …`).

## Codex: one `CODEX_HOME` per account

codex keeps exactly one account in `auth.json`, so a separate `CODEX_HOME` per profile is the only way.
Only `auth.json` and session/state files are separated; `config.toml` `skills` `plugins` `prompts` `rules` `AGENTS.md` are symlinked to `~/.codex`.
Even with the same ChatGPT login, each workspace needs its own `CODEX_HOME=<dir> codex login`, choosing the workspace in the browser.

- ⚠ If codex rewrites `config.toml` wholesale, the symlink becomes a real file and sharing silently breaks. If a setting only applies on one side, check that link first.

## Where the quota numbers come from

- Claude: `claude -p /usage` per profile, in parallel (about 3 s each). No model call, no tokens.
- Codex: `codex app-server` JSON-RPC (`account/read`, `account/rateLimits/read`), about 1 s, zero tokens.

Each probe emits one 12-column TSV line; `ccp_render.py` reads them all and draws the menu.
Recommendation = among usable accounts, skip any with a limit (weekly, session or model-only such as Fable) at 15% or less left; among the rest, rank by usable amount — min(weekly, session, model left), an unreported session counting as unlimited — divided by time to reset (quota disappears at reset, so spend it first, but only where there is enough to spend). If every account is skipped, there is no recommendation and one line says why. Claude and Codex are ranked separately because their limits mean different things.

## Files

```
ccp.zsh                main — menu, switching, ccp-new, ccp-sync, aliases, Tab completion
ccp_link.py            history linking — worktree → main-checkout folder name (CLAUDE_CODE_PROJECT_DIR_NAME), migration, sessions held by another profile
ccp_i18n.py            UI strings in ko/en/ja/zh; ccp_i18n.zsh is generated from it — never edit by hand
ccp_render.py          menu renderer — cards/table, recommendation, interactive keys
ccp_pick.py            picker for "conversations from this folder", shown after you choose an account; the pick is brought over as a copy
ccp_keys.py            terminal key reader shared by both screens — an arrow sequence followed by Enter in one read loses nothing
ccp_codex.py           codex quota (app-server JSON-RPC → TSV)
statusline.sh          status line entry → ccp_statusline.py (statusline.conf picks pieces, bar, colors, format)
ccp_codex_statusline.py  Codex footer — writes [tui].status_line (model, limits) into ~/.codex/config.toml unless already set
install.sh             installer (idempotent)
profiles.example.tsv   → ~/.config/ccp/profiles.tsv
config.example.zsh     → ~/.config/ccp/config.zsh
tests/                 zsh tests/test_ccp_zsh.sh · python3 -m pytest tests
```

All user state lives outside the repo: `~/.config/ccp/` (settings, menu view), `~/.claude-profiles/`, `~/.codex-profiles/`.

## Status line (optional)

`install.sh` (unless `--no-statusline`) links `statusline.sh` to `~/.claude/statusline-command.sh` and points `statusLine` in `~/.claude/settings.json` at it.
Claude Code then shows `team:me@example.com │ Opus │ 주 ██░░┃░ 38%  5h █░░░┃░ 12%  Fable ███┃░░ 47% │ ~/proj │ ctx 12% │ git main`.
`주간` is the weekly window and `세션` the 5-hour window, each as used %, a 5-cell bar and `↻` time until reset. The numbers come from the `rate_limits`
object Claude Code passes to the status line command (Pro/Max subscriptions, after the first response), merged with ccp's cached `/usage` lookup (the stdin values are as of that session's last reply): same window -> the larger usage, different reset -> the later window. No tokens are spent. Accounts without a 5-hour limit show a dimmed `5h none`.
Colors: yellow from 70% used, red from 90%, bold red at 100% — the same thresholds as the ccp menu. The account email is read from the profile's `.claude.json`.
Requires only python3 (no jq). If you already had a status line, the previous value is printed and replaced.
