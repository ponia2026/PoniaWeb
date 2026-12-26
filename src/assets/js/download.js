/* Download page: read the latest release from GitHub and turn each download button into a direct file link.
   If the read fails (network, rate limit), the buttons keep their original "latest release page" link, so downloads are unaffected. */
(function () {
  var ua = navigator.userAgent || "";
  var rec = /Android/i.test(ua) ? "android64" : /Windows/i.test(ua) ? "mdm" : /Linux|X11/i.test(ua) ? "linux-x86" : "";
  if (rec) {
    var card = document.querySelector('[data-card="' + rec + '"]');
    if (card) { card.classList.add("is-rec"); var b = card.querySelector(".dl-rec"); if (b) b.hidden = false; }
  }

  var repos = {};
  document.querySelectorAll("[data-repo]").forEach(function (el) { repos[el.dataset.repo] = true; });

  /* Stable means: not a draft, not flagged as a pre-release, and a tag without a suffix (v1.1.0-rc1 is never stable). */
  function stable(r) { return !r.draft && !r.prerelease && String(r.tag_name).indexOf("-") === -1; }

  function api(repo, path) {
    return fetch("https://api.github.com/repos/" + repo + "/" + path, { headers: { Accept: "application/vnd.github+json" } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }

  /* GitHub's "latest" already leaves out drafts and pre-releases; the check above guards against a mis-flagged one,
     and only a failed check falls back to scanning the release list. */
  function latestStable(repo) {
    return api(repo, "releases/latest").then(function (rel) {
      if (stable(rel)) return rel;
      return api(repo, "releases?per_page=100").then(function (list) {
        var hit = list.filter(stable)[0];
        if (!hit) throw new Error("no stable release");
        return hit;
      });
    });
  }

  Object.keys(repos).forEach(function (repo) {
    latestStable(repo)
      .then(function (rel) {
        document.querySelectorAll('[data-ver="' + repo + '"]').forEach(function (el) {
          var d = (rel.published_at || "").slice(0, 10);
          el.textContent = rel.tag_name + (d ? "（" + d + "）" : "");
        });
        document.querySelectorAll('[data-repo="' + repo + '"][data-asset]').forEach(function (a) {
          var hit = (rel.assets || []).filter(function (x) { return x.name.indexOf(a.dataset.asset) !== -1; })[0];
          if (hit) {
            a.href = hit.browser_download_url;
            var size = a.parentNode.querySelector("[data-size]");
            if (size) size.textContent = (hit.size / 1048576).toFixed(1) + " MB";
          }
        });
      })
      .catch(function () {});
  });
})();
