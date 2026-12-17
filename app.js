const STORAGE_KEY = "oxford_radar_saved_v1";

const state = {
  events: [],
  hubs: [],
  health: null,
  generatedAt: null,
  filter: "all",
  view: "timeline",
  search: "",
  savedIds: new Set(loadSavedIds()),
  calYear: 2027,
  calMonth: 0, // 0 = Jan 2027
  selectedDay: null,
};

function loadSavedIds() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

function persistSavedIds() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify([...state.savedIds]));
  } catch {
    // Ignore storage quota errors in restricted browsing modes
  }
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function parseIsoDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

function todayUtcMidnight() {
  const now = new Date();
  return new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()));
}

function daysBetween(a, b) {
  return Math.round((b - a) / 86400000);
}

function formatDateParts(iso) {
  const dt = parseIsoDate(iso);
  const dow = dt.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" });
  const day = dt.toLocaleDateString("en-GB", { day: "2-digit", timeZone: "UTC" });
  const mon = dt.toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" });
  return { dow, day, mon };
}

function formatDateRange(startIso, endIso) {
  const start = parseIsoDate(startIso);
  const opts = { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" };
  if (!endIso || endIso === startIso) {
    return start.toLocaleDateString("en-GB", opts);
  }
  const end = parseIsoDate(endIso);
  return `${start.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })} – ${end.toLocaleDateString("en-GB", opts)}`;
}

function isNewEvent(ev) {
  if (!ev.first_seen_at) return false;
  const seenMs = Date.parse(ev.first_seen_at);
  if (Number.isNaN(seenMs)) return false;
  return Date.now() - seenMs < 48 * 3600 * 1000;
}

function categoryLabel(cat, kind) {
  if (kind === "milestone") return "Annual Milestone";
  if (cat === "tech") return "AI, Robotics & Eng";
  if (cat === "craft") return "Pottery & Craft";
  return "Art & Galleries";
}

function escapeIcsText(val) {
  return String(val ?? "")
    .replace(/\\/g, "\\\\")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,")
    .replace(/\n/g, "\\n");
}

function downloadIcsForEvents(events, filename) {
  const stamp = new Date().toISOString().replace(/[-:]/g, "").slice(0, 15) + "Z";
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Oxford Radar//Personal Plan//EN",
    "CALSCALE:GREGORIAN",
  ];

  for (const ev of events) {
    const startCompact = ev.start_date.replace(/-/g, "");
    const endDate = parseIsoDate(ev.end_date || ev.start_date);
    endDate.setUTCDate(endDate.getUTCDate() + 1);
    const endCompact = endDate.toISOString().slice(0, 10).replace(/-/g, "");
    const desc = `${ev.plan_tip || ""} | ${ev.cost_label || ""} | ${ev.travel_from_headington || ""} | ${ev.source_url || ""}`;

    lines.push(
      "BEGIN:VEVENT",
      `UID:${ev.id}@oxford-radar.local`,
      `DTSTAMP:${stamp}`,
      `DTSTART;VALUE=DATE:${startCompact}`,
      `DTEND;VALUE=DATE:${endCompact}`,
      `SUMMARY:${escapeIcsText(ev.title)}`,
      `LOCATION:${escapeIcsText(ev.venue || "Oxford")}`,
      `DESCRIPTION:${escapeIcsText(desc)}`,
      `URL:${ev.source_url || ""}`,
      "END:VEVENT"
    );
  }
  lines.push("END:VCALENDAR");

  const blob = new Blob([lines.join("\r\n") + "\r\n"], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function matchesFilters(ev) {
  if (state.filter === "free" && ev.cost_tier !== "free") return false;
  if (state.filter === "nearby" && !["headington", "east"].includes(ev.area)) return false;
  if (state.filter === "tech" && ev.category !== "tech") return false;
  if (state.filter === "creative" && !["craft", "art"].includes(ev.category)) return false;
  if (state.filter === "saved" && !state.savedIds.has(ev.id)) return false;

  if (state.search) {
    const haystack = `${ev.title} ${ev.venue} ${ev.plan_tip} ${ev.source_name} ${ev.travel_from_headington}`.toLowerCase();
    if (!haystack.includes(state.search)) return false;
  }
  return true;
}

function toggleSave(eventId) {
  if (state.savedIds.has(eventId)) {
    state.savedIds.delete(eventId);
  } else {
    state.savedIds.add(eventId);
  }
  persistSavedIds();
  renderAll();
}

function renderStats(filtered) {
  const freeCount = filtered.filter((e) => e.cost_tier === "free").length;
  const nearbyCount = filtered.filter((e) => ["headington", "east"].includes(e.area)).length;
  document.getElementById("statVisible").textContent = String(filtered.length);
  document.getElementById("statFree").textContent = String(freeCount);
  document.getElementById("statNearby").textContent = String(nearbyCount);
  document.getElementById("statPlanned").textContent = String(state.savedIds.size);
  document.getElementById("savedCountTop").textContent = String(state.savedIds.size);
  document.getElementById("savedCountPill").textContent = String(state.savedIds.size);
}

function renderMilestones() {
  const grid = document.getElementById("milestonesGrid");
  const milestones = state.events.filter((e) => e.kind === "milestone");
  const today = todayUtcMidnight();

  grid.innerHTML = milestones
    .map((ev) => {
      const diff = daysBetween(today, parseIsoDate(ev.start_date));
      const countdown = diff > 0 ? `In ${diff} days` : diff === 0 ? "Today" : "Ongoing / Passed";
      const isSaved = state.savedIds.has(ev.id);
      const tentative = ev.date_tentative ? " (TBC)" : "";
      return `
        <article class="milestone-card">
          <div>
            <div class="milestone-top">
              <span class="countdown-badge">${escapeHtml(countdown)}</span>
              <span class="milestone-date">${escapeHtml(formatDateRange(ev.start_date, ev.end_date))}${tentative}</span>
            </div>
            <h3>${escapeHtml(ev.title)}</h3>
            <p class="milestone-tip">${escapeHtml(ev.plan_tip)}</p>
          </div>
          <div class="action-row-inline">
            <button class="action-btn ${isSaved ? "saved" : ""}" data-save="${escapeHtml(ev.id)}" type="button">
              ${isSaved ? "★ Planned" : "☆ Plan to Go"}
            </button>
            <button class="action-btn" data-ics="${escapeHtml(ev.id)}" type="button">+ .ics</button>
            <a class="action-btn" href="${escapeHtml(ev.source_url)}" target="_blank" rel="noopener">Site ↗</a>
          </div>
        </article>
      `;
    })
    .join("");
}

function renderEventCard(ev) {
  const parts = formatDateParts(ev.start_date);
  const isSaved = state.savedIds.has(ev.id);
  const catClass = `cat-${escapeHtml(ev.category)}`;
  const kindClass = ev.kind === "milestone" ? "kind-milestone" : "";
  const catBadgeClass = ev.kind === "milestone" ? "badge-milestone" : `badge-${escapeHtml(ev.category)}`;
  const costBadgeClass = ev.cost_tier === "free" ? "badge-free" : "badge-paid";
  const newBadge = isNewEvent(ev) ? `<span class="badge badge-new">NEW</span>` : "";

  return `
    <article class="event-card ${catClass} ${kindClass}">
      <div class="date-box">
        <span class="dow">${escapeHtml(parts.dow)}</span>
        <span class="day">${escapeHtml(parts.day)}</span>
        <span class="mon">${escapeHtml(parts.mon)}</span>
      </div>

      <div>
        <div class="event-badges">
          <span class="badge ${catBadgeClass}">${escapeHtml(categoryLabel(ev.category, ev.kind))}</span>
          <span class="badge ${costBadgeClass}">${escapeHtml(ev.cost_label)}</span>
          ${newBadge}
          <span class="badge badge-source">${escapeHtml(ev.source_name)}</span>
        </div>
        <h3 class="event-title">${escapeHtml(ev.title)}</h3>
        <div class="event-meta">
          ⏰ ${escapeHtml(ev.time_label)} · 📍 ${escapeHtml(ev.venue)} · 🚲 ${escapeHtml(ev.travel_from_headington)}
        </div>
        <p class="event-tip">${escapeHtml(ev.plan_tip)}</p>
      </div>

      <div class="event-actions">
        <button class="action-btn ${isSaved ? "saved" : ""}" data-save="${escapeHtml(ev.id)}" type="button">
          ${isSaved ? "★ Planned" : "☆ Plan to Go"}
        </button>
        <div class="action-row-inline">
          <button class="action-btn" data-ics="${escapeHtml(ev.id)}" type="button">+ .ics</button>
          <a class="action-btn" href="${escapeHtml(ev.source_url)}" target="_blank" rel="noopener">Details ↗</a>
        </div>
      </div>
    </article>
  `;
}

function renderTimeline(filtered) {
  const container = document.getElementById("timelineView");
  if (!filtered.length) {
    container.innerHTML = `<div class="empty-state">No events match your current filter. Try switching back to <strong>Everything</strong> or clearing the search box.</div>`;
    return;
  }

  const today = todayUtcMidnight();
  const buckets = [
    { label: "Next 14 Days", items: [] },
    { label: "Weeks 3–6 (Plan Ahead)", items: [] },
    { label: "Months 2–4", items: [] },
    { label: "2027 Horizon & Major Milestones", items: [] },
  ];

  for (const ev of filtered) {
    const diff = daysBetween(today, parseIsoDate(ev.start_date));
    if (diff <= 14) buckets[0].items.push(ev);
    else if (diff <= 45) buckets[1].items.push(ev);
    else if (diff <= 120) buckets[2].items.push(ev);
    else buckets[3].items.push(ev);
  }

  container.innerHTML = buckets
    .filter((b) => b.items.length > 0)
    .map(
      (b) => `
      <div class="horizon-group">
        <h2 class="horizon-title">${escapeHtml(b.label)} <span class="horizon-count">${b.items.length}</span></h2>
        <div class="event-list">
          ${b.items.map(renderEventCard).join("")}
        </div>
      </div>
    `
    )
    .join("");
}

function renderCalendar(filtered) {
  const grid = document.getElementById("calGrid");
  const titleEl = document.getElementById("calMonthTitle");
  const detailEl = document.getElementById("calDayDetail");

  const monthStart = new Date(Date.UTC(state.calYear, state.calMonth, 1));
  titleEl.textContent = monthStart.toLocaleDateString("en-GB", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });

  const daysInMonth = new Date(Date.UTC(state.calYear, state.calMonth + 1, 0)).getUTCDate();
  const firstWeekday = (monthStart.getUTCDay() + 6) % 7; // Mon=0 .. Sun=6

  const byDay = new Map();
  for (const ev of filtered) {
    const startIso = ev.start_date;
    if (!byDay.has(startIso)) byDay.set(startIso, []);
    byDay.get(startIso).push(ev);
  }

  const cells = [];
  for (let i = 0; i < firstWeekday; i++) {
    cells.push(`<div class="cal-cell empty"></div>`);
  }

  for (let d = 1; d <= daysInMonth; d++) {
    const mm = String(state.calMonth + 1).padStart(2, "0");
    const dd = String(d).padStart(2, "0");
    const iso = `${state.calYear}-${mm}-${dd}`;
    const dayEvents = byDay.get(iso) || [];
    const isSelected = state.selectedDay === iso;

    const chips = dayEvents
      .slice(0, 3)
      .map((ev) => {
        const cls = ev.kind === "milestone" ? "badge-milestone" : `badge-${escapeHtml(ev.category)}`;
        return `<div class="cal-chip ${cls}" title="${escapeHtml(ev.title)}">${escapeHtml(ev.title)}</div>`;
      })
      .join("");
    const extra = dayEvents.length > 3 ? `<div class="cal-chip badge-source">+${dayEvents.length - 3} more</div>` : "";

    cells.push(`
      <div class="cal-cell ${isSelected ? "selected" : ""}" data-day="${iso}">
        <span class="cal-day-num">${d}</span>
        ${chips}${extra}
      </div>
    `);
  }

  grid.innerHTML = cells.join("");

  if (state.selectedDay) {
    const dayList = byDay.get(state.selectedDay) || [];
    detailEl.innerHTML = dayList.length
      ? `<h3>Events on ${escapeHtml(formatDateRange(state.selectedDay, state.selectedDay))}</h3><div class="event-list">${dayList.map(renderEventCard).join("")}</div>`
      : `<div class="empty-state">No matching events listed on ${escapeHtml(formatDateRange(state.selectedDay, state.selectedDay))}.</div>`;
  } else {
    detailEl.innerHTML = `<div class="empty-state">Click any date in the calendar above to inspect that day's events.</div>`;
  }
}

function renderHubs() {
  const grid = document.getElementById("hubsGrid");
  grid.innerHTML = state.hubs
    .map(
      (hub) => `
      <article class="hub-card">
        <div>
          <div class="event-badges">
            <span class="badge badge-${escapeHtml(hub.category)}">${escapeHtml(categoryLabel(hub.category, "curated"))}</span>
            <span class="badge badge-free">${escapeHtml(hub.cost_label)}</span>
          </div>
          <h3>${escapeHtml(hub.name)}</h3>
          <p>${escapeHtml(hub.why)}</p>
        </div>
        <a class="action-btn" href="${escapeHtml(hub.url)}" target="_blank" rel="noopener">Open Hub Page ↗</a>
      </article>
    `
    )
    .join("");
}

function renderHealth() {
  const pill = document.getElementById("refreshText");
  if (state.generatedAt) {
    const dt = new Date(state.generatedAt);
    pill.textContent = `Refreshed ${dt.toLocaleDateString("en-GB", { day: "numeric", month: "short" })} · ${dt.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
  }

  const grid = document.getElementById("healthGrid");
  if (!state.health || !Array.isArray(state.health.sources)) {
    grid.innerHTML = "";
    return;
  }

  grid.innerHTML = state.health.sources
    .map(
      (s) => `
      <div class="health-item">
        <strong>${escapeHtml(s.name)}</strong><br />
        Status: <code>${escapeHtml(s.status)}</code> · Live items: <strong>${s.fetched_count}</strong>
      </div>
    `
    )
    .join("");
}

function renderAll() {
  const filtered = state.events.filter(matchesFilters);
  renderStats(filtered);
  renderMilestones();
  renderTimeline(filtered);
  renderCalendar(filtered);
  renderHubs();
  renderHealth();

  document.getElementById("timelineView").classList.toggle("hidden", state.view !== "timeline");
  document.getElementById("calendarView").classList.toggle("hidden", state.view !== "calendar");
  document.getElementById("hubsView").classList.toggle("hidden", state.view !== "hubs");
}

function wireInteractions() {
  document.querySelectorAll(".pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".pill").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.filter = btn.dataset.filter;
      renderAll();
    });
  });

  document.querySelectorAll(".view-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".view-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.view = btn.dataset.view;
      renderAll();
    });
  });

  document.getElementById("searchInput").addEventListener("input", (e) => {
    state.search = e.target.value.trim().toLowerCase();
    renderAll();
  });

  document.getElementById("prevMonthBtn").addEventListener("click", () => {
    state.calMonth -= 1;
    if (state.calMonth < 0) {
      state.calMonth = 11;
      state.calYear -= 1;
    }
    state.selectedDay = null;
    renderAll();
  });

  document.getElementById("nextMonthBtn").addEventListener("click", () => {
    state.calMonth += 1;
    if (state.calMonth > 11) {
      state.calMonth = 0;
      state.calYear += 1;
    }
    state.selectedDay = null;
    renderAll();
  });

  document.getElementById("exportSavedBtn").addEventListener("click", () => {
    const saved = state.events.filter((e) => state.savedIds.has(e.id));
    if (!saved.length) {
      alert("Star one or more events with 'Plan to Go' first, then export your personal .ics calendar!");
      return;
    }
    downloadIcsForEvents(saved, "my-oxford-plan.ics");
  });

  document.body.addEventListener("click", (e) => {
    const saveBtn = e.target.closest("[data-save]");
    if (saveBtn) {
      toggleSave(saveBtn.dataset.save);
      return;
    }
    const icsBtn = e.target.closest("[data-ics]");
    if (icsBtn) {
      const ev = state.events.find((item) => item.id === icsBtn.dataset.ics);
      if (ev) downloadIcsForEvents([ev], `${ev.id}.ics`);
      return;
    }
    const calCell = e.target.closest(".cal-cell[data-day]");
    if (calCell) {
      state.selectedDay = calCell.dataset.day;
      renderAll();
    }
  });
}

async function init() {
  wireInteractions();
  try {
    const [eventsRes, healthRes] = await Promise.all([
      fetch("data/events.json", { cache: "no-store" }),
      fetch("data/feed-health.json", { cache: "no-store" }).catch(() => null),
    ]);
    const payload = await eventsRes.json();
    state.events = payload.events || [];
    state.hubs = payload.hub_watchlist || [];
    state.generatedAt = payload.generated_at || null;
    if (healthRes && healthRes.ok) {
      state.health = await healthRes.json();
    }

    // Default calendar to the first upcoming event month (e.g. Jan 2027)
    if (state.events.length) {
      const firstDate = parseIsoDate(state.events[0].start_date);
      state.calYear = firstDate.getUTCFullYear();
      state.calMonth = firstDate.getUTCMonth();
    }
  } catch (err) {
    document.getElementById("timelineView").innerHTML =
      `<div class="empty-state">Could not load <code>data/events.json</code>. If opening locally, serve this folder with <code>python -m http.server</code>.</div>`;
  }
  renderAll();
}

init();
