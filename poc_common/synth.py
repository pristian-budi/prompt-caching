from __future__ import annotations
import json
import random
from typing import Any

_DRUGS = [
    ("sildenafil", ["50mg", "100mg"]), ("warfarin", ["2mg", "5mg"]),
    ("insulin glargine", ["100iu"]), ("atorvastatin", ["10mg", "20mg", "40mg"]),
    ("metformin", ["500mg", "850mg"]), ("clopidogrel", ["75mg"]),
    ("omeprazole", ["20mg"]), ("amlodipine", ["5mg", "10mg"]),
]
_SEX = ["M", "F"]
_DX = ["N48.4", "I10", "E11.9", "E11.65", "I25.10", "K21.9", "Z79.4"]
_REQ_POOL = [
    "Diagnosis sesuai indikasi FORNAS tercantum",
    "Hasil laboratorium pendukung tersedia",
    "Resep dari dokter spesialis terkait",
    "Tidak melebihi batas kuantitas per bulan",
    "Surat keterangan diagnosis terlampir",
]


def gen_fornas_rules(n: int, seed: int = 0) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    rules = []
    for i in range(n):
        name, strengths = rng.choice(_DRUGS)
        k = rng.randint(1, 3)
        rules.append({
            "rule_id": f"rule_{i:05d}",
            "item_id": f"item_{i:05d}",
            "ruleset_id": "fornas_2026_v3",
            "item_name": name,
            "formulation": "tablet",
            "strength": rng.choice(strengths),
            "requirements": rng.sample(_REQ_POOL, k),
            "restriction_logic": rng.choice(["AND", "OR"]),
            "docs_used": ["surat_diagnosis", "hasil_lab"],
            "fpk_type": ["TL"],
            "max_prescription": {"quantity": rng.choice([30, 60, 90]), "period": "bulan"},
            "activation_status": "active",
        })
    return rules


def gen_prescription_inputs(n: int, dup_rate: float = 0.0, seed: int = 0) -> list[dict[str, Any]]:
    rng = random.Random(seed)

    def _one() -> dict[str, Any]:
        name, strengths = rng.choice(_DRUGS)
        return {
            "tenant_id": "hospital_A",
            "item": {
                "item_name": name, "qty": rng.choice([30, 60, 90]),
                "signa": rng.choice(["1x1", "2x1", "3x1"]),
                "strength": rng.choice(strengths), "formulation": "tablet",
            },
            "patient": {
                "main_dx": rng.choice(_DX),
                "secondary_dx": rng.sample(_DX, rng.randint(0, 2)),
                "age": rng.randint(20, 80), "sex": rng.choice(_SEX),
            },
            "supporting_documents": [],
        }

    base_count = max(1, int(n * (1 - dup_rate)))
    base = [_one() for _ in range(base_count)]
    out = list(base)
    while len(out) < n:
        out.append(json.loads(json.dumps(rng.choice(base))))  # deep-copy a repeat
    rng.shuffle(out)
    return out[:n]


def canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


def build_drug_prompt(rule: dict[str, Any], rx: dict[str, Any]) -> str:
    """Mirrors cm-claim-validator build_validation_prompt: a small static scaffold
    with per-item variable content interpolated near the top."""
    reqs = "\n".join(f"{i}. {r}" for i, r in enumerate(rule["requirements"], 1))
    item, patient = rx["item"], rx["patient"]
    return f"""Kamu adalah validator kepatuhan resep obat terhadap Formularium Nasional (FORNAS) Indonesia.

## Obat yang Divalidasi
Nama obat    : {item['item_name']}
Jumlah (qty) : {item['qty']}
Signa        : {item['signa']}

## Syarat Restriksi FORNAS (dinilai SATU PER SATU)
{reqs}

## Profil Pasien
Usia              : {patient['age']} tahun
Jenis kelamin     : {patient['sex']}
Diagnosis utama   : {patient['main_dx']}

## Instruksi
Nilai SETIAP syarat restriksi secara INDEPENDEN. Return JSON:
{{"requirement_results": [{{"requirement_index": 1, "satisfied": true, "reasoning": "..."}}]}}
"""


def build_large_static_block(target_tokens: int = 3000, seed: int = 0) -> str:
    """SNOMED/Grouper-shaped static reference: a big system instruction + a long
    reference table. Padded deterministically until it clears target_tokens."""
    rng = random.Random(seed)
    header = (
        "You are a clinical coding assistant. Apply the following ICD/PNPK reference "
        "tables exactly. Do not infer beyond the tables.\n\n## REFERENCE TABLE\n"
    )
    rows = []
    i = 0
    # ~1 token per ~4 chars; loop until we clear the target
    while len(header) + sum(len(r) for r in rows) < target_tokens * 4:
        code = f"{rng.choice('ABCDEFGHIJKNQRSTZ')}{rng.randint(0,99):02d}.{rng.randint(0,9)}"
        rows.append(f"{i:04d} | {code} | reference description for {code} | mandatory-doc | tier-TL\n")
        i += 1
    return header + "".join(rows)
