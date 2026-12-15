from __future__ import annotations

import types
import typing
from enum import Enum
from typing import Any, override

import msgspec

import eventsourcing.persistence.common
from eventsourcing.msgspec.immutable import Decision


class Transcoder(eventsourcing.persistence.common.AbstractTranscoder[Decision]):
    """
    Msgspec-backed decision transcoder.
    """

    def __init__(self) -> None:
        self.encoder = msgspec.msgpack.Encoder(enc_hook=self._enc_hook)

    @override
    def encode(self, decision: Decision) -> bytes:
        """Encodes a decision object to bytes."""
        return self.encoder.encode(decision)

    @override
    def decode(self, data: bytes, decision_class: type[Decision]) -> Decision:
        """Decodes bytes back into a decision instance."""
        return msgspec.msgpack.decode(
            data,
            type=decision_class,
            dec_hook=self._dec_hook,
        )

    @staticmethod
    def _enc_hook(obj: Any) -> Any:
        if isinstance(obj, str):
            return str(obj)  # pyrefly: ignore[unnecessary-type-conversion]
        if isinstance(obj, int) and not isinstance(obj, bool):
            return int(obj)  # pyrefly: ignore[unnecessary-type-conversion]
        if isinstance(obj, float):
            return float(obj)
        if isinstance(obj, (bytes, bytearray)):
            return bytes(obj)
        msg = f"Encoding objects of type {type(obj)} is unsupported"
        raise NotImplementedError(msg)

    def _dec_hook(self, expected_type: Any, obj: Any) -> Any:
        origin: Any = typing.get_origin(expected_type) or expected_type
        if isinstance(origin, type) and not issubclass(origin, Enum):
            args = typing.get_args(expected_type)
            if issubclass(origin, (dict, list, set, frozenset, tuple)):
                return self._decode_collection(expected_type, origin, args, obj)
            return self._decode_primitive(expected_type, origin, obj)
        msg = f"Decoding objects of type {expected_type} is unsupported"
        raise NotImplementedError(msg)

    def _decode_collection(
        self,
        expected_type: Any,
        origin: Any,
        args: tuple[Any, ...],
        obj: Any,
    ) -> Any:
        if issubclass(origin, dict):
            if not isinstance(obj, dict):
                msg = f"Expected dict for {expected_type}, got {type(obj)}"
                raise TypeError(msg)
            if len(args) != 2:
                return origin(obj)
            key_type, val_type = args
            return origin({
                self._convert(key_type, k): self._convert(val_type, v)
                for k, v in obj.items()
            })

        if issubclass(origin, (list, set, frozenset)):
            if not isinstance(obj, (list, tuple, set, frozenset)):
                msg = f"Expected sequence for {expected_type}, got {type(obj)}"
                raise TypeError(msg)
            if not args:
                return origin(obj)
            item_type = args[0]
            return origin(self._convert(item_type, item) for item in obj)

        if not hasattr(origin, "_fields"):
            return self._decode_tuple(expected_type, origin, args, obj)

        msg = f"Decoding objects of type {expected_type} is unsupported"
        raise NotImplementedError(msg)

    def _decode_tuple(
        self,
        expected_type: Any,
        origin: Any,
        args: tuple[Any, ...],
        obj: Any,
    ) -> Any:
        if not isinstance(obj, (list, tuple)):
            msg = f"Expected sequence for {expected_type}, got {type(obj)}"
            raise TypeError(msg)
        if not args:
            return origin(obj)
        if len(args) == 2 and args[1] is Ellipsis:
            item_type = args[0]
            return origin(self._convert(item_type, item) for item in obj)
        return origin(
            self._convert(arg_type, item)
            for arg_type, item in zip(args, obj, strict=False)
        )

    @staticmethod
    def _decode_primitive(expected_type: Any, origin: Any, obj: Any) -> Any:
        if issubclass(origin, str):
            if not isinstance(obj, str):
                msg = f"Expected str for {expected_type}, got {type(obj)}"
                raise TypeError(msg)
            return origin(obj)  # pyrefly: ignore[unnecessary-type-conversion]

        if issubclass(origin, int) and origin is not bool:
            if not isinstance(obj, int) or isinstance(obj, bool):
                msg = f"Expected int for {expected_type}, got {type(obj)}"
                raise TypeError(msg)
            return origin(obj)  # pyrefly: ignore[unnecessary-type-conversion]

        if issubclass(origin, float):
            if not isinstance(obj, (int, float)) or isinstance(obj, bool):
                msg = f"Expected float for {expected_type}, got {type(obj)}"
                raise TypeError(msg)
            return origin(obj)

        if issubclass(origin, bytes):
            if not isinstance(obj, (bytes, bytearray)):
                msg = f"Expected bytes for {expected_type}, got {type(obj)}"
                raise TypeError(msg)
            return origin(obj)

        msg = f"Decoding objects of type {expected_type} is unsupported"
        raise NotImplementedError(msg)

    def _convert(self, expected_type: Any, value: Any) -> Any:
        if value is None or expected_type is Any:
            return value

        origin: Any = typing.get_origin(expected_type) or expected_type
        if origin is typing.Union or isinstance(expected_type, types.UnionType):
            for arg_type in typing.get_args(expected_type):
                if arg_type is type(None):
                    continue
                try:
                    return self._convert(arg_type, value)
                except (TypeError, ValueError, msgspec.ValidationError):
                    continue
            return value

        try:
            return self._dec_hook(expected_type, value)
        except NotImplementedError:
            return msgspec.convert(
                value,
                type=expected_type,
                dec_hook=self._dec_hook,
            )
