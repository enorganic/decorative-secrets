#!/usr/bin/env bash
set -euo pipefail

if [[ -n "${DATABRICKS_RUNTIME_VERSION:-}" ]]; then
    # The official installer uses this directory on Databricks Runtime.
    export PATH="$PATH:$HOME/bin"
fi

if command -v databricks > /dev/null 2>&1; then
    echo "Databricks CLI is already installed."
    exit 0
fi

source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
release_tag="$(get_pinned_release_version databricks/cli)"
release_version="${release_tag#v}"
executable_name=databricks
installation_directory=/usr/local/bin
case "$(uname -s)" in
    Linux) operating_system=linux ;;
    Darwin) operating_system=darwin ;;
    MINGW*|MSYS*|CYGWIN*)
        operating_system=windows
        executable_name=databricks.exe
        installation_directory=/c/Windows
        ;;
    *)
        echo "Unsupported Databricks CLI platform: $(uname -s)" >&2
        exit 1
        ;;
esac
case "$(uname -m)" in
    x86_64|amd64) architecture=amd64 ;;
    arm64|aarch64) architecture=arm64 ;;
    *)
        echo "Unsupported Databricks CLI architecture: $(uname -m)" >&2
        exit 1
        ;;
esac
if [[ -n "${DATABRICKS_RUNTIME_VERSION:-}" ]]; then
    installation_directory="$HOME/bin"
fi

temporary_directory="$(mktemp -d)"
trap 'rm -rf "$temporary_directory"' EXIT
asset_name="databricks_cli_${release_version}_${operating_system}_${architecture}.zip"
download_release_asset databricks/cli "$release_tag" "$asset_name" \
    "$temporary_directory/$asset_name"
extract_release_archive "$temporary_directory/$asset_name" "$temporary_directory/extracted"

if [[ -n "${DATABRICKS_RUNTIME_VERSION:-}" ]]; then
    mkdir -p "$installation_directory"
    install -m 755 "$temporary_directory/extracted/$executable_name" \
        "$installation_directory/$executable_name"
elif [[ "$operating_system" == windows && ! -w "$installation_directory" ]]; then
    # Elevate only the copy of the verified executable.
    DATABRICKS_INSTALLATION_EXECUTABLE="$(cygpath -w "$temporary_directory/extracted/$executable_name")" \
    DATABRICKS_INSTALLATION_TARGET="$(cygpath -w "$installation_directory/$executable_name")" \
        powershell.exe -NoProfile -Command - <<'POWERSHELL'
$ErrorActionPreference = "Stop"
$source = $env:DATABRICKS_INSTALLATION_EXECUTABLE.Replace("'", "''")
$destination = $env:DATABRICKS_INSTALLATION_TARGET.Replace("'", "''")
$command = '$ErrorActionPreference = "Stop"; Copy-Item -LiteralPath ' +
    "'" + $source + "' -Destination '" + $destination + "' -Force"
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
$process = Start-Process powershell.exe -ArgumentList @("-NoProfile", "-EncodedCommand", $encoded) -Verb RunAs -Wait -PassThru
exit $process.ExitCode
POWERSHELL
else
    mkdir -p "$installation_directory" 2>/dev/null || sudo mkdir -p "$installation_directory"
    if [[ -w "$installation_directory" ]]; then
        install -m 755 "$temporary_directory/extracted/$executable_name" \
            "$installation_directory/$executable_name"
    else
        sudo install -m 755 "$temporary_directory/extracted/$executable_name" \
            "$installation_directory/$executable_name"
    fi
fi

command -v databricks > /dev/null
