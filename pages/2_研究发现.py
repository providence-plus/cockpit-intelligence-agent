import sqlite3

import streamlit as st

from app.finding_report import matrix_markdown, render_report, scope_line, summary, vehicle_name
from app.findings import ATTRIBUTES, DATA, FindingStore, content_hash, display_archives, import_display


VIEWS = ("竞品报告", "功能矩阵", "证据审计")


def show_report(finding):
    st.subheader("核心结论")
    for line in summary(finding):
        st.write(line)
    st.caption(finding.verification_status)
    st.subheader("场景观察")
    st.write(finding.scenario)
    refs = {ref.id: ref for ref in finding.evidence}
    for variant, column in zip(finding.variants, st.columns(len(finding.variants))):
        with column:
            st.markdown(f"**{vehicle_name(variant)}**")
            st.caption(scope_line(variant))
            observations = [item for item in finding.observations if item.variant_id == variant.id]
            if not observations:
                st.write("这次调查暂无可展示的静态画面。")
            for observation in observations:
                for evidence_id in observation.evidence_refs:
                    ref = refs[evidence_id]
                    if ref.kind != "原图 OCR":
                        st.write(observation.description)
                        st.link_button("查看操作说明", str(ref.url))
                        continue
                    try:
                        body = (DATA / "evidence-objects" / ref.sha256).read_bytes()
                        if content_hash(body) != ref.sha256:
                            raise ValueError("hash mismatch")
                    except (OSError, ValueError):
                        st.warning("归档原图缺失或哈希校验失败。")
                    else:
                        st.image(body, caption=f"{ref.publisher} · {ref.kind}", width="stretch")
                    st.write(observation.description)
                    st.link_button("查看原始图证", str(ref.scope_source or ref.url))
    st.subheader("产品启示")
    for item in finding.experience_implications + finding.recommendations:
        st.write(item)
    st.subheader("待补证据")
    for gap in finding.gaps:
        st.write(gap)
    st.download_button("下载这一版报告", render_report(finding), file_name=f"{finding.id}-v{finding.revision}.md")


def show_audit(finding):
    st.subheader("证据与核验")
    variants = {variant.id: vehicle_name(variant) for variant in finding.variants}
    for ref in finding.evidence:
        with st.expander(f"{variants[ref.variant_id]} · {ref.kind} · {ref.applicability}"):
            st.write(f"来源组 · {ref.origin_group}")
            st.caption(ref.anchor)
            for claim in finding.claims:
                if ref.id in claim.evidence_refs:
                    st.caption(f"关联规格 · {ATTRIBUTES[claim.attribute]} · {claim.status}")
            if ref.text:
                st.write(ref.text)
            st.link_button("查看原始来源", str(ref.url))
            st.code(ref.sha256, language=None)
            if ref.original_scope or ref.words:
                st.json({"原始车型范围": ref.original_scope, "OCR 文字与坐标": ref.words}, expanded=False)
    with st.expander("调查工具轨迹"):
        for step in finding.trace:
            st.write(f"{step['tool']} · {step['planner']}")


st.title("研究发现")
store = FindingStore()
with st.expander("从既有调查导入"):
    archives = display_archives()
    if archives:
        task = st.selectbox("调查归档", archives)
        if st.button("导入研究发现"):
            try:
                imported = import_display(task, store)
            except (ValueError, KeyError, ArithmeticError, sqlite3.Error) as error:
                st.error(f"归档暂无法导入。{error}")
            else:
                st.session_state["selected_finding_version"] = (imported.id, imported.revision)
                st.query_params.update({"finding": imported.id, "revision": str(imported.revision)})
                st.success(f"已保存版本 {imported.revision}。相同内容会复用已有版本。")
    else:
        st.info("请先在证据调查页完成一次调查。")

versions = store.versions()
if not versions:
    st.info("导入一份已完成的调查即可查看报告、矩阵和审计。")
    st.stop()

requested = (st.query_params.get("finding"), st.query_params.get("revision"))
version_labels = {(finding_id, str(revision)): (finding_id, revision) for finding_id, revision in versions}
if any(requested) and requested not in version_labels:
    st.error("找不到链接中的研究发现版本。")
    if st.button("打开最近保存的版本"):
        latest_id, latest_revision = versions[0]
        st.query_params.update({"finding": latest_id, "revision": str(latest_revision)})
        st.rerun()
    st.stop()
active = version_labels.get(requested, versions[0])
selected = st.selectbox("研究发现版本", versions, index=versions.index(active),
                        format_func=lambda item: f"{item[0]} · 版本 {item[1]}", key="selected_finding_version")
finding = store.get(*selected)
st.header(finding.question)
st.caption(f"研究发现 {finding.id} · 版本 {finding.revision} · 调查 {finding.task_id}")
requested_view = st.query_params.get("view")
view = st.radio("查看方式", VIEWS, index=VIEWS.index(requested_view) if requested_view in VIEWS else 0,
                horizontal=True, key="selected_finding_view")
if selected != active or requested not in version_labels or requested_view != view:
    st.query_params.update({"finding": finding.id, "revision": str(finding.revision), "view": view})
if view == "竞品报告":
    show_report(finding)
elif view == "功能矩阵":
    st.subheader("功能矩阵 · 屏幕配置")
    st.markdown(matrix_markdown(finding))
    for line in summary(finding):
        st.write(line)
else:
    show_audit(finding)
