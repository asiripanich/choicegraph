# The interactive graph page

`to_html` in `../render.py` fills `page.html` with the graph's JSON, `page.js` and
vis-network, so a page is one file that needs no network.

| file | is |
|---|---|
| `page.html` | the layout, the colours and the slots (`{{data}}` and so on) |
| `page.js` | which boxes show, where they go and what a click does |
| `vis-network.min.js` | draws the boxes and arrows; not ours, don't edit |

vis-network 10.1.7, MIT or Apache-2.0 (used here under MIT, see `LICENSE-vis-network`), unchanged from
<https://cdn.jsdelivr.net/npm/vis-network@10.1.7/standalone/umd/vis-network.min.js>

SHA-256 `fac798962e6408f2be778cf5493278ab68da1f69f3efaa753f24e2ed2ff392af`

To update it, download the new version's file, then change the version and the SHA-256 here
(a test compares them).
