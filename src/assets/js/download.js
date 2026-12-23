/* 下載頁：向 GitHub 讀取最新版本，把每個下載按鈕換成實際檔案連結。
   讀取失敗（網路、次數限制）時，按鈕維持原本的「最新版頁面」連結，不影響下載。 */
(function () {
  var ua = navigator.userAgent || "";
  var rec = /Android/i.test(ua) ? "android64" : /Windows/i.test(ua) ? "mdm" : /Linux|X11/i.test(ua) ? "linux-x86" : "";
  if (rec) {
    var card = document.querySelector('[data-card="' + rec + '"]');
    if (card) { card.classList.add("is-rec"); var b = card.querySelector(".dl-rec"); if (b) b.hidden = false; }
  }

  var repos = {};
  document.querySelectorAll("[data-repo]").forEach(function (el) { repos[el.dataset.repo] = true; });

  Object.keys(repos).forEach(function (repo) {
    fetch("https://api.github.com/repos/" + repo + "/releases/latest", { headers: { Accept: "application/vnd.github+json" } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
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
