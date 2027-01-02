// Light or dark, as somebody chose it in this browser (light-dark.js), before anything is painted: else a dark page would blink white as it opens.
// Not a module, as those wait for the page. Without a choice the style sheets follow the computer.
{
  const chosen = document.cookie.match(/(?:^|; )choicegraph-look=(light|dark)(?:;|$)/);
  if (chosen) document.documentElement.dataset.look = chosen[1];
}
