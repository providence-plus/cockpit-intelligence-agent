import os
from datetime import datetime, timedelta, timezone
from html import escape

import httpx
import streamlit as st

from app.benchmark import VEHICLES, load_snapshot, refresh_specs, save_hyundai_dimensions
from app.bulletins import ARCHIVE
from app.research import FIT, KINDS, OBSERVATIONS, REVIEW_DECISIONS, SCENES, build_report, load_evidence, markdown_text, save_evidence
from app.reviews import configured_review_queue
from app.verification import QUESTIONS, TOOL_LABELS, build_verifier, configured_selector


INTELLIGENCE_API = os.getenv("COCKPIT_INTELLIGENCE_API", "http://127.0.0.1:8001").rstrip("/")
CHINA_TIME = timezone(timedelta(hours=8))


def show_bulletins():
    st.subheader("情报动态")
    try:
        response = httpx.get(f"{INTELLIGENCE_API}/bulletins", timeout=2)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError):
        st.caption("通告监测服务暂未连接。")
        return []

    st.caption(f"NHTSA 厂商通告索引 · 每日 {data['check_time']}（中国时间） · 历史收录按通告发布日期显示。")
    last = data["last_run"]
    if data["last_success"]:
        success = datetime.fromisoformat(data["last_success"]).astimezone(CHINA_TIME)
        st.caption(f"最近成功检查（中国时间） · {success:%Y-%m-%d %H:%M}")
    if last and last["error"]:
        st.warning("本次检查失败，继续展示已入库的通告。" if data["last_success"]
                   else "本次检查失败，暂无成功收录。")
    elif last:
        st.caption(f"本次检查新增 {last['added']} 份通告，收录 {last['revised']} 个修订版本。")

    for versions in data["bulletins"]:
        current = versions[0]
        vehicle = VEHICLES[current["vehicle"]]
        label = f"{current['number']} · {vehicle['name']} · {current['issued_on']} · {len(versions)} 个版本"
        with st.expander(label):
            st.caption("厂商技术资料 · 车型范围来自索引，具体配置和修复条件以通告原文为准。")
            st.markdown(f"[查看最新通告 PDF]({current['url']}) · [NHTSA 索引]({ARCHIVE})")
            st.write(markdown_text(" ".join(current["summaries"])))
            if len(versions) > 1:
                previous = versions[1]
                st.markdown(f"[上一版 PDF（{previous['issued_on']}）]({previous['url']})")
                if previous["summaries"] == current["summaries"]:
                    st.caption("索引摘要一致，原文细节需核验。")
                else:
                    st.write(f"**上一版索引摘要** · {markdown_text(' '.join(previous['summaries']))}")
            if len(versions) > 2:
                st.markdown(" · ".join(f"[原文 {item['issued_on']}]({item['url']})" for item in versions[2:]))
    if last and not data["bulletins"]:
        st.caption("当前没有已收录的目标车型座舱通告。")
    return data["bulletins"]


def show_verification_evidence(run):
    st.caption("本次直接使用已有证据。" if not run["trace"] else f"补查 {len(run['trace'])} 次")
    st.write(f"停止原因 · {run['result']['stop_reason']}")
    for step in run["trace"]:
        st.write(f"**{TOOL_LABELS[step['tool']]}** · {step['planner']} · 找到 {step['count']} 条。{step['reason']}")
        if step.get("detail"):
            st.caption(step["detail"])
    for source in run["evidence"]:
        st.markdown(f"[{markdown_text(source['title'])}](<{source['url']}>)")
        if "kind" in source:
            scope = source.get("scope_note") or FIT[source["fit"]]
            st.caption(markdown_text(" · ".join(filter(None, (KINDS[source["kind"]], scope, source["anchor"])))))
        st.write(markdown_text(source["summary"]))


def show_reviews(queue, reviews):
    if not reviews:
        return
    st.subheader("人工审核")
    for item in reviews:
        review = item["review"]
        status = "待审核" if item["pending"] else REVIEW_DECISIONS[review["decision"]]
        started_at = datetime.fromisoformat(item["started_at"]).astimezone(CHINA_TIME)
        label = f"{status} · {item['question_label']} · {started_at:%m-%d %H:%M:%S}"
        with st.expander(label, expanded=item["pending"]):
            st.write(f"**机器初稿** · {item['result']['conclusion']}")
            if review:
                if review["note"]:
                    review_label = "人工修订" if review["decision"] == "revise" else "审核意见"
                    st.write(f"**{review_label}** · {markdown_text(review['note'])}")
            else:
                with st.form(f"review-{item['id']}"):
                    decision = st.selectbox("审核决定", tuple(REVIEW_DECISIONS), format_func=REVIEW_DECISIONS.get)
                    note = st.text_area("审核意见（修订结论时必填）", max_chars=500)
                    if st.form_submit_button("保存审核决定"):
                        try:
                            queue.decide(item["id"], decision, note)
                        except ValueError as error:
                            st.warning(str(error))
                        else:
                            st.rerun()
            with st.expander("查看本次核验的证据"):
                show_verification_evidence(item)


st.set_page_config(page_title="座舱竞品对标", layout="wide")
st.markdown("""
<style>
.stMainBlockContainer {max-width: 1120px; padding-top: 1.6rem;}
.st-key-honda-visual img, .cockpit-illustration {
    width: 100%; aspect-ratio: 16 / 9; object-fit: contain; background: #edf1f7; border-radius: .55rem;
}
.cockpit-illustration {display:grid; place-items:center; padding: 9%; box-sizing:border-box;}
.cockpit-illustration div {display:grid; grid-template-columns:1fr 1fr; gap: 3px; width:100%; padding:.5rem;
    background:#182433; border-radius:.6rem; box-shadow: 0 8px 18px #1520302a;}
.cockpit-illustration span {display:grid; place-items:center; gap:.3rem; color:#f6f8fc; text-align:center;
    background:#26364a; padding:.75rem .3rem; border-radius:.28rem; font-size:.82rem;}
.cockpit-illustration strong {font-size:clamp(1.0rem, 3vw, 1.8rem); font-weight:650;}
[data-testid="stMetricValue"] {font-variant-numeric: tabular-nums;}
</style>
""", unsafe_allow_html=True)

st.title("座舱竞品对标")
st.caption("美国市场 · 2026 年款 · 紧凑型混动 SUV")
records = load_snapshot()
config_action, report_action, monitor_action = st.columns(3)
download_slot = report_action.empty()
view = st.radio("查看维度", ("中控与仪表", "手机互联"), horizontal=True)
scene = "controls" if view == "中控与仪表" else "connectivity"

if config_action.button("核对 Honda 配置", help="Hyundai 的屏幕尺寸在对应车型卡片下人工录入。"):
    with st.spinner("正在读取 Honda 配置页…"):
        records, reports = refresh_specs(records)
        st.session_state["refresh_result"] = reports

if monitor_action.button("检查最新通告", type="primary"):
    try:
        with st.spinner("正在检查 NHTSA 通告索引…"):
            response = httpx.post(f"{INTELLIGENCE_API}/bulletins/refresh", timeout=35)
        if response.status_code == 409:
            st.info("检查正在运行，稍后刷新页面即可查看结果。")
        else:
            response.raise_for_status()
    except httpx.HTTPError:
        st.warning("暂时无法连接通告监测服务。")

for brand, report in st.session_state.get("refresh_result", {}).items():
    st.caption(f"{VEHICLES[brand]['name']} · {report}")

for (brand, vehicle), column in zip(VEHICLES.items(), st.columns(2)):
    spec = records[brand]
    with column, st.container(border=True):
        st.subheader(vehicle["name"])
        st.caption(vehicle["trim"])
        with st.container(key=f"{brand}-visual"):
            if brand == "honda":
                st.image(vehicle["photo"], caption=vehicle["photo_caption"], width="stretch")
            else:
                st.markdown(f'<div class="cockpit-illustration" role="img" aria-label="Tucson 并排双屏布局示意">'
                            f'<div><span>数字仪表<strong>{escape(spec["cluster"])}″</strong></span>'
                            f'<span>中控触屏<strong>{escape(spec["display"])}″</strong></span></div></div>', unsafe_allow_html=True)
                st.caption("Tucson Limited · 根据已核对配置绘制的布局示意")
        if view == "中控与仪表":
            center, cluster = st.columns(2)
            center.metric("中控触屏", f"{spec['display']}″")
            cluster.metric("数字仪表", f"{spec['cluster']}″")
            st.write(f"车机导航 · {vehicle['nav']}")
            st.write(vehicle["display_use"])
        else:
            st.markdown("**无线 Apple CarPlay · 无线 Android Auto**")
            st.write(vehicle["use"])
        with st.expander("查看官方证据"):
            st.markdown(f"[美国配置页]({vehicle['spec']}) · [{vehicle['guide_label']}]({vehicle['guide']})")
            if brand == "honda":
                st.markdown(f"[官方图片出处]({vehicle['photo_source']})")
            st.caption(f"屏幕尺寸最近核对 · {spec.get('size_checked_on', spec['checked_on'])}")
            if brand == "hyundai":
                with st.form("hyundai-dimensions"):
                    center, cluster = st.columns(2)
                    display_size = center.number_input("中控英寸", 1.0, 60.0, float(spec["display"]), step=0.1)
                    cluster_size = cluster.number_input("仪表英寸", 1.0, 60.0, float(spec["cluster"]), step=0.1)
                    if st.form_submit_button("保存已人工核对的尺寸"):
                        save_hyundai_dimensions(records, display_size, cluster_size)
                        st.rerun()

st.subheader("对标发现")
if scene == "controls":
    with st.container(border=True):
        st.markdown("**中控屏幕尺寸**")
        honda, hyundai = records["honda"], records["hyundai"]
        gap = float(hyundai["display"]) - float(honda["display"])
        if gap:
            larger = "Tucson" if gap > 0 else "CR‑V"
            st.write(f"{honda['display']}″ 对 {hyundai['display']}″，{larger} 的中控屏对角线大 {abs(gap):.1f} 英寸。")
        else:
            st.write("两款配置的中控屏尺寸相同。")
        st.write("**产品启示** · 界面布局评审需要同时关注常用入口、地图内容和可读性。")
        st.caption("官方配置 · 尺寸已核对 · 强光可读性与地图缩放待实测")
else:
    st.write("两款配置都支持双平台无线互联。")
observation, followup = OBSERVATIONS[scene]
with st.container(border=True):
    st.markdown("**空调操作**" if scene == "controls" else "**无线互联与重连**")
    st.write(observation)
    st.write("**产品启示** · 把常用任务的操作次数和误触纳入对比。" if scene == "controls"
             else "**产品启示** · 将首次配对和重新上车的体验分开验证。")
    st.caption("实车评测与官方资料" if scene == "controls" else "官方配置、技术通告与车主反馈 · 稳定性未确认")
    st.caption(followup)

bulletins = show_bulletins()

st.subheader("调研证据")
with st.expander("录入论坛、视频或实测资料"):
    with st.form("research-source", clear_on_submit=True):
        left, right = st.columns(2)
        vehicle_key = left.selectbox("车型", list(VEHICLES), format_func=lambda key: VEHICLES[key]["name"])
        kind_key = right.selectbox("证据类型", list(KINDS), format_func=KINDS.get)
        scene_options = list(SCENES)
        scene_key = left.selectbox("使用场景", scene_options, index=scene_options.index(scene), format_func=SCENES.get)
        scope = right.selectbox("适用范围", list(FIT), index=1, format_func=FIT.get)
        title = st.text_input("标题", max_chars=120)
        url = st.text_input("来源链接", max_chars=2000)
        anchor = st.text_input("时间点或原文位置", help="例如 22:55、主帖或评测第 3 段。", max_chars=100)
        summary = st.text_area("证据摘记", max_chars=500)
        if st.form_submit_button("保存证据"):
            try:
                saved = save_evidence({
                    "vehicle": vehicle_key, "scene": scene_key, "kind": kind_key, "fit": scope,
                    "title": title, "url": url, "anchor": anchor, "summary": summary,
                })
                if saved:
                    st.success(f"已保存到「{SCENES[scene_key]}」。")
                else:
                    st.info("这条来源及位置已录入。")
            except ValueError as error:
                st.warning(str(error))

evidence = load_evidence()
for brand, vehicle in VEHICLES.items():
    st.write(f"**{vehicle['name']}**")
    for note in evidence:
        if note["scene"] == scene and note["vehicle"] == brand:
            st.markdown(f"[{markdown_text(note['title'])}](<{note['url']}>)")
            context = " · ".join(filter(None, (KINDS[note["kind"]], FIT[note["fit"]], note["anchor"])))
            st.caption(markdown_text(context))
            st.write(markdown_text(note["summary"]))

st.subheader("核验一条结论")
question = st.selectbox("核验问题", list(QUESTIONS), index=2, format_func=QUESTIONS.get)
queue = configured_review_queue()
if st.button("开始核验"):
    with st.spinner("正在核对证据…"):
        selector = configured_selector()
        if question == "symptom":
            try:
                st.session_state["verification"] = queue.start(records, evidence, selector, bulletins=bulletins)
            except ImportError:
                st.warning("当前环境无法初始化持久化审核。")
                st.session_state["verification"] = build_verifier(records, evidence, selector, bulletins=bulletins).invoke({"question": question})
        else:
            st.session_state["verification"] = build_verifier(records, evidence, selector).invoke({"question": question})

verification = st.session_state.get("verification")
if verification and "review_required" in verification and verification["question"] == question:
    result = verification["result"]
    st.caption(result.get("engine", "LangGraph"))
    label = "机器初稿" if verification["review_required"] else result["status"]
    st.markdown(f"**{label}** · {result['conclusion']}")
    if result["followup"]:
        st.write(result["followup"])
    with st.expander("查看补查轨迹与证据"):
        show_verification_evidence(verification)

try:
    reviews = queue.records()
except ImportError:
    reviews = []
    st.warning("当前环境无法读取保存在本地的审核记录。")
show_reviews(queue, reviews)

download_slot.download_button(
    "下载完整对标报告", build_report(records, evidence, bulletins, reviews),
    file_name="us-cockpit-benchmark.md", mime="text/markdown", on_click="ignore",
)
