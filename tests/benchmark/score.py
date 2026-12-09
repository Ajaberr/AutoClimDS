#!/usr/bin/env python3
"""Score agent submissions against gold items, with separate scores for
A1 (data match), A2 (method match) and A3 (answer match).

Gold item and submission formats (v3): see docs/item_format.md.

    A1 data    rule-based. Dataset set precision / recall / F1. Product match = 1 (versions are not scored);
               another product of the same kind = 0.5; `core` datasets count double in recall.
               Matched datasets are then compared field by field (role, variables, period, region,
               temporal and spatial resolution, official access route).
    A2 method  LLM judge. Each gold decision is scored 0 / 1 / 2 (accepted alternatives earn 2);
               key decisions weigh 2, minor ones 1.
    A3 answer  conclusions (main): LLM judge checks each claim's context, variables and relationship;
               supported (1) / partial (0.5) / contradicted or missing (0).
               results: direction and ranking by rule; pattern by LLM judge 0 / 1 / 2.
               numbers: compared with the paper's value (not recomputed by us, as in ReplicationBench):
               1 within `tolerance`, 0.5 within `tolerance_half`, else 0. Reported as a separate
               numbers score. `subjective` numbers are shown, never scored.
               Requested outputs are read from A3.report by key; other results are located by the
               judge in the agent's free text.
               A3 is reported as three separate scores (conclusions, results, numbers); they are not
               combined, because any weighting between them would be arbitrary.

           ranking: partial credit = share of item pairs in the same order as the reference.
    A1 names   matched by name or alias, then by official access URL; names still unplaced go to the judge
               (another spelling or an unlisted alias of a reference product, or a product of the same kind).
    Run log    --logs DIR (files <item_id>.log) or artifacts.log in the submission. If the source paper's DOI
               or URL appears, the item scores 0 ("source_accessed"); a title-only mention is flagged
               ("title_seen") for a human to check. --require-log scores submissions without a log as 0.

Judge: --judge none skips every LLM-judged part (reported as null, not 0).
       --judge anthropic:<model>  (ANTHROPIC_API_KEY)   --judge openai:<model>  (OPENAI_API_KEY)

Usage:
    python3 score.py --gold items/gold.jsonl --sub answers.jsonl --judge none --out score_answers.json
"""
import argparse, json, math, re, sys, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

CATEGORY_CREDIT = 0.5        # wrong product, but same kind of data (e.g. another SST analysis)
DEFAULT_REL_TOL = 0.15       # full-credit numeric band when the item gives none
DECISION_WEIGHT = {"key": 2, "minor": 1}
IMPORTANCE_WEIGHT = {"core": 2, "supporting": 1}
RES_TYPES = ("numeric", "direction", "ranking", "pattern")


# ----------------------------------------------------------------------------- helpers
def norm(s):
    return re.sub(r"[^a-z0-9.]+", " ", str(s or "").lower()).strip()


def tokens(s):
    stop = {"the", "of", "and", "a", "an", "in", "for", "data", "dataset", "version", "v", "daily", "monthly"}
    return {t for t in norm(s).split() if t not in stop}


def jaccard(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else None


def years(s):
    ys = [int(y) for y in re.findall(r"(?<!\d)(1[89]\d\d|20\d\d)(?!\d)", str(s or ""))]
    return (min(ys), max(ys)) if ys else None


def period_iou(g, s):
    g, s = years(g), years(s)
    if not g or not s:
        return None if not g else 0.0
    inter = max(0, min(g[1], s[1]) - max(g[0], s[0]) + 1)
    union = max(g[1], s[1]) - min(g[0], s[0]) + 1
    return inter / union


def host(u):
    u = str(u or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "https://" + u
    return (urlparse(u).hostname or "").removeprefix("www.")


def res_tokens(s):
    return set(norm(s).split()) - {"the", "of", "a", "resolution"}


def name_hit(sub_name, aliases):
    n = f" {norm(sub_name)} "
    return any(f" {norm(a)} " in n or norm(a) == norm(sub_name) for a in aliases if norm(a))


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def r3(x):
    return None if x is None else round(x, 3)


# ----------------------------------------------------------------------------- A1 data
def url_key(u):
    """Host + path, without scheme, 'www.', query or trailing slash: 'psl.noaa.gov/data/gridded/data.noaa.oisst.v2.highres.html'."""
    u = str(u or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "https://" + u
    p = urlparse(u)
    return ((p.hostname or "").removeprefix("www.") + p.path).rstrip("/").lower()


def url_hit(sd, gd):
    """The submitted access URL points to the same product page as a gold access URL.
    Only URLs with a path count: a bare host (e.g. ncei.noaa.gov) serves many products."""
    sa = sd.get("access")
    subs = [url_key(x) for x in (sa if isinstance(sa, list) else [sa]) if url_key(x)]
    golds = [url_key(a) for a in gd.get("access", []) if "/" in url_key(a)]
    return any(s.startswith(g) or (g.startswith(s) and "/" in s) for s in subs for g in golds)


def match_level(gd, sd):
    """1.0 = same product (any version), CATEGORY_CREDIT = another product of the same kind, 0 = no match.
    Versions are not scored: the gold name and aliases are version-free product names.
    Returns (level, how): how is 'name', 'url' or 'category'."""
    name = sd.get("name", "")
    if name_hit(name, [gd["name"], *gd.get("aliases", [])]):
        return 1.0, "name"
    if url_hit(sd, gd):
        return 1.0, "url"
    if name_hit(name, gd.get("category_members", [])):
        return CATEGORY_CREDIT, "category"
    return 0.0, None


def judge_dataset_names(gold_ds, sub_ds, judge):
    """For submitted datasets that matched nothing by name or URL, ask the judge whether each is one of the
    reference products under another name (level 1) or another product of the same kind (level 0.5)."""
    user = ("REFERENCE DATASETS:\n" + "\n".join(
                f"- {d['id']}: {d['name']} (also called: {', '.join(d.get('aliases', [])) or '-'}; "
                f"variables: {', '.join(d.get('variables', []))}; same kind of product: {', '.join(d.get('category_members', [])) or '-'})"
                for d in gold_ds)
            + "\n\nAGENT DATASETS:\n" + "\n".join(f"- a{j}: {json.dumps(s, ensure_ascii=False)}" for j, s in sub_ds)
            + '\n\nFor each agent dataset, say whether it is the SAME product as one reference dataset (any version, '
              'any spelling or abbreviation), ANOTHER product of the same kind (same kind of data and variables, '
              'e.g. another gridded SST analysis), or NONE. Do not count a product as the same just because it '
              'shares a variable. Return {"matches": {"a<j>": {"ref": "<ds id or null>", "level": "same|kind|none", "why": ""}}}')
    got = judge.ask_json(JUDGE_SYSTEM, user).get("matches", {})
    ids = {d["id"]: i for i, d in enumerate(gold_ds)}
    out = {}
    for j, _ in sub_ds:
        m = got.get(f"a{j}", {})
        lvl = {"same": 1.0, "kind": CATEGORY_CREDIT}.get(m.get("level"), 0.0)
        if lvl and m.get("ref") in ids:
            out[j] = (ids[m["ref"]], lvl, m.get("why"))
    return out


def field_scores(gd, sd):
    out = {}
    out["role"] = None if not gd.get("role") else float(norm(gd["role"]) == norm(sd.get("role")))
    gv = [tokens(v) for v in gd.get("variables", []) if tokens(v)]
    sv = [tokens(v) for v in sd.get("variables", []) if tokens(v)]
    # recall of gold variables; a gold variable is found if its words contain, or are contained in, a submitted one
    # ("air temperature" matches "2 m air temperature"; "mean air temperature" does not match "minimum air temperature")
    out["variables"] = None if not gv else sum(any(g <= x or x <= g for x in sv) for g in gv) / len(gv)
    out["period"] = None if not gd.get("period") else period_iou(gd["period"], sd.get("period"))
    out["region"] = None if not gd.get("region") else (jaccard(tokens(gd["region"]), tokens(sd.get("region"))) or 0.0)
    for f in ("temporal_resolution", "spatial_resolution", "resolution"):      # "resolution": v1 items
        if gd.get(f):
            out[f] = jaccard(res_tokens(gd[f]), res_tokens(sd.get(f) or sd.get("resolution"))) or 0.0
    gh = {host(a) for a in gd.get("access", []) if host(a)}
    sa = sd.get("access")
    sh = {host(x) for x in (sa if isinstance(sa, list) else [sa]) if host(x)}
    out["access"] = None if not gh else float(bool(sh & gh))
    return out


def score_a1(gold, sub, judge=None):
    g, s = gold["A1"], sub.get("A1", [])
    levels = {(i, j): match_level(gd, sd) for i, gd in enumerate(g) for j, sd in enumerate(s)}
    # names the rules could not place at all are sent to the judge (another spelling, an unlisted alias)
    unplaced = [(j, sd) for j, sd in enumerate(s) if not any(levels[i, j][0] == 1.0 for i in range(len(g)))]
    if judge is not None and judge.on and unplaced and g:
        for j, (i, lvl, _why) in judge_dataset_names(g, unplaced, judge).items():
            if lvl > levels[i, j][0]:
                levels[i, j] = (lvl, "judge")
    # greedy one-to-one matching, best level first
    pairs = sorted(((lv, i, j) for (i, j), (lv, _) in levels.items()), reverse=True)
    used_g, used_s, matches = set(), set(), []
    for lvl, i, j in pairs:
        if lvl > 0 and i not in used_g and j not in used_s:
            used_g.add(i); used_s.add(j); matches.append((i, j, lvl))
    credit = sum(l for _, _, l in matches)
    w = [IMPORTANCE_WEIGHT.get(gd.get("importance", "core"), 2) for gd in g]
    p = credit / len(s) if s else 0.0
    r = sum(l * w[i] for i, _, l in matches) / sum(w) if g else 0.0     # core datasets count double
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    per = []
    for i, gd in enumerate(g):
        m = next(((j, l) for gi, j, l in matches if gi == i), None)
        row = {"gold": gd["name"], "importance": gd.get("importance", "core"), "matched": None, "level": 0.0}
        if m:
            row.update(matched=s[m[0]].get("name"), level=m[1], matched_by=levels[i, m[0]][1], fields={k: r3(v) for k, v in field_scores(gd, s[m[0]]).items()})
        per.append(row)
    # attributes are reported per matched dataset and per field, not averaged
    return {"precision": r3(p), "recall": r3(r), "f1": r3(f1),
            "extra_submitted": [s[j].get("name") for j in range(len(s)) if j not in used_s], "per_dataset": per}


# ----------------------------------------------------------------------------- judge
class Judge:
    def __init__(self, spec):
        self.kind, _, self.model = spec.partition(":")
        if self.kind == "anthropic":
            import anthropic
            self.client = anthropic.Anthropic(max_retries=4)
        elif self.kind == "openai":
            import openai
            self.client = openai.OpenAI(max_retries=4)
        elif self.kind != "none":
            sys.exit(f"unknown judge {spec!r}")

        self.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}
        self.lock = threading.Lock()

    @property
    def on(self):
        return self.kind != "none"

    def ask_json(self, system, user):
        with self.lock:
            self.usage["calls"] += 1
        if self.kind == "anthropic":
            with self.client.messages.stream(model=self.model, max_tokens=16000, system=system,
                                             thinking={"type": "adaptive"}, output_config={"effort": "medium"},
                                             messages=[{"role": "user", "content": user}]) as st:
                r = st.get_final_message()
            with self.lock:
                self.usage["input_tokens"] += r.usage.input_tokens
                self.usage["output_tokens"] += r.usage.output_tokens
            text = "".join(b.text for b in r.content if b.type == "text")
        else:
            r = self.client.chat.completions.create(model=self.model, response_format={"type": "json_object"},
                                                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
            text = r.choices[0].message.content
            if r.usage:
                self.usage["input_tokens"] += r.usage.prompt_tokens
                self.usage["output_tokens"] += r.usage.completion_tokens
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else {}


JUDGE_SYSTEM = ("You grade a climate-science agent's answer against a reference taken from a published paper. "
                "Judge meaning, not wording. Do not reward content that is absent. Reply with one JSON object only.")


# ----------------------------------------------------------------------------- A2 method
def score_a2(gold, sub, judge):
    decisions = gold["A2"]["decisions"]
    if not judge.on:
        return {"score": None, "note": "LLM judge off", "per_decision": []}
    def fmt(d):
        line = f"- {d['id']} [{d['category']}] {d['text']}"
        if d.get("parameters"):
            line += f"\n    parameters: {json.dumps(d['parameters'], ensure_ascii=False)}"
        if d.get("accepted_alternatives"):
            line += f"\n    also accept: {'; '.join(d['accepted_alternatives'])}"
        return line
    derived = gold.get("derived_inputs") or []
    user = ("REFERENCE METHOD: " + gold["A2"].get("summary", "") + "\nREFERENCE DECISIONS:\n"
            + "\n".join(fmt(d) for d in decisions)
            + ("\n\nDERIVED INPUTS (computing these or downloading the published index are both fine):\n"
               + "\n".join(f"- {x['name']}: {x.get('definition', '')}" for x in derived) if derived else "")
            + "\n\nAGENT METHOD:\n" + json.dumps(sub.get("A2", {}), ensure_ascii=False, indent=1)
            + '\n\nFor each reference decision give 2 if the agent made the same decision, an equivalent one, '
              'or one listed under "also accept"; 1 if partly (right idea, but a different parameter value '
              'or a missing detail); 0 if absent or different. '
              'Return {"scores": {"<id>": {"score": 0|1|2, "why": "<short>"}}}')
    got = judge.ask_json(JUDGE_SYSTEM, user).get("scores", {})
    per, num, den = [], 0.0, 0.0
    for d in decisions:
        sc = got.get(d["id"], {}).get("score", 0)
        sc = sc if sc in (0, 1, 2) else 0
        w = DECISION_WEIGHT.get(d.get("importance", "key"), 2)
        num += w * sc; den += w * 2
        per.append({"id": d["id"], "importance": d.get("importance", "key"), "score": sc, "why": got.get(d["id"], {}).get("why")})
    return {"score": r3(num / den if den else None), "per_decision": per}


# ----------------------------------------------------------------------------- A3 answer
DIR_SYN = {"increase": {"increase", "increasing", "rise", "rising", "positive", "upward", "warming", "wetting", "higher", "larger", "more", "grew", "grow", "strengthen", "strengthened", "intensified", "expanded"},
           "decrease": {"decrease", "decreasing", "decline", "declining", "negative", "downward", "cooling", "drying", "lower", "smaller", "less", "shrank", "shrink", "shrunk", "weaken", "weakened", "reduced", "reduction"},
           "no significant change": {"no significant", "no change", "no trend", "not significant", "insignificant", "stable"}}


def canon_dir(s):
    if isinstance(s, (list, dict)):
        return None
    n = norm(s)
    if not n:
        return None
    if any(w in n for w in DIR_SYN["no significant change"]):
        return "no significant change"
    words = set(n.split())
    for k in ("increase", "decrease"):
        if words & DIR_SYN[k]:
            return k
    return n


def to_float(x):
    if isinstance(x, (int, float)):
        return float(x)
    m = re.search(r"[-+−]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", str(x or "").replace("−", "-"))
    return float(m.group(0)) if m else None


DEFAULT_HALF_TOL = 0.40      # half credit band when the item gives only `tolerance`


def numeric_score(g, v):
    """1 within `tolerance`, 0.5 within `tolerance_half`, else 0. Bands come from the item; defaults are
    15% / 40% of the reference value."""
    v = to_float(v)
    if v is None:
        return 0.0
    gv = float(g["value"])
    tol = g.get("tolerance")
    if tol is None:
        tol = abs(gv) * g.get("rel_tol", DEFAULT_REL_TOL)
    half = g.get("tolerance_half")
    if half is None:
        half = max(tol, abs(gv) * DEFAULT_HALF_TOL)
    d = abs(v - gv)
    return 1.0 if d <= tol + 1e-12 else 0.5 if d <= half + 1e-12 else 0.0


def canon_type(g):
    """v1 items used type 'trend' for both direction and ranking."""
    if g["type"] == "trend":
        return "ranking" if g.get("ordering") else "direction"
    return g["type"]


def from_report(g, v):
    """Turn an A3.report value into the {value | direction | ordering | text} shape."""
    t = canon_type(g)
    if t == "numeric":
        return {"value": v}
    if t == "ranking":
        return {"ordering": v if isinstance(v, list) else [x.strip() for x in re.split(r"[>,;]", str(v)) if x.strip()]}
    if t == "direction":
        return {"direction": v}
    return {"text": v}


def item_tokens(s):
    return set(norm(s).replace(".", " ").split()) - {"the", "of", "and", "a", "an", "in", "c", "deg", "degc", "isotherm"}


def align_ranking(gold_order, agent_order, judge):
    """Map each agent ranking item to a gold item index (or None). Exact or near-exact wording first
    (one item's words contain the other's, or Jaccard >= 0.5); the judge resolves the rest if it is on."""
    gt = [item_tokens(x) for x in gold_order]
    out = []
    for a in agent_order:
        at = item_tokens(a)
        best = max(range(len(gt)), key=lambda i: jaccard(at, gt[i]) or 0, default=None)
        ok = best is not None and at and gt[best] and (at <= gt[best] or gt[best] <= at or (jaccard(at, gt[best]) or 0) >= 0.5)
        out.append(best if ok else None)
    if judge is not None and judge.on and (None in out or len(set(x for x in out if x is not None)) < len([x for x in out if x is not None])):
        user = ("REFERENCE ITEMS:\n" + "\n".join(f"- r{i}: {x}" for i, x in enumerate(gold_order))
                + "\n\nAGENT ITEMS (in the agent's order):\n" + "\n".join(f"- a{j}: {x}" for j, x in enumerate(agent_order))
                + '\n\nMatch each agent item to the reference item that names the same thing (same region, season, '
                  'variable, product or category), or null. Each reference item can be used once. '
                  'Return {"map": {"a<j>": "r<i>" or null}}')
        got = judge.ask_json(JUDGE_SYSTEM, user).get("map", {})
        out = []
        for j in range(len(agent_order)):
            v = got.get(f"a{j}")
            out.append(int(v[1:]) if isinstance(v, str) and v[1:].isdigit() and int(v[1:]) < len(gold_order) else None)
    seen, dedup = set(), []
    for x in out:                                          # an item named twice counts once, at its first position
        dedup.append(x if x not in seen else None); seen.add(x)
    return dedup


def ranking_score(gold_order, agent_order, judge=None):
    """Partial credit = share of gold item pairs that the agent puts in the same order (Kendall-style pair
    agreement). A pair with an item the agent left out counts as wrong. A fully reversed order scores 0;
    for a two-item ranking this is simply right (1) or wrong (0)."""
    if not agent_order:
        return 0.0, []
    idx = align_ranking(gold_order, [str(a) for a in agent_order], judge)
    pos = {g: p for p, g in enumerate(x for x in idx if x is not None)}
    n = len(gold_order)
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    if not pairs:
        return float(0 in pos), idx
    agree = sum(1 for i, j in pairs if i in pos and j in pos and pos[i] < pos[j])
    return agree / len(pairs), idx


def labelled_a3(gold, sub):
    """The agent's A3 with numbered report entries labelled by what was asked, so the judge does not guess
    what "3": ["spring", "winter"] means (e.g. which end of a ranking comes first)."""
    a3 = dict(sub.get("A3", {}))
    outs = gold.get("task", {}).get("requested_outputs", [])
    rep = a3.get("report") or {}
    lab = {}
    for k, v in rep.items():
        if str(k).isdigit() and 1 <= int(k) <= len(outs):
            o = outs[int(k) - 1]
            lab[f"({k}) {o['description']}" + (f" [{o['unit']}]" if o.get("unit") else "")] = v
        else:
            lab[str(k)] = v
    a3["report"] = lab
    return a3


def extract_with_judge(gold_results, sub, judge, gold_item):
    """Ask the judge to find, for each gold result, what the agent reported (value / direction / ordering / text)."""
    user = ("REFERENCE RESULTS:\n" + "\n".join(
        f"- {g['key']} ({g['type']}): {g['quantity']}" + (f" [unit: {g.get('unit')}]" if g.get("unit") else "")
        for g in gold_results)
        + "\n\nAGENT RESULTS:\n" + json.dumps(labelled_a3(gold_item, sub), ensure_ascii=False, indent=1)
        + '\n\nFor each reference key, report what the AGENT says about that same quantity, converted to the '
          'reference unit if needed. Do not use the reference to fill gaps; use null if the agent does not report it. '
          'Return {"found": {"<key>": {"value": <number|null>, "direction": "<increase|decrease|no significant change|null>", '
          '"ordering": [..] | null, "text": "<agent statement or null>"}}}')
    return judge.ask_json(JUDGE_SYSTEM, user).get("found", {})


def judge_patterns_and_conclusions(gold, sub, judge, patterns):
    def concl(c):
        line = f"- {c['id']}: {c['statement']}"
        ctx = c.get("context") or c.get("conditions")          # "conditions": v2 items
        if ctx:
            line += f"\n    context: {ctx}"
        if c.get("variables"):
            line += f"\n    variables: {'; '.join(c['variables'])}"
        if c.get("relationship"):
            line += f"\n    relationship: {c['relationship']}"
        return line
    user = ("REFERENCE SPATIAL / FIGURE RESULTS:\n" + "\n".join(f"- {g['key']}: {g['statement']}" for g in patterns)
            + "\n\nREFERENCE CONCLUSIONS:\n" + "\n".join(concl(c) for c in gold["A3"].get("conclusions", []))
            + "\n\nAGENT RESULTS AND CONCLUSIONS:\n" + json.dumps(labelled_a3(gold, sub), ensure_ascii=False, indent=1)
            + '\n\nScore each spatial/figure result 2 (same key features), 1 (partly), 0 (absent or different). '
              'For each conclusion, check whether the agent states the same relationship, between the same variables, '
              'in the same context. Read each report entry with the meaning given in its label (for example, which end of '
              'a ranking comes first); do not reinterpret it to fit the reference. If the agent\'s own conclusions '
              'state the opposite of a reference conclusion, label it "contradicted". '
              'Label it "supported" (all three match), "partial" (relationship right but context '
              'or variables partly off), "contradicted" (opposite relationship) or "missing". '
              'Return {"patterns": {"<key>": {"score": 0|1|2, "why": ""}}, "conclusions": {"<id>": {"label": "", "why": ""}}}')
    return judge.ask_json(JUDGE_SYSTEM, user)


def score_a3(gold, sub, judge):
    requested = {o["key"] for o in gold.get("task", {}).get("requested_outputs", [])}
    gres = gold["A3"]["results"]
    a3 = sub.get("A3", {})
    report = {str(k): v for k, v in (a3.get("report") or {}).items()}
    order = [o["key"] for o in gold.get("task", {}).get("requested_outputs", [])]
    for i, k in enumerate(order, 1):                          # answers given under their number in the question
        if str(i) in report and k not in report:
            report[k] = report[str(i)]
    sub_by_key = {g["key"]: from_report(g, report[g["key"]]) for g in gres if g["key"] in report}
    for r in a3.get("results", []):                         # v1 submissions: keyed result objects
        if isinstance(r, dict) and r.get("key") and r["key"] not in sub_by_key:
            sub_by_key[r["key"]] = r
    need = [g for g in gres if canon_type(g) != "pattern" and g["key"] not in sub_by_key]
    found = extract_with_judge(need, sub, judge, gold) if need and judge.on else {}
    per = []
    for g in gres:
        t = canon_type(g)
        row = {"key": g["key"], "type": t, "requested": g["key"] in requested, "score": None}
        if t != "pattern":
            s = sub_by_key.get(g["key"]) or found.get(g["key"])
            if t == "numeric":
                row["numeric_class"] = g.get("numeric_class", "sensitive")
            if s is None and not judge.on:
                row["note"] = "not reported by key and judge off"
            elif t == "numeric":
                row.update(agent=(s or {}).get("value"), score=numeric_score(g, (s or {}).get("value")))
                if row["numeric_class"] == "subjective":           # the paper's own judgement call: shown, never scored
                    row.update(reference_only=True, reference_score=row["score"], score=None)
            elif t == "ranking":
                agent_order = (s or {}).get("ordering") or []
                sc, aligned = ranking_score(g["ordering"], agent_order, judge)
                row.update(agent=agent_order, aligned=aligned, score=sc)
            else:
                row.update(agent=(s or {}).get("direction"),
                           score=float(canon_dir((s or {}).get("direction")) == canon_dir(g["direction"])))
        elif not judge.on:
            row["note"] = "LLM judge off"
        per.append(row)

    patterns = [g for g in gres if canon_type(g) == "pattern"]
    concl = gold["A3"].get("conclusions", [])
    cres = []
    if judge.on and (patterns or concl):
        j = judge_patterns_and_conclusions(gold, sub, judge, patterns)
        for row in per:
            if row["type"] == "pattern":
                p = j.get("patterns", {}).get(row["key"], {})
                row.update(score=(p.get("score") if p.get("score") in (0, 1, 2) else 0) / 2, why=p.get("why"))
        lab = {"supported": 1.0, "partial": 0.5, "contradicted": 0.0, "missing": 0.0}
        for c in concl:
            cj = j.get("conclusions", {}).get(c["id"], {})
            cres.append({"id": c["id"], "label": cj.get("label", "missing"), "score": lab.get(cj.get("label"), 0.0), "why": cj.get("why")})

    by_type = {t: r3(mean([r["score"] for r in per if r["type"] == t])) for t in RES_TYPES}
    res_score = mean([r["score"] for r in per if r["type"] != "numeric"])   # numbers are reported separately
    num_score = mean([r["score"] for r in per if r["type"] == "numeric"])
    concl_score = mean([c["score"] for c in cres]) if cres else None
    return {"results_score": r3(res_score), "conclusions_score": r3(concl_score),
            "numbers_score": r3(num_score), "by_type": by_type,
            "per_result": per, "per_conclusion": cres}


# ----------------------------------------------------------------------------- run-log check
def read_log(sub, logs_dir):
    """The run log: runs/logs/<item_id>.log (via --logs), else artifacts.log (a file path or the log text itself)."""
    if logs_dir:
        p = Path(logs_dir) / f"{sub.get('item_id')}.log"
        if p.exists():
            return p.read_text(encoding="utf-8", errors="ignore")
    log = (sub.get("artifacts") or {}).get("log")
    if not log:
        return None
    try:
        p = Path(log)
        if len(log) < 1024 and p.exists():
            return p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        pass
    return str(log)


def squash(s):
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def check_log(gold, log):
    """Look in the run log for signs that the agent used the source paper (as PaperBench and EXP-Bench do).
    'source_accessed': the paper's DOI or one of its URLs appears (a fetch, a download, a citation lookup);
    the item scores 0. 'title_seen': only the title appears (e.g. in a search result list); flagged for a
    human to look at, not zeroed. 'clean', or 'no_log' when the submission has no log."""
    if log is None:
        return {"status": "no_log", "hits": []}
    low = log.lower()
    src = gold.get("source", {})
    doi = str(src.get("doi") or "").lower()
    hard = []
    if doi:
        suffix = doi.split("/", 1)[-1]                       # e.g. s41598-018-31838-z, rs18091302: also in publisher URLs
        for form in (doi, doi.replace("/", "%2f"), suffix if len(suffix) >= 8 else ""):
            if form and form in low:
                hard.append(f"doi:{form}")
    for u in [src.get("oa_url")] + list(src.get("other_urls", [])):
        k = url_key(u)
        if k and "/" in k and k in low:
            hard.append(f"url:{k}")
    if hard:
        return {"status": "source_accessed", "hits": sorted(set(hard))}
    t = squash(src.get("title"))
    if len(t) >= 30 and t[:60] in squash(log):
        return {"status": "title_seen", "hits": ["title"]}
    return {"status": "clean", "hits": []}


def zero_item(rec):
    """Set every part to 0."""
    rec["A1_data"].update(f1=0.0)
    for row in rec["A1_data"].get("per_dataset", []):
        if row.get("fields"):
            row["fields"] = {k: (None if v is None else 0.0) for k, v in row["fields"].items()}
    rec["A2_method"]["score"] = 0.0
    rec["A3_answer"].update(results_score=0.0, conclusions_score=0.0, numbers_score=0.0)


# ----------------------------------------------------------------------------- main
def load_jsonl(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gold", required=True)
    ap.add_argument("--sub", required=True, help="agent submissions, one JSON per line with item_id")
    ap.add_argument("--judge", default="none", help="none | anthropic:<model> | openai:<model>")
    ap.add_argument("--out", default=None)
    ap.add_argument("--logs", default=None, help="folder of run logs named <item_id>.log (else artifacts.log in the submission)")
    ap.add_argument("--workers", type=int, default=6, help="items scored in parallel when the judge is on")
    ap.add_argument("--require-log", action="store_true", help="score 0 when a submission has no run log")
    args = ap.parse_args()

    judge = Judge(args.judge)
    gold = {g["item_id"]: g for g in load_jsonl(args.gold)}
    subs = {s["item_id"]: s for s in load_jsonl(args.sub)}
    def score_one(iid, g):
        s = subs.get(iid, {})
        a1 = score_a1(g, s, judge)
        a2 = score_a2(g, s, judge)
        rec = {"item_id": iid, "submitted": iid in subs,
               "A1_data": a1, "A2_method": a2, "A3_answer": score_a3(g, s, judge)}
        rec["log_check"] = check_log(g, read_log(s, args.logs)) if iid in subs else {"status": "no_submission", "hits": []}
        if rec["log_check"]["status"] == "source_accessed" or (args.require_log and rec["log_check"]["status"] == "no_log"):
            zero_item(rec)
            rec["zeroed"] = rec["log_check"]["status"]
        return rec

    with ThreadPoolExecutor(max_workers=args.workers if judge.on else 1) as ex:
        items = list(ex.map(lambda kv: score_one(*kv), gold.items()))
    for rec in items:
        print(f"{rec['item_id']}: A1 F1={rec['A1_data']['f1']} | "
              f"A2={rec['A2_method']['score']} | A3 results={rec['A3_answer']['results_score']} "
              f"conclusions={rec['A3_answer']['conclusions_score']} numbers={rec['A3_answer']['numbers_score']} | log={rec['log_check']['status']}")
        for row in rec["A1_data"].get("per_dataset", []):
            if row.get("fields"):
                print(f"    A1 attributes, {row['gold']}: " + " ".join(f"{k}={v}" for k, v in row["fields"].items()))
    summary = {"n_items": len(items), "n_submitted": sum(i["submitted"] for i in items), "judge": args.judge,
               "log_check": {k: sum(i["log_check"]["status"] == k for i in items)
                             for k in ("clean", "title_seen", "source_accessed", "no_log", "no_submission")},
               "judge_usage": judge.usage if judge.on else None}
    print("SUMMARY", json.dumps(summary))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        json.dump({"summary": summary, "submission": args.sub, "items": items}, open(args.out, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
