#!/usr/bin/env bash
# Shared by the installers; pins are reviewed alongside their callers.
installation_script_directory="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

get_pinned_release_version() {
    local repository="$1"
    local release_version

    release_version="$(awk -v repository="$repository" \
        '$1 == repository { print $2 }' \
        "$installation_script_directory/installer-artifacts.sha256" | sort -u)"
    if [[ -z "$release_version" || "$release_version" == *$'\n'* ]]; then
        echo "Exactly one pinned release is required for $repository." >&2
        return 1
    fi
    printf '%s\n' "$release_version"
}

download_release_asset() {
    local repository="$1"
    local release_version="$2"
    local asset_name="$3"
    local destination="$4"
    local expected_sha256
    local actual_sha256

    expected_sha256="$(awk \
        -v repository="$repository" -v version="$release_version" -v asset="$asset_name" \
        '$1 == repository && $2 == version && $3 == asset { print $4 }' \
        "$installation_script_directory/installer-artifacts.sha256")"
    if [[ ! "$expected_sha256" =~ ^[0-9a-f]{64}$ ]]; then
        echo "No pinned SHA-256 digest for $repository $release_version $asset_name." >&2
        return 1
    fi

    curl -fsSL --proto '=https' --proto-redir '=https' \
        "https://github.com/$repository/releases/download/$release_version/$asset_name" \
        -o "$destination" || return 1
    if command -v sha256sum > /dev/null 2>&1; then
        actual_sha256="$(sha256sum "$destination")"
    elif command -v shasum > /dev/null 2>&1; then
        actual_sha256="$(shasum -a 256 "$destination")"
    elif command -v powershell.exe > /dev/null 2>&1; then
        actual_sha256="$(INSTALLATION_DOWNLOAD="$(cygpath -w "$destination")" \
            powershell.exe -NoProfile -Command '
                $ErrorActionPreference = "Stop"
                (Get-FileHash -LiteralPath $env:INSTALLATION_DOWNLOAD -Algorithm SHA256).Hash.ToLowerInvariant()
            ' | tr -d '\r')"
    else
        echo "A SHA-256 utility is required to verify installation downloads." >&2
        return 1
    fi
    actual_sha256="${actual_sha256%%[[:space:]]*}"
    if [[ "$actual_sha256" != "$expected_sha256" ]]; then
        rm -f "$destination"
        echo "SHA-256 verification failed for $asset_name." >&2
        return 1
    fi
}

extract_release_archive() {
    local archive="$1"
    local destination="$2"

    mkdir -p "$destination"
    case "$archive" in
        *.zip)
            case "$(uname -s)" in
                MINGW*|MSYS*|CYGWIN*)
                    INSTALLATION_ARCHIVE="$(cygpath -w "$archive")" \
                    INSTALLATION_DIRECTORY="$(cygpath -w "$destination")" \
                        powershell.exe -NoProfile -Command '
                            $ErrorActionPreference = "Stop"
                            Expand-Archive -LiteralPath $env:INSTALLATION_ARCHIVE -DestinationPath $env:INSTALLATION_DIRECTORY
                        '
                    ;;
                *) unzip -q "$archive" -d "$destination" ;;
            esac
            ;;
        *.tar.gz) tar -xzf "$archive" -C "$destination" ;;
        *)
            echo "Unsupported installation archive: $archive" >&2
            return 1
            ;;
    esac
}
