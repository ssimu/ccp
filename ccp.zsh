# ccp — Claude Code / Codex 계정 프로필 전환 (zsh)
#
#   ccp              메뉴에서 고른다 (claude·codex 계정을 한 화면에, 사용량·추천 함께 표시)
#                    ↑↓(j/k) 이동 · 숫자 키로 해당 번호 · Enter 실행 · v 그래프/표 전환 · Esc/q 취소
#                    엔터만 치면 추천 계정으로 바로 실행
#                    계정을 고르면 이 폴더(와 같은 저장소의 워크트리)에서 나눈 대화 목록이 뜬다:
#                    번호 = 그 대화를 이 계정으로 가져와 연다(복사본) · Enter = 새 대화 · q = 취소
#                    -c/--continue, -r/--resume 을 직접 주면 목록 없이 그대로 전달. 끄려면 config.zsh 에 CCP_PICK_SESSION=0
#   ccp 2 --take [ID]  묻지 않고 가져온다 — ID(앞자리면 충분) 없으면 가장 최근 대화
#   ccp 2            번호로 바로
#   ccp team         이름으로 (Tab 완성). 양쪽에 같은 이름이 있으면 codex:team 처럼 도구를 붙인다
#   ccp-ls           프로필 + 계정/조직
#   ccp-usage        프로필별 사용량만
#   ccp-new <이름>          claude 프로필 추가 (profiles.tsv 에도 기록)
#   ccp-new --codex <이름>  codex 프로필 추가
#   ccp-rm [--codex] <이름>          프로필 삭제 (로그인만 사라진다. 대화 기록은 공유라 남는다)
#   ccp-edit [--codex] <이름> [새이름] [새별칭|-]   이름·별칭 수정 (디렉터리도 옮겨 로그인 유지)
#   ccp-sync         profiles.tsv 에 있는데 디렉터리가 없는 프로필을 만든다
#   ccp-migrate [-n] 기록 연동 이관(한 번): 프로필마다 따로 쌓인 file-history·paste-cache 를 공유로 합치고,
#                    워크트리 이름으로 쌓인 대화 기록을 메인 체크아웃 폴더로 옮긴다. -n 은 미리 보기
#   메뉴 안에서: a 추가 · e 수정 · d 삭제 (끝나면 메뉴로 돌아온다)
#   ccp-statusline   상태줄 미리보기 (statusline.conf 를 고치면서 확인)
#   claude           기본 프로필(~/.claude)
#
# 설정 (저장소에 없음 — 사람마다 다르다):
#   $CCP_CONFIG_DIR/profiles.tsv   도구<TAB>이름<TAB>별칭<TAB>설명. 계정 수·이름·별칭은 여기서 정한다.
#   $CCP_CONFIG_DIR/config.zsh     CCP_CLAUDE_ARGS 등 실행 옵션 (config.example.zsh 참조)
#   $CCP_CONFIG_DIR/statusline.conf 상태줄에 무엇을 어떻게 보일지 (statusline.example.conf 참조)
#   CCP_CONFIG_DIR 기본값은 ~/.config/ccp
#
# 원리(claude): CLAUDE_CONFIG_DIR 은 인증까지 분리한다(빈 디렉터리로 실행하면 Not logged in).
#   공유(심링크): settings.json skills plugins commands projects(대화 기록)
#                 file-history(되감기용 파일 백업) paste-cache(붙여넣은 원문) — 계정을 바꿔 이어가도 되감기가 산다
#   분리        : .claude.json(인증·MCP), sessions/·jobs/·daemon(백그라운드 데몬이 계정 인증에 묶여 있다)
#   워크트리    : linked worktree(Orca 등)에서 띄우면 CLAUDE_CODE_PROJECT_DIR_NAME 으로 메인 체크아웃의 기록 폴더를
#                 쓰게 한다 — /resume 에 원래 폴더의 대화가 그대로 나온다. 끄려면 config.zsh 에 CCP_LINK_WORKTREES=0.
#                 (Claude Code 가 이 변수를 CLAUDE_CONFIG_DIR 이 있을 때만 받아서, 기본 프로필에는 길이 없다.)
#   ⚠ .claude.json 은 절대 링크하지 말 것 — 링크하면 두 프로필이 같은 계정을 본다.
#
# 원리(codex): CODEX_HOME 을 프로필마다 따로 둔다. codex 는 auth.json 에 계정을 하나만 들고 있어서
#   이 방법 말고는 매번 logout/login 을 반복해야 한다. 같은 ChatGPT 로그인이라도 워크스페이스가
#   다르면 각각 로그인해야 한다(브라우저 승인 화면에서 워크스페이스를 고른다).
#   공유(심링크): config.toml skills plugins prompts rules AGENTS.md
#   분리        : auth.json, sessions/, 히스토리·상태 파일
#   사용량은 `codex app-server` 의 JSON-RPC 로 읽는다 — 모델을 부르지 않으므로 토큰이 안 든다.

# 이 파일이 있는 디렉터리(렌더러·codex 조회 스크립트가 옆에 있다)
_CCP_HOME="${${(%):-%x}:A:h}"

# 사용자 설정. 렌더러(보기 상태 파일)도 같은 디렉터리를 쓰므로 export 한다.
export CCP_CONFIG_DIR="${CCP_CONFIG_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/ccp}"
CCP_PROFILES_TSV="$CCP_CONFIG_DIR/profiles.tsv"

# claude 를 띄울 때 항상 붙일 인자. 기본은 없음. 예: CCP_CLAUDE_ARGS=(--dangerously-skip-permissions)
typeset -ga CCP_CLAUDE_ARGS
[ -f "$CCP_CONFIG_DIR/config.zsh" ] && source "$CCP_CONFIG_DIR/config.zsh"

# 표시 언어. config.zsh 의 CCP_LANG(ko/en/ja/zh)이 있으면 그것, 없으면 로케일(LC_ALL→LC_MESSAGES→LANG)에서.
# ko/ja/zh 가 아니면 en. python 자식(렌더러·statusline)도 같은 값을 쓰도록 export 한다.
_ccp_lang_detect() {
  local l="${CCP_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}}"
  case "${l:l}" in ko*) print ko;; ja*) print ja;; zh*) print zh;; *) print en;; esac
}
export CCP_LANG="$(_ccp_lang_detect)"
source "$_CCP_HOME/ccp_i18n.zsh"          # 문구 사전(생성 파일). 원본은 ccp_i18n.py
_CCP_DEFAULT="$(_ccp_t default)"           # 기본 프로필(~/.claude, ~/.codex)의 표시 이름

CLAUDE_PROFILES="${CLAUDE_PROFILES:-$HOME/.claude-profiles}"
CODEX_PROFILES="${CODEX_PROFILES:-$HOME/.codex-profiles}"

# 프로필 이름 목록 (기본 프로필은 '기본' 으로 표기, 메뉴 0번)
_ccp_list() { print -l "$CLAUDE_PROFILES"/*(N/:t) }
_cxp_list() { print -l "$CODEX_PROFILES"/*(N/:t) }
_cxp_available() { command -v codex >/dev/null 2>&1 }

# 계정/조직 한 줄
_ccp_who() {
  python3 -c "
import json,sys
try: a=json.load(open(sys.argv[1])).get('oauthAccount') or {}
except Exception: print(sys.argv[2]); raise SystemExit
if not a.get('emailAddress'): print(sys.argv[2]); raise SystemExit
print(f\"{a['emailAddress']}  {(a.get('organizationName') or '')[:26]}\")
" "$1" "$(_ccp_t z_nologin)" 2>/dev/null || _ccp_tl z_nologin
}

# macOS 에서 로그인 키체인이 잠긴 맥락(SSH, 데스크톱 세션 밖 launchd)이면 참.
# 거기서 claude 를 띄우면 키체인 대신 .credentials.json 에 토큰을 돌려 두 곳이 어긋나고 로그인이 끊긴다(ccp_usage.py 참조).
# "User interaction is not allowed" 일 때만 잠김 — 키체인 파일이 없거나 다른 오류면 평소처럼 진행. CCP_SKIP_KEYCHAIN_CHECK=1 로 끈다.
_ccp_keychain_locked() {
  [[ "$OSTYPE" == darwin* ]] || return 1
  [[ "${CCP_SKIP_KEYCHAIN_CHECK:-0}" == 1 ]] && return 1
  local kc="$HOME/Library/Keychains/login.keychain-db" out
  [[ -e "$kc" ]] || return 1
  out=$(security show-keychain-info "$kc" 2>&1) && return 1
  [[ "${out:l}" == *"interaction is not allowed"* ]]
}

# 사용량 한 줄. 조회·파싱·캐시는 ccp_usage.py 가 한다(상태줄이 같은 캐시를 읽어 모델 전용 한도를 보인다).
# 계정이 일치하는 로컬 스냅숏을 쓰되, 60초 넘게 묵었으면 그 자리에서 조회해 CCP_MENU_WAIT 초(기본 5)까지 기다린다 —
# 화면은 한 번 그리면 다시 안 그려서, 기다리지 않으면 열 때마다 10~25분 전 값을 본다. 0 이면 기다리지 않는다.
# 상한 안에 못 끝난 프로필은 저장된 값으로 그리고 조회는 뒤에서 마저 끝난다. 인자가 비면 기본 프로필.
_ccp_usage_one() {
  python3 "$_CCP_HOME/ccp_usage.py" menu "${1:-}" "${CCP_MENU_WAIT:-5}" 2>/dev/null \
    || printf '\t\t\t\t\t\tfail\t\t\t\t\t\n'
}

# codex 사용량 한 줄. app-server 에 account/read + account/rateLimits/read 를 던진다(토큰 0, ~1s).
_cxp_usage_one() {
  python3 "$_CCP_HOME/ccp_codex.py" probe "${1:-$HOME/.codex}" 2>/dev/null \
    || printf '\t\t\t\t\t\tfail\t\t\t\t\t\n'
}

_cxp_who() { python3 "$_CCP_HOME/ccp_codex.py" who "${1:-$HOME/.codex}" 2>/dev/null || _ccp_tl z_query_fail }

# ── 렌더러 ─────────────────────────────────────────────────────────────────
# 쓸 수 있는 계정을 위로 올리고, 그중 여유가 가장 큰 하나를 '추천' 으로 찍는다.
# 막힌 계정(세션/주간 소진, 미로그인)은 흐리게 내려 보내 잘못 고르지 않게 한다.
# 렌더러는 옆 파일(ccp_render.py). 여기 heredoc 으로 두면 zsh 안에 파이썬 480줄이 갇혀
# 손대기가 어렵다 — codex 섹션을 붙이면서 분리했다.
# $1=tmpdir  $2="num"이면 번호 붙임  $3=현재 프로필(tool:이름, 없으면 "")  $4..=tool:이름 들
_ccp_render() { python3 "$_CCP_HOME/ccp_render.py" "$@" }

# ── 계정 목록 ───────────────────────────────────────────────────────────────
# 한 화면에 claude 와 codex 를 같이 세운다. 번호는 두 도구를 관통해서 매긴다.
# _CCP_TOOLS/_CCP_NAMES/_CCP_DIRS/_CCP_SPECS 는 같은 순서의 평행 배열.
#   디렉터리가 빈 값이면 그 도구의 기본 홈(claude 는 ~/.claude.json, codex 는 ~/.codex).
_ccp_entries() {
  _CCP_DEFAULT="$(_ccp_t default)"   # 호출 시점의 CCP_LANG 을 따르게(CCP_LANG=en ccp 처럼 한 번만 바꿔 쓸 때)
  _CCP_TOOLS=(); _CCP_NAMES=(); _CCP_DIRS=(); _CCP_SPECS=()
  local n
  _CCP_TOOLS+=(claude); _CCP_NAMES+=("$_CCP_DEFAULT"); _CCP_DIRS+=("");           _CCP_SPECS+=("claude:$_CCP_DEFAULT")
  for n in $(_ccp_list); do
    _CCP_TOOLS+=(claude); _CCP_NAMES+=("$n"); _CCP_DIRS+=("$CLAUDE_PROFILES/$n"); _CCP_SPECS+=("claude:$n")
  done
  _cxp_available || return 0
  _CCP_TOOLS+=(codex);  _CCP_NAMES+=("$_CCP_DEFAULT"); _CCP_DIRS+=("$HOME/.codex"); _CCP_SPECS+=("codex:$_CCP_DEFAULT")
  for n in $(_cxp_list); do
    _CCP_TOOLS+=(codex);  _CCP_NAMES+=("$n"); _CCP_DIRS+=("$CODEX_PROFILES/$n");  _CCP_SPECS+=("codex:$n")
  done
}

# 전 계정 사용량을 병렬로 (순차는 claude 프로필당 ~3.5s, codex 는 ~1s)
_ccp_collect() {
  # 백그라운드 조회의 [n] pid / done 알림을 죽인다 — 메뉴가 그걸로 뒤덮인다.
  setopt localoptions nomonitor nonotify
  local tmp="$1" i
  for i in {1..${#_CCP_TOOLS}}; do
    if [[ "${_CCP_TOOLS[$i]}" == codex ]]; then
      ( _cxp_usage_one "${_CCP_DIRS[$i]}" > "$tmp/$((i-1))" ) &
      # 같은 계정 판정 근거(계정 식별자의 해시) — 렌더러가 같은 계정 줄을 합친다. 로컬 파일만 읽는다.
      ( python3 "$_CCP_HOME/ccp_codex.py" ident "${_CCP_DIRS[$i]:-$HOME/.codex}" > "$tmp/$((i-1)).id" 2>/dev/null ) &
    else
      ( _ccp_usage_one "${_CCP_DIRS[$i]}" > "$tmp/$((i-1))" ) &
      ( python3 "$_CCP_HOME/ccp_usage.py" ident "${_CCP_DIRS[$i]}" > "$tmp/$((i-1)).id" 2>/dev/null ) &
    fi
  done
  wait
}

# 지금 어느 프로필 안에 있는지 (렌더러의 [현재] 표식용)
_ccp_current() {
  if [ -n "$CODEX_HOME" ] && [ "$CODEX_HOME" != "$HOME/.codex" ]; then printf 'codex:%s\n' "${CODEX_HOME:t}"
  elif [ -n "$CLAUDE_CONFIG_DIR" ]; then printf 'claude:%s\n' "${CLAUDE_CONFIG_DIR:t}"
  else printf '\n'; fi
}

# 사용량을 받아 그린다. $1 = "num"(번호·대화형) 또는 "-"
_ccp_show() {
  local mode="$1" tmp="$2"
  [ -t 1 ] && { _ccp_t z_querying ${#_CCP_NAMES}; printf '\r'; }
  _ccp_collect "$tmp"
  [ -t 1 ] && printf '\033[2K\r'
  _ccp_render "$tmp" "$mode" "$(_ccp_current)" "${_CCP_SPECS[@]}"
}

ccp-usage() {
  _ccp_entries
  local tmp; tmp=$(mktemp -d)
  _ccp_show "-" "$tmp"
  rm -rf "$tmp"
}

ccp-ls() {
  _CCP_DEFAULT="$(_ccp_t default)"
  printf '\033[1;36mClaude\033[0m\n'
  printf '  %-14s %s\n' "$_CCP_DEFAULT" "$(_ccp_who "$HOME/.claude.json")"
  local n
  for n in $(_ccp_list); do
    printf '  %-14s %s\n' "$n" "$(_ccp_who "$CLAUDE_PROFILES/$n/.claude.json")"
  done
  _cxp_available || return 0
  printf '\033[1;36mCodex\033[0m\n'
  printf '  %-14s %s\n' "$_CCP_DEFAULT" "$(_cxp_who "$HOME/.codex")"
  for n in $(_cxp_list); do
    printf '  %-14s %s\n' "$n" "$(_cxp_who "$CODEX_PROFILES/$n")"
  done
}

# ── 프로필 생성 · profiles.tsv ──────────────────────────────────────────────
# 프로필의 진실은 디렉터리다(메뉴는 디렉터리를 나열한다). TSV 는 두 가지에만 쓴다:
#   (1) 새 머신에서 디렉터리를 만들 때(ccp-sync)  (2) 단축 별칭을 정의할 때.
# 형식: 도구<TAB>이름<TAB>별칭<TAB>설명   (도구 = claude | codex, 별칭·설명은 비워도 된다)

# 디렉터리 하나를 만든다. 인증만 분리하고 설정·스킬은 기본 홈과 공유한다.
#   claude: .claude.json 만 분리. projects(대화 기록)를 공유해야 계정을 바꿔도 --continue 로 이어진다.
#   codex : auth.json 과 세션만 분리. 같은 사람의 두 워크스페이스라 설정까지 나눌 이유가 없다.
#     ⚠ codex 가 config.toml 을 통째로 갈아끼우면 심링크가 실파일로 바뀌어 공유가 조용히 끊긴다.
#       설정이 한쪽에만 반영되면 그 링크부터 확인할 것.
# 반환: 0 만듦 · 2 이미 있음
_ccp_mkprofile() {
  local tool="$1" name="$2" d item
  local -a items
  if [[ "$tool" == codex ]]; then
    d="$CODEX_PROFILES/$name"; items=(config.toml skills plugins prompts rules AGENTS.md)
    [ -d "$d" ] && return 2
    mkdir -p "$d"
    for item in "${items[@]}"; do [ -e "$HOME/.codex/$item" ] && ln -s "$HOME/.codex/$item" "$d/$item"; done
  else
    d="$CLAUDE_PROFILES/$name"; items=(settings.json skills plugins commands projects file-history paste-cache)
    [ -d "$d" ] && return 2
    mkdir -p "$d" "$HOME/.claude/file-history" "$HOME/.claude/paste-cache"   # 공유할 곳이 아직 없으면 링크가 안 생긴다
    for item in "${items[@]}"; do [ -e "$HOME/.claude/$item" ] && ln -s "$HOME/.claude/$item" "$d/$item"; done
  fi
  return 0
}

# TSV 의 유효한 줄만 "도구<TAB>이름<TAB>별칭<TAB>설명" 으로 낸다(주석·빈 줄 제외, 도구 생략 시 claude).
# awk 로 가른다 — 셸의 `IFS=$'\t' read` 는 연속된 탭을 하나로 합쳐서 빈 별칭 칸이 사라지고 설명이 별칭 자리로 밀린다.
_ccp_tsv_rows() {
  [ -f "$CCP_PROFILES_TSV" ] || return 0
  awk -F'\t' '
    /^[[:space:]]*(#|$)/ { next }
    { t=$1; n=$2; a=$3; d=$4
      if (t != "claude" && t != "codex") { d=a; a=n; n=t; t="claude" }   # 예전 3칸 형식(이름 별칭 설명)
      if (n == "") next
      printf "%s\t%s\t%s\t%s\n", t, n, a, d }' "$CCP_PROFILES_TSV"
}
# _ccp_tsv_rows 의 한 줄을 네 변수로. 빈 칸을 지키려고 zsh 의 (ps:\t:) 분할을 쓴다.
#   사용: while IFS= read -r _row; do _ccp_row "$_row"; ... $_rt $_rn $_ra $_rd ...; done < <(_ccp_tsv_rows)
_ccp_row() { local -a f; f=("${(@ps:\t:)1}"); _rt="${f[1]:-}"; _rn="${f[2]:-}"; _ra="${f[3]:-}"; _rd="${f[4]:-}"; }

# TSV 에 줄을 덧붙인다(같은 도구·이름이 이미 있으면 그대로).
_ccp_tsv_add() {
  local tool="$1" name="$2" alias="${3:-}" desc="${4:-}"
  mkdir -p "$CCP_CONFIG_DIR"
  [ -f "$CCP_PROFILES_TSV" ] || _ccp_tl z_tsv_header > "$CCP_PROFILES_TSV"
  _ccp_tsv_rows | awk -F'\t' -v t="$tool" -v n="$name" '$1==t && $2==n{f=1} END{exit !f}' && return 0
  printf '%s\t%s\t%s\t%s\n' "$tool" "$name" "$alias" "$desc" >> "$CCP_PROFILES_TSV"
}

# TSV 에서 한 줄을 지운다(주석·다른 줄은 그대로).
_ccp_tsv_remove() {
  local tool="$1" name="$2"
  [ -f "$CCP_PROFILES_TSV" ] || return 0
  local tmpf; tmpf="$(mktemp)"
  awk -F'\t' -v t="$tool" -v n="$name" '
    /^[[:space:]]*(#|$)/ {print; next}
    { tt=$1; nn=$2; if (tt!="claude" && tt!="codex") { nn=tt; tt="claude" } }   # 예전 3칸 형식
    !(tt==t && nn==n) {print}' "$CCP_PROFILES_TSV" > "$tmpf" && mv "$tmpf" "$CCP_PROFILES_TSV"
}
# TSV 의 어떤 프로필의 별칭 칸.
_ccp_tsv_alias() { _ccp_tsv_rows | awk -F'\t' -v t="$1" -v n="$2" '$1==t && $2==n{print $3; exit}' }

# 프로필을 지운다: 디렉터리(그 계정의 로그인·MCP 등록) + TSV 줄 + 별칭. 대화 기록·설정은 공유라 그대로 남는다.
#   ccp-rm [--codex] <이름> [-f]     -f 면 묻지 않는다
ccp-rm() {
  local tool=claude force=0 a
  local -a rest
  for a in "$@"; do
    case "$a" in --codex|-x) tool=codex;; -f|--force) force=1;; *) rest+=("$a");; esac
  done
  local name="${rest[1]:-}"
  [[ -z "$name" ]] && { _ccp_tl z_rm_usage >&2; return 1; }
  [[ "$name" == default || "$name" == 기본 || "$name" == "$_CCP_DEFAULT" ]] && { _ccp_tl z_rm_default >&2; return 1; }
  local d; [[ "$tool" == codex ]] && d="$CODEX_PROFILES/$name" || d="$CLAUDE_PROFILES/$name"
  local in_tsv; in_tsv="$(_ccp_tsv_rows | awk -F'\t' -v t="$tool" -v n="$name" '$1==t && $2==n{print 1; exit}')"
  [[ ! -d "$d" && -z "$in_tsv" ]] && { _ccp_tl z_rm_missing "$tool:$name" >&2; return 1; }
  if (( ! force )); then
    local ans; _ccp_t z_rm_confirm "$tool:$name"; read -r ans
    [[ "$ans" == [yY]* ]] || { _ccp_tl z_cancel; return 1; }
  fi
  local alias_; alias_="$(_ccp_tsv_alias "$tool" "$name")"
  [ -d "$d" ] && rm -rf "$d"
  _ccp_tsv_remove "$tool" "$name"
  [[ -n "$alias_" ]] && unalias "$alias_" 2>/dev/null
  _ccp_tl z_rm_done "$tool:$name ($d)"
}

# 이름·별칭을 바꾼다. 디렉터리도 함께 옮기므로 로그인은 그대로 유지된다.
#   ccp-edit [--codex] <이름> [새이름] [새별칭|-]     인자를 빼면 물어본다. '-' 는 별칭 없음.
ccp-edit() {
  local tool=claude
  if [[ "$1" == --codex || "$1" == -x ]]; then tool=codex; shift; fi
  local name="${1:-}" newname="${2:-}" newalias="${3:-}"
  [[ -z "$name" ]] && { _ccp_tl z_edit_usage >&2; return 1; }
  [[ "$name" == default || "$name" == 기본 || "$name" == "$_CCP_DEFAULT" ]] && { _ccp_tl z_rm_default >&2; return 1; }
  local base; [[ "$tool" == codex ]] && base="$CODEX_PROFILES" || base="$CLAUDE_PROFILES"
  local in_tsv; in_tsv="$(_ccp_tsv_rows | awk -F'\t' -v t="$tool" -v n="$name" '$1==t && $2==n{print 1; exit}')"
  [[ ! -d "$base/$name" && -z "$in_tsv" ]] && { _ccp_tl z_rm_missing "$tool:$name" >&2; return 1; }
  local oldalias desc; oldalias="$(_ccp_tsv_alias "$tool" "$name")"
  desc="$(_ccp_tsv_rows | awk -F'\t' -v t="$tool" -v n="$name" '$1==t && $2==n{print $4; exit}')"
  if [[ -z "$newname" && $# -lt 2 ]]; then _ccp_t z_edit_name "$name"; read -r newname; fi
  [[ -z "$newname" ]] && newname="$name"
  if [[ -z "$newalias" && $# -lt 3 ]]; then _ccp_t z_edit_alias "$oldalias"; read -r newalias; fi
  [[ -z "$newalias" ]] && newalias="$oldalias"
  [[ "$newalias" == - ]] && newalias=""
  if [[ "$newname" != "$name" ]]; then
    [[ -e "$base/$newname" ]] && { _ccp_tl z_edit_exists "$base/$newname" >&2; return 1; }
    [ -d "$base/$name" ] && mv "$base/$name" "$base/$newname"
  fi
  _ccp_tsv_remove "$tool" "$name"
  _ccp_tsv_add "$tool" "$newname" "$newalias" "$desc"
  [[ -n "$oldalias" ]] && unalias "$oldalias" 2>/dev/null
  [[ -n "$newalias" ]] && alias "$newalias"="ccp $tool:$newname"
  _ccp_tl z_edit_done "$tool:$name" "$tool:$newname" "$newalias"
}

# 메뉴에서 a/e/d 를 눌렀을 때. 끝나면 ccp 가 메뉴를 다시 연다.
_ccp_menu_action() {
  local act="$1" tool="$2" name="$3"
  printf '\n'
  case "$act" in
    add)
      local t=claude n al de
      if _cxp_available; then _ccp_t z_add_tool; read -r t; [[ "$t" == codex ]] || t=claude; fi
      _ccp_t z_add_name; read -r n
      [[ -z "$n" ]] && { _ccp_tl z_cancel; return 0; }
      _ccp_t z_add_alias; read -r al
      _ccp_t z_add_desc; read -r de
      if [[ "$t" == codex ]]; then ccp-new --codex "$n" "$al" "$de"; else ccp-new "$n" "$al" "$de"; fi ;;
    del)  if [[ "$tool" == codex ]]; then ccp-rm --codex "$name"; else ccp-rm "$name"; fi ;;
    edit) if [[ "$tool" == codex ]]; then ccp-edit --codex "$name"; else ccp-edit "$name"; fi ;;
  esac
  printf '\n'; _ccp_t z_back; read -r
}

# TSV 에 있는데 디렉터리가 없는 프로필을 만든다. TSV 를 고친 뒤, 또 새 머신에서 부른다.
ccp-sync() {
  local _row _rt _rn _ra _rd made=0
  while IFS= read -r _row; do
    _ccp_row "$_row"
    if _ccp_mkprofile "$_rt" "$_rn"; then
      _ccp_tl z_created "$_rt" "$_rn"; made=$((made+1))
    fi
  done < <(_ccp_tsv_rows)
  if (( made )); then _ccp_tl z_sync_next
  elif [[ -z "$(_ccp_tsv_rows)" ]]; then _ccp_tl z_sync_empty "$CCP_PROFILES_TSV"
  else _ccp_tl z_sync_all "$CCP_PROFILES_TSV"; fi
}

# 기록 연동 이관 — 한 번 돌리면 된다(멱등). 무엇을 왜 옮기는지는 ccp_link.py 머리말.
ccp-migrate() { python3 "$_CCP_HOME/ccp_link.py" migrate "$@" }

# 다른 프로필이 잡고 있는 세션을 실행 전에 알린다. 반환 1 = 사용자가 열지 않기로 했다.
#   $1 = 띄우려는 프로필 디렉터리(기본 프로필이면 빈 값), 나머지 = claude 에 넘길 인자
_ccp_held_check() {
  local me="$1"; shift
  local rid="" a prev=""
  for a in "$@"; do
    case "$a" in --resume=*) rid="${a#--resume=}" ;; esac
    [[ "$prev" == (-r|--resume) && "$a" != -* ]] && rid="$a"
    prev="$a"
  done
  local -a opt; [[ -n "$rid" ]] && opt=(--resume "$rid")
  local prof kind sid name ans shown
  while IFS=$'\t' read -r prof kind sid name; do
    [[ -z "$sid" ]] && continue
    shown="$prof"; [[ "$prof" == default ]] && shown="$(_ccp_t default)"
    if [[ -n "$rid" && "$sid" == "$rid" ]]; then
      printf '\033[33m%s\033[0m' "$(_ccp_t z_held_resume "${sid[1,8]}" "$shown")" >&2
      if [ -t 0 ]; then read -r ans; [[ "$ans" == [yY]* ]] || return 1; else printf '\n' >&2; fi
    else
      printf '\033[33m%s\033[0m\n' "$(_ccp_t z_held_bg "${sid[1,8]}" "$name" "$shown" "$prof" "${sid[1,8]}")" >&2
    fi
  done < <(python3 "$_CCP_HOME/ccp_link.py" owners --me "$me" "${opt[@]}" "$PWD" 2>/dev/null)
  return 0
}

# 단축 별칭. TSV 의 별칭 칸이 비어 있지 않은 줄마다 alias <별칭>="ccp <도구>:<이름>".
# ('cp'·'cd' 같은 기본 명령 이름은 거부한다 — 덮어쓰면 셸이 망가진다.)
_ccp_define_aliases() {
  local _row _rt _rn _ra _rd kind   # local 은 루프 밖에서 — 안에서 반복 선언하면 zsh 가 값을 출력한다
  while IFS= read -r _row; do
    _ccp_row "$_row"
    [[ -z "$_ra" ]] && continue
    kind="$(whence -w -- "$_ra" 2>/dev/null)"; kind="${kind##*: }"
    case "$kind" in
      ''|none|alias) ;;   # 없거나(none) 우리가 이미 만든 별칭이면 (다시) 정의한다
      *) _ccp_tl z_alias_conflict "$_ra" "$kind" "$CCP_PROFILES_TSV" >&2; continue ;;
    esac
    alias "$_ra"="ccp $_rt:$_rn"
  done < <(_ccp_tsv_rows)
}
_ccp_define_aliases

ccp-new() {
  local tool=claude
  if [[ "$1" == --codex || "$1" == -x ]]; then tool=codex; shift; fi
  local name="${1:?$(_ccp_t z_new_usage)}"
  local alias="${2:-}" desc="${3:-}" d
  [[ "$tool" == codex ]] && d="$CODEX_PROFILES/$name" || d="$CLAUDE_PROFILES/$name"
  if ! _ccp_mkprofile "$tool" "$name"; then _ccp_tl z_exists "$d"; return 1; fi
  _ccp_tsv_add "$tool" "$name" "$alias" "$desc"
  [[ -n "$alias" ]] && alias "$alias"="ccp $tool:$name"
  _ccp_tl z_created_at "$d" "$CCP_PROFILES_TSV"
  if [[ "$tool" == codex ]]; then
    _ccp_tl z_codex_next "$d"
    _ccp_tl z_codex_ws
  else
    _ccp_tl z_claude_next "$name"
  fi
}

# 이름 → 항목 번호(0-based). 'codex:personal' 처럼 도구를 붙여 못박을 수 있다.
# 양쪽에 같은 이름이 있으면 도구를 붙이라고 알려 준다 — 조용히 하나를 고르면 엉뚱한 계정이 뜬다.
_ccp_find() {
  local want="$1" tool="" i
  if [[ "$want" == claude:* || "$want" == codex:* ]]; then tool="${want%%:*}"; want="${want#*:}"; fi
  # 기본 프로필은 표시 언어와 무관하게 'default' 또는 '기본' 으로도 부를 수 있게
  [[ "$want" == default || "$want" == 기본 ]] && want="$_CCP_DEFAULT"
  local -a hit
  for i in {1..${#_CCP_NAMES}}; do
    [[ -n "$tool" && "${_CCP_TOOLS[$i]}" != "$tool" ]] && continue
    [[ "${_CCP_NAMES[$i]}" == "$want" ]] && hit+=($((i-1)))
  done
  (( ${#hit} == 1 )) && { printf '%s\n' "${hit[1]}"; return 0; }
  (( ${#hit} > 1 )) && { _ccp_tl z_name_dup "$want" "$want" "$want" >&2; return 2; }
  return 1
}

# 세션 옵션(-c/--continue, -r/--resume)은 자동으로 붙이지 않는다 — 사용자가 직접 줄 때만 전달.
# 이전엔 대화 기록이 있으면 --continue 를 자동으로 붙였는데, 기록 존재 판정(~/.claude/projects)과
# 실제 프로필이 보는 위치가 어긋나 "No conversation found" 로 죽는 일이 반복됐다 (2026-09-05 제거).
#   이어가기: ccp 1 -c   /   특정 세션: ccp 1 -r <id>
#
# 대신 계정을 고른 뒤 이 폴더의 대화 목록을 보이고, 고른 것을 **복사본으로** 가져온다(--resume <기록 파일> --fork-session).
# -r 로 같은 세션을 그냥 열면 두 계정이 한 기록을 같이 쓰게 되고, 백그라운드로 넘어간 세션은 제목만 있는 껍데기라
# 이전 대화가 통째로 빠진 채 열린다(2026-09-21 겪음). 복사본은 원본을 건드리지 않고 마지막 압축 이후 대화를 다 싣는다.
#   CCP_PICK_SESSION: 1(기본) = 터미널이면 목록을 보인다 · 0 = 안 보인다 · always = 파이프여도 보인다(테스트용)
#   CCP_PICK_N: 목록 개수(기본 8)
# $1 = 프로필 디렉터리('' = 기본), $2 = 보이는 프로필 이름, 나머지 = claude 인자.
# 결과: _CCP_TAKE = (--resume <경로> --fork-session) 또는 빈 배열, _CCP_REST = 남은 인자.
# 반환 0 = 계속, 1 = 오류라 열지 않는다, 3 = 사용자가 취소했다(오류 아님).
_ccp_take() {
  local dir="$1" shown="$2"; shift 2
  _CCP_TAKE=(); _CCP_REST=()
  local -a args; args=("$@")
  local take=0 tid="" sess=0 a i=1 n=${#args}
  while (( i <= n )); do
    a="${args[i]}"
    if [[ "$a" == --take ]]; then
      take=1
      if (( i < n )) && [[ "${args[i+1]}" != -* ]]; then tid="${args[i+1]}"; (( i++ )); fi   # 다음 인자가 옵션이 아니면 ID
    elif [[ "$a" == --take=* ]]; then take=1; tid="${a#--take=}"
    else
      [[ "$a" == (-c|--continue|-r|--resume|--resume=*|--session-id|-p|--print) ]] && sess=1
      _CCP_REST+=("$a")
    fi
    (( i++ ))
  done
  local link="$_CCP_HOME/ccp_link.py" row rc
  if (( take )); then
    if [[ -n "$tid" ]]; then
      row="$(python3 "$link" sessions --me "$dir" --id "$tid" "$PWD" 2>&1)"; rc=$?
      case $rc in
        1) _ccp_tl z_take_none "$tid" >&2; return 1 ;;
        2) _ccp_tl z_take_ambig "$tid" "$row" >&2; return 1 ;;
        0) ;;
        *) return 1 ;;
      esac
    else
      row="$(python3 "$link" sessions --me "$dir" -n 1 "$PWD" 2>/dev/null)"
      [[ -z "$row" ]] && { _ccp_tl z_take_empty >&2; return 0; }
    fi
  elif (( ! sess )) && [[ "${CCP_PICK_SESSION:-1}" != 0 ]] && { [ -t 0 ] || [[ "${CCP_PICK_SESSION:-}" == always ]]; }; then
    # 그리기와 키 처리는 ccp_pick.py(계정 메뉴와 같은 조작, 화면을 지우고 그린다). 터미널이 아니면 번호를 한 줄 읽는다.
    local tmp; tmp=$(mktemp -d)
    python3 "$link" sessions --me "$dir" -n "${CCP_PICK_N:-8}" "$PWD" > "$tmp/rows.tsv" 2>/dev/null
    [[ -s "$tmp/rows.tsv" ]] || { rm -rf "$tmp"; return 0; }
    python3 "$_CCP_HOME/ccp_pick.py" "$tmp" "$shown"
    local sel; sel=$(awk -F'\t' '$1=="sel"{print $2}' "$tmp/_meta" 2>/dev/null)
    case "$sel" in
      0|'') rm -rf "$tmp"; return 0 ;;      # 새 대화
      -1)   rm -rf "$tmp"; return 3 ;;      # 취소
      -2)   rm -rf "$tmp"; return 1 ;;      # 잘못된 입력(안내는 ccp_pick 이 했다)
    esac
    row="$(sed -n "${sel}p" "$tmp/rows.tsv")"; rm -rf "$tmp"
  else
    return 0
  fi
  local -a f; f=("${(@ps:\t:)row}")
  local path="${f[1]}" sid="${f[2]}" title="${f[5]}" holder="${f[6]}"
  [[ -z "$path" ]] && return 0
  _ccp_tl z_take_start "${sid[1,8]}" "$title" "$shown"
  if [[ -n "$holder" ]]; then
    local hshown="$holder"; [[ "$holder" == default ]] && hshown="$(_ccp_t default)"
    printf '\033[33m%s\033[0m\n' "$(_ccp_t z_take_held "$hshown" "$holder" "${sid[1,8]}")" >&2
  fi
  _CCP_TAKE=(--resume "$path" --fork-session)
  return 0
}

ccp() {
  _ccp_entries
  # 등록된 계정이 기본만이어도 메뉴를 연다 — 거기서 a 로 추가하는 것이 첫 설정 흐름이다.
  # 터미널이 아니면(파이프) 메뉴 안 추가가 안 되므로 예전처럼 안내만 한다.
  if (( ${#_CCP_NAMES} <= 1 )) && [[ -z "${1:-}" ]] && ! [ -t 1 ]; then _ccp_tl z_no_profiles >&2; return 1; fi

  local sel="${1:-}" grp="" idx=""
  if [ -n "$sel" ]; then shift; else
    # 사용량을 병렬로 미리 받아 메뉴에 함께 보여준다 — 전환 판단의 근거이므로.
    local tmp; tmp=$(mktemp -d)
    _ccp_show num "$tmp"

    local rec; rec=$(awk -F'\t' '$1=="rec"{print $2}' "$tmp/_meta" 2>/dev/null)
    local picked; picked=$(awk -F'\t' '$1=="sel"{print $2}' "$tmp/_meta" 2>/dev/null)
    # 메뉴 안에서 a/e/d 를 눌렀으면 그 일을 하고 메뉴를 다시 연다.
    local act; act=$(awk -F'\t' '$1=="act"{print $2}' "$tmp/_meta" 2>/dev/null)
    if [[ -n "$act" ]]; then
      local atool aname
      atool=$(awk -F'\t' '$1=="act"{print $3}' "$tmp/_meta"); aname=$(awk -F'\t' '$1=="act"{print $4}' "$tmp/_meta")
      rm -rf "$tmp"
      _ccp_menu_action "$act" "$atool" "$aname"
      ccp; return
    fi
    if [[ -n "$picked" ]]; then
      # 터미널이면 렌더러가 화살표/숫자/Enter/Esc 로 직접 받아 sel 을 남긴다. -1 = 취소.
      [[ "$picked" == "-1" ]] && { rm -rf "$tmp"; return 0; }
      sel="$picked"
    else
      # 파이프 등 터미널이 아닐 때의 예전 방식.
      _ccp_tl z_quit; printf '\n'
      # 엔터 = 추천 계정 바로 실행. 한도 터졌을 때 '엔터 한 번'이 가장 흔한 동작이다.
      if [[ -n "$rec" && "$rec" != "-1" ]]; then
        _ccp_t z_select_rec $((${#_CCP_NAMES}-1)) "$rec" "${_CCP_NAMES[$((rec+1))]}"
      else
        _ccp_t z_select $((${#_CCP_NAMES}-1))
      fi
      read -r sel
      # d / t 혼자 = 자세히(한도별 막대) / 리셋 달력을 다시 그리고 또 묻는다. 'd N' 은 아래에서 삭제다(숫자가 붙어야 삭제).
      while [[ "$sel" == [dDtT] ]]; do
        CCP_RENDER_VIEW="$([[ $sel == [dD] ]] && echo detail || echo cal)" _ccp_render "$tmp" num "$(_ccp_current)" "${_CCP_SPECS[@]}"
        _ccp_tl z_quit
        if [[ -n "$rec" && "$rec" != "-1" ]]; then _ccp_t z_select_rec $((${#_CCP_NAMES}-1)) "$rec" "${_CCP_NAMES[$((rec+1))]}"
        else _ccp_t z_select $((${#_CCP_NAMES}-1)); fi
        read -r sel
      done
      # a / e N / d N (x N 도 삭제 — 터미널 메뉴의 삭제 키와 맞춤) — 터미널이 아닐 때의 관리 동작
      if [[ "$sel" == [aA] || "$sel" == [eEdDxX]\ <-> ]]; then
        local k="${sel[1]:l}" n="${sel#* }" atool aname
        if [[ "$k" == a ]]; then rm -rf "$tmp"; _ccp_menu_action add; ccp; return; fi
        (( n >= 0 && n < ${#_CCP_NAMES} )) || { rm -rf "$tmp"; _ccp_tl z_out_of_range "$n" >&2; return 1; }
        atool="${_CCP_TOOLS[$((n+1))]}"; aname="${_CCP_NAMES[$((n+1))]}"
        [[ "$aname" == "$_CCP_DEFAULT" ]] && { rm -rf "$tmp"; _ccp_tl z_rm_default >&2; return 1; }
        rm -rf "$tmp"; _ccp_menu_action "$([[ $k == e ]] && echo edit || echo del)" "$atool" "$aname"; ccp; return
      fi
      # 쓸 수 있는 계정이 하나도 없으면 엔터는 그냥 종료로 둔다 — 붙일 곳이 없다.
      [[ -z "$sel" && -n "$rec" && "$rec" != "-1" ]] && sel="$rec"
    fi
    [[ -n "$sel" && "$sel" == <-> ]] && grp=$(awk -F'\t' -v k="$sel" '$1==k{print $2}' "$tmp/_meta" 2>/dev/null)
    rm -rf "$tmp"
  fi

  # 엔터로 여기까지 왔다면 추천이 없었다는 뜻 — 그때는 종료가 맞다.
  [[ -z "$sel" || "$sel" == [qQ] ]] && return 0

  if [[ "$sel" == <-> ]]; then
    (( sel >= 0 && sel < ${#_CCP_NAMES} )) || { _ccp_tl z_out_of_range "$sel" >&2; return 1; }
    idx="$sel"
  else
    idx=$(_ccp_find "$sel") || {
      (( $? == 2 )) && return 1
      _ccp_tl z_not_found "$sel" "$sel" >&2; return 1
    }
  fi

  # 막힌 계정을 골랐으면 실행은 하되 왜 막혔는지는 알려 준다.
  case "$grp" in
    1) printf '\033[33m%s\033[0m\n' "$(_ccp_t z_warn_session)" ;;
    2) printf '\033[31m%s\033[0m\n' "$(_ccp_t z_warn_weekly)" ;;
    3) printf '\033[31m%s\033[0m\n' "$(_ccp_t z_warn_nologin)" ;;
  esac

  local tool="${_CCP_TOOLS[$((idx+1))]}" dir="${_CCP_DIRS[$((idx+1))]}" shown="${_CCP_NAMES[$((idx+1))]}"

  if [[ "$tool" == codex ]]; then
    (( ${@[(I)--take|--take=*]} )) && { _ccp_tl z_take_codex >&2; return 1; }
    # 기본 홈은 CODEX_HOME 을 지워서 연다 — 프로필 세션 안에서 기본을 골랐을 때 현재 프로필이 뜨면 안 된다.
    if [[ -z "$dir" || "$dir" == "$HOME/.codex" ]]; then ( unset CODEX_HOME; command codex "$@" )
    else CODEX_HOME="$dir" command codex "$@"; fi
    return
  fi

  # 잠긴 키체인 아래에서는 claude 를 띄우지 않는다 — 토큰이 파일로 새어 로그인이 끊긴다.
  _ccp_keychain_locked && { _ccp_tl z_keychain_locked >&2; return 1; }

  # 이 폴더의 대화를 골라 복사본으로 가져오기(또는 --take). 가져올 때는 "다른 프로필이 잡고 있다" 확인을 따로 묻지 않는다 — 복사본이라 엉키지 않는다.
  local -a _CCP_TAKE _CCP_REST
  _ccp_take "$dir" "$shown" "$@"; local trc=$?
  (( trc == 3 )) && return 0
  (( trc )) && return 1
  set -- "${_CCP_TAKE[@]}" "${_CCP_REST[@]}"
  (( ${#_CCP_TAKE} )) || { _ccp_held_check "$dir" "$@" || return 1; }

  # 같은 이유 — 프로필 세션에서 기본을 골라도 현재 프로필로 뜨면 안 된다.
  if [[ -z "$dir" ]]; then ( unset CLAUDE_CONFIG_DIR CLAUDE_CODE_PROJECT_DIR_NAME; command claude "${CCP_CLAUDE_ARGS[@]}" "$@" ); return; fi
  [ -d "$dir" ] || { _ccp_tl z_no_dir "$dir" >&2; return 1; }
  # 워크트리면 메인 체크아웃의 기록 폴더를 쓴다. 바깥에서 물려받은 값은 쓰지 않는다 — 다른 폴더의 이름일 수 있다.
  local pname=""
  [[ "${CCP_LINK_WORKTREES:-1}" != 0 ]] && pname="$(python3 "$_CCP_HOME/ccp_link.py" name "$PWD" 2>/dev/null)"
  if [[ -n "$pname" ]]; then
    CLAUDE_CONFIG_DIR="$dir" CLAUDE_CODE_PROJECT_DIR_NAME="$pname" command claude "${CCP_CLAUDE_ARGS[@]}" "$@"
  else
    ( unset CLAUDE_CODE_PROJECT_DIR_NAME; CLAUDE_CONFIG_DIR="$dir" command claude "${CCP_CLAUDE_ARGS[@]}" "$@" )
  fi
}

# 상태줄 미리보기 — 지금 계정과 예시 한도(주간 38%·세션 12%)로 statusline.conf 를 적용해 그려 본다.
# 설정을 고치면서 바로 확인하는 용도. 실제 Claude Code 안에서는 진짜 수치가 들어간다.
ccp-statusline() {
  local now; now=$(date +%s)
  printf '{"model":{"display_name":"Opus"},"workspace":{"current_dir":"%s"},"context_window":{"used_percentage":12},"rate_limits":{"seven_day":{"used_percentage":38,"resets_at":%d},"five_hour":{"used_percentage":12,"resets_at":%d}}}' \
    "$PWD" $((now+2*86400+3*3600)) $((now+100*60)) | bash "$_CCP_HOME/statusline.sh"
  printf '\n'
  [ -f "$CCP_CONFIG_DIR/statusline.conf" ] || printf '  (%s/statusline.conf 없음 — 기본값. 예시: %s/statusline.example.conf)\n' "$CCP_CONFIG_DIR" "$_CCP_HOME"
}

_ccp_names() {
  # 맨이름과 'tool:이름' 둘 다 완성한다 — 양쪽에 같은 이름이 있으면 도구를 붙여야 하므로.
  local -a cl cx
  cl=("$CLAUDE_PROFILES"/*(N/:t))
  cx=("$CODEX_PROFILES"/*(N/:t))
  compadd -- $cl $cx ${cl/#/claude:} ${cx/#/codex:} "claude:$_CCP_DEFAULT" "codex:$_CCP_DEFAULT" claude:default codex:default
}
# 비대화형 zsh(install.sh 의 zsh -c 등)에는 compdef 가 없다. 그때 실패로 끝나면 source 의 종료 코드가 0 이 아니게 된다.
(( $+functions[compdef] )) && compdef _ccp_names ccp
true
