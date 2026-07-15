#!/usr/bin/env bash
# Narrow, versioned filesystem migrations used by upgrade.sh.

cleanup_legacy_paths() {
    local repo legacy_path unexpected
    repo=$(cd "${1:?repo path required}" && pwd -P)
    [[ -n "$repo" && "$repo" != "/" ]] || {
        printf '[FAIL] refusing legacy cleanup for unsafe repo path: %s\n' "$repo" >&2
        return 1
    }

    # backend/api was removed when routes were consolidated into backend/app.py.
    # Keep this as an exact whitelist entry; never delete excluded paths wholesale.
    legacy_path="$repo/backend/api"
    if [[ -e "$legacy_path" || -L "$legacy_path" ]]; then
        if [[ ! -L "$legacy_path" ]]; then
            unexpected=$(find "$legacy_path" -mindepth 1 \
                ! -type d ! \( -type f -name '*.pyc' \) -print -quit)
            if [[ -n "$unexpected" ]]; then
                printf '[FAIL] refusing legacy cleanup; unexpected file: %s\n' "$unexpected" >&2
                return 1
            fi
        fi
        printf '[migration] removing legacy path: backend/api\n'
        rm -rf -- "$legacy_path"
    fi
}
