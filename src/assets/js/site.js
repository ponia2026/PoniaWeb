/* Ponia site shared script: light/dark, accent color, dropdown menus, mobile hamburger menu */
(function () {
  var root = document.documentElement;

  function store(key, val) {
    try { val ? localStorage.setItem(key, val) : localStorage.removeItem(key); } catch (err) {}
  }

  function markAccent() {
    var cur = root.dataset.accent || "";
    document.querySelectorAll("[data-accent-set]").forEach(function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-accent-set") === cur ? "true" : "false");
    });
  }

  function closeMenus(except) {
    document.querySelectorAll("[data-menu].is-open").forEach(function (m) {
      if (m === except) return;
      m.classList.remove("is-open");
      m.querySelector("button").setAttribute("aria-expanded", "false");
    });
  }

  function navBtn() { return document.querySelector("[data-nav-toggle]"); }
  function navOpen() { var b = navBtn(); return !!b && b.getAttribute("aria-expanded") === "true"; }
  function setNav(open) {
    var b = navBtn();
    if (!b) return;
    document.getElementById(b.getAttribute("aria-controls")).classList.toggle("is-open", open);
    b.setAttribute("aria-expanded", open ? "true" : "false");
    b.setAttribute("aria-label", open ? b.dataset.labelClose : b.dataset.labelOpen);
  }

  document.addEventListener("click", function (e) {
    var t = e.target;

    // Remember a manually chosen language so later visits are not redirected by browser language
    var lg = t.closest(".menu__lang[lang]");
    if (lg) store("lang", lg.getAttribute("lang"));

    if (t.closest("[data-theme-toggle]")) {
      var dark = root.dataset.theme !== "dark";
      dark ? (root.dataset.theme = "dark") : delete root.dataset.theme;
      store("theme", dark ? "dark" : "");
      return;
    }

    var sw = t.closest("[data-accent-set]");
    if (sw) {
      var id = sw.getAttribute("data-accent-set");
      id ? (root.dataset.accent = id) : delete root.dataset.accent;
      store("accent", id);
      markAccent();
      return;
    }

    if (t.closest("[data-nav-toggle]")) {
      var willOpenNav = !navOpen();
      closeMenus();
      setNav(willOpenNav);
      return;
    }

    var menuBtn = t.closest("[data-menu] > button");
    if (menuBtn) {
      var item = menuBtn.parentElement;
      var willOpen = !item.classList.contains("is-open");
      closeMenus(item);
      if (willOpen && !item.closest(".site-nav")) setNav(false);   // Close the hamburger menu when the language/palette menu opens
      item.classList.toggle("is-open", willOpen);
      menuBtn.setAttribute("aria-expanded", willOpen ? "true" : "false");
      return;
    }
    if (!t.closest("[data-menu]")) closeMenus();
    if (navOpen() && !t.closest(".site-nav")) setNav(false);
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { closeMenus(); setNav(false); }
  });

  markAccent();
})();
