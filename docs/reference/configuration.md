# Configuration, Security & Errors

Environment configuration, topic resolution (`eventsourcing.utils`), encryption (`eventsourcing.cryptography`, `eventsourcing.cipher`), compression (`eventsourcing.compressor`), and exception hierarchy (`eventsourcing.errors`).

## Environment & Topic Utilities (`eventsourcing.utils`)

```{eval-rst}
.. autoclass:: eventsourcing.utils.Environment

.. autofunction:: eventsourcing.utils.get_topic

.. autofunction:: eventsourcing.utils.construct_topic

.. autofunction:: eventsourcing.utils.resolve_topic

.. autofunction:: eventsourcing.utils.register_topic

.. autofunction:: eventsourcing.utils.clear_topic_cache

.. autofunction:: eventsourcing.utils.retry

.. autofunction:: eventsourcing.utils.strtobool
```

## Encryption & Compression

```{eval-rst}
.. autoclass:: eventsourcing.cryptography.AESCipher

.. autoclass:: eventsourcing.cipher.AESCipher

.. autoclass:: eventsourcing.compressor.ZlibCompressor
```

## Exceptions (`eventsourcing.errors`)

```{eval-rst}
.. autoexception:: eventsourcing.errors.EventSourcingError

.. autoexception:: eventsourcing.errors.RecordConflictError

.. autoexception:: eventsourcing.persistence.common.IntegrityError

.. autoexception:: eventsourcing.errors.PersistenceError

.. autoexception:: eventsourcing.errors.InterfaceError

.. autoexception:: eventsourcing.errors.DatabaseError

.. autoexception:: eventsourcing.persistence.common.InternalError

.. autoexception:: eventsourcing.errors.DataError

.. autoexception:: eventsourcing.errors.OperationalError

.. autoexception:: eventsourcing.errors.NotSupportedError

.. autoexception:: eventsourcing.errors.WaitInterruptedError

.. autoexception:: eventsourcing.errors.InfrastructureFactoryError

.. autoexception:: eventsourcing.errors.ConnectionPoolClosedError

.. autoexception:: eventsourcing.errors.ConnectionNotFromPoolError

.. autoexception:: eventsourcing.errors.ConnectionUnavailableError

.. autoexception:: eventsourcing.errors.TranscodingNotRegisteredError

.. autoexception:: eventsourcing.errors.MapperDeserialisationError

.. autoexception:: eventsourcing.errors.ProgrammingError

.. autoexception:: eventsourcing.utils.TopicError
```
