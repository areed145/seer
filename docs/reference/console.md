# Console

`seer serve` serves Seer's terminal console in the browser at `/`: open `http://<host>:8104/` on a computer or a phone. The
same console opens in a shell with `seer` (see [Command line](cli.md)). It works Seer over its HTTP API.

![Answers, with the highlighted one in full](../assets/terminal-answers.png)

| Tab | Key | Shows |
|---|---|---|
| Home | `1` | What needs a look (Relay or a neighbor away, a draft that waits, something known that is in doubt, no lessons yet), the newest answers and lessons, and what this Seer answers from |
| Answers | `2` | The newest 100 [answers](../explanation/answers.md). In full: the lessons it had, which it cited and why each was picked, and its tool calls |
| Lessons | `3` | The newest 500 [lessons](../explanation/lessons.md) |
| Drafts | `4` | [Lessons Seer drafted](../explanation/lessons.md#drafted-from-a-closed-case) that wait for a person, each with its evidence |
| Known | `5` | [What is known](../explanation/knowledge.md) about each thing, with what every statement rests on and which are in doubt |
| Changes | `6` | The changes to what is known that Seer drafted and that wait for a person |

The highlighted row is shown in full below its table. A click or tap on a line under **Needs a look** opens its tab. A column with
nothing in it isn't shown, and the keys at the bottom are the ones that do something.

| Key | Does |
|---|---|
| `[` `]` | The tab before, the tab after |
| `↑` `↓`, `tab` | Move; to the detail, to scroll it, and back |
| `/`, `esc` | Show only rows with these words; clear that |
| `N` | Another project, or all of them, when there is [more than one](../explanation/answers.md#one-project-at-a-time). A question or lesson about nothing in particular is part of the one shown |
| `0` | Go to another piece of Ops OS, once `OPS_OS_LINKS` [says where they are](https://areed145.github.io/relay/reference/console/#going-to-another-piece) |
| `r`, `?`, `q` | Refresh, show the keys, quit |
| `a` | Ask a question. The console goes to the answer when it comes; until then you can go on with something else |
| `f` | On an answer: follow up on it. Seer gets the earlier question and answer, and the same entities and case |
| `l` | On an answer: keep it as a lesson, after you have changed it to what was learned |
| `n`, `e`, `x` | On Lessons: a new one, edit, or forget it for good |
| `y`, `d` | On Drafts: accept it as a lesson, after changing its words if you like, or decline it |
| `h` | On Known: say that a statement in doubt still holds |
| `y`, `d` | On Changes: accept them, in your own words if you like and without those whose box you empty, or decline them all |

In a form, `enter` sends from a one-line field and `ctrl+s` from anywhere.

## In the browser

- **Addresses.** Each tab has its own (`/#lessons`), for bookmarks and links. A reload comes back to it.
- **Times** are in the browser's time zone.
- **On a phone,** tap a tab, a row or a key in the footer, and swipe to scroll. The bar at the bottom has the keys a phone
  lacks, and `⌨` opens the keyboard to type a question. `?fontsize=11` in the address fits more on the screen.
- **Sign-in.** When Seer has a `SEER_TOKEN`, the page asks for it once and stays signed in for 30 days.
- **Who asks.** What is asked is kept as asked by `http.console_person`, or `console` when it isn't set.
- **Open to anyone.** `http.console_sign_in: false` skips the sign-in, for a network where everyone may look, and so does
  having no token at all. Such a console only shows things. With `http.console_act: true` whoever opens it, a script
  included, can also ask, which can cost money with a paid model, and change or forget lessons.
- **Behind a proxy,** pass WebSockets and the `Host` header on.

![Asking on a phone](../assets/terminal-phone.png){ width="320" }

`http.consoles` limits how many can be open at once, and `http.console: false` turns the served console off (see
[Configuration](configuration.md)).

## The web page

The web page is at `/web`. It only shows things. It asks for the token once and keeps it in the browser.
