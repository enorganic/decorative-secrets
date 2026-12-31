from __future__ import annotations

import argparse
import copyreg
import inspect
import json
import os
import sys
from contextlib import closing, suppress
from dataclasses import asdict, dataclass
from functools import cache, partial
from http import HTTPStatus
from http.client import HTTPException, HTTPSConnection
from shutil import which
from subprocess import CalledProcessError
from typing import (
    TYPE_CHECKING,
    Any,
    ParamSpec,
    Protocol,
    TypedDict,
    TypeVar,
    cast,
)
from urllib.request import urlopen

from databricks.sdk import WorkspaceClient
from databricks.sdk.config import Config
from databricks.sdk.errors import DatabricksError

from decorative_secrets._utilities import (
    get_prefixed_environ,
    which_brew,
    which_winget,
)
from decorative_secrets.callback import apply_callback_arguments
from decorative_secrets.errors import (
    DatabricksCLINotInstalledError,
    HomebrewNotInstalledError,
)
from decorative_secrets.subprocess import check_call, check_output
from decorative_secrets.utilities import retry

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from http.client import HTTPResponse

    from databricks.sdk.config import ConfigAttribute
    from databricks.sdk.credentials_provider import CredentialsStrategy
    from databricks.sdk.dbutils import RemoteDbUtils

    AuthorizationDetail = Any
    with suppress(ImportError):
        from databricks.sdk.oauth import (  # type: ignore[attr-defined,no-redef]
            AuthorizationDetail,
        )


# region Make workspace clients pickleable (in most scenarios)


def _unpickle_workspace_client(
    host: str,
    client_id: str | None,
    client_secret: str | None,
    token: str | None,
) -> WorkspaceClient:  # pragma: no cover
    if client_id and client_secret:
        return WorkspaceClient(
            host=host,
            client_id=client_id,
            client_secret=client_secret,
        )
    return WorkspaceClient(
        host=host,
        token=token,
    )


def _workspace_client_redux(
    client: WorkspaceClient,
) -> tuple[Callable[..., WorkspaceClient], tuple]:
    token: str | None = None
    with suppress(ValueError, AttributeError):
        token = client.config.oauth_token().access_token
    return (
        _unpickle_workspace_client,
        (
            client.config.host,
            client.config.client_id,
            client.config.client_secret,
            token,
        ),
    )


copyreg.pickle(
    WorkspaceClient,
    _workspace_client_redux,
)

# endregion


@dataclass
class DatabricksWorkspaceClientArguments:
    """
    An object holding arguments to pass to a Databricks workspace client
    if/when retrieving secrets remotely.
    """

    host: str | None = None
    account_id: str | None = None
    username: str | None = None
    password: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    token: str | None = None
    profile: str | None = None
    config_file: str | None = None
    azure_workspace_resource_id: str | None = None
    azure_client_secret: str | None = None
    azure_client_id: str | None = None
    azure_tenant_id: str | None = None
    azure_environment: str | None = None
    auth_type: str | None = None
    cluster_id: str | None = None
    google_credentials: str | None = None
    google_service_account: str | None = None
    debug_truncate_bytes: int | None = None
    debug_headers: bool | None = None
    product: str | None = None
    product_version: str | None = None
    credentials_strategy: CredentialsStrategy | None = None
    credentials_provider: CredentialsStrategy | None = None
    token_audience: str | None = None
    timeout: float | None = 60


def apply_databricks_secrets_arguments(
    *args: DatabricksWorkspaceClientArguments,
    **kwargs: str,
) -> Callable:
    """
    This decorator maps parameter names to Databricks secrets.
    Each key in `databricks_secret_arguments` represents the name of a
    parameter in the decorated function which accepts an explicit input, and
    the corresponding mapped value is a parameter name accepting a tuple with
    the secret scope and key with which to lookup a secret to pass to the
    mapped parameter in lieu of an explicitly provided argument.

    Parameters:
        *args: A `DatabricksWorkspaceConfigArguments` instance to configure
            a workspace client when retrieving secrets remotely
            (if more than one  is provided, only the first is used).
        **kwargs: A mapping of static parameter names to the parameter names
            of arguments accepting Databricks secret scope + key tuples
            from which to retrieve a value when the key argument is not
            explicitly provided.

    Example:
        ```python
        from functools import (
            cache,
        )
        from decorative_secrets.databricks import (
            apply_databricks_secret_arguments,
        )
        from my_client_sdk import (
            Client,
        )


        @cache
        @apply_databricks_secret_arguments(
            client_id="client_id_databricks_secret",
            client_secret="client_secret_databricks_secret",
        )
        def get_client(
            client_id: str | None = None,
            client_secret: str = None,
            client_id_databricks_secret: str | None = None,
            client_secret_databricks_secret: str | None = None,
        ) -> Client:
            return Client(
                oauth2_client_id=client_id,
                oauth2_client_secret=client_secret,
            )


        client: Client = get_client(
            client_id_databricks_secret=(
                "client",
                "client-id",
            ),
            client_secret_databricks_secret=(
                "client",
                "client-secret",
            ),
        )
        ```
    """
    databricks_workspace_client_arguments: (
        DatabricksWorkspaceClientArguments | None
    ) = _get_args_options(*args)[1]
    get_scope_key_secret: Callable[[str | tuple[str, str]], str] = (
        partial(
            _get_scope_key_secret,
            **asdict(databricks_workspace_client_arguments),
        )
        if databricks_workspace_client_arguments
        else _get_scope_key_secret
    )
    return apply_callback_arguments(
        get_scope_key_secret,
        **kwargs,
    )


def _install_sh_databricks_cli(*, timeout: float | None = None) -> None:
    """
    Install the Databricks CLI using the install script.
    """
    with urlopen(
        "https://raw.githubusercontent.com/databricks/setup-cli/"
        "main/install.sh"
    ) as install_io:
        sh: str = which("sh") or "sh"
        try:
            check_call((sh,), input=install_io.read(), timeout=timeout)
        except (CalledProcessError, FileNotFoundError) as error:
            if (
                (not isinstance(error, CalledProcessError))
                or (not error.stdout)
                or (
                    (b"already exists" not in error.stdout)
                    and (b"'sudo'" not in error.stdout)
                )
            ):  # pragma: no cover
                # This is usually because the script requires `sudo` access to
                # run
                raise DatabricksCLINotInstalledError from error


def _install_databricks_cli(*, timeout: float | None = None) -> None:
    """
    Install the Databricks CLI.
    """
    if sys.platform.startswith("win"):  # pragma: no cover
        winget: str | None = which_winget(timeout=timeout)
        if winget:
            with suppress(CalledProcessError):
                check_output(
                    (winget, "search", "DatabricksCLI"), timeout=timeout
                )
            with suppress(CalledProcessError):
                check_output(
                    (winget, "install", "Databricks.DatabricksCLI"),
                    timeout=timeout,
                )
                return
    elif sys.platform == "darwin":  # pragma: no cover
        brew: str
        # Here we suppress the HomebrewNotInstalledError because we
        # can still attempt to install the Databricks CLI using
        # the install script
        with suppress(HomebrewNotInstalledError):
            brew = which_brew(timeout=timeout)
            if brew:
                with suppress(CalledProcessError):  # pragma: no cover
                    check_output(
                        (brew, "tap", "databricks/tap"), timeout=timeout
                    )
                with suppress(CalledProcessError):  # pragma: no cover
                    check_output(
                        (brew, "install", "databricks"), timeout=timeout
                    )
                    return
    _install_sh_databricks_cli(timeout=timeout)


def which_databricks(*, timeout: float | None = 60) -> str:
    """
    Find the `databricks` executable, or install the Databricks CLI if not
    found.
    """
    databricks: str = which("databricks") or "databricks"
    try:
        check_output((databricks, "--version"), timeout=timeout)
    except (CalledProcessError, FileNotFoundError):  # pragma: no cover
        _install_databricks_cli(timeout=timeout)
        databricks = which("databricks") or "databricks"
    return databricks


class _DatabricksAuthProfile(TypedDict, total=False):
    name: str
    host: str
    cloud: str
    auth_type: str
    valid: bool


class _DatabricksAuthProfiles(TypedDict, total=True):
    profiles: list[_DatabricksAuthProfile]


class _DatabricksAuthDescription(TypedDict, total=False):
    status: str
    username: str
    details: dict[str, Any]
    error: dict[str, Any]


@cache
def _get_host_profile(
    host: str,
    *,
    timeout: float | None = None,
) -> str | None:
    host = host.lower()
    auth_profile: _DatabricksAuthProfile
    for auth_profile in _databricks_auth_profiles(timeout=timeout)["profiles"]:
        if auth_profile.get("host", "").lower() == host:  # pragma: no cover
            return auth_profile.get("name")
    return None


@cache
def _databricks_auth_profiles(
    *,
    timeout: float | None = None,
) -> _DatabricksAuthProfiles:
    databricks: str = which_databricks(timeout=timeout)
    return json.loads(
        check_output(
            (databricks, "auth", "profiles", "-o", "json"),
            input=b"\n\n",
            timeout=timeout,
        )
    )


def _databricks_auth_describe(
    host: str | None = None,
    profile: str | None = None,
    target: str | None = None,
    *,
    timeout: float | None = None,
) -> _DatabricksAuthDescription:
    if (
        (host is None) and (profile is None) and (target is None)
    ):  # pragma: no cover
        host = os.getenv("DATABRICKS_HOST")
        profile = os.getenv("DATABRICKS_CONFIG_PROFILE")
    if host and not profile:  # pragma: no cover
        profile = _get_host_profile(host, timeout=timeout)
    databricks: str = which_databricks(timeout=timeout)
    output: str
    if host or profile or target:  # pragma: no cover
        output = check_output(
            (
                databricks,
                "auth",
                "describe",
                "-o",
                "json",
                *(("--host", host) if host else ()),
                *(("--profile", profile) if profile else ()),
                *(("--target", target) if target else ()),
            ),
            input=b"\n\n",
            timeout=timeout,
        )
    else:  # pragma: no cover
        # Automatically select the default/first profile if no host,
        # profile, or target is specified
        output = check_output(
            (databricks, "auth", "describe", "-o", "json"),
            input=b"\n\n",
            timeout=timeout,
        )
    return json.loads(output)


def _databricks_bundle_summary(
    target: str,
    profile: str | None = None,
    *,
    timeout: float | None = None,
) -> dict[str, Any]:  # pragma: no cover
    databricks: str = which_databricks(timeout=timeout)
    output: str = check_output(
        (
            databricks,
            "bundle",
            "summary",
            "-t",
            target,
            "-o",
            "json",
            *(("-p", profile) if profile else ()),
        ),
        input=b"\n\n",
        timeout=timeout,
    )
    return json.loads(output)


def _databricks_auth_login_target(
    target: str, *, timeout: float | None = None, **env: Any
) -> None:  # pragma: no cover
    lowercase_target: str | None = target.lower() if target else None
    profile: _DatabricksAuthProfile
    for profile in sorted(
        _databricks_auth_profiles(timeout=timeout)["profiles"],
        key=lambda profile: (
            0 if profile.get("name", "").lower() == lowercase_target else 1
        ),
    ):
        host: str | None = profile.get("host")
        name: str | None = profile.get("name")
        if not host:
            continue
        with suppress(CalledProcessError):
            _databricks_auth_login(
                host=host, profile=name, timeout=timeout, **env
            )
            _databricks_bundle_summary(
                target=target, profile=name, timeout=timeout
            )
            return


@cache
@retry(
    (CalledProcessError,),
    number_of_attempts=3,
)
def _databricks_auth_login(
    host: str | None = None,
    profile: str | None = None,
    target: str | None = None,
    *,
    timeout: float | None = None,
    **env: Any,
) -> None:  # pragma: no cover
    if (host is None) and (profile is None) and (target is None):
        host = os.getenv("DATABRICKS_HOST")
        profile = os.getenv("DATABRICKS_CONFIG_PROFILE")
    if host and not profile:
        profile = _get_host_profile(host, timeout=timeout)
    databricks: str = which_databricks(timeout=timeout)
    if host or profile or target:
        try:
            check_call(
                (
                    databricks,
                    "auth",
                    "login",
                    *(("--host", host) if host else ()),
                    *(("--profile", profile) if profile else ()),
                    *(("--target", target) if target else ()),
                ),
                input=b"\n\n",
                timeout=timeout,
            )
        except CalledProcessError as error:
            if target:
                error_message: str = error.stderr.decode(
                    "utf-8", errors="backslashreplace"
                )
                if "https://" not in error_message:
                    _databricks_auth_login_target(
                        target=target, timeout=timeout
                    )
                    return
                # If any of the profile hosts are mentioned in the
                # error message, attempts to authenticate using that
                # profile
                profile_: _DatabricksAuthProfile
                for profile_ in _databricks_auth_profiles(timeout=timeout)[
                    "profiles"
                ]:
                    host_: str | None = profile_.get("host")
                    if host_ and (host_ in error_message):
                        name: str | None = profile_.get("name")
                        _databricks_auth_login(
                            profile=name,
                            host=host_,
                            timeout=timeout,
                            **env,
                        )
                        return
            raise
    else:
        # Automatically select the default/first profile if no host,
        # profile, or target is specified
        check_call(
            (databricks, "auth", "login"), input=b"\n\n", timeout=timeout
        )


def databricks_auth_login(
    host: str | None = None,
    profile: str | None = None,
    target: str | None = None,
    *,
    force: bool = False,
    timeout: float | None = 60,
) -> None:  # pragma: no cover
    """
    Log in to Databricks using the CLI if not already logged in.

    Parameters:
        host: A Databricks workspace host URL.
        profile: A Databricks Configuration Profile.
        target: A Databricks CLI target.
        force: Whether to force login even if already authenticated.
        timeout: A timeout in seconds for the login operation.

    Raises:
        CalledProcessError: If the Databricks CLI command returns a non-zero
            exit code
        FileNotFoundError: If the Databricks CLI is not found.
        DatabricksCLINotInstalledError: If the Databricks CLI cannot be
            installed.
        TimeoutExpired: If the command takes longer than `timeout` seconds to
            complete
    """
    if (host is None) and (profile is None) and (target is None):
        host = os.getenv("DATABRICKS_HOST")
        profile = os.getenv("DATABRICKS_CONFIG_PROFILE")
    # If we are already authenticated and not forcing login, don't attempt to
    # log in again
    if not force and (
        _databricks_auth_describe(
            host=host,
            profile=profile,
            target=target,
            timeout=timeout,
        ).get("status")
        == "success"
    ):
        return
    if force:
        _databricks_auth_login.cache_clear()
    return _databricks_auth_login(
        host=host,
        profile=profile,
        target=target,
        timeout=timeout,
        **get_prefixed_environ("DATABRICKS_"),
    )


def _is_databricks_runtime() -> bool:
    """
    Return `True` if we are running within a Databricks Runtime, otherwise
    return `False`.
    """
    return (
        any(
            map(
                os.environ.get,
                (
                    # Serverless and Classic Compute Drivers
                    "DATABRICKS_RUNTIME_VERSION",
                    # Classic Compute Executors
                    "DBR_VERSION",
                ),
            )
        )
        # Serverless Compute Workers/Executors
        or os.environ.get("DB_HOME") == "/databricks"
        # DBR 19 Standard Compute Workers/Executors
        or sys.prefix.startswith("/databricks/")
    )


def _normalize_host(host: str) -> str:
    """
    Reduce a workspace host to a comparable form (no scheme, no trailing
    slash, lower case).
    """
    return (
        host.strip()
        .lower()
        .removeprefix("https://")
        .removeprefix("http://")
        .rstrip("/")
    )


def _iter_authentication_environment_variables() -> Iterable[str]:
    """
    Yield the names of the environment variables which select a Databricks
    authentication method, or provide its credentials.
    """
    attribute: ConfigAttribute
    for attribute in Config.attributes():
        if attribute.auth and attribute.env:
            yield attribute.env
    # These select an authentication method without belonging to one
    yield "DATABRICKS_AUTH_TYPE"
    yield "DATABRICKS_CONFIG_PROFILE"


_HOST_METADATA_TIMEOUT_SECONDS: float = 10


def _get_host_workspace_id(host: str) -> str | None:
    """
    Return the ID of the workspace served at `host`, as advertised by its
    (unauthenticated) `/.well-known/databricks-config` endpoint, or `None` if
    it cannot be determined.

    Two hosts which are written differently (for example a workspace's
    `dbc-*` URL and a regional URL) can serve the same workspace, which only
    its ID can tell us.
    """
    try:
        with closing(
            HTTPSConnection(
                _normalize_host(host).partition("/")[0],
                timeout=_HOST_METADATA_TIMEOUT_SECONDS,
            )
        ) as connection:
            connection.request("GET", "/.well-known/databricks-config")
            response: HTTPResponse = connection.getresponse()
            if response.status != HTTPStatus.OK:
                return None
            workspace_id: Any = json.loads(response.read()).get("workspace_id")
    except (OSError, HTTPException, ValueError, AttributeError):
        return None
    return str(workspace_id) if workspace_id else None


def _get_config_workspace_id(config: Config) -> str | None:
    """
    Return the ID of the workspace which the runtime belongs to, or `None` if
    it cannot be determined.

    `Config.workspace_id` is not available in every SDK version, nor set by
    every runtime authentication provider, so the ID is asked of the
    workspace itself, authenticated as the runtime.
    """
    try:
        return str(WorkspaceClient(config=config).get_workspace_id())
    except (DatabricksError, ValueError, OSError):
        return None


def _is_databricks_runtime_workspace_host(host: str | None) -> bool:
    """
    Return `True` if we are running within a Databricks Runtime, and `host`
    is the workspace which that runtime belongs to. If `host` is `None`, no
    workspace was specified, which means the workspace of the runtime.

    The SDK's runtime authentication always targets the workspace of the
    runtime, replacing any other host, so it must only be selected for that
    workspace.

    The runtime may report its host differently from how a workspace is
    usually addressed, so when the hosts differ as written, the workspaces
    are compared by ID. Any failure to determine either ID means the host is
    not treated as the runtime's workspace.
    """
    if not _is_databricks_runtime():
        return False
    try:
        runtime_config: Config = Config(auth_type="runtime")
    except ValueError:
        return False
    runtime_host: str | None = runtime_config.host
    if not runtime_host:
        return False
    if not host:
        return True
    if _normalize_host(runtime_host) == _normalize_host(host):
        return True
    runtime_workspace_id: str | None = _get_config_workspace_id(runtime_config)
    return bool(runtime_workspace_id) and (
        runtime_workspace_id == _get_host_workspace_id(host)
    )


@cache
def _get_env_databricks_workspace_client(
    host: str | None = None,
    account_id: str | None = None,
    username: str | None = None,
    password: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
    token: str | None = None,
    profile: str | None = None,
    config_file: str | None = None,
    azure_workspace_resource_id: str | None = None,
    azure_client_secret: str | None = None,
    azure_client_id: str | None = None,
    azure_tenant_id: str | None = None,
    azure_environment: str | None = None,
    auth_type: str | None = None,
    cluster_id: str | None = None,
    google_credentials: str | None = None,
    google_service_account: str | None = None,
    debug_truncate_bytes: int | None = None,
    *,
    debug_headers: bool | None = None,
    product: str | None = None,
    product_version: str | None = None,
    credentials_strategy: CredentialsStrategy | None = None,
    credentials_provider: CredentialsStrategy | None = None,
    token_audience: str | None = None,
    config: Config | None = None,
    scopes: list[str] | None = None,
    authorization_details: list[AuthorizationDetail] | None = None,
    timeout: float | None = None,
    **env: str,  # noqa: ARG001
) -> WorkspaceClient:
    """
    Get a Databricks WorkspaceClient. This function is cached based on
    environment variables, to ensure changes to the environment are reflected.
    """
    if (
        (not auth_type)
        # Only default to runtime authentication when no other
        # authentication method has been selected, by argument or by
        # environment variable
        and (
            not any(
                (
                    token,
                    username,
                    password,
                    client_id,
                    client_secret,
                    profile,
                    azure_workspace_resource_id,
                    azure_client_id,
                    azure_client_secret,
                    azure_tenant_id,
                    google_credentials,
                    google_service_account,
                    credentials_strategy,
                    credentials_provider,
                    config,
                )
            )
        )
        and (
            not any(
                map(
                    os.environ.get,
                    _iter_authentication_environment_variables(),
                )
            )
        )
        # Runtime authentication always targets the runtime's own
        # workspace, so a different host retains normal authentication.
        # When no host is given, the workspace is the runtime's own.
        and _is_databricks_runtime_workspace_host(
            host or os.environ.get("DATABRICKS_HOST")
        )
    ):
        auth_type = "runtime"
    if config:  # pragma: no cover
        host = host or config.host
        profile = profile or config.profile
    if (auth_type != "runtime") and not (
        token
        or (
            (
                client_id
                or os.getenv("DATABRICKS_CLIENT_ID")
                or (config and config.client_id)
            )
            and (
                client_secret
                or os.getenv("DATABRICKS_CLIENT_SECRET")
                or (config and config.client_secret)
            )
        )
    ):
        with suppress(
            CalledProcessError,
            FileNotFoundError,
            DatabricksCLINotInstalledError,
        ):
            databricks_auth_login(host=host, profile=profile, timeout=timeout)
    environ: Mapping[str, str] = os.environ.copy() if profile else os.environ
    try:
        if profile:  # pragma: no cover
            # If a profile was explicitly provided, ensure it is used,
            # and environment variables are ignored
            key: str
            for key in os.environ:
                if key.startswith("DATABRICKS_"):
                    os.environ.pop(key, None)
        parameter_name: str
        argument: Any
        client: WorkspaceClient = WorkspaceClient(
            **{  # type: ignore[arg-type]
                parameter_name: argument
                for parameter_name, argument in (
                    ("host", host),
                    ("account_id", account_id),
                    ("username", username),
                    ("password", password),
                    ("client_id", client_id),
                    ("client_secret", client_secret),
                    ("token", token),
                    ("profile", profile),
                    ("config_file", config_file),
                    (
                        "azure_workspace_resource_id",
                        azure_workspace_resource_id,
                    ),
                    ("azure_client_secret", azure_client_secret),
                    ("azure_client_id", azure_client_id),
                    ("azure_tenant_id", azure_tenant_id),
                    ("azure_environment", azure_environment),
                    ("auth_type", auth_type),
                    ("cluster_id", cluster_id),
                    ("google_credentials", google_credentials),
                    ("google_service_account", google_service_account),
                    ("debug_truncate_bytes", debug_truncate_bytes),
                    ("debug_headers", debug_headers),
                    ("product", product),
                    ("product_version", product_version),
                    ("credentials_strategy", credentials_strategy),
                    ("credentials_provider", credentials_provider),
                    ("token_audience", token_audience),
                    ("config", config),
                    ("scopes", scopes),
                    ("authorization_details", authorization_details),
                )
                if parameter_name
                in inspect.signature(WorkspaceClient.__init__).parameters
                and (argument is not None)
            }
        )
    finally:
        if profile:  # pragma: no cover
            # Restore the original environment if a profile was used
            os.environ.update(environ)
    return client


_FunctionParameters = ParamSpec("_FunctionParameters")
_FunctionReturn_co = TypeVar("_FunctionReturn_co", covariant=True)


class _FunctionWithCacheClear(
    Protocol[_FunctionParameters, _FunctionReturn_co]
):
    def __call__(
        self,
        *args: _FunctionParameters.args,
        **kwargs: _FunctionParameters.kwargs,
    ) -> _FunctionReturn_co: ...

    cache_clear: Callable[[], None]


class _ExposeCacheClear:
    def __init__(self, cache_clear: Callable[[], None]) -> None:
        self._cache_clear: Callable[[], None] = cache_clear

    def __call__(
        self,
        function: Callable[_FunctionParameters, _FunctionReturn_co],
    ) -> _FunctionWithCacheClear[_FunctionParameters, _FunctionReturn_co]:
        function_with_cache_clear: _FunctionWithCacheClear[
            _FunctionParameters, _FunctionReturn_co
        ] = cast(
            "_FunctionWithCacheClear[_FunctionParameters, _FunctionReturn_co]",
            function,
        )
        function_with_cache_clear.cache_clear = self._cache_clear
        return function_with_cache_clear


@_ExposeCacheClear(_get_env_databricks_workspace_client.cache_clear)
def get_databricks_workspace_client(
    host: str | None = None,
    account_id: str | None = None,
    username: str | None = None,
    password: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
    token: str | None = None,
    profile: str | None = None,
    config_file: str | None = None,
    azure_workspace_resource_id: str | None = None,
    azure_client_secret: str | None = None,
    azure_client_id: str | None = None,
    azure_tenant_id: str | None = None,
    azure_environment: str | None = None,
    auth_type: str | None = None,
    cluster_id: str | None = None,
    google_credentials: str | None = None,
    google_service_account: str | None = None,
    debug_truncate_bytes: int | None = None,
    *,
    debug_headers: bool | None = None,
    product: str | None = None,
    product_version: str | None = None,
    credentials_strategy: CredentialsStrategy | None = None,
    credentials_provider: CredentialsStrategy | None = None,
    token_audience: str | None = None,
    config: Config | None = None,
    timeout: float | None = 60,
) -> WorkspaceClient:
    """
    Get a Databricks WorkspaceClient configured from environment variables.
    """
    return _get_env_databricks_workspace_client(
        host=host,
        account_id=account_id,
        username=username,
        password=password,
        client_id=client_id,
        client_secret=client_secret,
        token=token,
        profile=profile,
        config_file=config_file,
        azure_workspace_resource_id=azure_workspace_resource_id,
        azure_client_secret=azure_client_secret,
        azure_client_id=azure_client_id,
        azure_tenant_id=azure_tenant_id,
        azure_environment=azure_environment,
        auth_type=auth_type,
        cluster_id=cluster_id,
        google_credentials=google_credentials,
        google_service_account=google_service_account,
        debug_truncate_bytes=debug_truncate_bytes,
        debug_headers=debug_headers,
        product=product,
        product_version=product_version,
        credentials_strategy=credentials_strategy,
        credentials_provider=credentials_provider,
        token_audience=token_audience,
        config=config,
        timeout=timeout,
        **get_prefixed_environ("DATABRICKS_", "ARM_", "GOOGLE_"),
    )


def get_dbutils(
    host: str | None = None,
    account_id: str | None = None,
    username: str | None = None,
    password: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
    token: str | None = None,
    profile: str | None = None,
    config_file: str | None = None,
    azure_workspace_resource_id: str | None = None,
    azure_client_secret: str | None = None,
    azure_client_id: str | None = None,
    azure_tenant_id: str | None = None,
    azure_environment: str | None = None,
    auth_type: str | None = None,
    cluster_id: str | None = None,
    google_credentials: str | None = None,
    google_service_account: str | None = None,
    debug_truncate_bytes: int | None = None,
    *,
    debug_headers: bool | None = None,
    product: str = "unknown",
    product_version: str = "0.0.0",
    credentials_strategy: CredentialsStrategy | None = None,
    credentials_provider: CredentialsStrategy | None = None,
    token_audience: str | None = None,
    config: Config | None = None,
    timeout: float | None = 60,
) -> RemoteDbUtils:
    """
    Get [dbutils](https://docs.databricks.com/dev-tools/databricks-utils.html)
    using an existing instance from the runtime if found, otherwise,
    creating one using a workspace client (this requires either having
    [these environment variables set
    ](https://docs.databricks.com/aws/en/dev-tools/auth#environment-variables),
    or providing the equivalent optional arguments.
    """
    dbutils: RemoteDbUtils | None = None
    with suppress(ImportError):
        from IPython.core.getipython import (  # type: ignore[import-not-found]  # noqa: PLC0415
            get_ipython,
        )

        if TYPE_CHECKING:
            from IPython.core.interactiveshell import (  # type: ignore[import-not-found]  # noqa: PLC0415
                InteractiveShell,
            )

        ipython: InteractiveShell = get_ipython()
        if ipython is not None:
            user_namespace_attribute: str
            user_namespace: dict
            for user_namespace_attribute in "user_ns", "user_global_ns":
                dbutils = getattr(ipython, user_namespace_attribute, {}).get(
                    "dbutils", None
                )
                if dbutils is not None:
                    return dbutils
    dbutils = globals().get("dbutils")
    if dbutils is not None:
        return dbutils
    databricks_workspace_client: WorkspaceClient = (
        get_databricks_workspace_client(
            host=host,
            account_id=account_id,
            username=username,
            password=password,
            client_id=client_id,
            client_secret=client_secret,
            token=token,
            profile=profile,
            config_file=config_file,
            azure_workspace_resource_id=azure_workspace_resource_id,
            azure_client_secret=azure_client_secret,
            azure_client_id=azure_client_id,
            azure_tenant_id=azure_tenant_id,
            azure_environment=azure_environment,
            auth_type=auth_type,
            cluster_id=cluster_id,
            google_credentials=google_credentials,
            google_service_account=google_service_account,
            debug_truncate_bytes=debug_truncate_bytes,
            debug_headers=debug_headers,
            product=product,
            product_version=product_version,
            credentials_strategy=credentials_strategy,
            credentials_provider=credentials_provider,
            token_audience=token_audience,
            config=config,
            timeout=timeout,
        )
    )
    return databricks_workspace_client.dbutils


@cache
def _get_secret(
    scope: str,
    key: str,
    host: str | None = None,
    account_id: str | None = None,
    username: str | None = None,
    password: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
    token: str | None = None,
    profile: str | None = None,
    config_file: str | None = None,
    azure_workspace_resource_id: str | None = None,
    azure_client_secret: str | None = None,
    azure_client_id: str | None = None,
    azure_tenant_id: str | None = None,
    azure_environment: str | None = None,
    auth_type: str | None = None,
    cluster_id: str | None = None,
    google_credentials: str | None = None,
    google_service_account: str | None = None,
    debug_truncate_bytes: int | None = None,
    *,
    debug_headers: bool | None = None,
    product: str = "unknown",
    product_version: str = "0.0.0",
    credentials_strategy: CredentialsStrategy | None = None,
    credentials_provider: CredentialsStrategy | None = None,
    token_audience: str | None = None,
    config: Config | None = None,
    timeout: float | None = None,
    **env: str,  # noqa: ARG001
) -> str:
    """
    Get a secret from Databricks, and cache it based on parameters and
    environment variables (since these can change the host and authentication).
    """
    return get_dbutils(
        host=host,
        account_id=account_id,
        username=username,
        password=password,
        client_id=client_id,
        client_secret=client_secret,
        token=token,
        profile=profile,
        config_file=config_file,
        azure_workspace_resource_id=azure_workspace_resource_id,
        azure_client_secret=azure_client_secret,
        azure_client_id=azure_client_id,
        azure_tenant_id=azure_tenant_id,
        azure_environment=azure_environment,
        auth_type=auth_type,
        cluster_id=cluster_id,
        google_credentials=google_credentials,
        google_service_account=google_service_account,
        debug_truncate_bytes=debug_truncate_bytes,
        debug_headers=debug_headers,
        product=product,
        product_version=product_version,
        credentials_strategy=credentials_strategy,
        credentials_provider=credentials_provider,
        token_audience=token_audience,
        config=config,
        timeout=timeout,
    ).secrets.get(scope, key)


@_ExposeCacheClear(_get_secret.cache_clear)
def get_databricks_secret(
    scope: str,
    key: str,
    host: str | None = None,
    account_id: str | None = None,
    username: str | None = None,
    password: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
    token: str | None = None,
    profile: str | None = None,
    config_file: str | None = None,
    azure_workspace_resource_id: str | None = None,
    azure_client_secret: str | None = None,
    azure_client_id: str | None = None,
    azure_tenant_id: str | None = None,
    azure_environment: str | None = None,
    auth_type: str | None = None,
    cluster_id: str | None = None,
    google_credentials: str | None = None,
    google_service_account: str | None = None,
    debug_truncate_bytes: int | None = None,
    *,
    debug_headers: bool | None = None,
    product: str = "unknown",
    product_version: str = "0.0.0",
    credentials_strategy: CredentialsStrategy | None = None,
    credentials_provider: CredentialsStrategy | None = None,
    token_audience: str | None = None,
    config: Config | None = None,
    timeout: float | None = 60,
) -> str:
    """
    Get a secret from Databricks.

    Parameters:
        scope: The Databricks secret scope.
        key: The Databricks secret key.
        host: A Databricks workspace host URL.
        account_id: A Databricks account ID.
        username: A Databricks username.
        password: A Databricks password.
        client_id: A Databricks OAuth2 Client ID.
        client_secret: A Databricks OAuth2 Client Secret.
        token: A Databricks Personal Access Token.
        profile: A Databricks Configuration Profile.
        config_file: A Databricks Configuration File path.
        azure_workspace_resource_id: An Azure Databricks Workspace Resource ID.
        azure_client_secret: An Azure Client Secret for Azure Databricks auth.
        azure_client_id: An Azure Client ID for Azure Databricks auth.
        azure_tenant_id: An Azure Tenant ID for Azure Databricks auth.
        azure_environment: An Azure Environment for Azure Databricks auth.
        auth_type: A Databricks authentication type.
        cluster_id: A Databricks cluster ID.
        google_credentials: Google Cloud credentials for GCP Databricks auth.
        google_service_account: A Google Service Account for GCP Databricks
            auth.
        debug_truncate_bytes: Number of bytes to truncate in debug logs.
        debug_headers: Whether to enable debug logging of HTTP headers.
        product: The product name using the SDK.
        product_version: The product version using the SDK.
        credentials_strategy: A credentials strategy for the SDK.
        credentials_provider: A credentials provider for the SDK.
        token_audience: A token audience for the SDK.
        config: A Databricks SDK Config instance.
        timeout: A timeout in seconds for any underlying Databricks CLI
            invocation (e.g. an implicit `databricks auth login`).
    """
    return _get_secret(
        scope,
        key,
        host=host,
        account_id=account_id,
        username=username,
        password=password,
        client_id=client_id,
        client_secret=client_secret,
        token=token,
        profile=profile,
        config_file=config_file,
        azure_workspace_resource_id=azure_workspace_resource_id,
        azure_client_secret=azure_client_secret,
        azure_client_id=azure_client_id,
        azure_tenant_id=azure_tenant_id,
        azure_environment=azure_environment,
        auth_type=auth_type,
        cluster_id=cluster_id,
        google_credentials=google_credentials,
        google_service_account=google_service_account,
        debug_truncate_bytes=debug_truncate_bytes,
        debug_headers=debug_headers,
        product=product,
        product_version=product_version,
        credentials_strategy=credentials_strategy,
        credentials_provider=credentials_provider,
        token_audience=token_audience,
        config=config,
        timeout=timeout,
        **get_prefixed_environ("DATABRICKS_", "ARM_", "GOOGLE_"),
    )


def _get_scope_key_secret(
    scope_key: tuple[str, str] | str,
    host: str | None = None,
    account_id: str | None = None,
    username: str | None = None,
    password: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
    token: str | None = None,
    profile: str | None = None,
    config_file: str | None = None,
    azure_workspace_resource_id: str | None = None,
    azure_client_secret: str | None = None,
    azure_client_id: str | None = None,
    azure_tenant_id: str | None = None,
    azure_environment: str | None = None,
    auth_type: str | None = None,
    cluster_id: str | None = None,
    google_credentials: str | None = None,
    google_service_account: str | None = None,
    debug_truncate_bytes: int | None = None,
    *,
    debug_headers: bool | None = None,
    product: str = "unknown",
    product_version: str = "0.0.0",
    credentials_strategy: CredentialsStrategy | None = None,
    credentials_provider: CredentialsStrategy | None = None,
    token_audience: str | None = None,
    config: Config | None = None,
    timeout: float | None = None,
) -> str:
    if isinstance(scope_key, str):  # pragma: no cover
        scope_key = scope_key.partition("/")[::2]
    return get_databricks_secret(
        *scope_key,
        host=host,
        account_id=account_id,
        username=username,
        password=password,
        client_id=client_id,
        client_secret=client_secret,
        token=token,
        profile=profile,
        config_file=config_file,
        azure_workspace_resource_id=azure_workspace_resource_id,
        azure_client_secret=azure_client_secret,
        azure_client_id=azure_client_id,
        azure_tenant_id=azure_tenant_id,
        azure_environment=azure_environment,
        auth_type=auth_type,
        cluster_id=cluster_id,
        google_credentials=google_credentials,
        google_service_account=google_service_account,
        debug_truncate_bytes=debug_truncate_bytes,
        debug_headers=debug_headers,
        product=product,
        product_version=product_version,
        credentials_strategy=credentials_strategy,
        credentials_provider=credentials_provider,
        token_audience=token_audience,
        config=config,
        timeout=timeout,
    )


def _get_args_options(
    *args: Any,
) -> tuple[tuple[Any, ...], DatabricksWorkspaceClientArguments | None]:
    """
    This function extracts an instance of `DatabricksWorkspaceConfigArguments`
    from the provided arguments, if one is present.
    """
    index: int
    value: Any
    for index, value in enumerate(args):
        if isinstance(
            value, DatabricksWorkspaceClientArguments
        ):  # pragma: no cover
            return (*args[:index], *args[index + 1 :]), value
    return args, None


def _print_help() -> None:  # pragma: no cover
    print(  # noqa: T201
        "Usage:\n"
        "  decorative-secrets databricks <command> [options]\n\n"
        "Commands:\n"
        "  install\n"
        "  get"
    )


def _get_command() -> str:
    command: str = ""
    if len(sys.argv) > 1:
        command = sys.argv.pop(1).lower().replace("_", "-")
    return command


def main() -> None:
    """
    Run a command:
    -   install: Install the Databricks CLI if not already installed
    -   get: Get a secret from Databricks and print it to stdout
    """
    command = _get_command()
    if command in ("--help", "-h"):
        _print_help()
        return
    parser: argparse.ArgumentParser
    if command == "install":
        parser = argparse.ArgumentParser(
            prog="decorative-secrets databricks install",
            description="Install the Databricks CLI",
        )
        parser.add_argument(
            "--timeout",
            default=None,
            type=float,
            help="A timeout, in seconds, for the install command",
        )
        namespace: argparse.Namespace = parser.parse_args()
        _install_databricks_cli(timeout=namespace.timeout)
    elif command == "get":
        parser = argparse.ArgumentParser(
            prog="decorative-secrets databricks get",
            description="Get a secret from Databricks",
        )
        parser.add_argument(
            "scope",
            type=str,
        )
        parser.add_argument(
            "key",
            type=str,
        )
        parser.add_argument(
            "--host",
            default=None,
            type=str,
            help="A Databricks workspace host URL",
        )
        parser.add_argument(
            "-cid",
            "--client-id",
            default=None,
            type=str,
            help="A Databricks OAuth2 Client ID",
        )
        parser.add_argument(
            "-cs",
            "--client-secret",
            default=None,
            type=str,
            help="A Databricks OAuth2 Client Secret",
        )
        parser.add_argument(
            "-t",
            "--token",
            default=None,
            type=str,
            help="A Databricks Personal Access Token",
        )
        parser.add_argument(
            "-p",
            "--profile",
            default=None,
            type=str,
            help="A Databricks Configuration Profile",
        )
        parser.add_argument(
            "--timeout",
            default=60,
            type=float,
            help="A timeout, in seconds, for any underlying Databricks CLI "
            "invocation",
        )
        namespace = parser.parse_args()
        print(  # noqa: T201
            get_databricks_secret(
                namespace.scope,
                namespace.key,
                host=namespace.host,
                client_id=namespace.client_id,
                client_secret=namespace.client_secret,
                token=namespace.token,
                profile=namespace.profile,
                timeout=namespace.timeout,
            )
        )


if __name__ == "__main__":  # pragma: no cover
    main()
