async function api(path, options = {}) {
  const response = await fetch(path, {
    method: options.method || "GET",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const data = await response.json();
  if (!response.ok || !data.ok) {
    throw new Error(data.error || `Request failed: ${response.status}`);
  }
  return data;
}

function $(id) {
  return document.getElementById(id);
}

function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

let toastTimer = null;
function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove("show"), 2400);
}

const phaseOrder = ["beginning", "intermediary", "advanced", "closed"];
let dashboard = {
  profile: {},
  jobs: [],
  due_jobs: [],
  discovery_feed: [],
  connection_jobs: [],
  apply_queue: [],
  agent_applied_jobs: [],
  applied_jobs: [],
  alerts: [],
  recent_activity: [],
  stats: {},
  candidate_cockpit: {},
  opportunity_lanes: {},
};
let selectedJobId = null;
let lastAlertSignature = "";
const quickTags = ["high priority", "waiting on reply", "good fit", "self-applied", "skip"];

function phaseClass(phase) {
  return `phase ${escapeHtml(phase || "beginning")}`;
}

function isoDatePlus(days) {
  const date = new Date();
  date.setDate(date.getDate() + days);
  return date.toISOString().slice(0, 10);
}

function renderStats(stats) {
  $("stats").innerHTML = [
    ["Tracked roles", stats.total_jobs || 0],
    ["Follow-ups due", stats.due_today || 0],
    ["New matches", stats.unread_feed || 0],
    ["Connection stage", stats.connection || 0],
    ["In play", (stats.intermediary || 0) + (stats.advanced || 0)],
    ["Interview track", stats.advanced || 0],
  ]
    .map(
      ([label, value]) => `
      <div class="propertyRow">
        <span class="propertyLabel">${escapeHtml(label)}</span>
        <span class="propertyValue">${escapeHtml(value)}</span>
      </div>
    `
    )
    .join("");
}

function humanizeBucket(bucket) {
  return {
    apply_now: "Apply now",
    tailor_next: "Tailor next",
    warm_network: "Warm network",
    active_process: "Active process",
    deprioritize: "Backlog",
  }[bucket || "deprioritize"];
}

function bucketClass(bucket) {
  return `decisionPill ${escapeHtml(`decision-${bucket || "deprioritize"}`)}`;
}

function jobDecisionSummary(job) {
  return (
    job.decision_reason ||
    job?.diagnostics?.summary ||
    classifyPriority(job, dashboard.profile || {}).reason ||
    "Needs a manual look."
  );
}

function renderMiniList(items, emptyLabel) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  return list.length
    ? `<ul class="bulletList compactList">${list.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`
    : `<div class="leadMeta">${escapeHtml(emptyLabel)}</div>`;
}

function renderCockpit(cockpit) {
  const counts = cockpit.counts || {};
  const completeness = cockpit.profile_completeness || {};
  const focus = cockpit.focus || {};
  $("candidateCockpit").innerHTML = `
    <article class="cockpitHero">
      <div class="cockpitMeta">
        <div class="sectionLabel">Candidate POV</div>
        <h3>${escapeHtml((dashboard.profile || {}).full_name || "Candidate operator")}</h3>
        <div class="leadMeta">${escapeHtml(cockpit.headline || "Build one trustworthy profile, then push the strongest roles with intent.")}</div>
        <div class="leadMeta">${escapeHtml(cockpit.next_best_action || "Review the top lane and open the strongest packet first.")}</div>
      </div>
      <div class="scoreHero">
        <div class="scoreValue">${escapeHtml(completeness.score || 0)}%</div>
        <div class="scoreLabel">Profile completeness</div>
        <div class="leadMeta">${escapeHtml((completeness.missing || []).length ? `Still thin on: ${(completeness.missing || []).join(", ")}` : "Profile looks ready for outbound and applications.")}</div>
      </div>
    </article>
    <div class="cockpitStats">
      ${[
        ["Apply now", counts.apply_now || 0],
        ["Tailor next", counts.tailor_next || 0],
        ["Warm network", counts.warm_network || 0],
        ["Active", counts.active_process || 0],
      ]
        .map(
          ([label, value]) => `
          <div class="cockpitStatCard">
            <div class="sectionLabel">${escapeHtml(label)}</div>
            <strong>${escapeHtml(value)}</strong>
          </div>
        `
        )
        .join("")}
    </div>
    <div class="cockpitFocus">
      <div class="packetCard">
        <div class="packetLabel">Target roles</div>
        ${renderMiniList(focus.roles || [], "No target roles loaded yet.")}
      </div>
      <div class="packetCard">
        <div class="packetLabel">Search setup</div>
        <div class="leadMeta">${escapeHtml([focus.location_pref, focus.work_modes].filter(Boolean).join(" • ") || "No search preferences saved yet.")}</div>
        <div class="leadMeta">${escapeHtml((focus.preferred_companies || []).length ? `Preferred companies: ${(focus.preferred_companies || []).join(", ")}` : "No preferred company list saved yet.")}</div>
      </div>
      <div class="packetCard">
        <div class="packetLabel">Role target sheet</div>
        <div class="leadMeta">${escapeHtml(
          `Web3 core ${(focus.target_sheet_counts || {}).web3_core || 0} • Adjacent ${(focus.target_sheet_counts || {}).adjacent || 0} • Trading ${(focus.target_sheet_counts || {}).trading_optional || 0}`
        )}</div>
      </div>
    </div>
  `;
}

function renderLaneCard(job) {
  return `
    <div class="laneCard">
      <div class="queueTop">
        <div>
          <strong>${escapeHtml(job.company)} - ${escapeHtml(job.title)}</strong>
          <div class="muted">${escapeHtml(job.location || "Remote")} • ${escapeHtml(job.source || "Tracked role")}</div>
        </div>
        <div class="leadActions">
          <span class="${bucketClass(job.readiness_bucket)}">${escapeHtml(humanizeBucket(job.readiness_bucket))}</span>
          <span class="fitPill">Fit ${escapeHtml(job.fit_score)}</span>
        </div>
      </div>
      <div class="priorityLine">${escapeHtml(jobDecisionSummary(job))}</div>
      <div class="leadMeta">${escapeHtml(job.recommended_action || job?.diagnostics?.action_label || "Open the packet for the next move.")}</div>
      ${Array.isArray(job.fit_signals) && job.fit_signals.length ? `<div class="inlineTags">${job.fit_signals.slice(0, 2).map((item) => `<span class="inlineTag">${escapeHtml(item)}</span>`).join("")}</div>` : ""}
      <div class="leadActions">
        <button class="miniButton accentButton" data-pack="${job.id}">Open packet</button>
        ${job.url ? `<a class="miniButton" href="${escapeHtml(job.url)}" target="_blank" rel="noopener noreferrer">Open role</a>` : ""}
      </div>
    </div>
  `;
}

function renderOpportunityLanes(lanes) {
  const config = [
    ["apply_now", "Apply now", "Strong enough to push today."],
    ["tailor_next", "Tailor next", "Good leads that need sharper framing first."],
    ["warm_network", "Warm network", "Roles where relationships can outperform cold forms."],
    ["active_process", "Active process", "Roles already in motion and worth protecting."],
  ];
  $("opportunityLanes").innerHTML = config
    .map(
      ([key, label, description]) => `
        <div class="laneColumn">
          <div class="priorityHeader">
            <div>
              <strong>${escapeHtml(label)}</strong>
              <div class="leadMeta">${escapeHtml(description)}</div>
            </div>
            <span class="muted">${escapeHtml((lanes?.[key] || []).length)}</span>
          </div>
          <div class="queueList singleLane">
            ${(lanes?.[key] || []).length ? (lanes?.[key] || []).map(renderLaneCard).join("") : `<div class="emptyState">Nothing here right now.</div>`}
          </div>
        </div>
      `
    )
    .join("");
}

function renderMemory(profile) {
  const summary = [
    profile.full_name || "Candidate profile missing",
    profile.headline || "",
    profile.location_pref || "",
    profile.target_roles || "",
  ]
    .filter(Boolean)
    .join(" • ");
  const links = [profile.linkedin_url, profile.twitter_url].filter(Boolean);
  const strengths = escapeHtml(profile.strengths || "No strengths saved.");
  const preferred = escapeHtml(profile.preferred_companies || "No preferred company notes saved.");
  const roles = escapeHtml(profile.target_roles || "No target roles saved.");
  const notes = escapeHtml(profile.notes || "No candidate notes saved.");
  const resumeText = escapeHtml(profile.resume_text || "No resume text loaded.");
  let roleTargets = null;
  try {
    roleTargets = profile.role_targets ? JSON.parse(profile.role_targets) : null;
  } catch (error) {
    roleTargets = null;
  }
  const renderTargetList = (items, emptyLabel) => {
    const list = Array.isArray(items) ? items.filter(Boolean) : [];
    return list.length
      ? `<ul class="bulletList">${list.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`
      : `<div class="leadMeta">${escapeHtml(emptyLabel)}</div>`;
  };
  $("memorySummary").innerHTML = `
    <div class="listItem">
      <strong>${escapeHtml(profile.full_name || "Candidate profile")}</strong>
      <div class="leadMeta">${escapeHtml(summary)}</div>
    </div>
    <details class="listItem collapsibleCard">
      <summary><strong>Links</strong></summary>
      <div class="leadDetail">
        <div class="leadMeta">${
          links.length
            ? links
                .map((link) => `<a href="${escapeHtml(link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(link)}</a>`)
                .join(" • ")
            : "No profile links saved."
        }</div>
      </div>
    </details>
    <details class="listItem collapsibleCard">
      <summary><strong>Target roles</strong></summary>
      <div class="leadDetail"><div class="leadMeta">${roles}</div></div>
    </details>
    <details class="listItem collapsibleCard">
      <summary><strong>Role targets (from sheet)</strong></summary>
      <div class="leadDetail">
        ${
          roleTargets
            ? `
          <div class="leadMeta">${
            roleTargets.source_url
              ? `<a href="${escapeHtml(roleTargets.source_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(roleTargets.source_url)}</a>`
              : ""
          }</div>
          <div class="packGrid">
            <div class="packetCard">
              <div class="packetLabel">Web3 core</div>
              ${renderTargetList(roleTargets.web3_core, "No Web3 core targets detected yet.")}
            </div>
            <div class="packetCard">
              <div class="packetLabel">Adjacent (AI/Web2)</div>
              ${renderTargetList(roleTargets.adjacent, "No adjacent targets detected yet.")}
            </div>
            <div class="packetCard fullSpan">
              <div class="packetLabel">Trading optional</div>
              ${renderTargetList(roleTargets.trading_optional, "No trading targets detected yet.")}
            </div>
          </div>
        `
            : `<div class="leadMeta">No role targets loaded yet.</div>`
        }
      </div>
    </details>
    <details class="listItem collapsibleCard">
      <summary><strong>Strengths</strong></summary>
      <div class="leadDetail"><div class="leadMeta">${strengths}</div></div>
    </details>
    <details class="listItem collapsibleCard">
      <summary><strong>Preferred companies</strong></summary>
      <div class="leadDetail"><div class="leadMeta">${preferred}</div></div>
    </details>
    <details class="listItem collapsibleCard">
      <summary><strong>Candidate notes</strong></summary>
      <div class="leadDetail"><div class="leadMeta">${notes}</div></div>
    </details>
    <details class="listItem collapsibleCard">
      <summary><strong>Resume text</strong></summary>
      <div class="leadDetail"><div class="leadMeta">${resumeText}</div></div>
    </details>
    <details class="listItem collapsibleCard">
      <summary><strong>Packet logic</strong></summary>
      <div class="leadDetail"><div class="leadMeta">Resume-backed metrics and lore are used to tailor application answers automatically.</div></div>
    </details>
  `;
}

function renderAlerts(alerts) {
  $("alertsList").innerHTML = alerts.length
    ? alerts
        .map(
          (alert) => `
        <div class="listItem ${escapeHtml(`alert-${alert.level || "low"}`)}">
          <strong>${escapeHtml(alert.title)}</strong>
          <div class="leadMeta">${escapeHtml(alert.detail || "")}</div>
        </div>
      `
        )
        .join("")
    : `<div class="muted">No urgent blockers right now. Keep pushing the queue.</div>`;
}

function formatDiscoveryTime(value) {
  if (!value) return "Just now";
  try {
    return new Date(value).toLocaleString();
  } catch (error) {
    return value;
  }
}

function notesPreview(job) {
  const parts = [];
  if (job.notes) parts.push(job.notes);
  if (job.description) parts.push(job.description);
  const joined = parts.join(" ").trim();
  return joined ? `${joined.slice(0, 220)}${joined.length > 220 ? "..." : ""}` : "No notes yet.";
}

function parseTags(value) {
  return String(value || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function hasTag(job, tag) {
  return parseTags(job.tags)
    .map((item) => item.toLowerCase())
    .includes(String(tag || "").toLowerCase());
}

function classifyPriority(job, profile = {}) {
  if (job.readiness_bucket) {
    const bucketMap = {
      apply_now: "high",
      tailor_next: "review",
      warm_network: "review",
      active_process: "high",
      deprioritize: "low",
    };
    return {
      bucket: bucketMap[job.readiness_bucket] || "review",
      reason: job.decision_reason || job.recommended_action || humanizeBucket(job.readiness_bucket),
    };
  }
  const tags = new Set(parseTags(job.tags).map((item) => item.toLowerCase()));
  const source = String(job.source || "");
  if (tags.has("skip")) {
    return { bucket: "low", reason: "Manually marked as skip." };
  }
  if (tags.has("high priority")) {
    return { bucket: "high", reason: "Manually marked as high priority." };
  }

  const title = String(job.title || "").toLowerCase();
  const location = String(job.location || "").toLowerCase();
  const description = String(job.description || "").toLowerCase();
  const text = `${title} ${location} ${description}`;
  const titleMatches = [
    "growth",
    "community",
    "content",
    "partnership",
    "business development",
    "bd",
    "product marketing",
    "social",
    "ecosystem",
    "marketing",
  ].filter((term) => title.includes(term));
  const backgroundMatches = [
    "defi",
    "trading",
    "research",
    "product",
    "analytics",
    "content",
    "community",
    "marketing",
    "partnership",
  ].filter((term) => text.includes(term));
  const titleBlockers = [
    "account executive",
    "account manager",
    "sales",
    "ambassador",
    "intern",
  ].filter((term) => title.includes(term));
  const geoSignals = [
    "vietnam",
    "brazil",
    "uae",
    "mena",
    "new york",
    "seattle",
    "united states",
    "mexico",
    "singapore",
  ].filter((term) => location.includes(term) || title.includes(term));
  const remoteSignals = ["remote", "work from home", "anywhere", "global", "worldwide"].filter(
    (term) => location.includes(term) || title.includes(term)
  );

  if (titleBlockers.length) {
    return { bucket: "low", reason: `Lower-fit title: ${titleBlockers[0]}.` };
  }
  if (tags.has("good fit")) {
    return { bucket: "high", reason: "Manually marked as good fit." };
  }
  if (source === "Target Sheet") {
    return { bucket: "review", reason: "Curated from your target sheet for direct follow-through." };
  }
  if (titleMatches.length >= 2 && !geoSignals.length) {
    return { bucket: "high", reason: `Strong role match: ${titleMatches.slice(0, 2).join(", ")}.` };
  }
  if (titleMatches.length && backgroundMatches.length >= 2 && !geoSignals.length) {
    return { bucket: "high", reason: `Strong fit across role and background: ${titleMatches[0]}, ${backgroundMatches[0]}.` };
  }
  if (titleMatches.length && geoSignals.length) {
    return { bucket: "review", reason: `Good fit, but location may be restrictive: ${geoSignals[0]}.` };
  }
  if (titleMatches.length) {
    return { bucket: "review", reason: `Relevant role match: ${titleMatches[0]}.` };
  }
  if (backgroundMatches.length >= 2) {
    return { bucket: "review", reason: `Worth a look: ${backgroundMatches.slice(0, 2).join(", ")}.` };
  }
  if (geoSignals.length && !remoteSignals.length) {
    return { bucket: "low", reason: `Likely geography mismatch: ${geoSignals[0]}.` };
  }
  return { bucket: "low", reason: "Lower relevance against current target roles." };
}

function renderTagRow(job) {
  const active = new Set(parseTags(job.tags));
  return `
    <div class="tagRow">
      ${quickTags
        .map(
          (tag) =>
            `<button class="tagPill ${active.has(tag) ? "tagPillActive" : ""}" data-tag="${escapeHtml(tag)}" data-job="${job.id}">${escapeHtml(tag)}</button>`
        )
        .join("")}
    </div>
  `;
}

async function markAgentApplied(jobId) {
  try {
    await api("/api/jobs/agent-apply", {
      method: "POST",
      body: { job_id: jobId, note: "Moved into the agent-managed application queue." },
    });
    await refreshDashboard();
    await loadApplicationPack(jobId);
    toast("Moved to agent-managed applications");
  } catch (error) {
    toast(error.message);
  }
}

async function updateJobStage(jobId, stage, activityNote = "") {
  const job = (dashboard.jobs || []).find((item) => item.id === jobId);
  if (!job) {
    toast("Job not found in dashboard");
    return;
  }
  const payload = { ...job, stage, activity_note: activityNote };
  if (stage === "connection") {
    if (!payload.last_contact_date) {
      payload.last_contact_date = new Date().toISOString().slice(0, 10);
    }
    if (!payload.next_action_date) {
      payload.next_action_date = isoDatePlus(3);
    }
  }
  if (stage === "applied") {
    if (!payload.applied_at) {
      payload.applied_at = new Date().toISOString().slice(0, 10);
    }
    if (!payload.next_action_date) {
      payload.next_action_date = isoDatePlus(5);
    }
  }
  if (stage === "follow_up" && !payload.next_action_date) {
    payload.next_action_date = isoDatePlus(3);
  }
  if (stage === "response") {
    payload.next_action_date = isoDatePlus(2);
  }
  if (stage === "interview") {
    payload.next_action_date = isoDatePlus(1);
  }
  try {
    await api("/api/jobs/save", { method: "POST", body: payload });
    await refreshDashboard();
    await loadApplicationPack(jobId);
    toast(`Updated to ${stage.replaceAll("_", " ")}`);
  } catch (error) {
    toast(error.message);
  }
}

async function toggleJobTag(jobId, tag) {
  const job = (dashboard.jobs || []).find((item) => item.id === jobId);
  if (!job) return;
  const tags = new Set(parseTags(job.tags));
  if (tags.has(tag)) {
    tags.delete(tag);
  } else {
    tags.add(tag);
  }
  const payload = { ...job, tags: Array.from(tags).join(", ") };
  try {
    await api("/api/jobs/save", { method: "POST", body: payload });
    await refreshDashboard();
    await loadApplicationPack(jobId);
    toast(`Updated tag: ${tag}`);
  } catch (error) {
    toast(error.message);
  }
}

async function markDiscoverySeen(jobId, options = {}) {
  try {
    await api("/api/feed/seen", { method: "POST", body: { job_id: jobId } });
    if (!options.silent) {
      toast("Marked as seen");
    }
  } catch (error) {
    if (!options.silent) {
      toast(error.message);
    }
    throw error;
  }
}

function renderDiscoveryCard(item) {
  const unseen = !item.seen_at;
  const statusBadge = unseen
    ? `<span class="discoveryBadge discoveryUnread">New</span>`
    : `<span class="discoveryBadge">Seen</span>`;
  const stageLabel = String(item.stage || "sourced").replaceAll("_", " ");
  const tags = parseTags(item.tags);
  const decisionBadge = item.readiness_bucket
    ? `<span class="${bucketClass(item.readiness_bucket)}">${escapeHtml(humanizeBucket(item.readiness_bucket))}</span>`
    : "";
  return `
    <details class="listItem queueItem discoveryCard">
      <summary class="leadSummary">
        <div class="queueTop">
          <div>
            <strong>${escapeHtml(item.company)} - ${escapeHtml(item.title)}</strong>
            <div class="muted">${escapeHtml(item.location || "Remote")} • ${escapeHtml(item.feed_source || item.source || "CryptoJobsList")}</div>
          </div>
          <div class="leadActions">
            ${statusBadge}
            ${decisionBadge}
            <span class="${phaseClass(item.phase)}">${escapeHtml(stageLabel)}</span>
            <span class="fitPill">Fit ${escapeHtml(item.fit_score)}</span>
          </div>
        </div>
        ${tags.length ? `<div class="inlineTags">${tags.map((tag) => `<span class="inlineTag">${escapeHtml(tag)}</span>`).join("")}</div>` : ""}
        <div class="priorityLine">${escapeHtml(item.decision_reason || item.reason || "Matches your current profile.")}</div>
        <div class="leadMeta">${escapeHtml(unseen ? `Discovered ${formatDiscoveryTime(item.discovered_at)}` : `Seen ${formatDiscoveryTime(item.seen_at)}`)}</div>
      </summary>
      <div class="leadDetail">
        <div class="leadMeta">${escapeHtml(notesPreview(item))}</div>
        <div class="leadActions">
          <button class="miniButton accentButton" data-feed-pack="${item.id}">Open packet</button>
          ${unseen ? `<button class="miniButton" data-feed-seen="${item.id}">Mark seen</button>` : ""}
          ${item.url ? `<a class="miniButton" href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">Open role</a>` : ""}
        </div>
      </div>
    </details>
  `;
}

function renderDiscoveryFeed(items) {
  if (!items.length) {
    $("discoveryFeed").innerHTML = `<div class="muted">No discovery leads need review right now.</div>`;
    return;
  }
  const unread = items.filter((item) => !item.seen_at);
  const seen = items.filter((item) => item.seen_at);
  const groups = [
    {
      label: "New leads",
      count: unread.length,
      items: unread,
      empty: "No unread leads right now.",
    },
    {
      label: "Seen recently",
      count: seen.length,
      items: seen,
      empty: "Nothing in the seen queue yet.",
    },
  ].filter((group) => group.count);

  $("discoveryFeed").innerHTML = groups
    .map(
      (group) => `
        <div class="priorityGroup">
          <div class="priorityHeader">
            <strong>${escapeHtml(group.label)}</strong>
            <span class="muted">${escapeHtml(group.count)}</span>
          </div>
          <div class="queueList groupedQueue">
            ${group.items.length ? group.items.map(renderDiscoveryCard).join("") : `<div class="emptyState">${escapeHtml(group.empty)}</div>`}
          </div>
        </div>
      `
    )
    .join("");
}

function renderConnectionCard(job) {
  const tags = parseTags(job.tags);
  return `
    <details class="listItem queueItem appliedCard">
      <summary class="leadSummary">
        <div class="queueTop">
          <div>
            <strong>${escapeHtml(job.company)} - ${escapeHtml(job.title)}</strong>
            <div class="muted">${escapeHtml(job.location || "Remote")} • ${escapeHtml(job.source || "Tracked lead")}</div>
          </div>
          <div class="leadActions">
            ${job.readiness_bucket ? `<span class="${bucketClass(job.readiness_bucket)}">${escapeHtml(humanizeBucket(job.readiness_bucket))}</span>` : ""}
            <span class="${phaseClass(job.phase)}">connection</span>
            <span class="fitPill">Fit ${escapeHtml(job.fit_score)}</span>
          </div>
        </div>
        ${tags.length ? `<div class="inlineTags">${tags.map((tag) => `<span class="inlineTag">${escapeHtml(tag)}</span>`).join("")}</div>` : ""}
        <div class="priorityLine">${escapeHtml(jobDecisionSummary(job))}</div>
        <div class="leadMeta">${escapeHtml(job.next_action_date ? `Reconnect by ${job.next_action_date}` : "No follow-up date set")}</div>
      </summary>
      <div class="leadDetail">
        <div class="leadMeta">${escapeHtml(notesPreview(job))}</div>
        <div class="leadMeta">${escapeHtml(job.last_contact_date ? `Last touchpoint ${job.last_contact_date}` : "Last contact date missing")}</div>
        <div class="leadActions">
          <button type="button" class="miniButton accentButton" data-pack="${job.id}">Open packet</button>
          ${job.url ? `<a class="miniButton" href="${escapeHtml(job.url)}" target="_blank" rel="noopener noreferrer">Open role</a>` : ""}
        </div>
      </div>
    </details>
  `;
}

function renderConnectionList(jobs) {
  $("connectionList").innerHTML = jobs.length
    ? jobs.map(renderConnectionCard).join("")
    : `<div class="muted">No active connection-stage roles right now.</div>`;
}

function queueCard(job) {
  const nextAction = job.next_action_date ? `Next action ${escapeHtml(job.next_action_date)}` : "Needs application packet";
  const tags = parseTags(job.tags);
  const priority = classifyPriority(job, dashboard.profile || {});
  return `
    <div class="listItem queueItem">
      <div class="queueTop">
        <div>
          <strong>${escapeHtml(job.company)} - ${escapeHtml(job.title)}</strong>
          <div class="muted">${escapeHtml(job.location || "Remote")} • ${escapeHtml(job.source || "Source unknown")}</div>
        </div>
        <div class="leadActions">
          ${job.readiness_bucket ? `<span class="${bucketClass(job.readiness_bucket)}">${escapeHtml(humanizeBucket(job.readiness_bucket))}</span>` : ""}
          <span class="fitPill">Fit ${escapeHtml(job.fit_score)}</span>
        </div>
      </div>
      ${tags.length ? `<div class="inlineTags">${tags.map((tag) => `<span class="inlineTag">${escapeHtml(tag)}</span>`).join("")}</div>` : ""}
      <div class="priorityLine">${escapeHtml(jobDecisionSummary(job) || priority.reason)}</div>
      <div class="leadMeta">${escapeHtml(nextAction)}</div>
      <div class="leadActions">
        <button class="miniButton accentButton" data-pack="${job.id}">Open packet</button>
        ${
          ["sourced", "shortlisted"].includes(job.stage)
            ? `<button class="miniButton" data-agent-apply="${job.id}">Mark applied</button>`
            : ""
        }
        ${job.url ? `<a class="miniButton" href="${escapeHtml(job.url)}" target="_blank" rel="noopener noreferrer">Open role</a>` : ""}
      </div>
    </div>
  `;
}

function renderApplyQueue(jobs) {
  if (!jobs.length) {
    $("applyQueue").innerHTML = `<div class="muted">No remote roles ready for application right now.</div>`;
  } else {
    const groups = {
      high: [],
      review: [],
      low: [],
    };
    jobs.forEach((job) => {
      const priority = classifyPriority(job, dashboard.profile || {});
      groups[priority.bucket].push(job);
    });
    const labels = {
      high: "High priority",
      review: "Review next",
      low: "Low priority",
    };
    $("applyQueue").innerHTML = ["high", "review", "low"]
      .filter((bucket) => groups[bucket].length)
      .map(
        (bucket) => `
        <div class="priorityGroup">
          <div class="priorityHeader">
            <strong>${escapeHtml(labels[bucket])}</strong>
            <span class="muted">${escapeHtml(groups[bucket].length)}</span>
          </div>
          <div class="queueList groupedQueue">
            ${groups[bucket].map(queueCard).join("")}
          </div>
        </div>
      `
      )
      .join("");
  }
  document.querySelectorAll("[data-agent-apply]").forEach((button) => {
    button.addEventListener("click", () => markAgentApplied(Number(button.dataset.agentApply)));
  });
}

function renderAppliedCard(job, mode = "self") {
  const selfApplied = hasTag(job, "self-applied") || mode === "self";
  const isAgent = mode === "agent";
  const cardClass = isAgent ? "listItem queueItem appliedCard agentAppliedCard" : "listItem queueItem appliedCard";
  const appliedLabel = isAgent ? "Applied by agent" : "Applied by self";
  const badges = [
    isAgent ? `<span class="agentBadge">Agent applied</span>` : "",
    selfApplied ? `<span class="selfBadge">Self applied</span>` : "",
    `<span class="${phaseClass(job.phase)}">${escapeHtml(job.phase)}</span>`,
  ]
    .filter(Boolean)
    .join("");

  return `
    <details class="${cardClass}" ${job.id === selectedJobId ? "open" : ""}>
      <summary class="leadSummary">
        <div class="queueTop">
          <div>
            <strong>${escapeHtml(job.company)} - ${escapeHtml(job.title)}</strong>
            <div class="muted">${escapeHtml(appliedLabel)} • ${escapeHtml(job.applied_at || "Applied date missing")}</div>
          </div>
          <div class="leadActions">${job.readiness_bucket ? `<span class="${bucketClass(job.readiness_bucket)}">${escapeHtml(humanizeBucket(job.readiness_bucket))}</span>` : ""}${badges}</div>
        </div>
        ${parseTags(job.tags).length ? `<div class="inlineTags">${parseTags(job.tags).map((tag) => `<span class="inlineTag">${escapeHtml(tag)}</span>`).join("")}</div>` : ""}
        <div class="priorityLine">${escapeHtml(jobDecisionSummary(job))}</div>
        <div class="leadMeta">${escapeHtml(job.next_action_date ? `Next action ${job.next_action_date}` : "No follow-up date set")}</div>
      </summary>
      <div class="leadDetail">
        <div class="leadMeta">${escapeHtml(notesPreview(job))}</div>
        <div class="leadActions">
          <button type="button" class="miniButton accentButton" data-pack="${job.id}">Open packet</button>
          ${job.url ? `<a class="miniButton" href="${escapeHtml(job.url)}" target="_blank" rel="noopener noreferrer">Open role</a>` : ""}
        </div>
      </div>
    </details>
  `;
}

function renderAppliedBuckets(appliedJobs, agentJobs) {
  const selfJobs = (appliedJobs || []).filter((job) => hasTag(job, "self-applied"));
  const otherJobs = (appliedJobs || []).filter((job) => !hasTag(job, "self-applied"));
  const selfBucketJobs = selfJobs.concat(otherJobs);
  const buckets = [
    {
      label: "Applied by self",
      count: selfBucketJobs.length,
      content: selfBucketJobs.length ? selfBucketJobs.map((job) => renderAppliedCard(job, "self")).join("") : `<div class="emptyState">No self-submitted roles yet.</div>`,
    },
    {
      label: "Applied by agent",
      count: (agentJobs || []).length,
      content: (agentJobs || []).length ? agentJobs.map((job) => renderAppliedCard(job, "agent")).join("") : `<div class="emptyState">No agent-managed applications yet.</div>`,
    },
  ];

  $("appliedBuckets").innerHTML = buckets
    .map(
      (bucket) => `
        <div class="priorityGroup appliedBucket">
          <div class="priorityHeader">
            <strong>${escapeHtml(bucket.label)}</strong>
            <span class="muted">${escapeHtml(bucket.count)}</span>
          </div>
          <div class="queueList groupedQueue">
            ${bucket.content}
          </div>
        </div>
      `
    )
    .join("");
}

function renderBoard(jobs) {
  const labels = {
    beginning: "Beginning",
    intermediary: "In play",
    advanced: "Interview track",
    closed: "Closed",
  };
  $("phaseSummary").innerHTML = phaseOrder
    .map((phase) => {
      const count = (jobs || []).filter((job) => job.phase === phase).length;
      return `
        <div class="phaseSummaryCard">
          <div class="sectionLabel">${escapeHtml(labels[phase])}</div>
          <strong>${escapeHtml(count)}</strong>
        </div>
      `;
    })
    .join("");
  $("board").innerHTML = phaseOrder
    .map((phase) => {
      const items = (jobs || []).filter((job) => job.phase === phase);
      return `
        <div class="phaseList">
          <h3>${labels[phase]}</h3>
          ${
            items.length
              ? items
                  .map(
                    (job) => `
                <details class="leadCard" ${job.id === selectedJobId ? "open" : ""}>
                  <summary class="leadSummary">
                    <div class="leadTop">
                      <div>
                        <div class="leadTitle">${escapeHtml(job.title)}</div>
                        <div class="leadCompany">${escapeHtml(job.company)}</div>
                      </div>
                      <div class="leadActions">
                        ${job.readiness_bucket ? `<span class="${bucketClass(job.readiness_bucket)}">${escapeHtml(humanizeBucket(job.readiness_bucket))}</span>` : ""}
                        <span class="${phaseClass(job.phase)}">${escapeHtml(job.stage.replaceAll("_", " "))}</span>
                      </div>
                    </div>
                    <div class="leadMeta">${escapeHtml(job.location || "Remote")} • ${escapeHtml(job.work_mode || "Mode TBD")}</div>
                  </summary>
                  <div class="leadDetail">
                    ${parseTags(job.tags).length ? `<div class="inlineTags">${parseTags(job.tags).map((tag) => `<span class="inlineTag">${escapeHtml(tag)}</span>`).join("")}</div>` : ""}
                    <div class="priorityLine">${escapeHtml(jobDecisionSummary(job))}</div>
                    <div class="leadMeta">${escapeHtml(notesPreview(job))}</div>
                    <div class="leadActions">
                      <span class="fitPill">Fit ${escapeHtml(job.fit_score)}</span>
                      <button class="miniButton accentButton" data-pack="${job.id}">Open packet</button>
                      ${job.url ? `<a class="miniButton" href="${escapeHtml(job.url)}" target="_blank" rel="noopener noreferrer">Open role</a>` : ""}
                    </div>
                  </div>
                </details>
              `
                  )
                  .join("")
              : `<div class="muted">No roles here yet.</div>`
          }
        </div>
      `;
    })
    .join("");
  document.querySelectorAll("#board [data-pack]").forEach((button) => {
    button.addEventListener("click", () => loadApplicationPack(Number(button.dataset.pack)));
  });
}

function renderDue(jobs) {
  $("dueList").innerHTML = jobs.length
    ? jobs
        .map(
          (job) => `
        <div class="listItem">
          <strong>${escapeHtml(job.company)} - ${escapeHtml(job.title)}</strong>
          <div class="muted">Stage: ${escapeHtml(job.stage.replaceAll("_", " "))} • Due: ${escapeHtml(job.next_action_date)}</div>
          <div class="leadActions">
            <button class="miniButton accentButton" data-pack="${job.id}">Open packet</button>
            ${job.url ? `<a class="miniButton" href="${escapeHtml(job.url)}" target="_blank" rel="noopener noreferrer">Open role</a>` : ""}
          </div>
        </div>
      `
        )
        .join("")
    : `<div class="muted">No overdue follow-ups.</div>`;
  document.querySelectorAll("#dueList [data-pack]").forEach((button) => {
    button.addEventListener("click", () => loadApplicationPack(Number(button.dataset.pack)));
  });
}

function renderActivity(items) {
  $("activityList").innerHTML = items.length
    ? items
        .map(
          (item) => `
        <div class="listItem">
          <strong>${escapeHtml(item.company)} - ${escapeHtml(item.title)}</strong>
          <div class="muted">${escapeHtml(item.kind)} • ${new Date(item.created_at).toLocaleString()}</div>
          <div class="leadMeta">${escapeHtml(item.note)}</div>
        </div>
      `
        )
        .join("")
    : `<div class="muted">No recent updates yet.</div>`;
}

function renderTable(jobs) {
  $("jobsTable").innerHTML = jobs.length
    ? jobs
        .map(
          (job) => `
        <tr data-pack="${job.id}" class="${job.id === selectedJobId ? "selectedRow" : ""}">
          <td>${escapeHtml(job.company)}</td>
          <td>${escapeHtml(job.title)}</td>
          <td><span class="${phaseClass(job.phase)}">${escapeHtml(job.stage.replaceAll("_", " "))}</span></td>
          <td>${escapeHtml(job.fit_score)}</td>
          <td>${escapeHtml(job.next_action_date || "-")}</td>
        </tr>
      `
        )
        .join("")
    : `<tr><td colspan="5" class="muted">No roles tracked yet.</td></tr>`;
}

function packetBlock(label, value, copyValue = "") {
  return `
    <div class="packetCard">
      <div class="packetLabel">${escapeHtml(label)}</div>
      <div class="packetText">${escapeHtml(value)}</div>
      <div class="leadActions">
        <button class="miniButton" data-copy="${escapeHtml(copyValue || value)}">Copy</button>
      </div>
    </div>
  `;
}

function renderApplicationPack(pack) {
  const job = pack.job || {};
  const diagnostics = pack.diagnostics || {};
  const fitSignals = pack.fit_signals || diagnostics.signals || [];
  const fitGaps = pack.fit_gaps || diagnostics.gaps || [];
  const recommendedSteps = pack.recommended_steps || [];
  const selfApplied = hasTag(job, "self-applied");
  const byAgent = job.stage === "agent_applied";
  const badgeMarkup = [
    byAgent ? `<span class="agentBadge">Agent applied</span>` : "",
    selfApplied ? `<span class="selfBadge">Self applied</span>` : "",
    `<span class="${phaseClass(job.phase)}">${escapeHtml(job.stage ? job.stage.replaceAll("_", " ") : "sourced")}</span>`,
  ]
    .filter(Boolean)
    .join("");
  $("packTitle").textContent = `${job.company || "Lead"} - ${job.title || ""}`.trim();
  $("packBody").innerHTML = `
    <article class="packetDoc">
      <div class="packetHeader">
        <div>
          <div class="sectionLabel">Selected role</div>
          <h3>${escapeHtml(job.title || "Application packet")}</h3>
          <div class="leadMeta">${escapeHtml(job.company || "")} • ${escapeHtml(job.location || "Remote")}</div>
        </div>
        <div class="leadActions">
          ${job.readiness_bucket ? `<span class="${bucketClass(job.readiness_bucket)}">${escapeHtml(humanizeBucket(job.readiness_bucket))}</span>` : ""}
          ${diagnostics.readiness_score != null ? `<span class="fitPill">Readiness ${escapeHtml(diagnostics.readiness_score)}</span>` : ""}
          ${diagnostics.fit_label ? `<span class="fitPill">${escapeHtml(diagnostics.fit_label)}</span>` : ""}
          ${badgeMarkup}
          ${job.url ? `<a class="miniButton accentButton" href="${escapeHtml(job.url)}" target="_blank" rel="noopener noreferrer">Open job post</a>` : ""}
        </div>
      </div>
      <div class="packetSummaryGrid">
        <div class="packetCard packetSignalCard decisionCard">
          <div class="packetLabel">Decision brief</div>
          <div class="priorityLine">${escapeHtml(pack.decision_brief || diagnostics.summary || "Open the role and validate the case.")}</div>
          <div class="leadMeta">${escapeHtml(diagnostics.action_label || "Manual review")} • ${escapeHtml(pack.role_focus || "general")} lens</div>
        </div>
        <div class="packetCard packetSignalCard">
          <div class="packetLabel">Why this role can work</div>
          ${renderMiniList(fitSignals, "No clear fit signals yet. This one likely needs manual judgment.")}
        </div>
        <div class="packetCard packetSignalCard">
          <div class="packetLabel">What could break the case</div>
          ${renderMiniList(fitGaps, "No hard blockers detected right now.")}
        </div>
        <div class="packetCard packetSignalCard">
          <div class="packetLabel">Recommended next moves</div>
          ${renderMiniList(recommendedSteps, "Open the job post and tailor the packet before applying.")}
        </div>
      </div>
      <details class="packetCard fullSpan collapsibleCard">
        <summary><div class="packetLabel">Manual tags</div></summary>
        <div class="leadDetail">
          ${renderTagRow(job)}
        </div>
      </details>
      <details class="packetCard fullSpan collapsibleCard">
        <summary><div class="packetLabel">Candidate-backed copy blocks</div></summary>
        <div class="leadDetail">
          <div class="packGrid">
            ${packetBlock("Intro", pack.intro || "")}
            ${packetBlock("Why this role", pack.why_company || "")}
            ${packetBlock("Why you", pack.why_fit || "")}
            ${packetBlock("Outreach DM", pack.outreach_dm || "")}
            ${packetBlock("Email draft", pack.email_intro || "")}
          </div>
        </div>
      </details>
      <details class="packetCard fullSpan collapsibleCard">
        <summary><div class="packetLabel">Candidate proof points and lore</div></summary>
        <div class="leadDetail">
          <div class="packGrid">
            <div class="packetCard">
              <div class="packetLabel">Proof points</div>
              ${(pack.metrics || []).length ? `<ul class="bulletList">${(pack.metrics || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>` : `<div class="leadMeta">No proof points generated yet.</div>`}
            </div>
            <div class="packetCard">
              <div class="packetLabel">Lore to use in forms</div>
              ${(pack.lore || []).length ? `<ul class="bulletList">${(pack.lore || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>` : `<div class="leadMeta">No lore blocks generated yet.</div>`}
            </div>
          </div>
        </div>
      </details>
      <details class="packetCard fullSpan collapsibleCard">
        <summary><div class="packetLabel">Common form answers</div></summary>
        <div class="leadDetail">
          <div class="qaList">
            ${
              (pack.question_answers || []).length
                ? (pack.question_answers || [])
                    .map(
                      (item) => `
                  <div class="qaItem">
                    <strong>${escapeHtml(item.question)}</strong>
                    <div class="packetText">${escapeHtml(item.answer)}</div>
                    <button class="miniButton" data-copy="${escapeHtml(item.answer)}">Copy</button>
                  </div>
                `
                    )
                    .join("")
                : `<div class="emptyState">No form answers generated for this role yet.</div>`
            }
          </div>
        </div>
      </details>
      <div class="packetCard fullSpan">
        <div class="packetLabel">Status controls</div>
        <div class="leadActions">
          ${["connection", "applied", "follow_up", "response", "interview", "final_round", "offer", "won", "lost"]
            .map(
              (stage) =>
                `<button class="miniButton ${stage === "interview" || stage === "offer" ? "accentButton" : ""}" data-stage="${stage}" data-job="${job.id}">${escapeHtml(
                  stage.replaceAll("_", " ")
                )}</button>`
            )
            .join("")}
        </div>
      </div>
    </article>
  `;
  document.querySelectorAll("[data-copy]").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(button.dataset.copy || "");
        toast("Copied");
      } catch (error) {
        toast("Copy failed");
      }
    });
  });
  document.querySelectorAll("[data-stage]").forEach((button) => {
    button.addEventListener("click", () =>
      updateJobStage(
        Number(button.dataset.job),
        button.dataset.stage || "follow_up",
        `Status updated to ${button.dataset.stage || "follow_up"}`
      )
    );
  });
  document.querySelectorAll("[data-tag]").forEach((button) => {
    button.addEventListener("click", () => toggleJobTag(Number(button.dataset.job), button.dataset.tag || ""));
  });
}

async function loadApplicationPack(jobId) {
  selectedJobId = jobId;
  const result = await api(`/api/jobs/application-pack?job_id=${jobId}`);
  renderApplicationPack(result.pack || {});
  renderTable(dashboard.jobs || []);
}

function alertSignature(alerts) {
  return JSON.stringify((alerts || []).map((item) => [item.level, item.title, item.detail]));
}

function maybeNotify(alerts) {
  const signature = alertSignature(alerts);
  if (signature === lastAlertSignature) return;
  lastAlertSignature = signature;
  if (Notification.permission !== "granted" || !alerts.length) return;
  const top = alerts[0];
  new Notification(top.title, { body: top.detail || "Status updated in Interview Operator." });
}

async function refreshDashboard() {
  const data = await api("/api/dashboard");
  dashboard = data;
  renderStats(data.stats || {});
  renderCockpit(data.candidate_cockpit || {});
  renderOpportunityLanes(data.opportunity_lanes || {});
  renderMemory(data.profile || {});
  renderAlerts(data.alerts || []);
  renderDiscoveryFeed(data.discovery_feed || []);
  renderConnectionList(data.connection_jobs || []);
  renderApplyQueue(data.apply_queue || []);
  renderAppliedBuckets(data.applied_jobs || [], data.agent_applied_jobs || []);
  renderBoard(data.jobs || []);
  renderDue(data.due_jobs || []);
  renderActivity(data.recent_activity || []);
  renderTable(data.jobs || []);
  $("timestamp").textContent = `Updated ${new Date().toLocaleString()}`;
  maybeNotify(data.alerts || []);
  if (!selectedJobId) {
    selectedJobId =
      (data.connection_jobs || [])[0]?.id ||
      (data.apply_queue || [])[0]?.id ||
      (data.discovery_feed || [])[0]?.id ||
      null;
  }
  if (selectedJobId) {
    const exists = (data.jobs || []).some((job) => job.id === selectedJobId);
    if (exists) {
      await loadApplicationPack(selectedJobId);
    }
  }
}

$("refreshBtn").addEventListener("click", async () => {
  await refreshDashboard();
  toast("Board reloaded");
});

$("importBtn").addEventListener("click", async () => {
  const button = $("importBtn");
  button.disabled = true;
  button.textContent = "Refreshing...";
  try {
    const result = await api("/api/import/jobs", { method: "POST", body: {} });
    await refreshDashboard();
    toast(result.count ? `Imported ${result.count} matching roles` : "No new matching roles found");
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "Refresh jobs";
  }
});

$("notifyBtn").addEventListener("click", async () => {
  if (!("Notification" in window)) {
    toast("Browser notifications are not supported here");
    return;
  }
  const state = await Notification.requestPermission();
  toast(state === "granted" ? "Alerts enabled" : "Alerts not enabled");
});

document.addEventListener("click", (event) => {
  const feedPackTarget = event.target.closest("[data-feed-pack]");
  if (feedPackTarget) {
    event.preventDefault();
    event.stopPropagation();
    const jobId = Number(feedPackTarget.dataset.feedPack || 0);
    if (!jobId) return;
    markDiscoverySeen(jobId, { silent: true })
      .catch(() => {})
      .finally(() => {
        loadApplicationPack(jobId)
          .then(() => refreshDashboard())
          .catch((error) => toast(error.message));
      });
    return;
  }

  const seenTarget = event.target.closest("[data-feed-seen]");
  if (seenTarget) {
    event.preventDefault();
    event.stopPropagation();
    const jobId = Number(seenTarget.dataset.feedSeen || 0);
    if (!jobId) return;
    markDiscoverySeen(jobId)
      .then(() => refreshDashboard())
      .catch((error) => toast(error.message));
    return;
  }

  const packTarget = event.target.closest("[data-pack]");
  if (!packTarget) return;
  if (event.target.closest("a[href]")) return;
  event.preventDefault();
  event.stopPropagation();
  const jobId = Number(packTarget.dataset.pack || 0);
  if (!jobId) return;
  loadApplicationPack(jobId).catch((error) => toast(error.message));
});

refreshDashboard().catch((error) => toast(error.message));
setInterval(() => {
  refreshDashboard().catch(() => {});
}, 300000);
