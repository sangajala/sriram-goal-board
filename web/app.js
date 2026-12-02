/* Goal Board - single page UI. No build step, no framework.
   State lives in `state`; every mutation calls render(). */

"use strict";

const STATUSES = [
  ["not_started", "Not started"],
  ["in_progress", "In progress"],
  ["blocked", "Blocked"],
  ["done", "Done"],
];
const STATUS_LABEL = Object.fromEntries(STATUSES);

const state = {
  token: localStorage.getItem("gb_token") || "",
  user: null,
  authMode: "login",
  authError: "",
  booted: false,
  goals: [],
  goalId: null,          // null = board view
  agentStatus: null,
  busy: {},              // keyed spinner flags, e.g. { "planner": true }
  editing: {},           // "goal:3" / "milestone:7" / "step:12" -> true
  adding: {},            // "goal" / "milestone:3" / "step:7" -> true
  maps: {},              // "goal:3" -> saved-map summary, for the indicators
  proposal: null,        // pending agent suggestion awaiting apply
  review: null,          // coach output
};

/* --- utilities ----------------------------------------------------------- */

const root = document.getElementById("root");
const toastEl = document.getElementById("toast");
let toastTimer = null;

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function toast(message, isError = false) {
  toastEl.textContent = message;
  toastEl.className = "toast" + (isError ? " error" : "");
  toastEl.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toastEl.hidden = true; }, 3800);
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;

  const response = await fetch(path, {
    ...options,
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });

  if (response.status === 401 && state.booted) {
    signOut("Your session expired. Sign in again.");
    throw new Error("unauthorized");
  }
  if (response.status === 204) return null;

  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(detailMessage(payload) || `Request failed (${response.status})`);
  }
  return payload;
}

/* FastAPI reports validation errors as a list of objects. */
function detailMessage(payload) {
  const detail = payload && payload.detail;
  if (!detail) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        const field = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : "";
        return field ? `${field}: ${item.msg}` : item.msg;
      })
      .join("; ");
  }
  return "";
}

function currentGoal() {
  return state.goals.find((g) => g.id === state.goalId) || null;
}

function formGet(form, name) {
  const field = form.elements[name];
  return field ? field.value.trim() : "";
}

/* --- data loading -------------------------------------------------------- */

async function loadBoard() {
  const [goals, agentStatus, maps] = await Promise.all([
    api("/api/goals"),
    api("/api/agents/status"),
    api("/api/mindmaps"),
  ]);
  state.goals = goals;
  state.agentStatus = agentStatus;
  state.maps = indexMaps(maps);
}

function indexMaps(summaries) {
  const byKey = {};
  (summaries || []).forEach((m) => { byKey[`${m.entity_type}:${m.entity_id}`] = m; });
  return byKey;
}

function hasMap(kind, id) {
  return Boolean(state.maps[`${kind}:${id}`]);
}

/* A map button that reads "Map" or "Map ✓" depending on whether one is saved. */
function mapButton(kind, id, extraClass = "small") {
  const saved = hasMap(kind, id);
  const nodes = saved ? state.maps[`${kind}:${id}`].node_count : 0;
  return `<button class="btn ${extraClass}${saved ? " map-on" : ""}"
          data-action="open-map" data-kind="${kind}" data-id="${id}"
          title="${saved ? `Mind map with ${nodes} node(s)` : "Draw a mind map"}">
    Map${saved ? " \u2713" : ""}
  </button>`;
}

/* The starter shape a new map is built from, so it opens with the work
   already laid out instead of a blank canvas. */
function mapSeed(kind, id) {
  const goal = currentGoal();
  if (!goal) return [];

  if (kind === "goal") {
    return goal.milestones.map((m) => ({
      text: m.title,
      children: m.steps.map((s) => ({ text: s.title })),
    }));
  }
  if (kind === "milestone") {
    const milestone = goal.milestones.find((m) => m.id === id);
    return milestone ? milestone.steps.map((s) => ({ text: s.title })) : [];
  }
  const step = goal.milestones.flatMap((m) => m.steps).find((s) => s.id === id);
  // A step is a single task: seed it with its own description as one branch.
  return step && step.description ? [{ text: step.description }] : [];
}

function mapLabel(kind, id) {
  const goal = currentGoal();
  if (!goal) return "";
  if (kind === "goal") return goal.title;
  if (kind === "milestone") {
    const m = goal.milestones.find((x) => x.id === id);
    return m ? m.title : "";
  }
  const step = goal.milestones.flatMap((m) => m.steps).find((s) => s.id === id);
  return step ? step.title : "";
}

function applyGoal(goal) {
  const index = state.goals.findIndex((g) => g.id === goal.id);
  if (index === -1) state.goals.push(goal);
  else state.goals[index] = goal;
}

async function boot() {
  if (!state.token) { state.booted = true; return render(); }
  try {
    state.user = await api("/api/auth/me");
    await loadBoard();
  } catch (err) {
    state.token = "";
    state.user = null;
    localStorage.removeItem("gb_token");
  }
  state.booted = true;
  render();
}

function signOut(message) {
  state.token = "";
  state.user = null;
  state.goals = [];
  state.goalId = null;
  state.review = null;
  state.proposal = null;
  localStorage.removeItem("gb_token");
  if (message) toast(message, true);
  render();
}

/* --- rendering: auth ----------------------------------------------------- */

function renderAuth() {
  const isLogin = state.authMode === "login";
  root.innerHTML = `
    <div class="auth-wrap">
      <div class="auth-card">
        <div class="brand" style="margin-bottom:18px"><span class="dot"></span>Goal Board</div>
        <h1>${isLogin ? "Sign in" : "Create your account"}</h1>
        <p class="lede">
          ${isLogin
            ? "Your goals, milestones, and steps - stored locally on this machine."
            : "One account per person. Everything is saved in a local SQLite file."}
        </p>
        ${state.authError ? `<p class="error-text">${esc(state.authError)}</p>` : ""}
        <form data-action="${isLogin ? "login" : "register"}">
          ${isLogin ? "" : `
            <label class="field"><span>Your name</span>
              <input type="text" name="name" required autocomplete="name" placeholder="Sriram">
            </label>`}
          <label class="field"><span>Email</span>
            <input type="email" name="email" required autocomplete="email" placeholder="you@example.com">
          </label>
          <label class="field"><span>Password</span>
            <input type="password" name="password" required minlength="${isLogin ? 1 : 8}"
                   autocomplete="${isLogin ? "current-password" : "new-password"}"
                   placeholder="${isLogin ? "" : "At least 8 characters"}">
          </label>
          <button class="btn primary wide" type="submit" ${state.busy.auth ? "disabled" : ""}>
            ${state.busy.auth ? '<span class="spinner"></span>' : ""}
            ${isLogin ? "Sign in" : "Create account"}
          </button>
        </form>
        <p class="auth-toggle">
          ${isLogin ? "No account yet?" : "Already have an account?"}
          <button class="btn ghost small" data-action="toggle-auth">
            ${isLogin ? "Create one" : "Sign in"}
          </button>
        </p>
      </div>
    </div>`;
}

/* --- rendering: board ---------------------------------------------------- */

function statusChip(status) {
  return `<span class="chip ${esc(status)}">${esc(STATUS_LABEL[status] || status)}</span>`;
}

function statusSelect(kind, id, status) {
  return `<select class="status ${esc(status)}" data-action="set-status"
                  data-kind="${kind}" data-id="${id}" aria-label="Status">
    ${STATUSES.map(([value, label]) =>
      `<option value="${value}" ${value === status ? "selected" : ""}>${label}</option>`).join("")}
  </select>`;
}

function topbar() {
  const ai = state.agentStatus;
  const aiChip = ai
    ? (ai.ai_enabled
        ? `<span class="chip accent" title="Model: ${esc(ai.model)}">AI agents on</span>`
        : `<span class="chip" title="Set ANTHROPIC_API_KEY to enable Claude">AI agents offline</span>`)
    : "";
  return `
    <div class="topbar"><div class="topbar-inner">
      <button class="brand btn ghost" data-action="go-board" style="padding-left:0">
        <span class="dot"></span>Goal Board
      </button>
      ${aiChip}
      <span class="spacer"></span>
      <span class="small muted">${esc(state.user ? state.user.name : "")}</span>
      <button class="btn small" data-action="sign-out">Sign out</button>
    </div></div>`;
}

function renderBoard() {
  const goals = state.goals;
  const totalSteps = goals.reduce((sum, g) => sum + g.step_count, 0);
  const doneSteps = goals.reduce((sum, g) => sum + g.done_step_count, 0);

  const cards = goals.map((goal) => `
    <article class="card goal-card" data-action="open-goal" data-id="${goal.id}" role="button" tabindex="0">
      <div class="meta">
        ${statusChip(goal.status)}
        ${goal.target_date ? `<span class="chip">by ${esc(goal.target_date)}</span>` : ""}
      </div>
      <h3>${esc(goal.title)}</h3>
      ${goal.description ? `<p class="desc">${esc(goal.description)}</p>` : ""}
      <div class="bar ${goal.progress === 100 ? "full" : ""}"><i style="width:${goal.progress}%"></i></div>
      <p class="tiny muted">
        ${goal.milestone_count} milestone${goal.milestone_count === 1 ? "" : "s"} &middot;
        ${goal.done_step_count}/${goal.step_count} steps done &middot; ${goal.progress}%
      </p>
    </article>`).join("");

  root.innerHTML = `
    ${topbar()}
    <main class="shell">
      <div class="section-head">
        <h2>Your goals</h2>
        <span class="small muted">
          ${goals.length
            ? `${goals.length} goal${goals.length === 1 ? "" : "s"} &middot; ${doneSteps}/${totalSteps} steps done`
            : ""}
        </span>
        <span class="spacer" style="flex:1"></span>
        <button class="btn primary" data-action="show-add-goal">New goal</button>
      </div>

      ${state.adding.goal ? goalForm() : ""}

      ${goals.length
        ? `<div class="goal-grid">${cards}</div>`
        : (state.adding.goal ? "" : `
          <div class="empty">
            <h3>No goals yet</h3>
            <p class="small">Add a goal, then let the Planner agent break it into milestones and steps.</p>
            <p style="margin-top:14px"><button class="btn primary" data-action="show-add-goal">Add your first goal</button></p>
          </div>`)}
    </main>`;
}

function goalForm(goal) {
  const editing = Boolean(goal);
  return `
    <form class="card inline-form" data-action="${editing ? "update-goal" : "create-goal"}"
          ${editing ? `data-id="${goal.id}"` : ""} style="margin-bottom:16px">
      <label class="field"><span>Goal</span>
        <input type="text" name="title" required maxlength="200" placeholder="Run a half marathon"
               value="${esc(editing ? goal.title : "")}">
      </label>
      <label class="field"><span>Why it matters / what done looks like</span>
        <textarea name="description" placeholder="Finish under 2 hours without walking">${esc(editing ? goal.description : "")}</textarea>
      </label>
      <div class="row">
        <label class="field"><span>Target date</span>
          <input type="date" name="target_date" value="${esc(editing && goal.target_date ? goal.target_date : "")}">
        </label>
        <label class="field"><span>Status</span>
          <select name="status">
            ${STATUSES.map(([value, label]) =>
              `<option value="${value}" ${editing && goal.status === value ? "selected" : ""}>${label}</option>`).join("")}
          </select>
        </label>
      </div>
      <div class="actions">
        <button class="btn primary" type="submit">${editing ? "Save changes" : "Create goal"}</button>
        <button class="btn ghost" type="button" data-action="cancel-form"
                data-key="${editing ? `goal:${goal.id}` : "goal"}">Cancel</button>
      </div>
    </form>`;
}

/* --- rendering: goal detail --------------------------------------------- */

function renderGoal() {
  const goal = currentGoal();
  if (!goal) { state.goalId = null; return renderBoard(); }

  root.innerHTML = `
    ${topbar()}
    <main class="shell">
      <button class="btn ghost small" data-action="go-board" style="margin-bottom:14px">&larr; All goals</button>

      ${state.editing[`goal:${goal.id}`] ? goalForm(goal) : `
        <div class="detail-head">
          <div class="grow">
            <div class="meta" style="display:flex;gap:8px;margin-bottom:8px;flex-wrap:wrap">
              ${statusSelect("goal", goal.id, goal.status)}
              ${goal.target_date ? `<span class="chip">by ${esc(goal.target_date)}</span>` : ""}
              <span class="chip">${goal.done_step_count}/${goal.step_count} steps &middot; ${goal.progress}%</span>
            </div>
            <h1>${esc(goal.title)}</h1>
            ${goal.description ? `<p class="muted" style="margin-top:6px">${esc(goal.description)}</p>` : ""}
          </div>
          <div style="display:flex;gap:8px">
            ${mapButton("goal", goal.id)}
            <button class="btn small" data-action="edit-goal" data-id="${goal.id}">Edit</button>
            <button class="btn small danger" data-action="delete-goal" data-id="${goal.id}">Delete</button>
          </div>
        </div>
        <div class="bar ${goal.progress === 100 ? "full" : ""}" style="margin-bottom:22px">
          <i style="width:${goal.progress}%"></i>
        </div>`}

      <div class="layout">
        <section>
          <div class="section-head">
            <h2>Milestones</h2>
            <span class="spacer" style="flex:1"></span>
            <button class="btn small" data-action="show-add-milestone" data-id="${goal.id}">Add milestone</button>
          </div>

          ${goal.milestones.map(milestoneBlock).join("")}
          ${state.adding[`milestone:${goal.id}`] ? milestoneForm(goal.id) : ""}

          ${!goal.milestones.length && !state.adding[`milestone:${goal.id}`] ? `
            <div class="empty">
              <h3>No milestones yet</h3>
              <p class="small">Add one by hand, or ask the Planner agent to draft the whole ladder.</p>
            </div>` : ""}
        </section>

        <aside class="panel">${agentPanel(goal)}</aside>
      </div>
    </main>`;
}

function milestoneBlock(milestone) {
  const key = `milestone:${milestone.id}`;
  const done = milestone.steps.filter((s) => s.status === "done").length;

  if (state.editing[key]) {
    return `<div class="milestone"><div class="milestone-body" style="padding-top:14px">
      ${milestoneForm(milestone.goal_id, milestone)}
    </div></div>`;
  }

  return `
    <div class="milestone">
      <div class="milestone-head">
        <div class="grow">
          <h3>${esc(milestone.title)}</h3>
          ${milestone.description ? `<p class="small muted" style="margin-top:3px">${esc(milestone.description)}</p>` : ""}
          <p class="tiny muted" style="margin-top:5px">
            ${milestone.steps.length ? `${done}/${milestone.steps.length} steps done` : "No steps yet"}
            ${milestone.due_date ? ` &middot; due ${esc(milestone.due_date)}` : ""}
          </p>
        </div>
        <div class="step-actions">
          ${statusSelect("milestone", milestone.id, milestone.status)}
          ${mapButton("milestone", milestone.id, "ghost small")}
          <button class="btn ghost small" data-action="edit-milestone" data-id="${milestone.id}" title="Edit milestone">Edit</button>
          <button class="btn ghost small danger" data-action="delete-milestone" data-id="${milestone.id}" title="Delete milestone">&times;</button>
        </div>
      </div>
      <div class="milestone-body">
        <ul class="step-list">${milestone.steps.map(stepRow).join("")}</ul>
        ${state.adding[`step:${milestone.id}`] ? stepForm(milestone.id) : ""}
        <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap">
          <button class="btn small" data-action="show-add-step" data-id="${milestone.id}">Add step</button>
          <button class="btn small" data-action="run-breakdown" data-id="${milestone.id}"
                  ${state.busy[`breakdown:${milestone.id}`] ? "disabled" : ""}>
            ${state.busy[`breakdown:${milestone.id}`] ? '<span class="spinner"></span>' : ""}
            Suggest steps
          </button>
        </div>
      </div>
    </div>`;
}

function stepRow(step) {
  const key = `step:${step.id}`;
  if (state.editing[key]) {
    return `<li class="step" style="background:transparent;padding:0">${stepForm(step.milestone_id, step)}</li>`;
  }
  return `
    <li class="step ${esc(step.status)}">
      <div class="grow">
        <div class="title">${esc(step.title)}</div>
        ${step.description ? `<div class="note">${esc(step.description)}</div>` : ""}
      </div>
      <div class="step-actions">
        ${statusSelect("step", step.id, step.status)}
        ${mapButton("step", step.id, "ghost small")}
        <button class="btn ghost small" data-action="edit-step" data-id="${step.id}" title="Edit step">Edit</button>
        <button class="btn ghost small danger" data-action="delete-step" data-id="${step.id}" title="Delete step">&times;</button>
      </div>
    </li>`;
}

function milestoneForm(goalId, milestone) {
  const editing = Boolean(milestone);
  return `
    <form class="inline-form" data-action="${editing ? "update-milestone" : "create-milestone"}"
          data-id="${editing ? milestone.id : goalId}">
      <label class="field"><span>Milestone</span>
        <input type="text" name="title" required maxlength="200" placeholder="Run 10k without stopping"
               value="${esc(editing ? milestone.title : "")}" ${editing ? "" : "autofocus"}>
      </label>
      <label class="field"><span>What finished looks like</span>
        <textarea name="description" placeholder="Base endurance built">${esc(editing ? milestone.description : "")}</textarea>
      </label>
      <div class="row">
        <label class="field"><span>Due date</span>
          <input type="date" name="due_date" value="${esc(editing && milestone.due_date ? milestone.due_date : "")}">
        </label>
        <label class="field"><span>Status</span>
          <select name="status">
            ${STATUSES.map(([value, label]) =>
              `<option value="${value}" ${editing && milestone.status === value ? "selected" : ""}>${label}</option>`).join("")}
          </select>
        </label>
      </div>
      <div class="actions">
        <button class="btn primary small" type="submit">${editing ? "Save" : "Add milestone"}</button>
        <button class="btn ghost small" type="button" data-action="cancel-form"
                data-key="${editing ? `milestone:${milestone.id}` : `milestone:${goalId}`}">Cancel</button>
      </div>
    </form>`;
}

function stepForm(milestoneId, step) {
  const editing = Boolean(step);
  return `
    <form class="inline-form" data-action="${editing ? "update-step" : "create-step"}"
          data-id="${editing ? step.id : milestoneId}" style="width:100%">
      <label class="field"><span>Step title</span>
        <input type="text" name="title" required maxlength="200" placeholder="Buy proper running shoes"
               value="${esc(editing ? step.title : "")}" ${editing ? "" : "autofocus"}>
      </label>
      <label class="field"><span>Description</span>
        <textarea name="description" placeholder="Get a gait check at the local shop">${esc(editing ? step.description : "")}</textarea>
      </label>
      <label class="field"><span>Status</span>
        <select name="status">
          ${STATUSES.map(([value, label]) =>
            `<option value="${value}" ${editing && step.status === value ? "selected" : ""}>${label}</option>`).join("")}
        </select>
      </label>
      <div class="actions">
        <button class="btn primary small" type="submit">${editing ? "Save" : "Add step"}</button>
        <button class="btn ghost small" type="button" data-action="cancel-form"
                data-key="${editing ? `step:${step.id}` : `step:${milestoneId}`}">Cancel</button>
      </div>
    </form>`;
}

/* --- rendering: agent panel --------------------------------------------- */

function agentPanel(goal) {
  const ai = state.agentStatus || { ai_enabled: false, model: "", agents: [] };
  const planning = state.busy.planner;
  const reviewing = state.busy.coach;

  return `
    <div class="card">
      <div class="section-head" style="margin-bottom:8px">
        <h2 style="font-size:16px">AI agents</h2>
      </div>
      <p class="tiny muted" style="margin-bottom:10px">
        ${ai.ai_enabled
          ? `Powered by <span class="chip accent">${esc(ai.model)}</span>`
          : "No API key found, so suggestions come from the built-in offline planner. Set ANTHROPIC_API_KEY and restart to use Claude."}
      </p>

      <div class="agent-row">
        <div class="grow">
          <strong>Planner</strong>
          <span class="blurb">Drafts milestones for this goal, each with its first steps.</span>
        </div>
        <button class="btn small primary" data-action="run-planner" data-id="${goal.id}" ${planning ? "disabled" : ""}>
          ${planning ? '<span class="spinner"></span>' : ""}Plan
        </button>
      </div>

      <div class="agent-row">
        <div class="grow">
          <strong>Breakdown</strong>
          <span class="blurb">Splits a single milestone into steps. Use "Suggest steps" on any milestone.</span>
        </div>
      </div>

      <div class="agent-row">
        <div class="grow">
          <strong>Coach</strong>
          <span class="blurb">Reads the whole goal and names risks and next actions.</span>
        </div>
        <button class="btn small" data-action="run-coach" data-id="${goal.id}" ${reviewing ? "disabled" : ""}>
          ${reviewing ? '<span class="spinner"></span>' : ""}Review
        </button>
      </div>
    </div>

    ${state.review ? reviewCard(state.review) : ""}`;
}

function reviewCard(review) {
  return `
    <div class="card review">
      <div style="display:flex;align-items:center;gap:8px">
        <h2 style="font-size:15px">Coach review</h2>
        <span class="spacer" style="flex:1"></span>
        <span class="chip ${review.source === "claude" ? "accent" : ""}">
          ${review.source === "claude" ? "Claude" : "offline"}
        </span>
        <button class="btn ghost small" data-action="dismiss-review" title="Dismiss">&times;</button>
      </div>
      ${review.summary ? `<p class="small">${esc(review.summary)}</p>` : ""}
      ${review.risks && review.risks.length ? `
        <div><h4>Risks</h4><ul>${review.risks.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></div>` : ""}
      ${review.next_actions && review.next_actions.length ? `
        <div><h4>Next actions</h4><ul>${review.next_actions.map((a) =>
          `<li><strong>${esc(a.title)}</strong>${a.why ? ` &mdash; ${esc(a.why)}` : ""}</li>`).join("")}</ul></div>` : ""}
    </div>`;
}

/* --- rendering: proposal modal ------------------------------------------ */

function renderProposal() {
  const proposal = state.proposal;
  if (!proposal) return "";
  const isPlan = proposal.kind === "plan";
  const items = isPlan ? proposal.milestones : proposal.steps;

  const rows = items.map((item, index) => `
    <div class="proposal">
      <label>
        <input type="checkbox" data-action="toggle-proposal" data-index="${index}" ${item._keep ? "checked" : ""}>
        <span>
          <strong>${esc(item.title)}</strong>
          ${item.description ? `<div class="small muted">${esc(item.description)}</div>` : ""}
        </span>
      </label>
      ${isPlan && item.steps && item.steps.length ? `
        <ul class="sub">${item.steps.map((s) => `<li>&middot; ${esc(s.title)}</li>`).join("")}</ul>` : ""}
    </div>`).join("");

  const keptCount = items.filter((i) => i._keep).length;

  return `
    <div class="modal-backdrop" data-action="close-proposal-backdrop">
      <div class="modal" role="dialog" aria-modal="true" aria-label="Agent suggestion">
        <header>
          <div style="display:flex;align-items:center;gap:8px">
            <h2 style="font-size:16px">${isPlan ? "Proposed milestones" : "Proposed steps"}</h2>
            <span class="spacer" style="flex:1"></span>
            <span class="chip ${proposal.source === "claude" ? "accent" : ""}">
              ${proposal.source === "claude" ? "Claude" : "offline template"}
            </span>
          </div>
          ${proposal.rationale ? `<p class="small muted" style="margin-top:6px">${esc(proposal.rationale)}</p>` : ""}
        </header>
        <div class="body">
          ${items.length ? rows : '<p class="muted small">The agent returned nothing to add.</p>'}
          <p class="tiny muted">Untick anything you do not want. Nothing is saved until you add it.</p>
        </div>
        <footer>
          <button class="btn ghost" data-action="close-proposal">Discard</button>
          <button class="btn primary" data-action="apply-proposal" ${keptCount === 0 || state.busy.apply ? "disabled" : ""}>
            ${state.busy.apply ? '<span class="spinner"></span>' : ""}
            Add ${keptCount} ${isPlan ? "milestone" : "step"}${keptCount === 1 ? "" : "s"}
          </button>
        </footer>
      </div>
    </div>`;
}

/* --- top-level render ---------------------------------------------------- */

function render() {
  if (!state.booted) {
    root.innerHTML = '<div class="auth-wrap"><span class="spinner" style="color:var(--accent)"></span></div>';
    return;
  }
  if (!state.token || !state.user) {
    renderAuth();
    return;
  }
  if (state.goalId !== null) renderGoal();
  else renderBoard();

  if (state.proposal) root.insertAdjacentHTML("beforeend", renderProposal());
}

/* --- actions ------------------------------------------------------------- */

async function guard(key, fn) {
  if (key) { state.busy[key] = true; render(); }
  try {
    await fn();
  } catch (err) {
    if (err.message !== "unauthorized") toast(err.message, true);
  } finally {
    if (key) delete state.busy[key];
    render();
  }
}

const actions = {
  "toggle-auth": () => {
    state.authMode = state.authMode === "login" ? "register" : "login";
    state.authError = "";
    render();
  },

  "sign-out": () => signOut(),

  "go-board": () => {
    state.goalId = null;
    state.review = null;
    state.editing = {};
    state.adding = {};
    render();
  },

  "open-goal": (el) => {
    state.goalId = Number(el.dataset.id);
    state.review = null;
    render();
  },

  "show-add-goal": () => { state.adding.goal = true; render(); },
  "show-add-milestone": (el) => { state.adding[`milestone:${el.dataset.id}`] = true; render(); },
  "show-add-step": (el) => { state.adding[`step:${el.dataset.id}`] = true; render(); },

  "cancel-form": (el) => {
    delete state.adding[el.dataset.key];
    delete state.editing[el.dataset.key];
    render();
  },

  "edit-goal": (el) => { state.editing[`goal:${el.dataset.id}`] = true; render(); },
  "edit-milestone": (el) => { state.editing[`milestone:${el.dataset.id}`] = true; render(); },
  "edit-step": (el) => { state.editing[`step:${el.dataset.id}`] = true; render(); },

  "delete-goal": (el) => {
    if (!confirm("Delete this goal with all its milestones and steps?")) return;
    const id = Number(el.dataset.id);
    guard("", async () => {
      await api(`/api/goals/${id}`, { method: "DELETE" });
      state.goals = state.goals.filter((g) => g.id !== id);
      state.goalId = null;
      toast("Goal deleted");
    });
  },

  "delete-milestone": (el) => {
    if (!confirm("Delete this milestone and its steps?")) return;
    guard("", async () => {
      await api(`/api/milestones/${el.dataset.id}`, { method: "DELETE" });
      applyGoal(await api(`/api/goals/${state.goalId}`));
      toast("Milestone deleted");
    });
  },

  "delete-step": (el) => guard("", async () => {
    await api(`/api/steps/${el.dataset.id}`, { method: "DELETE" });
    applyGoal(await api(`/api/goals/${state.goalId}`));
  }),

  "run-planner": (el) => {
    const goalId = Number(el.dataset.id);
    guard("planner", async () => {
      const result = await api("/api/agents/plan", {
        method: "POST",
        body: { goal_id: goalId, milestone_count: 4 },
      });
      result.milestones.forEach((m) => { m._keep = true; });
      state.proposal = { kind: "plan", goalId, ...result };
    });
  },

  "run-breakdown": (el) => {
    const milestoneId = Number(el.dataset.id);
    guard(`breakdown:${milestoneId}`, async () => {
      const result = await api("/api/agents/breakdown", {
        method: "POST",
        body: { milestone_id: milestoneId, step_count: 4 },
      });
      result.steps.forEach((s) => { s._keep = true; });
      state.proposal = { kind: "breakdown", milestoneId, ...result };
    });
  },

  "run-coach": (el) => {
    const goalId = Number(el.dataset.id);
    guard("coach", async () => {
      state.review = await api("/api/agents/coach", { method: "POST", body: { goal_id: goalId } });
    });
  },

  "dismiss-review": () => { state.review = null; render(); },

  "open-map": (el) => {
    const kind = el.dataset.kind;
    const id = Number(el.dataset.id);
    guard("", async () => {
      await window.MindMap.open({
        entityType: kind,
        entityId: id,
        label: mapLabel(kind, id) || "Untitled",
        seed: mapSeed(kind, id),
        api,
        onSaved: (saved) => {
          state.maps[`${kind}:${id}`] = {
            entity_type: kind,
            entity_id: id,
            title: saved.title,
            node_count: saved.canvas.nodes.length,
            updated_at: saved.updated_at,
          };
          render();
        },
      });
    });
  },

  "toggle-proposal": (el) => {
    const items = state.proposal.kind === "plan" ? state.proposal.milestones : state.proposal.steps;
    const item = items[Number(el.dataset.index)];
    item._keep = !item._keep;
    render();
  },

  "close-proposal": () => { state.proposal = null; render(); },

  "close-proposal-backdrop": (el, event) => {
    if (event.target === el) { state.proposal = null; render(); }
  },

  "apply-proposal": () => {
    const proposal = state.proposal;
    const strip = (item) => ({
      title: item.title,
      description: item.description || "",
      ...(item.steps ? { steps: item.steps.map((s) => ({ title: s.title, description: s.description || "" })) } : {}),
    });

    guard("apply", async () => {
      let goal;
      if (proposal.kind === "plan") {
        const kept = proposal.milestones.filter((m) => m._keep).map(strip);
        goal = await api("/api/agents/plan/apply", {
          method: "POST",
          body: { goal_id: proposal.goalId, milestones: kept },
        });
        toast(`Added ${kept.length} milestone${kept.length === 1 ? "" : "s"}`);
      } else {
        const kept = proposal.steps.filter((s) => s._keep).map(strip);
        goal = await api("/api/agents/breakdown/apply", {
          method: "POST",
          body: { milestone_id: proposal.milestoneId, steps: kept },
        });
        toast(`Added ${kept.length} step${kept.length === 1 ? "" : "s"}`);
      }
      applyGoal(goal);
      state.proposal = null;
    });
  },
};

/* Status dropdowns fire on change, not click. */
function onStatusChange(el) {
  const { kind, id } = el.dataset;
  const path = { goal: "goals", milestone: "milestones", step: "steps" }[kind];
  guard("", async () => {
    const result = await api(`/api/${path}/${id}`, {
      method: "PATCH",
      body: { status: el.value },
    });
    applyGoal(result);
  });
}

const formHandlers = {
  login: (form) => guard("auth", async () => {
    state.authError = "";
    try {
      const result = await api("/api/auth/login", {
        method: "POST",
        body: { email: formGet(form, "email"), password: form.elements.password.value },
      });
      state.token = result.token;
      state.user = result.user;
      localStorage.setItem("gb_token", result.token);
      await loadBoard();
      toast(`Welcome back, ${result.user.name}`);
    } catch (err) {
      state.authError = err.message;
    }
  }),

  register: (form) => guard("auth", async () => {
    state.authError = "";
    try {
      const result = await api("/api/auth/register", {
        method: "POST",
        body: {
          email: formGet(form, "email"),
          name: formGet(form, "name"),
          password: form.elements.password.value,
        },
      });
      state.token = result.token;
      state.user = result.user;
      localStorage.setItem("gb_token", result.token);
      await loadBoard();
      toast("Account created");
    } catch (err) {
      state.authError = err.message;
    }
  }),

  "create-goal": (form) => guard("", async () => {
    const goal = await api("/api/goals", {
      method: "POST",
      body: {
        title: formGet(form, "title"),
        description: formGet(form, "description"),
        target_date: formGet(form, "target_date") || null,
        status: formGet(form, "status") || "not_started",
      },
    });
    applyGoal(goal);
    delete state.adding.goal;
    state.goalId = goal.id;
    toast("Goal created");
  }),

  "update-goal": (form, el) => guard("", async () => {
    const id = Number(el.dataset.id);
    applyGoal(await api(`/api/goals/${id}`, {
      method: "PATCH",
      body: {
        title: formGet(form, "title"),
        description: formGet(form, "description"),
        target_date: formGet(form, "target_date") || null,
        status: formGet(form, "status"),
      },
    }));
    delete state.editing[`goal:${id}`];
  }),

  "create-milestone": (form, el) => guard("", async () => {
    const goalId = Number(el.dataset.id);
    await api(`/api/goals/${goalId}/milestones`, {
      method: "POST",
      body: {
        title: formGet(form, "title"),
        description: formGet(form, "description"),
        due_date: formGet(form, "due_date") || null,
        status: formGet(form, "status") || "not_started",
      },
    });
    applyGoal(await api(`/api/goals/${goalId}`));
    delete state.adding[`milestone:${goalId}`];
  }),

  "update-milestone": (form, el) => guard("", async () => {
    const id = Number(el.dataset.id);
    applyGoal(await api(`/api/milestones/${id}`, {
      method: "PATCH",
      body: {
        title: formGet(form, "title"),
        description: formGet(form, "description"),
        due_date: formGet(form, "due_date") || null,
        status: formGet(form, "status"),
      },
    }));
    delete state.editing[`milestone:${id}`];
  }),

  "create-step": (form, el) => guard("", async () => {
    const milestoneId = Number(el.dataset.id);
    await api(`/api/milestones/${milestoneId}/steps`, {
      method: "POST",
      body: {
        title: formGet(form, "title"),
        description: formGet(form, "description"),
        status: formGet(form, "status") || "not_started",
      },
    });
    applyGoal(await api(`/api/goals/${state.goalId}`));
    delete state.adding[`step:${milestoneId}`];
  }),

  "update-step": (form, el) => guard("", async () => {
    const id = Number(el.dataset.id);
    applyGoal(await api(`/api/steps/${id}`, {
      method: "PATCH",
      body: {
        title: formGet(form, "title"),
        description: formGet(form, "description"),
        status: formGet(form, "status"),
      },
    }));
    delete state.editing[`step:${id}`];
  }),
};

/* --- event wiring -------------------------------------------------------- */

document.addEventListener("click", (event) => {
  const el = event.target.closest("[data-action]");
  if (!el) return;
  if (el.tagName === "SELECT" || el.tagName === "INPUT") return;  // handled on change
  // A submit button carries no data-action, so `closest` lands on its form;
  // form submissions are handled by the submit listener instead.
  const handler = actions[el.dataset.action];
  if (!handler) return;
  event.preventDefault();
  handler(el, event);
});

document.addEventListener("change", (event) => {
  const el = event.target.closest("[data-action]");
  if (!el) return;
  if (el.dataset.action === "set-status") onStatusChange(el);
  else if (el.dataset.action === "toggle-proposal") actions["toggle-proposal"](el, event);
});

document.addEventListener("submit", (event) => {
  const form = event.target.closest("form[data-action]");
  if (!form) return;
  event.preventDefault();
  const handler = formHandlers[form.dataset.action];
  if (handler) handler(form, form);
});

/* Keyboard access for the goal cards and Escape to close the modal. */
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && state.proposal) {
    state.proposal = null;
    render();
    return;
  }
  if (event.key !== "Enter" && event.key !== " ") return;
  const card = event.target.closest('[data-action="open-goal"]');
  if (card) {
    event.preventDefault();
    actions["open-goal"](card);
  }
});

boot();
