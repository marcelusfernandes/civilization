"""Coordinate the graph writers attached to simulation runs."""

import threading

from ..utils.logger import get_logger
from .graph.client import ProjectGraphClient
from .local_graph_memory_updater import LocalGraphMemoryUpdater

logger = get_logger("civilization.graph_memory_manager")


class GraphMemoryManager:
    """Track each simulation graph writer until its final drain completes."""

    _updaters: dict[str, LocalGraphMemoryUpdater] = {}
    _lock = threading.Lock()

    @classmethod
    def create_updater(
        cls, simulation_id: str, graph_id: str, *, local_client: ProjectGraphClient,
    ) -> LocalGraphMemoryUpdater:
        if local_client.graph_id != graph_id:
            raise ValueError("The graph memory client does not own the requested graph")
        with cls._lock:
            if simulation_id in cls._updaters:
                raise ValueError(f"Simulation {simulation_id} already has a graph writer")
            updater = LocalGraphMemoryUpdater(local_client, simulation_id)
            updater.start()
            cls._updaters[simulation_id] = updater

            logger.info(f"Started graph memory writer for simulation {simulation_id} on graph {graph_id}")
            return updater

    @classmethod
    def get_updater(cls, simulation_id: str) -> LocalGraphMemoryUpdater | None:
        """Find the writer for a simulation."""
        with cls._lock:
            return cls._updaters.get(simulation_id)

    @classmethod
    def get_simulation_ids_for_graph(cls, graph_id: str) -> list[str]:
        """Return simulations whose updater still owns or drains this graph."""

        with cls._lock:
            return sorted(
                simulation_id
                for simulation_id, updater in cls._updaters.items()
                if updater.graph_id == graph_id
            )

    @classmethod
    def get_simulation_ids(cls) -> list[str]:
        """Return every simulation with a retained updater."""

        with cls._lock:
            return sorted(cls._updaters)

    @classmethod
    def discard_inactive_updater(cls, simulation_id: str) -> bool:
        """Release a failed writer before verified replay or graph destruction."""

        with cls._lock:
            updater = cls._updaters.get(simulation_id)
            if updater is None:
                return False
            if updater._running or updater._worker_thread.is_alive():
                return False
            cls._updaters.pop(simulation_id, None)
        logger.warning(
            "Released inactive graph updater: "
            "simulation_id=%s, graph_id=%s",
            simulation_id,
            updater.graph_id,
        )
        return True

    @classmethod
    def stop_updater(cls, simulation_id: str):
        """Drain and remove the writer for a simulation."""
        with cls._lock:
            updater = cls._updaters.get(simulation_id)
        if updater is None:
            return

        # Keep the writer registered through the drain so report and deletion
        # barriers can see failures and pending writes.
        updater.stop()
        with cls._lock:
            if cls._updaters.get(simulation_id) is updater:
                cls._updaters.pop(simulation_id, None)
        logger.info(f"Stopped graph memory writer for simulation {simulation_id}")
