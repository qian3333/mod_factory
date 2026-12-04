from .defined import sentence


ANSWERS = {"rows": {"label": sentence(50), "reply": sentence(180)}, "min_rows": 2, "max_rows": 4}


def topic_errors(prompt, answers):
    words = [prompt, *(v for row in answers for v in row.values())]
    if any(any(ch in word for ch in "_'|~") for word in words):
        return ["选项和问题不得含单引号、下划线、竖线或波浪线。"]
    if len({row["label"] for row in answers}) != len(answers):
        return ["同一问题中的选项须互不重复。"]
    return []


def topic(prompt, answers):
    parts = [prompt]
    for row in answers:
        parts.extend([row["label"], row["reply"]])
    return "$y '" + "_".join(parts) + "'"
