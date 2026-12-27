const PALETTE = {
  center: 0xeef4f7,
  market: 0xc8f25d,
  company: 0x73b9ff,
  skill: 0xf5c36b,
  point: 0xb6c6d5,
};

const LABEL_COLORS = {
  center: "#eef4f7",
  market: "#eef4f7",
  company: "#b9dcff",
  skill: "#f6d49c",
};

const RING_COLORS = {
  center: 0xeef4f7,
  market: 0xc8f25d,
  company: 0x73b9ff,
  skill: 0xf5c36b,
  point: 0xb6c6d5,
};

const BASE_ROT_Y = 0.35;

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function makeHaloTexture(THREE) {
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 128;
  const ctx = c.getContext("2d");
  const g = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
  g.addColorStop(0, "rgba(255,255,255,1)");
  g.addColorStop(0.16, "rgba(255,255,255,0.82)");
  g.addColorStop(0.4, "rgba(255,255,255,0.24)");
  g.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 128, 128);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = false;
  return tex;
}

function makeRingTexture(THREE) {
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 256;
  const ctx = c.getContext("2d");
  ctx.strokeStyle = "rgba(255,255,255,0.95)";
  ctx.shadowColor = "rgba(255,255,255,0.85)";
  ctx.shadowBlur = 20;
  ctx.lineWidth = 9;
  ctx.beginPath();
  ctx.arc(128, 128, 92, 0, Math.PI * 2);
  ctx.stroke();
  ctx.shadowBlur = 0;
  ctx.strokeStyle = "rgba(255,255,255,0.32)";
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  ctx.arc(128, 128, 112, 0, Math.PI * 2);
  ctx.stroke();
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = false;
  return tex;
}

function makeLabelSprite(THREE, text, color, worldHeight, maxChars, opacity) {
  const label = text.length > maxChars ? text.slice(0, Math.max(1, maxChars - 1)) + "\u2026" : text;
  const fontPx = 40;
  const height = 64;
  const padX = 16;
  const font = "700 " + fontPx + 'px Manrope, "Helvetica Neue", Arial, sans-serif';
  const probe = document.createElement("canvas").getContext("2d");
  probe.font = font;
  const textWidth = Math.ceil(probe.measureText(label).width);
  const width = Math.max(64, textWidth + padX * 2);
  const ratio = 2;
  const c = document.createElement("canvas");
  c.width = width * ratio;
  c.height = height * ratio;
  const ctx = c.getContext("2d");
  ctx.scale(ratio, ratio);
  ctx.font = font;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineJoin = "round";
  ctx.shadowColor = "rgba(0,0,0,0.9)";
  ctx.shadowBlur = 10;
  ctx.shadowOffsetY = 2;
  ctx.strokeStyle = "rgba(4,8,12,0.86)";
  ctx.lineWidth = 6;
  ctx.strokeText(label, width / 2, height / 2 + 1);
  ctx.shadowColor = "transparent";
  ctx.shadowBlur = 0;
  ctx.shadowOffsetY = 0;
  ctx.fillStyle = color;
  ctx.fillText(label, width / 2, height / 2 + 1);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = false;
  const mat = new THREE.SpriteMaterial({
    map: tex,
    transparent: true,
    depthWrite: false,
    depthTest: true,
    opacity,
  });
  const sprite = new THREE.Sprite(mat);
  sprite.scale.set(worldHeight * (width / height), worldHeight, 1);
  return { sprite, tex, mat };
}

export function createMarketScene(options = {}) {
  const { container, canvas, graph, reducedMotion = false, onReady, onSelect, onHover, onError } = options;

  let THREE = null;
  let renderer = null;
  let scene = null;
  let camera = null;
  let world = null;
  let pointsObj = null;
  let selectionSprite = null;
  let highlightLine = null;
  let raycaster = null;
  let pointerVec = null;
  let fitDist = 24;
  let zoomScale = 1;
  let rotY = BASE_ROT_Y;
  let rotX = 0;
  let paused = Boolean(reducedMotion);
  let disposed = false;
  let ready = false;
  let raf = 0;
  let dirty = true;
  let lastTime = 0;
  let inView = true;
  let mouseInside = false;
  let dragging = false;
  let dragMoved = false;
  let activePointer = null;
  let dragStartX = 0;
  let dragStartY = 0;
  let lastX = 0;
  let lastY = 0;
  let selectedId = graph && graph.center ? graph.center.id : null;
  let hoveredRecord = null;
  let hoveredId = null;
  let tooltipShown = false;
  let errorNotified = false;
  let readyNotified = false;
  let resizeObserver = null;
  let intersectionObserver = null;
  let pickables = [];
  let pointNodes = [];
  let nodeRecords = new Map();
  let baseEdges = [];
  const resources = new Set();
  const listeners = [];
  const callbacks = { onReady, onSelect, onHover, onError };

  function own(resource) {
    if (resource) resources.add(resource);
    return resource;
  }

  function invoke(name, args) {
    const fn = callbacks[name];
    if (typeof fn !== "function") return;
    try {
      fn(...args);
    } catch (err) {
      console.warn("Market Atlas callback failed:", err);
    }
  }

  function renderFrame() {
    if (!renderer || !scene || !camera) return;
    dirty = false;
    renderer.render(scene, camera);
  }

  function frame(now) {
    raf = 0;
    if (disposed || !ready) return;
    const animate = !paused && inView && !document.hidden && !dragging && !mouseInside;
    if (animate) {
      const dt = lastTime ? Math.min(0.05, (now - lastTime) / 1000) : 0.016;
      lastTime = now;
      if (world && dt > 0) {
        rotY += dt * 0.12;
        world.rotation.y = rotY;
      }
      renderFrame();
      raf = requestAnimationFrame(frame);
    } else {
      lastTime = 0;
      if (dirty) renderFrame();
    }
  }

  function kick() {
    if (disposed || !ready) return;
    dirty = true;
    if (!raf) raf = requestAnimationFrame(frame);
  }

  function updateCamera() {
    if (!camera) return;
    const d = fitDist * zoomScale;
    const y = d * 0.3;
    const z = Math.sqrt(Math.max(0.01, d * d - y * y));
    camera.position.set(0, y, z);
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();
    dirty = true;
    kick();
  }

  function resize() {
    if (!renderer || !camera || !container) return;
    const width = Math.max(1, container.clientWidth || 600);
    const height = Math.max(1, container.clientHeight || 460);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    const tan = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    const fitV = 8.7 / tan;
    const fitH = 10.9 / (tan * camera.aspect);
    fitDist = Math.max(22, fitV, fitH);
    updateCamera();
  }

  function buildScene() {
    pointNodes = Array.isArray(graph.points) ? graph.points : [];
    baseEdges = Array.isArray(graph.edges) ? graph.edges : [];
    const unitSphere = own(new THREE.SphereGeometry(1, 20, 14));
    const hitGeo = own(new THREE.SphereGeometry(1, 12, 9));
    const haloTexture = own(makeHaloTexture(THREE));
    const ringTexture = own(makeRingTexture(THREE));

    const meshMats = {};
    const haloMats = {};
    ["center", "market", "company", "skill"].forEach((kind) => {
      meshMats[kind] = own(new THREE.MeshBasicMaterial({ color: PALETTE[kind] }));
      const opacity = kind === "center" ? 0.65 : kind === "market" ? 0.52 : kind === "company" ? 0.4 : 0.34;
      haloMats[kind] = own(new THREE.SpriteMaterial({
        map: haloTexture,
        color: PALETTE[kind],
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        opacity,
      }));
    });
    const hitMat = own(new THREE.MeshBasicMaterial({
      transparent: true, opacity: 0, depthWrite: false, colorWrite: false,
    }));

    const center = graph.center;
    if (center) {
      const cageGeo = own(new THREE.IcosahedronGeometry(0.72, 1));
      const cageMat = own(new THREE.MeshBasicMaterial({
        color: PALETTE.market, wireframe: true, transparent: true, opacity: 0.26, depthWrite: false,
      }));
      const cage = new THREE.Mesh(cageGeo, cageMat);
      cage.position.set(center.x || 0, center.y || 0, center.z || 0);
      world.add(cage);
    }

    const structural = [
      graph.center,
      ...(graph.markets || []),
      ...(graph.companies || []),
      ...(graph.skills || []),
    ].filter(Boolean);

    structural.forEach((node) => {
      let radius;
      let haloSize;
      let labelHeight;
      let labelOpacity = 0.96;
      let maxChars;
      if (node.kind === "center") {
        radius = 0.44;
        haloSize = 4.8;
        labelHeight = 0.52;
        maxChars = 18;
      } else if (node.kind === "market") {
        radius = 0.26 + Math.min(0.12, Math.sqrt(Math.max(1, node.value || 0)) * 0.006);
        haloSize = 2.6;
        labelHeight = 0.46;
        maxChars = 16;
      } else if (node.kind === "company") {
        radius = 0.17 + Math.min(0.12, (node.sampled || 0) * 0.025);
        haloSize = 1.35 + Math.min(0.55, (node.sampled || 0) * 0.05);
        labelHeight = 0.38;
        labelOpacity = 0.9;
        maxChars = 22;
      } else {
        radius = 0.12 + Math.min(0.14, Math.sqrt(Math.max(0, node.sampled || 0)) * 0.02);
        haloSize = 1.1 + Math.min(0.4, Math.sqrt(Math.max(0, node.sampled || 0)) * 0.04);
        labelHeight = 0.33;
        labelOpacity = 0.82;
        maxChars = 18;
      }
      const x = node.x || 0;
      const y = node.y || 0;
      const z = node.z || 0;

      const mesh = new THREE.Mesh(unitSphere, meshMats[node.kind] || meshMats.company);
      mesh.position.set(x, y, z);
      mesh.scale.setScalar(radius);
      world.add(mesh);

      const halo = new THREE.Sprite(haloMats[node.kind] || haloMats.company);
      halo.position.set(x, y, z);
      halo.scale.setScalar(haloSize);
      halo.renderOrder = 1;
      world.add(halo);

      const hit = new THREE.Mesh(hitGeo, hitMat);
      hit.position.set(x, y, z);
      hit.scale.setScalar(Math.max(node.kind === "center" ? 0.8 : 0.55, radius * 1.9));
      hit.userData.nodeId = node.id;
      world.add(hit);
      pickables.push(hit);
      nodeRecords.set(node.id, { node, mesh, halo, radius, haloSize });

      if (node.kind !== "skill" || (node.sampled || 0) > 0) {
        const label = makeLabelSprite(
          THREE,
          node.label || node.id,
          LABEL_COLORS[node.kind] || "#eef4f7",
          labelHeight,
          maxChars,
          labelOpacity
        );
        own(label.tex);
        own(label.mat);
        label.sprite.position.set(x, y + radius + labelHeight * 0.5 + 0.12, z);
        label.sprite.renderOrder = 2;
        world.add(label.sprite);
      }
    });

    if (pointNodes.length) {
      const positions = new Float32Array(pointNodes.length * 3);
      pointNodes.forEach((point, index) => {
        positions[index * 3] = point.x || 0;
        positions[index * 3 + 1] = point.y || 0;
        positions[index * 3 + 2] = point.z || 0;
      });
      const pointsGeo = own(new THREE.BufferGeometry());
      pointsGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
      const pointsMat = own(new THREE.PointsMaterial({
        color: PALETTE.point,
        size: 0.085,
        sizeAttenuation: true,
        transparent: true,
        opacity: 0.58,
        depthWrite: false,
      }));
      pointsObj = new THREE.Points(pointsGeo, pointsMat);
      pointsObj.frustumCulled = false;
      world.add(pointsObj);
    }

    const edgePositions = { market: [], "market-company": [], "company-skill": [] };
    baseEdges.forEach((edge) => {
      const a = graph.byId.get(edge.source);
      const b = graph.byId.get(edge.target);
      if (!a || !b) return;
      const list = edgePositions[edge.kind] || edgePositions["market-company"];
      list.push(a.x || 0, a.y || 0, a.z || 0, b.x || 0, b.y || 0, b.z || 0);
    });
    const edgeStyles = {
      market: { color: PALETTE.market, opacity: 0.36 },
      "market-company": { color: PALETTE.company, opacity: 0.25 },
      "company-skill": { color: PALETTE.skill, opacity: 0.16 },
    };
    Object.keys(edgePositions).forEach((kind) => {
      const list = edgePositions[kind];
      if (!list.length) return;
      const geo = own(new THREE.BufferGeometry());
      geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(list), 3));
      const style = edgeStyles[kind];
      const mat = own(new THREE.LineBasicMaterial({
        color: style.color,
        transparent: true,
        opacity: style.opacity,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      }));
      const lines = new THREE.LineSegments(geo, mat);
      lines.frustumCulled = false;
      world.add(lines);
    });

    const marketById = new Map((graph.markets || []).map((market) => [market.id, market]));
    const constellation = [];
    pointNodes.forEach((point) => {
      if (!point.code) return;
      const market = marketById.get("market:" + point.code);
      if (!market) return;
      constellation.push(
        point.x || 0, point.y || 0, point.z || 0,
        market.x || 0, market.y || 0, market.z || 0
      );
    });
    if (constellation.length) {
      const geo = own(new THREE.BufferGeometry());
      geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(constellation), 3));
      const mat = own(new THREE.LineBasicMaterial({
        color: 0x9fb3c8,
        transparent: true,
        opacity: 0.055,
        depthWrite: false,
      }));
      const lines = new THREE.LineSegments(geo, mat);
      lines.frustumCulled = false;
      world.add(lines);
    }

    [4.35, 6.35, 9.25].forEach((radius, ringIndex) => {
      const pts = [];
      const segments = 128;
      for (let i = 0; i <= segments; i += 1) {
        const angle = (i / segments) * Math.PI * 2;
        pts.push(new THREE.Vector3(Math.cos(angle) * radius, -1.55, Math.sin(angle) * radius));
      }
      const geo = own(new THREE.BufferGeometry().setFromPoints(pts));
      const mat = own(new THREE.LineBasicMaterial({
        color: 0x9fb3c8,
        transparent: true,
        opacity: ringIndex === 2 ? 0.07 : 0.1,
        depthWrite: false,
      }));
      const loop = new THREE.LineLoop(geo, mat);
      world.add(loop);
    });

    const selMat = own(new THREE.SpriteMaterial({
      map: ringTexture,
      transparent: true,
      depthWrite: false,
      depthTest: false,
      blending: THREE.AdditiveBlending,
      opacity: 0.9,
    }));
    selectionSprite = new THREE.Sprite(selMat);
    selectionSprite.visible = false;
    selectionSprite.renderOrder = 4;
    world.add(selectionSprite);

    const highlightGeo = own(new THREE.BufferGeometry());
    const highlightMat = own(new THREE.LineBasicMaterial({
      color: 0xffffff,
      transparent: true,
      opacity: 0.78,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    }));
    highlightLine = new THREE.LineSegments(highlightGeo, highlightMat);
    highlightLine.frustumCulled = false;
    highlightLine.renderOrder = 3;
    highlightLine.visible = false;
    world.add(highlightLine);
  }

  function applySelection(id) {
    selectedId = id || null;
    if (!ready || !selectionSprite || !highlightLine) {
      dirty = true;
      kick();
      return;
    }
    const node = selectedId ? graph.byId.get(selectedId) : null;
    if (!node) {
      selectionSprite.visible = false;
      highlightLine.visible = false;
      dirty = true;
      kick();
      return;
    }
    selectionSprite.visible = true;
    selectionSprite.position.set(node.x || 0, node.y || 0, node.z || 0);
    const ringScales = { center: 5.4, market: 3.6, company: 2.4, skill: 2.1, point: 1.05 };
    selectionSprite.scale.setScalar(ringScales[node.kind] || 1.6);
    selectionSprite.material.color.setHex(RING_COLORS[node.kind] || 0xeef4f7);

    const positions = [];
    baseEdges.forEach((edge) => {
      if (edge.source !== selectedId && edge.target !== selectedId) return;
      const a = graph.byId.get(edge.source);
      const b = graph.byId.get(edge.target);
      if (!a || !b) return;
      positions.push(a.x || 0, a.y || 0, a.z || 0, b.x || 0, b.y || 0, b.z || 0);
    });
    highlightLine.geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(positions), 3));
    highlightLine.visible = positions.length > 0;
    dirty = true;
    kick();
  }

  function pickAt(clientX, clientY) {
    if (!ready || !renderer || !camera || !canvas || !raycaster || !pointerVec) return null;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    pointerVec.set(
      ((clientX - rect.left) / rect.width) * 2 - 1,
      -((clientY - rect.top) / rect.height) * 2 + 1
    );
    raycaster.setFromCamera(pointerVec, camera);
    world.updateMatrixWorld(true);
    const hits = raycaster.intersectObjects(pickables, false);
    if (hits.length) {
      const id = hits[0].object.userData.nodeId;
      return graph.byId.get(id) || null;
    }
    if (pointsObj && pointNodes.length) {
      raycaster.params.Points.threshold = 0.18;
      const pointHits = raycaster.intersectObject(pointsObj, false);
      if (pointHits.length) return pointNodes[pointHits[0].index] || null;
    }
    return null;
  }

  function clearHover() {
    if (hoveredRecord) {
      hoveredRecord.mesh.scale.setScalar(hoveredRecord.radius);
      hoveredRecord.halo.scale.setScalar(hoveredRecord.haloSize);
      hoveredRecord = null;
      dirty = true;
      kick();
    }
    hoveredId = null;
    if (tooltipShown) {
      tooltipShown = false;
      invoke("onHover", [null, 0, 0]);
    }
    if (canvas) canvas.style.cursor = "";
  }

  function updateHover(event) {
    if (!ready || !canvas) return;
    const node = pickAt(event.clientX, event.clientY);
    const record = node ? nodeRecords.get(node.id) || null : null;
    if (record !== hoveredRecord) {
      if (hoveredRecord) {
        hoveredRecord.mesh.scale.setScalar(hoveredRecord.radius);
        hoveredRecord.halo.scale.setScalar(hoveredRecord.haloSize);
      }
      hoveredRecord = record;
      if (record) {
        record.mesh.scale.setScalar(record.radius * 1.28);
        record.halo.scale.setScalar(record.haloSize * 1.25);
      }
      dirty = true;
      kick();
    }
    hoveredId = node ? node.id : null;
    canvas.style.cursor = node ? "pointer" : "";
    if (node) {
      tooltipShown = true;
      invoke("onHover", [node, event.clientX, event.clientY]);
    } else if (tooltipShown) {
      tooltipShown = false;
      invoke("onHover", [null, 0, 0]);
    }
  }

  function onPointerDown(event) {
    if (!ready) return;
    if (event.pointerType === "mouse" && event.button !== 0) return;
    activePointer = event.pointerId;
    dragStartX = lastX = event.clientX;
    dragStartY = lastY = event.clientY;
    dragging = true;
    dragMoved = false;
    try { canvas.setPointerCapture(event.pointerId); } catch (err) { /* ignore */ }
  }

  function onPointerMove(event) {
    if (!ready) return;
    if (activePointer === event.pointerId && dragging) {
      const dx = event.clientX - lastX;
      const dy = event.clientY - lastY;
      lastX = event.clientX;
      lastY = event.clientY;
      if (!dragMoved && Math.hypot(event.clientX - dragStartX, event.clientY - dragStartY) > 4) {
        dragMoved = true;
        clearHover();
        canvas.style.cursor = "grabbing";
      }
      if (dragMoved) {
        rotY += dx * 0.0065;
        rotX = clamp(rotX + dy * 0.0035, -0.48, 0.48);
        if (world) world.rotation.set(rotX, rotY, 0);
        dirty = true;
        kick();
      }
      return;
    }
    if (event.pointerType === "touch" || activePointer !== null) return;
    updateHover(event);
  }

  function endDrag(event, cancelled) {
    if (activePointer !== event.pointerId) return;
    const wasClick = !dragMoved && !cancelled;
    activePointer = null;
    dragging = false;
    dragMoved = false;
    try {
      if (canvas.hasPointerCapture && canvas.hasPointerCapture(event.pointerId)) {
        canvas.releasePointerCapture(event.pointerId);
      }
    } catch (err) { /* ignore */ }
    if (wasClick) {
      const node = pickAt(event.clientX, event.clientY);
      if (node) {
        applySelection(node.id);
        invoke("onSelect", [node.id]);
      }
    }
    if (!cancelled && event.pointerType !== "touch") updateHover(event);
    else if (canvas) canvas.style.cursor = "";
    kick();
  }

  function onPointerUp(event) {
    endDrag(event, false);
  }

  function onPointerCancel(event) {
    endDrag(event, true);
  }

  function onPointerEnter(event) {
    if (event.pointerType === "touch") return;
    mouseInside = true;
    updateHover(event);
  }

  function onPointerLeave(event) {
    if (event.pointerType === "touch") return;
    mouseInside = false;
    clearHover();
    kick();
  }

  function onContextLost(event) {
    event.preventDefault();
    if (disposed || errorNotified) return;
    errorNotified = true;
    invoke("onError", [new Error("WebGL context lost")]);
  }

  function onVisibilityChange() {
    if (!document.hidden) kick();
  }

  function listen(target, type, handler, opts) {
    target.addEventListener(type, handler, opts);
    listeners.push({ target, type, handler, opts });
  }

  function attachEvents() {
    listen(canvas, "pointerdown", onPointerDown, { passive: true });
    listen(canvas, "pointermove", onPointerMove, { passive: true });
    listen(canvas, "pointerup", onPointerUp, { passive: true });
    listen(canvas, "pointercancel", onPointerCancel, { passive: true });
    listen(canvas, "pointerenter", onPointerEnter, { passive: true });
    listen(canvas, "pointerleave", onPointerLeave, { passive: true });
    listen(canvas, "webglcontextlost", onContextLost, false);
    listen(document, "visibilitychange", onVisibilityChange);
    listen(window, "resize", resize, { passive: true });

    if (typeof ResizeObserver !== "undefined" && container) {
      resizeObserver = new ResizeObserver(resize);
      resizeObserver.observe(container);
    }
    if (typeof IntersectionObserver !== "undefined" && container) {
      intersectionObserver = new IntersectionObserver((entries) => {
        const entry = entries[0];
        inView = entry ? entry.isIntersecting : true;
        kick();
      }, { threshold: 0.05 });
      intersectionObserver.observe(container);
    }
  }

  function releaseRuntime() {
    if (raf) {
      cancelAnimationFrame(raf);
      raf = 0;
    }
    listeners.splice(0).forEach(({ target, type, handler, opts }) => {
      try { target.removeEventListener(type, handler, opts); } catch (err) { /* ignore */ }
    });
    if (resizeObserver) {
      try { resizeObserver.disconnect(); } catch (err) { /* ignore */ }
      resizeObserver = null;
    }
    if (intersectionObserver) {
      try { intersectionObserver.disconnect(); } catch (err) { /* ignore */ }
      intersectionObserver = null;
    }
    resources.forEach((resource) => {
      try { resource.dispose(); } catch (err) { /* ignore */ }
    });
    resources.clear();
    if (renderer) {
      try { renderer.dispose(); } catch (err) { /* ignore */ }
      try { if (renderer.forceContextLoss) renderer.forceContextLoss(); } catch (err) { /* ignore */ }
      renderer = null;
    }
    scene = null;
    camera = null;
    world = null;
    pointsObj = null;
    selectionSprite = null;
    highlightLine = null;
    raycaster = null;
    pointerVec = null;
    pickables = [];
    pointNodes = [];
    nodeRecords = new Map();
    baseEdges = [];
    hoveredRecord = null;
    hoveredId = null;
    tooltipShown = false;
    ready = false;
  }

  function select(id) {
    selectedId = id || null;
    if (ready) applySelection(selectedId);
  }

  function reset() {
    rotY = BASE_ROT_Y;
    rotX = 0;
    zoomScale = 1;
    if (world) world.rotation.set(rotX, rotY, 0);
    updateCamera();
    kick();
  }

  function zoom(factor) {
    const value = Number(factor);
    if (!Number.isFinite(value) || value <= 0) return;
    zoomScale = clamp(zoomScale * value, 0.62, 1.55);
    updateCamera();
    kick();
  }

  function setPaused(value) {
    paused = Boolean(value);
    if (!paused) {
      lastTime = 0;
      kick();
    }
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    releaseRuntime();
  }

  function webglAvailable() {
    try {
      const probe = document.createElement("canvas");
      const gl = probe.getContext("webgl2") || probe.getContext("webgl") || probe.getContext("experimental-webgl");
      if (!gl) return false;
      const lose = gl.getExtension("WEBGL_lose_context");
      if (lose) lose.loseContext();
      return true;
    } catch (err) {
      return false;
    }
  }

  async function boot() {
    try {
      if (!webglAvailable()) throw new Error("WebGL unavailable");
      const threeUrl = new URL("./vendor/three.module.min.js", import.meta.url).href;
      const mod = await import(threeUrl);
      if (disposed) return;
      THREE = mod;
      if (!container || !canvas) throw new Error("Atlas canvas unavailable");
      renderer = new THREE.WebGLRenderer({
        canvas,
        antialias: true,
        alpha: true,
        powerPreference: "high-performance",
      });
      renderer.setClearColor(0x000000, 0);
      scene = new THREE.Scene();
      camera = new THREE.PerspectiveCamera(42, 1, 0.1, 220);
      world = new THREE.Group();
      world.rotation.set(rotX, rotY, 0);
      scene.add(world);
      buildScene();
      raycaster = new THREE.Raycaster();
      pointerVec = new THREE.Vector2();
      attachEvents();
      ready = true;
      resize();
      applySelection(selectedId || (graph && graph.center ? graph.center.id : null));
      renderFrame();
      if (!readyNotified) {
        readyNotified = true;
        invoke("onReady", []);
      }
      kick();
    } catch (err) {
      if (disposed) return;
      releaseRuntime();
      if (!errorNotified) {
        errorNotified = true;
        invoke("onError", [err]);
      }
    }
  }

  const controls = { select, reset, zoom, setPaused, dispose };
  boot();
  return controls;
}
