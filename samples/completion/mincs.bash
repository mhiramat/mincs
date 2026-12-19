# -*- shell-script -*-
# shellcheck shell=bash
# Loader script for MINCS bash-completion when running directly from a checkout.
# Usage: source /path/to/mincs/samples/completion/mincs.bash

_mincs_comp_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../completions" && pwd)"
for _mincs_comp_cmd in minc marten polecat ermine-breeder; do
  if [[ -r "${_mincs_comp_dir}/${_mincs_comp_cmd}" ]]; then
    # shellcheck source=/dev/null
    source "${_mincs_comp_dir}/${_mincs_comp_cmd}"
  fi
done
unset _mincs_comp_dir _mincs_comp_cmd
