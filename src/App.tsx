import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import {
  ArrowRight,
  Check,
  ChevronDown,
  ClipboardList,
  Clock3,
  Construction,
  Gauge,
  LogIn,
  Map as MapIcon,
  MapPin,
  Menu,
  RefreshCw,
  Search,
  ShieldCheck,
  Signal,
  Users,
  X,
} from "lucide-react";
import { CircleMarker, MapContainer, TileLayer, Tooltip, useMap } from "react-leaflet";
import type { LatLngExpression } from "leaflet";

type ReportStatus = "Submitted" | "In Progress" | "Resolved";
type Report = {
  report_id: string;
  latitude: number;
  longitude: number;
  gps_accuracy: number;
  captured_at: string;
  uploaded_at: string;
  detection_confidence: number;
  detection_model: string;
  device_report_id: string;
  status: ReportStatus;
  created_at: string;
  updated_at: string;
  assigned_worker_id: string | null;
  resolution_image_url: string;
  resolution_latitude: number | null;
  resolution_longitude: number | null;
  resolution_gps_accuracy: number | null;
  resolved_at: string | null;
  resolution_distance_m: number | null;
  resolution_allowed_radius_m: number | null;
  image_url: string;
};
type Worker = { worker_id: string; email: string; name: string };
type Summary = { total: number; submitted: number; in_progress: number; resolved: number };
type Admin = { email: string };
type Page = "Overview" | "Pothole reports" | "Map";

const EMPTY_SUMMARY: Summary = { total: 0, submitted: 0, in_progress: 0, resolved: 0 };
const DEFAULT_CENTER: LatLngExpression = [20, 0];
const API_BASE = "/api";
type CitizenReport = {
  report_id: string;
  status: ReportStatus;
  submitted_at: string;
  resolved_at: string | null;
  resolution_image_available: boolean;
};

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: "same-origin",
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...init?.headers,
    },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string } | null;
    throw new Error(body?.detail ?? `Request failed (${response.status})`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

function ResolutionImage({ report, className = "" }: { report: Report; className?: string }) {
  const [imageUrl, setImageUrl] = useState("");
  const [error, setError] = useState(false);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    if (!report.resolution_image_url) return () => { active = false; };
    fetch(report.resolution_image_url, { credentials: "same-origin" })
      .then(async (response) => {
        if (!response.ok) throw new Error("Unable to load worker proof image");
        return response.blob();
      })
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setImageUrl(objectUrl);
      })
      .catch(() => { if (active) setError(true); });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [report.resolution_image_url]);

  if (error) return <div className={`photo-placeholder ${className}`}><Construction size={22} /><span>Worker proof unavailable</span></div>;
  if (!imageUrl) return <div className={`photo-placeholder ${className}`}><span className="image-spinner" />Loading proof photo…</div>;
  return <img className={className} src={imageUrl} alt={`Worker resolution proof for report ${report.report_id}`} />;
}

function formatTime(value: string): string {
  const withTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Asia/Kolkata",
  }).format(new Date(withTimezone));
}

function formatRelativeTime(value: string): string {
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 1000));
  if (seconds < 60) return "Just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} hr ago`;
  return `${Math.floor(seconds / 86400)} days ago`;
}

function ReportImage({ report, className = "" }: { report: Report; className?: string }) {
  const [imageUrl, setImageUrl] = useState("");
  const [error, setError] = useState(false);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    setImageUrl("");
    setError(false);
    fetch(report.image_url, { credentials: "same-origin" })
      .then(async (response) => {
        if (!response.ok) throw new Error("Unable to load stored image");
        return response.blob();
      })
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setImageUrl(objectUrl);
      })
      .catch(() => { if (active) setError(true); });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [report.image_url]);

  if (error) return <div className={`photo-placeholder ${className}`}><Construction size={22} /><span>Image unavailable</span></div>;
  if (!imageUrl) return <div className={`photo-placeholder ${className}`}><span className="image-spinner" />Loading photo…</div>;
  return <img className={className} src={imageUrl} alt={`Pothole report ${report.report_id}`} />;
}

function MapFocus({ report, reports }: { report: Report | null; reports: Report[] }) {
  const map = useMap();
  useEffect(() => {
    if (report) map.flyTo([report.latitude, report.longitude], 16, { duration: 0.6 });
    else if (reports.length === 1) map.setView([reports[0].latitude, reports[0].longitude], 14);
    else if (reports.length > 1) {
      map.fitBounds(reports.map((item) => [item.latitude, item.longitude] as [number, number]), { padding: [32, 32], maxZoom: 15 });
    }
  }, [map, report, reports]);
  return null;
}

function ReportsMap({ reports, selected, onSelect }: { reports: Report[]; selected: Report | null; onSelect: (report: Report) => void }) {
  const center: LatLngExpression = reports.length > 0
    ? [reports[0].latitude, reports[0].longitude]
    : DEFAULT_CENTER;
  return (
    <MapContainer center={center} zoom={reports.length ? 13 : 2} scrollWheelZoom className="map">
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <MapFocus report={selected} reports={reports} />
      {reports.map((report) => <CircleMarker
        key={report.report_id}
        center={[report.latitude, report.longitude]}
        radius={selected?.report_id === report.report_id ? 10 : 7}
        pathOptions={{
          color: "#fff",
          weight: 2,
          fillColor: report.status === "Resolved" ? "#31a876" : report.status === "In Progress" ? "#e4a14d" : "#df6655",
          fillOpacity: 0.95,
        }}
        eventHandlers={{ click: () => onSelect(report) }}
      ><Tooltip>{report.report_id} · {report.status}</Tooltip></CircleMarker>)}
    </MapContainer>
  );
}

function AdminApp() {
  const [admin, setAdmin] = useState<Admin | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [reports, setReports] = useState<Report[]>([]);
  const [workers, setWorkers] = useState<Worker[]>([]);
  const [summary, setSummary] = useState(EMPTY_SUMMARY);
  const [selected, setSelected] = useState<Report | null>(null);
  const [page, setPage] = useState<Page>("Overview");
  const [statusFilter, setStatusFilter] = useState("All reports");
  const [search, setSearch] = useState("");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");

  const notify = useCallback((message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(""), 3200);
  }, []);

  const loadData = useCallback(async (background = false) => {
    if (background) setRefreshing(true);
    else setLoading(true);
    setError("");
    try {
      const [reportData, summaryData, workerData] = await Promise.all([
        apiRequest<Report[]>("/reports"),
        apiRequest<Summary>("/admin/dashboard"),
        apiRequest<Worker[]>("/admin/workers"),
      ]);
      setReports(reportData);
      setSummary(summaryData);
      setWorkers(workerData);
      setSelected((previous) => previous ? reportData.find((report) => report.report_id === previous.report_id) ?? null : null);
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : "Unable to load reports";
      if (message.toLowerCase().includes("authentication") || message.toLowerCase().includes("session")) {
        setAdmin(null);
      } else {
        setError(message);
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    apiRequest<Admin>("/admin/auth/me")
      .then((identity) => { if (active) setAdmin(identity); })
      .catch(() => { if (active) setAdmin(null); })
      .finally(() => { if (active) setAuthChecked(true); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!admin) return;
    void loadData();
    const timer = window.setInterval(() => { void loadData(true); }, 15000);
    return () => window.clearInterval(timer);
  }, [admin, loadData]);

  const filtered = useMemo(() => reports.filter((report) => {
    const matchesStatus = statusFilter === "All reports" || report.status === statusFilter;
    const query = search.trim().toLowerCase();
    const matchesSearch = !query || report.report_id.toLowerCase().includes(query)
      || report.device_report_id.toLowerCase().includes(query)
      || `${report.latitude}, ${report.longitude}`.includes(query);
    return matchesStatus && matchesSearch;
  }), [reports, search, statusFilter]);

  const signIn = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const identity = await apiRequest<Admin>("/admin/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: loginEmail, password: loginPassword }),
      });
      setAdmin(identity);
      setLoginPassword("");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Sign-in failed");
    } finally {
      setLoading(false);
    }
  };

  const signOut = async () => {
    try {
      await apiRequest<void>("/admin/auth/logout", { method: "POST" });
    } catch {
      setError("Sign out could not reach the server. Your session cookie will expire automatically.");
    } finally {
      setAdmin(null);
      setReports([]);
      setSummary(EMPTY_SUMMARY);
      setSelected(null);
    }
  };

  const assignWorker = async (report: Report, workerId: string) => {
    setError("");
    try {
      const updated = await apiRequest<Report>(`/admin/reports/${report.report_id}/assignment`, {
        method: "PATCH",
        body: JSON.stringify({ worker_id: workerId }),
      });
      setReports((current) => current.map((item) => item.report_id === updated.report_id ? updated : item));
      setSelected(updated);
      const counts = await apiRequest<Summary>("/admin/dashboard");
      setSummary(counts);
      const worker = workers.find((item) => item.worker_id === workerId);
      notify(worker ? `${report.report_id} assigned to ${worker.name}.` : `${report.report_id} assigned.`);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Worker assignment failed");
    }
  };

  const updateStatus = async (report: Report, nextStatus: ReportStatus) => {
    setError("");
    try {
      const updated = await apiRequest<Report>(`/admin/reports/${report.report_id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      setReports((current) => current.map((item) => item.report_id === updated.report_id ? updated : item));
      setSelected(updated);
      const counts = await apiRequest<Summary>("/admin/dashboard");
      setSummary(counts);
      notify(`${report.report_id} updated to ${nextStatus}.`);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Status update failed");
    }
  };

  if (!authChecked) return <div className="auth-loading"><span className="image-spinner" />Checking admin session…</div>;

  if (!admin) return <div className="login-page">
    <section className="login-card">
      <a className="brand login-logo" href="#"><span className="brand-mark"><Signal size={19} strokeWidth={2.6} /></span><span>Civic<span className="brand-light">Pulse</span></span></a>
      <a className="citizen-access-card" href="/check">
        <span className="citizen-access-icon"><ClipboardList size={18} /></span>
        <span><strong>Track a submitted report</strong><small>Check its progress with your ticket number and receipt code. No login required.</small></span>
        <ArrowRight size={17} />
      </a>
      <div className="eyebrow"><span className="live-dot" /> PHASE 1 · ADMIN ACCESS</div>
      <h1>Welcome back</h1>
      <p className="login-subtitle">Sign in to review pothole reports from the CivicPulse mobile app.</p>
      <form className="login-form" onSubmit={(event) => void signIn(event)}>
        <label>Email address<input type="email" autoComplete="username" required value={loginEmail} onChange={(event) => setLoginEmail(event.target.value)} placeholder="admin@localbody.gov.in" /></label>
        <label>Password<input type="password" autoComplete="current-password" required value={loginPassword} onChange={(event) => setLoginPassword(event.target.value)} placeholder="Your password" /></label>
        {error && <div className="error-banner" role="alert">{error}</div>}
        <button className="primary-button login-submit" disabled={loading}>{loading ? "Signing in…" : "Sign in securely"} {!loading && <ArrowRight size={15} />}</button>
      </form>
      <div className="login-security"><ShieldCheck size={15} /><span>Protected admin access · Accounts are provisioned by your system administrator</span></div>
      <p className="login-citizen-link">Operator or worker? Sign in above to manage reports.</p>
    </section>
  </div>;

  return <div className="app-shell">
    <aside className={`sidebar ${mobileNavOpen ? "sidebar-open" : ""}`}>
      <a className="brand" href="#" aria-label="CivicPulse home"><span className="brand-mark"><Signal size={19} strokeWidth={2.6} /></span><span>Civic<span className="brand-light">Pulse</span></span></a>
      <div className="workspace-label">WORKSPACE</div>
      <div className="local-body"><span className="body-icon"><Construction size={17} /></span><span className="body-copy"><strong>Local body</strong><small>Admin console · Phase 1</small></span><ChevronDown size={15} className="muted" /></div>
      <div className="nav-section">POTHOLE OPERATIONS</div>
      <nav className="side-nav" aria-label="Main navigation">
        {([
          ["Overview", Gauge],
          ["Pothole reports", ClipboardList],
          ["Map", MapIcon],
        ] as const).map(([label, Icon]) => <button key={label} className={`nav-item ${page === label ? "active" : ""}`} onClick={() => { setPage(label); setMobileNavOpen(false); }}>
          <Icon size={18} /><span>{label}</span>{label === "Pothole reports" && summary.submitted > 0 && <span className="nav-count">{summary.submitted}</span>}
        </button>)}
      </nav>
      <div className="sidebar-bottom">
        <div className="help-card"><span className="help-icon"><ShieldCheck size={17} /></span><strong>Mobile API endpoint</strong><p>The replacement Flutter app uploads accepted camera captures here. Its API URL and mobile token must match this backend.</p><button onClick={() => void loadData(true)}>Refresh reports <RefreshCw size={12} /></button></div>
        <button className="profile" onClick={() => void signOut()}><span className="avatar">{admin.email.slice(0, 2).toUpperCase()}</span><span className="profile-copy"><strong>{admin.email}</strong><small>Administrator · Sign out</small></span><LogIn size={16} className="muted" /></button>
      </div>
    </aside>

    <main className="main">
      <header className="topbar">
        <button className="mobile-menu icon-button" aria-label="Open navigation" onClick={() => setMobileNavOpen(!mobileNavOpen)}><Menu size={20} /></button>
        <div className="breadcrumbs"><span>CivicPulse</span><span className="crumb-slash">/</span><strong>{page}</strong></div>
        <div className="top-actions"><span className="connection-pill"><span /> LIVE API</span><button className="icon-button refresh-button" aria-label="Refresh reports" onClick={() => void loadData(true)} disabled={refreshing}>{refreshing ? <span className="image-spinner" /> : <RefreshCw size={16} />}</button><button className="signed-in" onClick={() => void signOut()}>{admin.email}<ChevronDown size={14} /></button></div>
      </header>

      <div className="content">
        <section className="welcome-row">
          <div><div className="eyebrow"><span className="live-dot" /> POTHOLE REPORTS <span className="eyebrow-divider">·</span> PHASE 1</div><h1>{page === "Map" ? "Pothole locations" : page === "Pothole reports" ? "Report inbox" : "Good morning, operator"} <span className="wave">✳</span></h1><p className="welcome-sub">AI-verified road reports, submitted by the CivicPulse mobile application.</p></div>
          <button className="outline-button" disabled={refreshing} onClick={() => void loadData(true)}><RefreshCw size={14} /> {refreshing ? "Refreshing…" : "Refresh reports"}</button>
        </section>

        {error && <div className="error-banner page-error" role="alert"><span>{error}</span><button aria-label="Dismiss error" onClick={() => setError("")}><X size={15} /></button></div>}

        <section className="metrics" aria-label="Pothole report summary">
          <Metric icon={<ClipboardList size={17} />} label="Total reports" value={summary.total} accent="teal" />
          <Metric icon={<Clock3 size={17} />} label="Submitted" value={summary.submitted} accent="amber" />
          <Metric icon={<Construction size={17} />} label="In progress" value={summary.in_progress} accent="blue" />
          <Metric icon={<ShieldCheck size={17} />} label="Resolved" value={summary.resolved} accent="green" />
        </section>

        {(page === "Overview" || page === "Map") && <section className="map-card">
          <div className="card-heading map-heading"><div><div className="section-title"><MapPin size={17} /> Report locations <span className="live-label">SAVED GPS</span></div><p>Markers use the exact coordinates stored with each uploaded report.</p></div><span className="map-count-inline"><MapPin size={13} /> {filtered.length} reports</span></div>
          <div className="map-wrap"><ReportsMap reports={filtered} selected={selected} onSelect={setSelected} />
            {filtered.length === 0 && <div className="map-empty">{loading ? "Loading stored reports…" : "No reports with these filters yet."}</div>}
            <div className="map-overlay map-legend"><strong>Report status</strong><span><i className="dot critical" /> Submitted</span><span><i className="dot high" /> In progress</span><span><i className="dot resolved-dot" /> Resolved</span></div>
            <div className="map-overlay map-count"><MapPin size={14} /> {filtered.length} saved coordinates</div>
          </div>
          <div className="map-foot"><span><span className="map-foot-dot" /> Map tiles © OpenStreetMap</span><span>GPS supplied by reporting device</span></div>
        </section>}

        {page !== "Map" && <section className="tickets-card">
          <div className="ticket-header"><div><div className="section-title"><ClipboardList size={17} /> Pothole reports <span className="ticket-total">{filtered.length}</span></div><p>Original photos and GPS metadata received from the mobile app.</p></div>
            <div className="ticket-controls"><label className="search-box"><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search report ID" /></label><label className="filter-box"><Users size={14} /><select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} aria-label="Filter by status"><option>All reports</option><option>Submitted</option><option>In Progress</option><option>Resolved</option></select><ChevronDown size={13} /></label></div>
          </div>
          <div className="table-scroll"><table><thead><tr><th>PHOTO / REPORT ID</th><th>COORDINATES</th><th>GPS ACCURACY</th><th>AI CONFIDENCE</th><th>STATUS</th><th>UPLOADED</th><th /></tr></thead>
            <tbody>{filtered.map((report) => <tr key={report.report_id} onClick={() => setSelected(report)} className={selected?.report_id === report.report_id ? "row-selected" : ""}>
              <td className="photo-cell"><ReportImage report={report} className="table-photo" /><span><button className="ticket-id" onClick={(event) => { event.stopPropagation(); setSelected(report); }}>{report.report_id}</button><span className="ticket-name">Device · {report.device_report_id}</span></span></td>
              <td><span className="location-name">{report.latitude.toFixed(6)}, {report.longitude.toFixed(6)}</span><button className="map-coordinate-link" onClick={(event) => { event.stopPropagation(); setSelected(report); setPage("Map"); }}>Show on map</button></td>
              <td><span className="location-name">{report.gps_accuracy.toFixed(1)} m</span></td>
              <td><span className="confidence-value">{(report.detection_confidence * 100).toFixed(0)}%</span><span className="ward-name">{report.detection_model}</span></td>
              <td><StatusBadge status={report.status} /></td><td><span className="age-text">{formatRelativeTime(report.uploaded_at)}</span></td><td><button className="row-more" aria-label={`View report ${report.report_id}`} onClick={(event) => { event.stopPropagation(); setSelected(report); }}>•••</button></td>
            </tr>)}</tbody>
          </table>
          {!loading && filtered.length === 0 && <div className="empty-state"><ClipboardList size={21} /><strong>No pothole reports yet</strong><span>Reports uploaded by the connected mobile app will appear here.</span></div>}
          {loading && <div className="loading-state"><span className="image-spinner" />Loading reports from the backend…</div>}
          </div>
          <div className="table-footer"><span>Showing {filtered.length} of {reports.length} reports</span><span>Auto-refreshes every 15 seconds</span></div>
        </section>}

        <footer className="footer"><span>© 2026 CivicPulse <span className="footer-sep">·</span> Phase 1 operations</span><span><a href="/check">Citizen status check</a><a href="/docs" target="_blank" rel="noreferrer">API documentation <ArrowRight size={11} /></a><span>Admin access only</span></span></footer>
      </div>
    </main>

    {selected && <div className="drawer-backdrop" onClick={() => setSelected(null)}>
      <aside className="ticket-drawer report-drawer" onClick={(event) => event.stopPropagation()} aria-label="Report details">
        <div className="drawer-top"><span className="drawer-label">POTHOLE REPORT</span><button className="icon-button" aria-label="Close details" onClick={() => setSelected(null)}><X size={18} /></button></div>
        <div className="drawer-id">{selected.report_id}</div><h2>AI-verified pothole</h2><StatusBadge status={selected.status} />
        <ReportImage report={selected} className="detail-report-photo" />
        <div className="detail-section"><h3>Stored GPS location</h3><p><MapPin size={15} /> Exact device coordinates</p><div className="coords">{selected.latitude.toFixed(7)}, {selected.longitude.toFixed(7)}<button onClick={() => { void navigator.clipboard?.writeText(`${selected.latitude}, ${selected.longitude}`); notify("Coordinates copied."); }}>Copy</button></div></div>
        <div className="detail-grid">
          <div><small>GPS ACCURACY</small><strong>{selected.gps_accuracy.toFixed(1)} metres</strong></div>
          <div><small>DETECTION CONFIDENCE</small><strong>{(selected.detection_confidence * 100).toFixed(1)}%</strong></div>
          <div><small>DETECTION MODEL</small><strong>{selected.detection_model}</strong></div>
          <div><small>DEVICE REPORT ID</small><strong>{selected.device_report_id}</strong></div>
          <div><small>CAPTURED AT</small><strong>{formatTime(selected.captured_at)}</strong></div>
          <div><small>UPLOADED AT</small><strong>{formatTime(selected.uploaded_at)}</strong></div>
        </div>
        <div className="detail-section resolution-detail">
          <h3>Worker resolution evidence</h3>
          {selected.resolution_image_url ? <>
            <ResolutionImage report={selected} className="detail-resolution-photo" />
            <p><ShieldCheck size={15} /> Location-verified proof received</p>
            <div className="resolution-meta">
              <span><small>RESOLUTION GPS</small><strong>{selected.resolution_latitude?.toFixed(7)}, {selected.resolution_longitude?.toFixed(7)}</strong></span>
              <span><small>GPS ACCURACY</small><strong>{selected.resolution_gps_accuracy?.toFixed(1)} m</strong></span>
              <span><small>CAPTURED AT</small><strong>{selected.resolved_at ? formatTime(selected.resolved_at) : "Not recorded"}</strong></span>
              <span><small>REPORT-TO-FIX DISTANCE</small><strong>{selected.resolution_distance_m === null ? "Not recorded" : `${selected.resolution_distance_m.toFixed(1)} m`}</strong></span>
              <span><small>ALLOWED MATCH RADIUS</small><strong>{selected.resolution_allowed_radius_m === null ? "Not recorded" : `${selected.resolution_allowed_radius_m.toFixed(1)} m`}</strong></span>
            </div>
            {selected.resolution_distance_m !== null && selected.resolution_allowed_radius_m !== null && <div className={`location-match ${selected.resolution_distance_m <= selected.resolution_allowed_radius_m ? "match-ok" : "match-error"}`}>
              {selected.resolution_distance_m <= selected.resolution_allowed_radius_m ? "GPS match verified" : "GPS match outside allowed radius"}
            </div>}
          </> : <p>No worker proof has been submitted. Reports cannot be marked resolved until location-verified photo evidence is received.</p>}
        </div>
        <div className="drawer-actions">
          <label htmlFor="worker-select">Assign field worker</label>
          <select id="worker-select" value={selected.assigned_worker_id ?? ""} onChange={(event) => { if (event.target.value) void assignWorker(selected, event.target.value); }}>
            <option value="">Select a worker</option>
            {workers.map((worker) => <option key={worker.worker_id} value={worker.worker_id}>{worker.name} · {worker.email}</option>)}
          </select>
          <label htmlFor="status-select">Manage report status</label>
          <select id="status-select" value={selected.status} onChange={(event) => void updateStatus(selected, event.target.value as ReportStatus)}><option>Submitted</option><option>In Progress</option><option value="Resolved" disabled={!selected.resolution_image_url}>Resolved</option></select>
          {!selected.resolution_image_url && selected.status !== "Resolved" && <small className="status-help">A field worker must submit an on-site proof photo before resolution.</small>}
          <button className="primary-button" onClick={() => { setPage("Map"); setSelected(selected); }}>Locate report on map <MapPin size={15} /></button>
        </div>
      </aside>
    </div>}
    {toast && <div className="toast"><Check size={16} />{toast}</div>}
  </div>;
}

function Metric({ icon, label, value, accent }: { icon: ReactNode; label: string; value: number; accent: string }) {
  return <article className="metric-card"><div className="metric-top"><span className={`metric-icon ${accent}`}>{icon}</span><span className="metric-menu"><ArrowRight size={14} /></span></div><span className="metric-label">{label}</span><div className="metric-bottom"><strong>{value}</strong></div><span className="metric-note">From stored reports</span></article>;
}

function StatusBadge({ status }: { status: ReportStatus }) {
  const marker = status === "Submitted" ? "review" : status === "In Progress" ? "assigned" : "resolved";
  return <span className={`status-badge status-${marker}`}><i />{status}</span>;
}

function CitizenStatusPage() {
  const [reportId, setReportId] = useState("");
  const [receiptToken, setReceiptToken] = useState("");
  const [report, setReport] = useState<CitizenReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [proofUrl, setProofUrl] = useState("");
  const [proofError, setProofError] = useState(false);

  const checkReport = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setLoading(true);
    setError("");
    setReport(null);
    setProofUrl("");
    setProofError(false);
    try {
      const response = await fetch(`${API_BASE}/citizen/reports/${encodeURIComponent(reportId.trim())}`, {
        headers: { Authorization: `Bearer ${receiptToken.trim()}` },
        credentials: "omit",
        cache: "no-store",
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null) as { detail?: string } | null;
        throw new Error(body?.detail ?? "Unable to check this receipt.");
      }
      setReport(await response.json() as CitizenReport);
    } catch {
      setError("We couldn't verify that report and private receipt code. Check both values and try again.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!report?.resolution_image_available || !receiptToken.trim()) return;
    let active = true;
    let objectUrl: string | null = null;
    fetch(`${API_BASE}/citizen/reports/${encodeURIComponent(report.report_id)}/resolution-image`, {
      headers: { Authorization: `Bearer ${receiptToken.trim()}` },
      credentials: "omit",
      cache: "no-store",
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("Resolution photo unavailable");
        return response.blob();
      })
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setProofUrl(objectUrl);
      })
      .catch(() => { if (active) setProofError(true); });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [report, receiptToken]);

  return <main className="citizen-page">
    <header className="citizen-header">
      <a className="brand login-logo" href="/"><span className="brand-mark"><Signal size={19} strokeWidth={2.6} /></span><span>Civic<span className="brand-light">Pulse</span></span></a>
      <div className="citizen-header-actions">
        <span className="citizen-private"><ShieldCheck size={15} /> Private receipt access</span>
        <a className="citizen-login-link" href="/"><LogIn size={14} /> Back to login</a>
      </div>
    </header>
    <section className="citizen-card">
      <div className="eyebrow"><span className="live-dot" /> CITIZEN REPORT TRACKING</div>
      <h1>Check a report</h1>
      <p className="citizen-intro">Enter the ticket number and private receipt code shown after submission to view its latest status and, when available, the worker’s resolution photo.</p>
      <form className="citizen-form" onSubmit={(event) => void checkReport(event)}>
        <label>Ticket number<input required value={reportId} onChange={(event) => setReportId(event.target.value)} placeholder="Report ID from your receipt" autoComplete="off" /></label>
        <label>Private receipt code<input required type="password" value={receiptToken} onChange={(event) => setReceiptToken(event.target.value)} placeholder="64-character private code" autoComplete="off" /></label>
        {error && <div className="error-banner" role="alert">{error}</div>}
        <button className="primary-button" disabled={loading}>{loading ? "Checking securely…" : "Check report status"} <ArrowRight size={15} /></button>
      </form>
      {report && <section className="citizen-result" aria-live="polite">
        <div className="citizen-result-heading"><div><small>REPORT STATUS</small><h2>{report.status}</h2></div><StatusBadge status={report.status} /></div>
        <p>Submitted {formatTime(report.submitted_at)}</p>
        {report.status === "Resolved" && report.resolved_at && <p>Resolved {formatTime(report.resolved_at)}</p>}
        {report.status !== "Resolved" && <div className="citizen-progress"><Clock3 size={16} /> This report is being processed. Check again later for updates.</div>}
        {report.resolution_image_available && (proofUrl
          ? <img className="citizen-proof-photo" src={proofUrl} alt="Worker's resolution photo" />
          : proofError
            ? <div className="photo-placeholder">Resolution photo is temporarily unavailable.</div>
            : <div className="photo-placeholder"><span className="image-spinner" />Loading resolution photo…</div>)}
      </section>}
      <p className="citizen-security"><ShieldCheck size={15} /> Your receipt code only provides citizen status and proof-photo access. It does not grant operator or worker access. Keep it private.</p>
    </section>
    <footer className="citizen-footer">CivicPulse · Citizen report tracking</footer>
  </main>;
}

function App() {
  return window.location.pathname.replace(/\/+$/, "") === "/check"
    ? <CitizenStatusPage />
    : <AdminApp />;
}

export default App;
