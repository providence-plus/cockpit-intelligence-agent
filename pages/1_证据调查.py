import json
import sqlite3
import subprocess
from contextlib import closing
from uuid import uuid4

import streamlit as st

from app.findings import FindingStore, from_display_audit
from app.us_display_audit import DATA, OCR_LABELS, TOOL_NAMES, digest, evidence_path, report, run

st.title("美国车型显示系统证据调查")
st.caption("2026 Honda CR-V Sport Touring Hybrid 与 Hyundai Tucson Hybrid Limited")
pending = st.query_params.get("task")
if st.button("继续上次调查" if pending else "从已采集原件开始调查"):
    task = pending or uuid4().hex
    st.query_params["task"] = task
    with st.spinner("正在读取配置页并核对仪表原图与媒体证据"):
        try:
            run(task)
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError):
            st.error(f"来源读取或 OCR 暂时失败。请检查已采集的原件并重试，任务编号 {task}。")
        else:
            del st.query_params["task"]
database = DATA / "display-audits.sqlite3"
if not database.is_file():
    st.info("运行调查以查看证据。")
    st.stop()
with closing(sqlite3.connect(database)) as db:
    rows = db.execute("SELECT id, result FROM audits ORDER BY rowid DESC").fetchall()
if not rows:
    st.stop()
records = dict(rows)
task = st.selectbox("调查记录", list(records))
result = json.loads(records[task])
store = FindingStore()
create_finding = st.button("将此归档转为研究发现")
finding = None
try:
    candidate = from_display_audit(task, result)
    finding = store.save(candidate) if create_finding else store.match(candidate)
except (ValueError, KeyError, ArithmeticError, sqlite3.Error) as error:
    if create_finding:
        st.error(f"归档暂无法导入。{error}")
if finding is not None:
    st.page_link("pages/2_研究发现.py", label=f"打开研究发现 · 版本 {finding.revision}",
                 query_params={"finding": finding.id, "revision": str(finding.revision), "view": "证据审计"})
document = report(result)
st.markdown("\n".join(line for line in document.splitlines() if line.startswith("|")))
st.subheader("并排看仪表")
photos = {item["brand"]: item for item in result["evidence"] if "words" in item}
for brand, title, column in zip(("honda", "hyundai"), ("Honda 官方仪表图", "Cars.com 实车照 · Tucson Limited"), st.columns(2)):
    with column:
        if brand not in photos:
            st.caption("该次调查尚无这款车的仪表图。")
            continue
        photo = photos[brand]
        try:
            body = evidence_path(photo["sha256"]).read_bytes()
            if digest(body) != photo["sha256"]:
                raise ValueError("hash mismatch")
        except (OSError, ValueError):
            st.warning("归档图片缺失或校验失败。")
        else:
            st.image(body, caption=title)
        labels = [word["text"] for word in photo["words"] if word["text"] in OCR_LABELS[brand]]
        st.caption("可辨文字 · " + (", ".join(labels) or "待人工确认"))
        st.link_button("查看图片出处和适用范围", photo["scope_source"])
st.subheader("证据来源")
st.caption("Cars.com 的实车图与视频来自同一横评。Honda 的图和配置页均为厂商资料。")
for e in result["evidence"]:
    with st.expander(f"{e['brand']} · {e['kind']}"):
        st.link_button("查看来源", e["url"])
        if "agreement" in e:
            st.write("配置页与独立实车测评记录一致。" if e["agreement"] else "配置页与实车测评记录存在差异。")
        st.json(e, expanded=False)
st.subheader("待补证据")
for gap in result["gaps"]:
    st.write(gap)
st.subheader("工具调用轨迹")
for step in result["trace"]:
    st.write(f"{TOOL_NAMES[step['tool']]} · {step['planner']}")
st.download_button("下载本次场景报告", document, file_name="us-display-audit.md")
