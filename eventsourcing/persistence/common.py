from __future__ import annotations

import queue
import sys
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from threading import Condition, Event, Lock, Semaphore, Timer
from time import monotonic, sleep, time
from types import GenericAlias, ModuleType
from typing import (
    Any,
    Self,
    override,
)

from eventsourcing.common import ClosingContextManager, Environment, WorksWithDecisions
from eventsourcing.errors import (
    CancelledByUserError,
    ConnectionNotFromPoolError,
    ConnectionPoolClosedError,
    ConnectionUnavailableError,
    InfrastructureFactoryError,
    ProgrammingError,
    TopicError,
)
from eventsourcing.types import EnvelopeProtocol
from eventsourcing.utils import (
    resolve_topic,
)

# Backport Queue shutdown feature - remove when dropping support for Python 3.12.
if sys.version_info[0:2] < (3, 13):  # pragma: no cover

    class ShutDown(Exception):  # noqa: N818  # pyright: ignore[reportRedeclaration]
        """Raised when put/get with shut-down queue."""

    class Queue[T](queue.Queue[T]):  # pyright: ignore[reportRedeclaration]
        def __init__(self, maxsize: int = 0):
            super().__init__(maxsize)
            # Queue shutdown state
            self.is_shutdown = False

        @override
        def put(
            self,
            item: T,
            block: bool = True,
            timeout: float | None = None,
        ) -> None:
            """Put an item into the queue.

            If optional args 'block' is true and 'timeout' is None (the default),
            block if necessary until a free slot is available. If 'timeout' is
            a non-negative number, it blocks at most 'timeout' seconds and raises
            the Full exception if no free slot was available within that time.
            Otherwise ('block' is false), put an item on the queue if a free slot
            is immediately available, else raise the Full exception ('timeout'
            is ignored in that case).

            Raises ShutDown if the queue has been shut down.
            """
            with self.not_full:
                if self.is_shutdown:
                    raise ShutDown
                if self.maxsize > 0:
                    if not block:
                        if self._qsize() >= self.maxsize:
                            raise queue.Full
                    elif timeout is None:
                        while self._qsize() >= self.maxsize:
                            self.not_full.wait()
                            if self.is_shutdown:
                                raise ShutDown
                    elif timeout < 0:
                        msg = "'timeout' must be a non-negative number"
                        raise ValueError(msg)
                    else:
                        endtime = time() + timeout
                        while self._qsize() >= self.maxsize:
                            remaining = endtime - time()
                            if remaining <= 0.0:
                                raise queue.Full
                            self.not_full.wait(remaining)
                            if self.is_shutdown:
                                raise ShutDown
                self._put(item)
                self.unfinished_tasks += 1
                self.not_empty.notify()

        @override
        def get(
            self,
            block: bool = True,
            timeout: float | None = None,
        ) -> T:
            """Remove and return an item from the queue.

            If optional args 'block' is true and 'timeout' is None (the default),
            block if necessary until an item is available. If 'timeout' is
            a non-negative number, it blocks at most 'timeout' seconds and raises
            the Empty exception if no item was available within that time.
            Otherwise ('block' is false), return an item if one is immediately
            available, else raise the Empty exception ('timeout' is ignored
            in that case).

            Raises ShutDown if the queue has been shut down and is empty,
            or if the queue has been shut down immediately.
            """
            with self.not_empty:
                if self.is_shutdown and not self._qsize():
                    raise ShutDown
                if not block:
                    if not self._qsize():
                        raise queue.Empty
                elif timeout is None:
                    while not self._qsize():
                        self.not_empty.wait()
                        if self.is_shutdown and not self._qsize():
                            raise ShutDown
                elif timeout < 0:
                    msg = "'timeout' must be a non-negative number"
                    raise ValueError(msg)
                else:
                    endtime = time() + timeout
                    while not self._qsize():
                        remaining = endtime - time()
                        if remaining <= 0.0:
                            raise queue.Empty
                        self.not_empty.wait(remaining)
                        if self.is_shutdown and not self._qsize():
                            raise ShutDown
                item = self._get()
                self.not_full.notify()
                return item

        def shutdown(
            self,
            immediate: bool = False,  # noqa: FBT001,FBT002
        ) -> None:
            """Shut-down the queue, making queue gets and puts raise ShutDown.

            By default, gets will only raise once the queue is empty. Set
            'immediate' to True to make gets raise immediately instead.

            All blocked callers of put() and get() will be unblocked. If
            'immediate', a task is marked as done for each item remaining in
            the queue, which may unblock callers of join().
            """
            with self.mutex:
                self.is_shutdown = True
                if immediate:
                    while self._qsize():
                        self._get()
                        if self.unfinished_tasks > 0:
                            self.unfinished_tasks -= 1
                    # release all blocked threads in `join()`
                    self.all_tasks_done.notify_all()
                # All getters need to re-check queue-empty to raise ShutDown
                self.not_empty.notify_all()
                self.not_full.notify_all()

else:  # pragma: no cover
    Queue = queue.Queue  # pyright: ignore[reportAssignmentType]
    ShutDown = queue.ShutDown  # pyright: ignore[reportAttributeAccessIssue]


class AbstractTranscoder[TDecision](WorksWithDecisions[TDecision], ABC):
    """Abstract base class for transcoders."""

    @abstractmethod
    def encode(self, decision: TDecision) -> bytes:
        """Serialises ``decision`` into `bytes`."""
        raise NotImplementedError  # pragma: no cover

    @abstractmethod
    def decode(self, data: bytes, decision_class: type[TDecision]) -> TDecision:
        """Deserialises ``data`` into an instance of ``decision_class``."""
        raise NotImplementedError  # pragma: no cover


class AbstractCompressor(ABC):
    """
    Base class for compressors.

    Concrete implementations are provided by `eventsourcing.compressor.ZlibCompressor`.
    """

    @abstractmethod
    def compress(self, data: bytes) -> bytes:
        """Compress bytes."""

    @abstractmethod
    def decompress(self, data: bytes) -> bytes:
        """Decompress bytes."""


class AbstractCipher(ABC):
    """
    Base class for ciphers.

    Concrete implementations are provided by `eventsourcing.cryptography.AESCipher`
    and `eventsourcing.cipher.AESCipher`.
    """

    @abstractmethod
    def __init__(self, environment: Environment):
        """Initialises cipher with given ``environment``."""

    @abstractmethod
    def encrypt(self, plaintext: bytes) -> bytes:
        """Return ciphertext for given plaintext."""

    @abstractmethod
    def decrypt(self, ciphertext: bytes) -> bytes:
        """Return plaintext for given ciphertext."""


class BaseInfrastructureFactory(ClosingContextManager):
    """Abstract base class for infrastructure factories."""

    PERSISTENCE_MODULE = "PERSISTENCE_MODULE"
    TRANSCODER_TOPIC = "TRANSCODER_TOPIC"
    CIPHER_TOPIC = "CIPHER_TOPIC"
    COMPRESSOR_TOPIC = "COMPRESSOR_TOPIC"

    def __init__(self, env: Environment):
        """Initialises infrastructure factory object with given environment."""
        assert isinstance(env, Environment), env
        self.env = env

    @classmethod
    def construct(cls: type[Self], environment: Environment) -> Self:
        """
        Constructs concrete infrastructure factory for environment.
        """
        assert isinstance(environment, Environment), environment
        cls.set_defaults(environment)
        factory_cls: type
        topic = environment.get(cls.PERSISTENCE_MODULE)
        if topic is None:
            msg = (
                "Failed to find persistence module topic in environment "
                "with keys: "
                f"{', '.join(environment.create_keys(cls.PERSISTENCE_MODULE))}"
            )
            raise InfrastructureFactoryError(msg)

        try:
            obj = resolve_topic(topic)
        except TopicError:
            msg = f"Failed to resolve persistence module topic: '{topic}'"
            raise InfrastructureFactoryError(msg) from None

        if isinstance(obj, ModuleType):
            # Find the factory in the module.
            factory_classes = set[type[Any]]()
            for member in obj.__dict__.values():
                # Look for classes...
                if not isinstance(member, type):
                    continue
                # Issue with Python 3.9 and 3.10.
                if isinstance(member, GenericAlias):
                    continue  # pragma: no cover (for Python > 3.10 only)
                if not issubclass(member, cls):
                    continue
                if getattr(member, "__parameters__", None):
                    continue
                for existing in list(factory_classes):
                    # Drop base classes, we want the most concrete types..
                    if issubclass(member, existing):
                        factory_classes.discard(existing)
                factory_classes.add(member)

            if len(factory_classes) == 1:
                factory_cls = next(iter(factory_classes))
            else:
                msg = (
                    f"Found {len(factory_classes)} {cls.__name__} classes in"
                    f" '{topic}', expected 1: {[f.__name__ for f in factory_classes]}"
                )
                raise InfrastructureFactoryError(msg)
        elif isinstance(obj, type) and issubclass(obj, cls):
            factory_cls = obj
        else:
            msg = (
                f"Topic '{topic}' didn't resolve to a persistence module "
                f"or infrastructure factory class: {obj}"
            )
            raise InfrastructureFactoryError(msg)
        return factory_cls(env=environment)

    @classmethod
    def set_defaults(cls, env: Environment) -> None:
        pass

    def transcoder(
        self,
    ) -> AbstractTranscoder[Any]:
        """Constructs a transcoder."""
        transcoder_topic = self.env.get(self.TRANSCODER_TOPIC)
        if transcoder_topic:
            transcoder_class: type[AbstractTranscoder[Any]] = resolve_topic(
                transcoder_topic
            )
        else:
            msg = f"Please set {self.TRANSCODER_TOPIC} in application environment"
            raise ProgrammingError(msg)
        return transcoder_class()

    def cipher(self) -> AbstractCipher | None:
        """Reads environment variables 'CIPHER_TOPIC'
        and 'CIPHER_KEY' to decide whether or not
        to construct a cipher.
        """
        cipher_topic = self.env.get(self.CIPHER_TOPIC)
        cipher: AbstractCipher | None = None
        default_cipher_topic = "eventsourcing.cipher:AESCipher"
        if self.env.get("CIPHER_KEY") and not cipher_topic:
            cipher_topic = default_cipher_topic

        if cipher_topic:
            cipher_cls: type[AbstractCipher] = resolve_topic(cipher_topic)
            cipher = cipher_cls(self.env)

        return cipher

    def compressor(self) -> AbstractCompressor | None:
        """Reads environment variable 'COMPRESSOR_TOPIC' to
        decide whether or not to construct a compressor.
        """
        compressor: AbstractCompressor | None = None
        compressor_topic = self.env.get(self.COMPRESSOR_TOPIC)
        if compressor_topic:
            compressor_cls: type[AbstractCompressor] | AbstractCompressor = (
                resolve_topic(compressor_topic)
            )
            if isinstance(compressor_cls, type):
                compressor = compressor_cls()
            else:
                compressor = compressor_cls
        return compressor


@dataclass(frozen=True)
class TrackingInfo:
    """
    Frozen dataclass representing the position of an event in an application's
    sequence.
    """

    context_name: str
    position: int


Params = Sequence[Any] | Mapping[str, Any]


class AbstractCursor(ABC):
    """
    Abstract database cursor interface supporting statement execution and row fetching.
    """

    @abstractmethod
    def execute(self, statement: str | bytes, params: Params | None = None) -> None:
        """Executes given statement."""

    @abstractmethod
    def fetchall(self) -> Any:
        """Fetches all results."""

    @abstractmethod
    def fetchone(self) -> Any:
        """Fetches one result."""


class AbstractConnection[TCursor: AbstractCursor](ABC):
    """
    Abstract database connection managing transactions, cursors, and connection age.
    """

    def __init__(self, max_age: float | None = None) -> None:
        self._closed = False
        self._closing = Event()
        self._close_lock = Lock()
        self.in_use = Lock()
        self.in_use.acquire()
        if max_age is not None:
            self._max_age_timer: Timer | None = Timer(
                interval=max_age,
                function=self._close_when_not_in_use,
            )
            self._max_age_timer.daemon = True
            self._max_age_timer.start()
        else:
            self._max_age_timer = None
        self.is_writer: bool | None = None

    @property
    def closed(self) -> bool:
        """True if the connection has been closed."""
        return self._closed

    @property
    def closing(self) -> bool:
        """True if the connection is scheduled to close when returned to the pool."""
        return self._closing.is_set()

    @abstractmethod
    def commit(self) -> None:
        """Commits transaction."""

    @abstractmethod
    def rollback(self) -> None:
        """Rolls back transaction."""

    @abstractmethod
    def cursor(self) -> TCursor:
        """Creates new cursor."""

    def close(self) -> None:
        """Closes the underlying database connection."""
        with self._close_lock:
            self._close()

    @abstractmethod
    def _close(self) -> None:
        self._closed = True
        if self._max_age_timer:
            self._max_age_timer.cancel()

    def _close_when_not_in_use(self) -> None:
        self._closing.set()
        with self.in_use:
            if not self._closed:
                self.close()


class AbstractConnectionPool[TConnection: AbstractConnection[Any]](ABC):
    """
    Thread-safe connection pool with optional
    reader/writer interlocking and connection ageing.
    """

    def __init__(
        self,
        *,
        pool_size: int = 5,
        max_overflow: int = 10,
        pool_timeout: float = 30.0,
        max_age: float | None = None,
        pre_ping: bool = False,
        mutually_exclusive_read_write: bool = False,
    ) -> None:
        """Initialises a new connection pool.

        The 'pool_size' argument specifies the maximum number of connections
        that will be put into the pool when connections are returned. The
        default value is 5

        The 'max_overflow' argument specifies the additional number of
        connections that can be issued by the pool, above the 'pool_size'.
        The default value is 10.

        The 'pool_timeout' argument specifies the maximum time in seconds
        to keep requests for connections waiting. Connections are kept
        waiting if the number of connections currently in use is not less
        than the sum of 'pool_size' and 'max_overflow'. The default value
        is 30.0

        The 'max_age' argument specifies the time in seconds until a
        connection will automatically be closed. Connections are only closed
        in this way after they are not in use. Connections that are in use will
        not be closed automatically. The default value is None, meaning
        connections will not be automatically closed in this way.

        The 'pre_ping' argument specifies whether connections obtained
        from the pool are working, for example by executing "SELECT 1" on
        SQL databases.

        The 'mutually_exclusive_read_write' argument specifies whether requests
        for connections for writing will be kept waiting  whilst connections for
        reading are in use. It also specifies whether requests for connections for
        reading will be kept waiting whilst a connection for writing is in use. The
        default value is False, meaning reading and writing will not be mutually
        exclusive in this way.
        """
        self.pool_size = pool_size
        self.max_overflow = max_overflow
        self.pool_timeout = pool_timeout
        self.max_age = max_age
        self.pre_ping = pre_ping
        self._pool: deque[TConnection] = deque()
        self._in_use: dict[int, TConnection] = {}
        self._get_semaphore = Semaphore()
        self._put_condition = Condition()
        self._no_readers = Condition()
        self._num_readers: int = 0
        self._writer_lock = Lock()
        self._num_writers: int = 0
        self._mutually_exclusive_read_write = mutually_exclusive_read_write
        self._closed = False

    @property
    def closed(self) -> bool:
        """True if the pool has been closed."""
        return self._closed

    @property
    def num_in_use(self) -> int:
        """Indicates the total number of connections currently in use."""
        with self._put_condition:
            return self._num_in_use

    @property
    def _num_in_use(self) -> int:
        return len(self._in_use)

    @property
    def num_in_pool(self) -> int:
        """Indicates the number of connections currently in the pool."""
        with self._put_condition:
            return self._num_in_pool

    @property
    def _num_in_pool(self) -> int:
        return len(self._pool)

    @property
    def _is_pool_full(self) -> bool:
        return self._num_in_pool >= self.pool_size

    @property
    def _is_use_full(self) -> bool:
        return self._num_in_use >= self.pool_size + self.max_overflow

    def get_connection(
        self, timeout: float | None = None, *, is_writer: bool | None = None
    ) -> TConnection:
        """
        Issues connections, or raises `~eventsourcing.errors.ConnectionUnavailableError`

        Provides "fairness" on attempts to get connections, meaning that
        connections are issued in the same order as they are requested.

        The 'timeout' argument overrides the timeout specified
        by the constructor argument 'pool_timeout'. The default
        value is None, meaning the 'pool_timeout' argument will
        not be overridden.

        The optional 'is_writer' argument can be used to request
        a connection for writing (true), and request a connection
        for reading (false). If the value of this argument is None,
        which is the default, the writing and reading interlocking
        mechanism is not activated. Only one connection for writing
        will be issued, which means requests for connections for
        writing are kept waiting whilst another connection for writing
        is in use.

        If reading and writing are mutually exclusive, requests for
        connections for writing are kept waiting whilst connections
        for reading are in use, and requests for connections for reading
        are kept waiting whilst a connection for writing is in use.
        """
        # Make sure we aren't dealing with a closed pool.
        if self._closed:
            raise ConnectionPoolClosedError

        # Decide the timeout for getting a connection.
        timeout = self.pool_timeout if timeout is None else timeout

        # Remember when we started trying to get a connection.
        started = time()

        # Join queue of threads waiting to get a connection ("fairness").
        if self._get_semaphore.acquire(timeout=timeout):
            try:
                self._acquire_reader_writer(
                    is_writer=is_writer,
                    timeout=timeout,
                    started=started,
                )

                # Actually try to get a connection within the time remaining.
                try:
                    conn = self._get_connection(
                        timeout=self._time_remaining(timeout, started)
                    )
                except BaseException:
                    self._release_reader_writer(is_writer=is_writer)
                    raise

                # Remember if this connection is for reading or writing.
                conn.is_writer = is_writer

                # Return the connection.
                return conn
            finally:
                self._get_semaphore.release()
        else:
            # Timed out waiting for semaphore.
            msg = "Timed out waiting for connection pool semaphore"
            raise ConnectionUnavailableError(msg)

    def _acquire_reader_writer(
        self, *, is_writer: bool | None, timeout: float, started: float
    ) -> None:
        # If connection is for writing, get write lock and wait for no readers.
        if is_writer is True:
            if not self._writer_lock.acquire(
                timeout=self._time_remaining(timeout, started)
            ):
                msg = "Timed out waiting for return of writer"
                raise ConnectionUnavailableError(msg)
            try:
                self._wait_for_no_readers(timeout=timeout, started=started)
                self._num_writers += 1
            except BaseException:
                self._writer_lock.release()
                raise

        # If connection is for reading, and writing excludes reading,
        # then wait for the writer lock, and increment number of readers.
        elif is_writer is False:
            if self._mutually_exclusive_read_write:
                if not self._writer_lock.acquire(
                    timeout=self._time_remaining(timeout, started)
                ):
                    msg = "Timed out waiting for return of writer"
                    raise ConnectionUnavailableError(msg)
                self._writer_lock.release()
            with self._no_readers:
                self._num_readers += 1

    def _wait_for_no_readers(self, *, timeout: float, started: float) -> None:
        if self._mutually_exclusive_read_write:
            with self._no_readers:
                if self._num_readers > 0 and not self._no_readers.wait(
                    timeout=self._time_remaining(timeout, started)
                ):
                    msg = "Timed out waiting for return of reader"
                    raise ConnectionUnavailableError(msg)

    def _get_connection(self, timeout: float = 0.0) -> TConnection:
        """Gets or creates connections from pool within given
        time, otherwise raises a "pool exhausted" error.

        Waits for connections to be returned if the pool
        is fully used. And optionally ensures a connection
        is usable before returning a connection for use.

        Tracks use of connections, and number of readers.
        """
        started = time()
        # Get lock on tracking usage of connections.
        with self._put_condition:
            # Try to get a connection from the pool.
            try:
                conn = self._pool.popleft()
            except IndexError:
                # Pool is empty, but are connections fully used?
                if self._is_use_full:
                    # Fully used, so wait for a connection to be returned.
                    if self._put_condition.wait(
                        timeout=self._time_remaining(timeout, started)
                    ):
                        # Connection has been returned, so try again.
                        return self._get_connection(
                            timeout=self._time_remaining(timeout, started)
                        )
                    # Timed out waiting for a connection to be returned.
                    msg = "Timed out waiting for return of connection"
                    raise ConnectionUnavailableError(msg) from None
                # Not fully used, so create a new connection.
                conn = self._create_connection()
                # print("created another connection")

                # Connection should be pre-locked for use (avoids timer race).
                assert conn.in_use.locked()

            else:
                # Got unused connection from pool, so lock for use.
                conn.in_use.acquire()

                # Check the connection wasn't closed or expired by the timer.
                if conn.closed or conn.closing:
                    conn.in_use.release()
                    return self._get_connection(
                        timeout=self._time_remaining(timeout, started)
                    )

                # Check the connection is actually usable.
                if self.pre_ping:
                    try:
                        conn.cursor().execute("SELECT 1")
                    except Exception:
                        # Probably connection is closed on server,
                        # but just try to make sure it is closed.
                        conn.close()

                        # Try again to get a connection.
                        return self._get_connection(
                            timeout=self._time_remaining(timeout, started)
                        )

            # Track the connection is now being used.
            self._in_use[id(conn)] = conn

            # Return the connection.
            return conn

    def put_connection(self, conn: TConnection) -> None:
        """Returns connections to the pool, or closes connection
        if the pool is full.

        Unlocks write lock after writer has returned, and
        updates count of readers when readers are returned.

        Notifies waiters when connections have been returned,
        and when there are no longer any readers.
        """
        # Get a lock on tracking usage of connections.
        with self._put_condition:
            # Make sure we aren't dealing with a closed pool
            if self._closed:
                msg = "Pool is closed"
                raise ConnectionPoolClosedError(msg)

            # Make sure we are dealing with a connection from this pool.
            try:
                del self._in_use[id(conn)]
            except KeyError:
                msg = "Connection not in use in this pool"
                raise ConnectionNotFromPoolError(msg) from None

            # Start forgetting if this connection was for reading or writing.
            is_writer, conn.is_writer = conn.is_writer, None

            if not conn.closed:
                # Put open connection in pool if not full.
                if not conn.closing and not self._is_pool_full:
                    self._pool.append(conn)
                    # Close open connection if the pool is full or timer has fired.
                else:
                    # Otherwise, close the connection.
                    conn.close()

            # Unlock the connection for subsequent use (and for closing by the timer).
            conn.in_use.release()

            # Release reader/writer tracking state.
            self._release_reader_writer(is_writer=is_writer)

            # Notify a thread that is waiting for a connection to be returned.
            self._put_condition.notify()

    def _release_reader_writer(self, *, is_writer: bool | None) -> None:
        if is_writer is True:
            self._num_writers -= 1
            self._writer_lock.release()
        elif is_writer is False:
            with self._no_readers:
                self._num_readers -= 1
                if self._num_readers == 0 and self._mutually_exclusive_read_write:
                    self._no_readers.notify()

    @abstractmethod
    def _create_connection(self) -> TConnection:
        """Create a new connection.

        Subclasses should implement this method by
        creating a database connection of the type
        being pooled.
        """

    def close(self) -> None:
        """Close the connection pool."""
        with self._put_condition:
            if self._closed:
                return
            for conn in self._in_use.values():
                conn.close()
            while True:
                try:
                    conn = self._pool.popleft()
                except IndexError:
                    break
                else:
                    conn.close()
            self._closed = True

    @staticmethod
    def _time_remaining(timeout: float, started: float) -> float:
        return max(0.0, timeout + started - time())

    def __del__(self) -> None:
        self.close()


class Recorder:
    """Layer base class for storage recorders."""


class AbstractTrackingRecorder(Recorder, ABC):
    """Abstract base class for recorders that record tracking
    objects atomically with other state.
    """

    @abstractmethod
    def insert_tracking_info(self, tracking: TrackingInfo) -> None:
        """Records a tracking object."""

    @abstractmethod
    def max_tracked_position(self, context_name: str) -> int | None:
        """Returns the largest position across all recorded tracking objects
        for the context name, or None if no tracking objects have been recorded.
        """

    def has_tracked_position(self, context_name: str, position: int | None) -> bool:
        """Returns True if given position is None, or tracking
        info with the given context_name and a position greater
        than or equal to the given position has been recorded.
        """
        if position is None:
            return True
        max_tracked_position = self.max_tracked_position(context_name)
        return max_tracked_position is not None and max_tracked_position >= position

    def wait_for_tracked_position(
        self,
        context_name: str,
        position: int | None,
        *,
        timeout: float = 1.0,
        interrupt: Event | None = None,
    ) -> None:
        """Block until a tracking record for ``context_name`` with a position
        greater than or equal to ``position`` has been recorded.

        Polls :meth:`has_tracked_position` with exponential backoff until
        ``timeout`` seconds have elapsed, or until the optional ``interrupt``
        event is set. Returns immediately if ``position`` is ``None`` or has
        already been tracked.

        This method will raise a `TimeoutError` when blocked for the duration
        of `timeout` which is 1.0s by default.

        Raises `~eventsourcing.errors.CancelledByUserError` if ``interrupt``
        is set before ``position`` is tracked.
        """
        if self.has_tracked_position(context_name, position):
            return

        deadline = monotonic() + timeout
        sleep_interval = 0.005
        max_sleep_interval = 0.5
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                msg = (
                    f"Timed out waiting for event at position {position} "
                    f"from application '{context_name}' to be processed"
                )
                raise TimeoutError(msg)
            wait_time = min(sleep_interval, remaining)
            if interrupt is not None:
                if interrupt.wait(timeout=wait_time):
                    msg = "Tracking wait has been stopped"
                    raise CancelledByUserError(msg)
            else:
                sleep(wait_time)
            if self.has_tracked_position(context_name, position):
                return
            sleep_interval = min(sleep_interval * 2, max_sleep_interval)


class AbstractMapper[TEnvelope: EnvelopeProtocol[Any], TDecision, TSerialized](
    WorksWithDecisions[TDecision], ABC
):
    """
    Abstract base class for mapping between domain event envelopes and serialised
    storage records, applying optional compression and encryption.
    """

    def __init__(
        self,
        transcoder: AbstractTranscoder[TDecision],
        compressor: AbstractCompressor | None = None,
        cipher: AbstractCipher | None = None,
    ):
        """
        Initialises the mapper with a ``transcoder``
        and optional ``compressor`` and ``cipher``.
        """
        self.transcoder = transcoder
        self.compressor = compressor
        self.cipher = cipher

    @abstractmethod
    def to_storage(self, envelope: TEnvelope) -> TSerialized:
        """Serialises a domain ``envelope`` into a storage record."""

    @abstractmethod
    def to_domain(self, serialized: TSerialized) -> TEnvelope:
        """Deserialises a storage record back into a domain envelope."""
