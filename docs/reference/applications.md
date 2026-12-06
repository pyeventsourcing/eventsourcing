# Applications

## Shared Application Primitives

```{eval-rst}
.. autoclass:: eventsourcing.application.BoundedContext

.. autoclass:: eventsourcing.application.SupportsTranscoding

.. autoclass:: eventsourcing.application.AbstractApplicationSubscription

.. autoclass:: eventsourcing.application.SupportsApplicationSubscriptions

.. autoclass:: eventsourcing.application.Cache

.. autoclass:: eventsourcing.application.LRUCache
```

## DCB Applications

```{eval-rst}
.. autoclass:: eventsourcing.application.BasicDcbApplication

.. autoclass:: eventsourcing.application.GenericDcbApplication

.. autoclass:: eventsourcing.application.DcbRepository

.. autoclass:: eventsourcing.application.DcbApplicationSubscription
```

## Aggregate Applications

```{eval-rst}
.. autoclass:: eventsourcing.application.GenericAggregatesApplication

.. autoclass:: eventsourcing.application.Repository

.. autoclass:: eventsourcing.application.AggregatesApplicationSubscription

.. autoclass:: eventsourcing.application.ProcessingEvent

.. autoexception:: eventsourcing.application.AggregateNotFoundError

.. autoclass:: eventsourcing.application.NotificationLog

.. autoclass:: eventsourcing.application.LocalNotificationLog

.. autoclass:: eventsourcing.application.Section
```
