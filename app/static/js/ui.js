/* BeeStrike progressive-enhancement UI interactions (no external dependencies). */

document.addEventListener("DOMContentLoaded", () => {
  // 1. Mobile navigation drawer toggle
  const navToggle = document.querySelector("[data-nav-toggle]");
  const navMenu = document.querySelector("[data-nav-menu]");
  if (navToggle && navMenu) {
    navToggle.addEventListener("click", () => {
      const isHidden = navMenu.classList.toggle("hidden");
      navToggle.setAttribute("aria-expanded", String(!isHidden));
    });
  }

  // 2. Dismissible toast / flash banners
  document.querySelectorAll("[data-dismiss-toast]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const toast = btn.closest("[data-toast]");
      if (toast) {
        toast.style.opacity = "0";
        toast.style.transform = "translateY(-4px)";
        toast.style.transition = "opacity 160ms ease, transform 160ms ease";
        setTimeout(() => toast.remove(), 170);
      }
    });
  });

  // 3. Confirmation prompt for destructive or irreversible form actions
  document.querySelectorAll("[data-confirm]").forEach((el) => {
    const handler = (event) => {
      const message = el.getAttribute("data-confirm");
      if (message && !window.confirm(message)) {
        event.preventDefault();
      }
    };
    if (el.tagName === "FORM") {
      el.addEventListener("submit", handler);
    } else {
      el.addEventListener("click", handler);
    }
  });

  // 4. Instant client-side search filter for tables / lists
  document.querySelectorAll("[data-filter-input]").forEach((input) => {
    const targetName = input.getAttribute("data-filter-input");
    const rows = document.querySelectorAll(`[data-filter-row="${targetName}"]`);
    const countEl = document.querySelector(`[data-filter-count="${targetName}"]`);
    const emptyEl = document.querySelector(`[data-filter-empty="${targetName}"]`);

    input.addEventListener("input", () => {
      const query = input.value.trim().toLowerCase();
      let visible = 0;

      rows.forEach((row) => {
        const text = (row.getAttribute("data-filter-text") || row.textContent || "").toLowerCase();
        const match = !query || text.includes(query);
        row.classList.toggle("hidden", !match);
        if (match) visible += 1;
      });

      if (countEl) {
        countEl.textContent = String(visible);
      }
      if (emptyEl) {
        emptyEl.classList.toggle("hidden", visible > 0 || rows.length === 0);
      }
    });
  });

  // 5. Accessible click dropdowns (e.g. Stats menu in navbar)
  const dropdowns = document.querySelectorAll("[data-dropdown]");
  const closeAllDropdowns = (exceptEl = null) => {
    dropdowns.forEach((dd) => {
      if (dd === exceptEl) return;
      const menu = dd.querySelector("[data-dropdown-menu]");
      const btn = dd.querySelector("[data-dropdown-toggle]");
      if (menu) menu.classList.add("hidden");
      if (btn) btn.setAttribute("aria-expanded", "false");
    });
  };

  dropdowns.forEach((dd) => {
    const btn = dd.querySelector("[data-dropdown-toggle]");
    const menu = dd.querySelector("[data-dropdown-menu]");
    if (!btn || !menu) return;
    btn.addEventListener("click", (event) => {
      event.stopPropagation();
      const willOpen = menu.classList.contains("hidden");
      closeAllDropdowns(dd);
      menu.classList.toggle("hidden", !willOpen);
      btn.setAttribute("aria-expanded", String(willOpen));
    });
  });

  document.addEventListener("click", () => closeAllDropdowns());
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeAllDropdowns();
  });

  // 6. Collapsible drawer / form panel toggles
  document.querySelectorAll("[data-toggle-target]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-toggle-target");
      const target = targetId ? document.getElementById(targetId) : null;
      if (!target) return;
      const isHidden = target.classList.toggle("hidden");
      document
        .querySelectorAll(`[data-toggle-target="${targetId}"]`)
        .forEach((trigger) => {
          trigger.setAttribute("aria-expanded", String(!isHidden));
        });
      if (!isHidden) {
        const firstInput = target.querySelector("input, select, textarea");
        if (firstInput) firstInput.focus();
      }
    });
  });

  // 6b. Auto-select winner in match score entry / captain report forms
  document.querySelectorAll("form").forEach((form) => {
    const score1 = form.querySelector('input[name="team1_score"]');
    const score2 = form.querySelector('input[name="team2_score"]');
    const winner = form.querySelector('select[name="winner_team_id"]');
    if (!score1 || !score2 || !winner || winner.options.length < 2) return;

    const syncWinner = () => {
      const s1 = Number.parseInt(score1.value, 10);
      const s2 = Number.parseInt(score2.value, 10);
      if (Number.isNaN(s1) || Number.isNaN(s2) || s1 === s2) return;
      winner.selectedIndex = s1 > s2 ? 0 : 1;
    };

    score1.addEventListener("input", syncWinner);
    score2.addEventListener("input", syncWinner);
  });

  // 7. Landing page: scroll reveal + animated counters (progressive enhancement)
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const revealEls = document.querySelectorAll(".bs-reveal");
  const counterEls = document.querySelectorAll("[data-count-to]");

  const formatNumber = (value) => Math.round(value).toLocaleString("en-US");
  const runCounter = (el) => {
    const target = Number(el.getAttribute("data-count-to")) || 0;
    const prefix = el.getAttribute("data-prefix") || "";
    if (reduceMotion || target === 0) {
      el.textContent = prefix + formatNumber(target);
      return;
    }
    const duration = 1400;
    const start = performance.now();
    const tick = (now) => {
      const progress = Math.min((now - start) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      el.textContent = prefix + formatNumber(target * eased);
      if (progress < 1) requestAnimationFrame(tick);
    };
    el.textContent = prefix + "0";
    requestAnimationFrame(tick);
  };

  if (!("IntersectionObserver" in window)) {
    revealEls.forEach((el) => el.classList.add("is-visible"));
    counterEls.forEach(runCounter);
  } else {
    const observer = new IntersectionObserver(
      (entries, obs) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          const el = entry.target;
          if (el.classList.contains("bs-reveal")) el.classList.add("is-visible");
          if (el.hasAttribute("data-count-to")) runCounter(el);
          obs.unobserve(el);
        });
      },
      { threshold: 0.15, rootMargin: "0px 0px -40px 0px" }
    );
    revealEls.forEach((el) => observer.observe(el));
    counterEls.forEach((el) => observer.observe(el));
  }
});
