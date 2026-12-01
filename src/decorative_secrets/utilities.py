import asyncio
import atexit
import contextlib
import inspect
import logging
import queue
import signal
import sys
import threading
from collections.abc import Awaitable, Callable, Iterable, Iterator
from functools import cache, partial, wraps
from logging.handlers import QueueHandler, QueueListener
from pathlib import Path
from random import uniform
from time import sleep
from traceback import format_exception
from typing import Any, Protocol, TextIO, overload
from warnings import warn


def get_logger(
    name: str | None = None,
    level: int | None = None,
    formatter: logging.Formatter | type[logging.Formatter] | str | None = None,
    stream: TextIO | Path | str | None = None,
    *,
    propagate: bool | None = None,
) -> logging.Logger:
    """
    Get a non-blocking logger.

    Parameters:
        name: Logger name, typically the `__name__` of the calling module.
        level: Optional log level to set on the logger and handlers. If not
            specified, defaults to `logging.INFO` if creating a new
            logger, otherwise uses the existing logger's level.
        formatter: Optional formatter to use for the logger. Can be an instance
            of `logging.Formatter`, a subclass of `logging.Formatter`, or a
            format string.
        propagate: Whether the logger should propagate messages to the root
            logger. If `None` (the default), propagation is left unchanged
            for an existing logger and defaults to `True` for a new one.
        stream: A file-like object or path to write the log to.

    Example:
        ```python
        import logging
        import sys
        from decorative_secrets.utilities import get_logger

        log: logging.Logger = get_logger(
            __name__,
            formatter="%(asctime)s [%(levelname)s] %(message)s",
            stream=sys.stdout,
        )
        ```
    """
    logger: logging.Logger = logging.getLogger(name)
    if logger.handlers:
        if propagate is not None:
            logger.propagate = propagate
        if level is not None:
            logger.setLevel(level)
            for handler in logger.handlers:
                handler.setLevel(level)
                # Also update the downstream handlers owned by the
                # `QueueListener`. The listener is created with
                # `respect_handler_level=True`, so a level set only on the
                # logger and its `QueueHandler` would still be enforced at
                # the original (higher) level here, dropping records the
                # logger now permits.
                listener: QueueListener | None = getattr(
                    handler, "listener", None
                )
                if listener is not None:
                    for downstream_handler in listener.handlers:
                        downstream_handler.setLevel(level)
    else:
        level = level if (level is not None) else logging.INFO
        logger.setLevel(level)
        logger.propagate = True if propagate is None else propagate
        log_queue: queue.Queue = queue.Queue(-1)
        log_queue_listener: QueueListener
        stream_handler: logging.StreamHandler
        if stream is not None:
            if isinstance(stream, str | Path):
                stream = open(stream, "w")  # noqa: SIM115
                atexit.register(stream.close)
            stream_handler = logging.StreamHandler(stream)
        else:
            stream_handler = logging.StreamHandler()
        stream_handler.setLevel(level)
        log_queue_listener = QueueListener(
            log_queue, stream_handler, respect_handler_level=True
        )
        queue_handler: QueueHandler = QueueHandler(log_queue)
        # Store the listener on the handler so a later `get_logger` call can
        # reach (and re-level) the listener's downstream handlers. The
        # stdlib `QueueHandler` has no `listener` attribute, so this is set
        # unconditionally rather than guarded behind `hasattr`.
        queue_handler.listener = log_queue_listener  # type: ignore[attr-defined]
        queue_handler.setLevel(level)
        if formatter is not None:
            stream_handler.setFormatter(
                logging.Formatter(formatter)
                if isinstance(formatter, str)
                else formatter()
                if isinstance(formatter, type)
                else formatter
            )
        logger.addHandler(queue_handler)
        log_queue_listener.start()
        atexit.register(log_queue_listener.stop)
    return logger


@cache
def _get_log() -> logging.Logger:
    return get_logger(__name__)


def iscoroutinefunction(function: Any) -> bool:
    """
    An adaptation of `asyncio.iscoroutinefunction`
    """
    if isinstance(function, partial):
        return iscoroutinefunction(function.func)
    return (
        inspect.iscoroutinefunction(function)
        or type(getattr(function, "_is_coroutine", None)) is object
    )


def as_tuple(
    function: Callable[..., Iterable[Any] | Awaitable[Iterable[Any]]],
) -> Callable[..., Any]:
    """
    This is a decorator which will return an iterable as a tuple.

    Examples:
        ```python
        from decorative_secrets.utilities import as_tuple


        @as_tuple
        def get_numbers() -> Iterable[int]:
            yield 1
            yield 2
            yield 3


        assert get_numbers() == (1, 2, 3)
        ```
    """
    if iscoroutinefunction(function):

        @wraps(function)
        async def wrapper(*args: Any, **kwargs: Any) -> tuple[Any, ...]:
            return tuple(  # --
                await function(*args, **kwargs) or ()  # type: ignore[misc]
            )

    else:

        @wraps(function)
        def wrapper(*args: Any, **kwargs: Any) -> tuple[Any, ...]:
            return tuple(
                function(*args, **kwargs) or ()  # type: ignore[arg-type]
            )

    return wrapper


@overload
def as_str(
    function: None = None,
    separator: str = "",
) -> Callable[..., Callable[..., str]]: ...


@overload
def as_str(
    function: Callable[..., Iterable[str]] = ...,
    separator: str = "",
) -> Callable[..., str]: ...


def as_str(
    function: Callable[..., Iterable[str]]
    | Awaitable[Iterable[Any]]
    | None = None,
    separator: str = "",
) -> Callable[..., Callable[..., str]] | Callable[..., str]:
    """
    This decorator causes a function yielding an iterable of strings to
    return a single string with the elements joined by the specified
    `separator`.

    Parameters:
        function: The function to decorate. If `None`, a decorating
            function is returned.
        separator: The string used to join the iterable elements.

    Returns:
        A decorator which joins the iterable elements into a single string.

    Examples:
        ```python
        from decorative_secrets.utilities import as_str


        @as_str(separator=", ")
        def get_fruits() -> Iterable[str]:
            yield "apple"
            yield "banana"
            yield "cherry"


        assert get_fruits() == "apple, banana, cherry"
        ```

        ```python
        from decorative_secrets.utilities import as_str


        @as_str
        def get_fruits() -> Iterable[str]:
            yield "apple\n"
            yield "banana\n"
            yield "cherry"


        assert get_fruits() == "apple\nbanana\ncherry"
        ```
    """

    def decorating_function(
        user_function: Callable[..., Iterable[str]],
    ) -> Callable[..., Any]:
        if iscoroutinefunction(user_function):

            @wraps(user_function)
            async def wrapper(*args: Any, **kwargs: Any) -> str:
                return separator.join(
                    await user_function(  # type: ignore[misc]
                        *args, **kwargs
                    )
                    or ()
                )

        else:

            @wraps(user_function)
            def wrapper(*args: Any, **kwargs: Any) -> str:
                return separator.join(user_function(*args, **kwargs) or ())

        return wrapper

    if function is None:
        return decorating_function
    return decorating_function(function)  # type: ignore[arg-type]


def as_dict(
    function: Callable[
        ..., Iterable[tuple[Any, Any]] | Awaitable[Iterable[tuple[Any, Any]]]
    ],
) -> Callable[..., Any]:
    """
    This is a decorator which will return an iterable of key/value pairs
    as a dictionary.

    Examples:
        ```python
        from decorative_secrets.utilities import as_dict


        @as_dict
        def get_settings() -> Iterable[tuple[str, Any]]:
            yield ("host", "localhost")
            yield ("port", 8080)
            yield ("debug", True)


        assert get_settings() == (
            {"host": "localhost", "port": 8080, "debug": True}
        )
        ```
    """

    if iscoroutinefunction(function):

        @wraps(function)
        async def wrapper(*args: Any, **kwargs: Any) -> dict[Any, Any]:
            return dict(
                await function(*args, **kwargs) or ()  # type: ignore[misc]
            )

    else:

        @wraps(function)
        def wrapper(*args: Any, **kwargs: Any) -> dict[Any, Any]:
            return dict(
                function(*args, **kwargs) or ()  # type: ignore[arg-type]
            )

    return wrapper


def as_iter(
    function: Callable[..., Iterable[Any]],
) -> Callable[..., Any]:
    """
    This is a decorator which will return an iterator for a function
    yielding an iterable.

    Examples:
        ```python
        from decorative_secrets.utilities import as_iter
        from collections.abc import Iterator


        @as_iter
        def get_settings() -> Iterable[tuple[str, Any]]:
            yield ("host", "localhost")
            yield ("port", 8080)
            yield ("debug", True)


        assert issubclass(get_settings(), Iterator)
        ```
    """

    if iscoroutinefunction(function):

        @wraps(function)
        async def wrapper(*args: Any, **kwargs: Any) -> Iterator[Any]:
            return iter(
                await function(*args, **kwargs) or ()  # type: ignore[misc]
            )

    else:

        @wraps(function)
        def wrapper(*args: Any, **kwargs: Any) -> Iterator[Any]:
            return iter(function(*args, **kwargs) or ())

    return wrapper


def _default_retry_hook(
    error: Exception,
    attempt_number: int,  # noqa: ARG001
    *args: Any,  # noqa: ARG001
    **kwargs: Any,  # noqa: ARG001
) -> bool:
    """
    This is a retry hook which simply returns `True` for any error
    instance, allowing all retries to proceed.
    """
    if not error:
        raise ValueError(error)
    return True


class RetryHook(Protocol):
    def __call__(
        self, error: Exception, *args: Any, **kwargs: Any
    ) -> bool: ...


class AsyncRetryHook(Protocol):
    async def __call__(
        self, error: Exception, *args: Any, **kwargs: Any
    ) -> bool: ...


def warn_retry_hook(
    error: Exception,
    attempt_number: int,
    *args: Any,  # noqa: ARG001
    **kwargs: Any,  # noqa: ARG001
) -> bool:
    """
    This is a retry hook which will issue a warning and retry number
    whenever an error occurs.
    """
    message: str = f"Attempt # {attempt_number} failed with error: {error}"
    warn(
        message,
        stacklevel=2,
    )
    return True


def create_log_warning_retry_hook(
    logger: logging.Logger | Callable[[], logging.Logger],
) -> RetryHook:
    """
    This factory creates a retry hook which logs warning using the provided
    logger.

    Parameters:
        logger: The logger to use for logging warnings, or a callable which
        returns a logger.
    """
    if not isinstance(logger, logging.Logger) and callable(logger):
        logger = logger()
    if not isinstance(logger, logging.Logger):
        raise TypeError(logger)

    def retry_hook(
        error: Exception,
        attempt_number: int,
        *args: Any,  # noqa: ARG001
        **kwargs: Any,  # noqa: ARG001
    ) -> bool:
        logger.warning(
            "Attempt # %d failed with error: %s",
            attempt_number,
            str(error),
            stacklevel=2,
        )
        return True

    return retry_hook


def create_async_log_warning_retry_hook(
    logger: logging.Logger,
) -> AsyncRetryHook:
    """
    This factory creates an async retry hook which logs warning using the
    provided logger.

    !!! Note
        Please make sure to use a [non-blocking logger
        ](https://docs.python.org/3/howto/logging-cookbook.html#dealing-with-handlers-that-block).

    Parameters:
        logger: The logger to use for logging warnings.
    """

    async def retry_hook(
        error: Exception,
        attempt_number: int,
        *args: Any,  # noqa: ARG001
        **kwargs: Any,  # noqa: ARG001
    ) -> bool:
        logger.warning(
            "Attempt # %d failed with error: %s",
            attempt_number,
            str(error),
            stacklevel=2,
        )
        return True

    return retry_hook


def retry(  # noqa: C901
    errors: tuple[type[Exception], ...],
    retry_hook: RetryHook | AsyncRetryHook = _default_retry_hook,
    number_of_attempts: int = 2,
    jitter: float = 0.0,
) -> Callable:
    """
    This is a decorator which will retry a function a specified
    number of times, with exponential backoff and proportional jitter, if it
    raises one of the specified error types.

    The first failed attempt has an attempt number of one.

    Parameters:
        errors: A tuple of exception types which should trigger a retry.
        retry_hook: A function which is called with the exception instance
            (optionally) and an attempt number when an error occurs. If this
            function returns `False`, the exception is re-raised and no further
            retries are attempted.
        number_of_attempts: The total number of attempts to make, including
            the initial attempt.
        jitter: The maximum fractional adjustment to each delay, between
            zero and one. Defaults to `0.0` (no jitter).
    """
    if not 0 <= jitter <= 1:
        message: str = "jitter must be between 0 and 1"
        raise ValueError(message)

    def decorating_function(function: Callable) -> Callable:
        if iscoroutinefunction(function):

            @wraps(function)
            async def wrapper(*args: Any, **kwargs: Any) -> Any:
                __attempt_number: int = kwargs.pop("__attempt_number", 1)
                if (number_of_attempts - __attempt_number) > 0:
                    # If `number_of_attempts` is greater than `attempt_number`,
                    # we have remaining attempts to try, so catch errors.
                    try:
                        return await function(*args, **kwargs)
                    except errors as error:
                        if not (
                            (
                                await retry_hook(  # type: ignore[misc]
                                    error, __attempt_number
                                )
                                if len(
                                    inspect.signature(retry_hook).parameters
                                )
                                > 1
                                else await retry_hook(  # type: ignore[misc]
                                    error
                                )
                            )
                            if iscoroutinefunction(retry_hook)
                            else (
                                retry_hook(error, __attempt_number)
                                if len(
                                    inspect.signature(retry_hook).parameters
                                )
                                > 1
                                else retry_hook(error)
                            )
                        ):
                            raise
                        await asyncio.sleep(
                            2**__attempt_number
                            * (
                                uniform(1 - jitter, 1 + jitter)  # noqa: S311
                                if jitter
                                else 1
                            )
                        )
                        __attempt_number += 1
                        return await wrapper(
                            *args, __attempt_number=__attempt_number, **kwargs
                        )
                # This is our last attempt, so just call the function.
                return await function(*args, **kwargs)

        else:

            @wraps(function)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                __attempt_number: int = kwargs.pop("__attempt_number", 1)
                if (number_of_attempts - __attempt_number) > 0:
                    try:
                        return function(*args, **kwargs)
                    except errors as error:
                        if not (
                            retry_hook(error, __attempt_number)
                            if len(inspect.signature(retry_hook).parameters)
                            > 1
                            else retry_hook(error)
                        ):
                            raise
                        sleep(
                            2**__attempt_number
                            * (
                                uniform(1 - jitter, 1 + jitter)  # noqa: S311
                                if jitter
                                else 1
                            )
                        )
                        __attempt_number += 1
                        return wrapper(
                            *args, __attempt_number=__attempt_number, **kwargs
                        )
                return function(*args, **kwargs)

        return wrapper

    return decorating_function


def _run_with_sigalrm_timeout(
    function: Callable,
    seconds: float,
    message: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> Any:
    """
    Run `function` synchronously, interrupting it with a `TimeoutError`
    via `SIGALRM` if it has not returned within `seconds`. This may only
    be used from the main thread of the main interpreter.
    """

    def handle_alarm(signal_number: int, frame: Any) -> None:  # noqa: ARG001
        raise TimeoutError(message)

    previous_handler = signal.signal(signal.SIGALRM, handle_alarm)
    # `setitimer` returns the timer it replaced. `_can_use_sigalrm` only
    # permits this strategy when no timer is already running, so this is
    # normally `(0.0, 0.0)`; capturing and restoring it anyway ensures we
    # never silently cancel a pre-existing alarm if that invariant is ever
    # bypassed (e.g. if this helper is reused directly).
    previous_delay: float
    previous_interval: float
    previous_delay, previous_interval = signal.setitimer(
        signal.ITIMER_REAL, seconds
    )
    try:
        return function(*args, **kwargs)
    finally:
        # Cancel our timer and restore the prior handler before re-arming
        # any pre-existing timer, so a late alarm can never fire into our
        # handler.
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        if previous_delay:
            signal.setitimer(
                signal.ITIMER_REAL, previous_delay, previous_interval
            )


def _can_use_sigalrm() -> bool:
    """
    Return `True` if the `SIGALRM` timeout strategy can be used safely from
    the current call site. It requires the `SIGALRM` signal, the main
    thread, and no real-time interval timer already running. A running
    timer indicates a nested `timeout`, and overwriting it would silently
    disable the outer timeout, so in that case the thread-pool fallback is
    used instead.
    """
    return (
        hasattr(signal, "SIGALRM")
        and threading.current_thread() is threading.main_thread()
        and signal.getitimer(signal.ITIMER_REAL)[0] == 0.0
    )


def _run_with_thread_timeout(  # noqa: C901
    function: Callable,
    seconds: float,
    message: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> Any:
    """
    Run `function` in a daemon thread, raising `TimeoutError` if it has not
    returned within `seconds`. A daemon thread is used so that a timed-out
    call which never returns cannot block interpreter shutdown by being
    joined at exit. The thread cannot be killed, so it continues running to
    completion after the timeout is raised; if it subsequently raises, that
    exception is logged rather than silently discarded.
    """
    result: Any = None
    error: BaseException | None = None
    completed: threading.Event = threading.Event()
    lock: threading.Lock = threading.Lock()
    # `abandoned` is set by the calling thread, under `lock`, once it has
    # given up waiting. The worker reads it under the same lock so that the
    # decision to either hand back its outcome or log it as a late failure
    # is atomic with the caller's decision to time out.
    abandoned: bool = False

    def run() -> None:
        nonlocal error, result
        try:
            value: Any = function(*args, **kwargs)
        except BaseException as raised:  # noqa: BLE001
            with lock:
                late: bool = abandoned
                if not late:
                    error = raised
                    completed.set()
            if late:
                _get_log().warning(
                    "%s, but the abandoned call subsequently raised %s: %s",
                    message,
                    type(raised).__name__,
                    raised,
                )
        else:
            with lock:
                if not abandoned:
                    result = value
                    completed.set()

    thread: threading.Thread = threading.Thread(target=run, daemon=True)
    thread.start()
    if not completed.wait(timeout=seconds):
        with lock:
            # Re-check under the lock: the worker may have committed its
            # outcome in the moment between `wait` expiring and this point.
            timed_out: bool = not completed.is_set()
            if timed_out:
                abandoned = True
        if timed_out:
            raise TimeoutError(message) from None
    if error is not None:
        raise error
    return result


def timeout(
    seconds: float,
    *,
    use_signals: bool | None = None,
) -> Callable[[Callable], Callable]:
    """
    This is a decorator which enforces a maximum execution time on the
    decorated function. If the function does not return within `seconds`,
    a `TimeoutError` is raised.

    This works for both synchronous and asynchronous functions:

    -   Asynchronous functions are bounded using `asyncio.wait`, which
        cancels the coroutine on timeout. `asyncio.wait` is used in
        preference to `asyncio.wait_for` so the timeout does not rely on
        `current_task()`, which is unavailable once a running loop has been
        patched by `nest_asyncio`.
    -   Synchronous functions are bounded using `signal.SIGALRM` when it is
        available, the call originates from the main thread, and no other
        `timeout` is already active, which interrupts the function in
        place.
    -   Otherwise (for example on Windows, when called from a non-main
        thread, or when nested inside another `timeout`), synchronous
        functions are run in a daemon thread. The daemon thread cannot be
        killed, so it continues running to completion after the
        `TimeoutError` is raised; if it subsequently raises, that exception
        is logged rather than silently discarded. A daemon thread is used
        so that such a call cannot block interpreter shutdown.

    Parameters:
        seconds: The maximum number of seconds to allow. Must be greater
            than zero.
        use_signals: If `False`, the `SIGALRM` strategy is passed over
            in favor of the daemon-thread strategy even when `SIGALRM` is
            available. If `True` or `None`, the `SIGALRM` strategy is used when
            available, and the daemon-thread strategy is used otherwise.

    Examples:
        ```python
        from time import sleep

        from decorative_secrets.utilities import timeout


        @timeout(0.1)
        def slow() -> str:
            sleep(1)
            return "done"


        try:
            slow()
        except TimeoutError:
            print("timed out")
        ```
    """
    if seconds <= 0:
        raise ValueError(seconds)

    def decorating_function(function: Callable) -> Callable:
        message: str = (
            f"{function.__qualname__} timed out after {seconds} seconds"
        )
        if iscoroutinefunction(function):

            @wraps(function)
            async def wrapper(*args: Any, **kwargs: Any) -> Any:
                # `asyncio.wait` (rather than `asyncio.wait_for`) is used so
                # the timeout does not depend on `current_task()`: on Python
                # 3.12+, `wait_for` delegates to `asyncio.timeouts.timeout`,
                # which raises `RuntimeError("Timeout should be used inside a
                # task")` when no current task is set -- as happens once
                # `nest_asyncio` has patched the running loop (see
                # `decorative_secrets._utilities.asyncio_run`).
                task: asyncio.Future = asyncio.ensure_future(
                    function(*args, **kwargs)
                )

                async def _cancel_and_drain() -> None:
                    # Cancel the inner task and await it so the cancellation
                    # propagates into the coroutine rather than leaving it
                    # running in the background (and so any exception it
                    # raises is retrieved rather than reported as "Task
                    # exception was never retrieved").
                    task.cancel()
                    with contextlib.suppress(
                        asyncio.CancelledError, Exception
                    ):
                        await task

                try:
                    await asyncio.wait({task}, timeout=seconds)
                except asyncio.CancelledError:
                    # The caller cancelled this wrapper; drain the inner
                    # task before propagating the cancellation.
                    await _cancel_and_drain()
                    raise
                if task.done():
                    # Completed within the limit: return its value, or
                    # re-raise the exception it raised.
                    return task.result()
                # The call exceeded the limit; the documented contract is
                # that a timed-out call always raises `TimeoutError`.
                await _cancel_and_drain()
                raise TimeoutError(message) from None

        else:

            @wraps(function)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                if (use_signals is not False) and _can_use_sigalrm():
                    return _run_with_sigalrm_timeout(
                        function, seconds, message, args, kwargs
                    )
                return _run_with_thread_timeout(
                    function, seconds, message, args, kwargs
                )

        return wrapper

    return decorating_function


def get_exception_text() -> str:
    """
    When called within an exception, this function returns a text
    representation of the error matching what is found in
    `traceback.print_exception`, but is returned as a string value rather than
    printing.
    """
    return "".join(format_exception(*sys.exc_info()))
