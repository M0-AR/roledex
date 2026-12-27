import { CLUSTERS, MISSIONS } from "./data.js";

const STORAGE_KEY = "roledex_lattice_progress_v1";
const RING_RADIUS = 8.0;
const CHILD_ORBIT = 1.85;

function clusterAngle(index) {
  return -Math.PI / 2 + index * (Math.PI / 3);
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function loadSaved() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    const valid = new Set(MISSIONS.map((m) => m.id));
    return Array.isArray(parsed && parsed.solved)
      ? parsed.solved.filter((id) => valid.has(id))
      : [];
  } catch (error) {
    return [];
  }
}

function save(solved) {
  try {
    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({ solved: [...solved], updatedAt: Date.now() })
    );
  } catch (error) {
    /* Storage can be unavailable in private or embedded contexts. */
  }
}

export function initLattice() {
  const root = document.getElementById("lattice");
  if (!root) return;

  const stage = document.getElementById("lattice-stage");
  const canvas = document.getElementById("lattice-canvas");
  const fallback = document.getElementById("lattice-fallback");
  const fallbackTitle = document.getElementById("lattice-fallback-title");
  const fallbackText = document.getElementById("lattice-fallback-text");
  const fallbackNodes = document.getElementById("lattice-fallback-nodes");
  const chipsEl = document.getElementById("lattice-chips");
  const pauseBtn = document.getElementById("lattice-pause");
  const resetBtn = document.getElementById("lattice-reset");
  const countEl = document.getElementById("lattice-count");
  const statusEl = document.getElementById("lattice-status");
  const stepEl = document.getElementById("lattice-step");
  const clusterEl = document.getElementById("lattice-cluster");
  const promptEl = document.getElementById("lattice-prompt");
  const promptSummaryEl = document.getElementById("lattice-prompt-summary");
  const progressFill = document.getElementById("lattice-progress-fill");
  const optionsEl = document.getElementById("lattice-options");
  const feedbackEl = document.getElementById("lattice-feedback");
  const nextBtn = document.getElementById("lattice-next");
  const completeEl = document.getElementById("lattice-complete");
  const completeCount = document.getElementById("lattice-complete-count");
  const announcer = document.getElementById("lattice-announcer");
  const directoryList = document.getElementById("lattice-directory-list");

  let solved = new Set(loadSaved());
  let activeIndex = MISSIONS.findIndex((mission) => !solved.has(mission.id));
  if (activeIndex === -1) activeIndex = MISSIONS.length;
  let wrongNodeId = null;
  let wrongUntil = 0;
  let wrongTimer = 0;
  let selectionCorrect = false;
  let focusedClusterId = null;
  let disposed = false;

  const motionQuery = window.matchMedia
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : null;
  let pausedByPreference = Boolean(motionQuery && motionQuery.matches);
  let pausedByUser = false;
  let onScreen = true;

  function currentMission() {
    return activeIndex < MISSIONS.length ? MISSIONS[activeIndex] : null;
  }

  function eventuallyPaused() {
    return pausedByPreference || pausedByUser;
  }

  function announce(text) {
    if (!announcer) return;
    announcer.textContent = "";
    window.setTimeout(() => {
      if (!disposed) announcer.textContent = text;
    }, 30);
  }

  let THREE = null;
  let renderer = null;
  let scene = null;
  let camera = null;
  let world = null;
  let raycaster = null;
  let pointer = null;
  let centerNode = null;
  let centerGlow = null;
  let centerRing = null;
  let stars = null;
  let ready = false;
  let contextLost = false;
  let rafId = 0;
  let lastTime = 0;
  let renderNeeded = true;
  let theta = clusterAngle(Math.max(0, Math.min(CLUSTERS.length - 1, activeIndex)));
  let targetTheta = theta;
  let elevation = 0.42;
  let targetElevation = 0.42;
  let zoom = 1;
  let zoomTarget = 1;
  let fitRadius = 28;
  let centerGlowBase = 4.6;
  const clusters = [];
  const hitMeshes = [];
  const glowTextureCache = new Map();
  let stageObserver = null;

  function renderOptions(mission, cluster) {
    optionsEl.textContent = "";
    if (!mission) return;
    cluster.nodes.forEach((node, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "lattice-option";
      button.dataset.nodeId = node.id;
      button.disabled = selectionCorrect;
      if (selectionCorrect && node.id === mission.id) {
        button.classList.add("is-correct");
      }
      const key = document.createElement("span");
      key.className = "lattice-option-key";
      key.textContent = String.fromCharCode(65 + index);
      const copy = document.createElement("span");
      copy.className = "lattice-option-copy";
      const name = document.createElement("strong");
      name.textContent = node.label;
      const summary = document.createElement("small");
      summary.textContent = node.summary;
      copy.append(name, summary);
      button.append(key, copy);
      button.addEventListener("click", () => choose(node.id));
      optionsEl.append(button);
    });
  }

  function renderFallbackNodes(mission, cluster) {
    if (!fallbackNodes) return;
    fallbackNodes.textContent = "";
    const nodes = mission ? cluster.nodes : CLUSTERS.flatMap((item) => item.nodes);
    nodes.forEach((node) => {
      const span = document.createElement("span");
      span.className = "lattice-fallback-node";
      span.textContent = node.label;
      if (solved.has(node.id)) span.classList.add("is-solved");
      if (mission && node.id === mission.id) span.classList.add("is-current");
      span.style.setProperty("--cluster-color", mission ? mission.color : "#c8f25d");
      fallbackNodes.append(span);
    });
  }

  function updateChips(clusterId) {
    if (!chipsEl) return;
    chipsEl.querySelectorAll(".lattice-chip").forEach((chip) => {
      const active = chip.dataset.cluster === clusterId;
      const focused = chip.dataset.cluster === focusedClusterId;
      chip.classList.toggle("is-current", active);
      chip.classList.toggle("is-focused", focused);
      if (active) chip.setAttribute("aria-current", "true");
      else chip.removeAttribute("aria-current");
    });
  }

  function updateDirectory(mission) {
    if (!directoryList) return;
    directoryList.querySelectorAll("[data-directory-node]").forEach((item) => {
      const id = item.dataset.directoryNode;
      const isSolved = solved.has(id);
      const isCurrent = Boolean(mission && mission.id === id);
      item.classList.toggle("is-solved", isSolved);
      item.classList.toggle("is-current", isCurrent);
      const state = item.querySelector(".directory-state");
      if (state) {
        state.textContent = isSolved ? "lit" : isCurrent ? "current" : "pending";
      }
    });
  }

  function renderMission() {
    const mission = currentMission();
    const cluster = mission
      ? CLUSTERS.find((item) => item.id === mission.clusterId)
      : null;

    wrongNodeId = null;
    window.clearTimeout(wrongTimer);
    selectionCorrect = Boolean(mission && solved.has(mission.id));
    nextBtn.hidden = true;
    feedbackEl.className = "lattice-feedback";
    feedbackEl.textContent = "";
    progressFill.style.width = `${(solved.size / MISSIONS.length) * 100}%`;
    countEl.textContent = `${solved.size} / ${MISSIONS.length} signals lit`;

    if (mission) {
      completeEl.hidden = true;
      optionsEl.hidden = false;
      promptEl.textContent = mission.prompt;
      promptSummaryEl.textContent = `${mission.clusterLabel} · ${cluster.blurb}`;
      clusterEl.textContent = mission.clusterLabel;
      clusterEl.style.setProperty("--cluster-color", mission.color);
      stepEl.textContent = `Signal ${activeIndex + 1} of ${MISSIONS.length}`;
      statusEl.textContent = `Cluster ${CLUSTERS.findIndex((c) => c.id === mission.clusterId) + 1} of ${CLUSTERS.length}`;
      stage.dataset.cluster = mission.clusterId;
      renderOptions(mission, cluster);
      renderFallbackNodes(mission, cluster);
      focusedClusterId = mission.clusterId;
      focusCluster(mission.clusterId, false);
      if (selectionCorrect) {
        feedbackEl.textContent = "This signal is already lit. Continue to the next one.";
        nextBtn.textContent =
          activeIndex === MISSIONS.length - 1 ? "Finish the Lattice →" : "Next signal →";
        nextBtn.hidden = false;
      }
      announce(`${mission.clusterLabel}, signal ${activeIndex + 1} of ${MISSIONS.length}. ${mission.prompt}`);
    } else {
      optionsEl.textContent = "";
      optionsEl.hidden = true;
      promptEl.textContent = "All 24 signals are lit. You traced the whole system.";
      promptSummaryEl.textContent = "From the local index to the agent interface — review the directory below, then test yourself in the Academy.";
      clusterEl.textContent = "Lattice complete";
      clusterEl.style.setProperty("--cluster-color", "#c8f25d");
      stepEl.textContent = "24 of 24";
      statusEl.textContent = "Complete";
      stage.dataset.cluster = "complete";
      completeEl.hidden = false;
      completeCount.textContent = "24";
      renderFallbackNodes(null, null);
      announce("Lattice complete. All 24 signals are lit.");
    }

    updateChips(mission ? mission.clusterId : null);
    updateDirectory(mission);
    applyVisualState();
    renderOnce();
  }

  function choose(nodeId) {
    const mission = currentMission();
    if (!mission || solved.has(mission.id)) return;
    const cluster = CLUSTERS.find((item) => item.id === mission.clusterId);
    if (!cluster || !cluster.nodes.some((node) => node.id === nodeId)) return;

    if (nodeId === mission.id) {
      window.clearTimeout(wrongTimer);
      wrongNodeId = null;
      solved.add(mission.id);
      save(solved);
      selectionCorrect = true;
      progressFill.style.width = `${(solved.size / MISSIONS.length) * 100}%`;
      countEl.textContent = `${solved.size} / ${MISSIONS.length} signals lit`;
      optionsEl.querySelectorAll(".lattice-option").forEach((button) => {
        button.disabled = true;
        if (button.dataset.nodeId === nodeId) button.classList.add("is-correct");
      });
      feedbackEl.className = "lattice-feedback is-correct";
      feedbackEl.textContent = `Signal locked — ${mission.label}. ${mission.insight}`;
      nextBtn.textContent =
        activeIndex === MISSIONS.length - 1 ? "Finish the Lattice →" : "Next signal →";
      nextBtn.hidden = false;
      updateDirectory(mission);
      applyVisualState();
      renderOnce();
      announce(`Correct. ${mission.label}. ${mission.insight}`);
      return;
    }

    const wrongNode = cluster.nodes.find((node) => node.id === nodeId);
    wrongNodeId = nodeId;
    wrongUntil = performance.now() + 700;
    window.clearTimeout(wrongTimer);
    wrongTimer = window.setTimeout(() => {
      if (disposed) return;
      wrongNodeId = null;
      applyVisualState();
      renderOnce();
    }, 760);
    feedbackEl.className = "lattice-feedback is-wrong";
    feedbackEl.textContent = `Not quite — that is ${wrongNode.label}: ${wrongNode.summary} Try another signal.`;
    applyVisualState();
    renderOnce();
    announce(`Not quite. ${wrongNode.label}: ${wrongNode.summary} Try another signal.`);
  }

  function nextMission() {
    const mission = currentMission();
    if (!mission || !solved.has(mission.id)) return;
    if (activeIndex === MISSIONS.length - 1) {
      activeIndex = MISSIONS.length;
      save(solved);
      renderMission();
      return;
    }
    activeIndex += 1;
    renderMission();
  }

  function resetLattice() {
    solved = new Set();
    activeIndex = 0;
    wrongNodeId = null;
    selectionCorrect = false;
    window.clearTimeout(wrongTimer);
    save(solved);
    feedbackEl.className = "lattice-feedback";
    feedbackEl.textContent = "Progress reset. Start with the Index cluster.";
    renderMission();
    kick();
    pauseBtn.focus();
  }

  function focusCluster(clusterId, jump = false) {
    const index = CLUSTERS.findIndex((item) => item.id === clusterId);
    if (index < 0) return;
    focusedClusterId = clusterId;
    const mission = currentMission();
    updateChips(mission ? mission.clusterId : null);

    if (!ready) return;
    const goal = clusterAngle(index);
    const shortest = ((goal - theta + Math.PI) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2) - Math.PI;
    targetTheta = theta + shortest;
    targetElevation = 0.42;
    zoomTarget = 1;
    if (jump || !shouldAnimate()) {
      theta = goal;
      targetTheta = goal;
      elevation = targetElevation;
      zoom = zoomTarget;
      updateCamera(0);
      renderOnce();
    } else {
      kick();
    }
  }

  function shouldAnimate() {
    return ready && !eventuallyPaused() && onScreen && !document.hidden;
  }

  function renderOnce() {
    if (!ready || !renderer || !scene || !camera) return;
    updateCamera(0);
    renderer.render(scene, camera);
  }

  function kick() {
    if (disposed || !ready || !renderer) return;
    if (shouldAnimate()) {
      lastTime = 0;
      schedule();
    } else {
      renderOnce();
    }
  }

  function schedule() {
    if (rafId || disposed || !shouldAnimate()) return;
    rafId = window.requestAnimationFrame(frame);
  }

  function frame(now) {
    rafId = 0;
    if (disposed || !ready || !renderer) return;
    if (!shouldAnimate()) {
      renderOnce();
      return;
    }
    const delta = lastTime ? Math.min(0.05, (now - lastTime) / 1000) : 0;
    lastTime = now;
    updateAnimation(now, delta);
    updateCamera(delta);
    renderer.render(scene, camera);
    schedule();
  }

  function updateAnimation(now, delta) {
    if (!world) return;
    world.rotation.y = Math.sin(now * 0.00007) * 0.055;
    if (stars) stars.rotation.y += delta * 0.01;
    if (centerGlow) {
      centerGlow.scale.setScalar(centerGlowBase * (1 + 0.045 * Math.sin(now * 0.0022)));
    }
    const mission = currentMission();
    if (!mission) return;
    const cluster = clusters.find((item) => item.id === mission.clusterId);
    if (!cluster) return;
    const pulse = 1 + 0.07 * Math.sin(now * 0.0034);
    cluster.hubGlow.scale.setScalar(cluster.hubGlowBase * pulse);
    cluster.children.forEach((child, index) => {
      if (solved.has(child.mission.id)) return;
      child.glow.scale.setScalar(
        child.glowBase * (1 + 0.08 * Math.sin(now * 0.0034 + index * 1.1))
      );
    });
  }

  function updateCamera(delta) {
    if (!camera) return;
    if (delta > 0) {
      const smooth = 1 - Math.exp(-delta * 5.2);
      theta += (targetTheta - theta) * smooth;
      elevation += (targetElevation - elevation) * smooth;
      zoom += (zoomTarget - zoom) * smooth;
    } else if (Math.abs(targetTheta - theta) > 0.0001) {
      theta = targetTheta;
      elevation = targetElevation;
      zoom = zoomTarget;
    }
    const aspect = camera.aspect || 1;
    fitRadius = 28 * Math.max(1, 1.35 / aspect);
    const distance = fitRadius * zoom;
    camera.position.set(
      Math.cos(theta) * Math.cos(elevation) * distance,
      Math.sin(elevation) * distance + 0.5,
      Math.sin(theta) * Math.cos(elevation) * distance
    );
    camera.lookAt(0, 0, 0);
  }

  function applyVisualState() {
    if (!ready || !THREE) return;
    const mission = currentMission();
    const now = performance.now();
    const activeClusterIndex = mission
      ? CLUSTERS.findIndex((item) => item.id === mission.clusterId)
      : -1;

    clusters.forEach((cluster, clusterIndex) => {
      const isCurrent = cluster.id === (mission && mission.clusterId);
      const doneCount = cluster.missions.filter((m) => solved.has(m.id)).length;
      const allDone = doneCount === cluster.missions.length;
      const hubColor = allDone ? "#c8f25d" : cluster.color;
      cluster.hubMesh.material.color.set(hubColor);
      cluster.hubMesh.material.opacity = isCurrent || clusterIndex === activeClusterIndex ? 0.96 : allDone ? 0.86 : 0.42;
      cluster.hubGlow.material.color.set(hubColor);
      cluster.hubGlow.material.opacity = isCurrent ? 0.58 : allDone ? 0.36 : 0.1;
      cluster.hubGlow.scale.setScalar(cluster.hubGlowBase * (isCurrent ? 1 : allDone ? 0.82 : 0.6));
      cluster.hubLabel.material.opacity = isCurrent ? 1 : allDone ? 0.9 : 0.58;
      cluster.hubLabel.material.color.set(isCurrent || allDone ? "#ffffff" : "#c5d0da");
      cluster.hubLink.material.color.set(hubColor);
      cluster.hubLink.material.opacity = isCurrent ? 0.46 : allDone ? 0.34 : 0.08;

      cluster.children.forEach((child, childIndex) => {
        const done = solved.has(child.mission.id);
        const isWrong = wrongNodeId === child.mission.id && now < wrongUntil;
        const color = isWrong ? "#ff8980" : done ? "#c8f25d" : isCurrent ? cluster.color : "#556170";
        child.mesh.material.color.set(color);
        child.mesh.material.opacity = done ? 1 : isCurrent ? 0.92 : 0.2;
        child.mesh.scale.setScalar(done ? 1.32 : isCurrent ? 1.12 : 0.82);
        child.glow.material.color.set(color);
        child.glow.material.opacity = isWrong ? 0.88 : done ? 0.62 : isCurrent ? 0.46 : 0.02;
        child.glow.scale.setScalar(child.glowBase * (done ? 1.05 : isCurrent ? 0.95 : 0.7));
        child.label.visible = Boolean(isCurrent);
        child.label.material.opacity = isCurrent ? (done ? 0.86 : 0.96) : 0;
        child.link.material.color.set(done ? "#c8f25d" : cluster.color);
        child.link.material.opacity = done ? 0.56 : isCurrent ? 0.28 : 0.06;
        const selectable = Boolean(isCurrent && !done && mission && !selectionCorrect && !isWrong);
        child.hit.userData.selectable = selectable;
        child.hit.userData.nodeId = child.mission.id;
      });
    });
  }

  function makeGlowTexture(color) {
    const cached = glowTextureCache.get(color);
    if (cached) return cached;
    const size = 128;
    const textureCanvas = document.createElement("canvas");
    textureCanvas.width = size;
    textureCanvas.height = size;
    const ctx = textureCanvas.getContext("2d");
    const gradient = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    const rgb = new THREE.Color(color);
    const r = Math.round(rgb.r * 255);
    const g = Math.round(rgb.g * 255);
    const b = Math.round(rgb.b * 255);
    gradient.addColorStop(0, `rgba(${r}, ${g}, ${b}, 1)`);
    gradient.addColorStop(0.28, `rgba(${r}, ${g}, ${b}, 0.62)`);
    gradient.addColorStop(0.65, `rgba(${r}, ${g}, ${b}, 0.14)`);
    gradient.addColorStop(1, `rgba(${r}, ${g}, ${b}, 0)`);
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, size, size);
    const texture = new THREE.CanvasTexture(textureCanvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    glowTextureCache.set(color, texture);
    return texture;
  }

  function makeGlow(color, scale) {
    const material = new THREE.SpriteMaterial({
      map: makeGlowTexture(color),
      transparent: true,
      opacity: 0.5,
      blending: THREE.AdditiveBlending,
      depthWrite: false
    });
    const sprite = new THREE.Sprite(material);
    sprite.scale.setScalar(scale);
    return sprite;
  }

  function makeLabel(text, color, height) {
    const fontSize = 42;
    const paddingX = 24;
    const paddingY = 18;
    const labelCanvas = document.createElement("canvas");
    const ctx = labelCanvas.getContext("2d");
    const font = `700 ${fontSize}px Manrope, "Segoe UI", sans-serif`;
    ctx.font = font;
    const width = Math.ceil(ctx.measureText(text).width + paddingX * 2);
    labelCanvas.width = width;
    labelCanvas.height = fontSize + paddingY * 2;
    ctx.font = font;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const radius = 24;
    ctx.beginPath();
    ctx.roundRect(1, 1, width - 2, labelCanvas.height - 2, radius);
    ctx.fillStyle = "rgba(7, 10, 14, 0.82)";
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = "rgba(200, 242, 93, 0.28)";
    ctx.stroke();
    ctx.fillStyle = color;
    ctx.fillText(text, width / 2, labelCanvas.height / 2 + 2);
    const texture = new THREE.CanvasTexture(labelCanvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.minFilter = THREE.LinearFilter;
    texture.magFilter = THREE.LinearFilter;
    texture.generateMipmaps = false;
    const material = new THREE.SpriteMaterial({
      map: texture,
      transparent: true,
      opacity: 0.9,
      depthWrite: false
    });
    const sprite = new THREE.Sprite(material);
    sprite.scale.set((height * width) / labelCanvas.height, height, 1);
    sprite.userData.labelWidth = sprite.scale.x;
    return sprite;
  }

  function makeLink(from, to, color, opacity, radius = 0.022) {
    const midpoint = from.clone().lerp(to, 0.5);
    midpoint.y += 0.55 + from.distanceTo(to) * 0.045;
    const curve = new THREE.QuadraticBezierCurve3(from, midpoint, to);
    const geometry = new THREE.TubeGeometry(curve, 20, radius, 5, false);
    const material = new THREE.MeshBasicMaterial({
      color,
      transparent: true,
      opacity,
      blending: THREE.AdditiveBlending,
      depthWrite: false
    });
    return new THREE.Mesh(geometry, material);
  }

  function buildScene() {
    scene = new THREE.Scene();
    camera = new THREE.PerspectiveCamera(36, 1, 0.1, 220);
    world = new THREE.Group();
    scene.add(world);
    raycaster = new THREE.Raycaster();
    pointer = new THREE.Vector2();

    const starGeometry = new THREE.BufferGeometry();
    const positions = [];
    let seed = 1337;
    const random = () => {
      seed = (seed * 16807) % 2147483647;
      return (seed - 1) / 2147483646;
    };
    for (let i = 0; i < 520; i += 1) {
      const radius = 18 + random() * 36;
      const angle = random() * Math.PI * 2;
      const y = (random() - 0.5) * 28;
      positions.push(Math.cos(angle) * radius, y, Math.sin(angle) * radius);
    }
    starGeometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
    const starMaterial = new THREE.PointsMaterial({
      color: "#9eb3c7",
      size: 0.095,
      sizeAttenuation: true,
      transparent: true,
      opacity: 0.62,
      depthWrite: false
    });
    stars = new THREE.Points(starGeometry, starMaterial);
    world.add(stars);

    centerNode = new THREE.Mesh(
      new THREE.SphereGeometry(0.38, 24, 24),
      new THREE.MeshBasicMaterial({ color: "#f4f9ea" })
    );
    world.add(centerNode);

    centerGlow = makeGlow("#c8f25d", centerGlowBase);
    world.add(centerGlow);

    centerRing = new THREE.Mesh(
      new THREE.TorusGeometry(1.05, 0.012, 6, 72),
      new THREE.MeshBasicMaterial({
        color: "#c8f25d",
        transparent: true,
        opacity: 0.36,
        blending: THREE.AdditiveBlending,
        depthWrite: false
      })
    );
    centerRing.rotation.x = Math.PI / 2;
    world.add(centerRing);

    const centerLabel = makeLabel("Roledex", "#f3f7ee", 0.66);
    centerLabel.position.set(0, 1.05, 0);
    world.add(centerLabel);

    CLUSTERS.forEach((cluster, clusterIndex) => {
      const angle = clusterAngle(clusterIndex);
      const hubPosition = new THREE.Vector3(
        Math.cos(angle) * RING_RADIUS,
        0.18,
        Math.sin(angle) * RING_RADIUS
      );
      const hubColor = cluster.color;

      const hubLink = makeLink(new THREE.Vector3(0, 0.28, 0), hubPosition, hubColor, 0.2, 0.032);
      world.add(hubLink);

      const hubGlowBase = 2.25;
      const hubMesh = new THREE.Mesh(
        new THREE.SphereGeometry(0.3, 20, 20),
        new THREE.MeshBasicMaterial({ color: hubColor, transparent: true, opacity: 0.82 })
      );
      hubMesh.position.copy(hubPosition);
      world.add(hubMesh);

      const hubGlow = makeGlow(hubColor, hubGlowBase);
      hubGlow.position.copy(hubPosition);
      world.add(hubGlow);

      const hubLabel = makeLabel(cluster.label, "#ffffff", 0.66);
      hubLabel.position.copy(hubPosition).add(new THREE.Vector3(0, 0.98, 0));
      world.add(hubLabel);

      const children = [];
      const missionsForCluster = MISSIONS.filter((m) => m.clusterId === cluster.id);
      cluster.nodes.forEach((node, nodeIndex) => {
        const mission = missionsForCluster.find((m) => m.id === node.id);
        const localAngle = angle + Math.PI / 4 + nodeIndex * (Math.PI / 2);
        const childPosition = hubPosition.clone().add(
          new THREE.Vector3(
            Math.cos(localAngle) * CHILD_ORBIT,
            0.3 + 0.18 * Math.sin(nodeIndex * 1.7),
            Math.sin(localAngle) * CHILD_ORBIT
          )
        );
        const childLink = makeLink(hubPosition, childPosition, hubColor, 0.16, 0.016);
        world.add(childLink);

        const childMesh = new THREE.Mesh(
          new THREE.SphereGeometry(0.16, 16, 16),
          new THREE.MeshBasicMaterial({ color: hubColor, transparent: true, opacity: 0.65 })
        );
        childMesh.position.copy(childPosition);
        world.add(childMesh);

        const glowBase = 1.04;
        const childGlow = makeGlow(hubColor, glowBase);
        childGlow.position.copy(childPosition);
        world.add(childGlow);

        const outward = childPosition.clone().sub(hubPosition).normalize();
        const childLabel = makeLabel(node.label, "#f3f7ee", 0.47);
        childLabel.position.copy(childPosition).add(outward.multiplyScalar(0.12)).add(new THREE.Vector3(0, 0.5, 0));
        childLabel.visible = false;
        world.add(childLabel);

        const hit = new THREE.Mesh(
          new THREE.SphereGeometry(0.56, 12, 12),
          new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false, colorWrite: false })
        );
        hit.position.copy(childPosition);
        hit.userData.nodeId = node.id;
        hit.userData.selectable = false;
        world.add(hit);
        hitMeshes.push(hit);

        children.push({
          mission,
          mesh: childMesh,
          glow: childGlow,
          glowBase,
          label: childLabel,
          link: childLink,
          hit,
          position: childPosition
        });
      });

      clusters.push({
        id: cluster.id,
        color: hubColor,
        hubMesh,
        hubGlow,
        hubGlowBase,
        hubLabel,
        hubLink,
        hubPosition,
        missions: missionsForCluster,
        children
      });
    });
  }

  function resize() {
    if (!ready || !renderer || !stage) return;
    const rect = stage.getBoundingClientRect();
    const width = Math.max(1, Math.round(rect.width));
    const height = Math.max(1, Math.round(rect.height));
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    updateCamera(0);
    renderOnce();
  }

  function webglAvailable() {
    try {
      const probe = document.createElement("canvas");
      const gl =
        probe.getContext("webgl2") ||
        probe.getContext("webgl") ||
        probe.getContext("experimental-webgl");
      if (!gl) return false;
      const lose = gl.getExtension("WEBGL_lose_context");
      if (lose) lose.loseContext();
      return true;
    } catch (error) {
      return false;
    }
  }

  function showFallback(title, text) {
    if (!fallback) return;
    if (fallbackTitle) fallbackTitle.textContent = title;
    if (fallbackText) fallbackText.textContent = text;
    fallback.hidden = false;
    stage.classList.add("is-fallback");
    pauseBtn.hidden = true;
    const mission = currentMission();
    const cluster = mission
      ? CLUSTERS.find((item) => item.id === mission.clusterId)
      : null;
    renderFallbackNodes(mission, cluster);
  }

  function setPointerFromEvent(event) {
    const rect = canvas.getBoundingClientRect();
    pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
  }

  let dragState = null;

  function onPointerDown(event) {
    if (event.button !== undefined && event.button !== 0) return;
    dragState = {
      pointerId: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      lastX: event.clientX,
      lastY: event.clientY,
      moved: false,
      startTime: performance.now()
    };
    try {
      canvas.setPointerCapture(event.pointerId);
    } catch (error) {
      /* ignore */
    }
    canvas.classList.add("is-dragging");
  }

  function onPointerMove(event) {
    if (!dragState || dragState.pointerId !== event.pointerId) return;
    const dx = event.clientX - dragState.lastX;
    const dy = event.clientY - dragState.lastY;
    dragState.lastX = event.clientX;
    dragState.lastY = event.clientY;
    if (Math.hypot(event.clientX - dragState.x, event.clientY - dragState.y) > 5) {
      dragState.moved = true;
    }
    if (dragState.moved) {
      const goalTheta = targetTheta - dx * 0.0055;
      targetTheta = goalTheta;
      theta = goalTheta;
      targetElevation = clamp(targetElevation + dy * 0.0045, 0.12, 1.12);
      elevation = targetElevation;
      if (ready) {
        updateCamera(0);
        renderOnce();
      }
    }
  }

  function onPointerUp(event) {
    if (!dragState || dragState.pointerId !== event.pointerId) return;
    const state = dragState;
    dragState = null;
    canvas.classList.remove("is-dragging");
    try {
      canvas.releasePointerCapture(event.pointerId);
    } catch (error) {
      /* ignore */
    }
    if (!state.moved && performance.now() - state.startTime < 600) {
      pickNode(event);
    }
  }

  function onPointerCancel() {
    dragState = null;
    canvas.classList.remove("is-dragging");
  }

  function pickNode(event) {
    if (!ready || !raycaster || !camera) return;
    setPointerFromEvent(event);
    raycaster.setFromCamera(pointer, camera);
    const selectable = hitMeshes.filter((mesh) => mesh.userData.selectable);
    if (!selectable.length) return;
    const intersections = raycaster.intersectObjects(selectable, false);
    if (!intersections.length) return;
    choose(intersections[0].object.userData.nodeId);
  }

  function onWheel(event) {
    if (!ready) return;
    event.preventDefault();
    const next = clamp(zoomTarget - event.deltaY * 0.0009, 0.72, 1.6);
    zoomTarget = next;
    if (!shouldAnimate()) {
      zoom = zoomTarget;
      updateCamera(0);
      renderOnce();
    } else {
      kick();
    }
  }

  function updatePauseButton() {
    if (!pauseBtn || !ready) return;
    const paused = eventuallyPaused();
    pauseBtn.textContent = paused ? "Resume motion" : "Pause motion";
    pauseBtn.setAttribute("aria-pressed", String(paused));
  }

  function onPauseToggle() {
    if (!ready) return;
    if (eventuallyPaused()) {
      pausedByPreference = false;
      pausedByUser = false;
    } else {
      pausedByUser = true;
    }
    updatePauseButton();
    if (!eventuallyPaused()) kick();
    else renderOnce();
  }

  function bindControls() {
    chipsEl.querySelectorAll(".lattice-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        focusCluster(chip.dataset.cluster, false);
      });
    });
    pauseBtn.addEventListener("click", onPauseToggle);
    resetBtn.addEventListener("click", resetLattice);
    const completeReset = document.getElementById("lattice-complete-reset");
    if (completeReset) completeReset.addEventListener("click", resetLattice);
    nextBtn.addEventListener("click", nextMission);

    canvas.addEventListener("pointerdown", onPointerDown);
    canvas.addEventListener("pointermove", onPointerMove);
    canvas.addEventListener("pointerup", onPointerUp);
    canvas.addEventListener("pointercancel", onPointerCancel);
    canvas.addEventListener("wheel", onWheel, { passive: false });

    if (motionQuery && motionQuery.addEventListener) {
      motionQuery.addEventListener("change", (event) => {
        pausedByPreference = event.matches;
        pausedByUser = false;
        updatePauseButton();
        kick();
      });
    }
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (rafId) window.cancelAnimationFrame(rafId);
        rafId = 0;
      } else {
        kick();
      }
    });
    if ("IntersectionObserver" in window) {
      stageObserver = new IntersectionObserver(
        (entries) => {
          onScreen = entries[0].isIntersecting;
          if (!onScreen) {
            if (rafId) window.cancelAnimationFrame(rafId);
            rafId = 0;
          } else {
            kick();
          }
        },
        { threshold: 0.05 }
      );
      stageObserver.observe(stage);
    }
    window.addEventListener("resize", resize);
    window.addEventListener(
      "pagehide",
      () => {
        disposed = true;
        if (rafId) window.cancelAnimationFrame(rafId);
        rafId = 0;
        if (stageObserver) stageObserver.disconnect();
        if (renderer) renderer.dispose();
      },
      { once: true }
    );
  }

  function buildStaticChrome() {
    if (chipsEl) {
      CLUSTERS.forEach((cluster) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "lattice-chip";
        chip.dataset.cluster = cluster.id;
        chip.textContent = cluster.label;
        chip.style.setProperty("--cluster-color", cluster.color);
        chip.setAttribute("aria-label", `Focus the ${cluster.label} cluster`);
        chipsEl.append(chip);
      });
    }
    if (directoryList) {
      directoryList.textContent = "";
      CLUSTERS.forEach((cluster) => {
        const group = document.createElement("div");
        group.className = "directory-group";
        group.style.setProperty("--cluster-color", cluster.color);
        const heading = document.createElement("h4");
        heading.textContent = cluster.label;
        group.append(heading);
        const list = document.createElement("ul");
        cluster.nodes.forEach((node) => {
          const item = document.createElement("li");
          item.dataset.directoryNode = node.id;
          const dot = document.createElement("span");
          dot.className = "directory-dot";
          const name = document.createElement("span");
          name.className = "directory-name";
          name.textContent = node.label;
          const state = document.createElement("span");
          state.className = "directory-state";
          state.textContent = "pending";
          item.append(dot, name, state);
          list.append(item);
        });
        group.append(list);
        directoryList.append(group);
      });
    }
  }

  buildStaticChrome();
  bindControls();
  renderMission();

  async function boot3d() {
    if (disposed) return;
    if (!webglAvailable()) {
      showFallback(
        "The 2D signal map is active.",
        "WebGL is unavailable in this browser, so the lattice is shown as a flat map. Every mission still works with the signal buttons on the right."
      );
      return;
    }
    try {
      const threeUrl = new URL("../app/ui/static/vendor/three.module.min.js", import.meta.url).href;
      const mod = await import(threeUrl);
      if (disposed) return;
      THREE = mod;
      renderer = new THREE.WebGLRenderer({
        canvas,
        antialias: true,
        alpha: true,
        powerPreference: "high-performance"
      });
      renderer.setClearColor(0x000000, 0);
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      buildScene();
      ready = true;
      stage.classList.add("is-3d");
      fallback.hidden = true;
      pauseBtn.hidden = false;
      canvas.addEventListener("webglcontextlost", (event) => {
        event.preventDefault();
        contextLost = true;
        ready = false;
        if (rafId) window.cancelAnimationFrame(rafId);
        rafId = 0;
        showFallback(
          "3D paused after a graphics reset.",
          "The signal controls still work. Reload the page to restore the 3D scene."
        );
      });
      resize();
      const mission = currentMission();
      if (mission) {
        focusedClusterId = mission.clusterId;
        const index = CLUSTERS.findIndex((item) => item.id === mission.clusterId);
        theta = clusterAngle(index);
        targetTheta = theta;
        elevation = 0.42;
        targetElevation = 0.42;
        zoom = 1;
        zoomTarget = 1;
      }
      updateCamera(0);
      updateChips(mission ? mission.clusterId : null);
      updatePauseButton();
      updateDirectory(mission);
      applyVisualState();
      renderOnce();
      kick();
    } catch (error) {
      THREE = null;
      ready = false;
      showFallback(
        "The 2D signal map is active.",
        "The 3D renderer could not start here. Every mission still works with the signal buttons on the right."
      );
      console.warn("Roledex Lattice 3D unavailable:", error);
    }
  }

  boot3d();
}
