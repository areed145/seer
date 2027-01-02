# Changelog

All notable changes to this project are documented here, in [Keep a Changelog](https://keepachangelog.com) form.

## Unreleased

### Added

- The console's project picker shows a project's label where there is one, and its name where there isn't (areed145/relay#798). The file is Relay's, the same in every piece.
- Seer looks for work when Dispatch says on Relay that there is some, in place of every 15 seconds (#94): tasks, cases to look into, closed cases and
  retrospectives. It still looks every `dispatch.recheck` (5 minutes) in case it missed an event. Until it has heard one, and without Relay, `dispatch.poll` works as
  before.
- `GET /api/cards?entity=` says what Seer has to show about one thing (#99), as the cards that every piece offers in one shape: what is known about it, and the
  lessons about it.
- A model isn't told who somebody is or where a home stands (#88). People go to it as "person 1" and "person 2", and Seer writes the names again in what comes back.
  Street addresses, coordinates, email addresses and phone numbers are left out. `private.people` and `private.words` in the config add to what Seer finds by itself,
  and `private.not_people` takes away.
- The roadmap and gaps pages say what Seer does at the lake house on December 29 (areed145/relay#708).
- An option that isn't safe now is left out of the comparison (areed145/relay#671), with those that fall back on it. The answer says why before it says what
  anything costs, and the cheapest option's risk is said with it. It needs a Dispatch whose tasks have `unsafe`.
- The options on a case, compared by what each costs (areed145/relay#635): the method `compare_options`, and `GET /cases/{id}/options`, the MCP tool
  `options_for_case` and `seer options`, which put a case's loss and its step's estimates from Dispatch through it. No model is asked. It needs a Dispatch whose
  steps have `estimates`.
- `investigate.projects` and `draft_lessons.projects` say whose cases Seer asks the model about by itself (#80), so that an
  exercise's cases don't use up the homes' limit. Dispatch steps sent to Seer and `draft_knowledge` still count for every project.
- A monthly limit on what the model may cost (#75). `spending.monthly` in the config, in dollars: before each request Seer sets aside the most it could cost, and
  doesn't send one that could go past the limit. Then questions get the lessons that apply, investigations keep their facts, and what Seer drafts by itself
  waits for the next month. `GET /api/info` and the console say what is spent and left, and an answer's `usage` has `usd`.
- Each project is offered only its own methods and the general ones (#73). `methods` in the config says which installed packages a project uses and which of
  Seer's own it leaves out. `GET /methods`, `POST /methods/{name}`, `list_methods`, `run_method` and `seer method` take a project.
- Six more methods (areed145/relay#514): `against_baseline` (a fouled filter or cooler, or a house's energy, at the same conditions), `before_and_after`,
  `against_peers`, `agreement` (two instruments), `replace_when` and `spares`. A method can take several series under one name, and each can be a tag.
- What is known about a thing (areed145/relay#599): with `draft_knowledge`, Seer drafts a page for each thing from its lessons, its closed cases and
  what documents in Dossier (`dossier.url`) say, a person accepts or declines it, and answers cite it. A statement whose lesson or document changed is
  marked as in doubt until a person says it holds or accepts a change. Every version is kept. `/knowledge`, `/drafts/knowledge`, the tabs Known and
  Changes in the console, the MCP tools `get_knowledge` and `draft_knowledge`, and `agents.knowledge.*`. An answer has `known`.
- Lessons drafted from closed cases (areed145/relay#28): with `draft_lessons`, Seer drafts what happened, why, and what to do next time, each resting on
  evidence from the case, and a person accepts or declines it. No answer uses a draft. `GET` and `POST /drafts/lessons`, `/accept` and `/decline`, a Drafts
  tab in the console, the MCP tools `draft_lesson` and `lesson_drafts`, and `agents.lesson.drafted` and `.declined`. A lesson has `evidence`, and a
  project's `open` counts its drafts.
- Methods: calculations that Seer runs and a model may only pick and explain (areed145/relay#514). The first four are `decline` (Arps),
  `against_curve` (such as a pump against its maker's curve), `remaining_life` and `failure_history` (Weibull and Crow-AMSAA). Each gives its
  range, basis and inputs, or refuses and says what is missing. They read tags from Sigint with `sigint.url`. `GET /methods`,
  `POST /methods/{name}`, the MCP tools `list_methods` and `run_method`, and `seer method`. An answer keeps the whole result in its
  `steps`. A package adds more under the entry-point group `seer.methods`. No neighbor can be named `method` any more.
- One project at a time (areed145/relay#555): `N` in the console picks one, or all, and a question or lesson about nothing in particular is part of the
  one shown. Answers, lessons and investigations have a `project`, found from what they are about; those there already are sorted when Seer starts.
  `GET /api/projects`, `project=` on their lists, `project` when asking or adding, and the MCP tool `list_projects`. `agents.answer.given`, `agents.lesson.added`
  and `agents.hypothesis.posted` say it as `namespace`.

### Fixed

- `methods.<project>.without` left out only Seer's own methods, and ignored one of a package without a word (#86). It leaves out any now.
- When another piece takes too long, the error names that, where it ended in nothing.
- A question asked while the model can't be reached is answered with the lessons that apply and says why (#75). It was an error, and a Dispatch step sent to Seer
  stayed claimed.
- A method that finds no readings of a tag says that the tag may need its site in front (areed145/relay#638).
- A method can use a tag that reports only changes and said nothing in the time asked for (#79): it gets the last value before that, at its own time. It was refused
  as having no readings.
- A lesson that an agent adds with the MCP tool `add_lesson` is a draft until a person accepts it (#70). It was in every answer at once. The tool returns the
  draft, whose `case_id` is null and `origin` is where the agent says it comes from.
- One project's lessons no longer show in another's answers, investigations or cases, not even as ones that may not apply (#63), unless the question
  names the very thing they are about.
- An investigation lists only its own project's other cases and commands (#65).
- Without Dispatch, Seer asks Relay (`relay_api.url`) or else Sigint for each project's sites and whether it is an exercise, which Lattice doesn't know (#62).
- Seer looks a thing up in whichever Lattice namespace has it, not only in `lattice.namespace` (areed145/relay#452). For a case at another
  project's site it knew no names, and nothing about what the thing connects to. The configured one is still asked first, and the others
  that Seer's token can read only when that one doesn't have it.

### Changed

- The roadmap page leaves what runs at the lake to Relay's roadmap, which keeps it for every piece (areed145/relay#653).
- Where a lesson came from is its `origin`, no longer its `source`, which on a message is who sent it (#43). A store is brought up to date
  when Seer starts. Callers may still send `source`, and lessons and `agents.lesson.added` have both for now. That kind has a version 2:
  register `examples/kinds/agents.yaml` at the hub before Seer sends it.
- The review check on a pull request fails when nothing was reviewed and warns when it was only skimmed, and the drills job runs every drill in Relay's `drill/`
  (areed145/relay#406). It prints how
  the review ended, in the review's own words (areed145/relay#419).
- The files every piece's terminal console shares are Relay's latest: a console can open with a person's own sign-in
  (areed145/relay#368). Nothing here uses it yet.
- The files every piece's terminal console shares are Relay's latest: a console can have the browser keep a line of text
  (areed145/relay#339). Nothing here uses it yet.
- The project pages say what is built and that Seer runs at the lake house, without a model or its look into
  each case (areed145/relay#290, areed145/relay#336, areed145/relay#31).
- The terminal console's Home starts with what needs a look, without the banner, and a click or tap on a line opens its tab. The footer has
  only the keys that do something, `?` leaves out the rest in a console that only shows things, and a column with nothing in it isn't
  shown (#25).

### Fixed

- The automatic review of a pull request waits for the agents it starts, and no longer ends with nothing reviewed (areed145/relay#427).
- A lesson about something past the 500 things that Lattice lists for a case is found, and marked as connected (#56). It counted as about
  something else. A look into a case no longer says that Lattice doesn't connect a command's target when Lattice listed only a part.
- A drafted alarm stays with its sensor (#24). It named a device and a role, and with two temperatures on one device the role could go to the
  other one. It now names the sensor itself, as Conn's form does.
- When Seer refuses its config, the error names the setting and no longer repeats its value, which can be a token (#54).
- Seer doesn't start when the config file it was given isn't there (areed145/relay#422). It ran on its defaults, without the token the
  file asks for. The image names `/etc/seer/seer.yaml`: to run it without a file, set `SEER_CONFIG` to nothing.
- The MCP tool `add_lesson` takes `source`, the old name of `origin`, as the HTTP API does (#46).
- A lesson about something upstream isn't shown on a case that went wrong before it did (#49): a well with a stuck valve of its own was told
  to merge into a compressor trip that came three hours later.
- A tool call to another piece's MCP server no longer goes out on a connection that the piece is about to close: an idle one is let
  go after 2 seconds, as Seer's other calls already did. The `mcp` extra needs fastmcp 4 (#42).
- An alarm drafted for a lock isn't the wrong way round (#40): the model is told what on and off are for it. A `lock.` of Home
  Assistant reads on when it is locked, and a `binary_sensor.` on a lock when it is unlocked.
- Seer no longer loses a request to Lattice or Dispatch now and then (#38). It lets an idle connection go before the
  other piece does, so a request can't go out just as that one hangs up.
- Seer won't start with a secret such as `"p-${NAME}"` or `"${NAME:-}"` (areed145/relay#231). A variable has to be the whole
  value: with anything around it, the text in the file was taken as the secret. `nats.password` and `nats.token` read
  the environment too (areed145/relay#227), and one whose variable isn't set is an error.
- An empty `SEER_TOKEN`, such as a blank line in an env file, no longer turns off the `http.token` in the config file and leaves the API open (areed145/relay#220). With no token in the file, Seer runs open as before.
- `${NAME}` in `http.token` reads the environment, and Seer won't start if it isn't set. Before, the text `${NAME}` itself was the token (#15).
- `${NAME}` in the `token` of `dispatch`, `lattice` and a neighbor reads the environment, as the docs said. Before, Seer sent the text `${NAME}` itself (areed145/relay#80).
- VS Code picks this folder's own `.venv`: the dev kit no longer sets `python.defaultInterpreterPath` to `${workspaceFolder}/...`, which reported an invalid interpreter in the multi-root workspace, and the dev container writes `/workspaces/ops-os.code-workspace` (areed145/relay#133).

### Added

- Seer remembers what people learned from their cases (areed145/relay#59). With `dispatch.url` set it reads Dispatch's retrospectives and
  keeps the lesson of each, about the same entities and tagged with the alarm. `dispatch.learn: false` turns that off, and a Dispatch
  without them changes nothing. `GET /cases/{id}/lessons` and the MCP tool `lessons_for_case` give the lessons that bear on a case, without
  asking the model. A lesson from the same alarm now ranks first, also in answers and in a look into a case.
- A look into a case lists what people decided on earlier cases about the same thing, and why (`past decision`), and a Dispatch neighbor's
  `list_decisions` tool lets an answer look them up (areed145/relay#52). It needs a Dispatch with `/decisions`; with an older one they are
  listed as not read.
- Seer looks into each case as it opens in Dispatch, without being asked: commands, mode changes and changed settings before it, what it
  depends on, other and earlier cases, last values and lessons. It posts what could have caused it, each cause validated, invalidated or
  inconclusive with its evidence, as `agents.<site>.hypothesis.posted`. The facts are there first, while the model weighs them, and each
  case is put to the model once. Off without the new `investigate` section; it needs `dispatch.url`,
  and reads more with the new `helm` and `relay_api`. Also `POST` and `GET /investigations`, the MCP tools `investigate_case` and
  `case_investigations`, and `seer investigate` (areed145/relay#67).
- Seer turns a sentence into a draft change to a process in Dispatch, for a person to check: `POST /drafts/process`, the MCP tool
  `draft_process` and `seer draft-process`. Needs `dispatch.url` and a Dispatch that lets an agent keep a draft
  (areed145/dispatch#66).
- Seer turns a sentence into a draft alarm in Sigint, for a person to check: `POST /drafts/alarm`, the MCP tool `draft_alarm` and
  `seer draft`. It says what is missing, what it guessed and what an alarm can't say. Needs `lattice.url` and the new
  `sigint.url`, and a provider with `fill`, which `anthropic` has (areed145/relay#226).
- `0` in the terminal console goes to another piece's, in the same browser tab, once `OPS_OS_LINKS` says where the pieces are
  (areed145/relay#193, #16). A phone's key bar has a button for it.
- A terminal console: `seer` with no command, and in the browser at `/`, on a computer or a phone. It shows answers with what they drew on, and lessons. It asks questions, follows up, keeps an answer as a lesson, and adds, edits and forgets lessons. The web page moves to `/web`. `http.console`, `http.console_sign_in`, `http.console_person`, `http.console_act` and `http.consoles` set how it is served. Opened without a sign-in it only shows things (#13).
- Lessons are recalled by entity and relationship before words (areed145/relay#104). With `lattice.url` set, a lesson
  about something upstream applies while that has an open case in Dispatch, one about something downstream applies
  because this affects it, and one that only shares words with the question is marked as one that may not apply. An
  answer's `recalled` says why each lesson was picked.
- The shared developer kit's work tracking: bug and gap issue forms, a pull request template that links its issue, a Triage workflow that keeps the `needs triage` label honest, a Drills workflow that runs the five drills in `relay/drill/` against each change, and a shorter "Working here" section in `CLAUDE.md`.
