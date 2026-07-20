from __future__ import annotations
import hashlib
import json
from typing import Any


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def namespaced_key(tenant_id: str, rule_version: str, model: str, input_sha256: str,
                   level: str = "light") -> str:
    """`tenant : rule_version : model : level : sha256`.

    `level` is in the key on purpose. `aggressive` normalization can merge
    clinically opposite inputs (`potassium <5` / `potassium >5` both collapse to
    `potassium 5`), so a row written under one level must never be reachable by a
    probe at another. Without this segment the two are byte-indistinguishable in
    `exact_cache` and a light probe can be served an aggressive-merged verdict.
    """
    return f"{tenant_id}:{rule_version}:{model}:{level}:{input_sha256}"


def requirement_hash(requirements: list[str], logic: str) -> str:
    payload = json.dumps(
        {"requirements": requirements, "logic": logic},
        sort_keys=True, ensure_ascii=False,
    )
    return sha256_hex(payload)


def docs_hash(
    supporting_documents: list[dict[str, Any]],
    item: dict[str, Any],
    patient: dict[str, Any],
) -> str:
    """Mirrors cm-claim-validator build_docs_hash: docs + mutable item fields +
    core patient profile. secondary_dx sorted (order-independent); dose preserved."""
    payload = json.dumps(
        {
            "docs": [
                [d.get("document_type"), d.get("date"), d.get("content")]
                for d in supporting_documents
            ],
            "item": [
                item.get("item_name"), item.get("qty"), item.get("signa"),
                item.get("strength"), item.get("formulation"),
            ],
            "patient": [
                patient.get("main_dx"),
                sorted(patient.get("secondary_dx", [])),
                patient.get("age"),
                patient.get("sex"),
            ],
        },
        sort_keys=True, ensure_ascii=False,
    )
    return sha256_hex(payload)
