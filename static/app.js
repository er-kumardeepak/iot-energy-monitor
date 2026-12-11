// Voltix AI - Professional Single-Screen High-Visibility Industrial HMI Controller

document.addEventListener('DOMContentLoaded', () => {
  // Initialize Lucide icons
  if (window.lucide) {
    window.lucide.createIcons();
  }

  // --- State & References ---
  let socket = null;
  let chartMain = null;
  let historyData = [];
  let contractDemandLimit = 25.0;
  let nominalVoltage = 230.0;

  // DOM Elements
  const clockEl = document.getElementById('clock-display');
  const connPill = document.getElementById('conn-pill');
  const pulseDot = document.getElementById('pulse-dot');
  const connText = document.getElementById('conn-text');
  const dbPill = document.getElementById('db-pill');
  const dbText = document.getElementById('db-text');
  const scenarioDropdown = document.getElementById('scenario-dropdown');
  const rawRxDisplay = document.getElementById('raw-rx-display');
  const rxCounter = document.getElementById('rx-counter');
  const btnThemeToggle = document.getElementById('btn-theme-toggle');
  const themeIcon = document.getElementById('theme-icon');

  // KPI Elements (Top Row)
  const valTotalKw = document.getElementById('val-total-kw');
  const valCurrentL1 = document.getElementById('val-current-l1');
  const valCurrentL2 = document.getElementById('val-current-l2');
  const valCurrentL3 = document.getElementById('val-current-l3');
  const valCurrentStatus = document.getElementById('val-current-status');
  const kwTrendBadge = document.getElementById('kw-trend-badge');
  const demandProgressBar = document.getElementById('demand-progress-bar');
  const valTotalPf = document.getElementById('val-total-pf');
  const pfStatusChip = document.getElementById('pf-status-chip');
  const valTotalKvar = document.getElementById('val-total-kvar');
  const valTotalKva = document.getElementById('val-total-kva');
  const valFrequency = document.getElementById('val-frequency');
  const hzDeviation = document.getElementById('hz-deviation');
  const healthScoreNum = document.getElementById('health-score-num');

  // Machine Diagnostics Elements
  const machineStatusBadge = document.getElementById('machine-status-badge');
  const machineStatusBox = document.getElementById('machine-status-box');
  const machineHeadline = document.getElementById('machine-headline');
  const machineActionMsg = document.getElementById('machine-action-msg');
  const cardDiagBearings = document.getElementById('card-diag-bearings');
  const diagBearingsStatus = document.getElementById('diag-bearings-status');
  const diagBearingsSub = document.getElementById('diag-bearings-sub');
  const cardDiagStator = document.getElementById('card-diag-stator');
  const diagStatorStatus = document.getElementById('diag-stator-status');
  const diagStatorSub = document.getElementById('diag-stator-sub');
  const cardDiagOverload = document.getElementById('card-diag-overload');
  const diagOverloadStatus = document.getElementById('diag-overload-status');
  const diagOverloadSub = document.getElementById('diag-overload-sub');

  // Three-Phase EM4M Elements
  const em4mV1 = document.getElementById('em4m-v1');
  const em4mV2 = document.getElementById('em4m-v2');
  const em4mV3 = document.getElementById('em4m-v3');
  const em4mI1 = document.getElementById('em4m-i1');
  const em4mI2 = document.getElementById('em4m-i2');
  const em4mI3 = document.getElementById('em4m-i3');
  const splitEm4mKw = document.getElementById('split-em4m-kw');
  const splitEm4mKva = document.getElementById('split-em4m-kva');
  const splitEm4mKwh = document.getElementById('split-em4m-kwh');
  const tagPhaseL1 = document.getElementById('tag-phase-l1');
  const tagPhaseL2 = document.getElementById('tag-phase-l2');
  const tagPhaseL3 = document.getElementById('tag-phase-l3');
  const tilePhaseL1 = document.getElementById('tile-phase-l1');
  const tilePhaseL2 = document.getElementById('tile-phase-l2');
  const tilePhaseL3 = document.getElementById('tile-phase-l3');

  // Auxiliary Single-Phase EM2M Elements
  const em2mV = document.getElementById('em2m-v');
  const em2mI = document.getElementById('em2m-i');
  const em2mKw = document.getElementById('em2m-kw');
  const em2mPf = document.getElementById('em2m-pf');
  const em2mKwh = document.getElementById('em2m-kwh');

  // Right Column: Forecast & Power Quality Elements
  const forecastPeakKw = document.getElementById('forecast-peak-kw');
  const forecastRiskBadge = document.getElementById('forecast-risk-badge');
  const forecastTrendTxt = document.getElementById('forecast-trend-txt');
  const valPvur = document.getElementById('val-pvur');
  const barPvur = document.getElementById('bar-pvur');
  const valPcur = document.getElementById('val-pcur');
  const barPcur = document.getElementById('bar-pcur');
  const valProjectedCost = document.getElementById('val-projected-cost');
  const valHourlyCost = document.getElementById('val-hourly-cost');
  const valCarbonKg = document.getElementById('val-carbon-kg');
  const liveNilmStatus = document.getElementById('live-nilm-status');
  const liveNilmTbody = document.getElementById('live-nilm-tbody');

  // Settings Modal Elements
  const btnSettings = document.getElementById('btn-settings');
  const btnFullscreen = document.getElementById('btn-fullscreen');
  const settingsModal = document.getElementById('settings-modal');
  const modalCloseBtn = document.getElementById('modal-close-btn');
  const btnCancelSettings = document.getElementById('btn-cancel-settings');
  const btnSaveSettings = document.getElementById('btn-save-settings');
  const btnResetDefaults = document.getElementById('btn-reset-defaults');
  const btnCalibrateBaseline = document.getElementById('btn-calibrate-baseline');
  const calibrationFeedback = document.getElementById('calibration-feedback');

  // Diagnostics Tab Inputs
  const settingBaselineKw = document.getElementById('setting-baseline-kw');
  const settingWearPct = document.getElementById('setting-wear-pct');
  const settingPfThreshold = document.getElementById('setting-pf-threshold');
  const settingDemandLimit = document.getElementById('setting-demand-limit');
  const settingOverloadPct = document.getElementById('setting-overload-pct');

  // Grid & PQ Tab Inputs
  const settingNominalV = document.getElementById('setting-nominal-v');
  const settingSagPct = document.getElementById('setting-sag-pct');
  const settingSwellPct = document.getElementById('setting-swell-pct');
  const settingPvurLimit = document.getElementById('setting-pvur-limit');
  const settingPcurLimit = document.getElementById('setting-pcur-limit');
  const settingFreqNom = document.getElementById('setting-freq-nom');
  const settingFreqTol = document.getElementById('setting-freq-tol');

  // Tariff & Hardware Inputs
  const settingTariff = document.getElementById('setting-tariff');
  const settingCarbon = document.getElementById('setting-carbon');
  const settingSerialPort = document.getElementById('setting-serial-port');
  const settingBaudRate = document.getElementById('setting-baud-rate');
  const hwStatusDesc = document.getElementById('hw-status-desc');

  // --- Clock Updater ---
  function updateClock() {
    if (clockEl) {
      const now = new Date();
      clockEl.textContent = now.toLocaleTimeString();
    }
  }
  setInterval(updateClock, 1000);
  updateClock();

  // --- Theme Toggle ---
  btnThemeToggle.addEventListener('click', () => {
    const isDark = document.body.classList.contains('dark-theme');
    if (isDark) {
      document.body.classList.remove('dark-theme');
      document.body.classList.add('light-theme');
      themeIcon.setAttribute('data-lucide', 'moon');
    } else {
      document.body.classList.remove('light-theme');
      document.body.classList.add('dark-theme');
      themeIcon.setAttribute('data-lucide', 'sun');
    }
    if (window.lucide) window.lucide.createIcons();
    updateChartTheme();
  });

  function updateChartTheme() {
    const isDark = document.body.classList.contains('dark-theme');
    const gridColor = isDark ? 'rgba(255, 255, 255, 0.06)' : '#e2e8f0';
    const tickColor = isDark ? '#94a3b8' : '#64748b';

    if (chartMain) {
      chartMain.options.scales.x.grid.color = gridColor;
      chartMain.options.scales.x.ticks.color = tickColor;
      chartMain.options.scales.y.grid.color = gridColor;
      chartMain.options.scales.y.ticks.color = tickColor;
      chartMain.update('none');
    }
    if (window.refreshDashboardChartThemes) {
      window.refreshDashboardChartThemes(gridColor, tickColor);
    }
  }

  // --- Fullscreen Toggle ---
  btnFullscreen.addEventListener('click', () => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen().catch(err => {
        console.warn("Fullscreen request error:", err);
      });
    } else {
      if (document.exitFullscreen) {
        document.exitFullscreen();
      }
    }
  });

  // --- Chart Setup (Light Theme Optimized with Clear Fonts) ---
  function initChart() {
    const canvas = document.getElementById('loadForecastChart');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    
    const actualGrad = ctx.createLinearGradient(0, 0, 0, 200);
    actualGrad.addColorStop(0, 'rgba(29, 78, 216, 0.16)');
    actualGrad.addColorStop(1, 'rgba(29, 78, 216, 0.0)');

    chartMain = new Chart(ctx, {
      type: 'line',
      data: {
        labels: [],
        datasets: [
          {
            label: 'Actual Load (kW)',
            data: [],
            borderColor: '#1d4ed8',
            backgroundColor: actualGrad,
            borderWidth: 2.5,
            tension: 0.25,
            fill: true,
            pointRadius: 0
          },
          {
            label: 'AI 15m Forecast (kW)',
            data: [],
            borderColor: '#6d28d9',
            borderDash: [5, 4],
            borderWidth: 2.5,
            tension: 0.25,
            pointRadius: 0
          },
          {
            label: 'Upper 95% Bound',
            data: [],
            borderColor: 'rgba(109, 40, 217, 0.25)',
            borderWidth: 1,
            pointRadius: 0,
            fill: '+1',
            backgroundColor: 'rgba(109, 40, 217, 0.08)'
          },
          {
            label: 'Lower 95% Bound',
            data: [],
            borderColor: 'rgba(109, 40, 217, 0.25)',
            borderWidth: 1,
            pointRadius: 0,
            fill: false
          },
          {
            label: 'Contract Limit (25 kW)',
            data: [],
            borderColor: 'rgba(185, 28, 28, 0.85)',
            borderWidth: 1.5,
            borderDash: [4, 4],
            pointRadius: 0,
            fill: false
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 0 },
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: '#0f172a',
            titleColor: '#ffffff',
            bodyColor: '#e2e8f0',
            bodyFont: { family: "'Source Serif Pro', 'Source Serif 4', Georgia, serif", size: 13, weight: 'normal' },
            borderColor: '#334155',
            borderWidth: 1,
            padding: 8,
            cornerRadius: 6
          }
        },
        scales: {
          x: {
            grid: { color: '#e2e8f0' },
            ticks: {
              color: '#334155',
              font: { family: "'Source Serif Pro', 'Source Serif 4', Georgia, serif", size: 12, weight: 'normal' },
              maxRotation: 0,
              autoSkip: true,
              maxTicksLimit: 5,
              callback: function(val, index) {
                const total = this.chart.data.labels ? this.chart.data.labels.length : 0;
                if (total === 0) return '';
                const step = Math.max(1, Math.floor(total / 4));
                if (index % step === 0 || index === total - 1) {
                  return this.getLabelForValue(val);
                }
                return '';
              }
            }
          },
          y: {
            beginAtZero: true,
            suggestedMax: 26,
            grid: { color: '#e2e8f0' },
            ticks: {
              color: '#334155',
              font: { family: "'Source Serif Pro', 'Source Serif 4', Georgia, serif", size: 12.5, weight: 'normal' },
              padding: 6,
              maxTicksLimit: 5,
              callback: val => `${val} kW`
            }
          }
        }
      }
    });
  }

  // --- Fetch Recent History & Initial Telemetry on Boot ---
  async function loadHistory() {
    try {
      const [histRes, analRes] = await Promise.all([
        fetch('/api/history'),
        fetch('/api/analytics')
      ]);
      if (histRes.ok) {
        const rawHistory = await histRes.json();
        if (Array.isArray(rawHistory) && rawHistory.length > 0) {
          historyData = rawHistory.map(item => ({
            time: new Date(item.timestamp).toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' }),
            kw: parseFloat(item.total_kw || item.em4m_kw || 0.0)
          }));
        }
      }
    } catch (e) {
      console.warn("Could not load initial history:", e);
    }
  }

  // --- SQLite Storage Status ---
  function formatBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n >= 1048576) return `${(n / 1048576).toFixed(1)} MB`;
    if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${n} B`;
  }

  async function fetchDbStatus() {
    if (!dbPill || !dbText) return;
    try {
      const res = await fetch('/api/db/status', { cache: 'no-store' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const db = await res.json();
      if (!db.connected) {
        dbPill.className = 'db-pill db-offline';
        dbText.textContent = 'SQLite offline';
        dbPill.title = db.error || 'Database not connected';
        return;
      }
      const rows = Number(db.telemetry_count || 0).toLocaleString();
      dbPill.className = 'db-pill db-online';
      dbText.textContent = `SQLite · ${rows} rows · ${formatBytes(db.size_bytes)}`;
      dbPill.title = `${db.path} (${db.backend})`;
    } catch (e) {
      dbPill.className = 'db-pill db-offline';
      dbText.textContent = 'SQLite unreachable';
      dbPill.title = String(e);
    }
  }

  // --- WebSocket Connection ---
  function connectWebSocket() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws`;

    socket = new WebSocket(wsUrl);

    socket.onopen = () => {
      connPill.className = 'connection-pill';
      pulseDot.style.backgroundColor = 'var(--accent-emerald)';
      connText.textContent = 'Modbus RS485 Active';
    };

    socket.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (payload.type === 'telemetry_update') {
          handleTelemetryUpdate(payload);
        }
      } catch (err) {
        console.error("Telemetry parse error:", err);
      }
    };

    socket.onclose = () => {
      connPill.className = 'connection-pill';
      pulseDot.style.backgroundColor = 'var(--accent-rose)';
      connText.textContent = 'Disconnected (Reconnecting...)';
      setTimeout(connectWebSocket, 1500);
    };

    socket.onerror = (err) => {
      console.error("WebSocket error:", err);
      socket.close();
    };
  }

  // --- Telemetry Processor ---
  function handleTelemetryUpdate(payload) {
    const { is_connected, status_msg, raw_line, rx_count, last_update_ms, em2m, em4m, analytics } = payload;

    // 0. Update Connection Status
    if (is_connected) {
      connText.textContent = 'Modbus RS485 Active (/dev/ttyS0 @ 115200)';
      pulseDot.style.backgroundColor = 'var(--accent-emerald)';
    } else {
      connText.textContent = status_msg || 'Listening on /dev/ttyS0 @ 115200 (Waiting for hardware)';
      pulseDot.style.backgroundColor = 'var(--accent-amber)';
    }

    if (rawRxDisplay && raw_line) {
      rawRxDisplay.textContent = raw_line;
    }
    if (rxCounter && rx_count !== undefined) {
      rxCounter.textContent = rx_count.toLocaleString();
    }

    // 1. KPI Calculations (Hero ribbon)
    const em4mKwVal = parseFloat(em4m.kw || 0.0);
    const em2mKwVal = parseFloat(em2m.kw || 0.0);
    const totalKwNum = em4mKwVal + em2mKwVal;
    const totalKw = totalKwNum < 1.0 ? totalKwNum.toFixed(3) : totalKwNum.toFixed(2);
    const totalKva = (parseFloat(em4m.kva || 0.0) + parseFloat(em2m.kva || 0.0)).toFixed(2);
    const totalKvar = (parseFloat(em4m.kvar || 0.0) + parseFloat(em2m.kvar || 0.0)).toFixed(2);

    valTotalKw.textContent = totalKw;
    const valTotalWatts = document.getElementById('val-total-watts');
    const valDetectedLoad = document.getElementById('val-detected-load');
    if (valTotalWatts) valTotalWatts.textContent = `${Math.round(totalKwNum * 1000)} W`;
    if (valDetectedLoad) {
      const nl = analytics && analytics.nilm_live;
      valDetectedLoad.textContent = nl && nl.detected_device ? nl.detected_device : (totalKwNum >= 0.005 ? 'Active Load' : 'Standby');
    }
    valTotalKva.textContent = totalKva;
    valTotalKvar.textContent = totalKvar;

    // Demand Progress Bar (if present)
    if (demandProgressBar) {
      const usagePct = Math.min(100, (parseFloat(totalKw) / contractDemandLimit) * 100);
      demandProgressBar.style.width = `${usagePct}%`;
      if (usagePct > 90) {
        demandProgressBar.style.backgroundColor = 'var(--accent-rose)';
      } else if (usagePct > 75) {
        demandProgressBar.style.backgroundColor = 'var(--accent-amber)';
      } else {
        demandProgressBar.style.backgroundColor = 'var(--accent-blue)';
      }
    }

    // Power Factor & Status (read from active meter)
    const pfVal = (parseFloat(em4m.pf) > 0) ? parseFloat(em4m.pf) : ((parseFloat(em2m.pf) > 0) ? parseFloat(em2m.pf) : 1.0);
    valTotalPf.textContent = pfVal.toFixed(2);
    if (pfStatusChip) {
      if (pfVal >= 0.95) {
        pfStatusChip.textContent = 'Optimal';
        pfStatusChip.className = 'status-chip chip-optimal';
      } else if (pfVal >= 0.88) {
        pfStatusChip.textContent = 'Good';
        pfStatusChip.className = 'status-chip chip-good';
      } else if (pfVal >= 0.80) {
        pfStatusChip.textContent = 'Notice';
        pfStatusChip.className = 'status-chip chip-warning';
      } else {
        pfStatusChip.textContent = 'Penalty';
        pfStatusChip.className = 'status-chip chip-danger';
      }
    }

    // Frequency (read from active meter)
    const hzVal = (parseFloat(em4m.hz) > 0) ? parseFloat(em4m.hz) : ((parseFloat(em2m.hz) > 0) ? parseFloat(em2m.hz) : 50.0);
    valFrequency.textContent = hzVal.toFixed(2);
    if (hzDeviation) {
      const dev = (hzVal - 50.0).toFixed(2);
      hzDeviation.textContent = `${dev >= 0 ? '+' : ''}${dev} Hz`;
      hzDeviation.style.color = Math.abs(hzVal - 50.0) > 0.4 ? 'var(--accent-rose)' : 'var(--accent-emerald)';
    }

    // Health Index
    if (analytics && analytics.health && healthScoreNum) {
      healthScoreNum.textContent = `${Math.round(analytics.health.score)}%`;
    }

    // Cost & Carbon
    if (analytics && analytics.cost_carbon) {
      const c = analytics.cost_carbon;
      if (valProjectedCost) valProjectedCost.textContent = Math.round(c.monthly_projected).toLocaleString();
      if (valHourlyCost) valHourlyCost.textContent = c.hourly_cost.toFixed(1);
      if (valCarbonKg) valCarbonKg.textContent = Math.round(c.carbon_emitted_kg);
    }

    // Unbalance Rates (PVUR / PCUR)
    if (analytics && analytics.anomalies) {
      const a = analytics.anomalies;
      if (a.is_single_phase) {
        if (valPvur) valPvur.textContent = 'N/A (1-Phase)';
        if (barPvur) barPvur.style.width = '0%';
        if (valPcur) valPcur.textContent = 'N/A (1-Phase)';
        if (barPcur) barPcur.style.width = '0%';
      } else {
        if (valPvur) valPvur.textContent = `${a.pvur}%`;
        if (barPvur) barPvur.style.width = `${Math.min(100, (a.pvur / 3.0) * 100)}%`;
        if (valPcur) valPcur.textContent = `${a.pcur}%`;
        if (barPcur) barPcur.style.width = `${Math.min(100, (a.pcur / 20.0) * 100)}%`;
      }
    }

    // Machine Diagnostics & Clean Indicators
    if (analytics && analytics.machine_diagnostics) {
      const md = analytics.machine_diagnostics;
      if (machineStatusBadge) {
        machineStatusBadge.textContent = md.machine_status;
        machineStatusBadge.className = `status-chip chip-${md.status_class}`;
      }
      if (machineStatusBox) {
        machineStatusBox.className = `diagnostic-hero-banner status-box-${md.status_class}`;
      }
      if (machineHeadline) {
        machineHeadline.textContent = md.headline;
      }
      if (machineActionMsg) {
        machineActionMsg.textContent = md.action_message;
      }

      // Indicator 1: Bearings
      if (diagBearingsStatus && cardDiagBearings) {
        if (md.bearing_wear_detected) {
          diagBearingsStatus.textContent = 'Degraded';
          diagBearingsStatus.className = 'diag-badge text-amber';
          cardDiagBearings.className = 'diag-card card-warning';
        } else {
          diagBearingsStatus.textContent = 'Normal';
          diagBearingsStatus.className = 'diag-badge text-emerald';
          cardDiagBearings.className = 'diag-card';
        }
      }

      // Indicator 2: Stator Winding Insulation
      if (diagStatorStatus && cardDiagStator) {
        if (md.winding_fault_detected) {
          diagStatorStatus.textContent = `Fault (${em4m.pf || '--'})`;
          diagStatorStatus.className = 'diag-badge text-danger';
          cardDiagStator.className = 'diag-card card-danger';
        } else {
          diagStatorStatus.textContent = `${em4m.pf || '0.96'}`;
          diagStatorStatus.className = 'diag-badge text-emerald';
          cardDiagStator.className = 'diag-card';
        }
      }

      // Indicator 3: Overloading & Thermal Headroom
      if (diagOverloadStatus && cardDiagOverload) {
        if (md.overload_detected) {
          diagOverloadStatus.textContent = `${md.thermal_stress_pct}%`;
          diagOverloadStatus.className = 'diag-badge text-danger';
          cardDiagOverload.className = 'diag-card card-danger';
        } else {
          const headroomClass = md.thermal_stress_pct > 75 ? 'text-amber' : 'text-blue';
          diagOverloadStatus.textContent = `${md.thermal_stress_pct}%`;
          diagOverloadStatus.className = `diag-badge ${headroomClass}`;
          cardDiagOverload.className = md.thermal_stress_pct > 75 ? 'diag-card card-warning' : 'diag-card';
        }
      }
    }

    // 2. Three-Phase EM4M Readings (Auto-bridge EM2M to L1 if EM4M is idle/single-phase)
    const l1Voltage = (parseFloat(em4m.v1) > 0) ? Number(em4m.v1).toFixed(1) : ((parseFloat(em2m.v) > 0) ? Number(em2m.v).toFixed(1) : '0.0');
    const em4mCurrents = [em4m.i1, em4m.i2, em4m.i3].map((current) => parseFloat(current));
    const em2mCurrent = parseFloat(em2m.i);
    const phaseCurrents = [
      Number.isFinite(em4mCurrents[0]) && em4mCurrents[0] > 0
        ? em4mCurrents[0]
        : Number.isFinite(em2mCurrent) && em2mCurrent > 0
          ? em2mCurrent
          : em4mCurrents[0],
      em4mCurrents[1],
      em4mCurrents[2]
    ];
    const l1Kw = (parseFloat(em4m.kw) > 0) ? Number(em4m.kw).toFixed(2) : ((parseFloat(em2m.kw) > 0) ? Number(em2m.kw).toFixed(2) : '0.00');
    const currentAvailable = Boolean(last_update_ms) && phaseCurrents.some(Number.isFinite);
    [valCurrentL1, valCurrentL2, valCurrentL3].forEach((element, index) => {
      if (element) {
        element.textContent = currentAvailable && Number.isFinite(phaseCurrents[index])
          ? phaseCurrents[index].toFixed(2)
          : '--';
      }
    });
    if (valCurrentStatus) {
      valCurrentStatus.textContent = !last_update_ms
        ? 'Waiting for meter data'
        : currentAvailable
          ? (phaseCurrents.some((current) => current > 0) ? 'Live readings' : 'No load reported')
          : 'Current unavailable';
    }

    // Single-Phase Bench vs 3-Phase State Detection
    const isSinglePhase = (parseFloat(em4m.v2 || 0) < 15.0 && parseFloat(em4m.v3 || 0) < 15.0);

    if (isSinglePhase) {
      if (tagPhaseL1) {
        tagPhaseL1.textContent = 'Live 230V';
        tagPhaseL1.className = 'phase-status-tag tag-live';
      }
      if (tagPhaseL2) {
        tagPhaseL2.textContent = 'Unwired (1P Bench)';
        tagPhaseL2.className = 'phase-status-tag tag-unwired';
      }
      if (tagPhaseL3) {
        tagPhaseL3.textContent = 'Unwired (1P Bench)';
        tagPhaseL3.className = 'phase-status-tag tag-unwired';
      }
      if (tilePhaseL2) tilePhaseL2.classList.add('phase-tile-unwired');
      if (tilePhaseL3) tilePhaseL3.classList.add('phase-tile-unwired');
    } else {
      if (tagPhaseL1) {
        tagPhaseL1.textContent = 'Normal';
        tagPhaseL1.className = 'phase-status-tag tag-live';
      }
      if (tagPhaseL2) {
        tagPhaseL2.textContent = 'Normal';
        tagPhaseL2.className = 'phase-status-tag tag-live';
      }
      if (tagPhaseL3) {
        tagPhaseL3.textContent = 'Normal';
        tagPhaseL3.className = 'phase-status-tag tag-live';
      }
      if (tilePhaseL2) tilePhaseL2.classList.remove('phase-tile-unwired');
      if (tilePhaseL3) tilePhaseL3.classList.remove('phase-tile-unwired');
    }

    if (em4mV1) em4mV1.textContent = l1Voltage;
    if (em4mV2) em4mV2.textContent = (em4m.v2 !== undefined && em4m.v2 !== null) ? Number(em4m.v2).toFixed(1) : '0.0';
    if (em4mV3) em4mV3.textContent = (em4m.v3 !== undefined && em4m.v3 !== null) ? Number(em4m.v3).toFixed(1) : '0.0';
    if (em4mI1) em4mI1.textContent = Number.isFinite(phaseCurrents[0]) ? phaseCurrents[0].toFixed(2) : '0.00';
    if (em4mI2) em4mI2.textContent = (em4m.i2 !== undefined && em4m.i2 !== null) ? Number(em4m.i2).toFixed(2) : '0.00';
    if (em4mI3) em4mI3.textContent = (em4m.i3 !== undefined && em4m.i3 !== null) ? Number(em4m.i3).toFixed(2) : '0.00';
    if (splitEm4mKw) splitEm4mKw.textContent = `${l1Kw} kW`;
    if (splitEm4mKva) {
      splitEm4mKva.textContent = isSinglePhase ? 'Single-Phase Bench' : `${(em4m.kva !== undefined && em4m.kva !== null) ? Number(em4m.kva).toFixed(2) : '0.00'} kVA`;
    }
    if (splitEm4mKwh) splitEm4mKwh.textContent = `${(parseFloat(em4m.kwh) > 0) ? Number(em4m.kwh).toFixed(2) : ((parseFloat(em2m.kwh) > 0) ? Number(em2m.kwh).toFixed(2) : '0.00')} kWh`;

    const fillEm4mV1 = document.getElementById('fill-em4m-v1');
    const fillEm4mV2 = document.getElementById('fill-em4m-v2');
    const fillEm4mV3 = document.getElementById('fill-em4m-v3');
    const fillEm4mI1 = document.getElementById('fill-em4m-i1');
    const fillEm4mI2 = document.getElementById('fill-em4m-i2');
    const fillEm4mI3 = document.getElementById('fill-em4m-i3');

    if (fillEm4mV1) fillEm4mV1.style.width = `${Math.min(100, (parseFloat(l1Voltage || 0) / 250) * 100)}%`;
    if (fillEm4mV2) fillEm4mV2.style.width = `${Math.min(100, (parseFloat(em4m.v2 || 0) / 250) * 100)}%`;
    if (fillEm4mV3) fillEm4mV3.style.width = `${Math.min(100, (parseFloat(em4m.v3 || 0) / 250) * 100)}%`;

    if (fillEm4mI1) fillEm4mI1.style.width = `${Math.min(100, ((phaseCurrents[0] || 0) / 40) * 100)}%`;
    if (fillEm4mI2) fillEm4mI2.style.width = `${Math.min(100, ((phaseCurrents[1] || 0) / 40) * 100)}%`;
    if (fillEm4mI3) fillEm4mI3.style.width = `${Math.min(100, ((phaseCurrents[2] || 0) / 40) * 100)}%`;

    // 3. Auxiliary Single-Phase EM2M Readings
    if (em2mV) em2mV.textContent = (em2m.v !== undefined && em2m.v !== null) ? Number(em2m.v).toFixed(1) : '--';
    if (em2mI) em2mI.textContent = (em2m.i !== undefined && em2m.i !== null) ? Number(em2m.i).toFixed(2) : '--';
    if (em2mKw) em2mKw.textContent = (em2m.kw !== undefined && em2m.kw !== null) ? Number(em2m.kw).toFixed(2) : '--';
    if (em2mPf) em2mPf.textContent = (em2m.pf !== undefined && em2m.pf !== null) ? Number(em2m.pf).toFixed(2) : '--';
    if (em2mKwh) em2mKwh.textContent = (em2m.kwh !== undefined && em2m.kwh !== null) ? Number(em2m.kwh).toFixed(2) : '--';

    // 4. Update Forecast Chart
    if (analytics && analytics.forecast) {
      updateForecastChart(totalKw, analytics.forecast);
    }

    // Refined live appliance disaggregation
    const refinedLive = analytics && analytics.refined_live;
    if (liveNilmStatus) {
      liveNilmStatus.textContent = refinedLive && refinedLive.available ? 'LIVE' : 'WARMING UP';
      liveNilmStatus.className = refinedLive && refinedLive.available
        ? 'status-chip chip-good'
        : 'status-chip chip-warning';
    }
    if (liveNilmTbody) {
      const apps = refinedLive && Array.isArray(refinedLive.appliances) ? refinedLive.appliances : [];
      if (apps.length) {
        liveNilmTbody.innerHTML = apps.slice(0, 5).map((app) => `
          <tr>
            <td><strong>${String(app.appliance).replaceAll('_', ' ')}</strong></td>
            <td class="font-mono">${Number(app.power_w).toFixed(1)} W</td>
            <td>${app.state ? '<span class="pill-badge pill-ok">ON</span>' : '<span class="pill-badge">OFF</span>'}</td>
          </tr>
        `).join('');
      } else {
        const reason = refinedLive && refinedLive.reason ? refinedLive.reason : 'Waiting for live model samples';
        liveNilmTbody.innerHTML = `<tr><td colspan="3" class="text-muted">${reason}</td></tr>`;
      }
    }

    // Update trend indicator
    updateTrendIcon(totalKw);
  }

  let lastChartSampleTime = 0;
  function updateForecastChart(currentKw, forecast) {
    const nowMs = Date.now();
    if (nowMs - lastChartSampleTime >= 1500) {
      lastChartSampleTime = nowMs;
      const d = new Date();
      const timeStr = d.toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });
      historyData.push({ time: timeStr, kw: parseFloat(currentKw) });
      if (historyData.length > 15) {
        historyData.shift();
      }
    }

    const labels = [];
    const actualData = [];
    const forecastData = [];
    const upperData = [];
    const lowerData = [];
    const thresholdData = [];

    historyData.forEach(pt => {
      labels.push(pt.time);
      actualData.push(pt.kw);
      forecastData.push(null);
      upperData.push(null);
      lowerData.push(null);
      thresholdData.push(contractDemandLimit);
    });

    const lastActual = actualData[actualData.length - 1];
    forecastData[actualData.length - 1] = lastActual;
    upperData[actualData.length - 1] = lastActual;
    lowerData[actualData.length - 1] = lastActual;

    forecast.timestamps.forEach((ts, idx) => {
      labels.push(`+${idx + 1}m`);
      actualData.push(null);
      forecastData.push(forecast.predicted_kw[idx]);
      upperData.push(forecast.upper_bound[idx]);
      lowerData.push(forecast.lower_bound[idx]);
      thresholdData.push(contractDemandLimit);
    });

    if (chartMain) {
      const allVals = [
        ...actualData.filter((v) => v !== null),
        ...forecastData.filter((v) => v !== null),
        ...upperData.filter((v) => v !== null),
      ];
      const maxLoadVal = allVals.length ? Math.max(...allVals) : 0;
      const isBenchScale = maxLoadVal < 1.0;
      chartMain.options.scales.y.suggestedMax = isBenchScale
        ? Math.max(0.25, Number((maxLoadVal * 1.4).toFixed(2)))
        : Math.max(contractDemandLimit + 1, Number((maxLoadVal * 1.15).toFixed(1)));
      chartMain.data.labels = labels;
      chartMain.data.datasets[0].data = actualData;
      chartMain.data.datasets[1].data = forecastData;
      chartMain.data.datasets[2].data = upperData;
      chartMain.data.datasets[3].data = lowerData;
      chartMain.data.datasets[4].data = thresholdData;
      chartMain.data.datasets[4].hidden = isBenchScale;
      chartMain.update('none');
    }

    // Update forecast metadata
    if (forecastPeakKw) forecastPeakKw.textContent = `${forecast.peak_projected_kw} kW`;
    if (forecastTrendTxt) forecastTrendTxt.textContent = forecast.trend;
    const forecastModelTxt = document.getElementById('forecast-model-txt');
    if (forecastModelTxt && forecast.model_used) forecastModelTxt.textContent = forecast.model_used;
    const forecastLimitTxt = document.getElementById('forecast-limit-txt');
    if (forecastLimitTxt) forecastLimitTxt.textContent = `${contractDemandLimit.toFixed(1)} kW`;
    if (forecastRiskBadge) {
      forecastRiskBadge.textContent = `${forecast.peak_risk} Risk`;
      forecastRiskBadge.className = forecast.peak_risk === 'High' ? 'status-chip chip-danger' : 
                                    (forecast.peak_risk === 'Moderate' ? 'status-chip chip-warning' : 'status-chip chip-good');
    }
  }

  let lastKw = null;
  function updateTrendIcon(currentKw) {
    const val = parseFloat(currentKw);
    if (lastKw === null) {
      lastKw = val;
      return;
    }
    const delta = val - lastKw;
    lastKw = val;

    if (!kwTrendBadge) return;

    if (delta > 0.15) {
      kwTrendBadge.className = 'trend-badge text-amber';
      kwTrendBadge.innerHTML = `<i data-lucide="trending-up" class="micro-icon"></i> Up`;
    } else if (delta < -0.15) {
      kwTrendBadge.className = 'trend-badge text-emerald';
      kwTrendBadge.innerHTML = `<i data-lucide="trending-down" class="micro-icon"></i> Dn`;
    } else {
      kwTrendBadge.className = 'trend-badge';
      kwTrendBadge.innerHTML = `<i data-lucide="minus" class="micro-icon"></i> Stbl`;
    }
    if (window.lucide) window.lucide.createIcons();
  }

  // --- Category Tab Switching ---
  const tabBtns = document.querySelectorAll('.settings-tabs-nav .tab-btn');
  const tabPanes = document.querySelectorAll('.modal-body .tab-pane');

  tabBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      const targetTab = btn.getAttribute('data-tab');
      tabBtns.forEach(b => b.classList.remove('active'));
      tabPanes.forEach(p => p.classList.remove('active'));
      
      btn.classList.add('active');
      const pane = document.getElementById(targetTab);
      if (pane) pane.classList.add('active');
    });
  });

  // --- Comprehensive Threshold & Configuration Management ---
  async function loadSettings() {
    try {
      const res = await fetch('/api/settings');
      if (res.ok) {
        const cfg = await res.json();
        
        // Machine & Diagnostics
        if (settingBaselineKw && cfg.baseline_healthy_kw !== undefined) settingBaselineKw.value = cfg.baseline_healthy_kw;
        if (settingWearPct && cfg.mechanical_wear_pct !== undefined) settingWearPct.value = cfg.mechanical_wear_pct;
        if (settingPfThreshold && cfg.pf_warning_threshold !== undefined) settingPfThreshold.value = cfg.pf_warning_threshold;
        if (settingDemandLimit && cfg.contract_demand_kw !== undefined) {
          settingDemandLimit.value = cfg.contract_demand_kw;
          contractDemandLimit = parseFloat(cfg.contract_demand_kw);
        }
        if (settingOverloadPct && cfg.overload_warn_pct !== undefined) settingOverloadPct.value = cfg.overload_warn_pct;

        // Grid & Power Quality
        if (settingNominalV && cfg.nominal_voltage !== undefined) {
          settingNominalV.value = cfg.nominal_voltage;
          nominalVoltage = parseFloat(cfg.nominal_voltage);
        }
        if (settingSagPct && cfg.sag_threshold_pct !== undefined) settingSagPct.value = cfg.sag_threshold_pct;
        if (settingSwellPct && cfg.swell_threshold_pct !== undefined) settingSwellPct.value = cfg.swell_threshold_pct;
        if (settingPvurLimit && cfg.pvur_limit !== undefined) settingPvurLimit.value = cfg.pvur_limit;
        if (settingPcurLimit && cfg.pcur_limit !== undefined) settingPcurLimit.value = cfg.pcur_limit;
        if (settingFreqNom && cfg.frequency_nominal !== undefined) settingFreqNom.value = cfg.frequency_nominal;
        if (settingFreqTol && cfg.frequency_tolerance !== undefined) settingFreqTol.value = cfg.frequency_tolerance;

        // Tariff & Carbon
        if (settingTariff && cfg.tariff_rate_kwh !== undefined) settingTariff.value = cfg.tariff_rate_kwh;
        if (settingCarbon && cfg.carbon_factor !== undefined) settingCarbon.value = cfg.carbon_factor;

        // Hardware Serial Port
        if (settingSerialPort && cfg.serial_port !== undefined) settingSerialPort.value = cfg.serial_port;
        if (settingBaudRate && cfg.baud_rate !== undefined) settingBaudRate.value = String(cfg.baud_rate);
        if (hwStatusDesc) hwStatusDesc.textContent = `Active Port: ${cfg.serial_port || '/dev/ttyS0'} @ ${cfg.baud_rate || 115200} baud`;
      }
    } catch (err) {
      console.warn("Could not load settings:", err);
    }
  }

  // Open Settings Modal
  btnSettings.addEventListener('click', () => {
    loadSettings();
    if (calibrationFeedback) calibrationFeedback.textContent = '';
    settingsModal.classList.add('active');
  });

  modalCloseBtn.addEventListener('click', () => {
    settingsModal.classList.remove('active');
  });

  btnCancelSettings.addEventListener('click', () => {
    settingsModal.classList.remove('active');
  });

  settingsModal.addEventListener('click', (e) => {
    if (e.target === settingsModal) {
      settingsModal.classList.remove('active');
    }
  });

  // Save All Configurations
  btnSaveSettings.addEventListener('click', async () => {
    const payload = {
      baseline_healthy_kw: parseFloat(settingBaselineKw.value) || 10.2,
      mechanical_wear_pct: parseFloat(settingWearPct.value) || 15.0,
      pf_warning_threshold: parseFloat(settingPfThreshold.value) || 0.85,
      contract_demand_kw: parseFloat(settingDemandLimit.value) || 25.0,
      overload_warn_pct: parseFloat(settingOverloadPct.value) || 88.0,

      nominal_voltage: parseFloat(settingNominalV.value) || 230.0,
      sag_threshold_pct: parseFloat(settingSagPct.value) || 10.0,
      swell_threshold_pct: parseFloat(settingSwellPct.value) || 10.0,
      pvur_limit: parseFloat(settingPvurLimit.value) || 2.5,
      pcur_limit: parseFloat(settingPcurLimit.value) || 15.0,
      frequency_nominal: parseFloat(settingFreqNom.value) || 50.0,
      frequency_tolerance: parseFloat(settingFreqTol.value) || 0.50,

      tariff_rate_kwh: parseFloat(settingTariff.value) || 7.50,
      carbon_factor: parseFloat(settingCarbon.value) || 0.82,

      serial_port: (settingSerialPort.value || '/dev/ttyS0').trim(),
      baud_rate: parseInt(settingBaudRate.value) || 115200
    };

    contractDemandLimit = payload.contract_demand_kw;
    nominalVoltage = payload.nominal_voltage;

    try {
      btnSaveSettings.textContent = 'Saving...';
      const res = await fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (res.ok) {
        settingsModal.classList.remove('active');
      } else {
        alert("Failed to save settings");
      }
    } catch (e) {
      alert("Error connecting to server to save settings");
    } finally {
      btnSaveSettings.textContent = 'Save All Configurations';
    }
  });

  // Reset to Factory Defaults Button
  if (btnResetDefaults) {
    btnResetDefaults.addEventListener('click', async () => {
      const confirmReset = confirm("Reset all machine thresholds, PQ limits, and serial settings back to factory defaults?");
      if (!confirmReset) return;

      try {
        btnResetDefaults.disabled = true;
        const res = await fetch('/api/settings/reset', { method: 'POST' });
        if (res.ok) {
          await loadSettings();
          alert("All configurations reset to factory defaults.");
        }
      } catch (err) {
        alert("Error resetting configuration defaults");
      } finally {
        btnResetDefaults.disabled = false;
      }
    });
  }

  // Live Baseline Auto-Calibration Button
  if (btnCalibrateBaseline) {
    btnCalibrateBaseline.addEventListener('click', async () => {
      try {
        btnCalibrateBaseline.disabled = true;
        btnCalibrateBaseline.innerHTML = `<i data-lucide="loader" class="mini-icon"></i> Reading Live Machine...`;
        if (calibrationFeedback) calibrationFeedback.textContent = 'Measuring telemetry...';
        
        const res = await fetch('/api/calibrate-baseline', { method: 'POST' });
        const data = await res.json();
        
        if (data.status === 'success') {
          if (settingBaselineKw) settingBaselineKw.value = data.baseline_healthy_kw;
          if (calibrationFeedback) {
            calibrationFeedback.style.color = 'var(--accent-emerald)';
            calibrationFeedback.textContent = `Baseline locked: ${data.baseline_healthy_kw} kW (PF: ${data.baseline_pf}, Current: ${data.baseline_healthy_current || '--'} A)`;
          }
        } else {
          if (calibrationFeedback) {
            calibrationFeedback.style.color = 'var(--accent-rose)';
            calibrationFeedback.textContent = data.message || 'Calibration failed';
          }
        }
      } catch (err) {
        if (calibrationFeedback) {
          calibrationFeedback.style.color = 'var(--accent-rose)';
          calibrationFeedback.textContent = 'Error connecting to server';
        }
      } finally {
        btnCalibrateBaseline.disabled = false;
        btnCalibrateBaseline.innerHTML = `<i data-lucide="crosshair" class="mini-icon"></i> Capture Current Load as Baseline`;
        if (window.lucide) window.lucide.createIcons();
      }
    });
  }

  // --- Initialization ---
  initChart();
  loadHistory();
  loadSettings();
  fetchDbStatus();
  setInterval(fetchDbStatus, 5000);
  connectWebSocket();
});
