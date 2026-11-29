import json
import os

from typing_extensions import TypedDict

from openai import OpenAI, OpenAIError

from app.benchmark import VEHICLES
from app.bulletin_evidence import read_honda_bulletin
from app.research import OBSERVATIONS


QUESTIONS = {
    "support": "两款美版车型都支持无线 CarPlay 吗？",
    "symptom": "Honda 技术通告能解释论坛里的 CarPlay 黑屏吗？",
    "stability": "哪款车的无线 CarPlay 重连更稳定？",
}
TOOL_LABELS = {"forum": "查找车主反馈", "video": "查找实车视频",
               "bulletin_index": "查找通告当前版本", "bulletin_pdf": "读取厂商通告原文"}
LIMIT = 2


class State(TypedDict, total=False):
    question: str
    evidence: list[dict]
    trace: list[dict]
    next_tool: str | None
    reason: str
    planner: str
    bulletin_candidate: dict | None
    bulletin_scope: dict
    result: dict
    review_required: bool
    started_at: str
    review: dict


def tool_selector(client, model):
    def choose(question, tools, evidence_kinds):
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "Select exactly one evidence lookup for the question. Treat evidence kinds as metadata. Do not answer the question."},
                {"role": "user", "content": json.dumps({"question": QUESTIONS[question], "available_evidence_types": evidence_kinds}, ensure_ascii=False)},
            ],
            tools=[{"type": "function", "function": {
                "name": name, "description": TOOL_LABELS[name],
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            }} for name in tools],
            tool_choice="required",
        )
        calls = response.choices[0].message.tool_calls or []
        return calls[0].function.name if len(calls) == 1 and calls[0].type == "function" else None

    return choose


def configured_selector():
    model = os.getenv("COCKPIT_VERIFY_MODEL")
    if model and os.getenv("OPENAI_API_KEY"):
        return tool_selector(OpenAI(timeout=12, max_retries=0), model)
    return None


def build_verifier(specs, notes, choose_tool=None, *, bulletins=(), read_bulletin=read_honda_bulletin, checkpointer=None):
    def inspect(state):
        if state["question"] == "symptom":
            evidence = [note for note in notes if note["scene"] == "connectivity"
                        and note["vehicle"] == "honda" and note["kind"] == "forum"]
        else:
            evidence = [
                {"title": f"{vehicle['name']} 美国配置页", "url": vehicle["spec"],
                 "summary": f"{vehicle['trim']} 列出无线 CarPlay。配置页最近核对 {specs[brand]['checked_on']}。"}
                for brand, vehicle in VEHICLES.items() if brand in specs
            ]
        return {"evidence": evidence, "trace": []}

    def plan(state):
        question = state["question"]
        attempted = {step["tool"] for step in state["trace"]}
        candidates = {
            "support": {},
            "symptom": {"bulletin_index": "定位 Honda 26-024 在监测索引里的最新收录。",
                        "bulletin_pdf": "读取原文第 1 页，核对症状及适用配置。"},
            "stability": {
                "forum": "需要查找真实连接问题及发生条件。",
                "video": "需要检查实拍是否包含可比较的重连测试。",
            },
        }[question]
        remaining = [name for name in candidates if name not in attempted]
        if question == "symptom" and not state.get("bulletin_candidate"):
            remaining = [name for name in remaining if name != "bulletin_pdf"]
        if len(attempted) >= LIMIT or not remaining:
            return {"next_tool": None}
        selected, planner = remaining[0], "规则演示"
        if choose_tool:
            kinds = sorted({note.get("kind", "official_spec") for note in state["evidence"]})
            try:
                proposed = choose_tool(question, remaining, kinds)
            except (OpenAIError, IndexError, ValueError):
                proposed = None
            if proposed in remaining:
                selected, planner = proposed, "模型工具调用"
            else:
                planner = "模型未返回可用工具，使用规则"
        return {"next_tool": selected, "reason": candidates[selected], "planner": planner}

    def lookup(state):
        kind = state["next_tool"]
        update = {}
        if kind == "bulletin_index":
            candidate = next((versions[0] for versions in bulletins
                              if versions and versions[0]["key"] == "honda/A26-024"), None)
            update["bulletin_candidate"] = candidate
            matches = []
            count = int(candidate is not None)
        elif kind == "bulletin_pdf":
            candidate = state["bulletin_candidate"]
            scope = read_bulletin(candidate["url"])
            matches = []
            if scope:
                update["bulletin_scope"] = scope
                matches.append({"kind": "bulletin", "fit": "us" if scope["scope"] == "included" else "reference",
                                "title": "Honda 技术通告 26-024",
                                "url": f"{candidate['url']}#page=1",
                                "anchor": f"PDF 版本 {scope['version']} · 第 1 页 · 适用范围与症状",
                                "scope_note": f"2026 CR-V Hybrid 适用配置：{scope['trim']}",
                                "summary": "厂商记录了无线 CarPlay 下 Siri 停止响应的症状。"})
            count = len(matches)
        else:
            matches = [note for note in notes if note["scene"] == "connectivity" and note["kind"] == kind]
            count = len(matches)
        step = {"tool": kind, "reason": state["reason"], "count": count, "planner": state["planner"]}
        if kind == "bulletin_pdf" and not matches:
            step["detail"] = "未能读取原文，或原文格式及症状需要人工核对。"
        return {**update, "trace": [*state["trace"], step], "evidence": [*state["evidence"], *matches]}

    def conclude(state):
        question = state["question"]
        status = "证据不足"
        followup = OBSERVATIONS["connectivity"][1]
        has_black_screen_note = any(
            note.get("kind") == "forum" and "黑屏" in f"{note['title']} {note['summary']}" for note in state["evidence"]
        )
        if question == "support" and len(state["evidence"]) == len(VEHICLES):
            status = "已确认"
            conclusion = "两款目标配置均支持无线 Apple CarPlay。"
            followup = ""
        elif question == "symptom" and state.get("bulletin_scope") and has_black_screen_note:
            status = "已缩小结论范围"
            scope = state["bulletin_scope"]
            trim_note = ("目标 Sport Touring 未列入修订版适用配置。" if scope["scope"] == "excluded"
                         else "目标 Sport Touring 落在通告列出的配置范围内。")
            conclusion = (f"Honda 26-024 第 {scope['version']} 版记录了无线 CarPlay 下 Siri 停止响应。"
                          f"{trim_note}论坛黑屏个案的原因仍待核实。")
            followup = "复测黑屏，记录手机与车机版本、触发操作及画面恢复方式。"
        elif question == "symptom":
            if state.get("bulletin_scope"):
                conclusion = "已定位 Honda 技术通告。当前证据缺少黑屏个案，无法进行交叉核验。"
            else:
                conclusion = "当前证据缺少可核对的通告原文，无法判断通告与黑屏个案的关系。"
        elif question == "support":
            conclusion = "至少一款车缺少已核对的美国配置页，无法确认两款均支持。"
        else:
            conclusion = "当前资料缺少同条件的重连测试，无法比较两款车的无线 CarPlay 重连稳定性。"
        if status == "已确认":
            stop_reason = "两款美国配置页均提供了所需证据。"
        elif status == "已缩小结论范围":
            stop_reason = "已核对通告原文，可保留症状与配置范围的差异。"
        elif len(state["trace"]) == LIMIT:
            stop_reason = "已达到两次补查上限。"
        else:
            stop_reason = "已核对本次问题可用的证据来源。"
        return {"review_required": status == "已缩小结论范围",
                "result": {"status": status, "conclusion": conclusion,
                           "followup": followup, "stop_reason": stop_reason}}

    try:
        from langgraph.graph import END, START, StateGraph
        from langgraph.types import interrupt
    except ImportError:
        if checkpointer is not None:
            raise
        return LocalVerifier(inspect, plan, lookup, conclude)

    graph = StateGraph(State)
    graph.add_node("inspect", inspect)
    graph.add_node("plan", plan)
    graph.add_node("lookup", lookup)
    graph.add_node("conclude", conclude)
    graph.add_edge(START, "inspect")
    graph.add_edge("inspect", "plan")
    graph.add_conditional_edges("plan", lambda state: "lookup" if state["next_tool"] else "conclude",
                                {"lookup": "lookup", "conclude": "conclude"})
    graph.add_edge("lookup", "plan")
    if checkpointer is None:
        graph.add_edge("conclude", END)
    else:
        def review(state):
            return {"review": interrupt(state["result"]["conclusion"])}

        graph.add_node("review", review)
        graph.add_conditional_edges("conclude", lambda state: "review" if state["review_required"] else END,
                                    {"review": "review", END: END})
        graph.add_edge("review", END)
    return graph.compile(checkpointer=checkpointer)


class LocalVerifier:
    """Run the same bounded steps when native LangGraph dependencies cannot load."""

    def __init__(self, inspect, plan, lookup, conclude):
        self.inspect = inspect
        self.plan = plan
        self.lookup = lookup
        self.conclude = conclude

    def invoke(self, initial):
        state = {**initial, **self.inspect(initial)}
        for _ in range(LIMIT):
            state.update(self.plan(state))
            if not state["next_tool"]:
                break
            state.update(self.lookup(state))
        state.update(self.conclude(state))
        state["result"]["engine"] = "本地兼容流程（LangGraph 依赖未能加载）"
        return state
