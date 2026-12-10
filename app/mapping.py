"""Working out which standard dataset an uploaded file is, and which of its columns feed which standard field.

1. Name matching: column names are compared with each field's known synonyms.
2. If required fields are still unmatched and an AI provider is configured, the AI is asked for a suggestion.
   It sees the file name, the column names and each column's FORMAT (e.g. "date dd/mm/yyyy", "money"),
   never the data values themselves.
The person can always review and change the mapping on screen before it is used.
"""

import json
import re

from . import config
from .standard_model import DATASETS, required_fields

FILENAME_HINTS = {
    "clockings": ["clock", "t&a", "ta_", "attendance", "timesheet", "punch"],
    "employees": ["employee", "staff", "people", "hr_", "userlist", "user", "worker", "payroll"],
    "absence": ["absence", "sickness", "leave", "holiday"],
    "contracts": ["contract", "revenue", "budget"],
    "sites": ["site", "location", "building"],
    "agency_invoices": ["agency", "invoice", "temp"],
    "shifts": ["shift", "rota", "schedul", "roster"],
}


def norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9&]+", " ", str(text).lower()).split())


def _match_score(header: str, synonym: str) -> int:
    h, s = norm(header), norm(synonym)
    if not h or not s:
        return 0
    if h == s:
        return 3
    if re.search(rf"\b{re.escape(s)}\b", h) and len(s) > 2:
        return 2
    if re.search(rf"\b{re.escape(h)}\b", s) and len(h) > 2:
        return 1
    return 0


def map_to_dataset(dataset: str, headers: list[str]) -> dict:
    """Greedy best match of headers to the dataset's fields. Required fields choose first."""
    fields = DATASETS[dataset]["fields"]
    candidates = []
    for field, spec in fields.items():
        for h in headers:
            score = max([_match_score(h, s) for s in [field.replace("_", " ")] + spec["synonyms"]] or [0])
            if score >= 2:      # exact, or the synonym as whole words in the column name; weaker hits are guesses
                candidates.append((spec["required"], score, field, h))
    candidates.sort(key=lambda c: (c[0], c[1]), reverse=True)
    mapping, used = {}, set()
    for _, _, field, h in candidates:
        if field not in mapping and h not in used:
            mapping[field] = h
            used.add(h)
    return mapping


def describe_columns(headers, rows, limit=25):
    """Each column's format, worked out from up to `limit` values. Values themselves are not kept."""
    out = {}
    for i, h in enumerate(headers):
        values = [r[i].strip() for r in rows[:limit] if i < len(r) and r[i].strip()]
        out[h] = _format_of(values)
    return out


def _format_of(values):
    if not values:
        return "empty"
    v = values[:25]
    if all(re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", x) for x in v):
        return "time"
    if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2}(:\d{2})?", x) for x in v):
        return "datetime yyyy-mm-dd hh:mm"
    if all(re.fullmatch(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4} \d{1,2}:\d{2}(:\d{2})?", x) for x in v):
        return "datetime dd/mm/yyyy hh:mm"
    if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", x) for x in v):
        return "date yyyy-mm-dd"
    if all(re.fullmatch(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}", x) for x in v):
        return "date dd/mm/yyyy"
    if all(re.fullmatch(r"£?\s?-?[\d,]+\.\d{2}", x) for x in v) or any(x.startswith("£") for x in v):
        return "money"
    if all(re.fullmatch(r"-?[\d,]*\.?\d+", x) for x in v):
        return "number"
    if all("@" in x for x in v):
        return "email"
    if len(set(v)) <= 6 and len(v) >= 6:
        return "category (few distinct values)"
    if all(re.fullmatch(r"[A-Za-z]{0,5}[-_ ]?\d+", x) for x in v):
        return "code / id"
    return "text"


PERSONAL = re.compile(
    r"^(name|names)$|\b(first|last|sur|fore|full|given|middle|display|employee|staff|user|person|worker|preferred|maiden)\s?names?\b"
    r"|\b(surname|forename|e ?mail|phone|mobile|telephone|tel|address|postcode|post code|zip|dob|birth|ni number|"
    r"national insurance|nino|bank|sort code|account number|iban|passport|password|ethnicity|religion|gender|sex|"
    r"medical|disability|next of kin|emergency contact)\b")


def is_personal(header: str, fmt: str = "") -> bool:
    """Columns that identify or describe a person (names, contact details, special category data).
    They stay in the stored file but are never shown to the AI."""
    return bool(PERSONAL.search(norm(header))) or fmt == "email"


def suggest(filename: str, headers: list[str], rows: list[list[str]], use_ai: bool = True) -> dict:
    """Returns {dataset, mapping, missing, method}. dataset is None if nothing fits."""
    fname = filename.lower()
    best = None
    for ds in DATASETS:
        mapping = map_to_dataset(ds, headers)
        req = required_fields(ds)
        got = [f for f in req if f in mapping]
        hint = 1 if any(k in fname for k in FILENAME_HINTS[ds]) else 0
        # every required field found first, then the file name, then how many columns fit in all
        key = (len(got) == len(req), hint, len(mapping), len(got) / len(req))
        if best is None or key > best[0]:
            best = (key, ds, mapping)
    (full, hint, n, coverage), ds, mapping = best
    result = {"dataset": ds if (coverage > 0 or hint) else None, "mapping": mapping if (coverage > 0 or hint) else {},
              "method": "names"}
    if use_ai and (result["dataset"] is None or coverage < 1) and config.AI_PROVIDER in ("anthropic", "azure_openai"):
        ai = suggest_with_ai(filename, headers, describe_columns(headers, rows))
        if ai and ai["dataset"]:
            ai_cov = sum(1 for f in required_fields(ai["dataset"]) if f in ai["mapping"]) / len(required_fields(ai["dataset"]))
            if ai_cov >= coverage:
                result = {**ai, "method": "ai"}
    result["missing"] = missing_required(result["dataset"], result["mapping"])
    return result


def missing_required(dataset, mapping):
    if not dataset:
        return []
    return [f for f in required_fields(dataset) if not mapping.get(f)]


def _spec_for_ai():
    lines = []
    for ds, spec in DATASETS.items():
        fields = ", ".join(f"{f}{'*' if s['required'] else ''} ({s['label']})" for f, s in spec["fields"].items())
        lines.append(f"- {ds}: {spec['label']}. Fields: {fields}")
    return "\n".join(lines)


def suggest_with_ai(filename, headers, formats):
    prompt = (
        "Map a facilities-management data export onto a standard model.\n"
        f"Standard datasets (* = required field):\n{_spec_for_ai()}\n\n"
        f"File name: {filename}\nColumns and their formats (values not shown):\n"
        + "\n".join(f"- {h}: {formats.get(h, 'unknown')}" for h in headers)
        + '\n\nReply with JSON only: {"dataset": "<one dataset key, or null if none fit>", '
          '"mapping": {"<standard field>": "<exact column name>"}}. Map only columns you are confident about; '
          "use each column at most once; column names must be copied exactly."
    )
    try:
        text = _ask_ai(prompt)
        data = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
    except Exception:
        return None
    ds = data.get("dataset")
    if ds not in DATASETS:
        return {"dataset": None, "mapping": {}}
    mapping, used = {}, set()
    for f, col in (data.get("mapping") or {}).items():
        if f in DATASETS[ds]["fields"] and col in headers and col not in used:
            mapping[f] = col
            used.add(col)
    return {"dataset": ds, "mapping": mapping}


def _ask_ai(prompt: str) -> str:
    if config.AI_PROVIDER == "anthropic":
        import anthropic
        client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
        resp = client.messages.create(model=config.ANTHROPIC_MODEL, max_tokens=600,
                                      messages=[{"role": "user", "content": prompt}])
        return "".join(b.text for b in resp.content if b.type == "text")
    from .agent import _azure_client
    resp = _azure_client().chat.completions.create(
        model=config.AZURE_OPENAI_DEPLOYMENT, messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"})
    return resp.choices[0].message.content or ""
