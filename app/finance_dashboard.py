"""Finance dashboard aggregation and zero-build HTML application."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from app.consistency_checker import ConsistencyChecker
from app.financial_data import FinanceRepository
from app.models import (
    DashboardConsistencySummary,
    DashboardQuarantineSummary,
    DashboardTrendPoint,
    FinanceDashboardSummary,
    Severity,
)

SEVERITY_WEIGHTS = {
    Severity.critical: 4,
    Severity.high: 3,
    Severity.medium: 2,
    Severity.low: 1,
}


def build_dashboard_summary(repository: FinanceRepository, trend_limit: int = 20) -> FinanceDashboardSummary:
    runs = repository.list_quality_runs(limit=trend_limit)
    latest = runs[0] if runs else None
    latest_run = repository.get_quality_run(latest.run_id) if latest else None

    table_scores: dict[str, int] = {}
    failed_by_severity: Counter[str] = Counter()
    failed_by_rule_type: Counter[str] = Counter()
    if latest_run is not None:
        grouped: dict[str, list] = {}
        for result in latest_run.results:
            grouped.setdefault(result.table_name, []).append(result)
            if result.status == "FAIL":
                failed_by_severity[result.severity.value] += 1
                failed_by_rule_type[result.rule_type.value] += 1
        for table_name, results in sorted(grouped.items()):
            table_scores[table_name] = _weighted_score(results)

    trend = [
        DashboardTrendPoint(
            run_id=run.run_id,
            started_at=run.started_at,
            quality_score=run.quality_score,
            status=run.status,
            failed_rules=run.failed_rules,
        )
        for run in reversed(runs)
    ]

    quarantine_rows = repository.query(
        "SELECT severity, status, table_name, COUNT(*) AS count "
        "FROM quarantine_records GROUP BY severity, status, table_name"
    )
    quarantine = _quarantine_summary(quarantine_rows)

    consistency_report = ConsistencyChecker(repository).run()
    consistency = DashboardConsistencySummary(
        status=consistency_report.status,
        check_count=consistency_report.check_count,
        passed_count=consistency_report.passed_count,
        failed_count=consistency_report.failed_count,
        failed_rule_ids=[
            check.rule_id for check in consistency_report.checks if check.status == "FAIL"
        ],
    )

    rule_pass_rate = 0.0
    if latest is not None and latest.total_rules:
        rule_pass_rate = round(latest.passed_rules / latest.total_rules, 4)

    return FinanceDashboardSummary(
        generated_at=datetime.now(timezone.utc),
        latest_run=latest,
        table_scores=table_scores,
        layer_scores=latest_run.layer_scores if latest_run else {},
        rule_pass_rate=rule_pass_rate,
        failed_by_severity=dict(failed_by_severity),
        failed_by_rule_type=dict(failed_by_rule_type),
        trend=trend,
        consistency=consistency,
        quarantine=quarantine,
    )


def _weighted_score(results: list) -> int:
    counted = [result for result in results if result.status != "SKIP"]
    denominator = sum(SEVERITY_WEIGHTS[result.severity] for result in counted)
    if denominator == 0:
        return 100
    earned = sum(
        SEVERITY_WEIGHTS[result.severity]
        for result in counted
        if result.status == "PASS"
    )
    return max(0, min(100, round(100 * earned / denominator)))


def _quarantine_summary(rows: list[dict]) -> DashboardQuarantineSummary:
    by_severity: Counter[str] = Counter()
    by_table: Counter[str] = Counter()
    total = 0
    open_count = 0
    for row in rows:
        count = int(row["count"])
        total += count
        by_severity[str(row["severity"])] += count
        by_table[str(row["table_name"])] += count
        if str(row["status"]) == "OPEN":
            open_count += count
    return DashboardQuarantineSummary(
        total=total,
        open_count=open_count,
        by_severity=dict(by_severity),
        by_table=dict(by_table),
    )


TEMPLATE = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>__TITLE__ · Financial DQ</title>
<style>
  :root {
    --bg:#0b0f14; --panel:#111821; --panel2:#0e151e; --border:#223042;
    --text:#e6edf5; --muted:#8fa3b8; --accent:#39c5cf; --ok:#3fb950;
    --warn:#d29922; --bad:#f85149; --info:#58a6ff; --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text); font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif; }
  a { color:var(--accent); text-decoration:none; }
  .layout { display:flex; min-height:100vh; }
  .sidebar { width:224px; flex:0 0 224px; background:#0a0e13; border-right:1px solid var(--border); padding:20px 14px; position:sticky; top:0; height:100vh; }
  .brand { font-weight:900; font-size:20px; letter-spacing:.5px; padding:4px 8px 18px; }
  .brand span { color:var(--accent); }
  .brand small { display:block; color:var(--muted); font-size:10px; font-weight:600; letter-spacing:1.4px; margin-top:6px; }
  nav a { display:flex; align-items:center; gap:8px; padding:9px 10px; border-radius:6px; color:var(--muted); font-size:13px; font-weight:600; margin-bottom:3px; }
  nav a:hover { background:#121a24; color:var(--text); }
  nav a.active { background:#12242b; color:var(--accent); }
  .sidebar-foot { position:absolute; bottom:18px; left:20px; right:20px; color:#56677a; font-size:11px; line-height:1.6; border-top:1px solid var(--border); padding-top:12px; }
  .main { flex:1; min-width:0; padding:24px 28px 40px; }
  .topbar { display:flex; justify-content:space-between; align-items:flex-end; gap:18px; margin-bottom:22px; }
  .eyebrow { color:var(--accent); font-size:10px; letter-spacing:1.8px; font-weight:800; }
  h1 { margin:6px 0 0; font-size:26px; letter-spacing:-.4px; }
  h2 { font-size:14px; margin:0 0 12px; color:#c6d3e2; letter-spacing:.2px; }
  h3 { font-size:13px; margin:0 0 8px; }
  .muted { color:var(--muted); }
  .small { font-size:11px; }
  .mono { font-family:var(--mono); font-size:12px; }
  .btn { display:inline-flex; align-items:center; gap:6px; border:1px solid var(--border); background:#151e2a; color:var(--text); padding:8px 12px; border-radius:6px; font-size:12px; font-weight:700; cursor:pointer; }
  .btn:hover { border-color:#39506b; }
  .btn.primary { background:#103b42; border-color:#1d7f88; color:#bff7fa; }
  .btn.ghost { background:transparent; }
  .btn.small { padding:4px 8px; font-size:11px; }
  .grid { display:grid; gap:14px; }
  .kpis { grid-template-columns:repeat(4,minmax(0,1fr)); margin-bottom:14px; }
  .cols { grid-template-columns:1.2fr .8fr; align-items:start; }
  .cards { grid-template-columns:repeat(3,minmax(0,1fr)); }
  .panel { background:var(--panel); border:1px solid var(--border); border-radius:8px; padding:16px; min-width:0; }
  .panel.flush { padding:0; overflow:hidden; }
  .panel-head { display:flex; justify-content:space-between; align-items:center; gap:10px; margin-bottom:12px; }
  .kpi-label { color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:1px; font-weight:700; }
  .kpi-value { font-size:30px; font-weight:900; margin-top:6px; letter-spacing:-1px; }
  .kpi-sub { color:var(--muted); font-size:11px; margin-top:4px; }
  .badge { display:inline-flex; align-items:center; padding:2px 7px; border-radius:999px; font-size:10px; font-weight:800; letter-spacing:.3px; border:1px solid transparent; }
  .badge.PASS, .badge.OPEN { color:#7ee787; background:#0f2a18; border-color:#1f5f35; }
  .badge.WARN, .badge.DEGRADED, .badge.ACKNOWLEDGED { color:#f2cc60; background:#2b220d; border-color:#5e4a12; }
  .badge.FAIL, .badge.ERROR { color:#ff9b9b; background:#2b1215; border-color:#6b2b31; }
  .badge.IGNORED { color:#9aa7b8; background:#1a232e; border-color:#33465a; }
  .badge.CRITICAL { color:#ff9b9b; background:#2b1215; border-color:#6b2b31; }
  .badge.HIGH { color:#ffb77a; background:#2c1d0d; border-color:#684118; }
  .badge.MEDIUM { color:#f2cc60; background:#2b220d; border-color:#5e4a12; }
  .badge.LOW { color:#9aa7b8; background:#1a232e; border-color:#33465a; }
  table { width:100%; border-collapse:collapse; font-size:12px; }
  th { text-align:left; color:var(--muted); font-size:10px; text-transform:uppercase; letter-spacing:.8px; padding:9px 10px; border-bottom:1px solid var(--border); white-space:nowrap; }
  td { padding:9px 10px; border-bottom:1px solid #18222e; vertical-align:top; }
  tr:hover td { background:#0f1721; }
  .scroll { max-height:420px; overflow:auto; }
  .score-bar { height:6px; border-radius:4px; background:#1b2735; overflow:hidden; margin-top:8px; }
  .score-bar > div { height:100%; background:var(--accent); }
  .empty { color:var(--muted); padding:22px 10px; text-align:center; font-size:12px; }
  .error { color:#ff9b9b; background:#2b1215; border:1px solid #6b2b31; padding:10px 12px; border-radius:6px; font-size:12px; white-space:pre-wrap; }
  .notice { color:#f2cc60; background:#241d0c; border:1px solid #5e4a12; padding:9px 12px; border-radius:6px; font-size:12px; margin-bottom:12px; }
  .toolbar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:12px; }
  select, input[type=text], input[type=date], textarea { background:#0c131b; border:1px solid var(--border); color:var(--text); padding:7px 9px; border-radius:5px; font-size:12px; font-family:inherit; }
  textarea { width:100%; min-height:92px; resize:vertical; }
  select:focus, input:focus, textarea:focus { outline:none; border-color:#2f7f89; }
  .pill { display:inline-flex; padding:2px 8px; border-radius:999px; background:#16212d; color:#b9c8d9; font-size:10px; font-weight:700; }
  .metric { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px; margin-top:10px; }
  .metric > div { background:#0c131b; border:1px solid #1b2735; border-radius:5px; padding:8px 10px; }
  .metric b { display:block; font-size:16px; margin-top:3px; }
  .check { border-top:1px solid #1b2735; padding:14px 0; }
  .check:first-child { border-top:0; padding-top:0; }
  .path { color:var(--muted); font-family:var(--mono); font-size:10px; margin-top:8px; overflow-wrap:anywhere; }
  pre { background:#0a1017; border:1px solid #1b2735; border-radius:5px; padding:10px; overflow:auto; max-height:260px; font-family:var(--mono); font-size:11px; color:#c6d3e2; white-space:pre-wrap; overflow-wrap:anywhere; }
  .chat-answer { white-space:pre-wrap; line-height:1.7; font-size:13px; }
  .suggestion { background:#0c131b; border:1px solid #1b2735; border-radius:6px; padding:12px; margin-bottom:10px; }
  .suggestion h3 { margin-bottom:6px; }
  .suggestion ul { margin:6px 0 0 18px; padding:0; color:#b9c8d9; font-size:12px; line-height:1.6; }
  .list { margin:0; padding-left:18px; color:#b9c8d9; font-size:12px; line-height:1.7; }
  .right { text-align:right; }
  .nowrap { white-space:nowrap; }
  .clickable { cursor:pointer; }
  .detail { background:#0c131b; border:1px solid #1b2735; border-radius:6px; padding:12px; margin-top:12px; }
  .filters { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
  @media (max-width:1100px) { .kpis { grid-template-columns:repeat(2,minmax(0,1fr)); } .cols, .cards { grid-template-columns:1fr; } }
  @media (max-width:760px) { .layout { display:block; } .sidebar { width:100%; height:auto; position:static; } nav { display:flex; flex-wrap:wrap; } nav a { margin:0 4px 0 0; } .main { padding:18px; } .kpis { grid-template-columns:1fr; } }
</style>
</head>
<body data-page="__PAGE__">
<div class="layout">
  <aside class="sidebar">
    <div class="brand">Fin<span>DQ</span><small>FINANCIAL DATA QUALITY</small></div>
    <nav>
      <a href="/finance/dashboard" data-nav="overview">总览 Overview</a>
      <a href="/finance/dashboard/quality" data-nav="quality">质量检测 Quality</a>
      <a href="/finance/dashboard/quarantine" data-nav="quarantine">异常隔离 Quarantine</a>
      <a href="/finance/dashboard/consistency" data-nav="consistency">跨层一致性 Consistency</a>
      <a href="/finance/dashboard/agent" data-nav="agent">智能分析 Agent</a>
      <a href="/dashboard" data-nav="legacy">Legacy Dashboard</a>
    </nav>
    <div class="sidebar-foot">Local demo<br/>SQLite warehouse<br/>No production writes</div>
  </aside>
  <div class="main">
    <header class="topbar">
      <div><div class="eyebrow">ODS → DWD → DWS → ADS</div><h1 id="page-title">__TITLE__</h1></div>
      <button class="btn ghost" id="refresh">刷新数据</button>
    </header>
    <div id="app"><div class="empty">Loading…</div></div>
  </div>
</div>
<script>
const PAGE = "__PAGE__";
const TITLES = {
  overview: "金融数据质量总览",
  quality: "质量检测",
  quarantine: "异常数据隔离",
  consistency: "ODS / DWD / DWS / ADS 一致性",
  agent: "金融数据质量 Agent"
};
document.getElementById("page-title").textContent = TITLES[PAGE] || "金融数据质量";
document.querySelectorAll("nav a").forEach(a => { if (a.dataset.nav === PAGE) a.classList.add("active"); });
const app = document.getElementById("app");

const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
const fmt = value => Number(value ?? 0).toLocaleString("en-US", {maximumFractionDigits: 2});
const pct = value => `${(Number(value || 0) * 100).toFixed(1)}%`;
const badge = status => `<span class="badge ${esc(status)}">${esc(status)}</span>`;
const scoreClass = score => score >= 90 ? "PASS" : score >= 70 ? "WARN" : "FAIL";

async function getJSON(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${response.status} ${await response.text()}`);
  return response.json();
}
async function postJSON(url, body) {
  const response = await fetch(url, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body || {})});
  if (!response.ok) throw new Error(`${response.status} ${await response.text()}`);
  return response.json();
}
function kpi(label, value, sub, tone) {
  return `<div class="panel"><div class="kpi-label">${esc(label)}</div><div class="kpi-value" style="color:${tone || "var(--text)"}">${value}</div><div class="kpi-sub">${esc(sub || "")}</div></div>`;
}
function empty(text) { return `<div class="empty">${esc(text)}</div>`; }
function showError(error) { app.innerHTML = `<div class="error">${esc(error.message || error)}</div>`; }
function trendSvg(points) {
  if (!points.length) return empty("暂无历史运行，先到质量检测页触发一次检测。");
  const w = 820, h = 190, pad = 26;
  const x = i => pad + i * (w - pad * 2) / Math.max(points.length - 1, 1);
  const y = v => h - pad - (Number(v) / 100) * (h - pad * 2);
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.quality_score).toFixed(1)}`).join(" ");
  const area = `${line} L${x(points.length - 1).toFixed(1)},${h - pad} L${x(0).toFixed(1)},${h - pad} Z`;
  const dots = points.map((p, i) => `<circle cx="${x(i).toFixed(1)}" cy="${y(p.quality_score).toFixed(1)}" r="3.5" fill="${p.quality_score >= 90 ? "#3fb950" : p.quality_score >= 70 ? "#d29922" : "#f85149"}"><title>${esc(p.started_at)} · ${p.quality_score} · ${esc(p.status)}</title></circle>`).join("");
  const labels = points.map((p, i) => i % Math.max(1, Math.ceil(points.length / 6)) === 0 ? `<text x="${x(i).toFixed(1)}" y="${h - 8}" fill="#8fa3b8" font-size="9" text-anchor="middle">${esc((p.started_at || "").slice(5, 10))}</text>` : "").join("");
  return `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="quality score trend" style="width:100%;height:auto">
    <defs><linearGradient id="g" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#39c5cf" stop-opacity=".28"/><stop offset="1" stop-color="#39c5cf" stop-opacity="0"/></linearGradient></defs>
    ${[0,25,50,75,100].map(v => `<line x1="${pad}" x2="${w-pad}" y1="${y(v)}" y2="${y(v)}" stroke="#1b2735" stroke-width="1"/><text x="${pad-7}" y="${y(v)+3}" fill="#56677a" font-size="9" text-anchor="end">${v}</text>`).join("")}
    <path d="${area}" fill="url(#g)"/><path d="${line}" fill="none" stroke="#39c5cf" stroke-width="2.5"/>${dots}${labels}
  </svg>`;
}
function statusBars(counts) {
  const entries = Object.entries(counts || {}).sort((a,b) => b[1] - a[1]);
  if (!entries.length) return empty("暂无失败规则分布");
  const max = Math.max(...entries.map(item => item[1]), 1);
  return entries.map(([key, value]) => `<div style="margin-bottom:10px"><div style="display:flex;justify-content:space-between;font-size:11px"><span>${esc(key)}</span><b>${value}</b></div><div class="score-bar"><div style="width:${(value/max*100).toFixed(0)}%;background:${key === "CRITICAL" ? "#f85149" : key === "HIGH" ? "#ffb77a" : key === "MEDIUM" ? "#d29922" : "#58a6ff"}"></div></div></div>`).join("");
}
function runRows(points) {
  if (!points.length) return empty("暂无运行记录");
  return `<table><thead><tr><th>Run ID</th><th>开始时间</th><th>状态</th><th class="right">评分</th><th class="right">失败规则</th></tr></thead><tbody>${[...points].reverse().map(p => `<tr><td class="mono">${esc(p.run_id)}</td><td class="muted">${esc(p.started_at)}</td><td>${badge(p.status)}</td><td class="right">${p.quality_score}</td><td class="right">${p.failed_rules}</td></tr>`).join("")}</tbody></table>`;
}

async function pageOverview() {
  const [summary, consistency] = await Promise.all([
    getJSON("/finance/dashboard/summary"),
    getJSON("/finance/consistency")
  ]);
  const run = summary.latest_run;
  if (!run) {
    app.innerHTML = `<div class="notice">还没有质量运行记录。前往 <a href="/finance/dashboard/quality">质量检测</a> 手动触发一次。</div>` +
      `<div class="grid cards">${Object.entries(summary.quarantine.by_table || {}).map(([table, count]) => `<div class="panel"><h2>${esc(table)}</h2><div class="kpi-value" style="font-size:24px">${count}</div><div class="kpi-sub">隔离记录</div></div>`).join("") || empty("暂无隔离记录")}</div>`;
    return;
  }
  const tableCards = Object.entries(summary.table_scores).map(([table, score]) => `<div class="panel"><div class="panel-head"><h2>${esc(table)}</h2>${badge(scoreClass(score))}</div><div class="kpi-value" style="font-size:28px">${score}</div><div class="score-bar"><div style="width:${score}%"></div></div></div>`).join("");
  const consistencyCards = consistency.checks.map(check => `<div class="check"><div class="panel-head"><h3>${esc(check.rule_id)} · ${esc(check.rule_name)}</h3>${badge(check.status)}</div><div class="muted small">${esc(check.source_table)} → ${esc(check.target_table)} · 差异 ${check.difference_count}</div>${check.metrics.map(metric => `<div class="metric"><div><span class="muted">源</span><b>${fmt(metric.source_value)}</b></div><div><span class="muted">目标</span><b>${fmt(metric.target_value)}</b></div><div><span class="muted">差异</span><b style="color:${metric.passed ? "var(--ok)" : "var(--bad)"}">${fmt(metric.difference)}</b></div></div>`).join("")}${check.differences.length ? `<div class="path">示例: ${check.differences.slice(0,2).map(d => `${esc(d.key)} (${esc(d.metric)} ${fmt(d.difference)})`).join(" · ")}</div>` : ""}</div>`).join("");
  app.innerHTML = `
    <div class="grid kpis">
      ${kpi("最新评分", run.quality_score, run.status, run.quality_score >= 90 ? "var(--ok)" : run.quality_score >= 70 ? "var(--warn)" : "var(--bad)")}
      ${kpi("规则通过率", pct(summary.rule_pass_rate), `${run.passed_rules} / ${run.total_rules} 条规则`)}
      ${kpi("异常记录", summary.latest_run.abnormal_record_count, `隔离 ${summary.quarantine.total} 条，OPEN ${summary.quarantine.open_count} 条`, "var(--warn)")}
      ${kpi("跨层一致性", `${consistency.passed_count}/${consistency.check_count}`, `${consistency.failed_count} 项失败`, consistency.failed_count ? "var(--bad)" : "var(--ok)")}
    </div>
    <div class="grid cols" style="margin-bottom:14px">
      <div class="panel"><div class="panel-head"><h2>质量评分趋势</h2><span class="pill">最近 ${summary.trend.length} 次运行</span></div>${trendSvg(summary.trend)}</div>
      <div class="panel"><div class="panel-head"><h2>失败规则分布</h2><span class="pill">按严重级</span></div>${statusBars(summary.failed_by_severity)}<div class="panel-head" style="margin-top:18px"><h2>隔离表分布</h2><span class="pill">${summary.quarantine.total} 条</span></div>${statusBars(summary.quarantine.by_table)}</div>
    </div>
    <div class="panel" style="margin-bottom:14px"><div class="panel-head"><h2>各数据表质量评分</h2><a href="/finance/dashboard/quality">查看规则明细 →</a></div><div class="grid cards">${tableCards || empty("暂无表级结果")}</div></div>
    <div class="grid cols" style="margin-bottom:14px">
      <div class="panel"><div class="panel-head"><h2>层评分</h2></div><div class="grid kpis" style="grid-template-columns:repeat(4,minmax(0,1fr))">${Object.entries(summary.layer_scores).map(([layer, score]) => `<div><div class="kpi-label">${esc(layer.toUpperCase())}</div><div class="kpi-value" style="font-size:26px">${score}</div></div>`).join("")}</div><div class="panel-head" style="margin-top:18px"><h2>ODS / DWD / DWS / ADS 一致性</h2><a href="/finance/dashboard/consistency">详情 →</a></div>${consistencyCards}</div>
      <div class="panel"><div class="panel-head"><h2>最近检测任务</h2><a href="/finance/dashboard/quality">全部 →</a></div>${runRows(summary.trend)}</div>
    </div>`;
}

async function pageQuality() {
  const runs = await getJSON("/finance/quality-runs?limit=20");
  const latestId = runs.length ? runs[0].run_id : null;
  const selectedId = new URLSearchParams(location.search).get("run") || latestId;
  const detail = selectedId ? await getJSON(`/finance/quality-runs/${selectedId}`) : null;
  const ruleRows = detail ? detail.results.map(result => `<tr>
      <td class="mono">${esc(result.rule_id)}</td>
      <td>${esc(result.rule_name)}</td>
      <td>${badge(result.severity)}</td>
      <td>${badge(result.status)}</td>
      <td class="right">${result.checked_count}</td>
      <td class="right">${result.failed_count}</td>
      <td class="mono">${result.failed_record_keys.length ? esc(result.failed_record_keys.slice(0,3).join(", ")) : "—"}${result.failed_record_keys.length > 3 ? " …" : ""}</td>
      <td><details><summary class="small muted clickable">证据</summary><pre>${esc(JSON.stringify(result.evidence, null, 2).slice(0, 1800))}</pre></details></td>
    </tr>`).join("") : "";
  app.innerHTML = `
    <div class="toolbar"><button class="btn primary" id="run-quality">手动触发质量检测</button><span class="muted small">运行 24 条规则，写入 quality_runs / rule_results / quarantine_records</span></div>
    <div id="run-notice"></div>
    <div class="grid cols" style="margin-bottom:14px">
      <div class="panel"><div class="panel-head"><h2>最新运行</h2>${detail ? badge(detail.status) : ""}</div>${detail ? `<div class="grid kpis" style="grid-template-columns:repeat(4,minmax(0,1fr))">${kpi("评分", detail.quality_score, "0-100")}${kpi("规则", `${detail.passed_rules}/${detail.total_rules}`, `失败 ${detail.failed_rules}`)}${kpi("异常记录", detail.abnormal_record_count, `隔离 ${detail.quarantine_record_count}`, "var(--warn)")}${kpi("耗时", `${detail.results.reduce((sum, item) => sum + item.duration_ms, 0)}ms`, "规则执行时间")}</div><div class="mono muted small" style="margin-top:12px">${esc(detail.run_id)} · ${esc(detail.started_at)}</div>` : empty("暂无运行")}</div>
      <div class="panel"><div class="panel-head"><h2>历史运行</h2></div><div class="scroll">${runs.length ? `<table><thead><tr><th>Run</th><th>状态</th><th class="right">评分</th><th class="right">失败</th></tr></thead><tbody>${runs.map(run => `<tr><td><a class="mono" href="?run=${encodeURIComponent(run.run_id)}">${esc(run.run_id)}</a></td><td>${badge(run.status)}</td><td class="right">${run.quality_score}</td><td class="right">${run.failed_rules}</td></tr>`).join("")}</tbody></table>` : empty("暂无历史")}</div></div>
    </div>
    <div class="panel flush"><div class="panel-head" style="padding:14px 16px 0"><h2>规则明细</h2><span class="pill">${detail ? detail.total_rules : 0} 条</span></div><div class="scroll"><table><thead><tr><th>规则</th><th>名称</th><th>严重级</th><th>状态</th><th class="right">检查</th><th class="right">失败</th><th>失败键</th><th>证据</th></tr></thead><tbody>${ruleRows || `<tr><td colspan="8">${empty("暂无规则结果")}</td></tr>`}</tbody></table></div></div>`;
  const button = document.getElementById("run-quality");
  if (button) button.addEventListener("click", async () => {
    button.disabled = true; button.textContent = "检测运行中…";
    try { await postJSON("/finance/quality-runs", {trigger:"manual"}); history.replaceState(null, "", "/finance/dashboard/quality"); await pageQuality(); }
    catch (error) { document.getElementById("run-notice").innerHTML = `<div class="error">${esc(error.message)}</div>`; button.disabled = false; button.textContent = "手动触发质量检测"; }
  });
}

async function pageQuarantine() {
  const [catalog, rules] = await Promise.all([getJSON("/finance/catalog"), getJSON("/finance/rules")]);
  app.innerHTML = `
    <div class="panel" style="margin-bottom:14px"><div class="toolbar filters">
      <select id="q-table"><option value="">全部表</option>${catalog.map(t => `<option value="${esc(t.table_name)}">${esc(t.table_name)}</option>`).join("")}</select>
      <select id="q-rule"><option value="">全部规则</option>${rules.map(r => `<option value="${esc(r.rule_id)}">${esc(r.rule_id)} · ${esc(r.rule_name)}</option>`).join("")}</select>
      <select id="q-severity"><option value="">全部严重级</option>${["CRITICAL","HIGH","MEDIUM","LOW"].map(s => `<option>${s}</option>`).join("")}</select>
      <select id="q-status"><option value="">全部状态</option>${["OPEN","ACKNOWLEDGED","IGNORED"].map(s => `<option>${s}</option>`).join("")}</select>
      <input type="date" id="q-from" title="发现开始日期" /><input type="date" id="q-to" title="发现结束日期" />
      <button class="btn" id="q-apply">筛选</button><a class="btn ghost" id="q-export" href="/finance/quarantine/export.csv">导出 CSV</a>
    </div><div class="muted small">隔离记录保留原始行或跨层差异载荷；状态更新只修改质量元数据。</div></div>
    <div class="grid cols"><div class="panel flush"><div class="panel-head" style="padding:14px 16px 0"><h2>隔离记录</h2><span class="pill" id="q-total">—</span></div><div class="scroll" id="q-list"></div></div><div class="panel" id="q-detail">${empty("选择一条记录查看详情")}</div></div>`;
  const params = (offset) => {
    const search = new URLSearchParams();
    for (const [key, id] of [["table","q-table"],["rule_id","q-rule"],["severity","q-severity"],["status","q-status"],["date_from","q-from"],["date_to","q-to"]]) {
      const value = document.getElementById(id).value; if (value) search.set(key, value);
    }
    search.set("limit", "50"); search.set("offset", String(offset || 0));
    return search;
  };
  async function load(offset) {
    const search = params(offset);
    const data = await getJSON(`/finance/quarantine?${search.toString()}`);
    document.getElementById("q-total").textContent = `${data.total} 条`;
    document.getElementById("q-export").href = `/finance/quarantine/export.csv?${search.toString()}`;
    document.getElementById("q-list").innerHTML = data.items.length ? `<table><thead><tr><th>ID</th><th>严重级</th><th>规则</th><th>表</th><th>记录键</th><th>状态</th><th>发现时间</th></tr></thead><tbody>${data.items.map(item => `<tr class="clickable" data-id="${item.id}"><td class="mono">${item.id}</td><td>${badge(item.severity)}</td><td class="mono">${esc(item.rule_id)}</td><td>${esc(item.table_name)}</td><td class="mono">${esc(item.record_key)}</td><td>${badge(item.status)}</td><td class="muted small nowrap">${esc(item.discovered_at)}</td></tr>`).join("")}</tbody></table><div class="toolbar" style="padding:10px 16px"><button class="btn small" id="q-prev" ${offset<=0?"disabled":""}>上一页</button><span class="muted small">${offset + 1}–${offset + data.items.length} / ${data.total}</span><button class="btn small" id="q-next" ${offset + data.items.length>=data.total?"disabled":""}>下一页</button></div>` : empty("没有符合条件的隔离记录");
    document.querySelectorAll("#q-list tbody tr").forEach(row => row.addEventListener("click", () => showDetail(row.dataset.id)));
    const prev = document.getElementById("q-prev"), next = document.getElementById("q-next");
    if (prev) prev.addEventListener("click", () => load(Math.max(0, offset - 50)));
    if (next) next.addEventListener("click", () => load(offset + 50));
  }
  async function showDetail(id) {
    const item = await getJSON(`/finance/quarantine/${id}`);
    if (!item) return;
    document.getElementById("q-detail").innerHTML = `<div class="panel-head"><h2>记录 #${item.id}</h2>${badge(item.status)}</div>
      <div class="mono small muted">${esc(item.run_id)} · ${esc(item.rule_id)} · ${esc(item.table_name)} · ${esc(item.record_key)}</div>
      <p class="small">${esc(item.reason)}</p><div class="toolbar"><button class="btn small" data-status="ACKNOWLEDGED">标记 ACKNOWLEDGED</button><button class="btn small" data-status="IGNORED">忽略</button><button class="btn small" data-status="OPEN">重新打开</button></div>
      <pre>${esc(JSON.stringify(item.record, null, 2))}</pre>`;
    document.querySelectorAll("#q-detail [data-status]").forEach(button => button.addEventListener("click", async () => {
      await fetch(`/finance/quarantine/${item.id}`, {method:"PATCH", headers:{"Content-Type":"application/json"}, body:JSON.stringify({status:button.dataset.status})});
      await pageQuarantine();
    }));
  }
  document.getElementById("q-apply").addEventListener("click", () => load(0));
  await load(0);
}

async function pageConsistency() {
  const consistency = await getJSON("/finance/consistency");
  const cards = consistency.checks.map(check => {
    const metrics = check.metrics.map(metric => `<div class="metric"><div><span class="muted">${esc(metric.metric)} 源</span><b>${fmt(metric.source_value)}</b></div><div><span class="muted">目标</span><b>${fmt(metric.target_value)}</b></div><div><span class="muted">差异</span><b style="color:${metric.passed ? "var(--ok)" : "var(--bad)"}">${fmt(metric.difference)}</b></div></div>`).join("");
    const differences = check.differences.length ? `<table><thead><tr><th>维度键</th><th>指标</th><th class="right">源</th><th class="right">目标</th><th class="right">差异</th><th>可能原因</th></tr></thead><tbody>${check.differences.slice(0,8).map(difference => `<tr><td class="mono">${esc(difference.key)}</td><td>${esc(difference.metric)}</td><td class="right">${fmt(difference.source_value)}</td><td class="right">${fmt(difference.target_value)}</td><td class="right" style="color:var(--bad)">${fmt(difference.difference)}</td><td class="small">${esc((difference.reason_candidates || []).join(" / "))}</td></tr>`).join("")}</tbody></table>` : `<div class="empty">该检查通过</div>`;
    return `<div class="panel" style="margin-bottom:14px"><div class="panel-head"><div><h2>${esc(check.rule_id)} · ${esc(check.rule_name)}</h2><span class="muted small">${esc(check.source_table)} → ${esc(check.target_table)}</span></div>${badge(check.status)}</div>${metrics}${differences}<div class="path">Lineage: ${(check.lineage_paths[0] || []).map(esc).join(" → ") || "—"}</div></div>`;
  }).join("");
  app.innerHTML = `<div class="grid kpis">${kpi("检查项", consistency.check_count, "8 条跨层规则")}${kpi("通过", consistency.passed_count, "PASS", "var(--ok)")}${kpi("失败", consistency.failed_count, "FAIL", "var(--bad)")}${kpi("日期范围", `${consistency.date_from} ~ ${consistency.date_to}`, "可复现 as_of "+consistency.as_of)}</div>${cards}`;
}

async function pageAgent() {
  app.innerHTML = `<div class="grid cols"><div class="panel"><div class="panel-head"><h2>向 Agent 提问</h2><span class="pill">Read-only</span></div><form id="agent-form"><textarea id="agent-question">分析当前金融交易数据质量，指出主要异常、跨层一致性问题并给出修复建议。</textarea><div class="toolbar" style="margin-top:10px"><button class="btn primary" type="submit">运行 Agent</button><span class="muted small">无 OPENAI_API_KEY 时自动使用确定性工具链</span></div></form><div id="agent-result" style="margin-top:16px">${empty("Agent 结果会显示在这里")}</div></div><div class="panel" id="agent-side">${empty("选择运行后可查看工具轨迹与建议")}</div></div>`;
  document.getElementById("agent-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.target.querySelector("button"); button.disabled = true; button.textContent = "运行中…";
    const resultBox = document.getElementById("agent-result");
    resultBox.innerHTML = `<div class="empty">Agent 正在执行工具调用…</div>`;
    try {
      const report = await postJSON("/finance/agent/query", {question:document.getElementById("agent-question").value});
      const suggestions = report.suggestions.map(suggestion => `<div class="suggestion"><h3>${esc(suggestion.rule_id)} · ${esc(suggestion.title)} <span class="badge PASS">READ ONLY</span></h3><div class="small muted">可能原因：${esc((suggestion.root_cause_candidates || []).join("；"))}</div><ul>${suggestion.suggested_actions.map(action => `<li>${esc(action)}</li>`).join("")}</ul><div class="path">验证：${esc((suggestion.verification_steps || []).join("；"))}</div></div>`).join("") || empty("暂无建议");
      resultBox.innerHTML = `<div class="panel-head"><h2>${esc(report.status)}</h2>${badge(report.status)}</div>${report.fallback_status ? `<div class="notice">降级模式：${esc(report.fallback_status)}${report.error ? " · " + esc(report.error) : ""}</div>` : ""}<div class="chat-answer">${esc(report.final_answer)}</div><div class="metric">${report.quality_run ? `<div><span class="muted">质量评分</span><b>${report.quality_run.quality_score}</b></div><div><span class="muted">隔离记录</span><b>${report.quality_run.quarantine_record_count}</b></div>` : ""}<div><span class="muted">验证</span><b style="color:${report.verification.passed ? "var(--ok)" : "var(--bad)"}">${report.verification.passed ? "PASS" : "FAIL"}</b></div></div><h3 style="margin-top:16px">修复建议</h3>${suggestions}<div class="path">Agent run: ${esc(report.agent_run_id)} · 引用: ${esc((report.citations || []).join(", "))}</div>`;
      document.getElementById("agent-side").innerHTML = `<div class="panel-head"><h2>工具轨迹</h2><span class="pill">${report.tool_calls.length} 次调用</span></div><div class="scroll"><table><thead><tr><th>工具</th><th>参数</th><th>结果预览</th></tr></thead><tbody>${report.tool_calls.map(call => `<tr><td class="mono">${esc(call.tool_name)}</td><td><pre>${esc(JSON.stringify(call.arguments))}</pre></td><td><pre>${esc(JSON.stringify(call.result_preview, null, 2))}</pre></td></tr>`).join("")}</tbody></table></div>`;
    } catch (error) { resultBox.innerHTML = `<div class="error">${esc(error.message)}</div>`; }
    button.disabled = false; button.textContent = "运行 Agent";
  });
}

document.getElementById("refresh").addEventListener("click", init);
async function init() {
  try {
    if (PAGE === "overview") await pageOverview();
    else if (PAGE === "quality") await pageQuality();
    else if (PAGE === "quarantine") await pageQuarantine();
    else if (PAGE === "consistency") await pageConsistency();
    else if (PAGE === "agent") await pageAgent();
    else await pageOverview();
  } catch (error) { showError(error); }
}
init();
</script>
</body>
</html>'''


def render_finance_dashboard(page: str = "overview") -> str:
    titles = {
        "overview": "金融数据质量总览",
        "quality": "质量检测",
        "quarantine": "异常数据隔离",
        "consistency": "ODS / DWD / DWS / ADS 一致性",
        "agent": "金融数据质量 Agent",
    }
    return (
        TEMPLATE.replace("__PAGE__", page)
        .replace("__TITLE__", titles.get(page, "金融数据质量"))
    )
