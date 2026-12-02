<p align="right"><a href="README.md">한국어</a> · <b>English</b> · <a href="README.ja.md">日本語</a> · <a href="README.zh-CN.md">中文</a></p>

# ccp

Usage freshness update: macOS installs a GUI LaunchAgent that refreshes logged-in Claude profiles sequentially every 15 minutes. Values older than 30 minutes are dimmed and timestamped. Expired weekly/model windows roll forward by 7 days as **0% used, estimated**; Fable uses its own reset time. An expired session (5h) window is not rolled by +5h — it is not periodic (the next one opens on next use), so it becomes a new window (0% used, no reset time), still marked estimated. Accounts for which the API returns no session-limit entry at all (measured 2026-11-27: Max-tier accounts, even mid-use) have **no 5h limit**: the menu shows `-` and `no 5h limit`, the status line `5h none`. Only a blank without that marker (old snapshot format, null value) is still shown dimmed as `reset · estimated`. Display only; the cached blank and account picking are unchanged. The menu now queries values older than 60 seconds on the spot and waits up to `CCP_MENU_WAIT` seconds (default 5, `0` = don't wait); a drawn value older than 2 minutes is labelled `N min ago`. Reset times are snapped to the nearest minute, so ccp may show `08:00` where Claude's `/usage` text says `7:59am` — the same instant. The 12-column cache format stays compatible. See the [current setup, opt-out and removal instructions](README.md#사용량의-낡음리셋주기-갱신). `/usage` still does not invoke a model or consume credits.

A zsh tool for switching between several Claude Code accounts without logging out and back in.

When one account hits its quota you move to another, and **conversation history, settings and skills carry over**.
One screen shows how much each account has left. Codex CLI accounts appear in the same menu.

```
  ━ left · ┃ time elapsed (end = reset) · ┃ on ━ = some will go unused · ◀ limiting · ✕ used up
 Claude               usable  weekly left       5h left                Fable left        reset (limiting)
▸ ★  1) team             43%  ────━━━━┃━  62%   ─━━━━━━━┃━  93%  ↻45m  ──────━━┃━  43%◀  Fr 03:13
     0) default          85%  ──━━┃━━━━━  85%◀  ─━━┃━━━━━━  90%        ━━━━┃━━━━━  95%   Su 21:53
     2) personal          0%  ──━━━┃━━━━  80%   ──────┃─── ✕ 0%        ───━━┃━━━━  70%   ↻2h
  pick 1) team — resets first — unused quota is lost
  Enter = 1) team · d details (bar per limit) · t reset calendar · ↑↓ move · a add · e edit · x delete · q close
```

Type `ccp` to get this screen; Enter alone opens the account with the most room right now.

## Getting started

Requirements: macOS or Linux, zsh (default on macOS), python3 (ships with macOS), and Claude Code already installed.

Paste these three lines into a terminal.

```bash
git clone https://github.com/ssimu/ccp.git ~/projects/ccp
~/projects/ccp/install.sh
source ~/.zshrc
```

The installer adds one line to `~/.zshrc` and creates a config file. Running it again is safe. It never copies login tokens.

Now run `ccp`.

```bash
ccp
```

1. The menu opens. At first it shows only the account you already use ("기본", the default) and a hint to press `a` to add one.
2. Press `a` and answer: name (e.g. `team`), alias (e.g. `cct`, optional), note. Back in the menu, the new account appears as not logged in.
3. Move to that line and press Enter. Claude Code opens as that account; run `/login` there.

Repeat 2–3 for each account and you are done. The name becomes the profile directory name, so ASCII is easiest; the alias is a short command such as `cct` that opens that account directly from the terminal.
Do not add the `~/.claude` account you already use. It is always item 0.

> Prefer a file? Put one account per line in `~/.config/ccp/profiles.tsv` (tool, name, alias, note, tab-separated) and run `ccp-sync`. Accounts added from the menu are recorded there too.

## Usage

| Type this | And this happens |
|---|---|
| `ccp` | The menu. Arrow keys to choose, Enter to open. **Just Enter opens the recommended account** |
| `ccp team` or `cct` | Straight into that account. A list of **conversations from this folder** comes first — `↓` to one and Enter brings it over and continues it; item 0 (the default) starts fresh |
| `ccp team --take` | No questions: **bring over the latest conversation** and continue. This is the one you use when a quota runs out. `--take f7745fb0` picks one by ID prefix |
| `ccp team -c` / `-r <id>` | Claude Code's own continue/resume flags, passed through (no list). Two accounts then write the same transcript, so the bring-over above is usually better |
| `ccp-usage` | Remaining quota only, no menu |
| `ccp-ls` | Who is logged in where |
| `ccp-new name alias` | One more account |
| `ccp-edit name new-name new-alias` | Rename / change alias. The folder moves too, so the login is kept |
| `ccp-rm name` | Remove an account. Only its login goes away; history stays |

The list works like the account menu: `↑↓` (or `j` `k`) to move, a digit jumps to that number, Enter selects, `q` or Esc cancels. It clears the screen first, so the quota table of the account menu does not linger. Conversations are grouped into today, this week and earlier, with branch, transcript size, and marks for held by another account, open in this account, or continued in another session.
It also includes conversations from other worktrees of the same repository (Orca etc.), and marks conversations held by another account or continued in another session.
Bringing over is a copy (Claude Code's `--fork-session`): the original is untouched, nothing tangles even if it is still open on the other account, and everything since the last compaction comes along.
Turn the list off with `CCP_PICK_SESSION=0` in `~/.config/ccp/config.zsh`; `CCP_PICK_N=12` changes how many are shown.

The big number is the **tightest** of the weekly, 5-hour and Fable limits (what you can actually use now); next to it a thin-line bar (`─` used on the left · `━` left on the right) and a `61%` figure per limit show what each has **left**. Colours follow what is left (yellow at 30% or less, red at 10% or less); the binding limit's figure is bold with `◀`, a used-up one is red `✕ 0%`. The top line is a legend for these marks; the selected row gets a leading `▸` and a bold underlined name, the pick gets `★`. The cyan tick `┃` on each bar is how much of that limit's reset window (7 days / 5 hours) has passed: it moves left to right and reaches the right end just before the reset. A tick on `━` means some quota will be left unused at the reset (fine to use it first); a tick on `─` means you are burning faster than the window — the same direction as the status line's `주 ██░░░┃`. No tick on estimated values after a missed reset. The last column is when the binding limit refills (`↻3h` within 24 hours, `weekday HH:MM` beyond), and a 5-hour window that frees within the hour gets `↻45m` after its number. Narrow terminals get 6-cell bars, very narrow ones numbers only (the reset column always stays; names shrink first). The pick favours remaining ÷ hours-to-reset, so an account that resets sooner can beat one with more left; the pick line then says why.

In the menu: `↑↓` (or `j` `k`) to move, a digit jumps to that number, `q` leaves. `d` opens details (a bar per limit), `t` the 7-day reset calendar; press the same key again to return. In details, `v` toggles graph and table.

The details view (`d`) is a **comparison chart**: one line per account with weekly, session and Fable *remaining* drawn as equal-width bars so accounts line up, each followed by the % left and "in 3d14h · 11/9 Mon 15:00" (time until reset and when it frees). The `┃` inside a bar marks the time left in that window — a bar longer than `┃` means you are under pace. The 7-day reset calendar (`t`) puts every account's weekly reset on one axis. Narrow terminals shorten the bars and text, and very narrow ones fall back to the table.

Running ccp on several Macs and dispatching work from one of them to the others: `docs/fleet.md` (Korean).
You can also manage accounts right there: `a` adds one, `e` on the selected line renames it or changes its alias, `x` removes it (`d` is details). When not on a terminal (piped), type `d N` (or `x N`) on one line to remove, or just `d`/`t` to print that view and be asked again. Answer a few prompts and you are back in the menu.

The status line at the bottom of Claude Code always shows the current account and remaining quota.

```
team:me@example.com │ Opus │ 주 ██░░┃░ 38%  5h █░░░┃░ 12%  Fable ███┃░░ 47% │ ~/proj │ ctx 12% │ git main
```

`주` is the weekly window, `5h` the 5-hour one (`labels = full` spells them out as 주간 · 세션). The `┃` inside a bar is where you are in that window: nearer the right edge means closer to reset, and a bar that stops short of `┃` means you are under pace (same reading as the ccp menu). Yellow from 70% used, red from 90%.
Set `show_reset = yes` in `statusline.conf` to also print the time until reset.
Weekly and session come straight from Claude Code. The **model-only weekly quota** (e.g. Fable) is not handed to the status line,
so ccp shows its cached `/usage` lookup as `Fable ███┃░░ 47%`, refreshed in the background once it is older than `model_quota_ttl` (default 5 minutes); a trailing `~` marks a stale value. Weekly and 5h figures merge Claude Code's values (as of that session's last reply) with ccp's cache: same window → the larger usage, different reset → the later window. Accounts without a 5h limit show a dimmed `5h none`.

## FAQ

**Do I lose my conversation when I switch?**
No. History, settings and skills are shared by all accounts; only the login differs.
When a quota runs out, `ccp team` opens another account and you pick the conversation from the list (or `ccp team --take`). That is the main use case.

**Does checking the quota cost credits or tokens?**
No. None of the three paths calls a model.
- Status line: it only reads the `rate_limits` values Claude Code already hands to the status line script. No request is made.
- Claude accounts in the menu: `claude -p /usage`. `/usage` is a built-in command that queries the usage API and sends nothing to the model.
  Its JSON output confirms it: 0 model turns, 0 USD, 0 input and output tokens.
- Codex accounts in the menu: two read-only requests to `codex app-server` (account and rate limits).
The few seconds before the menu appears are network round trips; they do not count against your quota.

**Claude asks me to log in again, or the menu says `keychain locked`.**
On macOS the token lives in the login keychain. In an SSH shell or a session started outside the desktop the keychain is locked, so Claude Code falls back to a file, and that split breaks the login later.
ccp therefore refuses to start claude from a locked shell and shows `keychain locked` in the menu. Open it from a desktop terminal.
For an account that is already broken: `ccp-recover status`, then `ccp-recover login`. Remote Macs (Herdr/hc) are covered in [docs/recovery.md](docs/recovery.md).

**I want to add, remove or rename accounts.**
Three ways, same result.
- In the menu: `ccp` → `a` to add, select a line and `e` to edit, `x` to remove.
- Commands: `ccp-new name alias`, `ccp-edit name new-name new-alias`, `ccp-rm name`.
- File: edit `~/.config/ccp/profiles.tsv`, then `ccp-sync`. Folders of removed lines go with `ccp-rm` or `rm -rf ~/.claude-profiles/<name>`.
Removing an account deletes only its login; history and settings stay. Item 0, the default, cannot be removed or renamed.

**I always run with `--dangerously-skip-permissions`.**
Uncomment this line in `~/.config/ccp/config.zsh`. Make sure you know what the flag disables.
```zsh
CCP_CLAUDE_ARGS=(--dangerously-skip-permissions)
```

**I use Codex too.**
If the `codex` command exists, it appears in the menu automatically. For several Codex accounts, put `codex` in the tool column.
Example line: `codex	work	cxw	company workspace`
- **A profile is one workspace.** Make one for your personal workspace and one per team. When you run `CODEX_HOME=~/.codex-profiles/<name> codex login`
  in each, pick that workspace on the browser approval screen. Quotas are per workspace even under the same ChatGPT login.
- **Spotting duplicates.** Codex does not report the workspace name, so the menu shows only your profile name and plan (pro/team).
  If two profiles show the same email, plan and usage, they are logged into the same workspace; run `codex login` again in one and pick the other.
- **Codex's own footer** gets model, 5-hour limit, weekly limit and context: the installer writes `[tui] status_line` into `~/.codex/config.toml`
  (left alone if already set). Change the items with `/statusline` inside Codex. Codex cannot run an external status line script, so the ccp profile
  name cannot appear there; use the ccp menu for that.

**The menu takes a few seconds.**
That is the quota lookup per account: about 3 seconds each, run in parallel, so the total is about the same. As noted above, it costs no credits.

**Can I change the menu language?**
Menu, messages and status line come in English, 한국어, 日本語 and 中文. The default follows your terminal locale (`LANG`);
set `CCP_LANG=en` in `~/.config/ccp/config.zsh` to pin it, or `CCP_LANG=ja ccp` for a one-off.

**Can I change what the status line shows?**
Yes, in `~/.config/ccp/statusline.conf`: which pieces and in what order, the separator, bar width and characters, used vs remaining %,
color thresholds, how the account is shown. Preview while editing with `ccp-statusline`. A few examples:
```
segments = account weekly session      # quota only, no model/dir/git
bar = 0                                # numbers only
percent = left                         # remaining instead of used
account = "{profile}"                  # hide the email
format = "{account} · {weekly} · {session} ▏{dir}"   # free-form template
```
For something completely different, create `~/.config/ccp/statusline.sh` and it runs instead.

**I already have a status line.**
Install with `install.sh --no-statusline` and it is left untouched.

**My MCP servers are missing on the new account.**
MCP settings live in each account's `.claude.json`. Open that account and run `claude mcp add --scope user …` again.

**Launched from a worktree (Orca etc.), `/resume` does not show the conversations from the original folder.**
Claude Code stores history per working directory. When you launch through a `ccp` profile, a linked worktree shares the history folder of its main checkout. History that already piled up separately: preview with `ccp-migrate -n`, merge with `ccp-migrate` — this also shares `file-history`, so rewind keeps working after you switch accounts. It does not apply to the default profile (plain `claude`) — a Claude Code limitation. Turn it off with `CCP_LINK_WORKTREES=0` in `config.zsh`.

**I want to continue a session another account sent to the background.**
Just `ccp team` and pick it from the list (or `ccp team --take <id>`). It comes over as a copy, so nothing tangles even though the other account's daemon still holds the original.
One catch: the session created by backgrounding is an **empty shell with only a title** until it receives its first prompt. Picking that one in Claude Code's `/resume` opens a conversation with all the history missing. The ccp list skips shells and marks the original as "continued in …" — pick the original.
Clean up the leftover background worker as ccp suggests: `ccp <that profile>`, then `claude stop <id>`.

## Troubleshooting

- "command not found: ccp" → open a new terminal or `source ~/.zshrc`
- Your account is not in the menu → you skipped `ccp-sync`
- It says 미로그인 (not logged in) → `ccp <name>`, then `/login`
- An alias does not work → it clashes with an existing command like `cp`. You get a warning when the terminal opens. Pick another name
- Still stuck → open an issue with the command you ran and its output

## More

- [How it works and what not to touch](docs/how-it-works.en.md) — what is shared, what is kept apart, and why
- Uninstall: remove the ccp line from `~/.zshrc`, then `rm -rf ~/projects/ccp ~/.config/ccp ~/.claude-profiles ~/.codex-profiles`. Your `~/.claude` stays as it was.
- Tests: `zsh tests/test_ccp_zsh.sh` · `python3 -m pytest tests`

MIT License
