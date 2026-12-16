#!/usr/bin/env bash
set -euo pipefail

github_executable="$(command -v gh || true)"
if [[ -z "$github_executable" ]]; then
    case "$(uname -s)" in
        Linux|Darwin)
            case "$(uname -s)" in
                Linux) operating_system=linux; archive_extension=tar.gz ;;
                Darwin) operating_system=macOS; archive_extension=zip ;;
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

            temporary_directory="$(mktemp -d)"
            trap 'rm -rf "$temporary_directory"' EXIT
            release_url="$(curl -fsSL -o /dev/null -w '%{url_effective}' \
                https://github.com/cli/cli/releases/latest)"
            release_version="${release_url##*/v}"
            archive_directory="gh_${release_version}_${operating_system}_${architecture}"
            curl -fsSL \
                "https://github.com/cli/cli/releases/download/v${release_version}/${archive_directory}.${archive_extension}" \
                -o "$temporary_directory/archive.$archive_extension"
            if [[ "$archive_extension" == zip ]]; then
                unzip -q "$temporary_directory/archive.zip" \
                    -d "$temporary_directory"
            else
                tar -xzf "$temporary_directory/archive.tar.gz" \
                    -C "$temporary_directory"
            fi

            # Download as the caller; elevate only directory creation and copying.
            mkdir -p /usr/local/bin 2>/dev/null || sudo mkdir -p /usr/local/bin
            if [[ -w /usr/local/bin ]]; then
                install -m 755 "$temporary_directory/$archive_directory/bin/gh" \
                    /usr/local/bin/gh
            else
                sudo install -m 755 \
                    "$temporary_directory/$archive_directory/bin/gh" \
                    /usr/local/bin/gh
            fi
            github_executable=/usr/local/bin/gh
            ;;
        MINGW*|MSYS*|CYGWIN*)
            # Check the persisted PATH before installing: this shell may be stale.
            github_executable="$(powershell.exe -NoProfile -Command '
                $ErrorActionPreference = "Stop"
                $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") +
                    ";" + [Environment]::GetEnvironmentVariable("Path", "User")
                $githubCommand = Get-Command gh.exe -CommandType Application -ErrorAction SilentlyContinue
                if ($githubCommand) { $githubCommand.Source }
                exit 0
            ' | tr -d '\r')"
            if [[ -z "$github_executable" ]]; then
                winget install --id GitHub.cli --exact --source winget \
                    --accept-package-agreements --accept-source-agreements
                # WinGet updates the persisted PATH, not the current shell's PATH.
                github_executable="$(powershell.exe -NoProfile -Command '
                    $ErrorActionPreference = "Stop"
                    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") +
                        ";" + [Environment]::GetEnvironmentVariable("Path", "User")
                    (Get-Command gh.exe -CommandType Application -ErrorAction Stop).Source
                ' | tr -d '\r')"
            else
                echo "GitHub CLI is already installed."
            fi
            github_executable="$(cygpath -u "$github_executable")"
            ;;
        *)
            echo "Unsupported GitHub CLI platform: $(uname -s)" >&2
            exit 1
            ;;
    esac
else
    echo "GitHub CLI is already installed."
fi

# gh checks for an existing extension before downloading, without a login guard.
"$github_executable" extension install github/gh-actions-lock
