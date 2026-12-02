# Serialization Flavors

Drop-in concrete domain and application classes backed by `dataclasses`, `msgspec`, or `pydantic`. Each package exports an identical public interface (`__all__`).


## Pydantic (`eventsourcing.pydantic`)

```{eval-rst}
.. automodule:: eventsourcing.pydantic
   :members:
   :imported-members:
   :exclude-members: model_config, works_with_decision_type
```

## `msgspec` (`eventsourcing.msgspec`)

```{eval-rst}
.. automodule:: eventsourcing.msgspec
   :members:
   :imported-members:
   :exclude-members: works_with_decision_type
```

## Standard Library (`eventsourcing.dataclasses`)

```{eval-rst}
.. automodule:: eventsourcing.dataclasses
   :members:
   :imported-members:
   :exclude-members: works_with_decision_type
```

### Legacy JSON Transcoding

```{eval-rst}
.. autoclass:: eventsourcing.dataclasses.legacy.LegacyJSONTranscoder

.. autoclass:: eventsourcing.dataclasses.legacy.Transcoding

.. autoclass:: eventsourcing.dataclasses.legacy.UUIDAsHex

.. autoclass:: eventsourcing.dataclasses.legacy.DecimalAsStr

.. autoclass:: eventsourcing.dataclasses.legacy.DatetimeAsISO
```
