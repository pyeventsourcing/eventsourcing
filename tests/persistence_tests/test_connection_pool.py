from __future__ import annotations

import contextlib
import sys
from threading import Event, Lock, Thread
from time import sleep, time
from typing import Any, ClassVar, override
from unittest import TestCase

from eventsourcing.errors import (
    ConnectionNotFromPoolError,
    ConnectionPoolClosedError,
    ConnectionUnavailableError,
    PersistenceError,
    ProgrammingError,
)
from eventsourcing.persistence.common import (
    AbstractConnection,
    AbstractConnectionPool,
    AbstractCursor,
    Params,
)


class DummyCursor(AbstractCursor):
    def __init__(self) -> None:
        self._closed = False
        self._results: list[list[int]] | None = None

    @override
    def execute(self, statement: str | bytes, params: Params | None = None) -> None:
        if self._closed:
            raise PersistenceError
        assert statement == "SELECT 1"
        self._results = [[1]]

    @override
    def fetchall(self) -> Any:
        if self._closed:
            raise PersistenceError
        if self._results is None:
            raise ProgrammingError
        return self._results

    @override
    def fetchone(self) -> Any:
        if self._closed:
            raise PersistenceError
        if self._results is None:
            raise ProgrammingError
        return self._results[0]

    def close(self) -> None:
        self._closed = True


class DummyConnection(AbstractConnection[DummyCursor]):
    def __init__(self, max_age: float | None = None) -> None:
        super().__init__(max_age=max_age)
        self._cursors: list[DummyCursor] = []
        self._closed_on_server = False

    @override
    def commit(self) -> None:
        if self.closed:
            msg = "Closed"
            raise PersistenceError(msg)

    @override
    def rollback(self) -> None:
        if self.closed:
            msg = "Closed"
            raise PersistenceError(msg)

    @override
    def cursor(self) -> DummyCursor:
        curs = DummyCursor()
        self._cursors.append(curs)
        if self._closed or self._closed_on_server:
            curs.close()
        return curs

    @override
    def _close(self) -> None:
        for curs in self._cursors:
            curs.close()
        super()._close()

    def close_on_server(self) -> None:
        self._closed_on_server = True


class DummyConnectionPool(AbstractConnectionPool[DummyConnection]):
    @override
    def _create_connection(self) -> DummyConnection:
        return DummyConnection(max_age=self.max_age)


class TestConnection(TestCase):
    @override
    def tearDown(self) -> None:
        sys.stdout.flush()

    def test_commit_rollback_close(self) -> None:
        conn = DummyConnection()
        self.assertFalse(conn.closed)
        self.assertFalse(conn.closing)
        self.assertTrue(conn.in_use.locked())
        conn.commit()
        conn.rollback()
        conn.close()
        self.assertTrue(conn.closed)
        self.assertFalse(conn.closing)

        with self.assertRaises(PersistenceError):
            conn.commit()

        with self.assertRaises(PersistenceError):
            conn.rollback()

    def test_max_age(self) -> None:
        conn = DummyConnection(max_age=0)
        sleep(0.01)
        self.assertTrue(conn.closing)
        self.assertFalse(conn.closed)
        conn.in_use.release()
        sleep(0.01)
        self.assertTrue(conn.closed)

    def test_close_on_server(self) -> None:
        conn = DummyConnection()
        conn.close_on_server()
        self.assertFalse(conn.closing)
        self.assertFalse(conn.closed)
        with self.assertRaises(PersistenceError):
            conn.cursor().execute("SELECT 1")


class TestConnectionPool(TestCase):
    ProgrammingError = ProgrammingError
    PersistenceError = PersistenceError
    allowed_connecting_time = 0.0
    expected_result_from_select_1: ClassVar[list[list[int]]] = [[1]]

    def create_pool(
        self,
        *,
        pool_size: int = 1,
        max_overflow: int = 0,
        pool_timeout: float = 5.0,
        max_age: float | None = None,
        pre_ping: bool = False,
        mutually_exclusive_read_write: bool = True,
    ) -> AbstractConnectionPool[Any]:
        return DummyConnectionPool(
            pool_size=pool_size,
            max_overflow=max_overflow,
            max_age=max_age,
            pre_ping=pre_ping,
            mutually_exclusive_read_write=mutually_exclusive_read_write,
        )

    def close_connection_on_server(self, *connections: AbstractConnection[Any]) -> None:
        for conn in connections:
            assert isinstance(conn, DummyConnection)
            conn.close_on_server()

    def test_get_and_put(self) -> None:
        pool = self.create_pool(pool_size=2, max_overflow=2)

        self.assertEqual(pool.num_in_use, 0)
        self.assertEqual(pool.num_in_pool, 0)

        conn1 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 1)
        self.assertEqual(pool.num_in_pool, 0)

        conn2 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 2)
        self.assertEqual(pool.num_in_pool, 0)

        conn3 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 3)
        self.assertEqual(pool.num_in_pool, 0)

        conn4 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 4)
        self.assertEqual(pool.num_in_pool, 0)

        with self.assertRaises(ConnectionUnavailableError):
            pool.get_connection(timeout=0)
        self.assertEqual(pool.num_in_use, 4)
        self.assertEqual(pool.num_in_pool, 0)

        pool.put_connection(conn1)
        self.assertEqual(pool.num_in_use, 3)
        self.assertEqual(pool.num_in_pool, 1)
        self.assertFalse(conn1.closed)

        conn5 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 4)
        self.assertEqual(pool.num_in_pool, 0)

        with self.assertRaises(ConnectionUnavailableError):
            pool.get_connection(timeout=0)

        pool.put_connection(conn2)
        self.assertEqual(pool.num_in_use, 3)
        self.assertEqual(pool.num_in_pool, 1)
        self.assertFalse(conn2.closed)

        pool.put_connection(conn3)
        self.assertEqual(pool.num_in_use, 2)
        self.assertEqual(pool.num_in_pool, 2)
        self.assertFalse(conn3.closed)

        pool.put_connection(conn4)
        self.assertEqual(pool.num_in_use, 1)
        self.assertEqual(pool.num_in_pool, 2)
        self.assertTrue(conn4.closed)

        pool.put_connection(conn5)
        self.assertEqual(pool.num_in_use, 0)
        self.assertEqual(pool.num_in_pool, 2)
        self.assertTrue(conn5.closed)

        # Do it all again.
        conn6 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 1)
        self.assertEqual(pool.num_in_pool, 1)

        conn7 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 2)
        self.assertEqual(pool.num_in_pool, 0)

        conn8 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 3)
        self.assertEqual(pool.num_in_pool, 0)

        conn9 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 4)
        self.assertEqual(pool.num_in_pool, 0)

        with self.assertRaises(ConnectionUnavailableError):
            pool.get_connection(timeout=0)
        self.assertEqual(pool.num_in_use, 4)
        self.assertEqual(pool.num_in_pool, 0)

        pool.put_connection(conn6)
        self.assertEqual(pool.num_in_use, 3)
        self.assertEqual(pool.num_in_pool, 1)
        self.assertFalse(conn6.closed)

        conn10 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 4)
        self.assertEqual(pool.num_in_pool, 0)

        with self.assertRaises(ConnectionUnavailableError):
            pool.get_connection(timeout=0)

        pool.put_connection(conn7)
        self.assertEqual(pool.num_in_use, 3)
        self.assertEqual(pool.num_in_pool, 1)
        self.assertFalse(conn7.closed)

        pool.put_connection(conn8)
        self.assertEqual(pool.num_in_use, 2)
        self.assertEqual(pool.num_in_pool, 2)
        self.assertFalse(conn8.closed)

        pool.put_connection(conn9)
        self.assertEqual(pool.num_in_use, 1)
        self.assertEqual(pool.num_in_pool, 2)
        self.assertTrue(conn9.closed)

        pool.put_connection(conn10)
        self.assertEqual(pool.num_in_use, 0)
        self.assertEqual(pool.num_in_pool, 2)
        self.assertTrue(conn10.closed)

    def test_connection_not_from_pool(self) -> None:
        pool = self.create_pool()
        with self.assertRaises(ConnectionNotFromPoolError):
            pool.put_connection(pool._create_connection())

    def test_close_before_returning(self) -> None:
        pool = self.create_pool()
        self.assertEqual(pool.num_in_use, 0)
        self.assertEqual(pool.num_in_pool, 0)

        conn1 = pool.get_connection()
        self.assertEqual(pool.num_in_use, 1)
        self.assertEqual(pool.num_in_pool, 0)

        conn1.close()
        pool.put_connection(conn1)
        self.assertEqual(pool.num_in_use, 0)
        self.assertEqual(pool.num_in_pool, 0)

    def test_close_after_returning(self) -> None:
        pool = self.create_pool()
        conn1 = pool.get_connection()
        pool.put_connection(conn1)
        conn1.close()
        self.assertEqual(pool.num_in_use, 0)
        self.assertEqual(pool.num_in_pool, 1)
        conn1 = pool.get_connection()
        self.assertFalse(conn1.closed)

    def test_close_on_server_after_returning_without_pre_ping(self) -> None:
        pool = self.create_pool()

        conn1 = pool.get_connection()
        curs = conn1.cursor()
        with self.assertRaises(self.ProgrammingError):
            self.assertEqual(curs.fetchall(), None)
        curs.execute("SELECT 1")
        self.assertEqual(curs.fetchall(), self.expected_result_from_select_1)

        pool.put_connection(conn1)
        self.close_connection_on_server(conn1)
        self.assertEqual(pool.num_in_use, 0)
        self.assertEqual(pool.num_in_pool, 1)

        conn1 = pool.get_connection()
        self.assertFalse(conn1.closed)

        with self.assertRaises(self.PersistenceError):
            conn1.cursor().execute("SELECT 1")

    def test_close_on_server_after_returning_with_pre_ping(self) -> None:
        pool = self.create_pool(pre_ping=True)

        conn1 = pool.get_connection()
        pool.put_connection(conn1)
        self.close_connection_on_server(conn1)
        self.assertEqual(pool.num_in_use, 0)
        self.assertEqual(pool.num_in_pool, 1)

        conn2 = pool.get_connection()
        self.assertFalse(conn2.closed)

        curs = conn2.cursor()
        curs.execute("SELECT 1")
        self.assertEqual(curs.fetchall(), self.expected_result_from_select_1)

    def test_max_age(self) -> None:
        pool = self.create_pool(max_age=0.5)

        # Timer fires after conn returned to pool.
        conn1 = pool.get_connection()
        self.assertFalse(conn1.closed)
        self.assertFalse(conn1.closing)
        pool.put_connection(conn1)
        self.assertEqual(pool.num_in_pool, 1)
        sleep(0.6)
        self.assertTrue(conn1.closed)
        self.assertTrue(conn1.closing)

        # Pool returns a new connection.
        conn2 = pool.get_connection()
        self.assertEqual(pool.num_in_pool, 0)
        self.assertFalse(conn2.closed)
        self.assertFalse(conn2.closing)
        self.assertNotEqual(id(conn1), id(conn2))
        self.assertEqual(pool.num_in_pool, 0)

        # Timer fires before conn returned to pool.
        sleep(0.6)
        self.assertFalse(conn2.closed)
        self.assertTrue(conn2.closing)
        self.assertEqual(pool.num_in_pool, 0)
        pool.put_connection(conn2)
        self.assertEqual(pool.num_in_pool, 0)
        self.assertTrue(conn2.closed)

        # Pool returns another new connection.
        conn3 = pool.get_connection()
        self.assertFalse(conn3.closed)
        self.assertFalse(conn3.closing)
        self.assertNotEqual(id(conn2), id(conn3))
        pool.put_connection(conn3)

    def test_get_with_timeout(self) -> None:
        pool = self.create_pool()

        # Get a connection.
        conn1 = pool.get_connection()

        # Check request for a second connection times out immediately.
        started = time()
        with self.assertRaises(ConnectionUnavailableError):
            pool.get_connection(timeout=0)
        ended = time()
        self.assertLess(ended - started, 0.1)

        # Check request for a second connection times out after delay.
        started = time()
        with self.assertRaises(ConnectionUnavailableError):
            pool.get_connection(timeout=0.1)
        ended = time()
        self.assertGreater(ended - started, 0.1)

        # Check request for second connection is kept waiting
        # but doesn't timeout if first connection is returned.
        getting_conn2 = Event()
        got_conn2 = Event()

        def put_conn1() -> None:
            getting_conn2.wait()
            sleep(0.05)
            pool.put_connection(conn1)

        def get_conn2() -> None:
            getting_conn2.set()
            pool.get_connection(timeout=0.1)
            got_conn2.set()

        thread1 = Thread(target=put_conn1, daemon=True)
        thread2 = Thread(target=get_conn2, daemon=True)
        thread1.start()
        thread2.start()
        self.assertTrue(got_conn2.wait(timeout=0.3))

    def test_close_pool(self) -> None:
        # Get three connections and return one of them.
        pool = self.create_pool(pool_size=2, max_overflow=1)
        conn1 = pool.get_connection()
        conn2 = pool.get_connection()
        conn3 = pool.get_connection()
        pool.put_connection(conn1)

        # Close pool.
        pool.close()

        # All connections are closed (returned and those in use).
        self.assertTrue(conn1.closed)
        self.assertTrue(conn2.closed)
        self.assertTrue(conn3.closed)

        # Raises error when putting connection after pool closed.
        with self.assertRaises(ConnectionPoolClosedError):
            pool.put_connection(conn2)

        with self.assertRaises(ConnectionPoolClosedError):
            pool.put_connection(conn3)

        # Raises error when getting connection after pool closed.
        with self.assertRaises(ConnectionPoolClosedError):
            pool.get_connection()

        # Can call close() twice.
        pool.close()

        self.assertTrue(pool.closed)

    def test_fairness(self) -> None:
        pool_size = 1
        num_threads = 5
        num_gets = 5

        # Pre-initialise pool.
        pool = self.create_pool(pool_size=pool_size, max_overflow=0, pre_ping=False)
        connections = [pool.get_connection() for _ in range(pool_size)]
        self.assertEqual(pool.num_in_use, pool_size)
        for conn in connections:
            pool.put_connection(conn)

        is_stopped = Event()
        hold_connection = 0.1
        wait_after_connection = 0.01
        conn_sequence = []

        deadline = num_threads * num_gets * hold_connection * 10

        class WorkerThread(Thread):
            def __init__(self, name: str) -> None:
                super().__init__(daemon=True)
                self.name = name

            @override
            def run(self) -> None:
                for _ in range(num_gets):
                    if is_stopped.is_set():
                        break
                    try:
                        conn = pool.get_connection(timeout=deadline)
                        conn_sequence.append(self.name)
                        sleep(hold_connection)
                        pool.put_connection(conn)
                        sleep(wait_after_connection)
                    except BaseException:
                        is_stopped.set()
                        raise

        names = [str(i) for i in range(num_threads)]
        threads = []
        for name in names:
            thread = WorkerThread(name)
            threads.append(thread)
            sleep(wait_after_connection)
            thread.start()

        for thread in threads:
            thread.join(timeout=deadline)
            self.assertFalse(is_stopped.is_set())

        expected_sequence = names * num_gets
        self.assertEqual(expected_sequence, conn_sequence)

    def test_reader_writer(self) -> None:
        self._test_reader_writer_with_mutually_exclusive_read_write()
        self._test_reader_writer_without_mutually_exclusive_read_write()

    def _test_reader_writer_with_mutually_exclusive_read_write(self) -> None:
        pool = self.create_pool(pool_size=3, mutually_exclusive_read_write=True)
        self.assertTrue(pool._mutually_exclusive_read_write)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Get writer.
        writer_conn = pool.get_connection(is_writer=True, timeout=0)
        self.assertTrue(writer_conn.is_writer)

        self.assertEqual(1, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Return writer.
        pool.put_connection(writer_conn)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Get two readers.
        reader_conn1 = pool.get_connection(is_writer=False)
        reader_conn2 = pool.get_connection(is_writer=False)

        self.assertFalse(reader_conn1.is_writer)
        self.assertFalse(reader_conn2.is_writer)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        # Fail to get writer.
        with self.assertRaises(ConnectionUnavailableError) as cm:
            pool.get_connection(is_writer=True, timeout=0)
        self.assertEqual(cm.exception.args[0], "Timed out waiting for return of reader")

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        # Return readers to pool.
        pool.put_connection(reader_conn1)
        pool.put_connection(reader_conn2)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Get writer.
        writer_conn = pool.get_connection(is_writer=True, timeout=0)

        self.assertEqual(1, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Fail to get reader.
        with self.assertRaises(ConnectionUnavailableError) as cm:
            pool.get_connection(is_writer=False, timeout=0)
        self.assertEqual(cm.exception.args[0], "Timed out waiting for return of writer")

        # Fail to get writer.
        with self.assertRaises(ConnectionUnavailableError) as cm:
            pool.get_connection(is_writer=True, timeout=0)
        self.assertEqual(cm.exception.args[0], "Timed out waiting for return of writer")

        self.assertEqual(1, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Return writer.
        pool.put_connection(writer_conn)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Get and put another writer.
        writer_conn = pool.get_connection(is_writer=True)
        pool.put_connection(writer_conn)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Get two readers.
        reader_conn1 = pool.get_connection(is_writer=False)
        reader_conn2 = pool.get_connection(is_writer=False)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        pool.put_connection(reader_conn1)
        pool.put_connection(reader_conn2)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Verify pool exhaustion rolls back reader/writer state cleanly.
        exhaust_pool = self.create_pool(
            pool_size=1,
            max_overflow=0,
            mutually_exclusive_read_write=True,
        )
        try:
            conn = exhaust_pool.get_connection()
            with self.assertRaises(ConnectionUnavailableError):
                exhaust_pool.get_connection(is_writer=True, timeout=0)
            self.assertEqual(0, exhaust_pool._num_writers)
            self.assertFalse(exhaust_pool._writer_lock.locked())

            with self.assertRaises(ConnectionUnavailableError):
                exhaust_pool.get_connection(is_writer=False, timeout=0)
            self.assertEqual(0, exhaust_pool._num_readers)
            exhaust_pool.put_connection(conn)

            writer_conn = exhaust_pool.get_connection(is_writer=True, timeout=0)
            exhaust_pool.put_connection(writer_conn)
            reader_conn = exhaust_pool.get_connection(is_writer=False, timeout=0)
            exhaust_pool.put_connection(reader_conn)
        finally:
            exhaust_pool.close()

    def _test_reader_writer_without_mutually_exclusive_read_write(self) -> None:
        pool = self.create_pool(pool_size=3, mutually_exclusive_read_write=False)
        self.assertFalse(pool._mutually_exclusive_read_write)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Get writer.
        writer_conn = pool.get_connection(is_writer=True, timeout=0)
        self.assertTrue(writer_conn.is_writer)

        self.assertEqual(1, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Get two readers.
        reader_conn1 = pool.get_connection(is_writer=False)
        reader_conn2 = pool.get_connection(is_writer=False)

        self.assertFalse(reader_conn1.is_writer)
        self.assertFalse(reader_conn2.is_writer)

        self.assertEqual(1, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        # Fail to get another writer.
        with self.assertRaises(ConnectionUnavailableError) as cm:
            pool.get_connection(is_writer=True, timeout=0)
        self.assertEqual(cm.exception.args[0], "Timed out waiting for return of writer")

        self.assertEqual(1, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        # Return writer.
        pool.put_connection(writer_conn)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        # Return readers to pool.
        pool.put_connection(reader_conn1)
        pool.put_connection(reader_conn2)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(0, pool._num_readers)

        # Get two readers.
        pool.get_connection(is_writer=False)
        pool.get_connection(is_writer=False)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        # Get another writer.
        writer_conn = pool.get_connection(is_writer=True, timeout=0)

        self.assertEqual(1, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        # Fail to get another writer.
        with self.assertRaises(ConnectionUnavailableError) as cm:
            pool.get_connection(is_writer=True, timeout=0)
        self.assertEqual(cm.exception.args[0], "Timed out waiting for return of writer")

        self.assertEqual(1, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        # Return writer.
        pool.put_connection(writer_conn)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        # Get and put another writer.
        writer_conn = pool.get_connection(is_writer=True)
        pool.put_connection(writer_conn)

        self.assertEqual(0, pool._num_writers)
        self.assertEqual(2, pool._num_readers)

        # Verify pool exhaustion rolls back reader/writer state cleanly.
        exhaust_pool = self.create_pool(
            pool_size=1,
            max_overflow=0,
            mutually_exclusive_read_write=False,
        )
        try:
            reader = exhaust_pool.get_connection(is_writer=False, timeout=0)
            with self.assertRaises(ConnectionUnavailableError):
                exhaust_pool.get_connection(is_writer=True, timeout=0)
            self.assertEqual(0, exhaust_pool._num_writers)
            self.assertFalse(exhaust_pool._writer_lock.locked())
            exhaust_pool.put_connection(reader)

            writer = exhaust_pool.get_connection(is_writer=True, timeout=0)
            with self.assertRaises(ConnectionUnavailableError):
                exhaust_pool.get_connection(is_writer=False, timeout=0)
            self.assertEqual(0, exhaust_pool._num_readers)
            exhaust_pool.put_connection(writer)

            writer = exhaust_pool.get_connection(is_writer=True, timeout=0)
            exhaust_pool.put_connection(writer)
            reader = exhaust_pool.get_connection(is_writer=False, timeout=0)
            exhaust_pool.put_connection(reader)
        finally:
            exhaust_pool.close()

    def test_semaphore_timeout_branch(self) -> None:
        # This test exercises unusual path where waiting for
        # the semaphore times out. This only happens when
        # the timeouts are very short and there are a lot
        # of threads (regardless of whether the pool is
        # exhausted) because Python just can't process
        # everything in time. It would also happen if
        # 'is_writer' is either True or False for a
        # connection request and this request waits
        # for return of reader/writer whilst holding
        # the semaphore, and a later request uses a
        # timeout that is less than that of the
        # blocked request. But anyway, the semaphore
        # request needs to be acquired with a timeout
        # and so the failure to get the semaphore lock
        # needs a branch in the code, and this branch
        # needs to be covered with a test.

        # Create a pool.
        pool = self.create_pool(pool_size=3)

        # Get a writer connection (blocks subsequent writers).
        pool.get_connection(is_writer=True)

        # Block on waiting for a writer connection (holds the semaphore).
        class WriterThread(Thread):
            @override
            def run(self) -> None:
                with contextlib.suppress(ConnectionUnavailableError):
                    pool.get_connection(timeout=0.1, is_writer=True)

        thread = WriterThread()
        thread.start()

        # Wait for semaphore value to be zero.
        while pool._get_semaphore._value != 0:
            sleep(0.001)

        # With a zero timeout, fail to get semaphore.
        with self.assertRaises(ConnectionUnavailableError) as cm:
            pool.get_connection(timeout=0)
        self.assertEqual(
            cm.exception.args[0], "Timed out waiting for connection pool semaphore"
        )


class FailingDummyConnectionPool(DummyConnectionPool):
    def __init__(self, *, mutually_exclusive_read_write: bool) -> None:
        super().__init__(
            pool_size=1,
            max_overflow=0,
            pool_timeout=0.0,
            mutually_exclusive_read_write=mutually_exclusive_read_write,
        )
        self.should_fail = True

    @override
    def _create_connection(self) -> DummyConnection:
        if self.should_fail:
            msg = "Failed to open connection"
            raise PersistenceError(msg)
        return super()._create_connection()


class TestConnectionPoolErrorCleanup(TestCase):
    def test_get_connection_failure_releases_writer_and_reader_state(self) -> None:
        for exclusive in (True, False):
            pool = FailingDummyConnectionPool(mutually_exclusive_read_write=exclusive)
            try:
                with self.assertRaises(PersistenceError):
                    pool.get_connection(is_writer=True, timeout=0)
                self.assertEqual(0, pool._num_writers)
                self.assertFalse(pool._writer_lock.locked())

                with self.assertRaises(PersistenceError):
                    pool.get_connection(is_writer=False, timeout=0)
                self.assertEqual(0, pool._num_readers)

                with self.assertRaises(PersistenceError):
                    pool.get_connection(timeout=0)
                self.assertEqual(0, pool._num_writers)
                self.assertEqual(0, pool._num_readers)

                pool.should_fail = False
                writer = pool.get_connection(is_writer=True, timeout=0)
                pool.put_connection(writer)
                reader = pool.get_connection(is_writer=False, timeout=0)
                pool.put_connection(reader)
            finally:
                pool.close()

    def test_invalid_put_connection_preserves_writer_and_reader_state(self) -> None:
        for exclusive in (True, False):
            pool1 = DummyConnectionPool(
                pool_size=2,
                max_overflow=0,
                pool_timeout=0.0,
                mutually_exclusive_read_write=exclusive,
            )
            pool2 = DummyConnectionPool(
                pool_size=2,
                max_overflow=0,
                pool_timeout=0.0,
                mutually_exclusive_read_write=exclusive,
            )
            closed_pool = DummyConnectionPool(
                pool_size=1,
                max_overflow=0,
                pool_timeout=0.0,
                mutually_exclusive_read_write=exclusive,
            )
            closed_pool.close()
            try:
                writer_conn = pool1.get_connection(is_writer=True, timeout=0)
                self.assertTrue(writer_conn.is_writer)
                with self.assertRaises(ConnectionNotFromPoolError):
                    pool2.put_connection(writer_conn)
                self.assertTrue(writer_conn.is_writer)
                self.assertEqual(1, pool1._num_writers)

                with self.assertRaises(ConnectionPoolClosedError):
                    closed_pool.put_connection(writer_conn)
                self.assertTrue(writer_conn.is_writer)

                pool1.put_connection(writer_conn)
                self.assertIsNone(writer_conn.is_writer)
                self.assertEqual(0, pool1._num_writers)

                reacquired_writer = pool1.get_connection(is_writer=True, timeout=0)
                pool1.put_connection(reacquired_writer)
                self.assertIsNone(reacquired_writer.is_writer)

                reader_conn = pool1.get_connection(is_writer=False, timeout=0)
                self.assertFalse(reader_conn.is_writer)
                with self.assertRaises(ConnectionNotFromPoolError):
                    pool2.put_connection(reader_conn)
                self.assertFalse(reader_conn.is_writer)

                with self.assertRaises(ConnectionPoolClosedError):
                    closed_pool.put_connection(reader_conn)
                self.assertFalse(reader_conn.is_writer)

                pool1.put_connection(reader_conn)
                self.assertIsNone(reader_conn.is_writer)
                self.assertEqual(0, pool1._num_readers)

                reacquired_writer2 = pool1.get_connection(is_writer=True, timeout=0)
                pool1.put_connection(reacquired_writer2)
            finally:
                pool1.close()
                pool2.close()
                closed_pool.close()


_print = print

print_lock = Lock()


def print(*args: Any) -> None:  # noqa: A001
    with print_lock:
        _print(*args)
