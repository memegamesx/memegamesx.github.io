// Tags App Store links with the visitor's source (?src=ig / ?src=yt / ?src=share) so
// App Store Connect > Campaigns shows ig-tnt, yt-pevot, etc. Default stays site-*.
(function () {
  var ok = { ig: 1, yt: 1, share: 1 }, src = null;
  try {
    var q = new URLSearchParams(location.search).get('src');
    if (q && ok[q]) sessionStorage.setItem('mg_src', q);
    src = sessionStorage.getItem('mg_src');
  } catch (e) {}
  if (!src || !ok[src]) return;
  document.querySelectorAll('a[href*="apps.apple.com"]').forEach(function (a) {
    a.href = a.href.replace(/([?&]ct=)site-/, '$1' + src + '-');
  });
})();
