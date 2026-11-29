/* Connects the approved HTML workbench to the local research service. */
const liveWorkbench = (() => {
  const statusNames = {queued: "已排队", running: "调查中", ready: "已完成", review: "待人工审核", failed: "待重试"};
  const hasFinding = job => ["review", "ready"].includes(job.status);
  const toolNames = {instrument_ocr: "识别两车仪表图", media_transcript: "核对实车测评文字稿",
    honda_controls: "补查 Honda 官方仪表操作说明", human_evidence: "人工补证与复核",
    experience_catalog: "关联场景证据摘记", cn_sources: "核对国内车型资料", cn_market_scope: "核对海外规格适用范围",
    cn_targeted_video: "定向补搜实拍", cn_voice_manual: "核对车型语音手册", cn_reflect: "核对证据适用性",
    cn_stop: "判断剩余证据缺口", voice_media_review: "复核语音场景补证",
    display_verify: "核验尺寸、车型与来源", agent_review: "恢复人工审核检查点",
    monitor_change: "读取监测变化的两个原件版本", scope_collect: "读取目标配置列",
    scope_supplement: "补查厂商车型资料", scope_verify: "核对规格差异"};
  const scopeNames = {controls: "仪表操作与显示规格", screens: "显示规格与静态图证",
    experience: "语音、空调与手机互联", cn_voice: "副驾语音任务 · 调温与风量", scope_diff: "CR-V 屏幕规格差异"};
  const marketNames = {CN: "中国", US: "美国", CA: "加拿大", "DE/AT": "德国/奥地利"};
  let jobs = [];
  let currentRefs = new Map();
  let currentVisual = new Map();
  let findingPath = "";
  let generation = 0;
  let active = false;

  const h = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"})[c]);
  const route = (id, view = "report", revision = "") =>
    `#run/${encodeURIComponent(id)}/${view}${revision ? "/" + encodeURIComponent(revision) : ""}`;
  const byStatus = name => statusNames[name] || "状态待确认";
  const title = name => ({report: "竞品报告", matrix: "功能矩阵", audit: "证据审计"})[name];
  const attr = key => ({display: "中控屏", cluster: "驾驶员仪表"})[key] || key;

  async function call(path, options) {
    const response = await fetch(path, options);
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(typeof error.detail === "string" ? error.detail : `服务返回 ${response.status}`);
    }
    return response.json();
  }

  function taskForm() {
    main.innerHTML = `${intro("新建研究", "选择车型样本和要比较的座舱任务。")}
      <form class="task-form" id="live-task">
        <label class="field">研究问题<textarea name="question" required maxlength="350" placeholder="例如，副驾一句话能同时调温和调风量吗？"></textarea></label>
        <div class="field-grid"><label class="field">调查重点<select name="focus">
          <optgroup label="中国 · 2025 小鹏 G9 / 理想 L7">
          <option value="cn_voice">副驾语音 · 调温与风量</option>
          </optgroup>
          <optgroup label="美国 · 2026 CR-V / Tucson">
          <option value="experience">座舱体验 · 语音、空调、手机互联</option>
          <option value="controls">仪表操作 · 查具体控件与步骤</option>
          <option value="screens">显示规格 · 查尺寸与图片</option>
          </optgroup>
          <optgroup label="北美 · Honda CR-V"><option value="scope_diff">规格差异 · 跨市场、年款或配置</option></optgroup>
        </select></label>
        <label class="field" id="scope-axis" hidden>比较维度<select name="axis" disabled>
          <option value="market">市场 · 2026 Sport Hybrid 美版与加版</option>
          <option value="model_year">年款 · 美版 Sport Touring Hybrid 2025 至 2026</option>
          <option value="trim">配置 · 美版 2026 Sport Hybrid 与 Sport Touring Hybrid</option>
        </select></label></div>
        <p class="meta section-note">研究问题会保留在报告中。搜索范围由所选样本和调查重点决定。</p>
        <p class="section-note"><button class="button primary" type="submit">开始调查</button></p>
        <p id="live-message" class="meta section-note" aria-live="polite"></p>
      </form>`;
    const form = document.querySelector("#live-task");
    const scopeAxis = form.elements.namedItem("axis");
    form.elements.namedItem("focus").addEventListener("change", event => {
      scopeAxis.disabled = event.target.value !== "scope_diff";
      scopeAxis.closest("label").hidden = scopeAxis.disabled;
    });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const token = generation;
      const request = Object.fromEntries(new FormData(form));
      request.market = request.focus === "cn_voice" ? "cn" : "us";
      const button = form.querySelector("button");
      const feedback = form.querySelector("#live-message");
      button.disabled = true;
      feedback.textContent = "正在创建调查。";
      try {
        const job = await call("/api/research", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(request)});
        if (token === generation) location.hash = route(job.id);
      } catch (error) {
        feedback.textContent = `暂时无法创建任务。${error.message}。`;
        button.disabled = false;
      }
    });
  }

  function homeJobs() {
    if (!jobs.length) return;
    main.querySelector(".workspace").insertAdjacentHTML("beforebegin", `<section class="group live-jobs">
      <div class="heading-row"><h2>调查记录</h2><a href="#new">新建研究</a></div>
      ${jobs.slice(0, 5).map(job => `<article class="row"><div><h3><a href="${route(job.id)}">${h(job.request.question)}</a></h3>
      <p class="meta">${job.request.focus === "scope_diff" ? "北美 · Honda CR-V 规格对照" :
        job.request.market === "cn" ? "中国 · 2025 · 小鹏 G9 / 理想 L7" : "美国 · 2026 · CR-V / Tucson"}${job.monitor_source ? " · 官网监测" : ""}</p></div>${badge(byStatus(job.status), job.status === "failed")}</article>`).join("")}</section>`);
  }

  function openRef(refId, trigger) {
    const ref = currentRefs.get(refId);
    if (!ref) return;
    const scope = ref.original_scope ?? {};
    const source = ref.scope_source || ref.url;
    const visual = currentVisual.get(refId);
    const scopeText = [marketNames[scope.market] ?? scope.market, scope.model_year, scope.model, scope.trim,
      scope.software_version].filter(Boolean).join(" · ");
    document.querySelector("#evidence-title").textContent = ref.kind;
    document.querySelector("#evidence-body").innerHTML = `<p class="meta">${h(ref.publisher)} · ${h(ref.applicability)}</p>
      ${["原图 OCR", "补证截图 OCR"].includes(ref.kind) ? `<figure><img src="${findingPath}/image/${encodeURIComponent(ref.id)}" alt="本次调查归档的证据原图"></figure>` : ""}
      <dl><dt>资料定位</dt><dd>${h(ref.anchor)}</dd><dt>证据说明</dt><dd>${h(ref.text || "参照报告中的对应观察。")}</dd>
      ${scopeText ? `<dt>${["补证截图 OCR", "视频时间段"].includes(ref.kind) && ref.applicability !== "不匹配"
        ? "提交者标注范围" : "来源适用范围"}</dt><dd>${h(scopeText)}</dd>` : ""}
      <dt>来源组</dt><dd>${h(ref.origin_group)}</dd>
      ${ref.capture ? `<dt>归档版本</dt><dd>监测第 ${h(ref.capture.revision)} 版 · ${h(ref.capture.acquired_at)} UTC</dd>` : ""}</dl>
      ${visual ? `<section class="section-note"><h3>图片观察</h3><p class="meta">${h(visual.model)} · ${h(visual.status)}</p>
        ${visual.observations.map((item, index) => `<p>${h(item.detail)} · <a target="_blank" rel="noopener"
          href="${findingPath}/image/${encodeURIComponent(ref.id)}/region/${index}">查看画面区域</a></p>`).join("")}</section>` : ""}
      ${source ? `<a class="button primary" target="_blank" rel="noopener" href="${h(source)}">查看原始来源 ↗</a>` : ""}
      ${ref.capture || ["官网规格 HTML", "官网规格 PDF"].includes(ref.kind) ? `<a class="button"
        href="${findingPath}/original/${encodeURIComponent(ref.id)}">下载本次归档原件</a>` : ""}
      ${ref.kind.endsWith("图片链接") ? `<a class="button" target="_blank" rel="noopener" href="${h(ref.url)}">打开来源图片 ↗</a>` : ""}`;
    drawer.showModal();
    drawer.addEventListener("close", () => trigger.focus({preventScroll: true}), {once: true});
  }

  function refButton(id, text = "查看依据") {
    return `<button type="button" class="text-action" data-live-ref="${h(id)}">${text}</button>`;
  }

  function matrixView(finding) {
    if (finding.scope_diff) return scopeComparison(finding);
    if (!finding.claims.length && finding.coverage?.length) return coverageView(finding);
    return `<section class="section"><h2>功能矩阵</h2><div class="table-frame" tabindex="0" aria-label="车型功能矩阵"><table>
      <thead><tr><th scope="col">项目</th>${finding.variants.map(v => `<th scope="col">${h(v.model + " " + v.trim)}</th>`).join("")}</tr></thead>
      <tbody>${Object.keys(finding.differences).concat(finding.claims.map(c => c.attribute)).filter((key, i, all) => all.indexOf(key) === i)
        .map(key => `<tr><th scope="row">${h(attr(key))}</th>${finding.variants.map(variant => {
          const claim = finding.claims.find(c => c.variant_id === variant.id && c.attribute === key);
          return claim ? `<td>${h(claim.value)} ${h(claim.unit)} · ${h(claim.status)}<br>
            ${claim.evidence_refs.map((id, i) => refButton(id, `依据 ${i + 1}`)).join(" · ")}</td>` : "<td>资料不足</td>";
        }).join("")}</tr>`).join("")}
      ${finding.focus === "controls" ? `<tr><th scope="row">仪表操作</th>${finding.variants.map(variant => {
        const manual = finding.evidence.find(ref => ref.variant_id === variant.id && ref.kind === "官方操作说明" && ref.applicability === "匹配");
        return manual ? `<td>厂商操作说明 · ${refButton(manual.id)}</td>` : "<td>操作资料待补</td>";
      }).join("")}</tr>` : ""}
      </tbody></table></div></section>${coverageView(finding)}`;
  }

  function coverageView(finding) {
    if (!finding.coverage?.length) return "";
    const verifiedCells = row => new Set(row.cells.filter(cell => ["厂商资料", "车型参数"].includes(cell.level)).map(cell => cell.variant_id)).size;
    const covered = finding.coverage.filter(row => verifiedCells(row)).length;
    const paired = finding.coverage.filter(row => verifiedCells(row) === finding.variants.length).length;
    return `<section class="section"><h2>研究维度与覆盖</h2>
      <p class="meta section-note">${covered} / ${finding.coverage.length} 个维度有厂商资料或配置参数，其中 ${paired} 个已有双车资料。体验结论按各行的待验证项处理。</p>
      <div class="table-frame section-note" tabindex="0" aria-label="全部研究维度"><table>
      <thead><tr><th scope="col">维度</th>${finding.variants.map(v => `<th scope="col">${h(v.model)}</th>`).join("")}<th scope="col">待验证</th></tr></thead>
      <tbody>${finding.coverage.map(row => `<tr><th scope="row">${h(row.title)}</th>${finding.variants.map(variant => {
        const cells = row.cells.filter(cell => cell.variant_id === variant.id);
        return `<td>${cells.length ? cells.map(cell => `<p><span class="meta">${h(cell.level)}</span> · ${h(cell.text)}
          ${cell.evidence_refs.map(id => refButton(id)).join(" · ")}</p>`).join("") : "<span class='meta'>资料不足</span>"}</td>`;
      }).join("")}<td class="meta">${h(row.gap)}</td></tr>`).join("")}</tbody></table></div></section>`;
  }

  function reportView(finding, findingsSummary) {
    return `<section class="section"><h2>核心结论</h2><div class="headline">
      ${findingsSummary.map(line => `<p>${h(line)}</p>`).join("")}</div></section>
      ${configurationChanges(finding)}
      ${finding.scope_diff ? scopeComparison(finding) : ""}
      ${voiceMediaView(finding)}
      ${scenarioView(finding)}
      ${coverageView(finding)}
      ${finding.observations.length || (!finding.scope_diff && !finding.scenarios?.length && !finding.trace.some(step => step.tool === "monitor_change")) ? `<section class="section"><h2>场景观察</h2><p>${h(finding.scenario)}</p>
        <div class="compare-grid">${finding.variants.map(variant => {
          const observations = finding.observations.filter(o => o.variant_id === variant.id);
          return `<article class="vehicle"><h3>${h(variant.model + " " + variant.trim)}</h3><p class="meta">${h(variant.model_year)} · 软件版本待核</p>
            ${observations.map(item => item.evidence_refs.map(id => {
              const ref = currentRefs.get(id);
              return `<div class="finding-row">
                ${ref?.kind === "原图 OCR" ? `<figure><button class="image-button" data-live-ref="${h(id)}" aria-label="放大${h(variant.model)}仪表图">
                  <img src="${findingPath}/image/${encodeURIComponent(id)}" alt="${h(variant.model)}仪表归档图"></button>
                  <figcaption>${h(ref.publisher)} · 归档仪表图</figcaption></figure>` : ""}
                <p>${h(item.description)} ${refButton(id)}</p></div>`;
            }).join("")).join("") || "<p>资料待补。</p>"}</article>`;
        }).join("")}</div></section>` : ""}
      <section class="section"><h2>产品启示与待补证据</h2>
        ${finding.recommendations.map(line => `<p>${h(line)}</p>`).join("")}
        <ul>${finding.gaps.map(line => `<li>${h(line)}</li>`).join("")}</ul></section>`;
  }

  function scopeComparison(finding) {
    return `<section class="section"><h2>官网规格差异</h2>
      <div class="table-frame section-note" tabindex="0" aria-label="官网规格差异">
      <table><thead><tr><th scope="col">项目</th>${finding.variants.map(v =>
        `<th scope="col">${h(marketNames[v.market] ?? v.market)} · ${h(v.model_year)}<br>${h(v.trim)}</th>`).join("")}
        <th scope="col">核对结果</th></tr></thead><tbody>
        ${finding.scope_diff.rows.map(row => `<tr><th scope="row">${h(attr(row.attribute))}</th>
          ${finding.variants.map(variant => {
            const claim = finding.claims.find(c => c.variant_id === variant.id && c.attribute === row.attribute);
            return claim ? `<td>${h(claim.value)} ${h(claim.unit)}<br>
              ${claim.evidence_refs.map(id => refButton(id)).join(" · ")}</td>` : "<td>资料不足</td>";
          }).join("")}<td>${h(row.status)}${row.status === "存在差异" ?
            ` · ${Number(row.delta) > 0 ? "+" : ""}${h(row.delta)} 英寸` : ""}</td></tr>`).join("")}
      </tbody></table></div></section>`;
  }

  function configurationChanges(finding) {
    if (!finding.configuration_changes?.length) return "";
    return `<section class="section"><h2>官网规格变动</h2>
      ${finding.configuration_changes.map(change => {
        const vehicle = finding.variants.find(item => item.id === change.variant_id);
        const capture = revision => `/api/sources/${encodeURIComponent(change.source)}/versions/${encodeURIComponent(revision)}/original`;
        return `<article class="row section-note"><div><h3>${h(vehicle.model)} · ${h(vehicle.trim)}</h3>
          <p>${h(attr(change.attribute))} ${h(change.before)} → ${h(change.after)} ${h(change.unit)}</p></div>
          <div class="tools"><a href="${capture(change.before_revision)}">第 ${h(change.before_revision)} 版原件</a>
          <a href="${capture(change.after_revision)}">第 ${h(change.after_revision)} 版原件</a></div></article>`;
      }).join("")}</section>`;
  }

  function voiceMediaView(finding) {
    if (!finding.voice_media?.length) return "";
    return `<section class="section"><h2>副驾语音补证记录</h2>
      <p class="meta">单帧读数与完整语音任务结果分别核对。</p>
      ${[...finding.voice_media].reverse().map(media => {
        const ref = currentRefs.get(media.evidence_id);
        const vehicle = finding.variants.find(item => item.id === media.variant_id);
        return `<article class="group section-note"><h3>${h(vehicle.model)} · ${h(ref.anchor)}</h3>
          <p class="meta">基于版本 ${h(media.base_revision)} · ${h(media.method)} · 适用性 ${h(ref.applicability)}</p>
          <p class="meta">软件版本（提交记录） ${h(media.software_version || "待核")}</p>
          <p class="section-note">${h(ref.text)}</p>
          <dl class="section-note">${media.checks.map(check =>
            `<dt>${h(check.label)}</dt><dd>${h(check.status)} · ${h(check.reading)}</dd>`).join("")}</dl>
          ${refButton(ref.id, media.image_mime ? "查看原图与依据" : "查看视频定位")}</article>`;
      }).join("")}</section>`;
  }

  function scenarioView(finding) {
    if (!finding.scenarios?.length) return "";
    return `<section class="section"><h2>同题体验比较</h2><p class="meta">评分待同条件实测。</p>
      ${finding.scenarios.map(scene => `<article class="group section-note">
        <h3>${h(scene.title)}</h3><p class="meta section-note">${h(scene.protocol)}</p>
        <div class="compare-grid section-note">${finding.variants.map(variant => {
          const items = scene.observations.filter(item => item.variant_id === variant.id);
          const assessments = scene.dimension === "voice" ? (finding.assessments || [])
            .filter(item => item.variant_id === variant.id) : [];
          return `<section class="vehicle"><h4>${h(variant.model + " · " + variant.trim)}</h4>
            ${assessments.map(item => `<div class="section-note"><p><strong>${h(item.label)}</strong> ·
              ${h(item.value || item.status)}</p>${item.evidence_refs.map(id => refButton(id)).join("")}</div>`).join("")}
            ${items.map(item => `<div class="section-note"><p>${h(item.description)}</p>
              ${item.evidence_refs.map(id => {
                const ref = currentRefs.get(id);
                return ref ? `<p class="meta">${h(ref.publisher)} · ${h(ref.applicability)} · ${refButton(id, h(ref.kind))}</p>` : "";
              }).join("")}</div>`).join("")}${!items.length && !assessments.length ? "<p>资料不足。</p>" : ""}</section>`;
        }).join("")}</div>
        <p class="section-note"><strong>待验证</strong> · ${h(scene.next_check)}</p>
      </article>`).join("")}</section>`;
  }

  function auditView(finding) {
    return `<div class="audit-grid"><section class="group"><h2>调查轨迹</h2><ol class="trace">
      ${finding.trace.map(step => `<li><strong>${h(toolNames[step.tool] || step.tool)}</strong> · ${h(step.planner)}
        ${step.reason ? `<p>${h(step.reason)}</p>` : ""}
        ${step.query ? `<p class="meta"><a href="${h(step.url)}" target="_blank" rel="noopener">${h(step.query)}</a></p>` : ""}
        ${step.model ? `<p class="meta">${h(step.model)} · 输入 ${h(step.input_tokens ?? "未记录")} / 输出 ${h(step.output_tokens ?? "未记录")} token</p>` : ""}
        ${step.outcome ? `<p class="meta">${h(step.outcome)}</p>` : ""}</li>`).join("")}
      </ol></section><section class="group"><h2>归档证据</h2>
      ${finding.evidence.map(ref => `<div class="row"><div><h3>${h(ref.kind)}</h3><p class="meta">${h(ref.publisher)} · ${h(ref.applicability)}</p></div>
      ${refButton(ref.id)}</div>`).join("")}</section></div>`;
  }

  function supplementForm(finding, dimensions) {
    return `<details class="panel section-note"><summary>补充证据并继续调查</summary>
      <form class="task-form section-note" id="supplement-form">
        <p class="meta">补证会保留旧版，并作为待核线索关联到当前车型与维度。</p>
        <div class="field-grid">
          <label class="field">补证车型<select name="variant_id">${finding.variants.map(v =>
            `<option value="${h(v.id)}">${h(v.model + " " + v.trim)}</option>`).join("")}</select></label>
          <label class="field">补证维度<select name="dimension">${dimensions.map(row =>
            `<option value="${h(row.id)}">${h(row.title)}</option>`).join("")}</select></label>
        </div>
        <label class="field section-note">来源链接<input type="url" name="url" placeholder="https://" required></label>
        <label class="field section-note">页码、时间点或文字位置<input name="anchor" maxlength="200" required></label>
        <label class="field section-note">这份证据说明什么<textarea name="note" maxlength="600" required></textarea></label>
        <p class="section-note"><button class="button primary" type="submit">提交并生成新版</button></p>
        <p class="meta section-note" aria-live="polite" id="supplement-feedback"></p>
      </form></details>`;
  }

  function mediaForm(finding) {
    return `<details class="panel section-note"><summary>补充语音截图或视频片段</summary>
      <form class="task-form section-note" id="voice-media-form">
        <p class="meta">提交后复核副驾音区、温度、风量，并生成新版。视频定位供回看。</p>
        <div class="field-grid">
          <label class="field">截图或片段车型<select name="variant_id">${finding.variants.map(v =>
            `<option value="${h(v.id)}">${h(v.model + " " + v.trim)}</option>`).join("")}</select></label>
          <label class="field">车机软件版本（选填）<input name="software_version" maxlength="80"></label>
        </div>
        <label class="field section-note">截图（PNG 或 JPEG，最多 4 MB）<input type="file" name="screenshot" accept="image/png,image/jpeg"></label>
        <label class="field section-note">视频来源链接<input type="url" name="url" placeholder="https://"></label>
        <div class="field-grid section-note">
          <label class="field">片段起点（秒）<input type="number" name="start_seconds" min="0" step="1"></label>
          <label class="field">片段终点（秒）<input type="number" name="end_seconds" min="0" step="1"></label>
          <label class="field">截图所在秒数（选填）<input type="number" name="frame_seconds" min="0" step="1"></label>
        </div>
        <label class="field section-note">来源与观察说明<textarea name="note" maxlength="600" required></textarea></label>
        <p class="section-note"><button class="button primary" type="submit">复核并生成新版</button></p>
        <p class="meta section-note" aria-live="polite" id="voice-media-feedback"></p>
      </form></details>`;
  }

  function setupMedia(id, finding, token) {
    const form = document.querySelector("#voice-media-form");
    if (!form) return;
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const button = form.querySelector("button");
      const feedback = form.querySelector("#voice-media-feedback");
      const body = new FormData(form);
      if (!body.get("screenshot")?.size) body.delete("screenshot");
      for (const key of ["start_seconds", "end_seconds", "frame_seconds"]) {
        if (body.get(key) === "") body.delete(key);
      }
      body.set("revision", finding.revision);
      button.disabled = true;
      feedback.textContent = "正在提交证据。";
      try {
        await call(`/api/research/${encodeURIComponent(id)}/media-evidence`, {method: "POST", body});
        if (token === generation) location.hash = route(id);
      } catch (error) {
        feedback.textContent = error.message;
        button.disabled = false;
      }
    });
  }

  function reviewForm(finding) {
    return `<section class="panel section-note"><h2>待人工审核</h2><p>${h(finding.agent_review.reason)}</p>
      <form id="agent-review-form" class="task-form section-note">
        <div class="field-grid">
          <label class="field">审核决定<select name="decision">
            <option value="defer">保留待实测</option><option value="confirm">核准当前证据状态</option>
            <option value="reject">驳回一条证据</option>
          </select></label>
          <label class="field" hidden>驳回证据<select name="evidence_id"><option value="">请选择证据</option>
            ${finding.evidence.map(ref => `<option value="${h(ref.id)}">${h(ref.publisher + " · " + ref.anchor)}</option>`).join("")}
          </select></label>
        </div>
        <label class="field section-note">审核说明<textarea name="note" required maxlength="600"></textarea></label>
        <button type="submit" class="button primary section-note">提交审核并恢复</button>
        <p class="meta" aria-live="polite"></p>
      </form></section>`;
  }

  function setupReview(id, finding, token) {
    const form = document.querySelector("#agent-review-form");
    if (!form) return;
    const field = form.elements.namedItem("evidence_id");
    form.elements.namedItem("decision").addEventListener("change", event => {
      field.required = event.target.value === "reject";
      field.closest("label").hidden = !field.required;
      if (!field.required) field.value = "";
    });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const values = Object.fromEntries(new FormData(form));
      const button = form.querySelector("button");
      button.disabled = true;
      try {
        await call(`/api/research/${encodeURIComponent(id)}/review`, {method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({...values, evidence_id: values.evidence_id || null, revision: finding.revision})});
        if (token === generation) location.hash = route(id);
      } catch (error) {
        form.querySelector("[aria-live]").textContent = error.message;
        button.disabled = false;
      }
    });
  }

  function setupSupplement(id, finding, token) {
    const form = document.querySelector("#supplement-form");
    if (!form) return;
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const button = form.querySelector("button");
      const feedback = form.querySelector("#supplement-feedback");
      const data = Object.fromEntries(new FormData(form));
      button.disabled = true;
      feedback.textContent = "正在登记补证。";
      try {
        await call(`/api/research/${encodeURIComponent(id)}/evidence`, {method: "POST",
          headers: {"Content-Type": "application/json"}, body: JSON.stringify({...data, revision: finding.revision})});
        if (token === generation) {
          if (location.hash === route(id, "report")) runPage(id, "report", token);
          else location.hash = route(id, "report");
        }
      } catch (error) {
        feedback.textContent = `补证未提交。${error.message}。请检查链接及版本。`;
        button.disabled = false;
      }
    });
  }

  async function runPage(id, view, token, revision = "") {
    if (token !== generation) return;
    const path = `/api/research/${encodeURIComponent(id)}`;
    try {
      const job = await call(path);
      if (token !== generation) return;
      if (!hasFinding(job) && !(revision && job.finding)) {
        main.innerHTML = `${intro(h(job.request.question), h(byStatus(job.status)))}
          <p class="meta">调查编号 ${h(job.id)}</p>
          ${job.error ? `<p class="section-note">${h(job.error)} <button type="button" class="button" id="retry-job">恢复调查</button></p>` : ""}
          ${job.finding ? `<p class="section-note"><a href="${route(id, "report", job.finding.revision)}">查看已发布的上一版</a></p>` : ""}
          <p class="section-note"><a href="#home">返回工作台</a></p>`;
        document.querySelector("#retry-job")?.addEventListener("click", async event => {
          const button = event.currentTarget;
          button.disabled = true;
          try { await call(path + "/retry", {method: "POST"}); if (token === generation) runPage(id, view, token); }
          catch (error) { button.disabled = false; button.after(document.createTextNode(" 暂时无法恢复。")); }
        });
        if (["queued", "running"].includes(job.status)) setTimeout(() => {
          if (token === generation) runPage(id, view, token);
        }, 1200);
        return;
      }
      const findingId = encodeURIComponent(job.finding.id);
      const base = `/api/findings/${findingId}/${encodeURIComponent(revision || job.finding.revision)}`;
      const [{finding, summary: lines}, {revisions: versions, dimensions}] = await Promise.all([
        call(base), call(path + "/versions")
      ]);
      if (token !== generation) return;
      findingPath = base;
      currentRefs = new Map(finding.evidence.map(ref => [ref.id, ref]));
      currentVisual = new Map((finding.visual_analysis || []).map(item => [item.evidence_id, item]));
      setNavigation(job.id, finding.revision);
      const first = finding.variants[0];
      const region = finding.scope_diff ? first.model :
        first ? [marketNames[first.market] ?? first.market, first.model_year].join(" ") : "";
      main.innerHTML = `<div class="report-head"><p class="meta">${h(title(view))} · ${h(region)} · 研究发现版本 ${h(finding.revision)}</p>
        <h1>${h(finding.question)}</h1><div class="toolbar">
          <p>实际调查范围 · ${job.monitor_source ? "同配置官网规格版本" : h(scopeNames[job.request.focus])}</p>
          <a class="button" href="${base}/report">下载这一版报告</a></div></div>
        ${versions.length > 1 ? `<div class="tools section-note"><span class="meta">报告版本</span>${versions.map(item =>
          `<a class="button" href="${route(id, view, item)}" ${item === finding.revision ? 'aria-current="page"' : ""}>版本 ${h(item)}</a>`).join("")}</div>` : ""}
        <nav class="nav local-nav" aria-label="研究发现视图">${["report","matrix","audit"].map(name =>
          `<a href="${route(id, name, finding.revision)}" ${view === name ? 'aria-current="page"' : ""}>${title(name)}</a>`).join("")}</nav>
        ${view === "audit" && hasFinding(job) && finding.revision === job.finding.revision
          ? (job.status === "review" ? reviewForm(finding) : "")
            + (finding.focus === "cn_voice" ? mediaForm(finding) : "") + supplementForm(finding, dimensions) : ""}
        ${view === "matrix" ? matrixView(finding) : view === "audit" ? configurationChanges(finding) + auditView(finding) : reportView(finding, lines)}`;
      setupSupplement(id, finding, token);
      setupMedia(id, finding, token);
      setupReview(id, finding, token);
    } catch (error) {
      if (token === generation) main.innerHTML = intro("调查暂不可读取", h(error.message));
    }
  }

  function setNavigation(task, revision = "") {
    for (const name of ["report", "matrix", "audit"]) {
      document.querySelector(`[data-nav="${name}"]`).href = route(task, name, revision);
    }
  }

  function updatePage() {
    generation += 1;
    if (!active) return;
    const [page, id, view, revision] = location.hash.slice(1).split("/");
    if (page === "new") taskForm();
    else if (page === "run" && id) {
      const section = title(view) ? view : "report";
      document.querySelectorAll("[data-nav]").forEach(link => {
        if (link.dataset.nav === section) link.setAttribute("aria-current", "page");
        else link.removeAttribute("aria-current");
      });
      document.title = `${title(section)} · Cockpit Intelligence Agent`;
      main.innerHTML = intro("研究任务", "正在读取已保存的任务状态。");
      runPage(id, section, generation, revision);
    }
    else if (!page || page === "home") {
      const token = generation;
      call("/api/research").then(records => {
        if (token !== generation) return;
        jobs = records;
        homeJobs();
        const latest = jobs.find(hasFinding);
        if (latest) setNavigation(latest.id);
      }).catch(() => {});
    }
  }

  async function start() {
    try {
      jobs = await call("/api/research");
      active = true;
    } catch {
      return;
    }
    document.querySelector("#workbench-mode").textContent = "座舱竞品研究";
    const latest = jobs.find(hasFinding);
    if (latest) setNavigation(latest.id);
    window.addEventListener("hashchange", updatePage);
    document.addEventListener("click", event => {
      const button = event.target.closest("[data-live-ref]");
      if (button) openRef(button.dataset.liveRef, button);
    });
    updatePage();
  }

  return {start};
})();

liveWorkbench.start();
