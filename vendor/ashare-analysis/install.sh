#!/usr/bin/env bash
# Multi-harness installer + self-check for ashare-analysis.
# One SKILL.md standard — works in Claude Code, Codex CLI, OpenClaw, Hermes.
#
# Usage:
#   bash install.sh                 # auto: install into every harness detected
#   bash install.sh all             # install into all four skill dirs
#   bash install.sh codex           # a specific harness: claude|codex|openclaw|hermes
#   SKILLS_DIR=/custom/skills bash install.sh
set -euo pipefail
REPO="https://github.com/kim1232aa/ashare-analysis.git"
NAME="ashare-analysis"

claude_dir="$HOME/.claude/skills";     claude_home="$HOME/.claude"
codex_dir="$HOME/.codex/skills";       codex_home="$HOME/.codex"
openclaw_dir="$HOME/.openclaw/skills"; openclaw_home="$HOME/.openclaw"
hermes_dir="$HOME/.hermes/skills";     hermes_home="$HOME/.hermes"

install_into() {  # $1 = skills root; prints dest on stdout, progress on stderr
  local dest="$1/$NAME"
  mkdir -p "$1"
  if [ -d "$dest/.git" ]; then
    echo "  ↻ update $dest" >&2
    if ! git -C "$dest" pull --ff-only -q; then
      echo "✗ update failed for $dest; refusing to test a stale checkout" >&2
      return 1
    fi
  else
    echo "  ↓ clone  $dest" >&2; git clone --depth 1 -q "$REPO" "$dest"
  fi
  echo "$dest"
}

targets=()
case "${1:-auto}" in
  -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  claude)   targets=("$claude_dir") ;;
  codex)    targets=("$codex_dir") ;;
  openclaw) targets=("$openclaw_dir") ;;
  hermes)   targets=("$hermes_dir") ;;
  all)      targets=("$claude_dir" "$codex_dir" "$openclaw_dir" "$hermes_dir") ;;
  auto)
    [ -d "$claude_home" ]   && targets+=("$claude_dir")
    [ -d "$codex_home" ]    && targets+=("$codex_dir")
    [ -d "$openclaw_home" ] && targets+=("$openclaw_dir")
    [ -d "$hermes_home" ]   && targets+=("$hermes_dir")
    if [ "${#targets[@]}" -eq 0 ]; then
      echo "No harness home detected. Pick one: bash install.sh <claude|codex|openclaw|hermes|all>"; exit 1
    fi ;;
  *) echo "unknown target '$1' (claude|codex|openclaw|hermes|all|auto)"; exit 1 ;;
esac
[ -n "${SKILLS_DIR:-}" ] && targets=("$SKILLS_DIR")

command -v git     >/dev/null || { echo "✗ git not found"; exit 1; }
command -v python3 >/dev/null || { echo "✗ python3 not found"; exit 1; }

echo "→ installing $NAME into ${#targets[@]} location(s):"
first=""
for d in "${targets[@]}"; do
  path="$(install_into "$d")"; [ -z "$first" ] && first="$path"
done

echo "→ offline self-check: data-quality/profile semantics + backtest replay"
if python3 -B -m unittest discover -s "$first/tests" -q && \
   python3 -B "$first/scripts/backtest.py" --self-test >/dev/null; then
  echo "✅ offline checks passed."
else
  echo "✗ installed, but offline checks failed; refusing to report a usable installation."
  exit 1
fi

echo "→ live connectivity check: analyze.py 600519"
live_output="$(python3 "$first/scripts/analyze.py" 600519 2>/dev/null || true)"
if printf '%s\n' "$live_output" | grep -Eq '"status":"(READY|CAUTION)"'; then
  echo "✅ works — core live data reachable (check READY/CAUTION details in a normal run)."
else
  echo "⚠️ installed, but live check is NO_TRADE or unavailable (可能网络/风控限流)。"
  echo "   retry: HTTPS_PROXY=http://<proxy>:<port> python3 $first/scripts/analyze.py 600519"
fi
echo "→ restart your agent (Claude Code / Codex / OpenClaw / Hermes) to auto-discover the skill."
