import os

import httpx
import streamlit as st


API = os.getenv("COCKPIT_API", "http://127.0.0.1:8000").rstrip("/")
SOURCE_NAMES = {"nhtsa": "美国 NHTSA", "transport_canada": "加拿大交通部"}
FEATURES = {
    "instrument_cluster": "数字仪表",
    "infotainment_display": "中控显示",
    "rear_camera_display": "倒车影像显示",
}

st.set_page_config(page_title="Cockpit Intelligence Agent", layout="wide")
st.title("座舱召回情报")
st.caption("Toyota RAV4 · 美国 / 加拿大")

try:
    if st.button("立即采集", type="primary"):
        response = httpx.post(f"{API}/refresh", timeout=180)
        if response.status_code == 409:
            st.info("采集正在进行，稍后刷新页面即可查看结果。")
        else:
            response.raise_for_status()
    response = httpx.get(f"{API}/status")
    response.raise_for_status()
    status = response.json()
    response = httpx.get(f"{API}/recalls")
    response.raise_for_status()
    recalls = response.json()
except httpx.HTTPError:
    st.error("暂时无法连接采集服务。请确认本地 API 已启动。")
    st.stop()

if status["classifier"] == "demo-rules-v1":
    st.info("离线演示使用真实来源快照和关键词规则。")

for (source, label), column in zip(SOURCE_NAMES.items(), st.columns(2)):
    state = status["sources"].get(source, {})
    last_success = state.get("succeeded_at")
    with column:
        st.subheader(label)
        if state.get("error"):
            st.warning(state["error"])
        st.caption(f"最近成功采集（UTC） {last_success}" if last_success else "等待首次成功采集")

pending = sum(record["assessment"] is None for record in recalls)
if pending:
    st.warning(f"{pending} 条记录待筛选，下次采集会重试。")

view = st.radio("筛选结果", ("座舱相关", "全部记录"), horizontal=True)
shown = [record for record in recalls if view == "全部记录" or (record["assessment"] or {}).get("relevant")]
if not shown:
    st.info("当前没有符合筛选条件的记录。")

for record in shown:
    label = SOURCE_NAMES[record["source"]]
    assessment = record["assessment"]
    features = "、".join(FEATURES[feature] for feature in (assessment or {}).get("features", []))
    category = features or ("不相关" if assessment else "待筛选")
    with st.expander(f"{record['campaign_id']} · {label} · {category}"):
        st.text(assessment["reason"] if assessment else "等待筛选")
        st.caption(f"记录版本 {record['version']}")
        st.link_button("查看官方来源", record["url"])
        for evidence in record["records"]:
            brand = evidence.get("Make") or evidence.get("MAKE_NAME_NM") or "Toyota"
            model = evidence.get("Model") or evidence.get("MODEL_NAME_NM") or "RAV4"
            year = evidence.get("ModelYear") or evidence.get("YEAR") or ""
            st.text(f"{year} {brand} {model}".strip())
            st.text(evidence.get("Summary") or evidence.get("COMMENT_ETXT") or "")
