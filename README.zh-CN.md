<p align="right"><a href="README.md">한국어</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <b>中文</b></p>

# ccp

用量更新：macOS通过GUI LaunchAgent每15分钟依次刷新已登录的Claude配置。超过30分钟的值会变暗并标注获取时间。已过期的周、会话和模型窗口按**已用0%的估算值**进入下一窗口；Fable使用自身的重置时间。API未给出会话（5小时）限额的账号，在菜单和状态栏中以变暗的**已用0%估算**（`已重置 · 估算`）显示；仅影响显示，缓存中的空值和账号选择逻辑不变。保持12列缓存兼容。参见[最新安装、停用和移除步骤](README.md#사용량의-낡음리셋주기-갱신)。`/usage`不调用模型，也不消耗额度。

在多个 Claude Code 账号之间切换、无需登出再登录的 zsh 工具。

一个账号额度用完后换到另一个，**对话记录、设置和技能原样保留**。
一个界面就能看到每个账号还剩多少额度。Codex CLI 账号也出现在同一菜单里。

```
  Claude
  ── 现在可用 ─────────────────────────────────────────
  ▸ 2) team       ← 推荐 · 本周剩余 62% · 2 天后重置
    0) 기본       本周剩余 85% · 5 天后重置
  ── 暂不可用 · 会话窗口重置后恢复 ─────────────────────
    1) personal   ⏳ 会话额度用尽 — 2 小时 12 分后恢复
```

输入 `ccp` 出现这个界面，直接按 Enter 就用当前最宽裕的账号启动。

## 开始

需要：macOS 或 Linux、zsh（macOS 默认）、python3（macOS 自带）、已安装的 Claude Code。

把这三行贴进终端。

```bash
git clone https://github.com/ssimu/ccp.git ~/projects/ccp
~/projects/ccp/install.sh
source ~/.zshrc
```

安装脚本只往 `~/.zshrc` 加一行并生成配置文件，重复运行是安全的，也不会复制任何登录凭据。

现在敲 `ccp`。

```bash
ccp
```

1. 菜单打开。最初只有你正在用的账号（「기본」，默认），并提示按 `a` 添加。
2. 按 `a`，回答名称（如 `team`）、别名（如 `cct`，可留空）、备注。回到菜单后，新账号以「未登录」出现。
3. 移到那一行按 Enter。Claude Code 以该账号打开，在里面执行 `/login`。

每个账号重复 2～3 步即可。名称会成为配置目录名，建议英文；别名是像 `cct` 这样在终端直接打开该账号的短命令。
不用添加你正在用的 `~/.claude` 账号，它永远是 0 号。

> 想用文件管理？在 `~/.config/ccp/profiles.tsv` 里一行一个账号（工具、名称、别名、备注，Tab 分隔），然后 `ccp-sync`。从菜单添加的账号也会记录在这里。

## 用法

| 这样敲 | 就会这样 |
|---|---|
| `ccp` | 出菜单。方向键选，Enter 启动。**直接 Enter 就用推荐账号** |
| `ccp team` 或 `cct` | 直接进那个账号。先出**此文件夹的对话列表** — `↓` 选中后 Enter 就把那段对话带过来接着聊；0 号(默认位置)是新对话 |
| `ccp team --take` | 不询问，**把最近一段对话带过来接着聊**。额度用完要换号时用这个。`--take f7745fb0` 这样用 ID 前几位指定 |
| `ccp team -c` / `-r <id>` | 原样传给 Claude Code 的续聊选项(不出列表)。两个账号会写同一份记录，通常建议用上面的带过来 |
| `ccp-usage` | 不进菜单，只看剩余额度 |
| `ccp-ls` | 每个账号登录的是谁 |
| `ccp-new 名称 别名` | 再加一个账号 |
| `ccp-edit 名称 新名称 新别名` | 改名或改别名。文件夹一并移动，登录保留 |
| `ccp-rm 名称` | 删除账号。只清除它的登录，对话记录保留 |

列表的操作和账号菜单一样：`↑↓`(或 `j` `k`)移动，按数字跳到该编号，Enter 选择，`q` 或 Esc 取消。会先清屏再画，账号菜单的额度表不会留在屏幕上。对话按今天、本周、更早分组，显示分支、记录大小，以及是否被别的账号持有、是否在此账号中已打开、是否已续到别的会话。
列表里也有同一仓库其他工作树(Orca 等)里的对话；被别的账号持有的对话、已续到别的会话的对话会带标记。
带过来是副本(Claude Code 的 `--fork-session`)：不动原始记录，即使原账号还开着也不会弄乱，上次压缩之后的对话全都带上。
不想出列表就在 `~/.config/ccp/config.zsh` 写 `CCP_PICK_SESSION=0`，条数用 `CCP_PICK_N=12`。

菜单里用 `↑↓`（或 `j` `k`）移动，按数字跳到对应编号，`v` 切换图形和表格，`q` 退出。
也可以直接在菜单里管理：`a` 添加，选中某行后 `e` 改名或改别名，`d` 删除。回答几个提示后就回到菜单。

Claude Code 底部状态栏始终显示当前账号和剩余额度。

```
team:me@example.com │ Opus │ 주 ██░░┃░ 38%  5h █░░░┃░ 12%  Fable ███┃░░ 47% │ ~/proj │ ctx 12% │ git main
```

`주` 是本周窗口，`5h` 是 5 小时窗口（`labels = full` 时显示为 주간 · 세션）。条内的 `┃` 是你在该窗口中的当前位置：越靠右越接近重置，条没到 `┃` 说明用得比进度慢（和 ccp 菜单一样的读法）。70% 起变黄，90% 起变红。
想同时显示距重置的时间，在 `statusline.conf` 里设 `show_reset = yes`。
本周和会话由 Claude Code 直接提供。像 Fable 这样的 **按模型的本周额度** 不会传给状态栏，
所以 ccp 把 `/usage` 查到的值缓存后接着显示为 `Fable ███┃░░ 47%`，每 10 分钟后台刷新，过期的值带 `~`。

## 常见问题

**换账号会丢掉对话吗？**
不会。对话记录、设置、技能在所有账号间共享，只有登录不同。
额度用完时，`ccp team` 打开另一个账号，从列表里选那段对话(或 `ccp team --take`)就能接着聊。这是主要用途。

**查询额度会消耗积分或 token 吗？**
不会。三条路径都不调用模型。
- 状态栏：只读取 Claude Code 传给状态栏脚本的 `rate_limits` 值，根本没有发请求。
- 菜单里的 Claude 账号：执行 `claude -p /usage`。`/usage` 是内置命令，只查询用量 API，不向模型发送任何内容。
  JSON 输出可以证实：模型轮次 0、费用 0 USD、输入输出 token 均为 0。
- 菜单里的 Codex 账号：只向 `codex app-server` 发两个只读请求（账号和限额）。
菜单出现前的几秒是网络往返时间，不计入额度。

**想增加、删除或重命名账号。**
三种方式，结果一样。
- 菜单里：`ccp` → `a` 添加，选中某行后 `e` 编辑，`d` 删除。
- 命令：`ccp-new 名称 别名`、`ccp-edit 名称 新名称 新别名`、`ccp-rm 名称`。
- 文件：编辑 `~/.config/ccp/profiles.tsv` 后 `ccp-sync`。删掉的行对应的文件夹用 `ccp-rm` 或 `rm -rf ~/.claude-profiles/名称` 清理。
删除只会清掉该账号的登录，对话记录和设置保留。0 号默认配置不能删除或改名。

**我一直用 `--dangerously-skip-permissions` 启动。**
在 `~/.config/ccp/config.zsh` 里取消这一行的注释。请先弄清这个参数关掉的是什么。
```zsh
CCP_CLAUDE_ARGS=(--dangerously-skip-permissions)
```

**我也用 Codex。**
只要有 `codex` 命令，它就会自动出现在菜单里。想用多个 Codex 账号，把工具列写成 `codex`。
例如：`codex	work	cxw	公司工作区`
- **一个配置 = 一个工作区。** 个人工作区一个、每个团队一个。在各配置里执行 `CODEX_HOME=~/.codex-profiles/名称 codex login` 时，
  在浏览器授权页选择对应工作区。同一个 ChatGPT 账号下各工作区的额度也是分开的。
- **判断是否重复。** Codex 不返回工作区名称，菜单里只显示配置名和套餐（pro/team）。若两个配置的邮箱、套餐、用量完全相同，
  说明登录的是同一个工作区，在其中一个里重新 `codex login` 选另一个工作区即可。
- **Codex 自己的底栏** 也会显示模型、5 小时额度、本周额度和上下文：安装时会往 `~/.codex/config.toml` 写入 `[tui] status_line`（已有则不动）。
  要改项目，在 Codex 里用 `/statusline`。Codex 不能挂外部状态栏脚本，所以 ccp 的配置名无法显示在那里，当前账号请看 ccp 菜单。

**菜单要等几秒才出来。**
那是在查询每个账号的剩余额度：每个约 3 秒，并行执行，总时间也差不多。如上所述，不消耗积分。

**想换菜单语言。**
菜单、提示信息和状态栏支持 中文、English、한국어、日本語。默认跟随终端语言环境（`LANG`），
在 `~/.config/ccp/config.zsh` 里写 `CCP_LANG=zh` 可固定；只想临时切换用 `CCP_LANG=en ccp`。

**想改状态栏的样子。**
在 `~/.config/ccp/statusline.conf` 里设置：显示哪些部分及顺序、分隔符、进度条宽度和字符、已用还是剩余百分比、变色阈值、账号显示格式。
边改边用 `ccp-statusline` 预览。几个例子：
```
segments = account weekly session      # 只看额度，不要模型/目录/git
bar = 0                                # 只要数字
percent = left                         # 显示剩余而不是已用
account = "{profile}"                  # 隐藏邮箱
format = "{account} · {weekly} · {session} ▏{dir}"   # 用模板代替顺序
```
想完全换一套，创建 `~/.config/ccp/statusline.sh`，它会代替内置的运行。

**我已经有状态栏了。**
用 `install.sh --no-statusline` 安装就不会改动它。

**新账号里看不到 MCP 服务器。**
MCP 设置在每个账号各自的 `.claude.json` 里。用那个账号启动后重新执行 `claude mcp add --scope user …`。

**想接着聊另一个账号送到后台的会话。**
直接 `ccp team` 从列表里选(或 `ccp team --take <id>`)即可。是以副本带过来的，原账号的守护进程还持有原会话也不会弄乱记录。
要注意一点：送到后台时新建的那个会话在收到第一条提示之前是**只有标题的空壳**。在 Claude Code 的 `/resume` 里选到它，打开的对话会把之前的内容整个丢掉。ccp 的列表会跳过空壳，并给原会话标上"已续到 …"，请选原会话。
剩下的后台工作进程按 ccp 的提示清理：`ccp <那个配置>` 之后 `claude stop <id>`。

## 排错

- 提示找不到 `ccp` → 开个新终端，或 `source ~/.zshrc`
- 从工作树(Orca 等)启动时 `/resume` 看不到原文件夹的对话 → 通过 `ccp` 选择配置启动即可共用主检出的记录文件夹。已经分开积累的记录先 `ccp-migrate -n` 预览，再 `ccp-migrate`（对默认配置无效）
- 菜单里没有我的账号 → 忘了跑 `ccp-sync`
- 显示「미로그인（未登录）」→ `ccp 名称` 打开后 `/login`
- 别名不管用 → 和 `cp` 之类已有命令重名了。开终端时会有警告。换个名字
- 还是不行 → 开 issue，附上执行的命令和输出

## 更多

- [工作原理与不可触碰的部分](docs/how-it-works.en.md)（英文） — 哪些共享、哪些分开，以及为什么
- 卸载：从 `~/.zshrc` 删掉 ccp 那一行，然后 `rm -rf ~/projects/ccp ~/.config/ccp ~/.claude-profiles ~/.codex-profiles`。`~/.claude` 原样保留。
- 测试：`zsh tests/test_ccp_zsh.sh` · `python3 -m pytest tests`

MIT License
