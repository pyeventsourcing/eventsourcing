# Applications & Testing

Application shells, repositories, notification logs (`eventsourcing.application`), and Given-When-Then test helpers (`eventsourcing.gwt`).

## DCB Applications & Repositories

```{eval-rst}
.. autoclass:: eventsourcing.application.BasicDcbApplication

.. autoclass:: eventsourcing.application.DcbApplication

.. autoclass:: eventsourcing.application.DcbRepository

.. autoclass:: eventsourcing.application.DcbApplicationSubscription
```

## Aggregate Applications & Repositories

```{eval-rst}
.. autoclass:: eventsourcing.application.AggregatesApplication

.. autoclass:: eventsourcing.application.Repository

.. autoclass:: eventsourcing.application.AggregatesApplicationSubscription

.. autoclass:: eventsourcing.application.ProcessingEvent

.. autoexception:: eventsourcing.application.AggregateNotFoundError
```

## Shared Application Primitives & Notification Logs

```{eval-rst}
.. autoclass:: eventsourcing.application.BoundedContext

.. autoclass:: eventsourcing.application.SupportsTranscoding

.. autoclass:: eventsourcing.application.SupportsApplicationSubscriptions

.. autoclass:: eventsourcing.application.AbstractApplicationSubscription

.. autoclass:: eventsourcing.application.NotificationLog

.. autoclass:: eventsourcing.application.LocalNotificationLog

.. autoclass:: eventsourcing.application.Section

.. autoclass:: eventsourcing.application.Cache

.. autoclass:: eventsourcing.application.LRUCache
```

## Given-When-Then Testing (`eventsourcing.gwt`)

```{eval-rst}
.. autofunction:: eventsourcing.gwt.given

.. autofunction:: eventsourcing.gwt.when

.. autoclass:: eventsourcing.gwt.Given

.. autoclass:: eventsourcing.gwt.When

.. autoclass:: eventsourcing.gwt.WhenSlice

.. autoclass:: eventsourcing.gwt.Then

.. autofunction:: eventsourcing.gwt.selector_matches

.. autofunction:: eventsourcing.gwt.boundary_matches
```
