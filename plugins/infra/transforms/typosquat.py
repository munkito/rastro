"""Dominios parecidos registrados (typosquatting): permutaciones propias + DNS.

Las permutaciones se calculan en local (`typosquat_gen`) y se resuelven A y NS por DNS sobre
HTTPS, con 10 consultas a la vez como mucho. Es pasivo: la consulta llega al resolvedor público,
no al objetivo. Solo salen los candidatos que existen (A o NS).
"""

import asyncio
import ipaddress
import json
from typing import Any

from rastro_sdk import transform

from ._common import SourceError, clean_name, origin
from ._doh import RESOLVER, SETTINGS, query
from .typosquat_gen import MAX_CANDIDATES, Candidate, generate

CONCURRENCY = 10
LABELS = {
    "omission": "omisión",
    "transposition": "transposición",
    "homoglyph": "homoglifo",
    "tld": "cambio de TLD",
    "repetition": "repetición",
    "hyphen": "guion",
    "substitution": "sustitución",
    "insertion": "inserción",
    "bitflip": "bit-flip",
}


async def _resolve(ctx: Any, cand: Candidate, sem: asyncio.Semaphore) -> dict[str, Any] | None:
    """`{ips, ns}` si el candidato existe, `None` si no; `SourceError` si no se pudo preguntar."""
    async with sem:
        if ctx.cancelled():
            return None
        ips = [
            i for i in await query(ctx, cand.name, "A", source="typosquat", record=False) if _ip(i)
        ]
        ns: list[str] = []
        if not ips:
            ns = [
                n
                for n in (
                    clean_name(r)
                    for r in await query(ctx, cand.name, "NS", source="typosquat", record=False)
                )
                if n
            ]
    return {"ips": sorted(set(ips)), "ns": sorted(set(ns))} if ips or ns else None


def _ip(value: str) -> bool:
    try:
        return ipaddress.ip_address(value).version == 4
    except ValueError:
        return False


@transform(
    id="infra.typosquat.domain",
    active=False,
    input="rastro.Domain",
    outputs=["rastro.Domain"],
    version="1.0.0",
    display_name="Dominios parecidos registrados (typosquatting)",
    description=(
        "Permutaciones del dominio (omisión, transposición, homoglifos, TLD, teclas vecinas, "
        "guion, bit-flip; hasta 300) que están registradas: tienen A o NS. Pasivo: pregunta al "
        "resolvedor público, no al objetivo."
    ),
    source="Permutaciones propias + DNS (Cloudflare 1.1.1.1 por defecto)",
    source_id="typosquat",
    settings=SETTINGS,
    rate_limit="20/s",
    timeout=90.0,
    cache_ttl=86400,
    transform_set="infra.typosquat",
)
async def domain(entity: Any, ctx: Any) -> list[Any]:
    try:
        candidates = generate(entity.value, MAX_CANDIDATES)
    except ValueError as exc:
        raise SourceError(str(exc)) from None
    sem = asyncio.Semaphore(CONCURRENCY)
    done = 0
    failures: list[SourceError] = []

    async def one(cand: Candidate) -> tuple[Candidate, dict[str, Any] | None]:
        nonlocal done
        try:
            return cand, await _resolve(ctx, cand, sem)
        except SourceError as exc:  # un candidato que falla no tumba los demás
            failures.append(exc)
            return cand, None
        finally:
            done += 1
            ctx.progress(done, len(candidates))

    results = await asyncio.gather(*(one(c) for c in candidates))
    if candidates and len(failures) == len(candidates):
        raise SourceError(f"el resolvedor DNS no respondió a ninguna consulta ({failures[0]})")
    if failures:
        ctx.log("warning", f"{len(failures)} de {len(candidates)} consultas DNS fallaron")
    found = [(c, r) for c, r in results if r is not None]
    resolver = str(ctx.settings.get("resolver") or RESOLVER)
    summary = [{"name": c.name, "kind": c.kind, **r} for c, r in found]
    ctx.raw(json.dumps(summary, sort_keys=True).encode(), origin(resolver))
    if len(found) > ctx.limit:
        ctx.log("info", f"{len(found)} dominios registrados; se muestran {ctx.limit}")
    return [
        ctx.entity(
            "rastro.Domain",
            cand.name,
            link_label=f"parecido ({LABELS[cand.kind]})",
            properties={"permutation": cand.kind, "ips": res["ips"], "ns": res["ns"]},
        )
        for cand, res in found[: ctx.limit]
    ]
