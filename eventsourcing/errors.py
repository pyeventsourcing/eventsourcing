from __future__ import annotations


class EventSourcingError(Exception):
    """Base exception class."""


class NotFoundError(EventSourcingError):
    """
    Raised by an application when a projected entity evaluates to `None`.
    """


class CancelledByUserError(EventSourcingError):
    """
    Raised by read and subscription iterators when stopped by user application before
    reaching the end, for example when a context manager exits and then iterating
    continues, or their stop() method is called. Also raised by
    :meth:`~eventsourcing.projection.EventProcessor.wait_for`
    and :meth:`~eventsourcing.projection.EventProcessor.run_forever`.
    """


class TopicError(EventSourcingError):
    """Raised when topic doesn't resolve."""


class TranscodingNotRegisteredError(EventSourcingError, TypeError):
    """Raised when a transcoding isn't registered with LegacyJSONTranscoder."""


class MapperDeserialisationError(EventSourcingError, ValueError):
    """Raised when deserialization fails in a mapper."""


class InfrastructureFactoryError(EventSourcingError):
    """Raised when an infrastructure factory cannot be created."""


class ConnectionPoolClosedError(EventSourcingError):
    """Raised when using a connection pool that is already closed."""


class ConnectionNotFromPoolError(EventSourcingError):
    """Raised when putting a connection in the wrong pool."""


class ProgrammingError(EventSourcingError):
    """Exception class for programming errors."""


class PersistenceError(EventSourcingError):
    """The base class of the other exceptions in this module.

    Exception class names follow https://www.python.org/dev/peps/pep-0249/#exceptions
    """


class InterfaceError(PersistenceError):
    """Exception raised for errors that are related to the database
    interface rather than the database itself.
    """


class DatabaseError(PersistenceError):
    """Exception raised for errors that are related to the database."""


class IntegrityError(DatabaseError):
    """Exception raised when the relational integrity of the
    database is affected, e.g. a foreign key check fails.
    """


class InternalError(DatabaseError):
    """Exception raised when the database encounters an internal
    error, e.g. the cursor is not valid anymore, the transaction
    is out of sync, etc.
    """


class DataError(DatabaseError):
    """Exception raised for errors that are due to problems with the
    processed data like division by zero, numeric value out of range, etc.
    """


class OperationalError(DatabaseError):
    """Exception raised for errors that are related to the database's
    operation and not necessarily under the control of the programmer,
    e.g. an unexpected disconnect occurs, the data source name is not
    found, a transaction could not be processed, a memory allocation
    error occurred during processing, etc.
    """


class ConnectionUnavailableError(OperationalError, TimeoutError):
    """Raised when a request to get a connection from a
    connection pool times out.
    """


class CancelledByServerError(OperationalError):
    """
    Raised by read and subscription iterators when stopped by server
    before reaching the end, for example when the server drops the call.
    """


class NotSupportedError(DatabaseError):
    """Exception raised in case a method or database API was used
    which is not supported by the database, e.g. calling the
    rollback() method on a connection that does not support
    transaction or has transactions turned off.
    """
