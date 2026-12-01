/* Mind map editor: an SVG canvas of draggable nodes and the links between
   them. Exposes a single global, MindMap, which web/app.js drives.

   MindMap.open({ entityType, entityId, label, seed, onSaved })
     entityType  "goal" | "milestone" | "step"
     seed        optional [{ text, children: [{ text }] }] used to build a
                 starter map when the item has none saved yet
*/

"use strict";

window.MindMap = (function () {
  const NODE_W = 150;
  const NODE_H = 46;
  const COLORS = ["slate", "accent", "blue", "green", "amber"];

  let state = null;   // null when the editor is closed
  let host = null;    // the overlay element
  let drag = null;    // in-flight pointer drag

  /* --- helpers ---------------------------------------------------------- */

  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));

  let idCounter = 0;
  function newId() {
    idCounter += 1;
    return `n${Date.now().toString(36)}${idCounter}`;
  }

  function node(id) {
    return state.canvas.nodes.find((n) => n.id === id) || null;
  }

  function childrenOf(id) {
    return state.canvas.edges.filter((e) => e.source === id).map((e) => e.target);
  }

  function parentOf(id) {
    const edge = state.canvas.edges.find((e) => e.target === id);
    return edge ? edge.source : null;
  }

  function descendants(id, seen = new Set()) {
    for (const child of childrenOf(id)) {
      if (seen.has(child)) continue;   // tolerate cross-links without looping
      seen.add(child);
      descendants(child, seen);
    }
    return seen;
  }

  function markDirty() {
    state.dirty = true;
    render();
  }

  /* --- building and layout ---------------------------------------------- */

  function buildFromSeed(label, seed) {
    const nodes = [{ id: newId(), text: label || "Untitled", x: 0, y: 0, color: "accent" }];
    const edges = [];
    const root = nodes[0].id;

    (seed || []).forEach((branch) => {
      const branchId = newId();
      nodes.push({ id: branchId, text: branch.text || "", x: 0, y: 0, color: "blue" });
      edges.push({ source: root, target: branchId });
      (branch.children || []).forEach((leaf) => {
        const leafId = newId();
        nodes.push({ id: leafId, text: leaf.text || "", x: 0, y: 0, color: "slate" });
        edges.push({ source: branchId, target: leafId });
      });
    });

    return { nodes, edges };
  }

  /* Radial-ish tree layout: depth drives x, leaf order drives y. Keeps the
     map readable after structural edits without fighting manual drags, which
     the user triggers explicitly via "Tidy up". */
  function autoLayout() {
    const { nodes, edges } = state.canvas;
    if (!nodes.length) return;

    const hasParent = new Set(edges.map((e) => e.target));
    const roots = nodes.filter((n) => !hasParent.has(n.id));
    const order = roots.length ? roots : [nodes[0]];

    const placed = new Set();
    let row = 0;

    const walk = (id, depth) => {
      if (placed.has(id)) return;
      placed.add(id);
      const kids = childrenOf(id).filter((k) => !placed.has(k));
      if (!kids.length) {
        const n = node(id);
        if (n) { n.x = depth * (NODE_W + 70); n.y = row * (NODE_H + 22); }
        row += 1;
        return;
      }
      const first = row;
      kids.forEach((kid) => walk(kid, depth + 1));
      const n = node(id);
      if (n) {
        n.x = depth * (NODE_W + 70);
        n.y = ((first + row - 1) / 2) * (NODE_H + 22);
      }
    };

    order.forEach((root) => walk(root.id, 0));
    // Anything unreachable (a node whose only links are cross-links) still
    // needs a position.
    nodes.filter((n) => !placed.has(n.id)).forEach((n) => {
      n.x = 0; n.y = row * (NODE_H + 22); row += 1;
    });
  }

  function fitToView() {
    const nodes = state.canvas.nodes;
    if (!nodes.length) { state.view = { x: 0, y: 0, scale: 1 }; return; }
    const xs = nodes.map((n) => n.x);
    const ys = nodes.map((n) => n.y);
    state.bounds = {
      minX: Math.min(...xs) - 40,
      minY: Math.min(...ys) - 40,
      maxX: Math.max(...xs) + NODE_W + 40,
      maxY: Math.max(...ys) + NODE_H + 40,
    };
  }

  /* --- editing operations ----------------------------------------------- */

  function addChild(parentId) {
    const parent = node(parentId);
    if (!parent) return;
    const id = newId();
    const siblings = childrenOf(parentId).length;
    state.canvas.nodes.push({
      id,
      text: "",
      x: parent.x + NODE_W + 70,
      y: parent.y + siblings * (NODE_H + 22),
      color: "slate",
    });
    state.canvas.edges.push({ source: parentId, target: id });
    state.selected = id;
    state.editingText = id;
    markDirty();
  }

  function addSibling(id) {
    const parent = parentOf(id);
    if (!parent) return addFloating();
    addChild(parent);
  }

  function addFloating() {
    const id = newId();
    const lowest = state.canvas.nodes.reduce((m, n) => Math.max(m, n.y), 0);
    state.canvas.nodes.push({
      id, text: "", x: 0, y: lowest + NODE_H + 22, color: "slate",
    });
    state.selected = id;
    state.editingText = id;
    markDirty();
  }

  function removeNode(id) {
    // A node's subtree goes with it, which is what "delete branch" means on a
    // mind map. Cross-links into the subtree are dropped too.
    const doomed = descendants(id);
    doomed.add(id);
    state.canvas.nodes = state.canvas.nodes.filter((n) => !doomed.has(n.id));
    state.canvas.edges = state.canvas.edges.filter(
      (e) => !doomed.has(e.source) && !doomed.has(e.target)
    );
    if (doomed.has(state.selected)) state.selected = null;
    markDirty();
  }

  function cycleColor(id) {
    const n = node(id);
    if (!n) return;
    n.color = COLORS[(COLORS.indexOf(n.color) + 1) % COLORS.length];
    markDirty();
  }

  function linkMode(id) {
    if (state.linking && state.linking !== id) {
      const source = state.linking;
      const exists = state.canvas.edges.some(
        (e) => (e.source === source && e.target === id) ||
               (e.source === id && e.target === source)
      );
      if (!exists && source !== id) {
        state.canvas.edges.push({ source, target: id });
        state.dirty = true;
      }
      state.linking = null;
    } else {
      state.linking = id;
    }
    render();
  }

  /* --- rendering -------------------------------------------------------- */

  function edgePath(a, b) {
    const x1 = a.x + NODE_W;
    const y1 = a.y + NODE_H / 2;
    const x2 = b.x;
    const y2 = b.y + NODE_H / 2;
    const mid = (x1 + x2) / 2;
    return `M ${x1} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2} ${y2}`;
  }

  function render() {
    if (!state) return;
    fitToView();
    const { minX, minY, maxX, maxY } = state.bounds || { minX: 0, minY: 0, maxX: 600, maxY: 400 };
    const viewBox = `${minX} ${minY} ${Math.max(maxX - minX, 320)} ${Math.max(maxY - minY, 220)}`;

    const edges = state.canvas.edges.map((e) => {
      const a = node(e.source);
      const b = node(e.target);
      if (!a || !b) return "";
      return `<path class="mm-edge" d="${edgePath(a, b)}" />`;
    }).join("");

    const nodes = state.canvas.nodes.map((n) => {
      const selected = n.id === state.selected;
      const linking = n.id === state.linking;
      const label = n.text || "Untitled";
      return `
        <g class="mm-node ${n.color}${selected ? " selected" : ""}${linking ? " linking" : ""}"
           data-id="${esc(n.id)}" transform="translate(${n.x},${n.y})">
          <rect width="${NODE_W}" height="${NODE_H}" rx="10" />
          <foreignObject width="${NODE_W}" height="${NODE_H}">
            <div xmlns="http://www.w3.org/1999/xhtml" class="mm-label">${esc(label)}</div>
          </foreignObject>
        </g>`;
    }).join("");

    const selected = state.selected ? node(state.selected) : null;

    host.innerHTML = `
      <div class="mm-shell" role="dialog" aria-modal="true" aria-label="Mind map editor">
        <header class="mm-head">
          <div class="grow">
            <h2>Mind map</h2>
            <p class="tiny muted">${esc(state.label)}</p>
          </div>
          ${state.dirty ? '<span class="chip amber-chip">Unsaved</span>' : ""}
          ${state.savedAt && !state.dirty ? '<span class="chip done">Saved</span>' : ""}
          <button class="btn small" data-mm="tidy">Tidy up</button>
          <button class="btn small primary" data-mm="save" ${state.saving ? "disabled" : ""}>
            ${state.saving ? '<span class="spinner"></span>' : ""}Save
          </button>
          <button class="btn ghost small" data-mm="close" title="Close">&times;</button>
        </header>

        <div class="mm-toolbar">
          <button class="btn small" data-mm="add-child" ${selected ? "" : "disabled"}>+ Child</button>
          <button class="btn small" data-mm="add-sibling" ${selected ? "" : "disabled"}>+ Sibling</button>
          <button class="btn small" data-mm="add-free">+ Loose node</button>
          <span class="mm-sep"></span>
          <button class="btn small" data-mm="rename" ${selected ? "" : "disabled"}>Rename</button>
          <button class="btn small" data-mm="color" ${selected ? "" : "disabled"}>Colour</button>
          <button class="btn small ${state.linking ? "primary" : ""}" data-mm="link" ${selected ? "" : "disabled"}>
            ${state.linking ? "Pick target…" : "Connect"}
          </button>
          <span class="mm-sep"></span>
          <button class="btn small danger" data-mm="delete" ${selected ? "" : "disabled"}>Delete branch</button>
          <span class="grow"></span>
          <span class="tiny muted">${state.canvas.nodes.length} nodes</span>
        </div>

        <div class="mm-canvas-wrap">
          <svg class="mm-canvas" viewBox="${viewBox}" preserveAspectRatio="xMidYMid meet"
               data-mm="canvas">
            <g>${edges}${nodes}</g>
          </svg>
          ${state.canvas.nodes.length === 0 ? `
            <div class="mm-empty">
              <p>Empty canvas.</p>
              <button class="btn small primary" data-mm="add-free">Add the first node</button>
            </div>` : ""}
        </div>

        <footer class="mm-foot tiny muted">
          Click a node to select it. Drag to move. Double-click to rename.
          ${state.updatedAt ? ` &middot; last saved ${esc(state.updatedAt)}` : ""}
        </footer>
      </div>`;

    if (state.editingText) {
      const id = state.editingText;
      state.editingText = null;
      promptRename(id);
    }
  }

  function promptRename(id) {
    const n = node(id);
    if (!n) return;
    const next = window.prompt("Node text", n.text || "");
    if (next === null) {
      // Cancelling a brand-new empty node removes it again.
      if (!n.text) removeNode(id);
      return;
    }
    n.text = next.trim().slice(0, 200);
    markDirty();
  }

  /* --- pointer handling -------------------------------------------------- */

  function svgPoint(svg, event) {
    const rect = svg.getBoundingClientRect();
    const vb = svg.viewBox.baseVal;
    const scaleX = vb.width / rect.width;
    const scaleY = vb.height / rect.height;
    return {
      x: vb.x + (event.clientX - rect.left) * scaleX,
      y: vb.y + (event.clientY - rect.top) * scaleY,
    };
  }

  function onPointerDown(event) {
    const group = event.target.closest(".mm-node");
    if (!group || !state) return;
    const id = group.dataset.id;
    state.selected = id;

    if (state.linking && state.linking !== id) { linkMode(id); return; }

    const svg = host.querySelector(".mm-canvas");
    const n = node(id);
    if (!svg || !n) { render(); return; }
    const point = svgPoint(svg, event);
    drag = { id, dx: point.x - n.x, dy: point.y - n.y, moved: false };
    render();
  }

  function onPointerMove(event) {
    if (!drag || !state) return;
    const svg = host.querySelector(".mm-canvas");
    const n = node(drag.id);
    if (!svg || !n) return;
    const point = svgPoint(svg, event);
    const nextX = Math.round(point.x - drag.dx);
    const nextY = Math.round(point.y - drag.dy);
    if (nextX !== n.x || nextY !== n.y) {
      n.x = nextX;
      n.y = nextY;
      drag.moved = true;
      state.dirty = true;
      render();
    }
  }

  function onPointerUp() {
    drag = null;
  }

  /* --- persistence ------------------------------------------------------- */

  async function save() {
    state.saving = true;
    render();
    try {
      const result = await state.api(
        `/api/mindmaps/${state.entityType}/${state.entityId}`,
        { method: "PUT", body: { title: state.label, canvas: state.canvas } }
      );
      state.dirty = false;
      state.savedAt = Date.now();
      state.updatedAt = result.updated_at || "";
      if (state.onSaved) state.onSaved(result);
    } finally {
      state.saving = false;
      render();
    }
  }

  const ops = {
    close: () => {
      if (state.dirty && !window.confirm("Close without saving this mind map?")) return;
      destroy();
    },
    save,
    tidy: () => { autoLayout(); markDirty(); },
    "add-child": () => state.selected && addChild(state.selected),
    "add-sibling": () => state.selected && addSibling(state.selected),
    "add-free": addFloating,
    rename: () => state.selected && promptRename(state.selected),
    color: () => state.selected && cycleColor(state.selected),
    link: () => state.selected && linkMode(state.selected),
    delete: () => {
      if (!state.selected) return;
      const count = descendants(state.selected).size;
      const message = count
        ? `Delete this node and its ${count} descendant node(s)?`
        : "Delete this node?";
      if (window.confirm(message)) removeNode(state.selected);
    },
  };

  function onClick(event) {
    const el = event.target.closest("[data-mm]");
    if (!el || !state) return;
    const action = el.dataset.mm;
    if (action === "canvas") {
      if (event.target.closest(".mm-node")) return;
      state.selected = null;
      state.linking = null;
      render();
      return;
    }
    const op = ops[action];
    if (!op) return;
    event.preventDefault();
    op();
  }

  function onDoubleClick(event) {
    const group = event.target.closest(".mm-node");
    if (group && state) promptRename(group.dataset.id);
  }

  function onKeyDown(event) {
    if (!state) return;
    if (event.key === "Escape") {
      if (state.linking) { state.linking = null; return render(); }
      ops.close();
      return;
    }
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName);
    if (typing || !state.selected) return;
    if (event.key === "Tab") { event.preventDefault(); addChild(state.selected); }
    else if (event.key === "Enter") { event.preventDefault(); addSibling(state.selected); }
    else if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      ops.delete();
    }
  }

  /* --- lifecycle --------------------------------------------------------- */

  function destroy() {
    if (host) host.remove();
    document.removeEventListener("pointermove", onPointerMove);
    document.removeEventListener("pointerup", onPointerUp);
    document.removeEventListener("keydown", onKeyDown);
    host = null;
    state = null;
    drag = null;
  }

  async function open({ entityType, entityId, label, seed, api, onSaved }) {
    destroy();

    const existing = await api(`/api/mindmaps/${entityType}/${entityId}`);
    const hasSaved = existing.canvas && existing.canvas.nodes.length > 0;
    const canvas = hasSaved
      ? { nodes: existing.canvas.nodes.map((n) => ({ ...n })), edges: existing.canvas.edges.map((e) => ({ ...e })) }
      : buildFromSeed(label, seed);

    state = {
      entityType, entityId, label, api, onSaved,
      canvas,
      selected: canvas.nodes.length ? canvas.nodes[0].id : null,
      linking: null,
      editingText: null,
      dirty: !hasSaved && canvas.nodes.length > 0,
      saving: false,
      savedAt: null,
      updatedAt: existing.updated_at || "",
      bounds: null,
    };

    if (!hasSaved) autoLayout();

    host = document.createElement("div");
    host.className = "mm-overlay";
    host.addEventListener("click", onClick);
    host.addEventListener("dblclick", onDoubleClick);
    host.addEventListener("pointerdown", onPointerDown);
    document.body.appendChild(host);
    document.addEventListener("pointermove", onPointerMove);
    document.addEventListener("pointerup", onPointerUp);
    document.addEventListener("keydown", onKeyDown);

    render();
  }

  return { open, close: destroy, isOpen: () => state !== null };
})();
