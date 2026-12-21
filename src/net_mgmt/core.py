import ipaddress
from dataclasses import dataclass, field
from typing import Generator, List, Optional, Sequence, Tuple, Union


def _merge_int_intervals(intervals: Sequence[Tuple[int, int]]) -> List[Tuple[int, int]]:
    """Sort and coalesce overlapping or adjacent inclusive integer intervals."""
    if not intervals:
        return []
    sorted_iv = sorted(intervals, key=lambda x: (x[0], x[1]))
    merged: List[Tuple[int, int]] = [sorted_iv[0]]
    for s, e in sorted_iv[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e + 1:
            if e > prev_e:
                merged[-1] = (prev_s, e)
        else:
            merged.append((s, e))
    return merged


def _subtract_int_intervals(
    base_intervals: Sequence[Tuple[int, int]],
    excluded_intervals: Sequence[Tuple[int, int]],
) -> List[Tuple[int, int]]:
    """Subtract excluded inclusive integer intervals from base intervals in O((N+M) log(N+M))."""
    base = _merge_int_intervals(base_intervals)
    if not base:
        return []
    excluded = _merge_int_intervals(excluded_intervals)
    if not excluded:
        return base

    result: List[Tuple[int, int]] = []
    ex_idx = 0
    ex_len = len(excluded)

    for bs, be in base:
        while ex_idx < ex_len and excluded[ex_idx][1] < bs:
            ex_idx += 1

        cur = bs
        scan_idx = ex_idx
        while scan_idx < ex_len and excluded[scan_idx][0] <= be:
            es, ee = excluded[scan_idx]
            if es > cur:
                result.append((cur, es - 1))
            if ee + 1 > cur:
                cur = ee + 1
            if cur > be:
                break
            scan_idx += 1

        if cur <= be:
            result.append((cur, be))

    return result


class DatabaseValidationError(ValueError):
    """An exception containing multiple validation errors across the database."""

    def __init__(self, errors: list):
        self.errors = errors
        message = "\n".join(f" - {err}" for err in errors)
        super().__init__(f"Database validation failed with {len(errors)} error(s):\n{message}")


@dataclass
class Allocation:
    ip: Optional[Union[ipaddress.IPv4Address, ipaddress.IPv6Address]] = None
    hostname: Optional[str] = None
    cidr: Optional[str] = None  # Can be CIDR or range "start-end"
    comment: Optional[str] = None
    _networks: List[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]] = field(init=False, repr=False)

    def __post_init__(self):
        self._networks = []
        if self.ip:
            if isinstance(self.ip, str):
                self.ip = ipaddress.ip_address(self.ip)
            if not self.hostname:
                raise ValueError("Hostname is mandatory for single IP allocations")
            # Create a /32 or /128 network for consistent handling
            self._networks = [ipaddress.ip_network(f"{self.ip}/{self.ip.max_prefixlen}")]

        elif self.cidr:
            if not self.comment:
                raise ValueError("Comment is mandatory for subnet/range allocations")

            definition = str(self.cidr).strip()
            if "-" in definition:
                try:
                    start_str, end_str = map(str.strip, definition.split("-"))
                    start_ip = ipaddress.ip_address(start_str)
                    end_ip = ipaddress.ip_address(end_str)
                    self._networks = list(ipaddress.summarize_address_range(start_ip, end_ip))
                except ValueError as e:
                    raise ValueError(f"Invalid range format '{definition}': {e}")
            else:
                try:
                    net = ipaddress.ip_network(definition, strict=False)
                    self._networks = [net]
                except ValueError:
                    raise ValueError(f"Invalid allocation format '{definition}'")
        else:
            raise ValueError("Allocation must have either 'ip' or 'cidr'")

    @property
    def networks(self) -> List[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]]:
        return self._networks

    @property
    def to_dict(self) -> dict:
        """Convert Allocation to a dictionary representation."""
        res = {}
        if self.ip:
            res["ip"] = str(self.ip)
            if self.hostname:
                res["hostname"] = self.hostname
            if self.comment:
                res["comment"] = self.comment
        elif self.cidr:
            res["cidr"] = self.cidr
            if self.hostname:
                res["hostname"] = self.hostname
            if self.comment:
                res["comment"] = self.comment
        return res


@dataclass
class Reservation:
    id: str
    cidr: str  # Kept name 'cidr' for compatibility, but acts as definition
    comment: str
    allocatable: bool = False
    _networks: List[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]] = field(init=False, repr=False)

    def __post_init__(self):
        self._networks = []
        definition = str(self.cidr).strip()

        if "-" in definition:
            # Handle range: "start_ip - end_ip"
            try:
                start_str, end_str = map(str.strip, definition.split("-"))
                start_ip = ipaddress.ip_address(start_str)
                end_ip = ipaddress.ip_address(end_str)
                # summarize_address_range returns an iterator
                self._networks = list(ipaddress.summarize_address_range(start_ip, end_ip))
            except ValueError as e:
                raise ValueError(f"Invalid range format '{definition}': {e}")
        else:
            # Handle single IP or CIDR
            try:
                # Try as network first (CIDR)
                net = ipaddress.ip_network(definition, strict=False)
                self._networks = [net]
            except ValueError:
                try:
                    # Try as single IP
                    addr = ipaddress.ip_address(definition)
                    # Convert single IP to /32 or /128 network
                    net = ipaddress.ip_network(f"{addr}/{addr.max_prefixlen}")
                    self._networks = [net]
                except ValueError:
                    raise ValueError(f"Invalid reservation format '{definition}'")

    @property
    def networks(self) -> List[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]]:
        return self._networks

    @property
    def num_addresses(self) -> int:
        return sum(net.num_addresses for net in self.networks)

    def overlaps(self, other: "Reservation") -> bool:
        for net1 in self.networks:
            for net2 in other.networks:
                if net1.overlaps(net2):
                    return True
        return False

    def contains_ip(self, ip: Union[ipaddress.IPv4Address, ipaddress.IPv6Address]) -> bool:
        for net in self.networks:
            if ip in net:
                return True
        return False

    def contains_network(self, other_net: Union[ipaddress.IPv4Network, ipaddress.IPv6Network]) -> bool:
        for net in self.networks:
            if other_net.subnet_of(net):
                return True
        return False

    def overlaps_network(self, other_net: Union[ipaddress.IPv4Network, ipaddress.IPv6Network]) -> bool:
        for net in self.networks:
            if net.overlaps(other_net):
                return True
        return False

    def iter_ips(self) -> Generator[Union[ipaddress.IPv4Address, ipaddress.IPv6Address], None, None]:
        for net in self.networks:
            for ip in net:
                yield ip

    @property
    def to_dict(self) -> dict:
        """Convert Reservation to a dictionary representation."""
        res = {
            "id": self.id,
            "cidr": self.cidr,
            "comment": self.comment,
        }
        if self.allocatable:
            res["allocatable"] = True
        return res


@dataclass
class StaticRoute:
    cidr: str
    gateway: Optional[str] = None

    @property
    def to_dict(self) -> dict:
        """Convert StaticRoute to a dictionary representation."""
        return {
            "cidr": self.cidr,
            "gateway": self.gateway,
        }


@dataclass
class Network:
    name: str
    cidr: Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
    vlan: Optional[int] = None
    bridge_domain: Optional[str] = None
    environment: Optional[str] = None
    epg: Optional[str] = None
    default_mtu: Optional[int] = None
    dns_nameservers: Optional[List[str]] = None
    dns_search: Optional[List[str]] = None
    timeservers: Optional[List[str]] = None
    static_routes: List[StaticRoute] = field(default_factory=list)
    zone: Optional[str] = None
    datacenter: Optional[str] = None
    routable: bool = True
    context: str = "default"
    aggregate: bool = False
    description: Optional[str] = None
    file_path: Optional[str] = None
    reservations: List[Reservation] = field(default_factory=list)
    allocations: List[Allocation] = field(default_factory=list)
    reserve_gateway: bool = True
    reserve_internal: bool = True
    reserve_internal_until: int = 6

    def __post_init__(self):
        if isinstance(self.cidr, str):
            self.cidr = ipaddress.ip_network(self.cidr, strict=False)

        # Ensure static routes are objects and validate the gateway
        parsed_routes = []
        for route in self.static_routes:
            if isinstance(route, dict):
                sr = StaticRoute(**route)
            else:
                sr = route

            if not sr.gateway:
                sr.gateway = str(self.cidr.network_address + 1)

            gw_ip = ipaddress.ip_address(sr.gateway)
            if gw_ip not in self.cidr:
                raise ValueError(
                    f"{self._error_prefix}Static route gateway {sr.gateway} is not within network {self.cidr}"
                )

            parsed_routes.append(sr)
        self.static_routes = parsed_routes

    def _get_system_reservations(self) -> List[Reservation]:
        if self.aggregate:
            return []

        sys_res = []

        # Always reserve network address
        sys_res.append(
            Reservation(
                id="sys-network",
                cidr=str(self.cidr.network_address),
                comment="network address",
                allocatable=False,
            )
        )

        # Always reserve broadcast address for IPv4
        if isinstance(self.cidr, ipaddress.IPv4Network):
            if self.cidr.broadcast_address != self.cidr.network_address:
                sys_res.append(
                    Reservation(
                        id="sys-broadcast",
                        cidr=str(self.cidr.broadcast_address),
                        comment="broadcast address",
                        allocatable=False,
                    )
                )

        first_ip = self.cidr.network_address

        if self.reserve_gateway:
            gw_ip = first_ip + 1
            if gw_ip in self.cidr:
                sys_res.append(
                    Reservation(
                        id="sys-gateway",
                        cidr=str(gw_ip),
                        comment="network internal",
                        allocatable=False,
                    )
                )

        if self.reserve_internal:
            start_int = first_ip + 2
            end_int = first_ip + self.reserve_internal_until
            if start_int in self.cidr and end_int in self.cidr:
                sys_res.append(
                    Reservation(
                        id="sys-internal",
                        cidr=f"{start_int}-{end_int}",
                        comment="network internal",
                        allocatable=False,
                    )
                )
            elif start_int in self.cidr:
                # Partial overlap with end of subnet
                offset = 2 if isinstance(self.cidr, ipaddress.IPv4Network) else 1
                last_host = self.cidr.network_address + self.cidr.num_addresses - offset
                effective_end = min(end_int, last_host)
                if start_int <= effective_end:
                    sys_res.append(
                        Reservation(
                            id="sys-internal",
                            cidr=f"{start_int}-{effective_end}",
                            comment="network internal",
                            allocatable=False,
                        )
                    )
        return sys_res

    @property
    def ip_version(self) -> int:
        """Return the IP version of this network (4 or 6)."""
        return self.cidr.version

    def get_dual_stack_peer(self, all_networks: List["Network"]) -> Optional["Network"]:
        """
        Find the corresponding dual-stack peer network (IPv4 <-> IPv6) matching
        the same EPG or Bridge Domain and context.
        """
        target_version = 6 if self.cidr.version == 4 else 4
        if self.epg:
            for net in all_networks:
                if (
                    net != self
                    and net.cidr.version == target_version
                    and net.context == self.context
                    and net.epg == self.epg
                ):
                    return net

        if self.bridge_domain:
            for net in all_networks:
                if (
                    net != self
                    and net.cidr.version == target_version
                    and net.context == self.context
                    and net.bridge_domain == self.bridge_domain
                    and net.vlan == self.vlan
                ):
                    return net

        return None

    @property
    def gateway(self) -> Optional[str]:
        """Calculate and return the default gateway of the network (first usable IP)."""
        if self.aggregate:
            return None
        return str(self.cidr.network_address + 1)

    @property
    def _error_prefix(self) -> str:
        """Construct a contextual prefix for validation error messages."""
        return f"In Network '{self.name}' (EPG: '{self.epg or 'None'}', BD: '{self.bridge_domain or 'None'}'): "

    @property
    def effective_reservations(self) -> List[Reservation]:
        return self.reservations + self._get_system_reservations()

    def get_unreserved_ranges(
        self, target_cidr: Optional[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]] = None
    ) -> List[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]]:
        """Calculate network ranges not covered by any reservation."""
        free_nets = [target_cidr if target_cidr is not None else self.cidr]
        reservations = self.effective_reservations

        for res in reservations:
            if res.id in ("sys-network", "sys-broadcast"):
                continue
            for res_net in res.networks:
                new_free_nets = []
                for free_net in free_nets:
                    if res_net.overlaps(free_net):
                        if res_net == free_net:
                            # Fully consumed
                            pass
                        elif res_net.subnet_of(free_net):
                            # res_net is strictly inside free_net
                            try:
                                new_free_nets.extend(free_net.address_exclude(res_net))
                            except ValueError:
                                # Should not happen if subnet_of check passed and strictness matches
                                pass
                        elif free_net.subnet_of(res_net):
                            # free_net is fully covered by res_net
                            pass
                        else:
                            # Should be impossible for CIDR blocks
                            pass
                    else:
                        new_free_nets.append(free_net)
                free_nets = new_free_nets

        # Filter out any single-IP boundary /32 or /128 networks (the network address or broadcast address)
        filtered_nets = []
        for net in free_nets:
            if net.num_addresses == 1:
                if net.network_address == self.cidr.network_address:
                    continue
                if isinstance(self.cidr, ipaddress.IPv4Network) and net.network_address == self.cidr.broadcast_address:
                    continue
            filtered_nets.append(net)

        return sorted(filtered_nets, key=lambda x: x.network_address)

    def get_unreserved_display_ranges(
        self, target_cidr: Optional[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]] = None
    ) -> List[str]:
        """Merge adjacent unreserved CIDR blocks into contiguous human-readable IP ranges."""
        nets = self.get_unreserved_ranges(target_cidr=target_cidr)
        if not nets:
            return []

        ranges = []
        current_start = None
        current_end = None

        for net in nets:
            net_start = net.network_address
            net_end = net.broadcast_address

            if current_start is None:
                current_start = net_start
                current_end = net_end
            else:
                if int(net_start) == int(current_end) + 1:
                    current_end = net_end
                else:
                    ranges.append((current_start, current_end))
                    current_start = net_start
                    current_end = net_end

        if current_start is not None:
            ranges.append((current_start, current_end))

        formatted = []
        for start, end in ranges:
            if start == end:
                formatted.append(f"{start}")
            else:
                formatted.append(f"{start} - {end}")

        return formatted

    def get_reservation_usage(self, reservation_id: str, cidr: Optional[str] = None):
        """Get usage statistics for a reservation."""
        if cidr is not None:
            matching_res = [
                r
                for r in self.effective_reservations
                if r.id == reservation_id and str(r.cidr).strip() == str(cidr).strip()
            ]
        else:
            matching_res = [r for r in self.effective_reservations if r.id == reservation_id]

        if not matching_res:
            return None

        alloc_obj_count = 0
        used_addresses = 0
        total = sum(r.num_addresses for r in matching_res)

        for alloc in self.allocations:
            is_in_res = False
            for alloc_net in alloc.networks:
                if any(r.contains_network(alloc_net) for r in matching_res):
                    is_in_res = True
                    used_addresses += alloc_net.num_addresses
            if is_in_res:
                alloc_obj_count += 1

        percent = (used_addresses / total * 100) if total > 0 else 0

        return {"count": alloc_obj_count, "total": total, "percent": percent}

    def query_allocations(self, prefix: str) -> List[Allocation]:
        """Query allocations by IP prefix, CIDR, hostname prefix, or comment prefix."""
        results = []
        prefix_lower = prefix.lower()

        for alloc in self.allocations:
            # Check IP/CIDR matches (as string prefix)
            if alloc.ip and str(alloc.ip).startswith(prefix):
                results.append(alloc)
                continue
            if alloc.cidr and alloc.cidr.startswith(prefix):
                results.append(alloc)
                continue

            # Check hostname/comment matches
            if alloc.hostname and alloc.hostname.lower().startswith(prefix_lower):
                results.append(alloc)
                continue
            if alloc.comment and alloc.comment.lower().startswith(prefix_lower):
                results.append(alloc)
                continue

        return results

    def get_ip_info(self, ip: Union[str, ipaddress.IPv4Address, ipaddress.IPv6Address]) -> Optional[dict]:
        """
        Retrieve detailed allocation, reservation, and hierarchy metadata for a given IP address within this network.
        """
        if isinstance(ip, str):
            target_ip = ipaddress.ip_address(ip)
        else:
            target_ip = ip

        if target_ip not in self.cidr:
            return None

        # Check allocations
        matched_alloc = None
        alloc_type = None
        for alloc in self.allocations:
            if alloc.ip and alloc.ip == target_ip:
                matched_alloc = alloc
                alloc_type = "single"
                break

        if not matched_alloc:
            for alloc in self.allocations:
                if alloc.cidr:
                    for alloc_net in alloc.networks:
                        if target_ip in alloc_net:
                            matched_alloc = alloc
                            alloc_type = "range" if "-" in str(alloc.cidr) else "subnet"
                            break
                    if matched_alloc:
                        break

        # Check reservations
        matching_reservations = [r for r in self.effective_reservations if r.contains_ip(target_ip)]
        matched_res = None
        if matching_reservations:
            custom_res = [r for r in matching_reservations if not r.id.startswith("sys-")]
            matched_res = custom_res[0] if custom_res else matching_reservations[0]

        # Determine status
        if matched_alloc is not None:
            status = "allocated"
        elif matched_res is not None:
            if matched_res.allocatable:
                status = "available"
            else:
                status = "reserved"
        else:
            status = "unreserved"

        alloc_dict = None
        if matched_alloc is not None:
            alloc_dict = matched_alloc.to_dict
            alloc_dict["type"] = alloc_type

        res_dict = None
        if matched_res is not None:
            res_dict = matched_res.to_dict

        return {
            "ip": str(target_ip),
            "network": self.name,
            "network_cidr": str(self.cidr),
            "status": status,
            "allocation": alloc_dict,
            "reservation": res_dict,
            "context": self.context,
            "vlan": self.vlan,
            "bridge_domain": self.bridge_domain,
            "environment": self.environment,
            "epg": self.epg,
            "zone": self.zone,
            "datacenter": self.datacenter,
            "gateway": self.gateway,
            "default_mtu": self.default_mtu,
            "dns_nameservers": self.dns_nameservers,
            "dns_search": self.dns_search,
            "timeservers": self.timeservers,
            "description": self.description,
            "routable": self.routable,
            "aggregate": self.aggregate,
        }

    def get_cidr_info(self, target_cidr: Union[str, ipaddress.IPv4Network, ipaddress.IPv6Network]) -> Optional[dict]:
        """Retrieve detailed CIDR subnet information within this network."""
        if isinstance(target_cidr, str):
            net = ipaddress.ip_network(target_cidr, strict=False)
        else:
            net = target_cidr

        if not (net.subnet_of(self.cidr) or net == self.cidr):
            return None

        is_exact = net == self.cidr

        # Overlapping / contained reservations
        overlapping_res = []
        for r in self.effective_reservations:
            if any(rn.overlaps(net) for rn in r.networks):
                overlapping_res.append(r.to_dict)

        # Overlapping / contained allocations
        overlapping_allocs = []
        for a in self.allocations:
            if a.ip:
                if a.ip in net:
                    d = a.to_dict
                    d["type"] = "single"
                    overlapping_allocs.append(d)
            elif a.cidr:
                if any(an.overlaps(net) for an in a.networks):
                    d = a.to_dict
                    d["type"] = "range" if "-" in str(a.cidr) else "subnet"
                    overlapping_allocs.append(d)

        # Unreserved ranges within target CIDR
        unreserved = self.get_unreserved_display_ranges(target_cidr=net)

        bcast = str(net.broadcast_address) if isinstance(net, ipaddress.IPv4Network) else None

        return {
            "cidr": str(net),
            "network": self.name,
            "network_cidr": str(self.cidr),
            "is_exact_network": is_exact,
            "num_addresses": net.num_addresses,
            "network_address": str(net.network_address),
            "broadcast_address": bcast,
            "reservations": overlapping_res,
            "allocations": overlapping_allocs,
            "unreserved_ranges": unreserved,
            "context": self.context,
            "vlan": self.vlan,
            "bridge_domain": self.bridge_domain,
            "environment": self.environment,
            "epg": self.epg,
            "zone": self.zone,
            "datacenter": self.datacenter,
            "gateway": self.gateway,
            "default_mtu": self.default_mtu,
            "dns_nameservers": self.dns_nameservers,
            "dns_search": self.dns_search,
            "timeservers": self.timeservers,
            "description": self.description,
            "routable": self.routable,
            "aggregate": self.aggregate,
        }

    def _get_alloc_ident(self, alloc: Allocation) -> str:
        parts = []
        if alloc.hostname:
            parts.append(f"hostname: '{alloc.hostname}'")
        if alloc.comment:
            parts.append(f"comment: '{alloc.comment}'")

        if parts:
            return f"{alloc.cidr or alloc.ip} ({', '.join(parts)})"
        return str(alloc.cidr or alloc.ip)

    def validate(self):
        """Validate network configuration and reservations."""
        errors = []
        if self.aggregate and self.allocations:
            errors.append(
                f"{self._error_prefix}Aggregate network cannot contain host allocations directly; "
                f"allocations must belong to sub-prefix networks assigned to EPGs."
            )
        eff_reservations = self.effective_reservations

        for reservation in eff_reservations:
            # Check if all parts of the reservation are within network CIDR
            for res_net in reservation.networks:
                if not res_net.subnet_of(self.cidr):
                    errors.append(
                        f"{self._error_prefix}"
                        f"Reservation {reservation.cidr} (part {res_net}) is not within network CIDR {self.cidr}"
                    )

        # Check for overlapping reservations
        for i in range(len(eff_reservations)):
            for j in range(i + 1, len(eff_reservations)):
                id_i = eff_reservations[i].id
                id_j = eff_reservations[j].id
                # System reservations are allowed to overlap with other reservations
                if id_i.startswith("sys-") or id_j.startswith("sys-"):
                    continue

                if eff_reservations[i].overlaps(eff_reservations[j]):
                    errors.append(
                        f"{self._error_prefix}"
                        f"Reservation '{eff_reservations[i].id}' ({eff_reservations[i].cidr}) "
                        f"overlaps with '{eff_reservations[j].id}' ({eff_reservations[j].cidr})"
                    )

        # Validate Allocations
        for alloc in self.allocations:
            for alloc_net in alloc.networks:
                if not alloc_net.subnet_of(self.cidr):
                    errors.append(f"{self._error_prefix}Allocation {alloc_net} is not within network CIDR {self.cidr}")

                # Must be in an allocatable reservation
                found_res = False
                for res in eff_reservations:
                    if res.allocatable and res.contains_network(alloc_net):
                        found_res = True
                        break
                if not found_res:
                    errors.append(
                        f"{self._error_prefix}"
                        f"Allocation {self._get_alloc_ident(alloc)} is not within any allocatable reservation"
                    )

                # Must not overlap with any non-allocatable reservation
                for res in eff_reservations:
                    if not res.allocatable:
                        for res_net in res.networks:
                            if alloc_net.overlaps(res_net):
                                errors.append(
                                    f"{self._error_prefix}"
                                    f"Allocation {self._get_alloc_ident(alloc)} overlaps with non-allocatable "
                                    f"reservation '{res.id}' ({res.cidr})"
                                )

        # Check for Duplicate Allocations (overlap check)
        for i, alloc in enumerate(self.allocations):
            for j in range(i + 1, len(self.allocations)):
                other_alloc = self.allocations[j]
                for net1 in alloc.networks:
                    for net2 in other_alloc.networks:
                        if net1.overlaps(net2):
                            errors.append(
                                f"{self._error_prefix}"
                                f"Allocation {self._get_alloc_ident(alloc)} overlaps with "
                                f"{self._get_alloc_ident(other_alloc)}"
                            )

        if errors:
            raise DatabaseValidationError(errors)

    def add_reservation(self, id: str, cidr: str, comment: str, allocatable: bool = False):
        reservation = Reservation(id=id, cidr=cidr, comment=comment, allocatable=allocatable)
        self.reservations.append(reservation)
        self.validate()
        self.save()

    def get_next_free_ip(
        self, reservation_id: Optional[str] = None
    ) -> Union[ipaddress.IPv4Address, ipaddress.IPv6Address]:
        eff_reservations = self.effective_reservations

        if reservation_id:
            matching = [r for r in eff_reservations if r.id == reservation_id]
            if not matching:
                raise ValueError(f"Reservation '{reservation_id}' not found")
            target_reservations = [r for r in matching if r.allocatable]
            if not target_reservations:
                raise ValueError(f"Reservation '{reservation_id}' is not allocatable")
        else:
            # Filter allocatable reservations
            target_reservations = [r for r in eff_reservations if r.allocatable]
            if not target_reservations:
                raise ValueError("No allocatable reservations found")

        single_allocated_ips = {alloc.ip for alloc in self.allocations if alloc.ip}
        subnet_alloc_nets = [net for alloc in self.allocations if alloc.cidr for net in alloc.networks]

        def is_allocated(candidate_ip):
            if candidate_ip in single_allocated_ips:
                return True
            for net in subnet_alloc_nets:
                if candidate_ip in net:
                    return True
            return False

        for res in target_reservations:
            for ip in res.iter_ips():
                if not is_allocated(ip):
                    # Skip if the IP falls within any non-allocatable reservation
                    is_reserved = any(not r.allocatable and r.contains_ip(ip) for r in eff_reservations)
                    if not is_reserved:
                        return ip

        raise ValueError("No free IPs available")

    def save(self):
        if self.file_path:
            from .loader import save_network_to_file

            save_network_to_file(self)

            from .db import clear_db_cache

            clear_db_cache()

    def add_allocation(self, allocation: Allocation):
        self.allocations.append(allocation)
        self.validate()
        self.save()

    def find_or_allocate_hostname(self, hostname: str, reservation_id: Optional[str] = None) -> Allocation:
        for alloc in self.allocations:
            if alloc.hostname == hostname:
                return alloc

        ip = self.get_next_free_ip(reservation_id)
        alloc = Allocation(ip=ip, hostname=hostname)
        self.allocations.append(alloc)
        self.validate()
        self.save()
        return alloc

    def _addr_from_int(self, value: int) -> Union[ipaddress.IPv4Address, ipaddress.IPv6Address]:
        if self.cidr.version == 6:
            return ipaddress.IPv6Address(value)
        return ipaddress.IPv4Address(value)

    @staticmethod
    def _alloc_bounds(alloc: Allocation) -> Tuple[int, int]:
        return (int(alloc.networks[0].network_address), int(alloc.networks[-1].broadcast_address))

    def _containing_allocatable_reservation(
        self,
        start_int: int,
        end_int: int,
        reservations: Optional[Sequence[Reservation]] = None,
        version: Optional[int] = None,
    ) -> Optional[Reservation]:
        target_ver = version if version is not None else self.cidr.version
        pool_list = reservations if reservations is not None else self.effective_reservations
        for res in pool_list:
            if not res.allocatable or not res.networks:
                continue
            if res.networks[0].version != target_ver:
                continue
            res_start = int(res.networks[0].network_address)
            res_end = int(res.networks[-1].broadcast_address)
            if res_start <= start_int and end_int <= res_end:
                return res
        return None

    def _format_merged_cidr(
        self,
        start_int: int,
        end_int: int,
        source_cidrs: Sequence[Optional[str]],
    ) -> str:
        start_ip = self._addr_from_int(start_int)
        end_ip = self._addr_from_int(end_int)
        if start_int == end_int:
            return str(start_ip)

        non_empty = [str(c).strip() for c in source_cidrs if c]
        if non_empty and all("/" in c for c in non_empty):
            summarized = list(ipaddress.summarize_address_range(start_ip, end_ip))
            if len(summarized) == 1:
                return str(summarized[0])

        return f"{start_ip}-{end_ip}"

    def compact_allocations(self, dry_run: bool = False, save: bool = True) -> List[dict]:
        """
        Compact contiguous CIDR/range allocations that share the same comment
        within the same allocatable reservation.
        Single-IP host allocations (`ip:` + `hostname:`) are never merged.
        """
        if len(self.allocations) < 2:
            return []

        eff_reservations = self.effective_reservations
        sorted_allocs = sorted(
            self.allocations,
            key=lambda a: (a.networks[0].version, int(a.networks[0].network_address)),
        )

        compacted: List[Allocation] = []
        merges: List[dict] = []

        run_allocs: List[Allocation] = []
        run_start = 0
        run_end = 0
        run_res: Optional[Reservation] = None

        def flush_run():
            nonlocal run_allocs, run_start, run_end, run_res
            if not run_allocs:
                return
            if len(run_allocs) == 1:
                compacted.append(run_allocs[0])
            else:
                comment_val = run_allocs[0].comment
                merged_cidr = self._format_merged_cidr(
                    run_start,
                    run_end,
                    [a.cidr for a in run_allocs],
                )
                hostnames = {a.hostname for a in run_allocs}
                merged_host = run_allocs[0].hostname if len(hostnames) == 1 else None
                compacted.append(
                    Allocation(
                        cidr=merged_cidr,
                        hostname=merged_host,
                        comment=comment_val,
                    )
                )
                merges.append(
                    {
                        "comment": comment_val,
                        "merged_from": [str(a.cidr) for a in run_allocs],
                        "merged_into": merged_cidr,
                        "reservation_id": run_res.id if run_res else None,
                        "removed_count": len(run_allocs) - 1,
                    }
                )
            run_allocs = []
            run_res = None

        for alloc in sorted_allocs:
            if alloc.ip is not None or not alloc.cidr:
                flush_run()
                compacted.append(alloc)
                continue

            a_ver = alloc.networks[0].version
            a_start, a_end = self._alloc_bounds(alloc)
            a_res = self._containing_allocatable_reservation(
                a_start,
                a_end,
                reservations=eff_reservations,
                version=a_ver,
            )

            if (
                run_allocs
                and run_res is not None
                and a_res is run_res
                and bool(alloc.comment)
                and alloc.comment == run_allocs[0].comment
                and a_ver == run_allocs[0].networks[0].version
                and run_end + 1 == a_start
            ):
                run_allocs.append(alloc)
                run_end = a_end
            else:
                flush_run()
                run_allocs = [alloc]
                run_start = a_start
                run_end = a_end
                run_res = a_res

        flush_run()

        if merges and not dry_run:
            previous_allocations = list(self.allocations)
            self.allocations = compacted
            try:
                self.validate()
                if save:
                    self.save()
            except Exception:
                self.allocations = previous_allocations
                raise

        return merges

    def find_or_allocate_range(
        self, comment: str, count: int, reservation_id: Optional[str] = None
    ) -> List[Allocation]:
        if count < 0:
            raise ValueError(f"Requested count must be non-negative, got {count}")

        existing = [a for a in self.allocations if a.comment == comment]
        current_count = sum(net.num_addresses for a in existing for net in a.networks)

        if current_count == count:
            return existing
        elif current_count > count:
            raise ValueError(f"More allocations found ({current_count}) for '{comment}' than requested ({count})")

        needed = count - current_count

        eff_reservations = self.effective_reservations
        if reservation_id:
            matching = [r for r in eff_reservations if r.id == reservation_id]
            if not matching:
                raise ValueError(f"Reservation '{reservation_id}' not found or not allocatable")
            target_reservations = [r for r in matching if r.allocatable]
            if not target_reservations:
                raise ValueError(f"Reservation '{reservation_id}' not found or not allocatable")
        else:
            target_reservations = [r for r in eff_reservations if r.allocatable]

        excluded_raw: List[Tuple[int, int]] = []
        for alloc in self.allocations:
            if alloc.networks and alloc.networks[0].version == self.cidr.version:
                excluded_raw.append(self._alloc_bounds(alloc))
        for res in eff_reservations:
            if not res.allocatable:
                for net in res.networks:
                    if net.version == self.cidr.version:
                        excluded_raw.append((int(net.network_address), int(net.broadcast_address)))
        excluded_intervals = _merge_int_intervals(excluded_raw)

        res_order = {id(res): idx for idx, res in enumerate(target_reservations)}
        free_list: List[dict] = []
        for res in target_reservations:
            res_base = [
                (int(net.network_address), int(net.broadcast_address))
                for net in res.networks
                if net.version == self.cidr.version
            ]
            for fs, fe in _subtract_int_intervals(res_base, excluded_intervals):
                free_list.append({"start": fs, "end": fe, "res": res})

        total_free = sum(f["end"] - f["start"] + 1 for f in free_list)
        if total_free < needed:
            raise ValueError(
                f"Not enough free IPs. Requested {count}, could only allocate {total_free} in reservations."
            )

        def consume_free(f_item: dict, take_start: int, take_end: int):
            if take_start == f_item["start"] and take_end == f_item["end"]:
                free_list.remove(f_item)
            elif take_start == f_item["start"]:
                f_item["start"] = take_end + 1
            elif take_end == f_item["end"]:
                f_item["end"] = take_start - 1
            else:
                idx = free_list.index(f_item)
                right_remainder = {"start": take_end + 1, "end": f_item["end"], "res": f_item["res"]}
                f_item["end"] = take_start - 1
                free_list.insert(idx + 1, right_remainder)

        def find_right_free(w_item: dict) -> Optional[dict]:
            target_start = w_item["end"] + 1
            for f_item in free_list:
                if f_item["res"] is w_item["res"] and f_item["start"] == target_start:
                    return f_item
            return None

        def find_left_free(w_item: dict) -> Optional[dict]:
            target_end = w_item["start"] - 1
            for f_item in free_list:
                if f_item["res"] is w_item["res"] and f_item["end"] == target_end:
                    return f_item
            return None

        target_existing_allocs: List[Allocation] = []
        working: List[dict] = []
        for alloc in existing:
            if alloc.ip is not None or not alloc.cidr:
                continue
            if alloc.networks[0].version != self.cidr.version:
                continue
            a_start, a_end = self._alloc_bounds(alloc)
            a_res = self._containing_allocatable_reservation(a_start, a_end, reservations=target_reservations)
            if a_res is not None:
                target_existing_allocs.append(alloc)
                working.append(
                    {
                        "start": a_start,
                        "end": a_end,
                        "res": a_res,
                        "sources": [alloc],
                        "modified": False,
                    }
                )

        working.sort(key=lambda w: (res_order[id(w["res"])], w["start"]))

        # 1. Fill bridge gaps between two existing ranges of the same comment when gap <= needed
        while needed > 0 and len(working) > 1:
            best_bridge = None
            for i in range(len(working) - 1):
                w1 = working[i]
                w2 = working[i + 1]
                if w1["res"] is not w2["res"]:
                    continue
                f_right = find_right_free(w1)
                if f_right is not None and f_right["end"] + 1 == w2["start"]:
                    gap_len = f_right["end"] - f_right["start"] + 1
                    if gap_len <= needed:
                        if best_bridge is None or gap_len < best_bridge[0]:
                            best_bridge = (gap_len, i, f_right)
            if best_bridge is None:
                break
            gap_len, idx, f_bridge = best_bridge
            consume_free(f_bridge, f_bridge["start"], f_bridge["end"])
            w1 = working[idx]
            w2 = working[idx + 1]
            w1["end"] = w2["end"]
            w1["sources"].extend(w2["sources"])
            w1["modified"] = True
            working.pop(idx + 1)
            needed -= gap_len

        # 2. Single existing range full fit (prefer upward, then downward, then combined around range)
        if needed > 0 and working:
            upward_candidates = []
            downward_candidates = []
            combined_candidates = []
            for idx, w_item in enumerate(working):
                f_right = find_right_free(w_item)
                f_left = find_left_free(w_item)
                r_len = (f_right["end"] - f_right["start"] + 1) if f_right else 0
                l_len = (f_left["end"] - f_left["start"] + 1) if f_left else 0
                if r_len >= needed:
                    upward_candidates.append((r_len, idx, w_item, f_right))
                if l_len >= needed:
                    downward_candidates.append((l_len, idx, w_item, f_left))
                if r_len > 0 and l_len > 0 and (r_len + l_len) >= needed:
                    combined_candidates.append((r_len + l_len, idx, w_item, f_right, f_left, r_len))

            if upward_candidates:
                upward_candidates.sort(key=lambda c: (c[0], c[1]))
                _, _, w_item, f_right = upward_candidates[0]
                take_s = f_right["start"]
                take_e = take_s + needed - 1
                consume_free(f_right, take_s, take_e)
                w_item["end"] = take_e
                w_item["modified"] = True
                needed = 0
            elif downward_candidates:
                downward_candidates.sort(key=lambda c: (c[0], c[1]))
                _, _, w_item, f_left = downward_candidates[0]
                take_e = f_left["end"]
                take_s = take_e - needed + 1
                consume_free(f_left, take_s, take_e)
                w_item["start"] = take_s
                w_item["modified"] = True
                needed = 0
            elif combined_candidates:
                combined_candidates.sort(key=lambda c: (c[0], c[1]))
                _, _, w_item, f_right, f_left, r_len = combined_candidates[0]
                consume_free(f_right, f_right["start"], f_right["end"])
                w_item["end"] = f_right["end"]
                rem = needed - r_len
                take_s = f_left["end"] - rem + 1
                consume_free(f_left, take_s, f_left["end"])
                w_item["start"] = take_s
                w_item["modified"] = True
                needed = 0

        # 3. Option A: consume partial adjacent free pockets around existing ranges before opening new blocks
        if needed > 0 and working:
            for w_item in working:
                if needed == 0:
                    break
                f_right = find_right_free(w_item)
                if f_right is not None:
                    avail = f_right["end"] - f_right["start"] + 1
                    take = min(needed, avail)
                    take_s = f_right["start"]
                    take_e = take_s + take - 1
                    consume_free(f_right, take_s, take_e)
                    w_item["end"] = take_e
                    w_item["modified"] = True
                    needed -= take

                if needed == 0:
                    break
                f_left = find_left_free(w_item)
                if f_left is not None:
                    avail = f_left["end"] - f_left["start"] + 1
                    take = min(needed, avail)
                    take_e = f_left["end"]
                    take_s = take_e - take + 1
                    consume_free(f_left, take_s, take_e)
                    w_item["start"] = take_s
                    w_item["modified"] = True
                    needed -= take

        # 4. Allocate any remaining needed IPs from standalone free intervals
        new_standalone: List[Tuple[int, int]] = []
        if needed > 0:
            single_fit = next((f for f in free_list if (f["end"] - f["start"] + 1) >= needed), None)
            if single_fit is not None:
                take_s = single_fit["start"]
                take_e = take_s + needed - 1
                consume_free(single_fit, take_s, take_e)
                new_standalone.append((take_s, take_e))
                needed = 0
            else:
                while needed > 0 and free_list:
                    largest = max(free_list, key=lambda f: f["end"] - f["start"] + 1)
                    avail = largest["end"] - largest["start"] + 1
                    take = min(needed, avail)
                    take_s = largest["start"]
                    take_e = take_s + take - 1
                    consume_free(largest, take_s, take_e)
                    new_standalone.append((take_s, take_e))
                    needed -= take

        rebuilt_target_allocs: List[Allocation] = []
        for w_item in working:
            if not w_item["modified"]:
                rebuilt_target_allocs.extend(w_item["sources"])
            else:
                merged_cidr = self._format_merged_cidr(
                    w_item["start"],
                    w_item["end"],
                    [a.cidr for a in w_item["sources"]],
                )
                hostnames = {a.hostname for a in w_item["sources"]}
                merged_host = w_item["sources"][0].hostname if len(hostnames) == 1 else None
                rebuilt_target_allocs.append(Allocation(cidr=merged_cidr, hostname=merged_host, comment=comment))

        for s_int, e_int in sorted(new_standalone):
            s_ip = self._addr_from_int(s_int)
            e_ip = self._addr_from_int(e_int)
            cidr_str = str(s_ip) if s_int == e_int else f"{s_ip}-{e_ip}"
            rebuilt_target_allocs.append(Allocation(cidr=cidr_str, comment=comment))

        replaced_ids = {id(a) for a in target_existing_allocs}
        remaining_allocs = [a for a in self.allocations if id(a) not in replaced_ids]
        previous_allocations = list(self.allocations)
        self.allocations = sorted(
            remaining_allocs + rebuilt_target_allocs,
            key=lambda a: (a.networks[0].version, int(a.networks[0].network_address)),
        )
        try:
            self.validate()
            self.save()
        except Exception:
            self.allocations = previous_allocations
            raise

        return [a for a in self.allocations if a.comment == comment]

    def delete_allocations(
        self,
        ip: Optional[str] = None,
        hostname: Optional[str] = None,
        comment: Optional[str] = None,
        cidr: Optional[str] = None,
    ) -> int:
        initial_len = len(self.allocations)
        new_allocs = []
        for alloc in self.allocations:
            match = False
            if ip and alloc.ip and str(alloc.ip) == ip:
                match = True
            elif hostname and alloc.hostname and alloc.hostname == hostname:
                match = True
            elif comment and alloc.comment and alloc.comment == comment:
                match = True
            elif cidr and alloc.cidr and alloc.cidr == cidr:
                match = True

            if not match:
                new_allocs.append(alloc)

        self.allocations = new_allocs
        deleted = initial_len - len(self.allocations)
        if deleted > 0:
            self.save()
        return deleted

    def get_subnets(self, all_networks: List["Network"]) -> List["Network"]:
        """Return all child networks that are subnets within this aggregate network."""
        if not self.aggregate:
            return []
        return [
            n
            for n in all_networks
            if n != self
            and n.cidr.version == self.cidr.version
            and n.cidr != self.cidr
            and n.cidr.subnet_of(self.cidr)
            and n.context == self.context
        ]

    def get_parent_aggregate(self, all_networks: List["Network"]) -> Optional["Network"]:
        """Return the immediate parent aggregate network for this network, if any."""
        aggregates = [
            n
            for n in all_networks
            if n != self
            and n.aggregate
            and n.cidr.version == self.cidr.version
            and n.cidr != self.cidr
            and self.cidr.subnet_of(n.cidr)
            and n.context == self.context
        ]
        if not aggregates:
            return None
        # Return the most specific aggregate (longest prefix length)
        return max(aggregates, key=lambda u: u.cidr.prefixlen)

    def get_unallocated_subnets(
        self, all_networks: List["Network"]
    ) -> List[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]]:
        """Calculate unallocated CIDR blocks within this aggregate network."""
        if not self.aggregate:
            return []
        children = self.get_subnets(all_networks)
        free_blocks = [self.cidr]
        for child in sorted(children, key=lambda c: (c.cidr.version, c.cidr.prefixlen)):
            new_free = []
            for block in free_blocks:
                if child.cidr.subnet_of(block):
                    try:
                        new_free.extend(block.address_exclude(child.cidr))
                    except ValueError:
                        pass
                else:
                    new_free.append(block)
            free_blocks = new_free
        return sorted(free_blocks, key=lambda x: (x.version, x.network_address))

    @property
    def to_dict(self) -> dict:
        """Convert Network to a dictionary representation (including nested lists)."""
        res = {
            "name": self.name,
            "cidr": str(self.cidr),
            "gateway": self.gateway,
            "vlan": self.vlan,
            "bridge_domain": self.bridge_domain,
            "environment": self.environment,
            "epg": self.epg,
            "default_mtu": self.default_mtu,
            "dns_nameservers": self.dns_nameservers,
            "dns_search": self.dns_search,
            "timeservers": self.timeservers,
            "zone": self.zone,
            "datacenter": self.datacenter,
            "routable": self.routable,
            "context": self.context,
            "aggregate": self.aggregate,
            "reserve_gateway": self.reserve_gateway,
            "reserve_internal": self.reserve_internal,
            "reserve_internal_until": self.reserve_internal_until,
        }
        if self.description:
            res["description"] = self.description
        if self.static_routes:
            res["static_routes"] = [sr.to_dict for sr in self.static_routes]
        if self.reservations:
            res["reservations"] = [r.to_dict for r in self.reservations]
        if self.allocations:
            res["allocations"] = [a.to_dict for a in self.allocations]
        return res

    def apply_reservation_template(self, template_data: dict) -> dict:
        """
        Apply a reservation template (relative CIDR offset math) to this network.
        Returns a dict of results summarizing applied, skipped, and failed reservations.
        """
        # 1. Verify required prefix length
        req_len = template_data.get("required_prefix_len") or template_data.get("required_prefix_length")
        if req_len is not None and self.cidr.prefixlen != int(req_len):
            raise ValueError(
                f"{self._error_prefix}Prefix length {self.cidr.prefixlen} "
                f"does not match template required prefix length {req_len}"
            )

        applied = []
        skipped = []
        failed = {}

        base_ip = self.cidr.network_address
        template_res = template_data.get("reservations") or []

        for tr in template_res:
            res_id = tr.get("id")
            offset_cidr = tr.get("cidr_offset") or tr.get("cidr_offest")
            comment = tr.get("comment", "")
            allocatable = tr.get("allocatable", False)

            if not res_id or not offset_cidr:
                continue

            # Parse offset and prefixlen
            try:
                if "/" in offset_cidr:
                    offset_ip, prefix_len = offset_cidr.split("/")
                else:
                    offset_ip, prefix_len = offset_cidr, str(self.cidr.max_prefixlen)
                try:
                    offset_int = int(offset_ip)
                except ValueError:
                    offset_int = int(ipaddress.ip_address(offset_ip))
            except Exception as e:
                failed[res_id] = f"Invalid cidr_offset '{offset_cidr}': {e}"
                continue

            # Calculate resolved IP and CIDR
            try:
                resolved_ip = base_ip + offset_int
                resolved_cidr_str = f"{resolved_ip}/{prefix_len}"
                resolved_cidr = ipaddress.ip_network(resolved_cidr_str, strict=False)
            except Exception as e:
                failed[res_id] = f"Could not resolve CIDR for offset '{offset_cidr}': {e}"
                continue

            # Verify that the resolved CIDR falls completely inside the parent subnet
            if not resolved_cidr.subnet_of(self.cidr):
                failed[res_id] = f"Resolved CIDR {resolved_cidr} is not within parent subnet {self.cidr}"
                continue

            # Idempotency check: see if we already have this reservation
            existing_match = False
            for r in self.reservations:
                if r.id == res_id and str(r.cidr) == str(resolved_cidr):
                    existing_match = True
                    break

            if existing_match:
                skipped.append(res_id)
                continue

            # Try to add this reservation temporarily and validate
            original_reservations = self.reservations.copy()
            try:
                self.add_reservation(
                    id=res_id,
                    cidr=str(resolved_cidr),
                    comment=comment,
                    allocatable=allocatable,
                )
                applied.append(res_id)
            except ValueError as e:
                # Validation failed, rollback
                self.reservations = original_reservations
                failed[res_id] = str(e)

        return {
            "applied": applied,
            "skipped": skipped,
            "failed": failed,
        }


def validate_network_list(networks: List[Network]):
    """Validate that routable networks and networks within the same context do not overlap."""
    errors = []

    def check_overlaps(nets: List[Network], group_name: str):
        for version in (4, 6):
            version_nets = [n for n in nets if n.cidr.version == version]
            sorted_networks = sorted(version_nets, key=lambda x: x.cidr)
            for i in range(len(sorted_networks)):
                for j in range(i + 1, len(sorted_networks)):
                    net1 = sorted_networks[i]
                    net2 = sorted_networks[j]
                    if net1.cidr.overlaps(net2.cidr):
                        # Check aggregate containment: child subnets must be strict subnets of the aggregate
                        is_child_of_1 = (
                            net1.aggregate
                            and not net2.aggregate
                            and net2.cidr != net1.cidr
                            and net2.cidr.subnet_of(net1.cidr)
                        )
                        if is_child_of_1:
                            continue

                        is_child_of_2 = (
                            net2.aggregate
                            and not net1.aggregate
                            and net1.cidr != net2.cidr
                            and net1.cidr.subnet_of(net2.cidr)
                        )
                        if is_child_of_2:
                            continue

                        if net1.aggregate and net2.aggregate:
                            # Allow nested aggregates if one is a strict subnet of another
                            nested = net1.cidr != net2.cidr and (
                                net1.cidr.subnet_of(net2.cidr) or net2.cidr.subnet_of(net1.cidr)
                            )
                            if nested:
                                continue
                        errors.append(
                            f"Network '{net1.name}' ({net1.cidr}, "
                            f"EPG: '{net1.epg or 'None'}', BD: '{net1.bridge_domain or 'None'}') "
                            f"overlaps with '{net2.name}' ({net2.cidr}, "
                            f"EPG: '{net2.epg or 'None'}', BD: '{net2.bridge_domain or 'None'}') "
                            f"in {group_name}"
                        )

    # Check for overlapping CIDRs between routable networks (they effectively share a global context)
    routable_networks = [n for n in networks if n.routable]
    check_overlaps(routable_networks, "global routable context")

    # Group networks by their context
    context_groups = {}
    for net in networks:
        context_groups.setdefault(net.context, []).append(net)

    for ctx, nets in context_groups.items():
        check_overlaps(nets, f"context '{ctx}'")

    if errors:
        raise DatabaseValidationError(errors)


def query_vlans(
    networks: List[Network],
    environment: Optional[str] = None,
    zone: Optional[str] = None,
    datacenter: Optional[str] = None,
    bridge_domain: Optional[str] = None,
    epg: Optional[str] = None,
) -> List[int]:
    """
    Retrieve unique, sorted VLAN IDs from networks matching any combination
    of Datacenter, Zone, Bridge Domain, Environment, and EPG filters.
    """
    vlans = set()
    for net in networks:
        if datacenter and (not net.datacenter or net.datacenter.lower() != datacenter.lower()):
            continue
        if zone and (not net.zone or net.zone.lower() != zone.lower()):
            continue
        if bridge_domain and (not net.bridge_domain or net.bridge_domain.lower() != bridge_domain.lower()):
            continue
        if environment and (not net.environment or net.environment.lower() != environment.lower()):
            continue
        if epg and (not net.epg or net.epg.lower() != epg.lower()):
            continue

        if net.vlan is not None:
            vlans.add(net.vlan)

    return sorted(list(vlans))


def query_networks(networks: List[Network], filters: Optional[dict] = None, **kwargs) -> List[Network]:
    """
    Query and filter networks by any attribute (including case-insensitive description substring matching).
    """
    query_params = {}
    if isinstance(filters, dict):
        query_params.update(filters)
    query_params.update(kwargs)

    if not query_params:
        return networks

    filtered = []
    for net in networks:
        match = True
        for key, val in query_params.items():
            if val is None:
                continue

            # Special case: description does case-insensitive substring matching
            if key == "description":
                if not net.description or val.lower() not in net.description.lower():
                    match = False
                    break
            elif key == "cidr":
                # Special case: cidr matches either as string or parsed ip_network object
                try:
                    search_net = ipaddress.ip_network(str(val), strict=False)
                    if net.cidr != search_net:
                        match = False
                        break
                except ValueError:
                    if str(net.cidr) != str(val):
                        match = False
                        break
            elif key == "ip":
                # Special case: check if the network CIDR contains this IP address (string or object)
                try:
                    search_ip = ipaddress.ip_address(str(val))
                    if search_ip not in net.cidr:
                        match = False
                        break
                except ValueError:
                    match = False
                    break
            elif key in ("ip_version", "version"):
                try:
                    if int(str(val).lstrip("v")) != net.cidr.version:
                        match = False
                        break
                except (ValueError, TypeError):
                    match = False
                    break
            else:
                # Standard attributes do exact case-insensitive matching (or direct matches)
                attr_val = getattr(net, key, None)
                if attr_val is None:
                    match = False
                    break

                if isinstance(attr_val, str) and isinstance(val, str):
                    if attr_val.lower() != val.lower():
                        match = False
                        break
                elif attr_val != val:
                    match = False
                    break
        if match:
            filtered.append(net)

    return filtered


def find_network_for_ip(
    ip: Union[str, ipaddress.IPv4Address, ipaddress.IPv6Address],
    networks: List[Network],
    context: Optional[str] = None,
) -> Optional[Network]:
    """Find the best matching network containing a given IP address (longest prefix match)."""
    if isinstance(ip, str):
        target_ip = ipaddress.ip_address(ip.strip())
    else:
        target_ip = ip

    candidate_nets = [n for n in networks if context is None or n.context == context]
    matching = [n for n in candidate_nets if target_ip in n.cidr]
    if not matching:
        return None

    matching.sort(key=lambda n: n.name)
    matching.sort(
        key=lambda n: (
            n.cidr.prefixlen,
            not n.aggregate,
            n.context == "default",
            n.routable,
        ),
        reverse=True,
    )
    return matching[0]


def find_networks_for_cidr(
    cidr: Union[str, ipaddress.IPv4Network, ipaddress.IPv6Network],
    networks: List[Network],
    context: Optional[str] = None,
) -> List[Network]:
    """Find all networks that contain or match the given CIDR network, sorted by longest prefix match."""
    if isinstance(cidr, str):
        target_net = ipaddress.ip_network(cidr.strip(), strict=False)
    else:
        target_net = cidr

    candidate_nets = [n for n in networks if context is None or n.context == context]
    matching = [
        n
        for n in candidate_nets
        if n.cidr.version == target_net.version and (target_net.subnet_of(n.cidr) or target_net == n.cidr)
    ]
    matching.sort(key=lambda n: n.name)
    matching.sort(
        key=lambda n: (
            n.cidr.prefixlen,
            not n.aggregate,
            n.context == "default",
            n.routable,
        ),
        reverse=True,
    )
    return matching


def lookup_ip_or_cidr(
    target: Union[str, ipaddress.IPv4Address, ipaddress.IPv6Address, ipaddress.IPv4Network, ipaddress.IPv6Network],
    networks: List[Network],
    context: Optional[str] = None,
) -> dict:
    """
    Perform a comprehensive lookup for an IP address or CIDR network across available networks.
    Returns structured details including matching network, hierarchy, status, reservations, and allocations.
    """
    target_str = str(target).strip()
    is_ip = False
    is_cidr = False
    parsed_ip = None
    parsed_net = None

    if isinstance(target, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
        is_ip = True
        parsed_ip = target
    elif isinstance(target, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
        if target.num_addresses == 1:
            is_ip = True
            parsed_ip = target.network_address
        else:
            is_cidr = True
            parsed_net = target
    else:
        # Determine from string
        if "/" not in target_str:
            try:
                parsed_ip = ipaddress.ip_address(target_str)
                is_ip = True
            except ValueError:
                pass
        else:
            try:
                net = ipaddress.ip_network(target_str, strict=False)
                if net.num_addresses == 1:
                    parsed_ip = net.network_address
                    is_ip = True
                else:
                    parsed_net = net
                    is_cidr = True
            except ValueError:
                pass

        if not is_ip and not is_cidr:
            try:
                parsed_ip = ipaddress.ip_address(target_str)
                is_ip = True
            except ValueError:
                try:
                    parsed_net = ipaddress.ip_network(target_str, strict=False)
                    is_cidr = True
                except ValueError:
                    raise ValueError(f"'{target}' is neither a valid IP address nor a valid CIDR network.")

    if is_ip:
        candidate_nets = [n for n in networks if context is None or n.context == context]
        matching_nets = [n for n in candidate_nets if parsed_ip in n.cidr]
        matching_nets.sort(key=lambda n: n.name)
        matching_nets.sort(
            key=lambda n: (
                n.cidr.prefixlen,
                not n.aggregate,
                n.context == "default",
                n.routable,
            ),
            reverse=True,
        )

        matches = []
        for net in matching_nets:
            info = net.get_ip_info(parsed_ip)
            if info:
                parent = net.get_parent_aggregate(networks)
                info["parent_aggregate"] = f"{parent.name} ({parent.cidr})" if parent else None
                matches.append(info)

        return {
            "target": str(parsed_ip),
            "target_type": "ip",
            "matches": matches,
        }

    # is_cidr
    candidate_nets = [n for n in networks if context is None or n.context == context]
    containing_nets = [
        n
        for n in candidate_nets
        if n.cidr.version == parsed_net.version and (parsed_net.subnet_of(n.cidr) or parsed_net == n.cidr)
    ]
    containing_nets.sort(key=lambda n: n.name)
    containing_nets.sort(
        key=lambda n: (
            n.cidr.prefixlen,
            not n.aggregate,
            n.context == "default",
            n.routable,
        ),
        reverse=True,
    )

    if containing_nets:
        is_exact = parsed_net == containing_nets[0].cidr
        matches = []
        for net in containing_nets:
            info = net.get_cidr_info(parsed_net)
            if info:
                parent = net.get_parent_aggregate(networks)
                info["parent_aggregate"] = f"{parent.name} ({parent.cidr})" if parent else None
                if net.aggregate:
                    subnets = net.get_subnets(networks)
                    info["subnets"] = [s.to_dict for s in sorted(subnets, key=lambda s: (s.cidr.version, s.cidr))]
                    info["unallocated_subnets"] = [str(b) for b in net.get_unallocated_subnets(networks)]
                matches.append(info)

        return {
            "target": str(parsed_net),
            "target_type": "cidr",
            "match_type": "exact" if is_exact else "subnet",
            "matches": matches,
        }

    # Check if target CIDR is a supernet containing networks
    contained = [n for n in candidate_nets if n.cidr.version == parsed_net.version and n.cidr.subnet_of(parsed_net)]
    if contained:
        contained_sorted = sorted(contained, key=lambda n: (n.context, n.cidr.version, n.cidr))
        return {
            "target": str(parsed_net),
            "target_type": "cidr",
            "match_type": "supernet",
            "total_addresses": parsed_net.num_addresses,
            "contained_networks": [n.to_dict for n in contained_sorted],
            "matches": [],
        }

    return {
        "target": str(parsed_net),
        "target_type": "cidr",
        "match_type": "none",
        "matches": [],
    }


# Alias for lookup_ip_or_cidr
lookup_target = lookup_ip_or_cidr
