const STORAGE_KEY = "oxford_radar_saved_v1";

const MONTHS_2027 = [
  { idx: 0, short: "JAN", tag: "Move-in" },
  { idx: 1, short: "FEB", tag: "Hilary Talks" },
  { idx: 2, short: "MAR", tag: "Spring Craft" },
  { idx: 3, short: "APR", tag: "Walks & Art" },
  { idx: 4, short: "MAY", tag: "Artweeks" },
  { idx: 5, short: "JUN", tag: "Open Day 30" },
  { idx: 6, short: "JUL", tag: "Open Day 1" },
  { idx: 7, short: "AUG", tag: "Late Summer" },
  { idx: 8, short: "SEP", tag: "Open Doors" },
  { idx: 9, short: "OCT", tag: "IF Oxford" },
];

const CATEGORY_LABELS = {
  tech: "AI, Robotics & Eng",
  art: "Open Galleries & Art",
  craft: "Pottery & Libraries",
  walks: "Walks & Hikes",
  fitness: "Yoga, Running & Gym",
  social: "Cinema, Books & Social",
  milestone: "Annual Milestone",
};

const state = {
  events: [],
  hubs: [],
  health: null,
  credits: [],
  generatedAt: null,
  cat: "all",
  area: "all",
  slot: "all",
  freeOnly: false,
  monthFilter: null,
  view: "board",
  search: "",
  savedIds: new Set(loadSavedIds()),
  calYear: 2027,
  calMonth: 0,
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
    // Ignore storage restriction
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
  return {
    dow: dt.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" }),
    day: dt.toLocaleDateString("en-GB", { day: "2-digit", timeZone: "UTC" }),
    mon: dt.toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" }),
  };
}

function formatDateRange(startIso, endIso) {
  const start = parseIsoDate(startIso);
  const opts = { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" };
  if (!endIso || endIso === startIso) return start.toLocaleDateString("en-GB", opts);
  const end = parseIsoDate(endIso);
  return `${start.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })} – ${end.toLocaleDateString("en-GB", opts)}`;
}

function isNewEvent(ev) {
  if (!ev.first_seen_at) return false;
  const seenMs = Date.parse(ev.first_seen_at);
  return !Number.isNaN(seenMs) && Date.now() - seenMs < 48 * 3600 * 1000;
}

function categoryMeta(ev) {
  if (ev.kind === "milestone") return { label: CATEGORY_LABELS.milestone, cls: "milestone" };
  const cls = CATEGORY_LABELS[ev.category] ? ev.category : "art";
  return { label: CATEGORY_LABELS[cls], cls };
}

function shortTravelBadge(ev) {
  if (ev.area === "headington") return "🚶 In Headington";
  if (ev.area === "east") return "🚲 10m East Oxford";
  if (ev.area === "central") return "🚌 15m Central";
  if (ev.area === "west") return "🚌 25m Botley";
  return "🚌 Oxford City";
}

function truncateText(text, maxLen = 82) {
  const clean = String(text ?? "").trim();
  return clean.length <= maxLen ? clean : clean.slice(0, maxLen).trimEnd() + "…";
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
    "PRODID:-//Oxford Radar//Headington Editorial Planner//EN",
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
  if (state.cat === "saved") {
    if (!state.savedIds.has(ev.id)) return false;
  } else if (state.cat !== "all" && ev.category !== state.cat) {
    return false;
  }

  if (state.freeOnly && ev.cost_tier !== "free") return false;
  if (state.area !== "all" && ev.area !== state.area) return false;
  if (state.slot !== "all" && ev.time_slot !== state.slot) return false;
  if (state.monthFilter && !ev.start_date.startsWith(state.monthFilter)) return false;

  if (state.search) {
    const hay = `${ev.title} ${ev.venue} ${ev.plan_tip} ${ev.source_name}`.toLowerCase();
    if (!hay.includes(state.search)) return false;
  }
  return true;
}

function renderCategoryCounts() {
  const evs = state.events;
  document.getElementById("countAll").textContent = `${evs.length} events`;
  document.getElementById("countTech").textContent = `${evs.filter((e) => e.category === "tech").length} talks`;
  document.getElementById("countArt").textContent = `${evs.filter((e) => e.category === "art").length} shows`;
  document.getElementById("countCraft").textContent = `${evs.filter((e) => e.category === "craft").length} sessions`;
  document.getElementById("countWalks").textContent = `${evs.filter((e) => e.category === "walks").length} routes`;
  document.getElementById("countFitness").textContent = `${evs.filter((e) => e.category === "fitness").length} sessions`;
  document.getElementById("countSocial").textContent = `${evs.filter((e) => e.category === "social").length} meetups`;
  document.getElementById("countSaved").textContent = `${state.savedIds.size} saved`;
  document.getElementById("savedCountTop").textContent = String(state.savedIds.size);
}

function renderYearRibbon() {
  const ribbon = document.getElementById("yearRibbon");
  document.getElementById("clearMonthBtn").classList.toggle("hidden", !state.monthFilter);

  ribbon.innerHTML = MONTHS_2027.map((m) => {
    const ym = `2027-${String(m.idx + 1).padStart(2, "0")}`;
    const list = state.events.filter((e) => e.start_date.startsWith(ym));
    const isActive = state.monthFilter === ym;

    const dots = [];
    if (list.some((e) => e.category === "tech")) dots.push(`<span class="mdot mdot-tech"></span>`);
    if (list.some((e) => e.category === "art")) dots.push(`<span class="mdot mdot-art"></span>`);
    if (list.some((e) => e.category === "craft")) dots.push(`<span class="mdot mdot-craft"></span>`);
    if (list.some((e) => e.category === "walks")) dots.push(`<span class="mdot mdot-walks"></span>`);
    if (list.some((e) => e.category === "fitness")) dots.push(`<span class="mdot mdot-fitness"></span>`);
    if (list.some((e) => e.kind === "milestone")) dots.push(`<span class="mdot mdot-milestone"></span>`);

    return `
      <button class="month-pill ${isActive ? "active" : ""}" data-month="${ym}" type="button">
        <div class="month-pill-top"><span>${m.short}</span><span>${list.length}</span></div>
        <div class="month-dots">${dots.join("")}</div>
        <span class="month-tag">${escapeHtml(m.tag)}</span>
      </button>
    `;
  }).join("");
}

function renderMilestones() {
  const grid = document.getElementById("milestonesGrid");
  const today = todayUtcMidnight();
  const milestones = state.events.filter((e) => e.kind === "milestone");

  grid.innerHTML = milestones.map((ev) => {
    const diff = daysBetween(today, parseIsoDate(ev.start_date));
    const countdown = diff > 0 ? `In ${diff}d` : diff === 0 ? "Today" : "Passed";
    const isSaved = state.savedIds.has(ev.id);
    const img = ev.image || "assets/img/cat-milestone.jpg";
    return `
      <article class="milestone-tile">
        <div class="milestone-img-wrap">
          <img src="${escapeHtml(img)}" alt="${escapeHtml(ev.title)}" loading="lazy" />
          <span class="countdown-pill">${escapeHtml(countdown)}</span>
          <span class="milestone-date-label">${escapeHtml(formatDateRange(ev.start_date, ev.end_date))}${ev.date_tentative ? " (TBC)" : ""}</span>
        </div>
        <div class="milestone-body">
          <h3>${escapeHtml(ev.title)}</h3>
          <div class="tile-actions">
            <button class="mini-btn grow ${isSaved ? "saved" : ""}" data-save="${escapeHtml(ev.id)}" type="button">${isSaved ? "★ Planned" : "☆ Plan"}</button>
            <button class="mini-btn" data-open="${escapeHtml(ev.id)}" type="button">Info</button>
            <button class="mini-btn" data-ics="${escapeHtml(ev.id)}" type="button">+.ics</button>
          </div>
        </div>
      </article>
    `;
  }).join("");
}

function renderPosterCard(ev, idx = 0) {
  const parts = formatDateParts(ev.start_date);
  const meta = categoryMeta(ev);
  const isSaved = state.savedIds.has(ev.id);
  const img = ev.image || "assets/img/hero-oxford.jpg";
  const freeChip = ev.cost_tier === "free" ? `<span class="tag-chip tag-free">FREE</span>` : `<span class="tag-chip">${escapeHtml(ev.cost_label)}</span>`;
  const newChip = isNewEvent(ev) ? `<span class="tag-chip tag-new">NEW</span>` : "";
  const delay = Math.min(idx * 25, 220);

  return `
    <article class="poster-card" style="animation-delay:${delay}ms">
      <div class="poster-media">
        <img src="${escapeHtml(img)}" alt="${escapeHtml(ev.title)}" loading="lazy" />
        <div class="poster-media-scrim"></div>
        <div class="date-tearoff">
          <span class="mon">${escapeHtml(parts.mon)}</span>
          <span class="day">${escapeHtml(parts.day)}</span>
          <span class="dow">${escapeHtml(parts.dow)}</span>
        </div>
        <div class="media-top-right">
          ${newChip}
          ${freeChip}
        </div>
        <div class="media-bottom-cat">
          <span>${escapeHtml(meta.label)}</span>
        </div>
      </div>

      <div class="poster-body">
        <h3>${escapeHtml(ev.title)}</h3>
        <div class="visual-meta-pills">
          <span class="vpill">${escapeHtml(shortTravelBadge(ev))}</span>
          <span class="vpill">⏰ ${escapeHtml(truncateText(ev.time_label, 22))}</span>
        </div>
        <p class="poster-summary">${escapeHtml(truncateText(ev.plan_tip, 84))}</p>
      </div>

      <div class="poster-footer">
        <button class="mini-btn grow ${isSaved ? "saved" : ""}" data-save="${escapeHtml(ev.id)}" type="button">
          ${isSaved ? "★ Planned" : "☆ Plan to Go"}
        </button>
        <button class="mini-btn" data-open="${escapeHtml(ev.id)}" type="button">Details</button>
        <button class="mini-btn" data-ics="${escapeHtml(ev.id)}" type="button">+.ics</button>
      </div>
    </article>
  `;
}

function renderBoard(filtered) {
  const board = document.getElementById("boardView");
  if (!filtered.length) {
    board.innerHTML = `<div class="empty-state">No events match your current filters. Try clicking <strong>Everything</strong> or <strong>Any time</strong>.</div>`;
    return;
  }

  const today = todayUtcMidnight();
  const sections = [
    { title: "Coming Up Soon (Next 21 Days)", items: [] },
    { title: "Next 1–2 Months", items: [] },
    { title: "2027 Horizon & Annual Milestones", items: [] },
  ];

  for (const ev of filtered) {
    const diff = daysBetween(today, parseIsoDate(ev.start_date));
    if (diff <= 21) sections[0].items.push(ev);
    else if (diff <= 75) sections[1].items.push(ev);
    else sections[2].items.push(ev);
  }

  board.innerHTML = sections
    .filter((s) => s.items.length > 0)
    .map(
      (s) => `
      <section class="board-section">
        <div class="board-section-head">
          <h2>${escapeHtml(s.title)} <span class="count-pill">${s.items.length}</span></h2>
        </div>
        <div class="poster-grid">
          ${s.items.map((ev, i) => renderPosterCard(ev, i)).join("")}
        </div>
      </section>
    `
    )
    .join("");
}

function renderCalendar(filtered) {
  const grid = document.getElementById("calGrid");
  const titleEl = document.getElementById("calMonthTitle");
  const detailEl = document.getElementById("calDayDetail");

  const monthStart = new Date(Date.UTC(state.calYear, state.calMonth, 1));
  titleEl.textContent = monthStart.toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });

  const daysInMonth = new Date(Date.UTC(state.calYear, state.calMonth + 1, 0)).getUTCDate();
  const firstWeekday = (monthStart.getUTCDay() + 6) % 7;

  const byDay = new Map();
  for (const ev of filtered) {
    if (!byDay.has(ev.start_date)) byDay.set(ev.start_date, []);
    byDay.get(ev.start_date).push(ev);
  }

  const cells = [];
  for (let i = 0; i < firstWeekday; i++) cells.push(`<div class="cal-cell empty"></div>`);

  for (let d = 1; d <= daysInMonth; d++) {
    const iso = `${state.calYear}-${String(state.calMonth + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const list = byDay.get(iso) || [];
    const chips = list.slice(0, 3).map((ev) => {
      const cls = ev.kind === "milestone" ? "milestone" : ev.category;
      return `<div class="cal-chip chip-${escapeHtml(cls)}" title="${escapeHtml(ev.title)}">${escapeHtml(ev.title)}</div>`;
    }).join("");
    const more = list.length > 3 ? `<div class="cal-chip">+${list.length - 3} more</div>` : "";
    cells.push(`
      <div class="cal-cell ${state.selectedDay === iso ? "selected" : ""}" data-day="${iso}">
        <span class="cal-day-num">${d}</span>
        ${chips}${more}
      </div>
    `);
  }
  grid.innerHTML = cells.join("");

  if (state.selectedDay) {
    const dayEvents = byDay.get(state.selectedDay) || [];
    detailEl.innerHTML = dayEvents.length
      ? `<h3>${escapeHtml(formatDateRange(state.selectedDay, state.selectedDay))}</h3><div class="poster-grid">${dayEvents.map((ev, i) => renderPosterCard(ev, i)).join("")}</div>`
      : `<div class="empty-state">No matching events on ${escapeHtml(formatDateRange(state.selectedDay, state.selectedDay))}.</div>`;
  } else {
    detailEl.innerHTML = `<div class="empty-state">Select any day on the calendar above to preview its photo cards.</div>`;
  }
}

function renderHubs() {
  const grid = document.getElementById("hubsGrid");
  grid.innerHTML = state.hubs.map((hub) => {
    const img = hub.image || "assets/img/hero-oxford.jpg";
    const cls = CATEGORY_LABELS[hub.category] ? hub.category : "art";
    return `
      <article class="hub-card">
        <img src="${escapeHtml(img)}" alt="${escapeHtml(hub.name)}" loading="lazy" />
        <div class="hub-body">
          <span class="cal-chip chip-${escapeHtml(cls)}">${escapeHtml(hub.cost_label)}</span>
          <h3>${escapeHtml(hub.name)}</h3>
          <p>${escapeHtml(hub.why)}</p>
        </div>
        <div class="hub-foot">
          <a class="mini-btn" style="display:block;" href="${escapeHtml(hub.url)}" target="_blank" rel="noopener">Open Official Hub ↗</a>
        </div>
      </article>
    `;
  }).join("");
}

function renderHealth() {
  const pill = document.getElementById("refreshText");
  if (state.generatedAt) {
    const dt = new Date(state.generatedAt);
    pill.textContent = `Live · Updated ${dt.toLocaleDateString("en-GB", { day: "numeric", month: "short" })} ${dt.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
  }
  const grid = document.getElementById("healthGrid");
  if (state.health?.sources) {
    grid.innerHTML = state.health.sources.map((s) => `
      <div class="health-item">
        <strong>${escapeHtml(s.name)}</strong><br />
        <code>${escapeHtml(s.status)}</code> · Live items: <strong>${s.fetched_count}</strong>
      </div>
    `).join("");
  }

  const creditsEl = document.getElementById("creditsList");
  if (state.credits.length) {
    creditsEl.innerHTML = `<strong>Image Credits:</strong> ` + state.credits
      .map((c) => `<a href="${escapeHtml(c.source_page || "#")}" target="_blank" rel="noopener">${escapeHtml(c.title)}</a>`)
      .join(" · ");
  }
}

function openEventModal(eventId) {
  const ev = state.events.find((e) => e.id === eventId);
  if (!ev) return;
  const meta = categoryMeta(ev);
  const isSaved = state.savedIds.has(ev.id);
  const img = ev.image || "assets/img/hero-oxford.jpg";
  const modal = document.getElementById("eventModal");
  document.getElementById("modalBody").innerHTML = `
    <img class="modal-hero" src="${escapeHtml(img)}" alt="${escapeHtml(ev.title)}" style="margin:-20px -22px 16px;width:calc(100% + 44px);" />
    <button class="modal-close" id="closeModalBtn" type="button" aria-label="Close">✕</button>
    <span class="cal-chip chip-${escapeHtml(meta.cls)}">${escapeHtml(meta.label)}</span>
    <h2 style="margin-top:8px;">${escapeHtml(ev.title)}</h2>
    <p style="color:var(--ink-soft);margin:8px 0 14px;">
      📅 <strong>${escapeHtml(formatDateRange(ev.start_date, ev.end_date))}</strong> · ⏰ ${escapeHtml(ev.time_label)}<br />
      📍 ${escapeHtml(ev.venue)}<br />
      🚌 ${escapeHtml(ev.travel_from_headington)} · 💷 ${escapeHtml(ev.cost_label)}
    </p>
    <p style="background:rgba(19,64,116,0.06);padding:12px;border-radius:12px;border:1px solid var(--line);margin:0 0 16px;">
      <strong>Planning note:</strong> ${escapeHtml(ev.plan_tip)}
    </p>
    <div class="tile-actions">
      <button class="mini-btn grow ${isSaved ? "saved" : ""}" data-save="${escapeHtml(ev.id)}" type="button">${isSaved ? "★ Planned" : "☆ Plan to Go"}</button>
      <button class="mini-btn" data-ics="${escapeHtml(ev.id)}" type="button">Download .ics</button>
      <a class="mini-btn" href="${escapeHtml(ev.source_url)}" target="_blank" rel="noopener">Official Page ↗</a>
    </div>
  `;
  modal.showModal();
}

function renderAll() {
  const filtered = state.events.filter(matchesFilters);
  renderCategoryCounts();
  renderYearRibbon();
  renderMilestones();
  renderBoard(filtered);
  renderCalendar(filtered);
  renderHubs();
  renderHealth();

  document.getElementById("boardView").classList.toggle("hidden", state.view !== "board");
  document.getElementById("calendarView").classList.toggle("hidden", state.view !== "calendar");
  document.getElementById("hubsView").classList.toggle("hidden", state.view !== "hubs");
}

function wireInteractions() {
  document.querySelectorAll(".pcat").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".pcat").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.cat = btn.dataset.cat;
      renderAll();
    });
  });

  document.querySelectorAll(".zone-node").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".zone-node").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.area = btn.dataset.area;
      renderAll();
    });
  });

  document.querySelectorAll(".slot-pill[data-slot]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".slot-pill[data-slot]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.slot = btn.dataset.slot;
      renderAll();
    });
  });

  document.getElementById("freeToggleBtn").addEventListener("click", (e) => {
    state.freeOnly = !state.freeOnly;
    e.currentTarget.classList.toggle("active", state.freeOnly);
    renderAll();
  });

  document.querySelectorAll(".view-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".view-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.view = btn.dataset.view;
      renderAll();
    });
  });

  document.getElementById("clearMonthBtn").addEventListener("click", () => {
    state.monthFilter = null;
    renderAll();
  });

  document.getElementById("searchInput").addEventListener("input", (e) => {
    state.search = e.target.value.trim().toLowerCase();
    renderAll();
  });

  document.getElementById("prevMonthBtn").addEventListener("click", () => {
    state.calMonth -= 1;
    if (state.calMonth < 0) { state.calMonth = 11; state.calYear -= 1; }
    state.selectedDay = null;
    renderAll();
  });

  document.getElementById("nextMonthBtn").addEventListener("click", () => {
    state.calMonth += 1;
    if (state.calMonth > 11) { state.calMonth = 0; state.calYear += 1; }
    state.selectedDay = null;
    renderAll();
  });

  document.getElementById("exportSavedBtn").addEventListener("click", () => {
    const saved = state.events.filter((e) => state.savedIds.has(e.id));
    if (!saved.length) {
      alert("Tap '☆ Plan to Go' on any card first, then export your personal .ics calendar!");
      return;
    }
    downloadIcsForEvents(saved, "my-oxford-plan.ics");
  });

  document.body.addEventListener("click", (e) => {
    if (e.target.id === "closeModalBtn") {
      document.getElementById("eventModal").close();
      return;
    }
    const monthBtn = e.target.closest(".month-pill[data-month]");
    if (monthBtn) {
      const ym = monthBtn.dataset.month;
      state.monthFilter = state.monthFilter === ym ? null : ym;
      if (state.monthFilter) {
        const [y, m] = state.monthFilter.split("-").map(Number);
        state.calYear = y;
        state.calMonth = m - 1;
      }
      renderAll();
      return;
    }
    const saveBtn = e.target.closest("[data-save]");
    if (saveBtn) {
      const id = saveBtn.dataset.save;
      if (state.savedIds.has(id)) state.savedIds.delete(id);
      else state.savedIds.add(id);
      persistSavedIds();
      renderAll();
      if (document.getElementById("eventModal").open) openEventModal(id);
      return;
    }
    const openBtn = e.target.closest("[data-open]");
    if (openBtn) {
      openEventModal(openBtn.dataset.open);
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
    const [eventsRes, healthRes, creditsRes] = await Promise.all([
      fetch("data/events.json", { cache: "no-store" }),
      fetch("data/feed-health.json", { cache: "no-store" }).catch(() => null),
      fetch("assets/image-credits.json", { cache: "no-store" }).catch(() => null),
    ]);
    const payload = await eventsRes.json();
    state.events = payload.events || [];
    state.hubs = payload.hub_watchlist || [];
    state.generatedAt = payload.generated_at || null;
    if (healthRes && healthRes.ok) state.health = await healthRes.json();
    if (creditsRes && creditsRes.ok) state.credits = await creditsRes.json();

    if (state.events.length) {
      const firstDate = parseIsoDate(state.events[0].start_date);
      state.calYear = firstDate.getUTCFullYear();
      state.calMonth = firstDate.getUTCMonth();
    }
  } catch {
    document.getElementById("boardView").innerHTML =
      `<div class="empty-state">Could not load <code>data/events.json</code>. Serve this folder via HTTP (or visit the live GitHub Pages site).</div>`;
  }
  renderAll();
}

init();
