#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
export PATH="$PATH:$HOME/.local/bin"
github_executable="$(command -v gh || true)"
case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*)
        if [[ -z "$github_executable" ]]; then
            # A previous installation may have updated only the persisted PATH.
            github_executable="$(powershell.exe -NoProfile -Command '
                $ErrorActionPreference = "Stop"
                $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") +
                    ";" + [Environment]::GetEnvironmentVariable("Path", "User")
                $githubCommand = Get-Command gh.exe -CommandType Application -ErrorAction SilentlyContinue
                if ($githubCommand) { $githubCommand.Source }
                exit 0
            ' | tr -d '\r')"
            if [[ -n "$github_executable" ]]; then
                github_executable="$(cygpath -u "$github_executable")"
            fi
        fi
        ;;
esac

temporary_directory="$(mktemp -d)"
trap 'rm -rf "$temporary_directory"' EXIT
if [[ -z "$github_executable" ]]; then
    release_tag="$(get_pinned_release_version cli/cli)"
    release_version="${release_tag#v}"
    executable_name=gh
    installation_directory=/usr/local/bin
    case "$(uname -s)" in
        Linux) operating_system=linux; archive_extension=tar.gz ;;
        Darwin) operating_system=macOS; archive_extension=zip ;;
        MINGW*|MSYS*|CYGWIN*)
            operating_system=windows
            archive_extension=zip
            executable_name=gh.exe
            installation_directory="$HOME/.local/bin"
            ;;
        *)
            echo "Unsupported GitHub CLI platform: $(uname -s)" >&2
            exit 1
            ;;
    esac
    case "$(uname -m)" in
        x86_64|amd64) architecture=amd64 ;;
        arm64|aarch64) architecture=arm64 ;;
        armv6l|armv7l) architecture=armv6 ;;
        i386|i686) architecture=386 ;;
        *)
            echo "Unsupported GitHub CLI architecture: $(uname -m)" >&2
            exit 1
            ;;
    esac
    archive_directory="gh_${release_version}_${operating_system}_${architecture}"
    asset_name="$archive_directory.$archive_extension"
    download_release_asset cli/cli "$release_tag" "$asset_name" \
        "$temporary_directory/$asset_name"
    extract_release_archive "$temporary_directory/$asset_name" "$temporary_directory/extracted"
    if [[ "$operating_system" == windows ]]; then
        executable_source="$temporary_directory/extracted/bin/$executable_name"
    else
        executable_source="$temporary_directory/extracted/$archive_directory/bin/$executable_name"
    fi

    mkdir -p "$installation_directory" 2>/dev/null || sudo mkdir -p "$installation_directory"
    if [[ -w "$installation_directory" ]]; then
        install -m 755 "$executable_source" "$installation_directory/$executable_name"
    else
        sudo install -m 755 "$executable_source" "$installation_directory/$executable_name"
    fi
    github_executable="$installation_directory/$executable_name"
    echo "GitHub CLI is installed in $installation_directory."
    if [[ "$operating_system" == windows ]]; then
        echo 'Add GitHub CLI to your PATH: export PATH="$PATH:$HOME/.local/bin"'
    fi
else
    echo "GitHub CLI is already installed."
fi

# The root help lists installed extensions without requiring GitHub authentication.
if NO_COLOR=1 "$github_executable" --help | awk '
    /^EXTENSION COMMANDS$/ { extensions = 1; next }
    extensions && /^[^ ]/ { extensions = 0 }
    extensions && $1 == "actions-lock:" { found = 1 }
    END { exit !found }
'; then
    echo "The actions-lock extension is already installed."
    exit 0
fi

case "$(uname -s)" in
    Linux) extension_platform=linux; extension_suffix= ;;
    Darwin) extension_platform=darwin; extension_suffix= ;;
    FreeBSD) extension_platform=freebsd; extension_suffix= ;;
    MINGW*|MSYS*|CYGWIN*) extension_platform=windows; extension_suffix=.exe ;;
    *)
        echo "Unsupported actions-lock platform: $(uname -s)" >&2
        exit 1
        ;;
esac
case "$(uname -m)" in
    x86_64|amd64) extension_architecture=amd64 ;;
    arm64|aarch64) extension_architecture=arm64 ;;
    armv6l|armv7l) extension_architecture=arm ;;
    i386|i686) extension_architecture=386 ;;
    *)
        echo "Unsupported actions-lock architecture: $(uname -m)" >&2
        exit 1
        ;;
esac
extension_version="$(get_pinned_release_version github/gh-actions-lock)"
asset_name="$extension_platform-$extension_architecture$extension_suffix"
download_release_asset github/gh-actions-lock "$extension_version" "$asset_name" \
    "$temporary_directory/gh-actions-lock"

# Keep the verified binary at a permanent path for gh's supported local install.
extension_directory="${XDG_DATA_HOME:-$HOME/.local/share}/gh-actions-lock/$extension_version/gh-actions-lock"
mkdir -p "$extension_directory"
install -m 755 "$temporary_directory/gh-actions-lock" "$extension_directory/gh-actions-lock"
if [[ "$extension_platform" == darwin && "$extension_architecture" == arm64 ]]; then
    codesign --force --sign - "$extension_directory/gh-actions-lock"
elif [[ "$extension_platform" == windows ]]; then
    install -m 755 "$temporary_directory/gh-actions-lock" "$extension_directory/gh-actions-lock.exe"
fi
case "$github_executable" in
    /*) ;;
    */*) github_executable="$PWD/$github_executable" ;;
esac
(
    cd "$extension_directory"
    "$github_executable" extension install .
)
