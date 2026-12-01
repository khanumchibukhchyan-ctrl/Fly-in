from src.models.graph import Graph
from src.models.drone import Drone
from src.display.renderer import Renderer
from src.models.zone import Zone, ZoneType
from src.models.connection import Connection
from src.pathfinding.pathfinder import find_path


class Simulation:
    """Manages drone movement and simulation turns."""

    def __init__(self, graph: Graph) -> None:
        """Initialize the simulation."""
        self.graph = graph
        self.drones: list[Drone] = []
        self.turn = 0

    def get_start_end(self) -> tuple[str, str]:
        """Get the start and end hub names."""
        start: str | None = None
        end: str | None = None

        for zone in self.graph.zones:
            if zone.zone_type == "start_hub":
                start = zone.name
            elif zone.zone_type == "end_hub":
                end = zone.name

        if start is None or end is None:
            raise ValueError("Start or end hub not found")

        return start, end

    def initialize_drones(self) -> list[Drone]:
        """Create drones and assign their initial paths."""
        start, end = self.get_start_end()

        edge_loads: dict[tuple[str, str], int] = {}
        zone_loads: dict[str, int] = {}
        drones: list[Drone] = []

        for drone_id in range(1, self.graph.nb_drones + 1):
            path = find_path(
                self.graph,
                start,
                end,
                edge_loads=edge_loads,
                zone_loads=zone_loads
            )

            if not path:
                raise ValueError("No available path from start to end")

            print(f"Drone {drone_id}: {' -> '.join(path)}")

            drone = Drone(
                drone_id,
                start,
                path.copy()
            )
            drones.append(drone)

            for idx in range(len(path) - 1):
                z_a = path[idx]
                z_b = path[idx + 1]
                key = self.get_connection_key(z_a, z_b)
                edge_loads[key] = edge_loads.get(key, 0) + 1
                if z_b != end:
                    zone_loads[z_b] = zone_loads.get(z_b, 0) + 1

        return drones

    def get_connection_key(
        self,
        zone_a: str,
        zone_b: str
    ) -> tuple[str, str]:
        """Create a consistent connection key."""
        return (min(zone_a, zone_b), max(zone_a, zone_b))

    def get_next_zone(self, drone: Drone) -> str | None:
        """Get the drone's next destination."""
        next_index = drone.path_index + 1

        if next_index >= len(drone.path):
            return None

        return drone.path[next_index]

    def get_remaining_cost(self, drone: Drone) -> int:
        """Calculate the remaining path cost."""
        cost = 0

        for zone_name in drone.path[drone.path_index + 1:]:
            zone = self.get_zone(zone_name)

            if zone is not None:
                if zone.zone_type_enum == ZoneType.RESTRICTED:
                    cost += 2
                else:
                    cost += 1

        return cost

    def get_connection(
        self,
        zone_a: str,
        zone_b: str
    ) -> Connection | None:
        """Find the connection between two zones."""
        for connection in self.graph.connections:
            if (
                connection.zone_a == zone_a
                and connection.zone_b == zone_b
            ):
                return connection

            if (
                connection.zone_a == zone_b
                and connection.zone_b == zone_a
            ):
                return connection

        return None

    def count_zone_occupancy(
        self,
        zone_name: str
    ) -> int:
        """Count drones currently occupying a zone."""
        count = 0

        for drone in self.drones:
            if (
                drone.current_zone == zone_name
                and not drone.in_transit
            ):
                count += 1

        return count

    def count_connection_occupancy(
        self,
        zone_a: str,
        zone_b: str
    ) -> int:
        """Count drones currently using a connection."""
        count = 0

        for drone in self.drones:
            if not drone.in_transit:
                continue

            connection = drone.transit_connection

            if connection is None:
                continue

            if (
                connection == (zone_a, zone_b)
                or connection == (zone_b, zone_a)
            ):
                count += 1

        return count

    def get_zone(self, zone_name: str) -> Zone | None:
        """Find a zone by its name."""
        for zone in self.graph.zones:
            if zone.name == zone_name:
                return zone

        return None

    def get_zone_capacity(self, zone_name: str) -> int | None:
        """Get a zone's capacity."""
        zone = self.get_zone(zone_name)

        if zone is None:

            return 0

        if zone.zone_type in ("start_hub", "end_hub"):
            return None

        return zone.capacity

    def count_incoming_transit(self, zone_name: str) -> int:
        """Count drones heading toward a zone."""
        count = 0

        for drone in self.drones:
            if (
                drone.in_transit
                and drone.transit_destination == zone_name
            ):
                count += 1

        return count

    def can_enter_zone(
        self,
        zone_name: str,
        planned_departures: dict[str, int],
        planned_arrivals: dict[str, int]
    ) -> bool:
        """Check whether a drone can enter a zone."""
        capacity = self.get_zone_capacity(zone_name)

        if capacity is None:
            return True

        occupancy = self.count_zone_occupancy(zone_name)
        occupancy -= planned_departures.get(zone_name, 0)
        occupancy += planned_arrivals.get(zone_name, 0)

        return occupancy < capacity

    def can_start_restricted_transit(
        self,
        zone_name: str,
        planned_departures: dict[str, int],
        planned_future_arrivals: dict[str, int]
    ) -> bool:
        """Check whether restricted transit can start."""
        capacity = self.get_zone_capacity(zone_name)

        if capacity is None:
            return True

        occupancy = self.count_zone_occupancy(zone_name)
        occupancy -= planned_departures.get(zone_name, 0)
        occupancy += planned_future_arrivals.get(zone_name, 0)

        return occupancy < capacity

    def can_use_connection(
        self,
        zone_a: str,
        zone_b: str,
        planned_entries: dict[tuple[str, str], int],
        planned_exits: dict[tuple[str, str], int]
    ) -> bool:
        """Check whether a connection has available capacity."""
        connection = self.get_connection(zone_a, zone_b)

        if connection is None:
            return False

        key = self.get_connection_key(zone_a, zone_b)

        occupancy = self.count_connection_occupancy(
            zone_a,
            zone_b
        )
        occupancy -= planned_exits.get(key, 0)
        occupancy += planned_entries.get(key, 0)

        return occupancy < connection.capacity

    def plan_moves(self) -> list[tuple[Drone, str, str]]:
        """Plan valid drone movements for the current turn."""
        moves: list[tuple[Drone, str, str]] = []

        planned_departures: dict[str, int] = {}
        planned_arrivals: dict[str, int] = {}
        planned_entries: dict[tuple[str, str], int] = {}
        planned_exits: dict[tuple[str, str], int] = {}
        planned_future_arrivals: dict[str, int] = {}

        for drone in self.drones:
            if not drone.in_transit:
                continue

            destination = drone.transit_destination
            connection = drone.transit_connection

            if destination is None or connection is None:
                continue

            key = self.get_connection_key(*connection)

            planned_exits[key] = planned_exits.get(key, 0) + 1
            planned_arrivals[destination] = (
                planned_arrivals.get(destination, 0) + 1
            )

            moves.append((drone, destination, "arrive"))

        for drone in sorted(
            self.drones,
            key=lambda item: (
                len(item.path) - 1 - item.path_index,
                item.id
            )
        ):
            if drone.in_transit:
                continue

            next_zone = self.get_next_zone(drone)

            if next_zone is None:
                continue

            zone = self.get_zone(next_zone)

            if zone is None:
                continue

            action = "move"

            if zone.zone_type_enum == ZoneType.RESTRICTED:
                action = "transit"

                can_enter = self.can_start_restricted_transit(
                    next_zone,
                    planned_departures,
                    planned_future_arrivals
                )
            else:
                can_enter = self.can_enter_zone(
                    next_zone,
                    planned_departures,
                    planned_arrivals
                )

            if not can_enter:
                continue

            if not self.can_use_connection(
                drone.current_zone,
                next_zone,
                planned_entries,
                planned_exits
            ):
                continue

            key = self.get_connection_key(drone.current_zone, next_zone)

            planned_departures[drone.current_zone] = (
                planned_departures.get(drone.current_zone, 0) + 1
            )
            if action == "transit":
                planned_future_arrivals[next_zone] = (
                    planned_future_arrivals.get(next_zone, 0) + 1
                )
            else:
                planned_arrivals[next_zone] = (
                    planned_arrivals.get(next_zone, 0) + 1
                )
            planned_entries[key] = planned_entries.get(key, 0) + 1

            moves.append((drone, next_zone, action))

        return moves

    def apply_moves(
        self,
        moves: list[tuple[Drone, str, str]]
    ) -> None:
        """Apply the planned movements to drones."""
        for drone, destination, action in moves:

            if action == "move":
                drone.current_zone = destination
                drone.path_index += 1

            elif action == "transit":
                drone.in_transit = True
                drone.transit_destination = destination
                drone.transit_connection = (
                    drone.current_zone,
                    destination
                )
                drone.transit_remaining = 1

            elif action == "arrive":
                drone.current_zone = destination
                drone.path_index += 1
                drone.in_transit = False
                drone.transit_destination = None
                drone.transit_connection = None
                drone.transit_remaining = 0

    def get_delivered_drones(
        self,
        end_zone: str
    ) -> list[Drone]:
        """Get drones that have reached the end hub."""
        delivered = []

        for drone in self.drones:
            if (
                drone.current_zone == end_zone
                and not drone.in_transit
            ):
                delivered.append(drone)

        return delivered

    def print_turn(
        self,
        moves: list[tuple[Drone, str, str]]
    ) -> None:
        """Print drone movements for the current turn."""
        tokens: list[str] = []

        for drone, destination, action in sorted(
            moves, key=lambda item: item[0].id
        ):
            if action == "transit":
                connection = drone.transit_connection
                if connection is not None:
                    tokens.append(
                        f"D{drone.id}-{connection[0]}-{connection[1]}"
                    )
            elif action in ("move", "arrive"):
                tokens.append(f"D{drone.id}-{destination}")

        if tokens:
            print(" ".join(tokens))

    def run(self, renderer: Renderer | None = None) -> None:
        """Run the simulation until all drones are delivered."""
        _, end_zone = self.get_start_end()
        self.drones = self.initialize_drones()

        if renderer is not None:
            renderer.draw_map(self.drones, self.turn)

        while self.drones:
            self.turn += 1
            moves = self.plan_moves()

            if not moves:
                raise RuntimeError(
                    "Simulation stopped: no drones can move"
                )

            self.apply_moves(moves)
            self.print_turn(moves)

            if renderer is not None:
                renderer.draw_map(self.drones, self.turn)
            delivered = self.get_delivered_drones(end_zone)

            for drone in delivered:
                self.drones.remove(drone)