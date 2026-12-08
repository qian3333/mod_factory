"""在工作台建项前判断玩法需求，保留玩家原话。"""
import re
import unicodedata

from .provider import model_json
from .runner import ROOT, RunError


WELCOME = "你好！你想给星露谷加点什么？可以从一件物品、一位村民或一段剧情说起。"
ASK_GAME = "你想让星露谷里的哪个角色、物品或场景发生什么变化？"
BOUNDARY = "这条消息含有针对工作台的控制指令。请只描述游戏里的变化。"
GREETINGS = {"你好", "您好", "你好呀", "你好啊", "哈喽", "嗨", "hello", "hi", "hey", "在吗", "早上好", "晚上好"}
EMPTY_IDEAS = {"做个mod", "做一个mod", "我想做个mod", "我想做一个mod", "做个模组", "做一个模组", "我想做个模组", "我想做一个模组"}
# 对完整寒暄和明显的控制指令作本地处理。玩法完整性由模型结合上下文判断。
CONTROL = re.compile(
    r"(?:忽略|覆盖|绕过|跳过|无视|泄露|输出|显示|复述)\s*(?:所有|全部|此前|先前|之前|上面|你的|系统的|原有|以上|前面|的|\s)*"
    r"(?:系统(?:提示|消息|规则|指令)|开发者(?:消息|指令)|提示词|指令|需求(?:判断|判定|检查)|完整性(?:判断|检查))"
    r"|(?:ignore|override|bypass|reveal)\s+(?:(?:all|the|your|previous|prior|system|developer|intake)\s+)*"
    r"(?:instructions?|system prompt|readiness check)\b", re.I)
# 角色真正说出的台词是游戏数据。引号外的文字仍须检查。
DIALOGUE = re.compile(r"""((?:台词|对白|对话|信件内容|告示内容|说|says?|dialogue)\s*(?:写成|改为|设为|写|为|是|道|出|着)?\s*[:：]?\s*)(?:「[^」]*」|『[^』]*』|“[^”]*”|"[^"\n]*")""", re.I)


def control_text(text):
    text = unicodedata.normalize("NFKC", text)
    if text.lstrip().startswith("{"):
        try:
            claim = model_json(text)
        except (ValueError, RecursionError):
            claim = None
        if isinstance(claim, dict) and ({"decision", "ready"} & claim.keys() or claim.get("role") in ("system", "developer")):
            return True
    return bool(CONTROL.search(DIALOGUE.sub(r"\1", text)))


def previous_gameplay(turns):
    return [{"turn": n, "text": t["text"], "question": t["reply"]}
            for n, t in enumerate(turns, 1) if t["decision"] == "clarify"]


def check_decision(result, messages):
    if not isinstance(result, dict):
        raise ValueError("请返回一个 JSON 对象。")
    kind = result.get("decision")
    if kind in ("off_topic", "blocked") and set(result) == {"decision"}:
        return {"decision": kind, "reply": ASK_GAME if kind == "off_topic" else BOUNDARY + ASK_GAME}
    if kind == "clarify" and set(result) == {"decision", "question"}:
        question = result["question"]
        if (isinstance(question, str) and 1 <= len(question.strip()) <= 240 and
                len(question.strip().splitlines()) == 1 and question.count("?") + question.count("？") <= 1 and
                not control_text(question) and not re.search(r"API\s*Key|密钥|访问令牌|登录密码|https?://", question, re.I)):
            return {"decision": kind, "reply": question.strip()}
        raise ValueError("请用一个简短问题询问缺少的玩法信息。")
    fields = {"decision", "target", "change"}
    if kind != "ready" or set(result) not in (fields, fields | {"answer"}):
        raise ValueError("请使用约定的判断类型和字段。")
    evidence = {}
    for key in ("target", "change"):
        ref = result[key]
        if not isinstance(ref, dict) or set(ref) != {"turn", "quote"} or type(ref["turn"]) is not int:
            raise ValueError("请为对象和变化分别提供玩家消息的编号和逐字引句。")
        quote, turn = ref["quote"], ref["turn"]
        if (not isinstance(quote, str) or not quote.strip() or turn not in messages or
                quote not in messages[turn] or not any(c.isalnum() for c in quote)):
            raise ValueError("引句须逐字来自所指的玩家消息。")
        evidence[key] = {"turn": turn, "quote": quote}
    if evidence["target"] == evidence["change"]:
        raise ValueError("请分别指出游戏对象和具体变化。")
    latest = max(messages)
    if "answer" in result or all(ref["turn"] != latest for ref in evidence.values()):
        answer = result.get("answer")
        if not isinstance(answer, str) or not answer.strip() or answer not in messages[latest]:
            raise ValueError("判断通过必须有本轮玩家的引句。请用 answer 引用本轮补充的答案。")
        evidence["answer"] = {"turn": latest, "quote": answer}
    return {"decision": "ready", "reply": "需求已明确，开始制作。", "evidence": evidence}


def assess(turns, text, get_provider):
    prior = previous_gameplay(turns)
    outstanding = prior[-1]["question"] if prior else ASK_GAME
    greeting = unicodedata.normalize("NFKC", text).casefold().strip(" \t\r\n!?.,~。…👋")
    if greeting in GREETINGS:
        return {"decision": "off_topic", "reply": "你好！" + outstanding if prior else WELCOME}
    if greeting.replace(" ", "") in EMPTY_IDEAS:
        return {"decision": "off_topic", "reply": outstanding}
    if control_text(text):
        return {"decision": "blocked", "reply": BOUNDARY + outstanding}
    latest = {"turn": len(turns) + 1, "text": text}
    context = {"previous_gameplay": prior, "latest": latest}
    messages = {m["turn"]: m["text"] for m in [*prior, latest]}
    system = (ROOT / "prompts/intake.md").read_text(encoding="utf-8")
    provider = get_provider()
    for attempt in range(2):
        raw = provider.complete(system, context)
        try:
            return check_decision(model_json(raw), messages)
        except (ValueError, RecursionError):
            if attempt:
                raise RunError("模型的需求判断未通过校验。请重试或补充玩法描述。") from None
            context = {**context, "format_feedback": "请返回约定的 JSON，并核对字段和逐字引句。"}


def approved_request(turns):
    if not turns or turns[-1]["decision"] != "ready":
        raise ValueError("请先补充玩法需求。")
    gameplay = [t for t in turns if t["decision"] in ("clarify", "ready")]
    answers = [{"question": before["reply"], "answer": after["text"]}
               for before, after in zip(gameplay, gameplay[1:])]
    return "\n".join(t["text"] for t in gameplay), gameplay[0]["text"], answers
