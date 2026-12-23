"""Un caso de éxito por transform: entrada, ruta que se llama y una respuesta grabada."""

from dataclasses import dataclass
from typing import Any

from threatintel_tests_helpers import SHA256


@dataclass(frozen=True)
class Case:
    tid: str
    type_id: str
    value: str
    method: str
    host: str
    path: str
    body: Any


CASES = [
    Case(
        "threatintel.urlhaus.host",
        "rastro.Domain",
        "malo.example",
        "POST",
        "urlhaus-api.abuse.ch",
        "/v1/host/",
        {
            "query_status": "ok",
            "url_count": "2",
            "blacklists": {"spamhaus_dbl": "listed", "surbl": "not listed"},
            "urls": [
                {
                    "url": "http://malo.example/a.exe",
                    "url_status": "online",
                    "date_added": "2026-12-01 10:00:00 UTC",
                    "threat": "malware_download",
                    "tags": ["exe", "Mozi"],
                    "urlhaus_reference": "https://urlhaus.abuse.ch/url/1/",
                }
            ],
        },
    ),
    Case(
        "threatintel.urlhaus.url",
        "rastro.URL",
        "http://malo.example/a.exe",
        "POST",
        "urlhaus-api.abuse.ch",
        "/v1/url/",
        {
            "query_status": "ok",
            "url_status": "online",
            "threat": "malware_download",
            "payloads": [{"signature": "Mozi", "filename": "a.exe"}],
        },
    ),
    Case(
        "threatintel.threatfox.ioc",
        "rastro.Domain",
        "malo.example",
        "POST",
        "threatfox-api.abuse.ch",
        "/api/v1/",
        {
            "query_status": "ok",
            "data": [
                {
                    "ioc": "malo.example",
                    "ioc_type": "domain",
                    "threat_type": "botnet_cc",
                    "malware": "win.emotet",
                    "malware_printable": "Emotet",
                    "malware_alias": "Heodo, Geodo",
                    "confidence_level": 75,
                    "first_seen": "2026-11-01 00:00:00 UTC",
                    "tags": ["emotet"],
                }
            ],
        },
    ),
    Case(
        "threatintel.malwarebazaar.hash",
        "rastro.SHA256Hash",
        SHA256,
        "POST",
        "mb-api.abuse.ch",
        "/api/v1/",
        {
            "query_status": "ok",
            "data": [
                {
                    "sha256_hash": SHA256,
                    "file_name": "factura.exe",
                    "file_size": 1234,
                    "file_type_mime": "application/x-dosexec",
                    "signature": "AgentTesla",
                }
            ],
        },
    ),
    Case(
        "threatintel.otx.indicator",
        "rastro.Domain",
        "malo.example",
        "GET",
        "otx.alienvault.com",
        "/api/v1/indicators/domain/malo.example/general",
        {
            "pulse_info": {
                "count": 1,
                "pulses": [
                    {"name": "Campaña X", "created": "2026-05-01T10:00:00", "tags": ["apt"]}
                ],
            },
            "reputation": 0,
            "country_name": "Spain",
        },
    ),
    Case(
        "threatintel.otx.passive_dns",
        "rastro.Domain",
        "malo.example",
        "GET",
        "otx.alienvault.com",
        "/api/v1/indicators/domain/malo.example/passive_dns",
        {
            "passive_dns": [
                {
                    "address": "203.0.113.5",
                    "record_type": "A",
                    "first": "2026-01-01T00:00:00",
                    "last": "2026-06-01T00:00:00",
                    "hostname": "malo.example",
                }
            ]
        },
    ),
    Case(
        "threatintel.urlscan.search",
        "rastro.Domain",
        "malo.example",
        "GET",
        "urlscan.io",
        "/api/v1/search/",
        {
            "results": [
                {
                    "_id": "0f0f0f0f-1111-2222-3333-444444444444",
                    "task": {"url": "https://malo.example/login", "time": "2026-12-01T10:00:00Z"},
                    "page": {"ip": "203.0.113.5", "country": "ES", "server": "nginx"},
                }
            ]
        },
    ),
    Case(
        "threatintel.hybrid.hash",
        "rastro.SHA256Hash",
        SHA256,
        "GET",
        "hybrid-analysis.com",
        f"/api/v2/overview/{SHA256}",
        {
            "verdict": "malicious",
            "threat_score": 100,
            "vx_family": "Emotet",
            "multiscan_result": 80,
        },
    ),
    Case(
        "threatintel.pulsedive.indicator",
        "rastro.Domain",
        "malo.example",
        "GET",
        "pulsedive.com",
        "/api/info.php",
        {
            "indicator": "malo.example",
            "risk": "high",
            "threats": [
                {"name": "Emotet", "category": "botnet", "risk": "high"},
                {"name": "APT99", "category": "apt"},
            ],
        },
    ),
]
