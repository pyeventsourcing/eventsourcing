from __future__ import annotations

import contextlib
import threading
import weakref
from abc import ABC, abstractmethod
from traceback import format_exc
from typing import TYPE_CHECKING, Any, ClassVar, Self, final
from warnings import warn

from eventsourcing.application import (
    AbstractApplicationSubscription,
    GenericAggregatesApplication,
    GenericDcbApplication,
    ProcessingEvent,
    SupportsApplicationSubscriptions,
)
from eventsourcing.common import ClosingContextManager, Environment
from eventsourcing.errors import (
    CancelledByUserError,
    ProgrammingError,
)
from eventsourcing.metadata import set_metadata
from eventsourcing.persistence.common import BaseInfrastructureFactory, TrackingInfo
from eventsourcing.persistence.streams import StreamsInfrastructureFactory
from eventsourcing.types import EnvelopeProtocol

if TYPE_CHECKING:
    from collections.abc import Sequence

    from eventsourcing.domain import GenericPerspective
    from eventsourcing.persistence.common import (
        AbstractTrackingRecorder,
    )
    from eventsourcing.utils import EnvType


class DownstreamPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any]](
    ClosingContextManager, ABC
):
    """
    Generic abstract base class for event-processing policies that react to upstream
    events, in some way, providing the minimal interface used by `EventProcessor`,
    and determining a default metadata policy for the propagation of infrastructural
    metadata.

    Subclasses must implement :meth:`process_event` and may override
    :meth:`metadata_policy` to determine how infrastructural metadata
    is propagated to downstream events. Subclasses may also set `topics`
    to filter upstream subscriptions at source.
    """

    default_context_name: ClassVar[str]
    """
    Default name for the downstream context, which by default is the name
    of the subclass, but can be set as a class attribute on subclasses.
    """

    topics: ClassVar[Sequence[str]] = ()
    """
    List of upstream topics for filtering a subscription at source.
    """

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "default_context_name" not in cls.__dict__:
            cls.default_context_name = cls.__name__

    def metadata_policy(
        self,
        metadata: dict[str, str],
        envelope: TUpstreamEnvelope,
        tracking: TrackingInfo,
    ) -> dict[str, str]:
        """
        Determine infrastructural metadata set on generated events. By
        default we set the new causation ID as the received event ID,
        and the new correlation ID as the received correlation ID.
        """
        with contextlib.suppress(KeyError):
            metadata["correlation_id"] = envelope.metadata["correlation_id"]
            metadata["causation_id"] = str(envelope.event_id)
        return metadata

    @abstractmethod
    def process_event(
        self, envelope: TUpstreamEnvelope, tracking: TrackingInfo
    ) -> None:
        """
        Process an upstream event with tracking information.
        """


class ReadModelPolicy[
    TUpstreamEnvelope: EnvelopeProtocol[Any],
    TReadModel: AbstractTrackingRecorder,
](DownstreamPolicy[TUpstreamEnvelope], ABC):
    """
    Generic abstract base class for event-processing policies that project upstream
    events into a
    `tracking recorder <eventsourcing.persistence.common.AbstractTrackingRecorder>`
    read-model.

    Subclasses implement
    :meth:`~eventsourcing.projection.DownstreamPolicy.process_event` to process upstream
    events into :attr:`~eventsourcing.projection.ReadModelPolicy.read_model`
    by calling methods that can both update the read model and record tracking
    information atomically.
    """

    def __init__(
        self,
        read_model: TReadModel,
        factory: BaseInfrastructureFactory,
    ):
        """Initialises the read_model property."""
        self._read_model = read_model
        self._factory = factory

    @property
    def read_model(self) -> TReadModel:
        """
        Downstream read-model that tracks processed upstream event positions.
        """
        return self._read_model

    @classmethod
    def construct(
        cls,
        read_model_class: type[TReadModel],
        env: EnvType | None = None,
        context_name: str | None = None,
    ) -> Self:
        """
        Constructs a policy instance, with an instance of ``read_model_class``
        constructed by an infrastructure factory configured from ``env``
        and ``context_name`` or
        :attr:`default_context_name`.
        """
        # Construct an infrastructure factory for constructing the read model.
        factory = StreamsInfrastructureFactory[TReadModel].construct(
            environment=Environment.with_os_environ(
                name=context_name or cls.default_context_name,
                env=env,
            )
        )
        try:
            # Construct the read model tracking recorder using the factory.
            read_model = factory.tracking_recorder(read_model_class)

            # Construct the policy with the read model.
            policy = cls(read_model=read_model, factory=factory)

        except BaseException:  # pragma: no cover
            factory.close()
            raise
        else:
            # Construct the consumer.
            return policy

    def process[
        TUpstream: SupportsApplicationSubscriptions[Any, Any],
    ](
        self,
        upstream: TUpstream,
        processor_name: str | None = None,
    ) -> EventProcessor[TUpstream, TReadModel]:
        """
        Starts or resumes a subscription to ``upstream`` and returns a
        running :class:`~eventsourcing.projection.EventProcessor`
        named as ``processor_name`` or the ``upstream`` context name.
        The processor name is used for tracking progress.

        Closing the returned `EventProcessor` also closes upstream and this policy.
        """
        name = processor_name or upstream.environment.name
        subscription = upstream.subscribe(
            after=self.read_model.max_tracked_position(name),
            topics=self.topics,
        )
        return EventProcessor(
            processor_name=name,
            upstream=upstream,
            subscription=subscription,
            policy=self,
            downstream=self.read_model,
            tracking_recorder=self.read_model,
        )

    def close(self) -> None:
        """Closes the read model infrastructure factory."""
        self._factory.close()


class GenericDownstreamDcbPolicy[
    TUpstreamEnvelope: EnvelopeProtocol[Any],
    TDecision,
    TDownstreamApplication: GenericDcbApplication[Any],
](DownstreamPolicy[TUpstreamEnvelope]):
    """
    Generic abstract base class for event-processing policies backed
    by a downstream DCB application (`app`).

    Subclasses implement :meth:`policy` to manipulate and return a
    `DCB perspective <eventsourcing.domain.GenericPerspective>`
    (or `None`), whose triggered events are saved atomically with upstream
    `~eventsourcing.persistence.common.TrackingInfo`.

    Non-generic base classes are provided by
    `eventsourcing.pydantic.DownstreamDcbPolicy`,
    `eventsourcing.msgspec.DownstreamDcbPolicy`,
    and `eventsourcing.dataclasses.DownstreamDcbPolicy`.
    """

    application_class: type[TDownstreamApplication] | None = None

    def __init__(
        self,
        app: TDownstreamApplication,
    ):
        """Initialises the `app` property."""
        self._app = app

    @property
    def app(self) -> TDownstreamApplication:
        """The downstream DCB application backing this policy."""
        return self._app

    @classmethod
    def construct(
        cls,
        env: EnvType | None = None,
        context_name: str | None = None,
    ) -> Self:
        """
        Constructs a policy instance, with an instance of `application_class`
        configured from ``env`` and ``context_name`` or
        :attr:`default_context_name`.
        """
        assert cls.application_class, "Please set 'application_class'"
        # Construct the application (has its own infrastructure factory).
        app = cls.application_class(
            env=env,
            context_name=context_name or cls.default_context_name,
        )
        try:
            # Construct the policy.
            policy = cls(app)

        except BaseException:  # pragma: no cover
            app.close()
            raise
        else:
            return policy

    def process[TUpstream: SupportsApplicationSubscriptions[Any, Any]](
        self,
        upstream: TUpstream,
        processor_name: str | None = None,
    ) -> EventProcessor[TUpstream, Self]:
        """
        Starts or resumes a subscription to ``upstream`` and returns a
        running :class:`~eventsourcing.projection.EventProcessor`
        named as ``processor_name`` or the ``upstream`` context name.
        The processor name is used for tracking progress.

        Closing the returned `EventProcessor` also closes upstream and this policy.
        """
        name = processor_name or upstream.environment.name
        subscription = upstream.subscribe(
            after=self.app.recorder.max_tracked_position(name),
            topics=self.topics,
        )

        return EventProcessor(
            processor_name=name,
            upstream=upstream,
            subscription=subscription,
            policy=self,
            downstream=self,
            tracking_recorder=self.app.recorder,
        )

    def process_self(
        self, processor_name: str | None = None
    ) -> EventProcessor[TDownstreamApplication, Self]:
        """
        Subscribes to this policy's own `app` and returns a running
        :class:`~eventsourcing.projection.EventProcessor`.
        """
        return self.process(upstream=self.app, processor_name=processor_name)

    @final
    def process_event(
        self, envelope: TUpstreamEnvelope, tracking: TrackingInfo
    ) -> None:
        """
        Calls :func:`~eventsourcing.projection.GenericDownstreamDcbPolicy.policy`
        method with the given domain event, and saves the returned
        :class:`eventsourcing.domain.GenericPerspective` along with
        :class:`~eventsourcing.persistence.common.TrackingInfo` information.
        """
        perspective = self.policy(envelope)
        # TODO: Performance: checkpoint only at intervals when perspective is None.
        self.app.save(perspective, tracking=tracking)

    @abstractmethod
    def policy(
        self,
        envelope: TUpstreamEnvelope,
    ) -> GenericPerspective[TDecision] | None:
        """
        Processes an upstream event ``envelope`` and returns a
        `~eventsourcing.domain.GenericPerspective` to save, or `None`.
        """

    def close(self) -> None:
        """Closes the DCB application."""
        self.app.close()


class GenericDownstreamAggregatesPolicy[
    TUpstreamEnvelope: EnvelopeProtocol[Any],
    TDownstreamDecision,
    TDownstreamApplication: GenericAggregatesApplication[Any],
](DownstreamPolicy[TUpstreamEnvelope]):
    """
    Generic abstract base class for event-processing policies backed
    by a downstream aggregates application (`app`).

    Subclasses implement :meth:`policy` to manipulate aggregates and
    save their triggered events onto a `~eventsourcing.application.ProcessingEvent`,
    which are persisted atomically with upstream
    `~eventsourcing.persistence.common.TrackingInfo`.

    Non-generic base classes are provided by
    `eventsourcing.pydantic.DownstreamAggregatesPolicy`,
    `eventsourcing.msgspec.DownstreamAggregatesPolicy`,
    and `eventsourcing.dataclasses.DownstreamAggregatesPolicy`.
    """

    application_class: type[TDownstreamApplication] | None = None

    def __init__(
        self,
        app: TDownstreamApplication,
    ):
        """Initialises the `app` property."""
        self._app = app

    @property
    def app(self) -> TDownstreamApplication:
        """The downstream aggregates application backing this policy."""
        return self._app

    @classmethod
    def construct(
        cls,
        env: EnvType | None = None,
        context_name: str | None = None,
    ) -> Self:
        """
        Constructs a policy instance, with an instance of `application_class`
        configured from ``env`` and ``context_name`` or
        :attr:`default_context_name`.
        """
        assert cls.application_class, "Please set 'application_class'"
        # Construct the application (has its own infrastructure factory).
        app = cls.application_class(
            env=env,
            context_name=context_name or cls.default_context_name,
        )
        try:
            # Construct the policy.
            policy = cls(app)

        except BaseException:  # pragma: no cover
            app.close()
            raise
        else:
            return policy

    def process[TUpstream: SupportsApplicationSubscriptions[Any, Any]](
        self,
        upstream: TUpstream,
        processor_name: str | None = None,
    ) -> EventProcessor[
        TUpstream,
        Self,
    ]:
        """
        Starts or resumes a subscription to ``upstream`` and returns a
        running :class:`~eventsourcing.projection.EventProcessor`
        named as ``processor_name`` or the ``upstream`` context name.
        The processor name is used for tracking progress.

        Closing the returned `EventProcessor` also closes upstream and this policy.
        """
        name = processor_name or upstream.environment.name
        subscription = upstream.subscribe(
            after=self.app.recorder.max_tracked_position(name),
            topics=self.topics,
        )

        return EventProcessor(
            processor_name=name,
            upstream=upstream,
            subscription=subscription,
            policy=self,
            downstream=self,
            tracking_recorder=self.app.recorder,
        )

    def process_self(
        self, processor_name: str | None = None
    ) -> EventProcessor[TDownstreamApplication, Self]:
        """
        Subscribes to this policy's own `app` and returns a running `EventProcessor`.
        """
        return self.process(upstream=self.app, processor_name=processor_name)

    @final
    def process_event(
        self, envelope: TUpstreamEnvelope, tracking: TrackingInfo
    ) -> None:
        """
        Calls :func:`~eventsourcing.projection.GenericDownstreamAggregatesPolicy.policy`
        method with the given event envelope and a new
        :class:`~eventsourcing.application.ProcessingEvent`
        constructed with the given tracking object.

        The policy method should collect any new aggregate events on the
        process event object.

        After the policy method returns, the processing event object
        will be recorded by calling
        :py:func:`~eventsourcing.application.GenericAggregatesApplication.save`.
        """
        processing_event = ProcessingEvent[TDownstreamDecision](tracking=tracking)
        self.policy(envelope, processing_event)
        # TODO: Performance: checkpoint only at intervals when perspective is None.
        self.app.save(processing_event=processing_event)

    @abstractmethod
    def policy(
        self,
        envelope: TUpstreamEnvelope,
        processing_event: ProcessingEvent[TDownstreamDecision],
    ) -> None:
        """Abstract domain event processing policy method. Must be implemented by event
        processing applications. When processing the given domain event, event
        processing applications must use the
        :meth:`~eventsourcing.application.ProcessingEvent.save` method of the given
        `~eventsourcing.application.ProcessingEvent` object (not the application's
        :meth:`~eventsourcing.application.GenericAggregatesApplication.save`
        method) so that the new domain events will be recorded atomically
        and uniquely with tracking information about the position of the processed
        event in its application sequence, so that the upstream event will be
        processed only once.
        """

    def close(self) -> None:
        """Closes the aggregates application."""
        self.app.close()


class EventProcessor[
    TUpstream: ClosingContextManager,
    TDownstream,
](ClosingContextManager):
    """
    Policy runner that starts an event processing thread that consumes an upstream
    application subscription, invokes :meth:`~DownstreamPolicy.process_event`
    on a downstream `DownstreamPolicy` for each event received from the
    subscription, and coordinates tracking waits, error handling, and graceful
    shutdown. Also runs a stopping watch thread that cancels the subscription
    if the event processor is stopped or errors.

    Closing the processor (via :meth:`close` or exiting a ``with`` block) stops
    its background threads and closes both :attr:`upstream` and the ``policy``.
    Pass a dedicated ``upstream`` application instance if the processor will be
    closed while other code continues using the upstream application.
    """

    def __init__(
        self,
        *,
        processor_name: str,
        upstream: TUpstream,
        subscription: AbstractApplicationSubscription[Any],
        policy: DownstreamPolicy[Any],
        downstream: TDownstream,
        tracking_recorder: AbstractTrackingRecorder | None = None,
    ) -> None:
        """
        Starts the background processing thread iterating on the subscription
        and calling process_event() for each item.
        """
        self._name = processor_name
        self._upstream = upstream
        self._subscription = subscription
        self._policy = policy
        self._downstream = downstream
        self._has_been_stopped = threading.Event()
        self._tracking_recorder = tracking_recorder
        self._unhandled_thread_error: BaseException | None = None
        self._handled_thread_error: BaseException | None = None

        # Subscribe to the upstream application.
        try:
            # Start a thread to stop the subscription when the runner is interrupted.
            self._stop_thread = threading.Thread(
                target=self._stop_subscription_when_stopping,
                kwargs={
                    "subscription": self._subscription,
                    "has_been_stopped": self._has_been_stopped,
                },
            )
            self._stop_thread.start()

            # Start a thread to iterate over the subscription.
            self._event_processing_thread = threading.Thread(
                target=self._event_processing_loop,
                kwargs={
                    "processor_name": self.name,
                    "subscription": self._subscription,
                    "policy": self._policy,
                    "has_been_stopped": self._has_been_stopped,
                    "event_processor": weakref.ref(self),
                },
            )
            self._event_processing_thread.start()
        except BaseException:  # pragma: no cover
            self.stop()
            try:
                if self._stop_thread.is_alive():
                    self._stop_thread.join()
            except AttributeError:
                with contextlib.suppress(AttributeError):
                    self._subscription.stop()
            self._upstream.close()
            raise

    @property
    def name(self) -> str:
        """Tracking context name used to record processed upstream positions."""
        return self._name

    @property
    def upstream(self) -> TUpstream:
        """The upstream application being consumed."""
        return self._upstream

    @property
    def downstream(self) -> TDownstream:
        """The downstream read model or policy target."""
        return self._downstream

    @property
    def has_been_stopped(self) -> bool:
        """`True` if `stop` has been called or processing has terminated."""
        return self._has_been_stopped.is_set()

    def stop(self) -> None:
        """Sets the "has been stopped" event."""
        self._has_been_stopped.set()

    @staticmethod
    def _stop_subscription_when_stopping(
        subscription: AbstractApplicationSubscription[Any],
        has_been_stopped: threading.Event,
    ) -> None:
        """Stops the application subscription, which
        will stop the event-processing thread.
        """
        try:
            has_been_stopped.wait()
        finally:
            has_been_stopped.set()
            subscription.stop()

    @staticmethod
    def _event_processing_loop(
        processor_name: str,
        subscription: AbstractApplicationSubscription[EnvelopeProtocol[Any]],
        policy: DownstreamPolicy[Any],
        has_been_stopped: threading.Event,
        event_processor: weakref.ReferenceType[Any],
    ) -> None:
        """Iterates over the subscription and calls process_event()."""
        try:
            with subscription:
                for envelope, tracking in subscription:
                    # Use the processor name rather than upstream name.
                    adjusted_tracking_info = TrackingInfo(
                        context_name=processor_name,
                        position=tracking.position,
                    )
                    with set_metadata(
                        policy.metadata_policy(
                            metadata={},
                            envelope=envelope,
                            tracking=adjusted_tracking_info,
                        )
                    ):
                        policy.process_event(envelope, adjusted_tracking_info)
        except BaseException as e:
            if not (isinstance(e, CancelledByUserError) and has_been_stopped.is_set()):
                p = event_processor()  # get reference from weakref
                if p is not None:
                    p._unhandled_thread_error = e  # noqa: SLF001
                else:  # pragma: no cover
                    msg = (
                        "Event processor was deleted before error could be assigned:\n"
                    )
                    msg += format_exc()
                    warn(
                        msg,
                        RuntimeWarning,
                        stacklevel=2,
                    )
        finally:
            has_been_stopped.set()

    def run_forever(self, *, timeout: float | None = None) -> None:
        """Blocks until timeout and then raises `TimeoutError`, or
        until the processor errors when that error is raised, or
        if stopped raises `~eventsourcing.errors.CancelledByUserError`.
        """
        if not self._has_been_stopped.wait(timeout=timeout):
            self.stop()
            raise TimeoutError
        self._maybe_raise_unhandled_thread_error()
        self._maybe_reraise_handled_thread_error()
        msg = "Event processor has been stopped"
        raise CancelledByUserError(msg)

    def wait_for(self, position: int | None, *, timeout: float = 1.0) -> None:
        """Blocks until tracking info greater than or equal to the given
        position has been recorded, then returns `None`. If ``timeout`` is not `None`,
        this method will raise a `TimeoutError` when blocked for that duration.
        """
        if self._tracking_recorder is None:  # pragma: no cover
            msg = "Event processor doesn't have a tracking recorder to wait on"
            raise ProgrammingError(msg)
        try:
            self._tracking_recorder.wait_for_tracked_position(
                context_name=self.name,
                position=position,
                timeout=timeout,
                interrupt=self._has_been_stopped,
            )
        except CancelledByUserError:
            self._maybe_raise_unhandled_thread_error()
            self._maybe_reraise_handled_thread_error()
            raise

    def _maybe_raise_unhandled_thread_error(self) -> None:
        error = self._unhandled_thread_error
        if error is not None:
            self._handled_thread_error = error
            self._unhandled_thread_error = None
            raise error from None

    def _maybe_reraise_handled_thread_error(self) -> None:
        if self._handled_thread_error:
            raise self._handled_thread_error

    def close(self) -> None:
        """
        Stops the processor thread and waits for it to finish,
        then closes upstream and the policy.
        """
        try:
            try:
                self.stop()
                with contextlib.suppress(AttributeError):
                    self._stop_thread.join()
                with contextlib.suppress(AttributeError):
                    self._event_processing_thread.join()
            finally:
                try:
                    self.upstream.close()
                except Exception:  # pragma: no cover
                    self._maybe_raise_unhandled_thread_error()
                    raise
                self._maybe_raise_unhandled_thread_error()
        finally:
            self._policy.close()
