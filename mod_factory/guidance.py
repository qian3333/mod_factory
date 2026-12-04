"""按已选择的 Skill 收集候选引文，检查模型的逐目标复核结果。"""
from . import wiki
from .content import valid_text
from .intent import PROJECT_PRICE_FIELDS, quote_positions
from .skill_catalog import check_skill_matches


def skill_matches(goals):
    matches = {}
    for goal in goals:
        for match in goal["skills"]:
            matches.setdefault(match["id"], match)
    return list(matches.values())


def add_lookup(goal, query):
    """保留每次查询的顺位。补查时已有候选保持原 ID。"""
    try:
        result = wiki.search(query, goal["module"], limit=3)
    except (ValueError, OSError, KeyError) as error:
        result = {"status": "unavailable", "hint": str(error), "sources": []}
    lookups = [*goal["lookups"], {k: v for k, v in result.items() if k != "sources"} | {"query": query}]
    candidates = {(c["url"], c["excerpt"]): c for c in goal["candidates"]}
    for rank, source in enumerate(result["sources"], 1):
        key = (source["url"], source["excerpt"])
        c = candidates.get(key)
        if c is None:
            c = {**source, "id": f"{goal['id']}.{len(candidates) + 1}", "ranks": [],
                 "snapshot": result["snapshot"], "edition": result["edition"], "license": result["license"]}
        candidates[key] = {**c, "ranks": [*c["ranks"], {"lookup": len(lookups), "rank": rank, "match": source["match"]}]}
    return {**goal, "lookups": lookups, "candidates": list(candidates.values())}


def citable(candidate):
    return any(rank["match"] != "module" for rank in candidate["ranks"])


def review_issues(review, row, modules):
    key = row["id"]
    fields = {"goal", "decision", "citations", "reason"}
    if review.get("decision") == "rematch":
        fields.add("replacement")
    if set(review) != fields:
        return [f"{key} 须含 goal、decision、citations、reason。仅 rematch 添加 replacement。"]
    issues = []
    choice, refs = review["decision"], review["citations"]
    if choice not in ("accept", "skill_only", "exclude", "clarify", "unsupported", "rematch") or not valid_text(review["reason"], 500):
        issues.append(f"{key} 须给出有效的决定及具体理由。")
    if choice == "rematch":
        change = review["replacement"]
        if (not isinstance(change, dict) or set(change) != {"meaning", "module", "skills"}
                or not valid_text(change["meaning"], 500) or not isinstance(change["module"], str)
                or change["module"] not in modules or not change["skills"]):
            return [f"{key} 的 replacement 须写明修正后的含义，选择可用模块及其 Skill。"]
        issues.extend(check_skill_matches(change["skills"], modules[change["module"]].SKILL_CANDIDATES, f"{key}.replacement.skills"))
    if not isinstance(refs, list) or bool(refs) != (choice == "accept"):
        return issues + [f"{key} 只有 accept 可以且必须列出引文。"]
    available = {c["id"]: c["excerpt"] for c in row["candidates"] if citable(c)}
    for ref in refs:
        if not isinstance(ref, dict) or set(ref) != {"id", "quote"} or not isinstance(ref["id"], str):
            return issues + [f"{key} 的每个引文须含候选 id 和逐字原文 quote。"]
        excerpt = available.pop(ref["id"], None)
        quote = ref["quote"]
        if (excerpt is None or not isinstance(quote, str) or not any(ch.isalnum() for ch in quote)
                or quote not in excerpt):
            issues.append(f"{key} 只能引用本目标的一条具体候选一次，quote 须逐字出自该段。")
    return issues


def validated_reviews(result, batch, modules, previous=None):
    previous = previous or {}
    if not isinstance(result, dict) or set(result) != {"reviews"} or not isinstance(result["reviews"], list):
        return dict(previous), ["须返回含 reviews 数组的对象。"]
    goals = {g["id"]: g for g in batch}
    valid, seen, issues = {}, set(), []
    for review in result["reviews"]:
        key = review.get("goal") if isinstance(review, dict) else None
        if not isinstance(key, str) or key not in goals:
            issues.append("复核结果须指定本批次的目标 ID。")
        elif key in seen:
            valid.pop(key, None)
            issues.append(f"{key} 的复核结果重复。每项目标只能提交一个决定。")
        else:
            seen.add(key)
            if key in previous:
                continue
            errors = review_issues(review, goals[key], modules)
            if errors:
                issues.extend(errors)
            else:
                valid[key] = review
    missing = [key for key in goals if key not in seen and key not in previous]
    if missing:
        issues.append(f"缺少以下目标的复核：{', '.join(missing)}。")
    valid.update(previous)
    if issues and valid:
        issues.append(f"已保留 {', '.join(valid)} 的决定。修复时可只提交尚未通过的目标。")
    return valid, issues


def reviewed_goal(row, decision, reason, citations=(), replacement=None):
    candidates = {c["id"]: c for c in row["candidates"]}
    sources = []
    for ref in citations:
        candidate = candidates.pop(ref["id"])
        sources.append({k: candidate[k] for k in ("id", "title", "section", "revision", "url", "raw_file",
                                                  "snapshot", "edition", "license")}
                       | {"excerpt": ref["quote"]})
    goal = {k: v for k, v in row.items() if k not in ("query", "lookups", "candidates")}
    if replacement:
        goal.update(replacement)
        goal["review_action"] = "rematch"
        decision = "skill_only"
    if decision in ("exclude", "clarify", "unsupported"):
        goal.update(kind=decision, meaning=reason, skills=[])
    return goal | {
        "decision": decision, "reason": reason, "sources": sources, "unused_candidates": list(candidates),
        "lookup_status": [lookup["status"] for lookup in row["lookups"]],
    }


def planning_intent(intent, record):
    fields = ("quote", "meaning", "kind", "module", "skills")
    return {**intent, "goals": [{k: g[k] for k in fields} for g in record["goals"]]}


def for_task(record, module, quotes, goal_ids=(), task_key=None):
    claimed = quote_positions(record["request"], quotes)
    goals = []
    for goal in record["goals"]:
        matches_quote = not claimed.isdisjoint(quote_positions(record["request"], [goal["quote"]]))
        if goal["decision"] == "exclude" and (goal["module"] in (None, module) or matches_quote):
            goals.append(goal)
        elif (goal["decision"] in ("accept", "skill_only") and goal["module"] == module and matches_quote
              and (not goal_ids or goal["id"] in goal_ids)):
            goals.append(goal)
    scoped = {"mode": record["mode"], "module": module, "request": "\n".join(quotes), "goals": goals}
    ids = {g["id"] for g in goals}
    if "prices" in record:
        scoped["prices"] = [p for p in record["prices"] if p["entry"] in ids]
    if task_key is not None and "gameplay_conditions" in record:
        audit = record["gameplay_conditions"]
        results = [r for r in audit["results"] if r["task"] == task_key]
        scoped["gameplay_conditions"] = {"results": results, "unverified": [
            note for note in audit["unverified"] if note["goal"] in ids]}
    return scoped


def project_scope_issues(record, nodes, gaps, prices=()):
    issues = []
    assigned = set()
    for node in nodes:
        scope = for_task(record, node.module.KEY, node.goals, node.goal_ids)
        positives = [g["id"] for g in scope["goals"] if g["decision"] in ("accept", "skill_only")]
        invalid = set(node.goal_ids).difference(positives)
        if invalid:
            issues.append(f"{node.key} 的 goal_ids {sorted(invalid)} 须属于本模块并对应任务原文中的实现目标。")
        if not positives:
            issues.append(f"{node.key} 缺少已选 {node.module.KEY} Skill 的实现目标。")
        for price in prices:
            if price["entry"] not in positives or price["field"] == "context":
                continue
            field = PROJECT_PRICE_FIELDS.get(node.module.KEY, {}).get(price["field"])
            if field is None or node.spec.get(field) != price["value"]:
                issues.append(f"{node.key} 的 {field or price['field']} 须符合原文 {price['evidence']!r} 指定的 "
                              f"{price['value']}。请核对目标归属与价格。")
        assigned.update(positives)
    goal_ranges = {g["id"]: quote_positions(record["request"], [g["quote"]]) for g in record["goals"]}
    uncovered = set()
    for gap in gaps:
        span = quote_positions(record["request"], [gap["goal"]])
        related = {g["id"] for g in record["goals"] if g["decision"] != "exclude" and not goal_ranges[g["id"]].isdisjoint(span)}
        if "goal_ids" in gap:
            declared = set(gap["goal_ids"])
            if not declared.issubset(related) or not declared.isdisjoint(assigned | uncovered):
                issues.append("uncovered.goal_ids 须对应引句中尚未分配的目标。排除项保留为任务约束。")
            related.intersection_update(declared)
        if not related:
            issues.append("uncovered 须对应未实现的目标。排除项应作为任务约束。")
        uncovered.update(related)
    for g in record["goals"]:
        if g["decision"] != "exclude" and g["id"] not in assigned and g["id"] not in uncovered:
            issues.append(f"{g['id']} 尚未分配给对应模块或登记在 uncovered 中。")
    return issues
