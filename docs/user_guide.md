# User Guide & API Reference

This document describes how to use the `net-mgmt` Click Command Line Interface (CLI), the programmatic Python API, and Jinja2 custom filters.

---

## 1. Click CLI Reference

The CLI main entrypoint is `net-mgmt`. You can configure the directory containing your networks by setting the `NET_MGMT_PATH` environment variable.

### General Options
- `--path`: Override the path to the networks directory (defaults to `networks`).

### Shell Completion
Since `net-mgmt` is built using the standard Python Click library, it natively supports complete tab-completion for all commands, options, and directories out-of-the-box.

You can print the shell completion script directly using the `completion` command:

#### For Bash
Add this to your `~/.bashrc` or `~/.bash_profile`:
```bash
eval "$(net-mgmt completion bash)"
```
*(or simply: `eval "$(net-mgmt completion)"`)*

#### For Zsh
Add this to your `~/.zshrc`:
```zsh
eval "$(net-mgmt completion zsh)"
```

#### For Fish
Add this to your `~/.config/fish/config.fish`:
```fish
net-mgmt completion fish | source
```

*(Alternatively, Click's native environment variables like `eval "$(_NET_MGMT_COMPLETE=bash_source net-mgmt)"` are also supported).*

Restart your terminal or run `source ~/.bashrc` to instantly activate auto-completion!

---

### Command: `list`
Lists all networks or entities at a given hierarchical level (`networks`, `bridge-domains`, `datacenters`, `zones`, `environments`, or `epgs`), displaying their core attributes in a clean terminal table. Features coordinate filters, column wrap configuration, and multiple output format filters.

#### Arguments & Aliases
* `LEVEL` *(Required)*: The hierarchical level to list. Acceptable levels and their abbreviations/aliases are:
  - **`networks`** (aliases: `network`, `nets`, `net`)
  - **`bridge-domains`** (aliases: `bridge-domain`, `bridgedomains`, `bridgedomain`, `bds`, `bd`)
  - **`datacenters`** (aliases: `datacenter`, `dcs`, `dc`)
  - **`zones`** (alias: `zone`)
  - **`environments`** (aliases: `environment`, `envs`, `env`)
  - **`epgs`** (alias: `epg`)

#### Options
* `--no-wrap`: Disables column text wrapping and truncation, forcing each entity row to output as a single, fully expanded line (perfect for piping/scripting or displaying long names). Note: This no-wrap behavior is automatically enabled when output is piped or redirected (not a TTY) to make command-line manipulation (such as grep) seamless.
* `--format`, `-f`: Output format filter (`table`, `csv`, or `json`). Defaults to `table`.
* `--ip-version`: Filter networks by IP version (`4`, `6`, `v4`, or `v6`).
* `--sort-by`, `--sort`: Comma-separated list of fields to sort the output by (e.g. `networks --sort-by datacenter,zone,vlan`). If omitted, output is sorted by default hierarchical cascades.

```bash
# List all networks in tabular format (default hierarchical sort)
net-mgmt list networks

# List all networks sorted by VLAN and CIDR (numerical sorting automatically supported)
net-mgmt list networks --sort-by vlan,cidr

# List all bridge domains sorted by zone and datacenter
net-mgmt list bridge-domains --sort-by zone,datacenter

# List datacenters using abbreviation 'dc'
net-mgmt list dc

# List networks formatted as standard structured JSON
net-mgmt list networks --format json

# List networks formatted as CSV
net-mgmt list networks -f csv

# List only IPv6 networks
net-mgmt list networks --ip-version 6

# List only IPv4 networks
net-mgmt list networks --ip-version 4
```

---

### Command: `show`
Displays full structured details for a specific network or hierarchical entity (metadata fields, timeservers, static routes, reservations, allocations, and statistics). Supports structured format exports.

#### Arguments & Aliases
* `LEVEL` *(Required)*: The hierarchical level of the entity to show. Same abbreviations/aliases as `list` command are accepted, plus `ip` and `cidr` for target lookups.
* `NAME` *(Required)*: The name of the specific entity to show.

#### Options
* `--context`, `-c`: Optional network context filter.
* `--format`, `-f`: Output format filter (`table`, `csv`, or `json`). Defaults to `table`.
```bash
# Show detailed tables of a network
net-mgmt show networks backend_net

# Show datacenter properties (using 'dc' abbreviation)
net-mgmt show dc DC_Frankfurt

# Show network properties as detailed, structured JSON
net-mgmt show networks backend_net --format json

# Show network allocations and pools as standard CSV rows
net-mgmt show networks backend_net -f csv
```

---

### Command: `lookup`
Inspects an IP address or CIDR network and displays rich metadata about the network it belongs to, its allocation status, and its containing reservations.

#### Arguments
* `TARGET` *(Required)*: The IPv4/IPv6 address (e.g. `10.0.1.15`, `2001:db8::1`) or CIDR network/subnet (e.g. `10.0.1.0/24`, `10.0.1.16/28`) to look up.

#### Options
* `--context`, `-c`: Filter the lookup to a specific network context (useful when different isolated contexts define overlapping CIDR spaces).
* `--format`, `-f`: Output format filter (`table`, `csv`, or `json`). Defaults to `table`.
* `--path`: Override the path to the networks directory (defaults to `networks` or `$NET_MGMT_PATH`).

#### Lookup Behavior
* **IP Address Target**:
  - Discovers the matching network (using longest prefix match, preferring child subnets over aggregate supernets).
  - Displays network metadata (Name, CIDR, Context, VLAN, Environment, Datacenter, Zone, Bridge Domain, EPG, Gateway, MTU, DNS, Timeservers, Description, and Parent Aggregate).
  - Determines status:
    - **`Allocated`**: Displays matching hostname, comment, and allocation type (single IP, range, or subnet).
    - **`Available`**: When the IP falls within an allocatable reservation pool and is currently unassigned.
    - **`Reserved`**: When the IP belongs to a non-allocatable reservation (such as static infrastructure or system gateway/internal reservations).
    - **`Unreserved / Free`**: When the IP is completely unreserved and unallocated within the network prefix.
* **CIDR Subnet / Network Target**:
  - **Exact Match**: When the CIDR matches an existing network, full network details, child subnets, reservations, allocations, and unreserved blocks are displayed.
  - **Subnet Match**: When the CIDR is a subnet of an existing network, displays the parent network, total address count, overlapping reservations, contained allocations, and free blocks within that subnet.
  - **Supernet Match**: When the CIDR encompasses multiple defined networks, displays all contained networks and total capacity.

```bash
# Lookup an IP address in table format
net-mgmt lookup 10.100.1.55

# Lookup an IP address formatted as structured JSON
net-mgmt lookup 10.100.1.55 --format json

# Lookup an IP address filtered by a specific context
net-mgmt lookup 10.100.1.55 --context dmz

# Lookup a subnet CIDR within a larger network
net-mgmt lookup 10.100.1.16/28

# Lookup a supernet CIDR encompassing multiple networks
net-mgmt lookup 10.0.0.0/8

# Equivalent show invocation
net-mgmt show ip 10.100.1.55
net-mgmt show cidr 10.100.1.0/24

---

### Command: `get-vlans`
Queries and lists unique, sorted VLAN IDs matching any combination of hierarchical filters (Datacenter, Zone, Bridge Domain, Environment, and EPG).
```bash
# Query all production VLANs in DC_Frankfurt
net-mgmt get-vlans --environment production --datacenter DC_Frankfurt

# Query dev VLANs in zone Trusted
net-mgmt get-vlans --environment dev --zone Trusted
```

---

### Command: `apply-template`
Applies a relative reservation template (YAML file containing offsets and required prefix lengths) to matching networks. It performs dynamic relative base-IP math to carve up networks, supports safe idempotency, and runs partial transactional rollbacks on individual pool validation conflicts.
* If `--network` is specified, it applies to that specific network.
* If `--network` is omitted, it automatically scans the entire database, matches all networks whose prefix length matches the template's required prefix, and applies the template to all of them!

```bash
# Apply a relative template to a specific network
net-mgmt apply-template --template templates/web-tier-22.yaml --network backend_net

# Apply a template globally to all matching /22 networks in the database
net-mgmt apply-template --template templates/web-tier-22.yaml
```

#### Relative Reservation Template Structure
A reservation template is a standard YAML file defining relative IP offset subnets. Because it uses relative offsets, the same template file can be cleanly applied to multiple networks across different base IP subnets:

```yaml
required_prefix_length: 25   # Apply only to networks matching prefix len /25 (alias: required_prefix_len)
reservations:
  - id: hosts
    cidr_offset: "0.0.0.0/27"   # CIDR offset relative to network base address
    comment: "Usable IP pool for client hosts"
    allocatable: true
  - id: tests
    cidr_offset: "0.0.0.64/27"  # Offset 64, size /27 (covers .64 to .95 of network)
    comment: "Reserved IP pool for test benches"
    allocatable: false
```

---

### Command: `edit`
Launches the interactive text editor defined in your shell env variable `$EDITOR` (falling back to `vi` or `nano`) to instantly open and edit any database entity YAML file (networks, epgs, datacenters, zones, bridge domains, environments).
- Automatically handles singular or plural entity type normalization (`network` ➔ `networks`).
- Automatically handles hyphen or underscore normalization (`bridge-domain` ➔ `bridge_domains`).
- In legacy flat databases, recursively walks subdirectories to find network files.
- Automatically scaffolds parent subdirectory directories if you are creating or editing a new file.

```bash
# Edit an EPG file inside your relational database
net-mgmt edit epg EPG_App

# Edit a network file inside your legacy or relational database
net-mgmt edit network example_net

# Edit a bridge domain file inside your relational database
net-mgmt edit bridge-domain BD_Prod
```

---

### Command: `compact`
Compacts contiguous CIDR/range allocations that share the same `comment` within the same allocatable reservation into a single allocation entry, without changing any allocated IP addresses.
- **Safe Feasibility Rules**:
  - Only range/subnet (`cidr:`) allocations with identical `comment` values are merged; single-IP host allocations (`ip:` + `hostname:`) are never converted into ranges.
  - Ranges must be strictly contiguous (`int(prev_end) + 1 == int(next_start)`) and reside within the same `allocatable: true` reservation so validation and per-reservation usage remain exact.
  - If merged `cidr:` entries carry differing legacy `hostname` attributes, `hostname` is cleared on the merged range; identical `hostname` values are preserved.
- **Options**:
  - `--network`, `-n`: Restrict compaction to a single named network (compacts all networks when omitted).
  - `--dry-run`: Preview all compactable range groups without modifying files on disk.
  - `--path`: Override the path to the networks directory.

```bash
# Preview compactable ranges across all networks without modifying files
net-mgmt compact --dry-run

# Compact a single network
net-mgmt compact --network backend_net

# Compact all networks in the database
net-mgmt compact
```

---

### Command: `format`
Standardizes, orders, and formats all keys, reservations, and allocations across every YAML database file in your repository.
- **Safety Validation Constraint**: To prevent formatting errors on an unstable or misconfigured repository, the format command **will only run if the entire database is 100% valid and passes all relational integrity/overlap checks.**
- **Key Ordering**: All keys are sorted symmetrically. Network files always start with `cidr`, followed by `description`, `epg`, `environment` (if present), other standard metadata fields in strict alphabetical order, and lastly `reservations` and `allocations`. Other relational files automatically adapt (starting with `description`, then `environment`, then alphabetical keys).
- **Symmetrical IP Sorting**:
  - `reservations` are sorted mathematically based on their starting IP address (from the beginning of the subnet block to the end).
  - `allocations` are sorted mathematically by their starting IP address.
- **Optional Compaction (`--compact`)**: When `--compact` is passed, contiguous identical range allocations are compacted before formatting (default `net-mgmt format` does not compact).
- **Comment Preservation**: Built using `ruamel.yaml` in round-trip mode, fully preserving all line-level and inline/end-of-line comments.
- **Strict Idempotency**: Automatically skips writing to disk if the file is already formatted, preventing unnecessary git edits or file modification times (`mtime`) cache invalidations.

```bash
# Format and order all YAML files inside your networks database
net-mgmt format

# Compact contiguous same-name range allocations and format all files
net-mgmt format --compact
```

---

### Command: `generate-markdown`
Renders the complete networks database into an output directory using decoupled, pluggable Jinja2 templates:
- Generates a central `README.md` index file containing a sleek, hierarchical nested bullet list representing your network topology.
- Generates dedicated relational subfolders (`datacenters/`, `zones/`, `environments/`, `bridge_domains/`, `epgs/`, and `networks/`) containing highly navigated cross-linked detail pages for every logical and physical entity.
- Fully supports custom HTML/Markdown Jinja2 template overrides.

```bash
# Render relational documentation inside /generated-docs directory using default templates
net-mgmt generate-markdown --output generated-docs

# Render documentation with a custom template overrides directory
net-mgmt generate-markdown --output generated-docs --templates my_templates/
```

#### Custom Template Overrides
The report engine looks for specific file names inside your templates directory and automatically falls back to standard defaults for any omitted ones:
- `index.md`: Renders the index `README.md` page (receives `tree` dict of nested subnets and `unassigned_networks` list).
- `datacenter.md`: Renders `datacenters/<dc_name>.md` pages (receives `name`, `properties`, and list of associated `networks`).
- `zone.md`: Renders `zones/<zone_name>.md` pages (receives `name`, `properties`, and list of associated `networks`).
- `environment.md`: Renders `environments/<env_name>.md` pages (receives `name`, `properties`, and list of associated `networks`).
- `bridge_domain.md`: Renders `bridge_domains/<bd_name>.md` pages (receives `name`, `properties`, and list of associated `networks`).
- `epg.md`: Renders `epgs/<epg_name>.md` pages (receives `name`, `properties`, and list of associated `networks`).
- `network.md`: Renders `networks/<net_name>.md` pages (receives `network` object).

---

### Command: `validate`
Runs a comprehensive relational integrity, CIDR overlap, and metadata constraint check over the entire networks database repository.
* `--format`: Automatically formats, standardizes, and orders all keys, reservations, and allocations across all database files **if and only if** the entire database successfully validates!
* `--compact`: Compacts contiguous identical range allocations across networks **if and only if** the entire database successfully validates!

```bash
# Validate your networks database
net-mgmt validate

# Validate and automatically format/order all files upon successful validation
net-mgmt validate --format

# Validate, compact contiguous range allocations, and format all files
net-mgmt validate --format --compact
```

---

### Command: `completion`
Outputs the shell completion script for the specified shell (`bash`, `zsh`, or `fish`). Defaults to `bash`.

```bash
# Print Bash completion script (default)
net-mgmt completion

# Print Zsh completion script
net-mgmt completion zsh

# Print Fish completion script
net-mgmt completion fish
```

---

## 2. Programmatic Python API

You can import `net-mgmt` directly into your own Python automation scripts.

### Loading & Saving the Database
The API is completely dual-mode: if your path contains the subdirectories `datacenters`, `zones`, `environments`, `bridge_domains`, `epgs`, and `networks`, it will automatically load and save in **Relational Mode**. Otherwise, it transparently falls back to **Legacy Mode** with `hierarchy.yaml`.

```python
from net_mgmt import get_database, set_db_path
from net_mgmt.loader import save_network_to_file

# Set the source directory (either a legacy directory or a relational multi-folder db)
set_db_path("networks")

# Load all networks (automatically applies inheritance from relational parent configurations or hierarchy.yaml)
networks = get_database()

# Find a network and modify it
net = next(n for n in networks if n.name == "backend_net")
net.description = "Updated description"

# Save changes back to its local YAML file safely.
# In Relational Mode, this automatically keeps configuration DRY by not serializing inherited metadata.
save_network_to_file(net)
```

### Hierarchical Querying of VLANs
```python
from net_mgmt.core import query_vlans

# Fetch production VLANs in Frankfurt
vlan_ids = query_vlans(networks, environment="production", datacenter="DC_Frankfurt")
print(f"Matched VLANs: {vlan_ids}")
```

### Native Dictionary Serialization (`to_dict`)
Every core model (`Allocation`, `Reservation`, `StaticRoute`, and `Network`) features a native, boilerplate-free `@property def to_dict(self) -> dict`. This property is universally accessible in both Python automation scripts and custom Jinja2 templates:

```python
# Convert a Network and all of its recursively nested lists to a Python dictionary
net_dict = net.to_dict

print(net_dict["name"])  # "backend_net"
print(net_dict["cidr"])  # "10.0.1.0/24"
print(net_dict["static_routes"])  # [{"cidr": "172.16.0.0/16", "gateway": "10.0.1.1"}]
```

#### Zero-Boilerplate Jinja2 Usage:
```jinja
{# Translate static route objects into a JSON array in your template #}
{{ network.static_routes | map(attribute='to_dict') | list | tojson }}

{# Convert an entire network to a JSON dict representation #}
{{ network.to_dict | tojson }}
```

### Configuring System Reservations

Networks support standard optional configuration keys in their YAML database files to control which system-level IP addresses are automatically excluded from allocatable IP pools:

- `reserve_gateway` (`bool`, defaults to `true`): If `true`, reserves the first usable host IP (e.g. `.1`) as `sys-gateway`.
- `reserve_internal` (`bool`, defaults to `true`): If `true`, reserves the internal system host IPs starting from `.2` as `sys-internal`.
- `reserve_internal_until` (`int`, defaults to `6`): Configures the dynamic upper boundary (offset from the network base address) for the internal reserved range. For example, setting this to `5` will reserve `.2` up to `.5`, while setting this to `10` will reserve `.2` up to `.10`.


### IP & CIDR Lookup API
```python
from net_mgmt import get_network_for_cidr, get_network_for_ip, lookup
from net_mgmt.core import find_network_for_ip, find_networks_for_cidr, lookup_ip_or_cidr

# 1. Look up an IP address across the database
result = lookup("10.100.1.55")
print(result["target_type"])  # "ip"
print(result["matches"][0]["status"])  # "allocated"
print(result["matches"][0]["allocation"]["hostname"])  # "web-srv01.corp.local"

# 2. Directly find containing Network object for an IP
network = get_network_for_ip("10.100.1.55")
print(network.name)  # "corp_web"

# 3. Retrieve IP allocation/reservation metadata directly from a Network model
ip_info = network.get_ip_info("10.100.1.55")
print(ip_info["status"])  # "allocated", "available", "reserved", or "unreserved"

# 4. Directly find containing Network object for a CIDR
parent_net = get_network_for_cidr("10.100.1.16/28")

# 5. Retrieve CIDR subnet details directly from a Network model
cidr_info = network.get_cidr_info("10.100.1.16/28")
print(cidr_info["num_addresses"])  # 16
```

### Dual-Stack Network Helpers
```python
# Check IP version (4 or 6)
print(network.ip_version)  # 4 or 6

# Resolve corresponding dual-stack peer network (IPv4 <-> IPv6) under the same EPG / Bridge Domain
peer_v6 = network.get_dual_stack_peer(all_networks)
if peer_v6:
    print(f"Dual-stack peer: {peer_v6.name} ({peer_v6.cidr})")
```
---

## 3. Jinja2 Filters Integration

The project provides custom filters for rendering network automation templates (such as Ansible playbooks, OVN configurations, or BGP peer configs).

### Registering Filters
```python
import jinja2
from net_mgmt.jinja import register_filters

env = jinja2.Environment()
register_filters(env)
```

### Template Usage Examples

#### Filter: `network_by_name`
Finds a specific network object:
```jinja
{{ 'backend_net' | network_by_name }}
```

#### Filter: `query_vlans`
Retrieves sorted, unique VLANs matching a dictionary of filters:
```jinja
{% set query = { 'environment': 'production', 'datacenter': 'DC_Frankfurt' } %}
{% set vlans = query | query_vlans %}
Production VLANs: {{ vlans | join(', ') }}
```

#### Filter: `vlans_in_environment`
Retrieves all VLANs defined in a specific environment:
```jinja
{{ 'production' | vlans_in_environment }}
```

#### Filter: `query_allocations`
Queries allocations inside a network by matching hostnames, IPs, or comments:
```jinja
{# Get all allocations inside a network containing the text 'db' #}
{% set db_servers = network | query_allocations('db') %}
{% for server in db_servers %}
IP: {{ server.ip }} | Host: {{ server.hostname }}
{% endfor %}
```

#### Filter: `find_or_allocate_hostname`
Finds or automatically allocates a single IP address by hostname:
```jinja
{# Find or allocate an IP for database node in backend_net #}
{% set network = 'backend_net' | network_by_name %}
{% set db_alloc = network | find_or_allocate_hostname('prod-db-01.internal') %}
Database IP: {{ db_alloc.ip }}
```

#### Filter: `find_or_allocate_range`
Finds or automatically allocates a contiguous range of IPs:
```jinja
{# Find or allocate a contiguous block of 3 IPs for a MetalLB service pool #}
{% set network = 'backend_net' | network_by_name %}
{% set lb_ips = network | find_or_allocate_range('MetalLB LoadBalancer Pool', 3) %}
LoadBalancer IPs:
{% for alloc in lb_ips %}
- {{ alloc.ip }}
{% endfor %}
```

#### Filter: `networks_in_epg`
Retrieves all subnets/networks associated with a specific EPG name:
```jinja
{# Get all networks belonging to EPG_App #}
{% set app_subnets = 'EPG_App' | networks_in_epg %}
{% for net in app_subnets %}
- {{ net.name }} ({{ net.cidr }})
{% endfor %}
```

#### Filter: `networks_in_bridge_domain`
Retrieves all subnets/networks associated with a specific Bridge Domain name:
```jinja
{# Get all networks belonging to BD_Prod #}
{% set prod_subnets = 'BD_Prod' | networks_in_bridge_domain %}
{% for net in prod_subnets %}
- {{ net.name }} ({{ net.cidr }})
{% endfor %}
```

#### Filter: `network_containing_ip` & `network_containing_cidr`
Finds the parent `Network` object containing a given IP address or CIDR network prefix (supports string IP, CIDR, or ipaddress objects):
```jinja
{# 1. Find the parent network containing a standalone allocation IP #}
{% set parent_net = alloc.ip | network_containing_ip %}

{# 2. Read the prefix length #}
Parent Prefix: {{ parent_net.cidr.prefixlen }}
Parent Subnet: {{ parent_net.cidr }}

{# 3. Find parent network containing a CIDR subnet #}
{% set net = '10.100.1.0/24' | network_containing_cidr %}
```

#### Filter: `lookup_target`
Performs a comprehensive lookup for an IP or CIDR across the network database, returning structured details (allocation, reservation, status, and network coordinates):
```jinja
{% set info = '10.100.1.55' | lookup_target %}
Status: {{ info.matches[0].status }}
Hostname: {{ info.matches[0].allocation.hostname }}
Reservation: {{ info.matches[0].reservation.id }}
```

#### Filter: `ip_info` & `cidr_info`
Inspects an IP address or CIDR subnet directly on a `Network` instance:
```jinja
{% set ip_status = network | ip_info('10.100.1.55') %}
IP Status: {{ ip_status.status }}

{% set subnet_stats = network | cidr_info('10.100.1.16/28') %}
Subnet Addresses: {{ subnet_stats.num_addresses }}
```

#### Filter: `dual_stack_peer`
Retrieves the corresponding dual-stack peer network (IPv4 <-> IPv6) sharing the same EPG or Bridge Domain:
```jinja
{# Retrieve the IPv6 peer network from an IPv4 network #}
{% set v6_peer = network | dual_stack_peer %}
{% if v6_peer %}
IPv6 Prefix: {{ v6_peer.cidr }}
IPv6 Gateway: {{ v6_peer.gateway }}
{% endif %}
```

#### Filter: `networks_by_ip_version`
Filters a list of networks by IP version (`4` or `6`):
```jinja
{# Filter out all IPv6 networks from global inventory #}
{% set v6_networks = get_networks() | networks_by_ip_version(6) %}
{% for net in v6_networks %}
- {{ net.name }}: {{ net.cidr }}
{% endfor %}
```

#### Relational Metadata Lookups: `*_by_name`
These filters allow you to retrieve the full, normalized dictionary properties for any physical or logical database entity directly from templates:
- `epg_by_name`: Looks up EPG metadata (e.g. `vlan`, `bridge_domain`, `environment`).
- `bridge_domain_by_name`: Looks up Bridge Domain metadata (e.g. `datacenter`, `zone`).
- `environment_by_name`: Looks up Environment variables.
- `zone_by_name`: Looks up Zone parameters.
- `datacenter_by_name`: Looks up Datacenter variables (e.g. `timeservers`, `dns_search`).

```jinja
{# Retrieve EPG metadata #}
{% set epg = 'EPG_App' | epg_by_name %}
EPG VLAN: {{ epg.vlan }}
EPG Bridge Domain: {{ epg.bridge_domain }}
EPG Environment Name: {{ epg.environment }}

{# Retrieve Bridge Domain metadata (resolving transitively) #}
{% set bd = epg.bridge_domain | bridge_domain_by_name %}
BD Datacenter: {{ bd.datacenter }}
BD Zone: {{ bd.zone }}

{# Retrieve Environment metadata (resolving transitively) #}
{% set env = epg.environment | environment_by_name %}
Env Timeservers: {{ env.timeservers | join(', ') }}
```

#### Filter: `query_networks`
Enables dynamic, first-class querying and filtering of networks by any of their attributes, including description substring searches:
```jinja
{# Get all networks whose description contains 'Storage' and belong to EPG_App #}
{% set storage_nets = get_networks() | query_networks(description='Storage', epg='EPG_App') %}
{% for net in storage_nets %}
- {{ net.name }} ({{ net.cidr }}) — *{{ net.description }}*
{% endfor %}
```

#### Filter: `apply_reservation_template`
Applies a relative reservation template (YAML file containing relative CIDR offsets) to a network dynamically inside a template:
```jinja
{# Apply our standard /24 web tier template to this network on the fly #}
{% set results = network | apply_reservation_template('templates/web-tier-24.yaml') %}
Applied: {{ results.applied | join(', ') }}
```
