// Voltix AI - Database Readings & NILM Dataset / Model Lab Dashboards

document.addEventListener('DOMContentLoaded', () => {
  const viewTabs = document.querySelectorAll('#view-nav .view-tab');
  const viewContainers = document.querySelectorAll('.view-container');
  const dbPillBtn = document.getElementById('db-pill');

  // --- Charts Registry ---
  let dbPowerChart = null;
  let dbVoltageChart = null;
  let dsAggregateChart = null;
  let dsAppliancesChart = null;

  // --- DB State ---
  let dbOffset = 0;
  let dbTotalCount = 0;
  let dbLastTsMs = null;
  let dbLoadedOnce = false;

  // --- Dataset State ---
  let dsLoadedOnce = false;
  let dsEventsCache = [];

  function themeColors() {
    const isDark = document.body.classList.contains('dark-theme');
    return {
      grid: isDark ? 'rgba(255, 255, 255, 0.06)' : '#e2e8f0',
      tick: isDark ? '#94a3b8' : '#475569',
    };
  }

  window.refreshDashboardChartThemes = (gridColor, tickColor) => {
    [dbPowerChart, dbVoltageChart, dsAggregateChart, dsAppliancesChart].forEach((ch) => {
      if (!ch) return;
      Object.values(ch.options.scales || {}).forEach((sc) => {
        if (sc.grid) sc.grid.color = gridColor;
        if (sc.ticks) sc.ticks.color = tickColor;
      });
      ch.update('none');
    });
  };

  function fmtTs(ms) {
    if (!ms) return '--';
    const d = new Date(Number(ms));
    return d.toLocaleString([], {
      month: 'short',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    });
  }

  function fmtShortTime(ms) {
    const d = new Date(Number(ms));
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  }

  function fmtDuration(ms) {
    const s = Math.round(Number(ms) / 1000);
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    if (m < 60) return `${m}m ${s % 60}s`;
    const h = Math.floor(m / 60);
    return `${h}h ${m % 60}m`;
  }

  function formatBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n >= 1048576) return `${(n / 1048576).toFixed(1)} MB`;
    if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${n} B`;
  }

  function statusBadgeHtml(status) {
    const s = String(status || 'UNKNOWN');
    let cls = 'pill-ok';
    if (s.includes('OVERLOAD') || s.includes('STATOR')) cls = 'pill-bad';
    else if (s.includes('WEAR') || s.includes('DRIFT')) cls = 'pill-warn';
    return `<span class="pill-badge ${cls}">${s}</span>`;
  }

  // --- View Switching ---
  function switchView(viewName) {
    viewTabs.forEach((btn) => {
      btn.classList.toggle('active', btn.getAttribute('data-view') === viewName);
    });
    viewContainers.forEach((vc) => {
      vc.classList.toggle('active', vc.id === `view-${viewName}`);
    });
    if (window.location.hash !== `#${viewName}`) {
      history.replaceState(null, '', `#${viewName}`);
    }
    if (viewName === 'database') {
      if (!dbLoadedOnce) {
        dbLoadedOnce = true;
        loadDatabaseDashboard();
      }
    } else if (viewName === 'dataset') {
      if (!dsLoadedOnce) {
        dsLoadedOnce = true;
        loadDatasetDashboard();
      }
    }
    if (window.lucide) window.lucide.createIcons();
  }

  viewTabs.forEach((btn) => {
    btn.addEventListener('click', () => {
      switchView(btn.getAttribute('data-view'));
    });
  });

  if (dbPillBtn) {
    dbPillBtn.addEventListener('click', () => switchView('database'));
  }

  // =========================================================================
  // DATABASE READINGS DASHBOARD
  // =========================================================================
  const dbRangeSelect = document.getElementById('db-range-select');
  const dbStatusFilter = document.getElementById('db-status-filter');
  const dbOrderSelect = document.getElementById('db-order-select');
  const dbPageSizeSelect = document.getElementById('db-pagesize-select');
  const btnDbRefresh = document.getElementById('btn-db-refresh');
  const btnDbExport = document.getElementById('btn-db-export');
  const btnDbPrev = document.getElementById('btn-db-prev');
  const btnDbNext = document.getElementById('btn-db-next');
  const btnDbRunPredict = document.getElementById('btn-db-run-predict');

  function getDbTimeBounds() {
    const val = dbRangeSelect ? dbRangeSelect.value : 'all';
    if (val === 'all' || !dbLastTsMs) return { start: null, end: null };
    const durations = { '1h': 3600e3, '6h': 6 * 3600e3, '24h': 24 * 3600e3, '7d': 7 * 86400e3 };
    const span = durations[val];
    if (!span) return { start: null, end: null };
    return { start: Math.max(0, dbLastTsMs - span), end: dbLastTsMs };
  }

  function buildRangeQuery(extra = {}) {
    const params = new URLSearchParams();
    const { start, end } = getDbTimeBounds();
    if (start !== null) params.set('start', String(start));
    if (end !== null) params.set('end', String(end));
    Object.entries(extra).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== '') params.set(k, String(v));
    });
    const qs = params.toString();
    return qs ? `?${qs}` : '';
  }

  async function loadDatabaseDashboard() {
    try {
      const statusRes = await fetch('/api/db/status', { cache: 'no-store' });
      const status = statusRes.ok ? await statusRes.json() : {};
      dbLastTsMs = status.last_timestamp_ms || Date.now();

      if (btnDbExport) {
        btnDbExport.href = `/api/db/export.csv${buildRangeQuery()}`;
      }

      const [sumRes, seriesRes, gapsRes, alertsRes] = await Promise.all([
        fetch(`/api/db/summary${buildRangeQuery()}`, { cache: 'no-store' }),
        fetch(`/api/db/series${buildRangeQuery({ max_points: 320 })}`, { cache: 'no-store' }),
        fetch(`/api/db/gaps${buildRangeQuery({ expected_interval_ms: 3500, tolerance_ratio: 2.0 })}`, { cache: 'no-store' }),
        fetch('/api/alerts?limit=40', { cache: 'no-store' }),
      ]);

      const summary = sumRes.ok ? await sumRes.json() : {};
      const series = seriesRes.ok ? await seriesRes.json() : { points: [] };
      const gaps = gapsRes.ok ? await gapsRes.json() : {};
      const alerts = alertsRes.ok ? await alertsRes.json() : [];

      renderDbKpis(status, summary, gaps);
      renderDbCharts(series.points || []);
      renderDbGaps(gaps);
      renderDbAlerts(alerts);

      dbOffset = 0;
      await Promise.all([loadDbReadingsPage(), loadDbPrediction()]);
    } catch (err) {
      console.error('Database dashboard load error:', err);
    }
  }

  function renderDbKpis(status, summary, gaps) {
    const count = Number(summary.count || 0);
    const elCount = document.getElementById('db-kpi-count');
    const elSize = document.getElementById('db-kpi-size');
    const elPower = document.getElementById('db-kpi-power');
    const elPowerSub = document.getElementById('db-kpi-power-sub');
    const elKwh = document.getElementById('db-kpi-kwh');
    const elVolt = document.getElementById('db-kpi-voltage');
    const elVoltSub = document.getElementById('db-kpi-voltage-sub');
    const elPfHealth = document.getElementById('db-kpi-pf-health');
    const elHzSub = document.getElementById('db-kpi-hz-sub');
    const elGaps = document.getElementById('db-kpi-gaps');
    const elGapsSub = document.getElementById('db-kpi-gaps-sub');
    const elRangeSub = document.getElementById('db-range-subtitle');

    if (elCount) elCount.textContent = count.toLocaleString();
    if (elSize) elSize.textContent = `Total DB: ${Number(status.telemetry_count || 0).toLocaleString()} rows · ${formatBytes(status.size_bytes)}`;
    if (elPower) elPower.textContent = `${Number(summary.avg_kw || 0).toFixed(3)} / ${Number(summary.peak_kw || 0).toFixed(3)} kW`;
    if (elPowerSub) elPowerSub.textContent = `Min ${Number(summary.min_kw || 0).toFixed(3)} kW`;
    if (elKwh) elKwh.textContent = `${Number(summary.energy_kwh_span || 0).toFixed(3)} kWh`;
    if (elVolt) elVolt.textContent = `${Number(summary.avg_voltage_v || 0).toFixed(1)} V`;
    if (elVoltSub) elVoltSub.textContent = `Range ${Number(summary.min_voltage_v || 0).toFixed(1)}–${Number(summary.max_voltage_v || 0).toFixed(1)} V`;
    if (elPfHealth) elPfHealth.textContent = `${Number(summary.avg_pf || 0).toFixed(2)} PF · ${Number(summary.avg_health_score || 0).toFixed(1)}%`;
    if (elHzSub) elHzSub.textContent = `Avg Grid Freq: ${Number(summary.avg_hz || 0).toFixed(2)} Hz`;

    const gapCnt = Number(gaps.gap_count || 0);
    if (elGaps) {
      elGaps.textContent = gapCnt === 0 ? '100% Intact' : `${gapCnt} Gaps`;
      elGaps.className = `mini-kpi-val font-mono ${gapCnt === 0 ? 'text-emerald' : 'text-amber'}`;
    }
    if (elGapsSub) {
      elGapsSub.textContent = gapCnt === 0 ? 'Zero missing intervals' : `${gaps.total_missing || 0} est. missing · max ${fmtDuration(gaps.largest_gap_ms || 0)}`;
    }
    if (elRangeSub && summary.first_timestamp_ms && summary.last_timestamp_ms) {
      elRangeSub.textContent = `Window: ${fmtTs(summary.first_timestamp_ms)} → ${fmtTs(summary.last_timestamp_ms)} (${count.toLocaleString()} readings)`;
    }
  }

  function renderDbCharts(points) {
    const tc = themeColors();
    const labels = points.map((p) => fmtShortTime(p.timestamp_ms));
    const totalKw = points.map((p) => p.total_kw);
    const em4mKw = points.map((p) => p.em4m_kw);
    const em2mKw = points.map((p) => p.em2m_kw);
    const health = points.map((p) => p.health_score);

    const pMeta = document.getElementById('db-power-chart-meta');
    if (pMeta) pMeta.textContent = `${points.length} sampled points`;

    const ctxP = document.getElementById('dbPowerChart');
    if (ctxP) {
      if (dbPowerChart) dbPowerChart.destroy();
      dbPowerChart = new Chart(ctxP.getContext('2d'), {
        type: 'line',
        data: {
          labels,
          datasets: [
            { label: 'Total kW', data: totalKw, borderColor: '#1d4ed8', backgroundColor: 'rgba(29,78,216,0.1)', borderWidth: 2, pointRadius: 0, fill: true, yAxisID: 'y' },
            { label: 'EM4M kW', data: em4mKw, borderColor: '#047857', borderWidth: 1.5, pointRadius: 0, fill: false, yAxisID: 'y' },
            { label: 'EM2M kW', data: em2mKw, borderColor: '#b45309', borderWidth: 1.5, borderDash: [4, 3], pointRadius: 0, fill: false, yAxisID: 'y' },
            { label: 'Health %', data: health, borderColor: '#6d28d9', borderWidth: 1.5, pointRadius: 0, fill: false, yAxisID: 'y1' },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          interaction: { mode: 'index', intersect: false },
          plugins: { legend: { labels: { boxWidth: 12, font: { size: 11 } } } },
          scales: {
            x: { grid: { color: tc.grid }, ticks: { color: tc.tick, maxTicksLimit: 8 } },
            y: { position: 'left', beginAtZero: true, grid: { color: tc.grid }, ticks: { color: tc.tick, callback: (v) => `${v} kW` } },
            y1: { position: 'right', min: 0, max: 105, grid: { drawOnChartArea: false }, ticks: { color: tc.tick, callback: (v) => `${v}%` } },
          },
        },
      });
    }

    const v1 = points.map((p) => p.v1);
    const v2m = points.map((p) => p.em2m_v);
    const pf = points.map((p) => p.pf);
    const vMeta = document.getElementById('db-voltage-chart-meta');
    if (vMeta) vMeta.textContent = `${points.length} sampled points`;

    const ctxV = document.getElementById('dbVoltageChart');
    if (ctxV) {
      if (dbVoltageChart) dbVoltageChart.destroy();
      dbVoltageChart = new Chart(ctxV.getContext('2d'), {
        type: 'line',
        data: {
          labels,
          datasets: [
            { label: 'EM4M V1 (V)', data: v1, borderColor: '#dc2626', borderWidth: 1.8, pointRadius: 0, fill: false, yAxisID: 'y' },
            { label: 'EM2M V (V)', data: v2m, borderColor: '#0369a1', borderWidth: 1.8, pointRadius: 0, fill: false, yAxisID: 'y' },
            { label: 'Power Factor', data: pf, borderColor: '#047857', borderWidth: 1.5, borderDash: [3, 3], pointRadius: 0, fill: false, yAxisID: 'y1' },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          interaction: { mode: 'index', intersect: false },
          plugins: { legend: { labels: { boxWidth: 12, font: { size: 11 } } } },
          scales: {
            x: { grid: { color: tc.grid }, ticks: { color: tc.tick, maxTicksLimit: 8 } },
            y: { position: 'left', suggestedMin: 215, suggestedMax: 245, grid: { color: tc.grid }, ticks: { color: tc.tick, callback: (v) => `${v}V` } },
            y1: { position: 'right', min: 0, max: 1.05, grid: { drawOnChartArea: false }, ticks: { color: tc.tick } },
          },
        },
      });
    }
  }

  function renderDbGaps(gaps) {
    const badge = document.getElementById('db-gaps-badge');
    const tbody = document.getElementById('db-gaps-tbody');
    const list = gaps.gaps || [];
    if (badge) badge.textContent = `${gaps.gap_count || 0} gaps (> ${gaps.threshold_ms || 0} ms)`;
    if (!tbody) return;
    if (!list.length) {
      tbody.innerHTML = '<tr><td colspan="4" class="text-emerald">No sampling gaps detected in this window.</td></tr>';
      return;
    }
    tbody.innerHTML = list.slice(0, 50).map((g) => `
      <tr>
        <td class="font-mono">${fmtTs(g.previous_ms)}</td>
        <td class="font-mono">${fmtTs(g.resumed_ms)}</td>
        <td class="font-mono">${fmtDuration(g.duration_ms)}</td>
        <td class="font-mono text-amber">${g.missing_count}</td>
      </tr>
    `).join('');
  }

  function renderDbAlerts(alerts) {
    const badge = document.getElementById('db-alerts-badge');
    const tbody = document.getElementById('db-alerts-tbody');
    if (badge) badge.textContent = `${alerts.length} recent alerts`;
    if (!tbody) return;
    if (!alerts.length) {
      tbody.innerHTML = '<tr><td colspan="4" class="text-emerald">No power quality alerts recorded.</td></tr>';
      return;
    }
    tbody.innerHTML = alerts.map((a) => `
      <tr>
        <td class="font-mono">${a.recorded_at ? new Date(a.recorded_at).toLocaleString() : '--'}</td>
        <td><span class="pill-badge ${a.level === 'critical' ? 'pill-bad' : 'pill-warn'}">${a.level}</span></td>
        <td>${a.type}</td>
        <td>${a.message}</td>
      </tr>
    `).join('');
  }

  async function loadDbReadingsPage() {
    const tbody = document.getElementById('db-readings-tbody');
    const totalEl = document.getElementById('db-table-total');
    const pageEl = document.getElementById('db-page-indicator');
    const limit = parseInt(dbPageSizeSelect ? dbPageSizeSelect.value : '25', 10) || 25;
    const order = dbOrderSelect ? dbOrderSelect.value : 'desc';
    const status = dbStatusFilter ? dbStatusFilter.value : '';

    try {
      const res = await fetch(`/api/db/readings${buildRangeQuery({ limit, offset: dbOffset, order, status })}`, { cache: 'no-store' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      dbTotalCount = Number(data.total_count || 0);
      const rows = data.readings || [];

      if (totalEl) totalEl.textContent = dbTotalCount.toLocaleString();
      const pageNum = Math.floor(dbOffset / limit) + 1;
      const totalPages = Math.max(1, Math.ceil(dbTotalCount / limit));
      if (pageEl) pageEl.textContent = `Page ${pageNum} / ${totalPages}`;
      if (btnDbPrev) btnDbPrev.disabled = dbOffset <= 0;
      if (btnDbNext) btnDbNext.disabled = dbOffset + limit >= dbTotalCount;

      if (!tbody) return;
      if (!rows.length) {
        tbody.innerHTML = '<tr><td colspan="13" class="text-muted">No rows match the selected filter.</td></tr>';
        return;
      }
      tbody.innerHTML = rows.map((r) => `
        <tr>
          <td class="font-mono">${r.id}</td>
          <td class="font-mono">${fmtTs(r.timestamp_ms)}</td>
          <td class="font-mono text-blue">${Number(r.total_kw || 0).toFixed(3)}</td>
          <td class="font-mono">${Number(r.em4m_kw || 0).toFixed(3)}</td>
          <td class="font-mono">${Number(r.em2m_kw || 0).toFixed(3)}</td>
          <td class="font-mono">${Number(r.em4m_v1 || 0).toFixed(1)}</td>
          <td class="font-mono">${Number(r.em2m_v || 0).toFixed(1)}</td>
          <td class="font-mono">${Number(r.em4m_i1 || 0).toFixed(2)}</td>
          <td class="font-mono">${Number(r.em4m_pf || 0).toFixed(2)}</td>
          <td class="font-mono">${Number(r.em4m_hz || 0).toFixed(2)}</td>
          <td class="font-mono">${r.health_score != null ? Number(r.health_score).toFixed(1) : '--'}</td>
          <td>${statusBadgeHtml(r.machine_status)}</td>
          <td class="font-mono">${r.hourly_cost != null ? Number(r.hourly_cost).toFixed(2) : '--'}</td>
        </tr>
      `).join('');
    } catch (err) {
      if (tbody) tbody.innerHTML = `<tr><td colspan="13" class="text-danger">Failed to load readings: ${err}</td></tr>`;
    }
  }

  async function loadDbPrediction() {
    const fcEl = document.getElementById('db-forecast-chips');
    const snapEl = document.getElementById('db-agg-snapshot');
    const tbody = document.getElementById('db-nilm-tbody');
    const metaEl = document.getElementById('db-predict-meta');
    if (fcEl) fcEl.innerHTML = '<span class="text-muted">Running refined model on DB readings...</span>';

    try {
      const res = await fetch(`/api/db/predict${buildRangeQuery({ limit: 15000 })}`, { cache: 'no-store' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const pred = await res.json();

      if (metaEl) {
        const devLabel = pred.detected_device ? ` · Bench Load: ${pred.detected_device}` : '';
        metaEl.textContent = `Analyzed ${pred.raw_rows_analyzed || 0} DB rows → ${pred.resampled_points || 0} samples (${pred.interval_s || '--'}s interval) · Anomalies flagged: ${pred.anomaly_count || 0}${devLabel}`;
      }

      if (fcEl) {
        const fc = pred.forecast || [];
        fcEl.innerHTML = fc.length
          ? fc.map((f) => `
              <div class="fc-chip">
                <span class="fc-chip-h">+${f.horizon_min} min</span>
                <span class="fc-chip-val">${Number(f.predicted_kw).toFixed(3)} kW</span>
                <span class="fc-chip-band">[${Number(f.lower_bound).toFixed(2)}, ${Number(f.upper_bound).toFixed(2)}]</span>
              </div>
            `).join('')
          : '<span class="text-muted">Refined forecast bundle not trained yet.</span>';
      }

      if (snapEl && pred.latest_aggregate) {
        const a = pred.latest_aggregate;
        const devHtml = pred.detected_device ? ` · Detected: <strong>${pred.detected_device}</strong>` : '';
        snapEl.innerHTML = `Latest Unified Aggregate Schema: <strong>${a.aggregate_kw.toFixed(3)} kW</strong> · ${a.aggregate_kvar.toFixed(3)} kVAr · PF ${a.aggregate_pf.toFixed(2)} · ${a.aggregate_voltage_v.toFixed(1)} V · ${a.aggregate_hz.toFixed(2)} Hz · Anomaly Score: <strong>${pred.latest_anomaly_score}</strong> (${pred.latest_anomaly ? 'Anomaly' : 'Normal'})${devHtml}`;
      }

      if (tbody) {
        const apps = pred.appliances || [];
        tbody.innerHTML = apps.length
          ? apps.slice(0, 8).map((a) => `
              <tr>
                <td><strong>${a.appliance}</strong></td>
                <td class="font-mono">${Number(a.estimated_kwh).toFixed(4)}</td>
                <td class="font-mono">${Number(a.mean_kw).toFixed(4)}</td>
                <td class="font-mono">${Number(a.peak_kw).toFixed(4)}</td>
                <td class="font-mono">${Number(a.on_share_pct).toFixed(1)}%</td>
                <td class="font-mono">${(Number(a.latest_prob) * 100).toFixed(0)}% ${a.latest_state ? '<span class="pill-badge pill-ok">ON</span>' : '<span class="pill-badge">OFF</span>'}</td>
              </tr>
            `).join('')
          : '<tr><td colspan="6" class="text-muted">Refined NILM model not trained yet.</td></tr>';
      }
    } catch (err) {
      if (fcEl) fcEl.innerHTML = `<span class="text-danger">Prediction error: ${err}</span>`;
    }
  }

  if (btnDbRefresh) btnDbRefresh.addEventListener('click', loadDatabaseDashboard);
  if (dbRangeSelect) dbRangeSelect.addEventListener('change', loadDatabaseDashboard);
  if (dbStatusFilter) dbStatusFilter.addEventListener('change', () => { dbOffset = 0; loadDbReadingsPage(); });
  if (dbOrderSelect) dbOrderSelect.addEventListener('change', () => { dbOffset = 0; loadDbReadingsPage(); });
  if (dbPageSizeSelect) dbPageSizeSelect.addEventListener('change', () => { dbOffset = 0; loadDbReadingsPage(); });
  if (btnDbRunPredict) btnDbRunPredict.addEventListener('click', loadDbPrediction);
  if (btnDbPrev) {
    btnDbPrev.addEventListener('click', () => {
      const limit = parseInt(dbPageSizeSelect ? dbPageSizeSelect.value : '25', 10) || 25;
      dbOffset = Math.max(0, dbOffset - limit);
      loadDbReadingsPage();
    });
  }
  if (btnDbNext) {
    btnDbNext.addEventListener('click', () => {
      const limit = parseInt(dbPageSizeSelect ? dbPageSizeSelect.value : '25', 10) || 25;
      if (dbOffset + limit < dbTotalCount) {
        dbOffset += limit;
        loadDbReadingsPage();
      }
    });
  }

  // =========================================================================
  // DATASET & MODEL LAB DASHBOARD
  // =========================================================================
  const dsDaySelect = document.getElementById('ds-day-select');
  const dsEventSelect = document.getElementById('ds-event-select');
  const btnDsReload = document.getElementById('btn-ds-reload');

  async function loadDatasetDashboard() {
    if (dsDaySelect && dsDaySelect.options.length === 0) {
      for (let d = 1; d <= 30; d++) {
        const opt = document.createElement('option');
        opt.value = String(d);
        opt.textContent = `Day ${d}${d >= 22 ? ' (Held-Out Test)' : ' (Train/Val)'}`;
        if (d === 25) opt.selected = true;
        dsDaySelect.appendChild(opt);
      }
    }

    try {
      const [sumRes, cmpRes, modelRes] = await Promise.all([
        fetch('/api/dataset/summary', { cache: 'no-store' }),
        fetch('/api/model/comparison', { cache: 'no-store' }),
        fetch('/api/models', { cache: 'no-store' }),
      ]);

      const dsSum = sumRes.ok ? await sumRes.json() : {};
      const cmp = cmpRes.ok ? await cmpRes.json() : {};
      const modelStatus = modelRes.ok ? await modelRes.json() : {};

      renderDatasetOverview(dsSum);
      renderModelComparison(cmp);
      renderModelStatus(modelStatus);
      if (dsSum.available) {
        await loadDatasetWindow();
      } else {
        const evBanner = document.getElementById('ds-event-banner');
        if (evBanner) {
          evBanner.style.display = 'flex';
          evBanner.innerHTML = '<span><strong>Dataset Removed:</strong> The <code>dataset/</code> folder was deleted. Showing saved refined model benchmarks; live &amp; historical predictions run on <code>voltix_energy.db</code>.</span>';
        }
        const wtbody = document.getElementById('ds-window-tbody');
        if (wtbody) {
          wtbody.innerHTML = '<tr><td colspan="6" class="text-muted">Dataset folder removed — use Database Readings → Run Prediction on DB.</td></tr>';
        }
      }
    } catch (err) {
      console.error('Dataset dashboard load error:', err);
    }
  }

  function renderModelStatus(status) {
    const tbody = document.getElementById('model-status-tbody');
    const subtitle = document.getElementById('model-runtime-subtitle');
    const models = status && Array.isArray(status.models) ? status.models : [];
    if (subtitle) {
      const db = status && status.system && status.system.database;
      subtitle.textContent = `${status && status.models_ready ? 'Core bundles ready' : 'Bundle unavailable'} · DB ${db && db.connected ? 'connected' : 'offline'} · Live inference ${status && status.live_inference ? status.live_inference : 'unknown'}`;
    }
    if (!tbody) return;
    tbody.innerHTML = models.length
      ? models.map((model) => {
          const outputs = model.horizons_min && model.horizons_min.length
            ? model.horizons_min.map((h) => `+${h}m`).join(', ')
            : (model.supported_outputs || []).join(', ');
          return `
            <tr>
              <td><strong>${model.name}</strong><br><span class="text-muted">${model.filename}</span></td>
              <td class="font-mono">${model.version}</td>
              <td>${model.loaded ? '<span class="pill-badge pill-ok">Loaded</span>' : '<span class="pill-badge pill-danger">Unavailable</span>'}</td>
              <td class="font-mono">${(model.features || []).length}</td>
              <td class="font-mono">${outputs || '--'}</td>
              <td class="font-mono">${model.last_file_update ? new Date(model.last_file_update).toLocaleString() : '--'}</td>
            </tr>
          `;
        }).join('')
      : '<tr><td colspan="6" class="text-muted">Model metadata unavailable.</td></tr>';
  }

  function renderDatasetOverview(dsSum) {
    const stats = dsSum.stats || {};
    const events = dsSum.events || [];
    const apps = dsSum.appliances || [];
    dsEventsCache = events;

    const elRows = document.getElementById('ds-kpi-rows');
    const elSpan = document.getElementById('ds-kpi-span');
    const elSub = document.getElementById('ds-subtitle');
    if (!dsSum.available) {
      if (elRows) elRows.textContent = 'Removed';
      if (elSpan) elSpan.textContent = 'Models + SQLite DB active';
      return;
    }
    if (elRows) elRows.textContent = `${Number(stats.rows || 0).toLocaleString()} rows`;
    if (elSpan) elSpan.textContent = `${stats.days || 30}d · ${stats.total_kwh || '--'} kWh · ${events.length} events`;
    if (elSub) {
      elSub.textContent = `Integrated ${stats.days || 30}-day NILM dataset (${Number(stats.rows || 0).toLocaleString()} samples, ${apps.length} appliances, ${events.length} labelled events) + HistGradientBoosting Two-Stage Model vs. RandomForest Baseline`;
    }

    if (dsEventSelect && dsEventSelect.options.length <= 1 && events.length) {
      events.forEach((ev) => {
        const opt = document.createElement('option');
        opt.value = String(ev.event_id);
        opt.textContent = `#${ev.event_id + 1} ${ev.type} (${ev.timestamp_iso.slice(5, 16)})`;
        dsEventSelect.appendChild(opt);
      });
    }
  }

  function renderModelComparison(cmp) {
    const base = (cmp.baseline && cmp.baseline.test_metrics) || {};
    const ref = (cmp.refined && cmp.refined.test_metrics) || {};
    const fcList = (cmp.refined && cmp.refined.forecast_comparison) || [];

    const setEl = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.textContent = val;
    };

    if (ref.macro_mae_kw !== undefined) {
      setEl('cmp-macro-mae', `${ref.macro_mae_kw} kW`);
      const pct = base.macro_mae_kw ? (((base.macro_mae_kw - ref.macro_mae_kw) / base.macro_mae_kw) * 100).toFixed(1) : null;
      setEl('cmp-macro-mae-sub', pct !== null ? `Base: ${base.macro_mae_kw} kW (${pct}% better)` : 'Saved HGBR Model');

      setEl('cmp-macro-f1', `${ref.macro_state_f1}`);
      const f1d = base.macro_state_f1 ? (ref.macro_state_f1 - base.macro_state_f1).toFixed(4) : null;
      setEl('cmp-macro-f1-sub', f1d !== null ? `Base: ${base.macro_state_f1} (+${f1d})` : 'Saved HGBR Classifier');

      setEl('cmp-nde', `${ref.aggregate_nde}`);
      setEl('cmp-nde-sub', base.aggregate_nde !== undefined ? `Base NDE: ${base.aggregate_nde}` : 'Saved Model NDE');

      setEl('cmp-energy-err', `${ref.total_energy_error_pct >= 0 ? '+' : ''}${ref.total_energy_error_pct}%`);
      setEl('cmp-energy-err-sub', base.total_energy_error_pct !== undefined ? `Base: ${base.total_energy_error_pct}%` : 'Saved Model Energy Error');
    } else {
      setEl('cmp-macro-mae', 'Training...');
      setEl('cmp-macro-mae-sub', `Baseline: ${base.macro_mae_kw || '--'} kW`);
      setEl('cmp-macro-f1', 'Training...');
      setEl('cmp-macro-f1-sub', `Baseline: ${base.macro_state_f1 || '--'}`);
    }

    const fc15 = fcList.find((x) => x.horizon_min === 15) || fcList[fcList.length - 1];
    if (fc15) {
      setEl('cmp-fc-mae', `${fc15.refined_mae_kw} kW`);
      setEl('cmp-fc-sub', `Polyfit: ${fc15.legacy_polyfit_mae_kw} kW · Persist: ${fc15.persistence_mae_kw} kW`);
    }

    const fcTbody = document.getElementById('cmp-forecast-tbody');
    if (fcTbody) {
      fcTbody.innerHTML = fcList.length
        ? fcList.map((r) => `
            <tr>
              <td class="font-mono">+${r.horizon_min} min</td>
              <td class="font-mono text-emerald"><strong>${r.refined_mae_kw} kW</strong></td>
              <td class="font-mono">${r.persistence_mae_kw} kW</td>
              <td class="font-mono text-danger">${r.legacy_polyfit_mae_kw} kW</td>
              <td class="font-mono">${r.refined_rmse_kw} kW</td>
            </tr>
          `).join('')
        : '<tr><td colspan="5" class="text-muted">Refined forecaster report pending...</td></tr>';
    }

    const appTbody = document.getElementById('cmp-appliance-tbody');
    const rows = cmp.per_appliance_comparison || [];
    if (appTbody) {
      if (!rows.length && cmp.baseline && cmp.baseline.per_appliance) {
        appTbody.innerHTML = cmp.baseline.per_appliance.map((b) => `
          <tr>
            <td><strong>${b.appliance}</strong></td>
            <td class="font-mono">${b.on_share_test_pct}%</td>
            <td class="font-mono">${b.mae_kw}</td>
            <td class="font-mono text-muted">pending</td>
            <td>--</td>
            <td class="font-mono">${b.state_f1}</td>
            <td class="font-mono text-muted">pending</td>
            <td>--</td>
            <td class="font-mono">${b.state_precision}</td>
            <td class="font-mono">${b.state_recall}</td>
            <td>--</td>
            <td>--</td>
          </tr>
        `).join('');
        return;
      }
      appTbody.innerHTML = rows.map((r) => `
        <tr>
          <td><strong>${r.appliance}</strong></td>
          <td class="font-mono">${r.on_share_test_pct}%</td>
          <td class="font-mono">${r.baseline_mae_kw ?? '--'}</td>
          <td class="font-mono text-blue"><strong>${r.refined_mae_kw}</strong></td>
          <td class="font-mono ${r.mae_improvement_pct > 0 ? 'text-emerald' : 'text-amber'}">${r.mae_improvement_pct != null ? `${r.mae_improvement_pct > 0 ? '-' : '+'}${Math.abs(r.mae_improvement_pct)}%` : '--'}</td>
          <td class="font-mono">${r.baseline_state_f1 ?? '--'}</td>
          <td class="font-mono text-blue"><strong>${r.refined_state_f1}</strong></td>
          <td class="font-mono ${r.f1_delta >= 0 ? 'text-emerald' : 'text-amber'}">${r.f1_delta != null ? `${r.f1_delta >= 0 ? '+' : ''}${r.f1_delta}` : '--'}</td>
          <td class="font-mono">${r.refined_precision}</td>
          <td class="font-mono">${r.refined_recall}</td>
          <td class="font-mono">${r.threshold}</td>
          <td><span class="pill-badge pill-ok">${r.gate_mode}</span></td>
        </tr>
      `).join('');
    }
  }

  async function loadDatasetWindow() {
    const eventVal = dsEventSelect ? dsEventSelect.value : '';
    const dayVal = dsDaySelect ? dsDaySelect.value : '25';
    const qs = eventVal !== '' ? `?event_id=${encodeURIComponent(eventVal)}&max_points=320` : `?day=${encodeURIComponent(dayVal)}&max_points=320`;

    try {
      const res = await fetch(`/api/dataset/series${qs}`, { cache: 'no-store' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      const evBanner = document.getElementById('ds-event-banner');
      if (evBanner) {
        if (data.selected_event) {
          const ev = data.selected_event;
          evBanner.style.display = 'flex';
          evBanner.innerHTML = `<span><strong>Labelled Event:</strong> ${ev.type} — ${ev.detail} (${ev.duration_min} min)</span><span class="font-mono">${ev.timestamp_iso} → ${ev.end_iso}</span>`;
        } else {
          evBanner.style.display = 'none';
        }
      }

      renderDatasetCharts(data);
      renderDatasetWindowTable(data);
    } catch (err) {
      console.error('Dataset series load error:', err);
    }
  }

  function renderDatasetCharts(data) {
    const tc = themeColors();
    const pts = data.points || [];
    const labels = pts.map((p) => p.timestamp_iso.slice(11, 16));
    const aggKw = pts.map((p) => p.aggregate_kw);
    const predTot = pts.map((p) => p.predicted_total_kw);
    const anomPts = pts.map((p) => (p.anomaly ? p.aggregate_kw : null));

    const aggMeta = document.getElementById('ds-agg-meta');
    if (aggMeta) aggMeta.textContent = `${data.rows_in_window || 0} samples · Anomalies flagged: ${data.anomaly_count || 0}`;

    const ctx1 = document.getElementById('dsAggregateChart');
    if (ctx1) {
      if (dsAggregateChart) dsAggregateChart.destroy();
      dsAggregateChart = new Chart(ctx1.getContext('2d'), {
        type: 'line',
        data: {
          labels,
          datasets: [
            { label: 'Mains Aggregate (kW)', data: aggKw, borderColor: '#1d4ed8', backgroundColor: 'rgba(29,78,216,0.08)', borderWidth: 2, pointRadius: 0, fill: true },
            { label: 'Refined Disagg Sum (kW)', data: predTot, borderColor: '#047857', borderDash: [4, 3], borderWidth: 1.8, pointRadius: 0, fill: false },
            { label: 'Anomaly Flag', data: anomPts, borderColor: '#b91c1c', backgroundColor: '#b91c1c', showLine: false, pointRadius: 4 },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          interaction: { mode: 'index', intersect: false },
          plugins: { legend: { labels: { boxWidth: 12, font: { size: 11 } } } },
          scales: {
            x: { grid: { color: tc.grid }, ticks: { color: tc.tick, maxTicksLimit: 8 } },
            y: { beginAtZero: true, grid: { color: tc.grid }, ticks: { color: tc.tick, callback: (v) => `${v} kW` } },
          },
        },
      });
    }

    const topApps = (data.top_appliances || []).slice(0, 5);
    const palette = ['#6d28d9', '#047857', '#d97706', '#dc2626', '#0369a1'];
    const appDatasets = topApps.map((slug, idx) => ({
      label: slug,
      data: pts.map((p) => (p.predicted_appliances ? p.predicted_appliances[slug] : 0)),
      borderColor: palette[idx % palette.length],
      borderWidth: 1.8,
      pointRadius: 0,
      fill: false,
    }));

    const ctx2 = document.getElementById('dsAppliancesChart');
    if (ctx2) {
      if (dsAppliancesChart) dsAppliancesChart.destroy();
      dsAppliancesChart = new Chart(ctx2.getContext('2d'), {
        type: 'line',
        data: { labels, datasets: appDatasets },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          interaction: { mode: 'index', intersect: false },
          plugins: { legend: { labels: { boxWidth: 12, font: { size: 11 } } } },
          scales: {
            x: { grid: { color: tc.grid }, ticks: { color: tc.tick, maxTicksLimit: 8 } },
            y: { beginAtZero: true, grid: { color: tc.grid }, ticks: { color: tc.tick, callback: (v) => `${v} kW` } },
          },
        },
      });
    }
  }

  function renderDatasetWindowTable(data) {
    const tbody = document.getElementById('ds-window-tbody');
    const badge = document.getElementById('ds-window-fc-badge');
    const breakdown = data.appliance_breakdown || [];
    const fc = data.forecast_end || [];
    if (badge && fc.length) {
      const f15 = fc[fc.length - 1];
      badge.textContent = `End Forecast +${f15.horizon_min}m: ${f15.predicted_kw} kW`;
    }
    if (!tbody) return;
    tbody.innerHTML = breakdown.map((a) => `
      <tr>
        <td><strong>${a.appliance}</strong></td>
        <td class="font-mono">${a.actual_kwh}</td>
        <td class="font-mono text-blue">${a.predicted_kwh}</td>
        <td class="font-mono">${a.actual_peak_kw}</td>
        <td class="font-mono">${a.predicted_peak_kw}</td>
        <td class="font-mono">${a.mae_kw}</td>
      </tr>
    `).join('');
  }

  if (btnDsReload) btnDsReload.addEventListener('click', loadDatasetWindow);
  if (dsDaySelect) {
    dsDaySelect.addEventListener('change', () => {
      if (dsEventSelect) dsEventSelect.value = '';
      loadDatasetWindow();
    });
  }
  if (dsEventSelect) {
    dsEventSelect.addEventListener('change', loadDatasetWindow);
  }

  // Respect URL hash on initial load
  const initialHash = (window.location.hash || '').replace('#', '');
  if (initialHash === 'database' || initialHash === 'dataset') {
    switchView(initialHash);
  }
});
