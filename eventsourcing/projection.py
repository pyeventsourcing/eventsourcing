from __future__ import annotations

import contextlib
import threading
import typing
import weakref
from abc import ABC, abstractmethod
from contextlib import contextmanager
from traceback import format_exc
from typing import TYPE_CHECKING, Any, ClassVar, Self, final, override
from warnings import warn

from eventsourcing.application import (
    AbstractApplicationSubscription,
    AggregatesApplication,
    DcbApplication,
    ProcessingEvent,
    SupportsApplicationSubscriptions,
)
from eventsourcing.domain import Perspective, StreamEvent
from eventsourcing.errors import WaitInterruptedError
from eventsourcing.metadata import put_metadata_in_context
from eventsourcing.persistence.common import ClosingContextManager
from eventsourcing.persistence.streams import InfrastructureFactory, ProcessRecorder
from eventsourcing.types import EventEnvelopeProtocol
from eventsourcing.utils import Environment, EnvType

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from eventsourcing.persistence.common import (
        Tracking,
        TrackingRecorder,
    )


class EventProcessingPolicy[TUpstreamEnvelope: EventEnvelopeProtocol[Any]](
    ClosingContextManager, ABC
):
    topics: ClassVar[Sequence[str]] = ()
    """
    Event topics, used to filter events in database when subscribing to an application.
    """

    @abstractmethod
    def process_event(self, envelope: TUpstreamEnvelope, tracking: Tracking) -> None:
        """Process a domain event and track it."""

    @contextmanager
    def metadata(
        self, envelope: TUpstreamEnvelope, tracking: Tracking
    ) -> typing.Generator[None]:
        with put_metadata_in_context(self.metadata_policy({}, envelope, tracking)):
            yield

    def metadata_policy(
        self,
        metadata: dict[str, str],
        envelope: TUpstreamEnvelope,
        tracking: Tracking,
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


class ReadModelPolicy[TEvent: EventEnvelopeProtocol[Any], TReadModel](
    EventProcessingPolicy[TEvent], ABC
):
    read_model_name: ClassVar[str] = ""
    """
    Name of policy, used to pick prefixed environment
    variables and in some cases define database table names.
    """

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "read_model_name" not in cls.__dict__:
            cls.read_model_name = cls.__name__

    def __init__(
        self,
        read_model: TReadModel,
        closer: Callable[[], None] | None = None,
    ):
        """Initialises the read_model property."""
        self._read_model = read_model
        self._closer = closer

    def close(self) -> None:
        if self._closer:
            self._closer()

    @property
    def read_model(self) -> TReadModel:
        """Materialised view of an event-sourced application."""
        return self._read_model


class TrackingReadModelPolicy[
    TEvent: EventEnvelopeProtocol[Any], TReadModel: TrackingRecorder
](ReadModelPolicy[TEvent, TReadModel], ABC):
    @classmethod
    def construct(
        cls,
        read_model_class: type[TReadModel],
        env: EnvType | None = None,
        name: str = "",
    ) -> Self:
        # Construct an infrastructure factory for constructing the read model.
        factory = InfrastructureFactory[TReadModel].construct(
            environment=Environment.with_os_environ(
                name=name or cls.read_model_name,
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
        """Constructs application from given application class with given environment.
        Also constructs a materialised view from given class using an infrastructure
        factory constructed with an environment named after the policy. Also
        constructs a policy with the constructed materialised view object.
        Starts a subscription to application and, in a separate event-processing
        thread, calls policy's process_event() method for each event and tracking
        object pair received from the subscription.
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


class DcbReadModelPolicy[TDecision, TApplication: DcbApplication[Any]](
    ReadModelPolicy[EventEnvelopeProtocol[Any], TApplication]
):
    application_class: type[TApplication] | None = None

    @property
    def app(self) -> TApplication:
        return self.read_model

    @classmethod
    def construct(
        cls,
        env: EnvType | None = None,
        context_name: str = "",
    ) -> Self:
        assert cls.application_class, "Please set 'application_class'"
        # Construct the application (has its own infrastructure factory).
        read_model = cls.application_class(
            env=env,
            context_name=context_name or cls.read_model_name,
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
        return EventProcessor(
            upstream=upstream,
            policy=self,
            downstream=self,
            tracking_recorder=self.read_model.recorder,
            topics=self.topics,
            on_close=self.read_model.close,
        )

    def process_self(self) -> EventProcessor[TApplication, Self]:
        return self.process(upstream=self.app)

    @final
    def process_event(
        self, envelope: EventEnvelopeProtocol[Any], tracking: Tracking
    ) -> None:
        """
        Calls :func:`~eventsourcing.projection.DcbReadModelPolicy.policy`
        method with the given domain event, and saves the returned
        :class:`eventsourcing.domain.Perspective` along with
        :class:`~eventsourcing.persistence.common.Tracking` information.
        """
        perspective = self.policy(envelope)
        # TODO: Performance: checkpoint only at intervals when perspective is None.
        self.app.repository.save(perspective, tracking=tracking)

    @abstractmethod
    def policy(
        self,
        envelope: EventEnvelopeProtocol[Any],
    ) -> Perspective[TDecision] | None:
        """Abstract domain event processing policy method.

        A policy() method must implemented by subclasses, and return either
        a :class:`eventsourcing.domain.Perspective` or `None`.
        """


class AggregatesReadModelPolicy[
    TDecision, TApplication: AggregatesApplication[Any, Any]
](ReadModelPolicy[EventEnvelopeProtocol[Any], TApplication]):
    application_class: type[TApplication] | None = None

    @property
    def app(self) -> TApplication:
        return self.read_model

    @classmethod
    def construct(
        cls,
        env: EnvType | None = None,
        context_name: str = "",
    ) -> Self:
        assert cls.application_class, "Please set 'application_class'"
        # Construct the application (has its own infrastructure factory).
        read_model = cls.application_class(
            env=env,
            context_name=context_name or cls.read_model_name,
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
        return EventProcessor(
            upstream=upstream,
            policy=self,
            downstream=self,
            tracking_recorder=self.read_model.recorder,
            topics=self.topics,
            on_close=self.read_model.close,
        )

    def process_self(self) -> EventProcessor[TApplication, Self]:
        return self.process(upstream=self.app)

    @override
    def process_event(
        self, envelope: EventEnvelopeProtocol[Any], tracking: Tracking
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
        :py:func:`~eventsourcing.application.AggregatesApplication.save`.
        """
        processing_event = ProcessingEvent[TDecision](tracking=tracking)
        self.policy(envelope, processing_event)
        # TODO: Performance: checkpoint only at intervals when perspective is None.
        self.app.save(processing_event=processing_event)

    @abstractmethod
    def policy(
        self,
        envelope: EventEnvelopeProtocol[Any],
        processing_event: ProcessingEvent[TDecision],
    ) -> None:
        """Abstract domain event processing policy method. Must be
        implemented by event processing applications. When
        processing the given domain event, event processing
        applications must use the :func:`~ProcessingEvent.collect_events`
        method of the given :py:class:`~ProcessingEvent` object (not
        the application's :func:`~eventsourcing.application.AggregatesApplication.save`
        method) so that the new domain events will be recorded atomically
        and uniquely with tracking information about the position of the processed
        event in its application sequence.
        """


class AggregatesApplicationPolicy[TUpstreamDecision, TDownstreamDecision](
    AggregatesApplication[ProcessRecorder, TDownstreamDecision],
    EventProcessingPolicy[StreamEvent[TUpstreamDecision]],
):
    """Extends the :py:class:`~eventsourcing.application.AggregatesApplication` class
    by using a process recorder as its application recorder, and by
    processing domain events through a :py:func:`policy` method.
    """

    def __init__(self, *, env: EnvType | None = None, context_name: str | None = None):
        super().__init__(env=env, context_name=context_name)
        self.processing_lock = threading.Lock()

    @override
    def construct_recorder(self) -> ProcessRecorder:
        """Constructs and returns a :class:`~eventsourcing.persistence.ProcessRecorder`
        for the application to use as its application recorder.
        """
        return self.factory.process_recorder()

    @override
    def process_event(
        self, envelope: StreamEvent[TUpstreamDecision], tracking: Tracking
    ) -> None:
        """
        Calls :func:`~eventsourcing.projection.AggregatesApplicationPolicy.policy`
        method with the given domain event and a new
        :class:`~eventsourcing.application.ProcessingEvent`
        constructed with the given tracking object.

        The policy method should collect any new aggregate events on the
        process event object.

        After the policy method returns, the processing event object
        will be recorded by calling
        :py:func:`~eventsourcing.application.AggregatesApplication._record`,
        which then returns list of :py:class:`~eventsourcing.persistence.Recording`.

        After calling :func:`~eventsourcing.application.Application._take_snapshots`,
        the notification_id is passed in a call to
        :py:func:`~eventsourcing.application.Application._notify`.
        """
        processing_event = ProcessingEvent[TDownstreamDecision](tracking=tracking)
        self.policy(envelope, processing_event)
        # TODO: Performance: checkpoint only at intervals when perspective is None.
        notification_id = self._record(processing_event)
        self._take_snapshots(processing_event)
        self._notify(notification_id)

    @abstractmethod
    def policy(
        self,
        envelope: StreamEvent[TUpstreamDecision],
        processing_event: ProcessingEvent[TDownstreamDecision],
    ) -> None:
        """Abstract domain event processing policy method. Must be
        implemented by event processing applications. When
        processing the given domain event, event processing
        applications must use the :func:`~ProcessingEvent.collect_events`
        method of the given :py:class:`~ProcessingEvent` object (not
        the application's :func:`~eventsourcing.application.Application.save`
        method) so that the new domain events will be recorded atomically
        and uniquely with tracking information about the position of the processed
        event in its application sequence.
        """


class EventProcessor[
    TUpstream: SupportsApplicationSubscriptions[Any, Any],
    TDownstream,
](ClosingContextManager):
    def __init__(
        self,
        *,
        upstream: TUpstream,
        policy: EventProcessingPolicy[Any],
        downstream: TDownstream,
        tracking_recorder: TrackingRecorder,
        topics: Sequence[str],
        on_close: Callable[[], None] = lambda: None,
    ) -> None:
        self.upstream = upstream
        self._policy = policy
        self.downstream = downstream
        self._is_interrupted = threading.Event()
        self._has_called_stop = False
        self._tracking_recorder = tracking_recorder
        self._on_close = on_close
        self._unhandled_thread_error: BaseException | None = None
        self._handled_thread_error: BaseException | None = None

        # Subscribe to the upstream application.
        try:
            self._subscription = upstream.application_subscription(
                gt=tracking_recorder.max_tracking_id(upstream.environment.name),
                topics=topics,
            )

            # Start a thread to stop the subscription when the runner is interrupted.
            self._stop_thread = threading.Thread(
                target=self._stop_subscription_when_stopping,
                kwargs={
                    "subscription": self._subscription,
                    "is_stopping": self._is_interrupted,
                },
            )
            self._stop_thread.start()

            # Start a thread to iterate over the subscription.
            self._event_processing_thread = threading.Thread(
                target=self._event_processing_loop,
                kwargs={
                    "subscription": self._subscription,
                    "policy": self._policy,
                    "is_stopping": self._is_interrupted,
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
    def is_interrupted(self) -> threading.Event:
        return self._is_interrupted

    def stop(self) -> None:
        """Sets the "interrupted" event."""
        self._has_called_stop = True
        self._is_interrupted.set()

    @staticmethod
    def _stop_subscription_when_stopping(
        subscription: AbstractApplicationSubscription[Any],
        is_stopping: threading.Event,
    ) -> None:
        """Stops the application subscription, which
        will stop the event-processing thread.
        """
        try:
            is_stopping.wait()
        finally:
            is_stopping.set()
            subscription.stop()

    @staticmethod
    def _event_processing_loop(
        subscription: AbstractApplicationSubscription[EventEnvelopeProtocol[Any]],
        policy: EventProcessingPolicy[Any],
        is_stopping: threading.Event,
        event_processor: weakref.ReferenceType[Any],
    ) -> None:
        """Iterates over the subscription and calls process_event()."""
        try:
            for envelope, tracking in subscription:
                with policy.metadata(envelope=envelope, tracking=tracking):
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
            is_stopping.set()

    def run_forever(self, timeout: float | None = None) -> None:
        """Blocks until timeout, or until the runner is stopped or errors. Re-raises
        any error otherwise exits normally
        """
        if self._is_interrupted.wait(timeout=timeout):
            self._maybe_raise_unhandled_thread_error()

    def wait(self, notification_id: int | None, timeout: float = 1.0) -> None:
        """Blocks until timeout, or until the materialised view has recorded a tracking
        object that is greater than or equal to the given notification ID.
        """
        try:
            self._tracking_recorder.wait(
                context_name=self.upstream.environment.name,
                notification_id=notification_id,
                timeout=timeout,
                interrupt=self._is_interrupted,
            )
        except WaitInterruptedError:
            self._maybe_raise_unhandled_thread_error()
            self._maybe_reraise_handled_thread_error()
            if self._has_called_stop:
                return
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

    @override
    def close(self) -> None:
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
