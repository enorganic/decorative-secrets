#!/usr/bin/env bash
set -euo pipefail

if command -v hatch > /dev/null 2>&1; then
    echo "Hatch is already installed."
    exit 0
fi

installation_directory="$HOME/.local/bin"
export PATH="$installation_directory:$PATH"
if command -v hatch > /dev/null 2>&1; then
    echo "Hatch is already installed in $installation_directory."
    exit 0
fi

archive_extension=tar.gz
executable_name=hatch
case "$(uname -s):$(uname -m)" in
    Linux:x86_64|Linux:amd64)
        case "$(ldd --version 2>&1 || true)" in
            *musl*) installation_target=x86_64-unknown-linux-musl ;;
            *) installation_target=x86_64-unknown-linux-gnu ;;
        esac
        ;;
    Linux:aarch64|Linux:arm64)
        case "$(ldd --version 2>&1 || true)" in
            *musl*)
                if ! command -v python3 > /dev/null 2>&1 ||
                    ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
                    echo "Python 3.10 or later is required on ARM64 musl Linux." >&2
                    exit 1
                fi
                temporary_directory="$(mktemp -d)"
                trap 'rm -rf "$temporary_directory"' EXIT
                uv_executable="$(command -v uv || true)"
                if [[ -z "$uv_executable" ]]; then
                    curl -fsSL https://astral.sh/uv/install.sh \
                        -o "$temporary_directory/install-uv.sh"
                    UV_UNMANAGED_INSTALL="$temporary_directory" \
                        sh "$temporary_directory/install-uv.sh"
                    uv_executable="$temporary_directory/uv"
                fi
                UV_TOOL_BIN_DIR="$installation_directory" \
                    "$uv_executable" tool install --python python3 hatch
                hatch --version
                echo "Hatch is installed in $installation_directory."
                echo 'Add Hatch to your PATH: export PATH="$HOME/.local/bin:$PATH"'
                exit 0
                ;;
            *) installation_target=aarch64-unknown-linux-gnu ;;
        esac
        ;;
    Linux:ppc64le|Linux:powerpc64le)
        installation_target=powerpc64le-unknown-linux-gnu
        ;;
    Darwin:x86_64|Darwin:amd64)
        installation_target=x86_64-apple-darwin
        ;;
    Darwin:arm64|Darwin:aarch64)
        installation_target=aarch64-apple-darwin
        ;;
    MINGW*:i386|MINGW*:i686|MSYS*:i386|MSYS*:i686|CYGWIN*:i386|CYGWIN*:i686)
        installation_target=i686-pc-windows-msvc
        archive_extension=zip
        executable_name=hatch.exe
        ;;
    MINGW*:*|MSYS*:*|CYGWIN*:*)
        installation_target=x86_64-pc-windows-msvc
        archive_extension=zip
        executable_name=hatch.exe
        ;;
    *)
        echo "Unsupported Hatch platform: $(uname -s) $(uname -m)" >&2
        exit 1
        ;;
esac

temporary_directory="$(mktemp -d)"
trap 'rm -rf "$temporary_directory"' EXIT
curl -fsSL \
    "https://github.com/pypa/hatch/releases/latest/download/hatch-${installation_target}.${archive_extension}" \
    -o "$temporary_directory/archive.$archive_extension"
if [[ "$archive_extension" == zip ]]; then
    HATCH_INSTALLATION_ARCHIVE="$(cygpath -w "$temporary_directory/archive.zip")" \
    HATCH_INSTALLATION_DIRECTORY="$(cygpath -w "$temporary_directory")" \
        powershell.exe -NoProfile -Command '
            $ErrorActionPreference = "Stop"
            Expand-Archive -LiteralPath $env:HATCH_INSTALLATION_ARCHIVE -DestinationPath $env:HATCH_INSTALLATION_DIRECTORY
        '
else
    tar -xzf "$temporary_directory/archive.tar.gz" -C "$temporary_directory"
fi

mkdir -p "$installation_directory"
install -m 755 "$temporary_directory/$executable_name" \
    "$installation_directory/$executable_name"
hatch --version
echo "Hatch is installed in $installation_directory."
echo 'Add Hatch to your PATH: export PATH="$HOME/.local/bin:$PATH"'
