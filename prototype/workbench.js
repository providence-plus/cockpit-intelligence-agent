const sources = {
  hondaSpec: {
    title: "Honda CR-V Sport Touring Hybrid 配置", kind: "厂商配置页",
    scope: "美国 · 2026 CR-V Sport Touring Hybrid",
    shows: "配置列出 9 英寸中控、10.2 英寸仪表以及无线 CarPlay 和 Android Auto。",
    limit: "关于连接或界面操作的稳定性，需要同条件实测。",
    url: "https://www.hondainfocenter.com/2026/cr-v/sporttouringhybrid",
  },
  tucsonSpec: {
    title: "Hyundai Tucson Hybrid Limited 配置", kind: "厂商配置页",
    scope: "美国 · 2026 Tucson Hybrid Limited",
    shows: "配置列出 12.3 英寸中控和仪表，以及无线 CarPlay 和 Android Auto。",
    limit: "尺寸与媒体实车测评一致。重连成功率与操作耗时等待实测。",
    url: "https://www.hyundaiusa.com/us/en/vehicles/tucson-hybrid/limited",
  },
  honda: {
    title: "Honda 官方仪表照片", kind: "厂商图", image: "assets/honda-instrument.jpg",
    scope: "美国 · 2026 CR-V Sport Touring Hybrid",
    shows: "仪表静态画面。OCR 在原图上识别到 READY、mph 和 NORMAL。",
    limit: "显示标签与布局可以定位。地图与音频之间的操作路径仍需连续录像。",
    url: "https://www.hondainfocenter.com/2026/CR-V/Feature-Guide/Interior-Features/10-2-Inch-Digital-Instrument-Cluster-EX-L-TrailSport-Hybrid-Sport-L-Hybrid-Sport-Touring-Hybrid/",
    original: "https://www.hondainfocenter.com/-/media/Honda-Sales-Tool-Media-Folder/Images/2026-CR-V/7-Features/MY26_CRV_I1_10inDIC.ashx",
  },
  tucson: {
    title: "Cars.com Tucson 仪表实拍", kind: "媒体实拍", image: "assets/tucson-instrument.jpg",
    scope: "美国 · 2026 Tucson Hybrid Limited AWD · Cars.com 横评实车",
    shows: "静态仪表画面。OCR 识别到 ECO、Trip、Timer 和 MPG。",
    limit: "与视频文字稿同属一次媒体横评。图中的静态文字只适用于拍摄时的显示状态。",
    url: "https://www.cars.com/articles/the-2026-hyundai-tucson-hybrid-is-a-great-value-but-its-ride-quality-needs-work-review-526453/",
    original: "https://images.cars.com/cldstatic/wp-content/uploads/hyundai-tucson-hybrid-limited-awd-2026-21-interior-instrument-panel-1-scaled.jpg",
  },
  media: {
    title: "Tucson Limited 实车测评", kind: "实车视频与文字稿",
    scope: "美国 · 2026 Tucson Hybrid Limited AWD",
    shows: "测评文字稿列出两块 12.3 英寸屏幕，分别用于驾驶员仪表和中控。",
    limit: "画面发生时的车机版本待核。本次依据是文字稿的 Limited 段落。",
    url: "https://www.cars.com/videos/the-2026-hyundai-tucson-hybrid-is-big-on-interior-space-and-features-review-6397222269112/",
  },
  bulletin: {
    title: "Honda 26-024 技术通告第 2 版", kind: "官方 PDF",
    scope: "美国 · 2026 CR-V Hybrid · 第 1 页适用配置表",
    shows: "涉及无线 CarPlay 下 Siri 停止响应。混动适用配置列为 Sport、Sport-L、TrailSport。",
    limit: "Sport Touring 未在修订版的混动配置范围内。论坛黑屏个案原因待复测。",
    url: "https://static.nhtsa.gov/odi/tsbs/2026/MC-11038786-0001.pdf#page=1",
  },
  g9: {
    title: "小鹏 2025 款 G9 官方配置", kind: "厂商配置表",
    scope: "中国 · 2025 小鹏 G9 · 625 长续航 Max 配置列",
    shows: "配置表列出双 14.96 英寸屏、四音区识别、并行指令及 APP 发送地址到车。",
    limit: "软件版本与实际执行步骤待核。APP 发地址对应手机到车。",
    url: "https://www.xiaopeng.com/g9_2025/configuration.html",
  },
  owner: {
    title: "G9 625 车主的语音反馈", kind: "车主自述",
    scope: "自述为 2025 款 625 续航版 · 软件版本待核",
    shows: "车主报告使用语音调节空调、车窗和座椅。",
    limit: "没有同题口令、分项结果或连续录像。保留为调查线索。",
    url: "https://bbs.xiaopeng.com/article/3625121?tidType=1",
  },
  l7: {
    title: "理想 L7 Max 配置索引", kind: "车型配置资料",
    scope: "中国 · 2025 理想 L7 Max 智能焕新版",
    shows: "目标配置标注空调可通过语音识别控制。",
    limit: "同一句指令能否分别改变副驾温度和风量仍需观察。",
    url: "https://car.autohome.com.cn/config/spec/72990.html",
  },
  l7photo: {
    title: "理想 L7 Max 实车内饰图库", kind: "车型实拍索引",
    scope: "中国 · 2025 理想 L7 Max 智能焕新版",
    shows: "栏目提供目标配置内饰实拍，可核对前排部件的位置与布局。",
    limit: "导航任务、确认反馈与最终路线需补同一辆车的连续画面。",
    url: "https://www.autohome.com.cn/cars/imgs-6949-72990-10-x/0.html",
  },
};

const dimensions = ["语音与 AI 执行", "第三方生态与手机互联", "屏幕配置", "多屏联动", "HUD 与驾驶信息",
  "主动服务", "场景编排", "长期记忆与个性化", "舱驾融合", "声学与隔音", "基础 HMI"];
const vehicles = {
  us: ["Honda CR-V Sport Touring Hybrid", "Hyundai Tucson Hybrid Limited"],
  cn: ["小鹏 G9 625 长续航 Max", "理想 L7 Max 智能焕新版"],
};
const pages = new Set(["home", "new", "report", "matrix", "audit"]);
const titles = { home: "研究工作台", new: "新建研究", report: "竞品报告", matrix: "功能矩阵", audit: "研究审计" };
const reportSources = ["hondaSpec", "tucsonSpec", "honda", "tucson", "media", "g9", "l7", "l7photo", "owner"];
const state = { matrixMarket: "us", differences: false, auditReturn: null, evidenceTrigger: null, observer: null };
const main = document.querySelector("#main");
const drawer = document.querySelector("#evidence");

function badge(text, uncertain = false) {
  return `<span class="status${uncertain ? " gap" : ""}">${text}</span>`;
}

function evidenceButton(key, label = "查看依据") {
  return `<button type="button" class="text-action" data-evidence="${key}">${label}</button>`;
}

function auditLink(key, label = "进入研究审计") {
  return `<a href="#audit/${key}" data-audit-return>${label}</a>`;
}

function evidenceRows(keys) {
  return keys.map(key => `<div class="row"><div><h3>${sources[key].title}</h3><p class="meta">${sources[key].scope}</p></div>
    ${evidenceButton(key)}</div>`).join("");
}

function intro(title, description) {
  return `<section class="intro"><h1>${title}</h1><p>${description}</p></section>`;
}

function home() {
  return `${intro("研究工作台", "跟踪关注车型、继续调查，或从最新发现进入一份竞品报告。")}
    <div class="workspace">
      <div>
        <section class="group">
          <div class="heading-row"><h2>最近研究</h2><a href="#report">浏览报告</a></div>
          <article class="row"><div><h3><a href="#report">驾驶员在哪里看信息？</a></h3>
            <p class="meta">美国 · 2026 · Honda CR-V / Hyundai Tucson</p>
            <p>并排查看 Honda 厂商仪表图与 Tucson 实车照，核对配置和独立测评。</p></div>${badge("证据样本")}</article>
          <article class="row"><div><h3><a href="#report/voice">副驾一句话能完成两个动作吗？</a></h3>
            <p class="meta">中国 · 2025 · 小鹏 G9 / 理想 L7</p><p>已核对部分语音配置，等同口令、同座位的连续实拍。</p></div>${badge("待同条件取证", true)}</article>
          <article class="row"><div><h3><a href="#report/handoff">副驾选好地点，主驾在哪里接收？</a></h3>
            <p class="meta">中国 · 2025 · 小鹏 G9 / 理想 L7</p><p>现有资料支持核对屏幕配置，导航交接步骤等待回看。</p></div>${badge("待同条件取证", true)}</article>
        </section>
        <section class="group"><h2>已记录的功能变化</h2>
          <article class="row"><div><h3>Honda 更新 Siri 停止响应通告的适用配置</h3>
            <p class="meta">2026-10-14 · 26-024 第 2 版</p><p>目标 Sport Touring 未列入修订版的混动配置范围。</p></div>${evidenceButton("bulletin")}</article>
        </section>
      </div>
      <aside>
        <section class="group"><h2>关注对象</h2>
          <div class="row"><div><h3>美国 · 紧凑型混动 SUV</h3><p class="meta">CR-V / Tucson</p></div><a href="#matrix/us">看矩阵</a></div>
          <div class="row"><div><h3>中国 · 中大型 SUV</h3><p class="meta">G9 / L7 · 样章验证</p></div><a href="#matrix/cn">看矩阵</a></div>
        </section>
        <section class="group"><h2>待补证据</h2>
          <div class="row"><div><h3><a href="#report/display">地图切到音频，再返回地图</a></h3><p class="meta">补两辆美国样车的连续操作录像。</p></div></div>
          <div class="row"><div><h3><a href="#report/handoff">副驾到主驾的路线交接</a></h3><p class="meta">补发起、主驾确认和路线结果。</p></div></div>
        </section>
      </aside>
    </div>`;
}

function taskPage() {
  return `${intro("新建研究", "输入要回答的产品问题，确认目标配置和比较范围后预览研究提纲。")}
    <form class="task-form" id="task-form">
      <label class="field">研究问题<textarea name="question" required maxlength="350"
        placeholder="例如，副驾发起目的地后，两款车的主驾怎样接收并确认？"></textarea></label>
      <div class="field-grid">
        <label class="field">市场<select name="market"><option value="cn">中国</option><option value="us">美国</option></select></label>
        <label class="field">年款<input name="year" value="2025" readonly></label>
        <label class="field">比较车型 A<select name="vehicleA"></select></label>
        <label class="field">比较车型 B<select name="vehicleB"></select></label>
        <label class="field">研究类型<select name="kind"><option>场景化体验对标</option><option>功能与配置对标</option><option>跨配置差异</option><option>多模态调查</option><option>增量更新</option></select></label>
        <label class="field">研究深度<select name="depth"><option>快速核对</option><option selected>标准调查</option><option>深度调查</option></select></label>
      </div>
      <fieldset><legend>研究维度</legend><div class="choices">
        ${dimensions.map((name, index) => `<label><input type="checkbox" name="dimension" value="${name}" ${[0, 3].includes(index) ? "checked" : ""}> ${name}</label>`).join("")}
      </div></fieldset>
      <button class="button primary" type="submit">预览研究提纲</button>
      <p id="task-result" class="panel" aria-live="polite" hidden></p>
    </form>`;
}

function setupTask() {
  const form = document.querySelector("#task-form");
  const update = () => {
    const market = form.elements.market.value;
    form.elements.year.value = market === "us" ? "2026" : "2025";
    ["vehicleA", "vehicleB"].forEach((name, index) => {
      form.elements[name].replaceChildren(...vehicles[market].map((label, i) => new Option(label, label, false, i === index)));
    });
  };
  form.elements.market.addEventListener("change", update);
  update();
  form.addEventListener("submit", event => {
    event.preventDefault();
    const data = new FormData(form);
    const target = document.querySelector("#task-result");
    const chosen = data.getAll("dimension");
    target.hidden = false;
    if (data.get("vehicleA") === data.get("vehicleB") || !chosen.length || !data.get("question").trim()) {
      target.textContent = "请选择两个不同配置、至少一个维度，并填写研究问题。";
      return;
    }
    const lines = [`提纲预览 · ${data.get("kind")} · ${data.get("depth")}`, data.get("question").trim(),
      `${data.get("market") === "us" ? "美国" : "中国"} · ${data.get("year")} · ${data.get("vehicleA")} / ${data.get("vehicleB")}`,
      `核对维度：${chosen.join("、")}。先对齐配置，再定位同题操作和可回看的结果。`,
      "此预览由表单生成，未创建执行任务。"];
    target.replaceChildren(...lines.map((line, i) => {
      const node = document.createElement(i ? "span" : "strong");
      node.style.display = "block";
      node.textContent = line;
      return node;
    }));
  });
}

function matrixRows(market) {
  const unknown = "资料待补";
  const values = market === "us" ? {
    1: ["配置列出无线 CarPlay / Android Auto", "配置列出无线 CarPlay / Android Auto", "display", false],
    2: ["中控 9″ · 仪表 10.2″", "中控 12.3″ · 仪表 12.3″", "display", true],
    3: ["导航与音频切换待观察", "导航与音频切换待观察", "display", false],
  } : {
    0: ["配置列有四音区及并行指令", "配置索引列有语音空调", "voice", false],
    2: ["官方表列双 14.96″ 屏", "目标配置实拍可查看布局", "handoff", false],
    3: ["目标导航交接待核", "目标导航交接待核", "handoff", false],
  };
  return dimensions.map((name, i) => {
    const [a, b, scene, diff] = values[i] || [unknown, unknown, "", false];
    const cell = value => scene ? `<a href="#report/${scene}">${value}</a>` : `<span class="meta">${value}</span>`;
    return `<tr data-diff="${diff}" class="${diff ? "is-diff" : ""}"><th scope="row">${name}</th><td>${cell(a)}</td><td>${cell(b)}</td></tr>`;
  }).join("");
}

function matrixTable(market) {
  return `<div class="table-frame" tabindex="0" aria-label="双车配置对照"><table>
    <thead><tr><th scope="col">维度</th>${vehicles[market].map(name => `<th scope="col">${name}</th>`).join("")}</tr></thead>
    <tbody>${matrixRows(market)}</tbody></table></div>`;
}

function matrix(detail) {
  if (Object.hasOwn(vehicles, detail)) state.matrixMarket = detail;
  return `${intro("功能矩阵", "按明确车型配置对比能力和资料覆盖。点开已有记录，回到对应场景。")}
    <div class="filters"><label class="filter">市场 <select id="matrix-market">
      <option value="us" ${state.matrixMarket === "us" ? "selected" : ""}>美国 · 2026</option>
      <option value="cn" ${state.matrixMarket === "cn" ? "selected" : ""}>中国 · 2025</option></select></label>
      <label><input id="matrix-diff" type="checkbox" ${state.differences ? "checked" : ""}> 仅看已确认差异</label></div>
    <p class="meta section-note" id="matrix-empty" hidden>此范围暂无可按同一口径确认的差异。</p>
    <div id="matrix-content">${matrixTable(state.matrixMarket)}</div>`;
}

function setupMatrix() {
  const update = () => {
    const rows = [...document.querySelectorAll("#matrix-content tbody tr")];
    rows.forEach(row => row.hidden = state.differences && row.dataset.diff !== "true");
    document.querySelector("#matrix-empty").hidden = rows.some(row => !row.hidden);
  };
  document.querySelector("#matrix-market").addEventListener("change", event => {
    state.matrixMarket = event.target.value;
    document.querySelector("#matrix-content").innerHTML = matrixTable(state.matrixMarket);
    update();
  });
  document.querySelector("#matrix-diff").addEventListener("change", event => {
    state.differences = event.target.checked;
    update();
  });
  update();
}

const chapters = [["summary", "核心结论"], ["scope", "车型与范围"], ["coverage", "功能矩阵"], ["display", "仪表与显示"],
  ["voice", "语音车控"], ["handoff", "多屏流转"], ["strategy", "产品启示"], ["sources", "证据与方法"]];

function photo(key, name, trim, size, description) {
  const source = sources[key];
  return `<article class="vehicle"><h3>${name}</h3><p class="meta">${trim}</p>
    <figure><button class="image-button" type="button" data-evidence="${key}" aria-label="放大${source.title}">
    <img src="${source.image}" alt="${source.title}" data-fallback="${source.original}"></button>
    <figcaption>${source.kind} · ${size}</figcaption></figure><p>${description}</p></article>`;
}

function sceneTable(rows) {
  return `<div class="table-frame scene-table" tabindex="0" aria-label="同题步骤对照"><table><thead><tr>
    <th scope="col">检查点</th><th scope="col">小鹏 G9</th><th scope="col">理想 L7</th>
    </tr></thead><tbody>${rows.map(([step, a, b]) =>
      `<tr><th scope="row">${step}</th><td>${a}</td><td>${b}</td></tr>`).join("")}</tbody></table></div>`;
}

function reportView() {
  return `<div class="report-head"><p class="meta">竞品报告预览 · 美国 2026 样本与中国 2025 调研样章</p>
    <h1>从屏幕规格到座舱任务体验</h1>
    <div class="toolbar"><p>显示、语音车控与前排屏幕间的任务交接。</p>
      <div class="tools"><button class="button" id="export">导出摘要</button><button class="button" data-section="sources">研究来源</button></div></div></div>
    <div class="report-page"><nav class="toc" aria-label="报告章节"><span class="meta">报告目录</span>
      ${chapters.map(([id, name]) => `<button type="button" data-section="${id}">${name}</button>`).join("")}</nav>
    <div class="sections">
      <section class="section" id="summary"><h2>核心结论</h2><div class="summary">
        <div class="headline"><p class="meta">美国样本 · 显示与驾驶信息</p><h3>Tucson 两块屏都更大，驾驶任务的差异仍待观察</h3>
        <p>Tucson 中控和仪表分别多 3.3 和 2.1 英寸。实验应先记录驾驶员在地图、仪表和音频之间切换时的入口与反馈。</p>
        <p class="section-note"><button class="text-action" data-section="display">看并排图证</button></p></div>
        <div><div class="finding-row"><h3><button class="text-action" data-section="voice">复合语音逐条核对结果</button></h3>
          <p class="meta">中国样章 · 同题实拍待补</p></div>
        <div class="finding-row"><h3><button class="text-action" data-section="handoff">沿三个步骤记录导航交接</button></h3>
          <p class="meta">中国样章 · 发起、接收与路线结果</p></div></div>
      </div></section>
      <section class="section" id="scope"><h2>车型与研究范围</h2>
        <p><strong>美国 · 2026。</strong> 中高配紧凑型混动 SUV，比较驾驶员可见的信息与屏幕规格。</p>
        <p><strong>中国 · 2025。</strong> 中大型家庭 SUV，比较前排分工。小鹏 G9 625 长续航 Max 为纯电，理想 L7 Max 智能焕新版为增程。软件版本仍待确认。</p>
        <p class="meta">美国组采用真实已归档数据。中国两章展示已确认的资料和取证计划。</p></section>
      <section class="section" id="coverage"><div class="heading-row"><h2>能力矩阵</h2><a href="#matrix/us">打开完整矩阵</a></div>
        ${matrixTable("us")}</section>
      <section class="section" id="display"><h2>仪表与显示</h2><p class="scene-intro">驾驶员从导航转看仪表，再切到音频。先核对静态信息和屏幕，再记录完整交互。</p>
        <div class="compare-grid">
          ${photo("honda", "Honda CR-V", "Sport Touring Hybrid", "数字仪表 10.2″", "画面可见 READY、mph 和 NORMAL。")}
          ${photo("tucson", "Hyundai Tucson", "Hybrid Limited AWD", "数字仪表 12.3″", "画面可见 ECO、Trip、Timer 和 MPG。")}</div>
        <p><strong>配置依据。</strong> 尺寸和无线互联来自对应配置页。 ${evidenceButton("hondaSpec", "Honda 配置依据")} · ${evidenceButton("tucsonSpec", "Hyundai 配置依据")}</p>
        <p><strong>交叉证据。</strong> Tucson 的尺寸与 Cars.com 独立试驾文字稿一致，实车图与视频归为同一个媒体来源。 ${evidenceButton("media")}</p>
        <p><strong>待验证。</strong> 两车分别补拍地图切到音频再返回的连续片段，记录入口、步数和是否保留导航上下文。</p>
      </section>
      <section class="section" id="voice"><div class="heading-row"><h2>语音车控</h2>${badge("中国样章 · 待实拍", true)}</div>
        <p class="scene-intro">驻车时，副驾说「副驾空调 23℃，风量二挡」。记录音区、两个结果和反馈。</p>
        ${sceneTable([
          ["能力资料", "配置列出四音区与并行指令。 " + evidenceButton("g9"), "配置资料列出语音空调。 " + evidenceButton("l7")],
          ["本条口令的结果", "车主反馈提供了基础车控线索。两项结果待连续录像。 " + evidenceButton("owner"), "待目标 Max 的同口令连续录像。"],
          ["体验指标", "完成几项、耗时、失败反馈待测", "完成几项、耗时、失败反馈待测"],
        ])}
        <p class="section-note"><strong>产品启示。</strong> 为每个子指令单独反馈结果，并显示生效座位。复测时观察用户能否只重试失败项。</p>
      </section>
      <section class="section" id="handoff"><div class="heading-row"><h2>多屏流转</h2>${badge("中国样章 · 待实拍", true)}</div>
        <p class="scene-intro">在原路线有效时，副驾准备新地点，观察主驾是否接收并能保留原目的地。</p>
        ${sceneTable([
          ["起点与布局", "官方表列双 14.96 英寸。 " + evidenceButton("g9"), "已定位目标配置内饰实拍图库。 " + evidenceButton("l7photo")],
          ["副驾发送与主驾确认", "手机 APP 发地址功能已列出。副驾屏发起待证。", "待同题实拍记录发送入口和确认提示。"],
          ["最终路线", "待补确认后的路线画面。", "待补确认后的路线画面。"],
        ])}
        <p class="section-note"><strong>产品启示。</strong> 确认页应标清追加途经点或替换目的地，并允许恢复原路线。</p>
      </section>
      <section class="section" id="strategy"><h2>产品启示与安排</h2>
        <p>优先验证跨屏交接时，原路线和待确认状态是否清楚可见。其次采集同条件的复合语音结果，以确定怎样反馈部分完成。</p>
        <p>${auditLink("media", "查看这次调查的工具和证据")}</p></section>
      <section class="section" id="sources"><h2>证据与方法</h2><p>对齐车型配置，保留原图、文字定位与适用限制，按原始观察去重。</p>
        ${evidenceRows(reportSources)}
      </section>
    </div></div>`;
}

function exportSummary() {
  const sections = [...document.querySelectorAll(".sections > .section")].filter(section => section.id !== "sources").map(section => {
    const copy = section.cloneNode(true);
    copy.querySelectorAll("button").forEach(button => {
      if (button.closest("h3")) button.replaceWith(button.textContent);
      else button.remove();
    });
    const blocks = [...copy.querySelectorAll("h2, h3, p, table")].map(element => {
      if (element.matches("table")) {
        const rows = [...element.rows].map(row =>
          "| " + [...row.cells].map(cell => cell.textContent.trim().replaceAll("|", "\\|")).join(" | ") + " |");
        rows.splice(1, 0, "| " + [...element.rows[0].cells].map(() => "---").join(" | ") + " |");
        return rows.join("\n");
      }
      const prefix = {H2: "## ", H3: "### ", P: ""}[element.tagName];
      const text = element.textContent.replace(/\s+/g, " ").trim();
      return text ? prefix + text : "";
    });
    return blocks.filter(Boolean).join("\n\n");
  });
  const links = reportSources.map(key => `- [${sources[key].title}](${sources[key].url})`).join("\n");
  const body = ["# 从屏幕规格到座舱任务体验 · 原型摘要", ...sections, "## 原始来源", links].join("\n\n");
  const url = URL.createObjectURL(new Blob([body], {type: "text/markdown;charset=utf-8"}));
  const a = document.createElement("a");
  a.href = url;
  a.download = "cockpit-research-preview.md";
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 500);
}

function sectionJump(id) {
  const section = document.getElementById(id);
  if (!section) return;
  section.scrollIntoView({block: "start"});
  section.querySelector("h2")?.setAttribute("tabindex", "-1");
  section.querySelector("h2")?.focus({preventScroll: true});
}

function setupReport(detail) {
  state.observer = new IntersectionObserver(entries => {
    const visible = entries.filter(entry => entry.isIntersecting);
    if (!visible.length) return;
    const id = visible[0].target.id;
    document.querySelectorAll(".toc button").forEach(button => {
      if (button.dataset.section === id) button.setAttribute("aria-current", "location");
      else button.removeAttribute("aria-current");
    });
  }, {rootMargin: "0px 0px -62% 0px"});
  document.querySelectorAll(".sections .section").forEach(section => state.observer.observe(section));
  document.querySelector("#export").addEventListener("click", exportSummary);
  if (detail) requestAnimationFrame(() => sectionJump(detail));
}

function audit(detail) {
  const hasSource = Object.hasOwn(sources, detail);
  const title = hasSource ? sources[detail].title : "双车仪表与屏幕证据调查";
  return `${intro("研究审计", "查看事实的适用范围、证据和已有工具记录。")}
    <p class="slice-links">${state.auditReturn ? '<a href="#report" data-return>返回报告原位置</a>' : '<a href="#report/display">查看报告结论</a>'}</p>
    <div class="audit-grid">
      <div>
        <section class="group"><h2>已归档任务 · us-display-004</h2>
          <ol class="trace"><li>解析两款美国配置页，提取中控与仪表尺寸。</li>
          <li>本地 Qwen 选择双车仪表 OCR，保存原件和文字坐标。</li>
          <li>规则核对 Tucson 实车测评文字稿与配置页。</li>
          <li>生成待补任务：地图、仪表和音频之间的连续操作。</li></ol>
        </section>
        <section class="group"><h2>其他登记来源</h2>${evidenceRows(["bulletin", "g9", "l7", "l7photo", "owner"])}</section>
      </div>
      <aside class="panel"><h2>证据定位</h2><h3>${title}</h3>
        <p class="meta">本页展示已归档的执行记录和登记来源。</p>
        ${hasSource ? evidenceRows([detail]) : evidenceRows(["honda", "tucson", "media"])}
      </aside>
    </div>`;
}

function openEvidence(key, trigger) {
  const source = sources[key];
  if (!source) return;
  state.evidenceTrigger = trigger;
  document.querySelector("#evidence-title").textContent = source.title;
  document.querySelector("#evidence-body").innerHTML = `
    <p class="meta">${source.kind} · ${source.scope}</p>
    ${source.image ? `<figure><img src="${source.image}" data-fallback="${source.original}" alt="${source.title}"></figure>` : ""}
    <dl><dt>可核对的内容</dt><dd>${source.shows}</dd><dt>适用限制</dt><dd>${source.limit}</dd></dl>
    <div class="tools"><a class="button primary" target="_blank" rel="noopener" href="${source.url}">查看原始来源 ↗</a>
      ${source.original ? `<a class="button" target="_blank" rel="noopener" href="${source.original}">查看原尺寸 ↗</a>` : ""}
    </div><p class="section-note">${auditLink(key)}</p>`;
  drawer.showModal();
}

function render(restore) {
  const [route, detail = ""] = location.hash.slice(1).split("/");
  const page = pages.has(route) ? route : "home";
  state.observer?.disconnect();
  if (drawer.open) drawer.close();
  document.querySelectorAll("[data-nav]").forEach(link => {
    if (link.dataset.nav === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  document.title = `${titles[page]} · Cockpit Intelligence Agent`;
  main.innerHTML = {home, new: taskPage, report: reportView, matrix, audit}[page](detail);
  if (restore) {
    const section = document.getElementById(restore.section);
    window.scrollTo(0, section ? window.scrollY + section.getBoundingClientRect().top + restore.offset : restore.offset);
    section?.querySelectorAll("button, a")[restore.index]?.focus({preventScroll: true});
  } else {
    window.scrollTo(0, 0);
    main.focus({preventScroll: true});
  }
  if (page === "new") setupTask();
  if (page === "matrix") setupMatrix();
  if (page === "report") setupReport(restore ? "" : detail);
}

document.addEventListener("click", event => {
  const target = event.target.closest("[data-skip], [data-section], [data-evidence], [data-audit-return], [data-return]");
  if (!target) return;
  if (target.hasAttribute("data-skip")) {
    event.preventDefault();
    main.focus();
  }
  if (target.dataset.section) sectionJump(target.dataset.section);
  if (target.dataset.evidence) openEvidence(target.dataset.evidence, target);
  if (target.hasAttribute("data-audit-return") && location.hash.startsWith("#report")) {
    const trigger = drawer.contains(target) ? state.evidenceTrigger : target;
    const section = trigger?.closest(".section");
    state.auditReturn = {
      hash: location.hash, section: section?.id,
      offset: section ? -section.getBoundingClientRect().top : window.scrollY,
      index: section ? [...section.querySelectorAll("button, a")].indexOf(trigger) : -1,
    };
  }
  if (target.hasAttribute("data-return") && state.auditReturn) {
    event.preventDefault();
    const previous = state.auditReturn;
    state.auditReturn = null;
    history.pushState(null, "", previous.hash);
    render(previous);
  }
});

document.addEventListener("error", event => {
  const image = event.target;
  if (image instanceof HTMLImageElement && image.dataset.fallback) {
    image.src = image.dataset.fallback;
    delete image.dataset.fallback;
  }
}, true);
window.addEventListener("hashchange", () => render());
render();
