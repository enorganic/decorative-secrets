#!/usr/bin/env bash
set -euo pipefail

if command -v databricks > /dev/null 2>&1; then
    echo "Databricks CLI is already installed."
    exit 0
fi

# The official installer selects the platform and architecture, including
# Windows when run from Git Bash (or Linux when run from WSL).
installation_script="$(mktemp)"
trap 'rm -f "$installation_script"' EXIT
curl -fsSL \
    https://raw.githubusercontent.com/databricks/setup-cli/main/install.sh \
    -o "$installation_script"

case "$(uname -s)" in
    Linux|Darwin)
        if [[ -z "${DATABRICKS_RUNTIME_VERSION:-}" && ! -d /usr/local/bin ]]; then
            mkdir -p /usr/local/bin 2>/dev/null || sudo mkdir -p /usr/local/bin
        fi
        if [[ -n "${DATABRICKS_RUNTIME_VERSION:-}" || -w /usr/local/bin ]]; then
            sh "$installation_script"
        else
            # Retain curl's network settings and locally installed tools.
            sudo \
                --preserve-env=http_proxy,https_proxy,all_proxy,no_proxy \
                --preserve-env=HTTP_PROXY,HTTPS_PROXY,ALL_PROXY,NO_PROXY \
                --preserve-env=CURL_CA_BUNDLE,SSL_CERT_FILE,SSL_CERT_DIR \
                env "PATH=$PATH" sh "$installation_script"
        fi
        ;;
    MINGW64_NT-*)
        if [[ -w /c/Windows ]]; then
            sh "$installation_script"
        else
            DATABRICKS_INSTALLATION_ENVIRONMENT="$(cygpath -w /usr/bin/env.exe)" \
            DATABRICKS_INSTALLATION_SCRIPT="$(cygpath -w "$installation_script")" \
                powershell.exe -NoProfile -Command '
                    $ErrorActionPreference = "Stop"
                    $processOptions = @{
                        FilePath = $env:DATABRICKS_INSTALLATION_ENVIRONMENT
                        ArgumentList = @(
                            "MSYSTEM=MINGW64"
                            "PATH=/usr/bin:/mingw64/bin:/clangarm64/bin"
                            "/usr/bin/sh"
                            "`"$env:DATABRICKS_INSTALLATION_SCRIPT`""
                        )
                        Verb = "RunAs"
                        Wait = $true
                        PassThru = $true
                    }
                    $process = Start-Process @processOptions
                    exit $process.ExitCode
                '
        fi
        ;;
    *)
        sh "$installation_script"
        ;;
esac

command -v databricks > /dev/null
