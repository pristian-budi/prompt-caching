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
_DOCTORS = [
    ("dr. Andi Wijaya", "Sp.PD"), ("dr. Siti Rahmawati", "Sp.PD"),
    ("dr. Budi Santoso", "Sp.JP"), ("dr. Maya Kusuma", "Sp.PD"),
]
_DOC_TYPES = ["surat_diagnosis", "hasil_lab", "resep_sebelumnya"]
_OCR_SENTENCES = [
    "Hasil pemeriksaan laboratorium menunjukkan kadar gula darah puasa 180 mg/dL.",
    "HbA1c tercatat 8.2%, di atas target terapi yang direkomendasikan PERKENI.",
    "Pasien didiagnosis dengan komplikasi vaskular terkait penyakit kronis.",
    "Riwayat pengobatan menunjukkan kepatuhan terapi yang konsisten.",
    "Dokter spesialis merekomendasikan lanjutan terapi sesuai indikasi FORNAS.",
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
        doctor, specialty = rng.choice(_DOCTORS)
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
                "doctor": doctor, "doctor_specialty": specialty,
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


def gen_prescription_inputs_refill_model(
    n_pairs: int,
    window_days: int = 180,
    chronic_share: float = 0.3,
    refill_cycle_days: int = 30,
    seed: int = 0,
) -> list[dict[str, Any]]:
    """A claim corpus generated from a STATED refill-behavior model, not from a
    directly-injected duplication rate.

    `gen_prescription_inputs(dup_rate=...)` above answers "does the exact-match
    lookup find literal duplicates" (a mechanism question) by injecting the
    answer and reading it back — useful for that, tautological for anything else.
    This function instead simulates `n_pairs` distinct (patient, drug) lines over
    a `window_days` period: a `chronic_share` fraction are chronic/refill therapy
    and resubmit the SAME clinical payload every `refill_cycle_days`; the rest
    are one-off (acute) claims. The resulting hit rate is an EMERGENT property —
    nobody tells this function what the hit rate will be — that must be measured
    by replaying the output through poc2's `replay()`.

    Every parameter is a labelled ASSUMPTION, not a measurement: we have no real
    ClaimMind refill-behavior data (out of scope — no production/Neon access,
    see 00-Start-Here-Notebook-Walkthrough.md Workstream 2b). Sweep these
    parameters and report a range; never quote one setting as "the" hit rate.
    """
    rng = random.Random(seed)

    def _one_payload() -> dict[str, Any]:
        name, strengths = rng.choice(_DRUGS)
        doctor, specialty = rng.choice(_DOCTORS)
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
                "doctor": doctor, "doctor_specialty": specialty,
            },
            "supporting_documents": [],
        }

    claims: list[tuple[int, dict[str, Any]]] = []
    for _ in range(n_pairs):
        payload = _one_payload()
        if rng.random() < chronic_share:
            n_refills = max(1, window_days // refill_cycle_days)
            start = rng.randint(0, max(refill_cycle_days - 1, 0))
            for k in range(n_refills):
                day = start + k * refill_cycle_days
                if day >= window_days:
                    break
                # SAME payload every refill (deep-copied) -> a genuine exact-match
                # hit on the 2nd+ occurrence, not an injected one.
                claims.append((day, json.loads(json.dumps(payload))))
        else:
            claims.append((rng.randint(0, max(window_days - 1, 0)), payload))

    claims.sort(key=lambda c: c[0])  # arrival order
    return [payload for _, payload in claims]


def gen_context_shape(
    n_historical_sessions: int = 0,
    n_supporting_docs: int = 0,
    ocr_paragraphs: int = 0,
    seed: int = 0,
) -> dict[str, Any]:
    """Generates the extra context blocks (`current_prescriptions`,
    `historical_prescriptions`, `supporting_documents`, `ocr_texts`) a real
    validate call may carry, for the POC 1 shape grid. Counts are the caller's
    parameters, not a modelled distribution — we have no real data on typical
    claim shape (out of scope, see Workstream 2a); this is a controlled sweep
    axis, not a forecast of what's typical.
    """
    rng = random.Random(seed)

    historical_prescriptions = []
    for i in range(n_historical_sessions):
        name, strengths = rng.choice(_DRUGS)
        historical_prescriptions.append({
            "date": f"2026-{max(1, 6 - i):02d}-15",
            "doctor": rng.choice(_DOCTORS)[0],
            "prescriptions": [{"item_name": name, "qty": rng.choice([30, 60, 90])}],
        })

    supporting_documents = []
    for i in range(n_supporting_docs):
        doc_type = _DOC_TYPES[i % len(_DOC_TYPES)]
        content = " ".join(rng.choice(_OCR_SENTENCES) for _ in range(3))
        supporting_documents.append({
            "document_type": doc_type, "date": "2026-07-18", "source": "upload",
            "content": content,
        })

    ocr_texts = {}
    if ocr_paragraphs > 0:
        text = " ".join(
            rng.choice(_OCR_SENTENCES) for _ in range(ocr_paragraphs * 5)
        )
        ocr_texts["surat_diagnosis.pdf"] = text

    return {
        "current_prescriptions": [],
        "historical_prescriptions": historical_prescriptions,
        "supporting_documents": supporting_documents,
        "ocr_texts": ocr_texts,
    }


def canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


def build_drug_prompt(
    rule: dict[str, Any],
    rx: dict[str, Any],
    *,
    current_prescriptions: list[dict[str, Any]] = (),
    historical_prescriptions: list[dict[str, Any]] = (),
    supporting_documents: list[dict[str, Any]] = (),
    ocr_texts: dict[str, str] | None = None,
) -> str:
    """Vendored, provenance-stamped copy of the SECTION STRUCTURE in
    `cm-claim-validator-service/app/prompts/v3/drug_restriction_validation.py
    ::build_validation_prompt` — read verbatim on 2026-07-20. Copied, not
    imported: this POC is deliberately dependency-free of the ClaimMind
    monorepo so it stays runnable standalone in Colab. `docs_used` on `rule`
    supplies the "expected evidence" line the real function takes as a param.

    An earlier version of this function had NO history/docs/OCR sections at
    all and its docstring falsely claimed to mirror production — it measured
    ~156 tokens against a real minimum of ~370 (retraction: see
    00-Start-Here-Notebook-Walkthrough.md Workstream 1). All five sections
    below — including the empty-state placeholders — are structural: they
    print even when the corresponding list is empty, exactly as production
    does, which is why even the EMPTIEST possible call is ~2x the old figure.

    Drift guard: tests/test_prompt_fidelity_drift.py (skipped unless a sibling
    monorepo checkout is present) diffs this against the live source.
    """
    ocr_texts = ocr_texts or {}
    reqs = "\n".join(f"{i}. {r}" for i, r in enumerate(rule["requirements"], 1))
    item, patient = rx["item"], rx["patient"]

    all_rx_text = "\n".join(
        f"- {p['item_name']} qty={p['qty']} [{p.get('signa') or ''}]"
        for p in current_prescriptions
    )

    hist_text = ""
    for session in historical_prescriptions:
        lines = "\n".join(
            f"  - {p['item_name']} qty={p['qty']}" for p in session["prescriptions"]
        )
        hist_text += f"\nTanggal {session['date']} (Dokter: {session.get('doctor') or '-'}):\n{lines}"

    docs_text = ""
    for doc in supporting_documents:
        src = f", sumber: {doc['source']}" if doc.get("source") else ""
        docs_text += f"\n[{doc['document_type']} — {doc.get('date') or '-'}{src}]\n{doc['content']}\n"

    ocr_text = ""
    for filename, text in ocr_texts.items():
        ocr_text += f"\n[OCR: {filename}]\n{text}\n"

    docs_expected = ", ".join(rule.get("docs_used", [])) or "(tidak ditentukan)"
    diag_secondary = ", ".join(patient.get("secondary_dx", []))

    return f"""Kamu adalah validator kepatuhan resep obat terhadap Formularium Nasional (FORNAS) Indonesia.

## Obat yang Divalidasi
Nama obat    : {item['item_name']}
Jumlah (qty) : {item['qty']}
Signa        : {item.get('signa') or '-'}

## Syarat Restriksi FORNAS (dinilai SATU PER SATU)
{reqs}

Dokumen yang diharapkan sebagai bukti: {docs_expected}

## Profil Pasien
Usia              : {patient.get('age') or '-'} tahun
Jenis kelamin     : {patient.get('sex') or '-'}
Dokter            : {patient.get('doctor') or '-'} ({patient.get('doctor_specialty') or '-'})
Diagnosis utama   : {patient.get('main_dx') or '-'}
Diagnosis sekunder: {diag_secondary or '-'}

## Obat Lain dalam Resep (konteks)
{all_rx_text or '(tidak ada)'}

## Riwayat Resep Sebelumnya
{hist_text or '(tidak ada)'}

## Dokumen Pendukung
{docs_text or '(tidak ada)'}

## Dokumen Pendukung (OCR PDF)
{ocr_text or '(tidak ada)'}

## Instruksi
Nilai SETIAP syarat restriksi di atas secara INDEPENDEN berdasarkan data pasien dan dokumen yang tersedia.
JANGAN menggabungkan syarat, JANGAN memutuskan status akhir obat — hanya nilai per syarat.

Return JSON:
{{
  "requirement_results": [
    {{"requirement_index": 1, "satisfied": true, "reasoning": "penjelasan singkat dalam Bahasa Indonesia"}},
    ...satu entri untuk SETIAP syarat bernomor di atas...
  ],
  "docs_used": ["jenis dokumen yang dipakai sebagai bukti"]
}}

Panduan per syarat:
- satisfied=true : syarat terpenuhi berdasarkan bukti yang tersedia
- satisfied=false: syarat tidak terpenuhi ATAU tidak ada bukti yang membuktikannya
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
