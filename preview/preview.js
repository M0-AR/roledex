import { QUIZ } from "./data.js";
import { initLattice } from "./preview-3d.mjs";

const VIEWS = {
  overview: {
    label: "Overview",
    caption: "Live counts, the Market Atlas and workflow entry points at a glance.",
    poster: "./docs/assets/workspace-overview.webp",
    alt: "Roledex Overview showing KPI cards, the Market Atlas and workflow shortcuts."
  },
  search: {
    label: "Jobs",
    caption: "Search 220 active roles with filters, sorting and a full job dossier.",
    poster: "./docs/assets/workspace-jobs.webp",
    alt: "Roledex Jobs view with filters, result cards and an open job detail panel."
  },
  companies: {
    label: "Companies",
    caption: "Explore 175 employers, hiring activity, employees and company posts.",
    poster: "./docs/assets/workspace-companies.webp",
    alt: "Roledex Companies view with an employer selected and its detail panel open."
  },
  watchlists: {
    label: "Watchlists",
    caption: "Save a search, run it on demand and keep an eye on new roles.",
    poster: "./docs/assets/workspace-watchlists.webp",
    alt: "Roledex Watchlists view with saved searches, schedule controls and run history."
  },
  leads: {
    label: "Leads",
    caption: "Organize roles, companies and people into shareable lead lists.",
    poster: "./docs/assets/workspace-leads.webp",
    alt: "Roledex Leads view with lead lists and a table of saved opportunities."
  },
  account: {
    label: "Account",
    caption: "A safe local simulation of a professional account — people, posts and messages.",
    poster: "./docs/assets/workspace-account.webp",
    alt: "Roledex Account view showing the simulated profile, connections and conversations."
  },
  dataset: {
    label: "Dataset",
    caption: "Typed daily snapshots, provenance and CSV, JSONL or Parquet downloads.",
    poster: "./docs/assets/workspace-dataset.webp",
    alt: "Roledex Dataset view with export day cards and download controls."
  },
  stats: {
    label: "Insights",
    caption: "Measured quality, fill rates, retention controls and the deletion audit.",
    poster: "./docs/assets/workspace-insights.webp",
    alt: "Roledex Insights view showing quality metrics, methodology and retention audit."
  }
};

function currentReducedMotion() {
  return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
}

function initDemoTabs() {
  const tablist = document.querySelector('[role="tablist"]');
  const frame = document.getElementById("demo-frame");
  const panel = document.getElementById("demo-panel");
  const shell = document.getElementById("demo-shell");
  const tabs = [...document.querySelectorAll("#demo-tablist [role='tab']")];
  if (!tablist || !frame || !tabs.length) return;

  const poster = document.getElementById("demo-poster");
  const posterImage = document.getElementById("demo-poster-image");
  const skeleton = document.getElementById("demo-skeleton");
  const skeletonText = document.getElementById("demo-skeleton-text");
  const slowNote = document.getElementById("demo-slow-note");
  const browserUrl = document.getElementById("demo-browser-url");
  const caption = document.getElementById("demo-caption");
  const openTab = document.getElementById("demo-open-tab");
  const allPages = document.getElementById("demo-all-pages");

  let activeView = "overview";
  let frameStarted = false;
  let loadedView = "";
  let loadTimer = 0;

  function normalizeView(value) {
    return Object.prototype.hasOwnProperty.call(VIEWS, value) ? value : "overview";
  }

  function setUrl(view) {
    try {
      const url = new URL(window.location.href);
      url.searchParams.set("view", view);
      window.history.replaceState(null, "", url);
    } catch (error) {
      /* URL updates are a convenience, never a requirement. */
    }
  }

  function beginLoad(view) {
    if (!frameStarted) {
      frameStarted = true;
      frame.hidden = false;
    }
    loadedView = view;
    shell.classList.add("is-loading");
    shell.classList.remove("is-loaded", "is-slow");
    frame.classList.remove("is-loaded");
    shell.setAttribute("aria-busy", "true");
    skeletonText.textContent = `Loading the ${VIEWS[view].label} workspace…`;
    skeleton.hidden = false;
    slowNote.hidden = true;
    window.clearTimeout(loadTimer);
    loadTimer = window.setTimeout(() => {
      if (loadedView === view && shell.classList.contains("is-loading")) {
        shell.classList.add("is-slow");
        slowNote.hidden = false;
      }
    }, 6500);
    frame.src = `./demo/?tab=${encodeURIComponent(view)}#${view}`;
  }

  function selectView(view, options = {}) {
    const { updateUrl = true, load = true, focus = false } = options;
    activeView = normalizeView(view);
    const meta = VIEWS[activeView];

    tabs.forEach((tab) => {
      const selected = tab.dataset.view === activeView;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      if (selected && focus) tab.focus();
    });

    panel.setAttribute("aria-labelledby", `demo-tab-${activeView}`);
    browserUrl.textContent = `roledex.local/#${activeView}`;
    caption.textContent = meta.caption;
    openTab.href = `./demo/#${activeView}`;
    allPages.href = `./demo/?tab=${encodeURIComponent(activeView)}#${activeView}`;

    poster.hidden = false;
    posterImage.hidden = false;
    posterImage.alt = meta.alt;
    if (posterImage.getAttribute("src") !== meta.poster) {
      posterImage.src = meta.poster;
    }

    if (frameStarted) {
      beginLoad(activeView);
    } else if (load) {
      beginLoad(activeView);
    }

    if (updateUrl) setUrl(activeView);
  }

  function moveTabFocus(index) {
    const nextIndex = (index + tabs.length) % tabs.length;
    tabs.forEach((tab, tabIndex) => {
      tab.tabIndex = tabIndex === nextIndex ? 0 : -1;
    });
    tabs[nextIndex].focus();
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => {
      selectView(tab.dataset.view, { updateUrl: true });
    });
    tab.addEventListener("keydown", (event) => {
      if (event.key === "ArrowRight") {
        event.preventDefault();
        moveTabFocus(index + 1);
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        moveTabFocus(index - 1);
      } else if (event.key === "Home") {
        event.preventDefault();
        moveTabFocus(0);
      } else if (event.key === "End") {
        event.preventDefault();
        moveTabFocus(tabs.length - 1);
      }
    });
  });

  frame.addEventListener("load", () => {
    window.clearTimeout(loadTimer);
    shell.classList.remove("is-loading", "is-slow");
    shell.classList.add("is-loaded");
    shell.setAttribute("aria-busy", "false");
    frame.classList.add("is-loaded");
    skeleton.hidden = true;
    slowNote.hidden = true;
  });

  posterImage.addEventListener("error", () => {
    posterImage.hidden = true;
    poster.hidden = true;
  });

  document.querySelectorAll("[data-demo-view]").forEach((button) => {
    button.addEventListener("click", () => {
      const view = normalizeView(button.dataset.demoView);
      selectView(view, { updateUrl: true });
      const demoSection = document.getElementById("demo");
      if (demoSection) {
        demoSection.scrollIntoView({
          behavior: currentReducedMotion() ? "auto" : "smooth",
          block: "start"
        });
      }
      const selected = document.getElementById(`demo-tab-${view}`);
      if (selected) selected.focus({ preventScroll: true });
    });
  });

  const params = new URLSearchParams(window.location.search);
  const initialView = normalizeView(params.get("view") || "overview");
  selectView(initialView, { updateUrl: false, load: false });

  const revealDemo = () => {
    if (!frameStarted) beginLoad(activeView);
  };

  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          revealDemo();
          observer.disconnect();
        }
      },
      { rootMargin: "320px 0px" }
    );
    observer.observe(shell || frame);
  } else {
    window.setTimeout(revealDemo, 250);
  }
}

function legacyCopy(text) {
  return new Promise((resolve, reject) => {
    try {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.append(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      if (ok) resolve();
      else reject(new Error("copy failed"));
    } catch (error) {
      reject(error);
    }
  });
}

async function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch (error) {
      /* Clipboard permission may be denied; try the legacy path below. */
    }
  }
  return legacyCopy(text);
}

function initCopyButtons() {
  const status = document.getElementById("copy-status");
  document.querySelectorAll("[data-copy-target]").forEach((button) => {
    const original = button.textContent;
    let timer = 0;
    button.addEventListener("click", async () => {
      const target = document.getElementById(button.dataset.copyTarget);
      if (!target) return;
      try {
        await copyText(target.innerText.trim());
        button.textContent = "Copied";
        if (status) status.textContent = "Quickstart copied to clipboard.";
      } catch (error) {
        button.textContent = "Select & copy";
        if (status) status.textContent = "Copy failed. Select the commands and copy them manually.";
      }
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        button.textContent = original;
      }, 1800);
    });
  });
}

const ACADEMY_KEY = "roledex_academy_v1";

function loadBest() {
  try {
    const raw = window.localStorage.getItem(ACADEMY_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    const best = Number(parsed && parsed.best);
    return Number.isFinite(best) && best >= 0 && best <= QUIZ.length ? best : null;
  } catch (error) {
    return null;
  }
}

function saveBest(score) {
  try {
    window.localStorage.setItem(
      ACADEMY_KEY,
      JSON.stringify({ best: score, playedAt: Date.now() })
    );
  } catch (error) {
    /* Storage can be unavailable; the quiz still works for this session. */
  }
}

function tierFor(score) {
  if (score >= 16) {
    return {
      name: "Market systems architect",
      line: "You can explain how collection, storage, evidence and agent tools interlock — and where the boundaries sit."
    };
  }
  if (score >= 12) {
    return {
      name: "Signal analyst",
      line: "You know the core system and its evidence. One more pass will make the details second nature."
    };
  }
  if (score >= 8) {
    return {
      name: "Data scout",
      line: "The big picture is there. Replay the lattice or retake the quiz to lock in the finer points."
    };
  }
  return {
    name: "Curious explorer",
    line: "You have started mapping the system. Play the Knowledge Lattice, then come back for another run."
  };
}

function initAcademy() {
  const section = document.getElementById("academy");
  if (!section) return;

  const playEl = document.getElementById("academy-play");
  const resultEl = document.getElementById("academy-result");
  const chapterEl = document.getElementById("academy-chapter");
  const questionEl = document.getElementById("academy-question");
  const optionsEl = document.getElementById("academy-options");
  const feedbackEl = document.getElementById("academy-feedback");
  const nextBtn = document.getElementById("academy-next");
  const progressText = document.getElementById("academy-progress-text");
  const progressFill = document.getElementById("academy-progress-fill");
  const scoreEl = document.getElementById("academy-score");
  const bestEl = document.getElementById("academy-best");
  const resultHeading = document.getElementById("academy-result-heading");
  const resultScore = document.getElementById("academy-result-score");
  const resultTier = document.getElementById("academy-result-tier");
  const resultLine = document.getElementById("academy-result-line");
  const retakeBtn = document.getElementById("academy-retake");
  const announcer = document.getElementById("academy-announcer");

  let index = 0;
  let score = 0;
  let answered = false;
  let best = loadBest();

  function updateBestLabel() {
    bestEl.textContent = best === null ? "Best: not set" : `Best: ${best} / ${QUIZ.length}`;
  }

  function announce(text) {
    if (!announcer) return;
    announcer.textContent = "";
    window.setTimeout(() => {
      announcer.textContent = text;
    }, 30);
  }

  function focusHeading(element) {
    if (!element) return;
    element.focus({ preventScroll: true });
  }

  function renderQuestion() {
    if (index >= QUIZ.length) {
      renderResult();
      return;
    }
    const item = QUIZ[index];
    answered = false;
    playEl.hidden = false;
    resultEl.hidden = true;
    chapterEl.textContent = item.chapter;
    questionEl.textContent = item.question;
    progressText.textContent = `Question ${index + 1} of ${QUIZ.length}`;
    scoreEl.textContent = `Score ${score}`;
    progressFill.style.width = `${(index / QUIZ.length) * 100}%`;
    feedbackEl.className = "academy-feedback";
    feedbackEl.textContent = "";
    nextBtn.hidden = true;
    nextBtn.textContent = index === QUIZ.length - 1 ? "See my result →" : "Next question →";
    optionsEl.textContent = "";

    item.options.forEach((option, optionIndex) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "academy-option";
      button.dataset.optionIndex = String(optionIndex);
      const key = document.createElement("span");
      key.className = "academy-option-key";
      key.textContent = String.fromCharCode(65 + optionIndex);
      const text = document.createElement("span");
      text.className = "academy-option-text";
      text.textContent = option;
      button.append(key, text);
      button.addEventListener("click", () => answer(optionIndex));
      optionsEl.append(button);
    });

    announce(`Question ${index + 1} of ${QUIZ.length}. ${item.chapter}. ${item.question}`);
    focusHeading(questionEl);
  }

  function answer(selectedIndex) {
    if (answered) return;
    const item = QUIZ[index];
    answered = true;
    const isCorrect = selectedIndex === item.answer;
    if (isCorrect) score += 1;
    scoreEl.textContent = `Score ${score}`;
    const buttons = [...optionsEl.querySelectorAll(".academy-option")];
    buttons.forEach((button, buttonIndex) => {
      button.disabled = true;
      if (buttonIndex === item.answer) button.classList.add("is-correct");
      if (buttonIndex === selectedIndex && !isCorrect) button.classList.add("is-wrong");
    });
    feedbackEl.className = `academy-feedback ${isCorrect ? "is-correct" : "is-wrong"}`;
    const lead = isCorrect
      ? `Correct — ${item.options[item.answer]}.`
      : `Not quite — the answer is ${item.options[item.answer]}.`;
    feedbackEl.textContent = `${lead} ${item.explanation}`;
    progressFill.style.width = `${((index + 1) / QUIZ.length) * 100}%`;
    nextBtn.hidden = false;
    announce(`${isCorrect ? "Correct." : "Not quite."} ${item.explanation}`);
  }

  function renderResult() {
    playEl.hidden = true;
    resultEl.hidden = false;
    progressText.textContent = `Complete — ${QUIZ.length} of ${QUIZ.length}`;
    progressFill.style.width = "100%";
    scoreEl.textContent = `Score ${score}`;
    resultScore.textContent = `${score} / ${QUIZ.length}`;
    const tier = tierFor(score);
    resultTier.textContent = tier.name;
    resultLine.textContent = tier.line;
    if (best === null || score > best) {
      best = score;
      saveBest(best);
    }
    updateBestLabel();
    announce(`Academy complete. ${score} out of ${QUIZ.length}. ${tier.name}. ${tier.line}`);
    focusHeading(resultHeading);
  }

  nextBtn.addEventListener("click", () => {
    if (!answered) return;
    index += 1;
    renderQuestion();
  });

  retakeBtn.addEventListener("click", () => {
    index = 0;
    score = 0;
    answered = false;
    renderQuestion();
  });

  updateBestLabel();
  renderQuestion();
}

initDemoTabs();
initCopyButtons();
initLattice();
initAcademy();
