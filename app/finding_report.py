"""Report and matrix projections of one saved research finding."""
from app.findings import ATTRIBUTES, SCOPE_AXES


def scope_line(variant):
    market = {"US": "美国", "CA": "加拿大", "CN": "中国"}.get(variant.market, variant.market)
    return f"{market} · {variant.model_year} · {variant.powertrain} · 软件版本 {variant.software_version or '待核'}"


def vehicle_name(variant):
    model = variant.model.removesuffix(" Hybrid") if variant.trim.endswith(" Hybrid") else variant.model
    return f"{model} {variant.trim}"


def matrix_rows(finding):
    claims = {(claim.variant_id, claim.attribute): claim for claim in finding.claims}
    for attribute, title in ATTRIBUTES.items():
        yield title, [claims.get((variant.id, attribute)) for variant in finding.variants], finding.differences.get(attribute)


def summary(finding):
    lines = []
    if finding.scope_diff:
        axis = SCOPE_AXES[finding.scope_diff.axis]
        lines.append(f"对照{axis}条件下的官方屏幕规格，差值按右侧减左侧计算。")
    if finding.configuration_changes:
        labels = "、".join(f"{ATTRIBUTES[change.attribute]} {change.before:g} → {change.after:g} {change.unit}"
                         for change in finding.configuration_changes)
        lines.append(f"两版官网配置列出的规格有变化。{labels}。实际车辆是否变化仍待核对。")
    if finding.focus == "cn_voice":
        if finding.verification_status == "独立实测一致":
            lines.append("复合口令已有两车各自的独立实测支持，执行结果及依据见下方。")
        elif finding.verification_status == "存在冲突":
            lines.append("同范围的相关证据存在冲突，待复核原件和软件版本。")
        else:
            lines.append("副驾同一口令能否同时改变温度和风量，仍待两车同条件实测。")
        lines.append("配置、手册和视频元数据的适用范围可在证据审计中查看。")
        if finding.voice_media:
            latest = finding.voice_media[-1]
            added = "、".join(f"{check.label}（{check.status} · {check.reading}）"
                             for check in latest.checks if check.status != "待核")
            model = next(variant.model for variant in finding.variants if variant.id == latest.variant_id)
            detail = f"更新单帧读数 · {added}。" if added else "全部检查点仍待核。"
            lines.append(f"最近补证从版本 {latest.base_revision} 继续复核 {model}。{detail}")
    elif finding.scenarios:
        lines.append("本轮对照语音复合指令、调温与前挡除雾、首次无线连接与重连。评分待同条件实测。")
    if finding.focus == "controls":
        manual = next((ref for ref in finding.evidence if ref.kind == "官方操作说明" and ref.applicability == "匹配"), None)
        lines.append((manual.text if manual else "Honda 的仪表操作说明本轮待核。")
                     + "Tucson Limited 的操作路径仍需取证，两车切换步骤与耗时待同条件实测。")
    if finding.differences:
        changes = "、".join(f"{ATTRIBUTES[key]} {value:+g} 英寸" for key, value in finding.differences.items())
        first, second = finding.variants
        lines.append(f"按厂商配置对照，{second.model} 相对 {first.model} 的规格差为 {changes}。")
    if finding.verification_status == "存在冲突":
        lines.append("部分规格与独立测评存在冲突，相应差值待复核。")
    elif any(claim.status == "独立测评一致" for claim in finding.claims):
        lines.append("部分厂商规格与独立实车测评一致，核验状态可在功能矩阵查看。")
    if finding.agent_review:
        labels = {"pending": "待人工审核", "confirm": "已核准当前证据状态", "defer": "保留待实测",
                  "supplement": "补证后已恢复", "reject": "已驳回所选证据"}
        review = finding.agent_review
        lines.append(f"{labels[review.status]}。{review.note or review.reason}")
    return lines


def matrix_markdown(finding):
    evidence = {ref.id: ref for ref in finding.evidence}
    lines = ["| 项目 | " + " | ".join(vehicle_name(variant) for variant in finding.variants) + " |",
             "| --- | " + " | ".join("---" for _ in finding.variants) + " |"]
    for title, row, _ in matrix_rows(finding):
        values = []
        for claim in row:
            if claim is None:
                values.append("证据不足")
                continue
            refs = " · ".join(f"[依据 {i}]({evidence[ref].url})" for i, ref in enumerate(claim.evidence_refs, 1))
            values.append(f"{claim.value:g} {claim.unit} · {claim.status} · {refs}")
        lines.append(f"| {title} | " + " | ".join(values) + " |")
    if finding.focus == "controls":
        values = []
        for variant in finding.variants:
            ref = next((item for item in finding.evidence if item.variant_id == variant.id and
                        item.kind == "官方操作说明" and item.applicability == "匹配"), None)
            values.append(f"[厂商操作说明]({ref.url})" if ref else "操作资料待补")
        lines.append("| 仪表操作 | " + " | ".join(values) + " |")
    return "\n".join(lines)


def coverage_markdown(finding):
    if not finding.coverage:
        return ""
    refs = {item.id: item for item in finding.evidence}
    lines = ["| 维度 | " + " | ".join(vehicle_name(variant) for variant in finding.variants) + " | 待验证 |",
             "| --- | " + " | ".join("---" for _ in finding.variants) + " | --- |"]
    for row in finding.coverage:
        values = []
        for variant in finding.variants:
            notes = []
            for cell in row.cells:
                if cell.variant_id != variant.id:
                    continue
                text = " ".join(cell.text.split()).replace("|", "\\|")
                links = " ".join(f"[依据]({refs[ref].url})" for ref in cell.evidence_refs)
                notes.append(f"{cell.level} · {text} {links}")
            values.append(" / ".join(notes) if notes else "资料不足")
        lines.append(f"| {row.title} | " + " | ".join(values) + f" | {row.gap} |")
    return "\n".join(lines)


def scenarios_markdown(finding, evidence):
    lines = ["", "## 同题体验比较", "", "评分待同条件实测。"]
    for scene in finding.scenarios:
        lines.extend(["", f"### {scene.title}", "", f"共同条件 · {scene.protocol}", ""])
        for variant in finding.variants:
            lines.extend([f"**{vehicle_name(variant)}**", ""])
            assessments = [item for item in finding.assessments if item.variant_id == variant.id] if scene.dimension == "voice" else []
            for item in assessments:
                sources = [evidence[key] for key in item.evidence_refs]
                links = " · ".join(f"[{ref.publisher}]({ref.url})（{ref.anchor}）" for ref in sources if ref.url)
                lines.append(f"- {item.label} · {item.value or item.status}" + (f" · {links}" if links else ""))
            observations = [item for item in scene.observations if item.variant_id == variant.id]
            if not observations and not assessments:
                lines.append("资料不足。")
            for item in observations:
                sources = (evidence[key] for key in item.evidence_refs)
                links = " · ".join(
                    f"[{ref.kind}]({ref.url})（{ref.anchor} · {ref.applicability}）"
                    + (f" · [来源页]({ref.scope_source})" if ref.scope_source else "")
                    for ref in sources
                )
                lines.append(f"- {item.description} {links}")
            lines.append("")
        lines.append(f"待验证 · {scene.next_check}")
    return lines


def voice_media_markdown(finding, evidence, image_url):
    lines = ["", "## 副驾语音补证记录", "",
             "单帧可读内容记录在对应车型下。拍摄范围、连续过程和任务结果仍需复核。"]
    vehicles = {variant.id: variant for variant in finding.variants}
    for media in reversed(finding.voice_media):
        ref = evidence[media.evidence_id]
        vehicle = vehicle_name(vehicles[media.variant_id])
        lines.extend(["", f"### {vehicle} · 基于版本 {media.base_revision}", "",
                      f"{ref.anchor} · {media.method} · 适用性 {ref.applicability}",
                      f"软件版本（提交记录） {media.software_version or '待核'}", "", ref.text, ""])
        if ref.url:
            lines.append(f"[打开原始来源]({ref.url})")
        if media.image_mime and image_url:
            lines.append(f"[查看归档截图]({image_url(ref.id)})")
        lines += [f"- {check.label} · {check.status} · {check.reading}" for check in media.checks]
    return lines


def scope_diff_markdown(finding, original_url):
    names = [f"{variant.market} {variant.model_year} · {variant.trim}" for variant in finding.variants]
    claims = {(claim.variant_id, claim.attribute): claim for claim in finding.claims}
    evidence = {ref.id: ref for ref in finding.evidence}
    lines = [f"| 项目 | {names[0]} | {names[1]} | 核对结果 |", "| --- | --- | --- | --- |"]
    for row in finding.scope_diff.rows:
        cells = []
        for variant in finding.variants:
            claim = claims.get((variant.id, row.attribute))
            if claim is None:
                cells.append("资料不足")
                continue
            links = " · ".join(
                f"[{evidence[key].anchor}]({original_url(key) if original_url else evidence[key].url})"
                for key in claim.evidence_refs)
            cells.append(f"{claim.value:g} {claim.unit} · {links}")
        status = row.status + (f" · {row.delta:+g} 英寸" if row.delta else "")
        lines.append(f"| {ATTRIBUTES[row.attribute]} | {' | '.join(cells)} | {status} |")
    return lines


def render_report(finding, *, image_url=None, capture_url=None, region_url=None, original_url=None):
    evidence = {ref.id: ref for ref in finding.evidence}
    lines = [f"# {' '.join(finding.question.split())}", "", f"研究发现 {finding.id} · 版本 {finding.revision}",
             "", "## 核心结论", "", *summary(finding), "", "## 车型与范围", "",
             *(f"- {vehicle_name(variant)} · {scope_line(variant)}" for variant in finding.variants)]
    if finding.configuration_changes:
        lines += ["", "## 官网规格变动", ""]
        for change in finding.configuration_changes:
            variant = next(item for item in finding.variants if item.id == change.variant_id)
            anchors = [f"第 {revision} 版原件" for revision in (change.before_revision, change.after_revision)]
            if capture_url:
                anchors = [f"[{label}]({capture_url(change.source, revision)})" for label, revision in
                           zip(anchors, (change.before_revision, change.after_revision))]
            lines.append(f"- {vehicle_name(variant)} · {ATTRIBUTES[change.attribute]} "
                         f"{change.before:g} → {change.after:g} {change.unit} · {' · '.join(anchors)}")
    if finding.scope_diff:
        lines += ["", "## 官网规格差异", "", *scope_diff_markdown(finding, original_url)]
    elif finding.claims:
        lines += ["", "## 功能矩阵", "", matrix_markdown(finding)]
    if finding.coverage:
        lines += ["", "## 维度覆盖", "", coverage_markdown(finding)]
    if finding.scenarios:
        lines += scenarios_markdown(finding, evidence)
    if finding.voice_media:
        lines += voice_media_markdown(finding, evidence, image_url)
    if finding.visual_analysis:
        lines += ["", "## 图片观察", "", "模型观察保留对应原图和画面区域，供人工复核。"]
        for analysis in finding.visual_analysis:
            ref = evidence[analysis.evidence_id]
            lines += ["", f"**{ref.anchor}** · {analysis.model} · {analysis.status}"]
            for index, detail in enumerate(analysis.observations):
                region = f" · [查看画面区域]({region_url(ref.id, index)})" if region_url else ""
                lines.append(f"- {detail.detail}{region}")
    if finding.observations or (not finding.scope_diff and not finding.scenarios
                                and not any(step["tool"] == "monitor_change" for step in finding.trace)):
        lines += ["", "## 场景观察", "", finding.scenario, ""]
    for observation in finding.observations:
        variant = next(variant for variant in finding.variants if variant.id == observation.variant_id)
        for ref_id in observation.evidence_refs:
            ref = evidence[ref_id]
            lines.append(f"- {vehicle_name(variant)} · {observation.description} [{ref.kind}]({ref.url})")
    lines += ["", "## 产品启示", "", *finding.experience_implications, "", *finding.recommendations,
              "", "## 待补证据", "", *(f"- {gap}" for gap in finding.gaps), "", "## 证据与方法", ""]
    lines.extend(f"- {f'[{ref.kind} · {ref.publisher}]({ref.url})' if ref.url else f'{ref.kind} · {ref.publisher}'}"
                 f" · {ref.anchor} · 适用范围 {ref.applicability} · 来源组 {ref.origin_group}"
                 + (f" · [监测第 {ref.capture.revision} 版原件]({original_url(ref.id)}) · 采集 {ref.capture.acquired_at} UTC"
                    if ref.capture and original_url else "")
                 + (f" · {ref.text}" if ref.applicability == "不匹配" and ref.text else "")
                 for ref in finding.evidence)
    if finding.focus in {"cn_voice", "scope_diff"}:
        lines += ["", "## 调查轨迹", ""]
        lines.extend(f"- {step.get('query') or step['reason']} · {step['outcome']}" for step in finding.trace)
    return "\n".join(lines) + "\n"
