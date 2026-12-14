import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";

const TABS = [
  { id: "briefing", label: "🌅 Briefing" },
  { id: "alerts", label: "🔔 Alerts" },
  { id: "archive", label: "🗂️ Archiv" },
  { id: "status", label: "📊 Status" },
  { id: "settings", label: "⚙️ Einstellungen" },
];

const SOURCE_META = {
  "zoll-auktion": { icon: "🏛️", label: "Zoll" },
  "google-news": { icon: "📰", label: "News" },
  "hackernews": { icon: "💬", label: "HN" },
  "arxiv": { icon: "📄", label: "Paper" },
  "github-trending": { icon: "🐙", label: "GitHub" },
  "show-hn": { icon: "🚀", label: "Show HN" },
  "awesome-selfhosted": { icon: "⭐", label: "Awesome" },
  "r/selfhosted": { icon: "💙", label: "Reddit" },
  "ebay": { icon: "🛒", label: "eBay" },
  "price-watch": { icon: "💰", label: "Preis" },
  "mydealz": { icon: "🔥", label: "Deal" },
  "tankerkoenig": { icon: "⛽", label: "Sprit" },
  "weekly_review": { icon: "📅", label: "Woche" },
  "zvg-news": { icon: "🏠", label: "ZVG" },
  "gruendung": { icon: "🏢", label: "Gründung" },
  "firma-news": { icon: "📈", label: "Firma" },
};

function SourceBadge({ source }) {
  const meta = SOURCE_META[source] || { icon: "📌", label: source };
  return <span className="src-badge">{meta.icon} {meta.label}</span>;
}

function ScoreBadge({ score }) {
  if (score === null || score === undefined) return null;
  const cls = score >= 85 ? "top" : score >= 70 ? "good" : score >= 50 ? "ok" : "low";
  return <span className={`badge ${cls}`}>{score}</span>;
}

// ============ CHARTS ============

function Sparkline({ points, width = 180, height = 44 }) {
  if (!points || points.length < 2) return null;
  const values = points.map((p) => p.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const step = width / (points.length - 1);
  const path = points
    .map((p, i) => `${(i * step).toFixed(1)},${(height - 4 - ((p.value - min) / range) * (height - 8)).toFixed(1)}`)
    .join(" ");
  const isUp = values[values.length - 1] >= values[0];
  const stroke = isUp ? "#2fbf71" : "#e05b5b";
  const lastX = (points.length - 1) * step;
  const lastY = height - 4 - ((values[values.length - 1] - min) / range) * (height - 8);
  return (
    <svg width={width} height={height} className="sparkline">
      <polyline points={path} fill="none" stroke={stroke} strokeWidth="1.5" strokeLinejoin="round" />
      <circle cx={lastX} cy={lastY} r="3" fill={stroke} />
    </svg>
  );
}

function MarketChart({ marketData }) {
  if (!marketData || marketData.length === 0) return null;
  const maxAbs = Math.max(...marketData.map((d) => Math.abs(d.pct)), 1);
  return (
    <div className="market-chart">
      {marketData.map((m, i) => {
        const pctWidth = (Math.abs(m.pct) / maxAbs) * 50;
        const isUp = m.pct >= 0;
        return (
          <div className="market-row" key={i}>
            <div className="market-info">
              <span className="market-label">{m.label}</span>
              <span className="market-value">{m.value}</span>
            </div>
            <div className="market-track">
              <div className="market-zero" />
              <div
                className={`market-bar ${isUp ? "up" : "down"}`}
                style={{
                  width: `${pctWidth}%`,
                  left: isUp ? "50%" : `${50 - pctWidth}%`,
                }}
              />
            </div>
            <span className={`market-pct ${isUp ? "pos" : "neg"}`}>
              {isUp ? "▲" : "▼"} {Math.abs(m.pct).toFixed(2)}%
            </span>
          </div>
        );
      })}
    </div>
  );
}

// ============ VIEWS ============

function StatsHeader({ stats, date, generated }) {
  if (!stats) return null;
  return (
    <div className="stats-bar">
      <div className="stat">
        <span className="stat-num">{stats.total_items}</span>
        <span className="stat-label">Items</span>
      </div>
      <div className="stat">
        <span className="stat-num">{stats.section_count}</span>
        <span className="stat-label">Sektionen</span>
      </div>
      {stats.alert_count > 0 && (
        <div className="stat hot">
          <span className="stat-num">{stats.alert_count}</span>
          <span className="stat-label">🔔 Alerts</span>
        </div>
      )}
      <div className="stat date">
        <span className="stat-label">{date}{generated?.length >= 16 ? ` · ${generated.slice(11, 16)}` : ""}</span>
      </div>
    </div>
  );
}

function TopStories({ stories }) {
  if (!stories || stories.length === 0) return null;
  return (
    <div className="top-stories">
      <h2 className="section-head">⭐ Top-Stories heute</h2>
      {stories.map((s, i) => (
        <div className={`top-story rank-${i + 1}`} key={i}>
          <div className="rank">{i + 1}</div>
          <div className="content">
            <div className="head">
              <ScoreBadge score={s.score} />
              <SourceBadge source={s.source} />
              {s.url ? (
                <a href={s.url} target="_blank" rel="noreferrer">{s.title}</a>
              ) : (
                <span>{s.title}</span>
              )}
            </div>
            {s.summary && <div className="story-summary">{s.summary}</div>}
          </div>
        </div>
      ))}
    </div>
  );
}

function SectionCard({ section, isMarket, onRate, onToggleStar, onMarkRead, onRefreshSection, itemStates, refreshableKeys }) {
  const hasContent =
    section.lines?.length || section.commentary || section.items?.length;
  if (!hasContent) return null;

  return (
    <div className={`card section ${isMarket ? "market-section" : ""}`}>
      <h2 className="section-head">
        {section.title}
        {onRefreshSection && (!refreshableKeys || refreshableKeys.includes(section.key)) && (
          <button
            className="icon-btn" title={`${section.key} neu laden`} aria-label={`${section.title} neu laden`}
            onClick={() => onRefreshSection(section.key)}
          >↻</button>
        )}
      </h2>

      {section.lines?.length > 0 && (
        <div className="lines">
          {section.lines.map((l, i) => (
            <div className="line" key={i}>{l}</div>
          ))}
        </div>
      )}

      {section.commentary && <p className="commentary">{section.commentary}</p>}

      {section.items?.length > 0 && (
        <ul className="items">
          {section.items.map((it, i) => {
            const itemKey = it.url || `${it.source}:${it.title}`;
            const st = itemStates?.[itemKey] || {};
            return (
            <li key={i} className={st.read ? "item-read" : ""}>
              <div className="item-head">
                <ScoreBadge score={it.score} />
                <SourceBadge source={it.source} />
                {it.url ? (
                  <a href={it.url} target="_blank" rel="noreferrer">{it.title}</a>
                ) : (
                  <span>{it.title}</span>
                )}
                {(onRate || onToggleStar || onMarkRead) && (
                  <span className="item-actions">
                    {onRate && <button className="icon-btn" title="Interessant – mehr davon" aria-label="Interessant, mehr davon" onClick={() => onRate(it, "up")}>👍</button>}
                    {onRate && <button className="icon-btn" title="Weniger davon" aria-label="Weniger davon" onClick={() => onRate(it, "down")}>👎</button>}
                    {onToggleStar && (
                      <button
                        className={`icon-btn ${st.starred ? "active" : ""}`}
                        title={st.starred ? "Stern entfernen" : "Merken (Stern)"}
                        aria-label={st.starred ? "Stern entfernen" : "Mit Stern merken"}
                        onClick={() => onToggleStar(it)}
                      >{st.starred ? "★" : "☆"}</button>
                    )}
                    {onMarkRead && (
                      <button
                        className={`icon-btn ${st.read ? "active" : ""}`}
                        title={st.read ? "Als ungelesen markieren" : "Als gelesen markieren"}
                        aria-label={st.read ? "Als ungelesen markieren" : "Als gelesen markieren"}
                        onClick={() => onMarkRead(it)}
                      >✓</button>
                    )}
                  </span>
                )}
              </div>
              {it.summary && <div className="item-summary">{it.summary}</div>}
            </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function BriefingView({ data, error, marketHistory, isRunning, onRate, onToggleStar, onMarkRead, onRefreshSection, itemStates, refreshableKeys }) {
  if (isRunning && !data) {
    return (
      <div className="card empty generating">
        <div className="gen-spinner" />
        <h3>🌅 Briefing wird erstellt …</h3>
        <p className="muted">Sammle News, Auktionen, Märkte und Deals.<br/>Das dauert ca. 2–3 Minuten.</p>
      </div>
    );
  }
  if (error && !isRunning) return <div className="card empty">📄 {error}</div>;
  if (!data) return <div className="card empty">⏳ Lade Briefing …</div>;

  const marketSection = data.sections?.find((s) => s.key === "markets");
  const hasMarketChart = data.market_chart?.length > 0;

  return (
    <>
      <StatsHeader stats={data.stats} date={data.date} generated={data.generated_at} />
      <TopStories stories={data.top_stories} />

      {hasMarketChart && (
        <div className="card chart-card">
          <h2 className="section-head">
            📊 Märkte
            {marketHistory?.DAX?.length > 1 && (
              <span className="sparkline-wrap">
                <small>DAX 14 Tage:</small>
                <Sparkline points={marketHistory.DAX} />
              </span>
            )}
          </h2>
          <MarketChart marketData={data.market_chart} />
          {marketSection?.commentary && (
            <p className="commentary">{marketSection.commentary}</p>
          )}
        </div>
      )}

      {data.sections?.map((s) => {
        if (s.key === "markets" && hasMarketChart) return null;
        return (
          <SectionCard
            key={s.key} section={s} onRate={onRate} onToggleStar={onToggleStar}
            onMarkRead={onMarkRead} onRefreshSection={onRefreshSection} itemStates={itemStates} refreshableKeys={refreshableKeys}
          />
        );
      })}
    </>
  );
}

// ============ MAIN APP ============

export default function App() {
  const [tab, setTab] = useState("briefing");
  const [latest, setLatest] = useState(null);
  const [latestError, setLatestError] = useState(null);
  const [marketHistory, setMarketHistory] = useState({});
  const [dates, setDates] = useState([]);
  const [selectedDate, setSelectedDate] = useState(null);
  const [selectedData, setSelectedData] = useState(null);
  const [status, setStatus] = useState(null);
  const [runState, setRunState] = useState(null);
  const [feedback, setFeedback] = useState({ positive: [], negative: [] });
  const [fbText, setFbText] = useState("");
  const [fbKind, setFbKind] = useState("positive");
  const [configText, setConfigText] = useState("");
  const [envText, setEnvText] = useState("");
  const [llmInfo, setLlmInfo] = useState(null);
  const [alerts, setAlerts] = useState([]);
  const [alertTerm, setAlertTerm] = useState("");
  const [alertSource, setAlertSource] = useState("*");
  const [watches, setWatches] = useState([]);
  const [watchQuery, setWatchQuery] = useState("");
  const [watchThreshold, setWatchThreshold] = useState("");
  const [itemStates, setItemStates] = useState({});
  const [nextRuns, setNextRuns] = useState([]);
  const [runsHistory, setRunsHistory] = useState([]);
  const [viewsList, setViewsList] = useState([]);
  const [filterQ, setFilterQ] = useState("");
  const [filterMinScore, setFilterMinScore] = useState(0);
  const [filterLimit, setFilterLimit] = useState("");
  const [filterStateSel, setFilterStateSel] = useState("");
  const [selectedView, setSelectedView] = useState("");
  const [archiveQuery, setArchiveQuery] = useState("");
  const [searchResults, setSearchResults] = useState(null);
  const [profileText, setProfileText] = useState("");
  const [limitGlobal, setLimitGlobal] = useState("");
  const [storedLimit, setStoredLimit] = useState("");
  const [sectionLimitsDraft, setSectionLimitsDraft] = useState({});
  const [moduleToggles, setModuleToggles] = useState({});
  const [runTimesText, setRunTimesText] = useState("");
  const [hiddenDraft, setHiddenDraft] = useState([]);
  const [filterRules, setFilterRules] = useState([]);
  const [configFilters, setConfigFilters] = useState({ config_blocked: [], config_boosted: [] });
  const [ruleTerm, setRuleTerm] = useState("");
  const [ruleType, setRuleType] = useState("block");
  const [ruleSource, setRuleSource] = useState("");
  const [viewName, setViewName] = useState("");
  const filterParamsRef = useRef({});
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState(null);
  const [alertsLoading, setAlertsLoading] = useState(true);
  const [archiveError, setArchiveError] = useState(null);
  const pollRef = useRef(null);
  const toastTimerRef = useRef(null);
  const settingsLoadedRef = useRef(false);
  const showToast = useCallback((msg, err = false) => {
    setToast({ msg, err });
    clearTimeout(toastTimerRef.current);  // neuer Toast loescht alten Timer
    toastTimerRef.current = setTimeout(() => setToast(null), 5000);
  }, []);

  const refreshCore = useCallback(async () => {
    try {
      const [b, st] = await Promise.all([api.briefings(), api.status()]);
      setDates(b.briefings);
      setStatus(st);
      // runState immer synchron halten – sonst bleibt der Button nach
      // einem extern (Scheduler) beendeten Lauf faelschlich deaktiviert
      // bzw. aktiv, und das Polling startet nie (Lauf bei Seitenaufruf).
      if (st.runner) setRunState(st.runner);
    } catch { /* offline */ }
    try { const sch = await api.schedule(); setNextRuns(sch.next_runs || []); } catch { /* offline */ }
    try { const rh = await api.runs(5); setRunsHistory(rh.runs || []); } catch { /* offline */ }
  }, []);

  const loadLatest = useCallback(async () => {
    try {
      setLatest(await api.latestFiltered(filterParamsRef.current));
      setLatestError(null);
      try {
        const st = await api.itemStates();
        setItemStates(st.states || {});
      } catch { /* Item-States optional */ }
      // Sparkline-Daten laden (DAX)
      try {
        const mh = await api.marketHistory("DAX");
        setMarketHistory({ DAX: mh.history });
      } catch { /* noch keine Historie */ }
    } catch (e) {
      setLatest(null);
      setLatestError(e.message);
    }
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const p = await api.preferences();
        setFilterMinScore(p.default_min_score || 0);
        setFilterLimit(p.default_limit_per_section ?? "");
      } catch { /* Defaults bleiben */ }
      loadLatest();
    })();
    refreshCore();
    const t = setInterval(refreshCore, 20000);
    return () => clearInterval(t);
  }, [loadLatest, refreshCore]);

  useEffect(() => {
    if (runState?.running) {
      pollRef.current = setInterval(async () => {
        try {
          const s = await api.runStatus();
          setRunState(s);
          if (!s.running) {
            await loadLatest();
            await refreshCore();
            showToast(s.error ? "Lauf fehlgeschlagen – siehe Status-Tab" : "Briefing aktualisiert ✓");
          }
        } catch { /* weiter */ }
      }, 3000);
    }
    return () => pollRef.current && clearInterval(pollRef.current);
  }, [runState?.running, loadLatest, refreshCore, showToast]);

  const startRun = async () => {
    // Optimistisch sperren – kein Doppelklick-Race vor der Serverantwort
    setRunState((s) => ({ ...(s || {}), running: true }));
    try {
      await api.run();
      setRunState(await api.runStatus());
      showToast("Briefing-Lauf gestartet …");
    } catch (e) {
      showToast(e.message, true);
      try { setRunState(await api.runStatus()); } catch { /* offline */ }
    }
  };

  const applyBriefingFilter = () => {
    const p = {};
    if (filterQ.trim()) p.q = filterQ.trim();
    if (Number(filterMinScore) > 0) p.min_score = Number(filterMinScore);
    if (filterLimit !== "") p.limit_per_section = Number(filterLimit);
    if (filterStateSel) p.state = filterStateSel;
    if (selectedView) p.view = selectedView;
    filterParamsRef.current = p;
    loadLatest();
    if (selectedDate) openDate(selectedDate);
  };

  const savePrefsFromFilter = async () => {
    const body = {};
    if (filterMinScore !== "") body.default_min_score = Number(filterMinScore);
    if (filterLimit !== "") body.default_limit_per_section = Number(filterLimit);
    if (!Object.keys(body).length) {
      showToast("Erst Mindestscore oder Limit wählen", true);
      return;
    }
    try {
      await api.savePreferences(body);
      showToast("Standard-Filter gespeichert ✓");
    } catch (e) { showToast(e.message, true); }
  };

  const handleRate = async (it, kind) => {
    try {
      await api.itemFeedback(kind, it);
      showToast(kind === "up" ? "Feedback: mehr davon 👍" : "Feedback: weniger davon 👎");
    } catch (e) { showToast(e.message, true); }
  };

  const itemKeyOf = (it) => it.url || `${it.source}:${it.title}`;

  const handleToggleStar = async (it) => {
    const key = itemKeyOf(it);
    try {
      const r = await api.itemState(key, { starred: !itemStates[key]?.starred });
      setItemStates((s) => ({ ...s, [key]: r.state }));
    } catch (e) { showToast(e.message, true); }
  };

  const handleMarkRead = async (it) => {
    const key = itemKeyOf(it);
    try {
      const r = await api.itemState(key, { read: !itemStates[key]?.read });
      setItemStates((s) => ({ ...s, [key]: r.state }));
    } catch (e) { showToast(e.message, true); }
  };

  const handleRefreshSection = async (key) => {
    try {
      await api.runSection(key);
      setRunState(await api.runStatus());
      showToast(`"${key}" wird neu geladen …`);
    } catch (e) { showToast(e.message, true); }
  };

  const openDate = async (d) => {
    setSelectedDate(d);
    setSelectedData(null);
    setArchiveError(null);
    try {
      setSelectedData(await api.briefingFiltered(d, filterParamsRef.current));
    } catch (e) {
      setArchiveError(e.message);
    }
  };

  const saveFeedback = async () => {
    if (!fbText.trim()) return;
    try {
      setFeedback(await api.addFeedback(fbKind, fbText.trim()));
      setFbText("");
      showToast("Feedback gespeichert ✓");
    } catch (e) {
      showToast(e.message, true);
    }
  };

  const saveConfig = async () => {
    setBusy(true);
    try {
      await api.saveConfig(configText);
      showToast("config.yaml gespeichert ✓");
      await refreshCore();
    } catch (e) {
      showToast(e.message, true);
    }
    setBusy(false);
  };

  const saveEnv = async () => {
    setBusy(true);
    try {
      const res = await api.saveEnv(envText);
      showToast(`Gespeichert ✓ – ${res.hint}`);
    } catch (e) {
      showToast(e.message, true);
    }
    setBusy(false);
  };

  const applySettingsPayload = (s) => {
    setLimitGlobal(s.max_items_per_section ?? "");
    setStoredLimit(s.stored_items_per_section ?? "");
    setSectionLimitsDraft({ ...(s.section_limits || {}) });
    setModuleToggles({ ...(s.modules || {}) });
    setRunTimesText((s.run_times || []).join(", "));
  };

  const saveSettingsNew = async () => {
    setBusy(true);
    try {
      const body = {};
      if (limitGlobal !== "") body.max_items_per_section = Number(limitGlobal);
      if (storedLimit !== "") body.stored_items_per_section = Number(storedLimit);
      const limits = {};
      for (const [k, v] of Object.entries(sectionLimitsDraft)) {
        if (v !== "" && v !== null && v !== undefined) limits[k] = Number(v);
      }
      body.section_limits = limits;
      body.modules = moduleToggles;
      const times = runTimesText.split(",").map((t) => t.trim()).filter(Boolean);
      if (times.length) body.run_times = times;
      const s = await api.patchSettings(body);
      applySettingsPayload(s);
      await api.savePreferences({ hidden_sections: hiddenDraft });
      showToast("Limits/Module gespeichert ✓ (wirken ab nächstem Lauf)");
      await refreshCore();
    } catch (e) { showToast(e.message, true); }
    setBusy(false);
  };

  const resetSettingsOverrides = async () => {
    setBusy(true);
    try {
      const s = await api.resetSettings();
      applySettingsPayload(s);
      showToast("Overrides zurückgesetzt ✓");
      await refreshCore();
    } catch (e) { showToast(e.message, true); }
    setBusy(false);
  };

  const saveProfileNew = async () => {
    setBusy(true);
    try {
      await api.saveProfile(profileText);
      showToast("Interessenprofil gespeichert ✓");
    } catch (e) { showToast(e.message, true); }
    setBusy(false);
  };

  const testNotify = async () => {
    try {
      const r = await api.notifyTest();
      showToast(r.sent ? "Testnachricht gesendet ✓" : (r.hint || "Nicht gesendet"), !r.sent);
    } catch (e) { showToast(e.message, true); }
  };

  const applyFiltersPayload = (res) => {
    setFilterRules(res.rules || []);
    setConfigFilters({
      config_blocked: res.config_blocked || [],
      config_boosted: res.config_boosted || [],
    });
  };

  const addRule = async () => {
    if (!ruleTerm.trim()) return;
    try {
      const res = await api.addFilter(ruleType, ruleTerm.trim(), ruleSource.trim() || "*");
      applyFiltersPayload(res);
      setRuleTerm("");
      showToast("Filter-Regel gespeichert ✓");
    } catch (e) { showToast(e.message, true); }
  };

  const removeRule = async (id) => {
    try { applyFiltersPayload(await api.deleteFilter(id)); } catch (e) { showToast(e.message, true); }
  };

  const saveViewFromFilter = async () => {
    if (!viewName.trim()) return;
    const filter = { ...filterParamsRef.current };
    delete filter.view;
    try {
      await api.createView(viewName.trim(), filter);
      const v = await api.views();
      setViewsList(v.views || []);
      setViewName("");
      showToast(`Ansicht "${viewName}" gespeichert ✓`);
    } catch (e) { showToast(e.message, true); }
  };

  const removeView = async (id) => {
    try {
      const v = await api.deleteView(id);
      setViewsList(v.views || []);
    } catch (e) { showToast(e.message, true); }
  };

  const deleteFeedbackEntry = async (id) => {
    try { setFeedback(await api.deleteFeedback(id)); } catch (e) { showToast(e.message, true); }
  };

  const doSearch = async () => {
    if (!archiveQuery.trim()) return;
    try {
      const r = await api.search({ q: archiveQuery.trim(), limit: 50 });
      setSearchResults(r.results || []);
    } catch (e) { showToast(e.message, true); }
  };

  const deleteSelectedBriefing = async () => {
    if (!selectedDate) return;
    if (!window.confirm(`Briefing ${selectedDate} wirklich löschen?`)) return;
    try {
      await api.deleteBriefing(selectedDate);
      setSelectedData(null);
      setSelectedDate(null);
      showToast("Briefing gelöscht ✓");
      await refreshCore();
      await loadLatest();
    } catch (e) { showToast(e.message, true); }
  };

  const loadSettings = async () => {
    try {
      const f = await api.feedback();
      setFeedback(f);
      if (settingsLoadedRef.current) return;  // ungespeicherte Edits behalten
      const [c, e, llm, sett, prof, filt, viewList, prefs] = await Promise.all([
        api.config(), api.env(), api.llm(), api.settings(), api.profile(),
        api.filters(), api.views(), api.preferences(),
      ]);
      setConfigText(c.yaml);
      setEnvText(e.env);
      setLlmInfo(llm);
      applySettingsPayload(sett);
      setProfileText(prof.content || "");
      applyFiltersPayload(filt);
      setViewsList(viewList.views || []);
      setHiddenDraft(prefs.raw?.hidden_sections || prefs.hidden_sections || []);
      settingsLoadedRef.current = true;
    } catch (err) {
      showToast(err.message, true);
    }
  };

  const loadAlerts = async () => {
    try {
      const [a, w] = await Promise.all([api.alerts(), api.priceWatch()]);
      setAlerts(a.alerts || []);
      setWatches(w.watches || []);
    } catch (err) {
      showToast(err.message, true);
    } finally {
      setAlertsLoading(false);
    }
  };

  useEffect(() => {
    if (tab === "settings") loadSettings();
    if (tab === "alerts") loadAlerts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  const addAlert = async () => {
    if (!alertTerm.trim()) return;
    try {
      const res = await api.addAlert(alertTerm.trim(), alertSource);
      setAlerts(res.alerts || []);
      setAlertTerm("");
      showToast(`Alert "${alertTerm}" gespeichert ✓`);
    } catch (e) {
      showToast(e.message, true);
    }
  };

  const removeAlert = async (id) => {
    try {
      const res = await api.deleteAlert(id);
      setAlerts(res.alerts || []);
    } catch (e) {
      showToast(e.message, true);
    }
  };

  const addWatch = async () => {
    if (!watchQuery.trim()) return;
    try {
      const res = await api.addPriceWatch(watchQuery.trim(), parseFloat(watchThreshold) || 0);
      setWatches(res.watches || []);
      setWatchQuery("");
      setWatchThreshold("");
      showToast(`Preis-Tracker "${watchQuery}" gespeichert ✓`);
    } catch (e) {
      showToast(e.message, true);
    }
  };

  const removeWatch = async (id) => {
    try {
      const res = await api.deletePriceWatch(id);
      setWatches(res.watches || []);
    } catch (e) {
      showToast(e.message, true);
    }
  };

  const isRunning = runState?.running ?? status?.runner?.running ?? false;
  return (
    <div className="app">
      <header>
        <div>
          <h1>🌅 Morning Briefing</h1>
          <div className="sub">{status?.region || "Creglingen"} &amp; 50 km · Welt · Tech · KI</div>
        </div>
        <div className="actions">
          <span
            className={`dot ${isRunning ? "run" : "idle"}`}
            role="status"
            aria-label={isRunning ? "Briefing-Lauf läuft" : "Kein Lauf aktiv"}
            title={isRunning ? "Lauf läuft …" : "Bereit"}
          />
          <button className="primary" onClick={startRun} disabled={isRunning}>
            {isRunning ? "⏳ läuft …" : "▶ Jetzt starten"}
          </button>
        </div>
      </header>

      <nav>
        {TABS.map((t) => (
          <button key={t.id} className={tab === t.id ? "active" : ""} aria-current={tab === t.id ? "page" : undefined} onClick={() => setTab(t.id)}>
            {t.label}
          </button>
        ))}
      </nav>

      <main>
        {tab === "briefing" && (
          <>
          <div className="card filter-bar">
            <input
              value={filterQ} aria-label="Briefing durchsuchen"
              placeholder="🔍 Stichwort (Titel + Summary)…"
              onChange={(e) => setFilterQ(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && applyBriefingFilter()}
            />
            <select aria-label="Mindestscore" value={filterMinScore} onChange={(e) => setFilterMinScore(e.target.value)}>
              <option value={0}>Alle Scores</option>
              <option value={50}>ab 50</option>
              <option value={70}>ab 70</option>
              <option value={85}>ab 85</option>
            </select>
            <select aria-label="Items pro Sektion" value={filterLimit} onChange={(e) => setFilterLimit(e.target.value)}>
              <option value="">Standard-Limit</option>
              <option value={3}>max. 3 / Sektion</option>
              <option value={5}>max. 5 / Sektion</option>
              <option value={8}>max. 8 / Sektion</option>
              <option value={15}>max. 15 / Sektion</option>
              <option value={0}>Alle gespeicherten</option>
            </select>
            <select aria-label="Lesestatus" value={filterStateSel} onChange={(e) => setFilterStateSel(e.target.value)}>
              <option value="">Alle (auch gelesen)</option>
              <option value="unread">Nur ungelesene</option>
              <option value="read">Nur gelesene</option>
              <option value="starred">Nur Sterne ★</option>
            </select>
            <select aria-label="Gespeicherte Ansicht" value={selectedView} onChange={(e) => setSelectedView(e.target.value)}>
              <option value="">Standardansicht</option>
              {viewsList.map((v) => <option key={v.id} value={v.name}>{v.name}</option>)}
            </select>
            <button className="primary" onClick={applyBriefingFilter}>Anwenden</button>
            <button className="ghost-btn" onClick={savePrefsFromFilter} title="Score/Limit als dauerhaften Standard speichern">
              Als Standard speichern
            </button>
          </div>
          <BriefingView
            data={latest}
            error={latestError}
            marketHistory={marketHistory}
            isRunning={isRunning}
            onRate={handleRate}
            onToggleStar={handleToggleStar}
            onMarkRead={handleMarkRead}
            onRefreshSection={handleRefreshSection}
            refreshableKeys={status?.modules ? Object.keys(status.modules) : undefined}
            itemStates={itemStates}
          />
          </>
        )}

        {tab === "alerts" && (
          <>
            <div className="card">
              <h2 className="section-head">🔔 Keyword-Alerts</h2>
              <p className="muted">
                Benachrichtigung (Telegram + Briefing), wenn ein Begriff in einer
                Quelle auftaucht. "*" = alle Quellen.
              </p>
              <div className="fb-form">
                <input
                  value={alertTerm}
                  aria-label="Suchbegriff für Alert"
                  placeholder="z. B. Zwangsversteigerung, Server…"
                  onChange={(e) => setAlertTerm(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && addAlert()}
                />
                <select aria-label="Quellen-Filter" value={alertSource} onChange={(e) => setAlertSource(e.target.value)}>
                  <option value="*">Alle</option>
                  <option value="local_news">Lokal</option>
                  <option value="zoll-auktion">Zoll</option>
                  <option value="google-news">News</option>
                  <option value="ebay">eBay</option>
                  <option value="github-trending">GitHub</option>
                  <option value="hackernews">HN</option>
                </select>
                <button className="primary" aria-label="Alert hinzufügen" onClick={addAlert}>＋</button>
              </div>
              {alerts.length > 0 ? (
                <div className="chips">
                  {alerts.map((a) => (
                    <span key={a.id} className="chip good">
                      🔍 {a.term} <small>({a.source_filter})</small>
                      <button className="chip-del" aria-label={`Alert ${a.term} löschen`} title="Alert löschen" onClick={() => removeAlert(a.id)}>✕</button>
                    </span>
                  ))}
                </div>
              ) : (
                <div className="muted">{alertsLoading ? "⏳ Lade …" : "Noch keine Alerts."}</div>
              )}
            </div>
            <div className="card">
              <h2 className="section-head">💰 Preis-Tracker (eBay)</h2>
              <p className="muted">Beobachtet eBay-Suchen. Unterschreitet der niedrigste
              Preis dein Limit → Alert. (Benötigt eBay-Token.)</p>
              <div className="fb-form">
                <input
                  value={watchQuery}
                  aria-label="eBay-Suchbegriff"
                  placeholder="z. B. homelab server"
                  onChange={(e) => setWatchQuery(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && addWatch()}
                />
                <input
                  type="number" min="0" step="any" value={watchThreshold} placeholder="Limit €"
                  aria-label="Preislimit in Euro (optional)"
                  style={{ maxWidth: 100 }}
                  onChange={(e) => setWatchThreshold(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && addWatch()}
                />
                <button className="primary" aria-label="Preis-Tracker hinzufügen" onClick={addWatch}>＋</button>
              </div>
              {watches.length > 0 ? (
                <div className="table-wrap">
                <table className="watch-table">
                  <thead><tr><th>Suche</th><th>Limit</th><th>Letzter</th><th>Titel</th><th></th></tr></thead>
                  <tbody>
                    {watches.map((w) => (
                      <tr key={w.id}>
                        <td>{w.query}</td>
                        <td>{w.threshold > 0 ? `${w.threshold} €` : "–"}</td>
                        <td>{w.last_price !== null ? (
                          <a href={w.last_url} target="_blank" rel="noreferrer">
                            {w.last_price.toFixed(2)} €
                          </a>
                        ) : "–"}</td>
                        <td className="muted">{w.last_title?.slice(0, 35) || "–"}</td>
                        <td><button className="chip-del" aria-label={`Preis-Tracker ${w.query} löschen`} title="Tracker löschen" onClick={() => removeWatch(w.id)}>✕</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                </div>
              ) : (
                <div className="muted">{alertsLoading ? "⏳ Lade …" : "Noch keine Watches."}</div>
              )}
            </div>
          </>
        )}

        {tab === "archive" && (
          <div className="archive">
            <div className="card">
              <h2 className="section-head">🗂️ Briefings</h2>
              {dates.length === 0 && <div className="muted">Noch keine gespeichert.</div>}
              <ul className="date-list">
                {dates.map((d) => (
                  <li key={d}>
                    <button className={selectedDate === d ? "active" : ""} onClick={() => openDate(d)}>
                      {d}
                    </button>
                  </li>
                ))}
              </ul>
              <div className="fb-form" style={{ marginTop: 12 }}>
                <input
                  value={archiveQuery} aria-label="Archiv durchsuchen"
                  placeholder="🔍 Archiv durchsuchen…"
                  onChange={(e) => setArchiveQuery(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && doSearch()}
                />
                <button className="ghost-btn" onClick={doSearch}>Suchen</button>
              </div>
              {searchResults !== null && (
                searchResults.length === 0 ? (
                  <div className="muted">Keine Treffer.</div>
                ) : (
                  <ul className="search-results">
                    {searchResults.map((r, i) => (
                      <li key={i}>
                        <button onClick={() => openDate(r.date)}>
                          {r.title} <small>{r.date} · {r.section_title}</small>
                        </button>
                      </li>
                    ))}
                  </ul>
                )
              )}
            </div>
            {selectedDate && (
              <div className="archive-detail">
                <div className="archive-head">
                  <h2>{selectedDate}</h2>
                  <span className="archive-actions">
                    <a className="mini-btn" href={api.exportUrl(selectedDate, "md")} download>⬇ MD</a>
                    <a className="mini-btn" href={api.exportUrl(selectedDate, "json")} download>JSON</a>
                    <a className="mini-btn" href={api.exportUrl(selectedDate, "html")} download>HTML</a>
                    <button className="icon-btn" title="Briefing löschen" aria-label="Briefing löschen" onClick={deleteSelectedBriefing}>🗑</button>
                  </span>
                </div>
                {archiveError ? (
                  <div className="card empty">⚠️ {archiveError}</div>
                ) : (
                  <BriefingView
                    data={selectedData} error={null} marketHistory={{}} isRunning={false}
                    onRate={handleRate} onToggleStar={handleToggleStar}
                    onMarkRead={handleMarkRead} itemStates={itemStates} refreshableKeys={status?.modules ? Object.keys(status.modules) : undefined}
                  />
                )}
              </div>
            )}
          </div>
        )}

        {tab === "status" && (
          <div className="card">
            <h2 className="section-head">📊 Status</h2>
            {status ? (
              <>
                <div className="kv">
                  <span>Laufzeiten</span>
                  <strong>{(status.run_times || []).join(" · ")}</strong>
                  <span>Region</span><strong>{status.region || "–"}</strong>
                  <span>Telegram</span>
                  <strong>{status.telegram_configured ? "✅" : "⚠️ nicht gesetzt"}</strong>
                  <span>KI-Provider</span>
                  <strong>
                    {status.llm
                      ? `${status.llm.provider}${status.llm[status.llm.provider] ? " ✅" : " ⚠️ Key fehlt"}`
                      : status.gemini_configured ? "gemini ✅" : "⚠️ nicht gesetzt"}
                  </strong>
                  <span>Letztes Briefing</span><strong>{status.latest_briefing ?? "–"}</strong>
                </div>
                <h3>Quellen</h3>
                <div className="chips">
                  {Object.entries(status.latest_sources || {}).map(([k, v]) => (
                    <span key={k} className={`chip ${v === "ok" ? "good" : String(v).includes("Treffer") ? "hot" : "bad"}`}>
                      {v === "ok" ? "✓" : v.includes("fehler") ? "✗" : "🔔"} {k}: {v}
                    </span>
                  ))}
                </div>
                <h3>Module</h3>
                <div className="chips">
                  {Object.entries(status.modules || {}).map(([k, on]) => (
                    <span key={k} className={`chip ${on ? "good" : "off"}`}>
                      {on ? "●" : "○"} {k}
                    </span>
                  ))}
                </div>
                {nextRuns.length > 0 && (
                  <>
                    <h3>Nächste Läufe</h3>
                    <div className="chips">
                      {nextRuns.map((d) => <span key={d} className="chip">🕐 {d.replace("T", " ").slice(0, 16)}</span>)}
                    </div>
                  </>
                )}
                {runsHistory.length > 0 && (
                  <>
                    <h3>Lauf-Historie</h3>
                    <ul className="search-results">
                      {runsHistory.map((r) => (
                        <li key={r.id}>
                          <span>{r.started_at || "?"} · {r.status}{r.section ? ` (${r.section})` : ""}{r.duration_s ? ` · ${r.duration_s}s` : ""}</span>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                {status.runner?.log && (
                  <>
                    <h3>Log</h3>
                    <pre className="log">{status.runner.log.split("\n").slice(-80).join("\n")}</pre>
                  </>
                )}
              </>
            ) : (
              <div className="muted">⏳ Lade …</div>
            )}
          </div>
        )}

        {tab === "settings" && (
          <>
            {llmInfo && (
              <div className="card">
                <h2 className="section-head">🤖 KI-Provider</h2>
                <div className="kv">
                  <span>Aktiver Provider</span>
                  <strong>{llmInfo.provider}</strong>
                  <span>Gemini</span>
                  <strong>{llmInfo.gemini ? "✅" : "–"}</strong>
                  <span>OpenRouter</span>
                  <strong>{llmInfo.openrouter ? "✅" : "–"}</strong>
                  <span>Ollama</span>
                  <strong>{llmInfo.ollama ? "✅" : "–"}</strong>
                  {llmInfo.openrouter_model && (
                    <>
                      <span>OpenRouter Modell</span>
                      <strong>{llmInfo.openrouter_model}</strong>
                    </>
                  )}
                  {llmInfo.ollama_model && (
                    <>
                      <span>Ollama Modell</span>
                      <strong>{llmInfo.ollama_model}</strong>
                    </>
                  )}
                </div>
                <p className="muted" style={{ marginTop: 10 }}>
                  Provider wechseln: <code>LLM_PROVIDER=gemini|openrouter|ollama</code> in
                  den Zugangsdaten unten setzen, speichern, dann Service neustarten.
                </p>
              </div>
            )}
            <div className="card">
              <h2 className="section-head">🎛️ Limits, Module &amp; Laufzeiten</h2>
              <p className="muted">
                Wirkt ohne config.yaml-Umbau (Overrides in der DB) und ab dem nächsten Lauf –
                kein Datei-Edit und kein Neustart nötig. Leer = Config-Standard.
              </p>
              <div className="settings-grid">
                <label>Items pro Sektion (Standard)
                  <input type="number" min="0" max="50" aria-label="Items pro Sektion (global)"
                    value={limitGlobal} onChange={(e) => setLimitGlobal(e.target.value)} />
                </label>
                <label>Gespeicherte Items pro Sektion
                  <input type="number" min="0" max="50" aria-label="Gespeicherte Items pro Sektion"
                    value={storedLimit} onChange={(e) => setStoredLimit(e.target.value)} />
                </label>
                <label className="wide">Laufzeiten (kommagetrennt, HH:MM)
                  <input aria-label="Laufzeiten" placeholder="09:00, 18:00"
                    value={runTimesText} onChange={(e) => setRunTimesText(e.target.value)} />
                </label>
              </div>
              <h3>Pro-Sektion-Limit · Modul · in Ansicht ausblenden</h3>
              <div className="limit-rows">
                {Object.keys(moduleToggles).map((k) => (
                  <div className="limit-row" key={k}>
                    <label className="toggle">
                      <input type="checkbox" checked={!!moduleToggles[k]}
                        onChange={(e) => setModuleToggles((m) => ({ ...m, [k]: e.target.checked }))} />
                      {k}
                    </label>
                    <input type="number" min="0" max="50" aria-label={`Limit für ${k}`}
                      placeholder="Standard"
                      value={sectionLimitsDraft[k] ?? ""}
                      onChange={(e) => setSectionLimitsDraft((d) => ({ ...d, [k]: e.target.value }))} />
                    <label className="toggle" title="Sektion in der Web-Ansicht ausblenden">
                      <input type="checkbox" checked={hiddenDraft.includes(k)}
                        onChange={(e) => setHiddenDraft((h) => e.target.checked ? [...h, k] : h.filter((x) => x !== k))} />
                      ausblenden
                    </label>
                  </div>
                ))}
              </div>
              <div className="btn-row">
                <button className="primary" disabled={busy} onClick={saveSettingsNew}>💾 Speichern</button>
                <button className="ghost-btn" onClick={resetSettingsOverrides}>Overrides zurücksetzen</button>
              </div>
            </div>
            <div className="card">
              <h2 className="section-head">🧠 Interessenprofil (KI-Kontext)</h2>
              <p className="muted">
                Wird bei jedem Lauf in den KI-Prompt gegeben und steuert, was als relevant gilt –
                hier direkt in der UI pflegbar (Datei <code>profile/context.md</code>).
              </p>
              <textarea aria-label="Interessenprofil" rows={8} value={profileText}
                onChange={(e) => setProfileText(e.target.value)} />
              <button className="primary" disabled={busy} onClick={saveProfileNew}>💾 Speichern</button>
            </div>
            <div className="card">
              <h2 className="section-head">🚫 Filter-Regeln (Block / Boost)</h2>
              <p className="muted">
                <b>Block</b> filtert Treffer vor der KI heraus, <b>Boost</b> gibt +15 Score.
                Quelle optional (z. B. <code>mydealz</code>, leer = alle).
                {configFilters.config_blocked?.length > 0 && <> Config-blockiert: {configFilters.config_blocked.join(", ")}.</>}
                {configFilters.config_boosted?.length > 0 && <> Config-Boost: {configFilters.config_boosted.join(", ")}.</>}
              </p>
              <div className="fb-form">
                <select aria-label="Regelart" value={ruleType} onChange={(e) => setRuleType(e.target.value)}>
                  <option value="block">🚫 Blockieren</option>
                  <option value="boost">⬆ Boosten</option>
                </select>
                <input value={ruleTerm} aria-label="Stichwort der Regel" placeholder="Stichwort…"
                  onChange={(e) => setRuleTerm(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && addRule()} />
                <input value={ruleSource} aria-label="Quelle der Regel (optional)" placeholder="Quelle (optional)" style={{ maxWidth: 150 }}
                  onChange={(e) => setRuleSource(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && addRule()} />
                <button className="primary" aria-label="Regel hinzufügen" onClick={addRule}>＋</button>
              </div>
              {filterRules.length > 0 ? (
                <div className="chips">
                  {filterRules.map((r) => (
                    <span key={r.id} className={`chip ${r.type === "boost" ? "good" : "bad"}`}>
                      {r.type === "boost" ? "⬆" : "🚫"} {r.term} <small>({r.source_filter})</small>
                      <button className="chip-del" aria-label={`Regel ${r.term} löschen`} title="Regel löschen" onClick={() => removeRule(r.id)}>✕</button>
                    </span>
                  ))}
                </div>
              ) : (
                <div className="muted">Noch keine DB-Regeln (Config-Listen oben gelten weiterhin).</div>
              )}
            </div>
            <div className="card">
              <h2 className="section-head">📑 Gespeicherte Ansichten</h2>
              <p className="muted">
                Speichert den aktuellen Haupt-Filter (Suche/Score/Limit/Status) unter einem Namen –
                im Briefing-Tab oben auswählbar.
              </p>
              <div className="fb-form">
                <input value={viewName} aria-label="Name der Ansicht" placeholder="Name der Ansicht…"
                  onChange={(e) => setViewName(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && saveViewFromFilter()} />
                <button className="primary" onClick={saveViewFromFilter}>💾 Ansicht speichern</button>
              </div>
              {viewsList.length > 0 ? (
                <div className="chips">
                  {viewsList.map((v) => (
                    <span key={v.id} className="chip good">
                      📑 {v.name}
                      <button className="chip-del" aria-label={`Ansicht ${v.name} löschen`} title="Ansicht löschen" onClick={() => removeView(v.id)}>✕</button>
                    </span>
                  ))}
                </div>
              ) : (
                <div className="muted">Noch keine Ansichten.</div>
              )}
            </div>
            <div className="card">
              <h2 className="section-head">⚙️ config.yaml</h2>
              <textarea aria-label="config.yaml Inhalt" value={configText} onChange={(e) => setConfigText(e.target.value)} rows={18} />
              <button className="primary" disabled={busy} onClick={saveConfig}>💾 Speichern</button>
            </div>
            <div className="card">
              <h2 className="section-head">🔑 Zugangsdaten (.env)</h2>
              <p className="muted">Gesetzte Werte erscheinen als ***. Erlaubt:
              TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, GEMINI_API_KEY, EBAY_BEARER_TOKEN,
              LLM_PROVIDER, OPENROUTER_API_KEY, OPENROUTER_MODEL, OLLAMA_BASE_URL,
              OLLAMA_MODEL, TANKERKOENIG_API_KEY.</p>
              <textarea aria-label="Zugangsdaten (.env) Inhalt" value={envText} onChange={(e) => setEnvText(e.target.value)} rows={6} />
              <p className="muted">Tipp: Ein geleerter Wert (<code>KEY=</code>) löscht den gespeicherten Schlüssel beim Speichern.</p>
              <button className="primary" disabled={busy} onClick={saveEnv}>💾 Speichern</button>
              <button className="ghost-btn" onClick={testNotify}>🧪 Telegram testen</button>
            </div>
            <div className="card">
              <h2 className="section-head">🧠 KI-Feedback</h2>
              <div className="fb-form">
                <select aria-label="Feedback-Art" value={fbKind} onChange={(e) => setFbKind(e.target.value)}>
                  <option value="positive">👍</option>
                  <option value="negative">👎</option>
                </select>
                <input value={fbText} aria-label="Feedback-Text" placeholder="Vorliebe/Ablehnung"
                  onChange={(e) => setFbText(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && saveFeedback()} />
                <button className="primary" aria-label="Feedback hinzufügen" onClick={saveFeedback}>＋</button>
              </div>
              {feedback.entries?.length ? (
                <div className="chips" style={{ marginTop: 8 }}>
                  {feedback.entries.map((e) => (
                    <span key={e.id} className={`chip ${e.kind === "positive" ? "good" : "off"}`}>
                      {e.kind === "positive" ? "+ " : "− "}{e.text}
                      <button className="chip-del" aria-label="Feedback löschen" title="Löschen" onClick={() => deleteFeedbackEntry(e.id)}>✕</button>
                    </span>
                  ))}
                </div>
              ) : (
                <div className="chips" style={{ marginTop: 8 }}>
                  {feedback.positive?.map((t, i) => <span key={i} className="chip good">+ {t}</span>)}
                  {feedback.negative?.map((t, i) => <span key={i} className="chip off">− {t}</span>)}
                </div>
              )}
            </div>
          </>
        )}
      </main>

      {toast && <div className={`toast ${toast.err ? "err" : ""}`}>{toast.msg}</div>}
    </div>
  );
}
