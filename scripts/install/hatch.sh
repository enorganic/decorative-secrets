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

source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
release_version="$(get_pinned_release_version pypa/hatch)"
temporary_directory="$(mktemp -d)"
trap 'rm -rf "$temporary_directory"' EXIT
archive_extension=tar.gz
executable_name=hatch
if [[ "$(uname -s)" == Linux && "$(ldd --version 2>&1 || true)" == *musl* ]]; then
    case "$(uname -m)" in
        x86_64|amd64) installation_target=x86_64-unknown-linux-musl ;;
        aarch64|arm64) installation_target=aarch64-unknown-linux-musl ;;
        *)
            echo "Unsupported Hatch musl architecture: $(uname -m)" >&2
            exit 1
            ;;
    esac
    if ! command -v python3 > /dev/null 2>&1 ||
        ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
        echo "Python 3.11 or later is required on musl Linux." >&2
        exit 1
    fi
    asset_name="uv-$installation_target.tar.gz"
    download_release_asset astral-sh/uv "$(get_pinned_release_version astral-sh/uv)" "$asset_name" \
        "$temporary_directory/$asset_name"
    extract_release_archive "$temporary_directory/$asset_name" \
        "$temporary_directory/uv"
    uv_executable="$temporary_directory/uv/uv-$installation_target/uv"
    environment_directory="${XDG_DATA_HOME:-$HOME/.local/share}/hatch/bootstrap/${release_version#hatch-v}"
    "$uv_executable" --no-config venv --allow-existing \
        --python python3 --no-python-downloads "$environment_directory"
    UV_NO_VERIFY_HASHES=false "$uv_executable" --no-config pip install \
        --python "$environment_directory/bin/python" \
        --no-deps --require-hashes --only-binary :all: \
        --requirements "$installation_script_directory/hatch-requirements.txt"
    mkdir -p "$installation_directory"
    ln -sf "$environment_directory/bin/hatch" "$installation_directory/hatch"
    hatch --version
    echo "Hatch is installed in $installation_directory."
    echo 'Add Hatch to your PATH: export PATH="$HOME/.local/bin:$PATH"'
    exit 0
fi

case "$(uname -s):$(uname -m)" in
    Linux:x86_64|Linux:amd64)
        installation_target=x86_64-unknown-linux-gnu
        ;;
    Linux:aarch64|Linux:arm64)
        installation_target=aarch64-unknown-linux-gnu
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

asset_name="hatch-$installation_target.$archive_extension"
download_release_asset pypa/hatch "$release_version" "$asset_name" \
    "$temporary_directory/$asset_name"
extract_release_archive "$temporary_directory/$asset_name" "$temporary_directory/extracted"

mkdir -p "$installation_directory"
install -m 755 "$temporary_directory/extracted/$executable_name" \
    "$installation_directory/$executable_name"
hatch --version
echo "Hatch is installed in $installation_directory."
echo 'Add Hatch to your PATH: export PATH="$HOME/.local/bin:$PATH"'
