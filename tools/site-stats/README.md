# The stats job for openrattle.org

The web page shows numbers from GitHub: stars, contributors, commits ahead of upstream, merged pull requests, and the fork table. This job keeps them current, for free. No count is typed by hand anywhere: not on the page, not in the README.

| Part | What it does |
|---|---|
| `numbers.json` | The one list of numbers: each one's name, words, format, where GitHub's API has it, and where it shows |
| `src/stats.js` | All the logic: which GitHub calls to make, how to check the answers, what the file looks like |
| `src/main.mjs` | One run: reads the last `stats.json`, asks GitHub, writes the new file only if the run succeeded |
| `src/card.js` | Draws `card.svg` from the file: the picture of our numbers and the fork table that the README shows |
| `publish.sh` | One run and its commit: `src/main.mjs`, then `stats.json` and `card.svg` are committed and pushed if they changed |
| `stats.yml` | The workflow of the public repo [`openrattleorg/stats`](https://github.com/openrattleorg/stats): four times an hour it runs `publish.sh` from this repo's `main` |
| `desktop.py` | The same `publish.sh` every five minutes from a core maintainer's desktop, because GitHub starts the workflow's timer hours late |
| [`site/live-stats.js`](../../site/live-stats.js) | The page's side: reads `https://raw.githubusercontent.com/openrattleorg/stats/main/stats.json`, and asks GitHub's public API itself when that file is more than 15 minutes old |

## Three layers, so no one of them has to work

| Layer | Gives | When it fails |
|---|---|---|
| The page's own build | Every number, as of the last deploy | Never: it is the page |
| `stats.json` (the workflow's timer, and a desktop) | Every number and the fork table, minutes old when either writer runs | The page uses the next layer; after 12 hours the `welcome` workflow opens an issue |
| GitHub's API, from the visitor's browser | Stars, forks, commits ahead, merged pull requests, as of now | The visitor's address has used its 60 calls an hour: the page keeps what it has and shows no error |

## Adding a number, or a place to show one

| To | Change |
|---|---|
| Show an existing number somewhere else on the page | Put `data-stat="KEY"` on an element that holds only text. The build fills it and the script keeps it current |
| Show it on the page's stats block or the README card | Add `page` or `card` to its `shown` in `numbers.json` |
| Change how it is written | Its `format` in `numbers.json`: `plain` (1436) or `grouped` (1,436) |
| Add a new number | One line in `numbers.json`; the value in `repo` of the file (`src/stats.js`) and in `values` of `.github/scripts/fork_table.py`; and, if GitHub's API gives it to a browser in one call, one line in `LIVE` of `site/live-stats.js` |

The tests fail when the list, the file, the page and the script disagree.

## Rules it keeps

- **A page view costs nothing.** Visitors read a static file from GitHub's raw file CDN. No Cloudflare Worker, bucket or KV is involved, so nothing here spends Cloudflare quota.
- **The data has its own repo.** A commit every few minutes would bloat every clone of rattle, so `stats.json` lives in `openrattleorg/stats`, which holds only the workflow and that file. Only its admins and its own Actions token can push there.
- **No secret in GitHub.** The workflow uses GitHub's built-in token, which reads public data (1,000 calls an hour) and pushes to its own repo. One round makes at most 39 calls. A run is one round, or up to four until every fork has been looked at once, so an hour of four runs stays under 625. The desktop writer keeps its own token in the desktop's keychain: fine-grained, `openrattleorg/stats` only, Contents read and write.
- **Two writers, one file.** Both start from the newest file and push a plain commit. When both run in the same minute GitHub refuses the second push, and the first one's file stands. Nobody force-pushes.
- **A visitor sends GitHub nothing of their own.** The page's requests carry no cookie, no referrer and no header of ours, read public data only, and are made only when the file is old.
- **A GitHub failure writes nothing.** No answer, a rate limit, a 5xx or an answer in another shape stops the run, and the last good file stays. Its `as_of` date then gets older, and the page says so ("updated 40 min ago").
- **The code is reviewed here.** The workflow runs `tools/site-stats` from rattle's `main`, so a change to the job goes through a rattle pull request. The rattle checkout gets no token.
- **No email address is kept.** People without a GitHub account are counted, never stored.

GitHub starts a timed workflow late, and in December 2026 ran this one every three to nine hours instead of every five minutes. That is why there are two writers and why the page asks GitHub itself. With a desktop awake the file is at most about ten minutes old (five between runs, five in GitHub's raw CDN); with none, stars, forks, commits ahead and merged pull requests are still at most 15 minutes old for a visitor GitHub answers, and the contributor count and the fork table wait for the timer.

## The file

```json
{
  "version": 1,
  "updated": "2026-12-20T12:10:00Z",
  "as_of": "2026-12-20T12:10:00Z",
  "repo": {"name": "openrattleorg/rattle", "stars": 24, "forks": 17, "ahead": 1028, "contributors": 22, "merged_prs": 433},
  "forks": {"complete": true, "rows": [{"name": "openrattleorg/rattle", "ahead": 1028, "contributors": 22, "stars": 24}]},
  "state": {}
}
```

| Field | Meaning |
|---|---|
| `updated` | When the file was written |
| `as_of` | The oldest check behind any number in it. The page's "updated N min ago" uses this one |
| `repo` | Our own numbers. `null` until the first measure is done |
| `forks.rows` | The top ten forks in rank order: most commits ahead, then contributors, then stars, then name |
| `forks.complete` | `true` once every fork of upstream has been looked at. The page rewrites its table only then |
| `state` | The job's own notes for its next run: the forks it tracks, where the sweep is. The page ignores it |

For Open Rattle, commits ahead is GitHub's `ahead_by` for upstream's default branch against ours, and contributors are the people with commits on ours who have none on upstream's, bots left out. Every other fork is measured against our main instead: a fork that merged our work would otherwise be credited with our commits and our people. Ours holds every upstream commit, so what is left is the fork's own work: its `ahead_by` against our main, and the distinct authors of those commits (an account, else an email held only for the count), bots left out.

## Tests

```sh
python3 -B -m unittest discover -s .github/scripts -p 'test_site_stats.py'
python3 -B -m unittest discover -s .github/scripts -p 'test_live_stats.py'
```

Both need `node`. They run the real code against a made-up GitHub and a made-up page.

## Setting it up (maintainers, once)

1. Create the public repo `openrattleorg/stats` with this `stats.yml` as `.github/workflows/stats.yml`, under the same licence.
2. In its Settings → Actions → General, give the workflow read and write permission.
3. Run the workflow once by hand (Actions → stats → Run workflow); after that the timer takes over.
4. Protect its `main` branch so only admins and its Actions can push.
5. On a core maintainer's desktop: make a fine-grained token for `openrattleorg/stats` alone with "Contents: Read and write", then `python3 tools/site-stats/desktop.py token` and `python3 tools/site-stats/desktop.py install`.

When `stats.yml` changes here, copy it to `openrattleorg/stats` too.

### Turning it off

Disable the workflow in `openrattleorg/stats` and run `python3 tools/site-stats/desktop.py uninstall` on each desktop. The last file stays, and the page shows it with its true age, topping up from GitHub's API what it can.
