# Projections & Systems

Event-driven policies, read-model projectors (`eventsourcing.projection`), multi-application systems (`eventsourcing.system`), and remote notification log interfaces (`eventsourcing.interface`).

## Policies & Event Processors (`eventsourcing.projection`)

```{eval-rst}
.. autoclass:: eventsourcing.projection.EventProcessingPolicy

.. autoclass:: eventsourcing.projection.DcbApplicationPolicy

.. autoclass:: eventsourcing.projection.AggregatesApplicationPolicy

.. autoclass:: eventsourcing.projection.ReadModelPolicy

.. autoclass:: eventsourcing.projection.TrackingReadModelPolicy

.. autoclass:: eventsourcing.projection.DcbReadModelPolicy

.. autoclass:: eventsourcing.projection.EventProcessor

.. autofunction:: eventsourcing.projection.run_application_policy

.. autofunction:: eventsourcing.projection.run_read_model
```

## Process Applications & Runners (`eventsourcing.system`)

```{eval-rst}
.. autoclass:: eventsourcing.system.ProcessApplication

.. autoclass:: eventsourcing.system.Leader

.. autoclass:: eventsourcing.system.Follower

.. autoclass:: eventsourcing.system.System

.. autoclass:: eventsourcing.system.Runner

.. autoclass:: eventsourcing.system.SingleThreadedRunner

.. autoclass:: eventsourcing.system.MultiThreadedRunner

.. autoclass:: eventsourcing.system.NotificationLogReader

.. autoexception:: eventsourcing.system.RunnerAlreadyStartedError

.. autoexception:: eventsourcing.system.EventProcessingError
```

## Remote Notification Log Interfaces (`eventsourcing.interface`)

```{eval-rst}
.. autoclass:: eventsourcing.interface.NotificationLogInterface

.. autoclass:: eventsourcing.interface.NotificationLogJSONService

.. autoclass:: eventsourcing.interface.NotificationLogJSONClient
```
