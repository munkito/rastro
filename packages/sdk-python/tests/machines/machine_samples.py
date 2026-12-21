"""Machines de ejemplo para las pruebas de E2 (carga, validación, verify y paquetes)."""

GOOD = """\
id: core.footprint
display_name: Huella de dominio
display_name_en: Domain footprint
description: Subdominios e IP.
input: rastro.Domain
max_entities: 3000
steps:
  - run: core.crtsh.domain_to_subdomains
    limit: 256
  - select: {type: rastro.DNSName}
  - parallel:
      - run: core.dns.domain_to_ipv4
      - run: core.dns.domain_to_mx
        settings: {foo: 1}
  - filter: {type: rastro.IPv4Address, where: "entity.ip_scope == 'public'"}
  - bookmark: blue
  - prompt_user: "¿Seguir?"
  - wait: 30
  - delete_unselected: true
triggers:
  - when: "entity.type == 'rastro.Domain'"
    run: core.dns.domain_to_ipv4
    limit: 12
schedule: "0 7 * * 1"
"""

MINIMAL = """\
id: {pkg}.{name}
display_name: Mínima
input: rastro.Domain
steps:
  - run: {transform}
"""


def minimal(pkg: str = "core", name: str = "minima", transform: str = "core.dns.a") -> str:
    return MINIMAL.format(pkg=pkg, name=name, transform=transform)
