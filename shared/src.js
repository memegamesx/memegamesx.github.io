// Tags App Store links with the visitor's source (?src=ig / ?src=yt / ?src=share / ?src=share_<screen>) so
// App Store Connect > Campaigns shows ig-tnt, yt-pevot, etc. Default stays site-*.
(function () {
  var ok = function (v) { return /^(ig|yt|share(_[a-z]{1,12})?)$/.test(v || ''); }, src = null;
  try {
    var q = new URLSearchParams(location.search).get('src');
    if (ok(q)) sessionStorage.setItem('mg_src', q);
    src = sessionStorage.getItem('mg_src');
  } catch (e) {}
  if (!ok(src)) return;
  document.querySelectorAll('a[href*="apps.apple.com"]').forEach(function (a) {
    a.href = a.href.replace(/([?&]ct=)site-/, '$1' + src + '-');
  });
})();
