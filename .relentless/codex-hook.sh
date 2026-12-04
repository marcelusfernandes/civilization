#!/usr/bin/env bash
# relentless:owned
# Codex project-hook shim, called from .codex/hooks.json.
# codex-cli 0.165 does not run plugin-bundled hooks, so this repo registers the
# Relentless guards itself and this shim runs the installed plugin's copy.
# Usage: codex-hook.sh <hook-name>   (stdin is the PreToolUse payload)
# Plugin root, first match: $RELENTLESS_ROOT, then the newest Codex cache,
# then the newest Claude cache. If no plugin is found the hook warns and
# allows: without the plugin there is no Relentless workflow to guard.
set -uo pipefail
name="${1:-}"
case "$name" in
  pretool-gh-workflow|pretool-reviewer-isolation) ;;
  *) cat >/dev/null 2>&1 || true; echo "[relentless] codex-hook: unknown hook '${name}'" >&2; exit 0 ;;
esac
root=""
if [[ -n "${RELENTLESS_ROOT:-}" && -f "${RELENTLESS_ROOT}/hooks/scripts/${name}.sh" ]]; then
  root="$RELENTLESS_ROOT"
else
  for base in "$HOME/.codex/plugins/cache/relentless/relentless" "$HOME/.claude/plugins/cache/relentless/relentless"; do
    [[ -d "$base" ]] || continue
    # Newest version directory first. ls -t is portable to bash 3.2 / BSD.
    while IFS= read -r d; do
      d="${d%/}"
      if [[ -f "${d}/hooks/scripts/${name}.sh" ]]; then
        root="$d"
        break
      fi
    done < <(ls -1dt "$base"/*/ 2>/dev/null)  # intentional: empty cache is handled below
    [[ -n "$root" ]] && break
  done
fi
if [[ -z "$root" ]]; then
  cat >/dev/null 2>&1 || true  # intentional: drain the payload before allowing
  echo "[relentless] codex-hook: plugin not found (set RELENTLESS_ROOT); ${name} did not run" >&2
  exit 0
fi
exec bash "${root}/hooks/scripts/${name}.sh"
