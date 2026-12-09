from __future__ import annotations

import contextlib
import threading
import weakref
from abc import ABC, abstractmethod
from traceback import format_exc
from typing import TYPE_CHECKING, Any, ClassVar, Self, final, override
from warnings import warn

from eventsourcing.application import (
    AbstractApplicationSubscription,
    GenericAggregatesApplication,
    GenericDcbApplication,
    ProcessingEvent,
    SupportsApplicationSubscriptions,
)
from eventsourcing.common import ClosingContextManager, Environment
from eventsourcing.errors import EventProcessorStoppedError, WaitInterruptedError
from eventsourcing.metadata import set_metadata
from eventsourcing.persistence.streams import StreamsInfrastructureFactory
from eventsourcing.types import EnvelopeProtocol

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from eventsourcing.domain import GenericPerspective
    from eventsourcing.persistence.common import (
        AbstractTrackingRecorder,
        TrackingInfo,
    )
    from eventsourcing.utils import EnvType


class AbstractEventProcessingPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any]](
    ClosingContextManager, ABC
):
    """
    Abstract base class for policies that react to upstream domain event envelopes.

    Subclasses may set `topics` to filter upstream subscriptions and override
    `metadata_policy` to customise causation and correlation metadata propagated to
    downstream events.
    """

    topics: ClassVar[Sequence[str]] = ()

    @abstractmethod
    def process_event(
        self, envelope: TUpstreamEnvelope, tracking: TrackingInfo
    ) -> None:
        """
        Process an upstream enveloped decision with tracking information.
        """

    def metadata_policy(
        self,
        metadata: dict[str, str],
        envelope: TUpstreamEnvelope,
        tracking: TrackingInfo,
    ) -> dict[str, str]:
        """
        Supplement metadata set on generated events. By default we
        set the new causation ID as the received event ID, and the
        new correlation ID as the received correlation ID.
        """
        with contextlib.suppress(KeyError):
            metadata["correlation_id"] = envelope.metadata["correlation_id"]
            metadata["causation_id"] = str(envelope.event_id)
        return metadata


class ReadModelPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any], TReadModel](
    AbstractEventProcessingPolicy[TUpstreamEnvelope], ABC
):
    """
    Base class for policies that project upstream events into a `read_model` view,
    managing lifecycle cleanup when closed.
    """

    default_context_name: ClassVar[str] = ""
    """
    Name of policy, used to pick prefixed environment
    variables and in some cases define database table names.
    """

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "default_context_name" not in cls.__dict__:
            cls.default_context_name = cls.__name__

    def __init__(
        self,
        read_model: TReadModel,
        closer: Callable[[], None] | None = None,
    ):
        """Initialises the read_model property."""
        self._read_model = read_model
        self._closer = closer

    def close(self) -> None:
        """Invokes the optional closer callback to release read_model resources."""
        if self._closer:
            self._closer()

    @property
    def read_model(self) -> TReadModel:
        """Materialised view of an event-sourced application."""
        return self._read_model


class TrackingReadModelPolicy[
    TUpstreamEnvelope: EnvelopeProtocol[Any],
    TReadModel: AbstractTrackingRecorder,
](ReadModelPolicy[TUpstreamEnvelope, TReadModel], ABC):
    """
    Base class for event-processing policies that update a materialised view
    backed by an :class:`~eventsourcing.persistence.common.AbstractTrackingRecorder`.

    Subclasses implement :meth:`process_event` to project upstream events into
    :attr:`read_model` and record tracking positions atomically.
    """

    @classmethod
    def construct(
        cls,
        read_model_class: type[TReadModel],
        env: EnvType | None = None,
        context_name: str | None = None,
    ) -> Self:
        """
        Constructs a policy instance along with its backing read model using an
        infrastructure factory configured from ``env`` and ``context_name``.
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
            policy = cls(read_model=read_model, closer=factory.close)

        except BaseException:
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
    ) -> EventProcessor[TUpstream, TReadModel]:
        """
        Subscribes to ``upstream`` and returns a running
        :class:`~eventsourcing.projection.EventProcessor` that feeds matching events
        and their :class:`~eventsourcing.persistence.common.TrackingInfo` into
        :meth:`process_event` on a background thread.
        """
        # Construct the consumer.
        return EventProcessor(
            upstream=upstream,
            policy=self,
            downstream=self.read_model,
            tracking_recorder=self.read_model,
            topics=self.topics,
            on_close=self.close,
        )


class DcbReadModelPolicy[
    TUpstreamEnvelope: EnvelopeProtocol[Any],
    TDecision,
    TApplication: GenericDcbApplication[Any],
](ReadModelPolicy[TUpstreamEnvelope, TApplication]):
    """
    Base class for event-processing policies backed by a DCB application (`app`).

    Subclasses implement `policy` to return a `~eventsourcing.domain.GenericPerspective`
    (or `None`), whose triggered events are saved atomically with upstream
    `~eventsourcing.persistence.common.TrackingInfo`.
    """

    application_class: type[TApplication] | None = None

    @property
    def app(self) -> TApplication:
        """The downstream DCB application backing this policy."""
        return self.read_model

    @classmethod
    def construct(
        cls,
        env: EnvType | None = None,
        context_name: str | None = None,
    ) -> Self:
        """
        Constructs the policy together with its downstream `application_class` instance.
        """
        assert cls.application_class, "Please set 'application_class'"
        # Construct the application (has its own infrastructure factory).
        read_model = cls.application_class(
            env=env,
            context_name=context_name or cls.default_context_name,
        )
        try:
            # Construct the policy.
            policy = cls(
                read_model=read_model,
                closer=read_model.close,
            )

        except BaseException:
            read_model.close()
            raise
        else:
            # Construct the consumer.
            return policy

    def process[TUpstream: SupportsApplicationSubscriptions[Any, Any]](
        self, upstream: TUpstream
    ) -> EventProcessor[TUpstream, Self]:
        """
        Subscribes to ``upstream`` and returns a running EventProcessor.
        """
        return EventProcessor(
            upstream=upstream,
            policy=self,
            downstream=self,
            tracking_recorder=self.read_model.recorder,
            topics=self.topics,
            on_close=self.read_model.close,
        )

    def process_self(self) -> EventProcessor[TApplication, Self]:
        """
        Subscribes to this policy's own `app` and returns a running `EventProcessor`.
        """
        return self.process(upstream=self.app)

    @final
    def process_event(
        self, envelope: TUpstreamEnvelope, tracking: TrackingInfo
    ) -> None:
        """
        Calls :func:`~eventsourcing.projection.DcbReadModelPolicy.policy`
        method with the given domain event, and saves the returned
        :class:`eventsourcing.domain.GenericPerspective` along with
        :class:`~eventsourcing.persistence.common.TrackingInfo` information.
        """
        perspective = self.policy(envelope)
        # TODO: Performance: checkpoint only at intervals when perspective is None.
        self.app.repository.save(perspective, tracking=tracking)

    @abstractmethod
    def policy(
        self,
        envelope: TUpstreamEnvelope,
    ) -> GenericPerspective[TDecision] | None:
        """
        Processes an upstream event ``envelope`` and returns a
        `~eventsourcing.domain.GenericPerspective` to save, or `None`.
        """


class AggregatesReadModelPolicy[
    TUpstreamEnvelope: EnvelopeProtocol[Any],
    TDownstreamDecision,
    TApplication: GenericAggregatesApplication[Any],
](ReadModelPolicy[TUpstreamEnvelope, TApplication]):
    """
    Base class for event-processing policies backed by a stream-based aggregates
    application (`app`).

    Subclasses implement `policy` to record downstream aggregate changes onto a
    `~eventsourcing.application.ProcessingEvent` so they are persisted atomically
    with upstream `~eventsourcing.persistence.common.TrackingInfo`.
    """

    application_class: type[TApplication] | None = None

    @property
    def app(self) -> TApplication:
        """The downstream aggregates application backing this policy."""
        return self.read_model

    @classmethod
    def construct(
        cls,
        env: EnvType | None = None,
        context_name: str | None = None,
    ) -> Self:
        """
        Constructs the policy together with its downstream `application_class` instance.
        """
        assert cls.application_class, "Please set 'application_class'"
        # Construct the application (has its own infrastructure factory).
        read_model = cls.application_class(
            env=env,
            context_name=context_name or cls.default_context_name,
        )
        try:
            # Construct the policy.
            policy = cls(
                read_model=read_model,
                closer=read_model.close,
            )

        except BaseException:
            read_model.close()
            raise
        else:
            # Construct the consumer.
            return policy

    def process[TUpstream: SupportsApplicationSubscriptions[Any, Any]](
        self, upstream: TUpstream
    ) -> EventProcessor[TUpstream, Self]:
        """Subscribes to ``upstream`` and returns a running `EventProcessor`."""
        return EventProcessor(
            upstream=upstream,
            policy=self,
            downstream=self,
            tracking_recorder=self.read_model.recorder,
            topics=self.topics,
            on_close=self.read_model.close,
        )

    def process_self(self) -> EventProcessor[TApplication, Self]:
        """
        Subscribes to this policy's own `app` and returns a running `EventProcessor`.
        """
        return self.process(upstream=self.app)

    @final
    def process_event(
        self, envelope: TUpstreamEnvelope, tracking: TrackingInfo
    ) -> None:
        """
        Calls :func:`~eventsourcing.projection.AggregatesReadModelPolicy.policy`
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
        """Abstract domain event processing policy method. Must be
        implemented by event processing applications. When
        processing the given domain event, event processing
        applications must use the :func:`~ProcessingEvent.save`
        method of the given :py:class:`~ProcessingEvent` object (not the application's
        :func:`~eventsourcing.application.GenericAggregatesApplication.save`
        method) so that the new domain events will be recorded atomically
        and uniquely with tracking information about the position of the processed
        event in its application sequence.
        """


class EventProcessor[
    TUpstream: SupportsApplicationSubscriptions[Any, Any],
    TDownstream,
](ClosingContextManager):
    """
    Background worker that consumes an upstream application subscription, invokes
    an `AbstractEventProcessingPolicy` for each new event, and coordinates tracking
    waits and graceful shutdown.
    """

    def __init__(
        self,
        *,
        upstream: TUpstream,
        policy: AbstractEventProcessingPolicy[Any],
        downstream: TDownstream,
        tracking_recorder: AbstractTrackingRecorder,
        topics: Sequence[str],
        on_close: Callable[[], None] = lambda: None,
    ) -> None:
        """
        Starts the background processing thread from the last recorded tracking ID.
        """
        self.upstream = upstream
        self._policy = policy
        self.downstream = downstream
        self._has_been_stopped = threading.Event()
        self._tracking_recorder = tracking_recorder
        self._on_close = on_close
        self._unhandled_thread_error: BaseException | None = None
        self._handled_thread_error: BaseException | None = None

        # Subscribe to the upstream application.
        try:
            self._subscription = upstream.application_subscription(
                after=tracking_recorder.max_tracking_id(upstream.environment.name),
                topics=topics,
            )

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
                    "subscription": self._subscription,
                    "policy": self._policy,
                    "has_been_stopped": self._has_been_stopped,
                    "event_processor": weakref.ref(self),
                },
            )
            self._event_processing_thread.start()
        except BaseException:
            self.stop()
            try:
                if self._stop_thread.is_alive():
                    self._stop_thread.join()
            except AttributeError:
                with contextlib.suppress(AttributeError):
                    self._subscription.stop()
            self.upstream.close()
            raise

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
        subscription: AbstractApplicationSubscription[EnvelopeProtocol[Any]],
        policy: AbstractEventProcessingPolicy[Any],
        has_been_stopped: threading.Event,
        event_processor: weakref.ReferenceType[Any],
    ) -> None:
        """Iterates over the subscription and calls process_event()."""
        try:
            for envelope, tracking in subscription:
                with set_metadata(
                    policy.metadata_policy(
                        metadata={},
                        envelope=envelope,
                        tracking=tracking,
                    )
                ):
                    policy.process_event(envelope, tracking)
        except BaseException as e:
            p = event_processor()  # get reference from weakref
            if p is not None:
                p._unhandled_thread_error = e  # noqa: SLF001
            else:
                msg = "Event processor was deleted before error could be assigned:\n"
                msg += format_exc()
                warn(
                    msg,
                    RuntimeWarning,
                    stacklevel=2,
                )
        finally:
            has_been_stopped.set()

    def run_forever(self, timeout: float | None = None) -> None:
        """Blocks until timeout, or until the runner is stopped or errors. Re-raises
        any error otherwise exits normally
        """
        if self._has_been_stopped.wait(timeout=timeout):
            self._maybe_raise_unhandled_thread_error()
            raise EventProcessorStoppedError
        self.stop()
        raise TimeoutError

    def wait(self, notification_id: int | None, timeout: float = 1.0) -> None:
        """Blocks until timeout, or until the tracking recorder has recorded a tracking
        object that is greater than or equal to the given notification ID.
        """
        try:
            self._tracking_recorder.wait(
                context_name=self.upstream.environment.name,
                notification_id=notification_id,
                timeout=timeout,
                interrupt=self._has_been_stopped,
            )
        except WaitInterruptedError:
            self._maybe_raise_unhandled_thread_error()
            self._maybe_reraise_handled_thread_error()
            raise EventProcessorStoppedError from None

    def _maybe_raise_unhandled_thread_error(self) -> None:
        error = self._unhandled_thread_error
        if error is not None:
            self._handled_thread_error = error
            self._unhandled_thread_error = None
            raise error from None

    def _maybe_reraise_handled_thread_error(self) -> None:
        if self._handled_thread_error:
            raise self._handled_thread_error

    @override
    def close(self) -> None:
        """Stops the processor thread and runs the on_close cleanup callback."""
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
                except Exception:
                    self._maybe_raise_unhandled_thread_error()
                    raise
                self._maybe_raise_unhandled_thread_error()
        finally:
            self._on_close()
