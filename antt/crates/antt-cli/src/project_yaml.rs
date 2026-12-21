// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The project notes a repository written in Rattle or AnTT keeps at its root: what is
//! open (TODO), what went wrong and the check that stops it coming back (MISTAKES),
//! the development checklist (REDTEST-CHECKLIST) and the rest. `antt check` of a
//! project writes each one that is missing at the root of the project's Git
//! repository, never over a file that is there, and says so on stderr. Setting
//! ANTT_NO_PROJECT_YAML to anything turns it off.
//!
//! The text of each file is docs/templates/project-yaml in the Open Rattle repository;
//! a test keeps the two the same.

use std::path::{Path, PathBuf};

/// The environment variable that turns the files off.
pub const OFF: &str = "ANTT_NO_PROJECT_YAML";

/// Each file's name and its text.
pub const FILES: &[(&str, &str)] = &[
    (
        "ARCHITECTURE.yaml",
        r####"# The modules of the project, what each owns, and which way the dependencies
# point.
# Enforced by: check_project_yaml.py (shape); a dependency test that fails
# when a module imports one listed below it
schema: architecture-v1
document: ARCHITECTURE
purpose: "The modules of the project, what each owns, and which way the dependencies point."
enforced_by: "check_project_yaml.py (shape); a dependency test that fails when a module imports one listed below it"
row_shapes:
  modules: [id, path, owns, depends_on]
# style: one paragraph on the overall shape
style: null
modules: []
# modules row:
# - id: kebab-case module id
#   path: its folder
#   owns: the one responsibility it has
#   depends_on: module ids it may use; never one that uses it
"####,
    ),
    (
        "AUDIT-ADDENDUM.yaml",
        r####"# Project rules a reviewer applies on top of the general audit: what is
# special about this repository.
# Enforced by: check_project_yaml.py (shape); each assertion names the test
# that checks it
schema: audit-addendum-v1
document: AUDIT-ADDENDUM
purpose: "Project rules a reviewer applies on top of the general audit: what is special about this repository."
enforced_by: "check_project_yaml.py (shape); each assertion names the test that checks it"
row_shapes:
  assertions: [id, rule, checked_by]
assertions: []
# assertions row:
# - id: kebab-case id
#   rule: what must hold
#   checked_by: the test or gate
"####,
    ),
    (
        "AUDIT-EVIDENCE.yaml",
        r####"# Receipts for audits that ran: which commit, what was checked, and the
# result.
# Enforced by: check_project_yaml.py (shape); AUDIT-LOCK.yaml cites one of
# these receipts before a release
schema: audit-evidence-v1
document: AUDIT-EVIDENCE
purpose: "Receipts for audits that ran: which commit, what was checked, and the result."
enforced_by: "check_project_yaml.py (shape); AUDIT-LOCK.yaml cites one of these receipts before a release"
row_shapes:
  receipts: [id, commit, scope, result]
receipts: []
# receipts row:
# - id: audit-YYYY-MM-DD
#   commit: the commit audited
#   scope: what was read
#   result: pass or the findings it raised
"####,
    ),
    (
        "AUDIT-LOCK.yaml",
        r####"# Release readiness. Set status to ready only when a release audit passed for
# the exact commit being released.
schema: audit-lock
document: AUDIT-LOCK
enforced_by: "the release workflow refuses to publish unless status is ready for the tagged commit"
release_readiness:
  status: not-ready
  reason: No release audit has run yet.
# When ready:
#   status: ready
#   commit: the released commit
#   audited_by: the reviewer and date
"####,
    ),
    (
        "AUDIT.yaml",
        r####"# Audit lanes over every source area, and open findings only. Every tracked
# source path belongs to one lane.
schema: audit
document: AUDIT
enforced_by: "the audit runs each lane; check_project_yaml.py (shape)"
row_shapes:
  lanes: [id, paths, inspect]
  findings: [id, lane, summary, todo]
purpose: Lanes over every source area with what each lane inspects; open findings only, each bound to TODO, MISTAKES
  and a lane.
lanes: []
# Lane shape:
# - id: app
#   paths: [src]
#   inspect:
#   - what a reviewer checks in this area
findings: []
# Finding shape:
# - id: kebab-case-id
#   lane: app
#   summary: the defect, with file references
#   todo: the TODO.yaml id that fixes it
"####,
    ),
    (
        "CHANGELOG.yaml",
        r####"# User-visible changes per release, newest first.
# Enforced by: check_project_yaml.py (shape); the release workflow refuses a
# tag with no entry here
schema: changelog-v1
document: CHANGELOG
purpose: "User-visible changes per release, newest first."
enforced_by: "check_project_yaml.py (shape); the release workflow refuses a tag with no entry here"
row_shapes:
  releases: [version, date, changes]
releases: []
# releases row:
# - version: the version
#   date: YYYY-MM-DD
#   changes: list of user-visible changes
"####,
    ),
    (
        "CI-CACHE.yaml",
        r####"# What CI caches, the key of each cache, and when the key changes.
# Enforced by: check_project_yaml.py (shape); a workflow lint that fails on a
# cache step not listed here
schema: ci-cache-v1
document: CI-CACHE
purpose: "What CI caches, the key of each cache, and when the key changes."
enforced_by: "check_project_yaml.py (shape); a workflow lint that fails on a cache step not listed here"
row_shapes:
  caches: [id, paths, key, workflow]
caches: []
# caches row:
# - id: kebab-case id
#   paths: what is cached
#   key: what the key hashes
#   workflow: the workflow file
"####,
    ),
    (
        "CICD.yaml",
        r####"# Every CI and release workflow, what it runs and when.
# Enforced by: check_project_yaml.py (shape); a workflow lint that fails on a
# workflow not listed here
schema: cicd-v1
document: CICD
purpose: "Every CI and release workflow, what it runs and when."
enforced_by: "check_project_yaml.py (shape); a workflow lint that fails on a workflow not listed here"
row_shapes:
  workflows: [file, runs_on, does]
workflows: []
# workflows row:
# - file: the workflow path
#   runs_on: events that start it
#   does: what it checks or ships
"####,
    ),
    (
        "CLOUD.yaml",
        r####"# Every hosted service the project uses, what for, and who can change it.
# Enforced by: check_project_yaml.py (shape); a deploy step that refuses a
# target not listed here
schema: cloud-v1
document: CLOUD
purpose: "Every hosted service the project uses, what for, and who can change it."
enforced_by: "check_project_yaml.py (shape); a deploy step that refuses a target not listed here"
row_shapes:
  services: [id, kind, used_for, owner]
services: []
# services row:
# - id: kebab-case id
#   kind: hosting, DNS, storage...
#   used_for: what runs there
#   owner: who can change it
"####,
    ),
    (
        "CONTRIBUTING.yaml",
        r####"# How to send a change: the steps, the checks a change must pass, and the
# review it gets.
# Enforced by: check_project_yaml.py (shape); the pull request template links
# here
schema: contributing-v1
document: CONTRIBUTING
purpose: "How to send a change: the steps, the checks a change must pass, and the review it gets."
enforced_by: "check_project_yaml.py (shape); the pull request template links here"
row_shapes:
  steps: [id, do]
# license: the license contributions are made under
license: null
steps: []
# steps row:
# - id: kebab-case id
#   do: what the contributor does
"####,
    ),
    (
        "DECISIONS.yaml",
        r####"# Settled decisions, each with the reason and what would reopen it.
# Enforced by: check_project_yaml.py (shape); a reversal edits the decision
# here, never a second file
schema: decisions-v1
document: DECISIONS
purpose: "Settled decisions, each with the reason and what would reopen it."
enforced_by: "check_project_yaml.py (shape); a reversal edits the decision here, never a second file"
row_shapes:
  decisions: [id, decided, why, date, reopen_when]
decisions: []
# decisions row:
# - id: kebab-case id
#   decided: the decision
#   why: the reason
#   date: YYYY-MM-DD
#   reopen_when: the evidence that would reopen it
"####,
    ),
    (
        "DEPENDENCIES.yaml",
        r####"# Every third-party dependency, its pinned version, and why it is needed.
# Enforced by: check_project_yaml.py (shape); a lock-file check that fails on
# a dependency not listed here
schema: dependencies-v1
document: DEPENDENCIES
purpose: "Every third-party dependency, its pinned version, and why it is needed."
enforced_by: "check_project_yaml.py (shape); a lock-file check that fails on a dependency not listed here"
row_shapes:
  dependencies: [name, version, why, license]
dependencies: []
# dependencies row:
# - name: the crate or package
#   version: the exact pinned version
#   why: what it is used for
#   license: its license
"####,
    ),
    (
        "DEVELOPMENT-CHECKS-ADOPTION.yaml",
        r####"# Which shared checks this project has adopted, and the switch that turns them
# on or off.
# Enforced by: check_project_yaml.py (shape); the checks read `audit` and skip
# when it is off
schema: development-checks-adoption-v1
document: DEVELOPMENT-CHECKS-ADOPTION
purpose: "Which shared checks this project has adopted, and the switch that turns them on or off."
enforced_by: "check_project_yaml.py (shape); the checks read `audit` and skip when it is off"
row_shapes:
  adopted: [check, since, state]
# audit: on
audit: null
adopted: []
# adopted row:
# - check: the shared check
#   since: YYYY-MM-DD
#   state: on or off
"####,
    ),
    (
        "DEVELOPMENT-CHECKS.yaml",
        r####"# Every check a change must pass before it merges, with its command.
# Enforced by: check_project_yaml.py (shape); CI runs each command listed here
schema: development-checks-v1
document: DEVELOPMENT-CHECKS
purpose: "Every check a change must pass before it merges, with its command."
enforced_by: "check_project_yaml.py (shape); CI runs each command listed here"
row_shapes:
  checks: [id, command, when, proves]
checks: []
# checks row:
# - id: kebab-case id
#   command: the command
#   when: pre-commit, pre-push or CI
#   proves: what a pass means
"####,
    ),
    (
        "DEVICE-CHECKLIST.yaml",
        r####"# Checks that need a real device, what each needs, and the last result.
# Enforced by: check_project_yaml.py (shape); a release needs every row passed
# on the released commit
schema: device-checklist-v1
document: DEVICE-CHECKLIST
purpose: "Checks that need a real device, what each needs, and the last result."
enforced_by: "check_project_yaml.py (shape); a release needs every row passed on the released commit"
row_shapes:
  checks: [id, device, steps, last_result]
checks: []
# checks row:
# - id: kebab-case id
#   device: the hardware needed
#   steps: what to do
#   last_result: pass, fail or not run, with the commit
"####,
    ),
    (
        "DOCUMENTATION.yaml",
        r####"# Every root document of this repository, exactly, with what it owns.
# Add each new root document here in the same change that adds it.
schema: documentation
document: DOCUMENTATION
enforced_by: "check_project_yaml.py fails on a root document not listed under body.ownership"
body:
  ownership:
    README.md: "What the project is and how to build it."
    ARCHITECTURE.yaml: "The modules of the project, what each owns, and which way the dependencies point."
    AUDIT-ADDENDUM.yaml: "Project rules a reviewer applies on top of the general audit: what is special about this repository."
    AUDIT-EVIDENCE.yaml: "Receipts for audits that ran: which commit, what was checked, and the result."
    AUDIT-LOCK.yaml: "Release readiness."
    AUDIT.yaml: "Lanes over every source area; open findings only."
    CHANGELOG.yaml: "User-visible changes per release, newest first."
    CI-CACHE.yaml: "What CI caches, the key of each cache, and when the key changes."
    CICD.yaml: "Every CI and release workflow, what it runs and when."
    CLOUD.yaml: "Every hosted service the project uses, what for, and who can change it."
    CONTRIBUTING.yaml: "How to send a change: the steps, the checks a change must pass, and the review it gets."
    DECISIONS.yaml: "Settled decisions, each with the reason and what would reopen it."
    DEPENDENCIES.yaml: "Every third-party dependency, its pinned version, and why it is needed."
    DEVELOPMENT-CHECKS-ADOPTION.yaml: "Which shared checks this project has adopted, and the switch that turns them on or off."
    DEVELOPMENT-CHECKS.yaml: "Every check a change must pass before it merges, with its command."
    DEVICE-CHECKLIST.yaml: "Checks that need a real device, what each needs, and the last result."
    DOCUMENTATION.yaml: "This list: every root document and what it owns."
    ENFORCEMENT.yaml: "Each project rule and the gate that fails when it is broken. A rule with no gate is advice, not a rule."
    EXTERNAL-IDENTITIES.yaml: "Every account, domain and name the project holds outside the repository."
    FIXLOG.yaml: "Bugs fixed, with the cause and the test that now catches it."
    FOLDER.yaml: "What each top-level folder holds, so nothing lands in the wrong place."
    FORK-CHANGES.yaml: "For a fork: every upstream file it edits, renames or deletes, with the reason."
    FORMATS.yaml: "Every file or wire format the project reads or writes, and its version."
    FUNCTION-COVERAGE.yaml: "Which production functions a test runs, counted from a coverage run."
    FUNCTION-INVENTORY.yaml: "Every production function, listed by a script, each mapped to its tests."
    FUNCTIONALITY-CHECKLIST.yaml: "Every feature, Yes or No; the only ledger of missing features."
    GOVERNANCE.yaml: "Who decides what, how a maintainer is added, and how disagreements are settled."
    GUIDANCE-RATIONALE.yaml: "Why each project rule exists, so a later change keeps its purpose."
    HIGHER-MODEL-OPINION.yaml: "Opinions asked of a stronger reviewer model on one question, kept with the commit it read."
    LICENSES.yaml: "The project's license and the license of everything it ships."
    LINT-RULES.yaml: "Every lint the project turns on or off, and why."
    MISTAKES.yaml: "Lessons, each bound to its check."
    MODIFICATION-POLICY.yaml: "Which files may be changed by whom, and which only by a generator."
    MODULE.yaml: "For a shared module the project publishes: its name, version, and the projects that use it."
    MYTHOS-QUESTIONS.yaml: "Open questions batched for one consultation."
    NAMING.yaml: "How the project names things: words it uses, and names it retired."
    OPERATIONS.yaml: "How to run, monitor and recover the project in production."
    OPTIMIZE.yaml: "/optimize rulings, one status each."
    OWNERSHIP.yaml: "Who owns each area of the code, for review and for questions."
    PERFORMANCE.yaml: "Performance budgets and the measurements against them."
    PLAN.yaml: "The current plan: the next milestones and what each needs."
    PRIVACY.yaml: "What personal data the project touches, where it goes, and how long it stays."
    PROVIDER-SETUP.yaml: "How each external provider is set up, so it can be rebuilt from scratch."
    REDTEST-CHECKLIST.yaml: "Every module mapped to its checks, with status."
    REDTEST-RESUME.yaml: "Where the last development-check run stopped, so the next one resumes there."
    REFERENCE.yaml: "The reference this project is measured against, and how features map to it."
    RELEASE_NOTES.yaml: "Notes for the next release, written as changes land."
    REQUIRED-ASSERTIONS.yaml: "Assertions every change must keep, each with the test that checks it."
    RETIREMENT.yaml: "Features, files and services that were retired, and what replaced them."
    ROADMAP.yaml: "Where the project is going, by area, and what is done."
    SEARCH-INDEXING.yaml: "For a public site: which pages search engines may index, and the sitemap."
    SECRETS.yaml: "Every secret the project needs: its name and where it is kept. Never the value."
    SECURITY.yaml: "How to report a security bug, what counts as one, and how reports are handled."
    TEST-INVENTORY.yaml: "Every test harness and how many tests each holds, with its run command."
    TODO.yaml: "Open work only."
    UI-DESIGN.yaml: "The visual rules of the interface: colors, type, spacing and components."
    UPSTREAM.yaml: "For a fork: the upstream repository, how it is synced, and the last sync."
    VERIFICATION.yaml: "How each claim the project makes is verified, and the latest evidence."
"####,
    ),
    (
        "ENFORCEMENT.yaml",
        r####"# Each project rule and the gate that fails when it is broken. A rule with no
# gate is advice, not a rule.
# Enforced by: check_project_yaml.py (shape); each gate listed here runs in CI
schema: enforcement-v1
document: ENFORCEMENT
purpose: "Each project rule and the gate that fails when it is broken. A rule with no gate is advice, not a rule."
enforced_by: "check_project_yaml.py (shape); each gate listed here runs in CI"
row_shapes:
  rules: [id, rule, gate]
rules: []
# rules row:
# - id: kebab-case id
#   rule: what must hold
#   gate: the test, lint or workflow that fails
"####,
    ),
    (
        "EXTERNAL-IDENTITIES.yaml",
        r####"# Every account, domain and name the project holds outside the repository.
# Enforced by: check_project_yaml.py (shape); reviewed at each release
schema: external-identities-v1
document: EXTERNAL-IDENTITIES
purpose: "Every account, domain and name the project holds outside the repository."
enforced_by: "check_project_yaml.py (shape); reviewed at each release"
row_shapes:
  identities: [id, kind, holder, renews]
identities: []
# identities row:
# - id: kebab-case id
#   kind: domain, account, package name...
#   holder: who holds it
#   renews: YYYY-MM-DD or never
"####,
    ),
    (
        "FIXLOG.yaml",
        r####"# Bugs fixed, with the cause and the test that now catches it.
# Enforced by: check_project_yaml.py (shape); each fix names a test that
# exists
schema: fixlog-v1
document: FIXLOG
purpose: "Bugs fixed, with the cause and the test that now catches it."
enforced_by: "check_project_yaml.py (shape); each fix names a test that exists"
row_shapes:
  fixes: [id, bug, cause, test, commit]
fixes: []
# fixes row:
# - id: kebab-case id
#   bug: what went wrong
#   cause: why
#   test: the test that now fails if it returns
#   commit: the fix commit
"####,
    ),
    (
        "FOLDER.yaml",
        r####"# What each top-level folder holds, so nothing lands in the wrong place.
# Enforced by: check_project_yaml.py (shape); a check that fails on a top-
# level folder not listed here
schema: folder-v1
document: FOLDER
purpose: "What each top-level folder holds, so nothing lands in the wrong place."
enforced_by: "check_project_yaml.py (shape); a check that fails on a top-level folder not listed here"
row_shapes:
  folders: [path, holds]
folders: []
# folders row:
# - path: the folder
#   holds: what belongs there
"####,
    ),
    (
        "FORK-CHANGES.yaml",
        r####"# For a fork: every upstream file it edits, renames or deletes, with the
# reason.
# Enforced by: check_project_yaml.py (shape); a check that compares the list
# with the diff from upstream
schema: fork-changes-v1
document: FORK-CHANGES
purpose: "For a fork: every upstream file it edits, renames or deletes, with the reason."
enforced_by: "check_project_yaml.py (shape); a check that compares the list with the diff from upstream"
row_shapes:
  files: [path, change, why]
# upstream: the upstream repository URL, or none
upstream: null
files: []
# files row:
# - path: the upstream path
#   change: edited, deleted or renamed to ...
#   why: the reason
"####,
    ),
    (
        "FORMATS.yaml",
        r####"# Every file or wire format the project reads or writes, and its version.
# Enforced by: check_project_yaml.py (shape); a round-trip test per format
schema: formats-v1
document: FORMATS
purpose: "Every file or wire format the project reads or writes, and its version."
enforced_by: "check_project_yaml.py (shape); a round-trip test per format"
row_shapes:
  formats: [id, used_for, version, test]
formats: []
# formats row:
# - id: kebab-case id
#   used_for: what it carries
#   version: the current version
#   test: the round-trip test
"####,
    ),
    (
        "FUNCTION-COVERAGE.yaml",
        r####"# Which production functions a test runs, counted from a coverage run.
# Enforced by: check_project_yaml.py (shape); regenerated from the coverage
# tool, never edited by hand
schema: function-coverage-v1
document: FUNCTION-COVERAGE
purpose: "Which production functions a test runs, counted from a coverage run."
enforced_by: "check_project_yaml.py (shape); regenerated from the coverage tool, never edited by hand"
row_shapes:
  modules: [id, functions, run_by_a_test]
# tool: the coverage command
tool: null
# commit: the commit measured
commit: null
modules: []
# modules row:
# - id: module id from ARCHITECTURE.yaml
#   functions: how many
#   run_by_a_test: how many a test runs
"####,
    ),
    (
        "FUNCTION-INVENTORY.yaml",
        r####"# Every production function, listed by a script, each mapped to its tests.
# Enforced by: check_project_yaml.py (shape); a script regenerates it and CI
# fails when it differs
schema: function-inventory-v1
document: FUNCTION-INVENTORY
purpose: "Every production function, listed by a script, each mapped to its tests."
enforced_by: "check_project_yaml.py (shape); a script regenerates it and CI fails when it differs"
row_shapes:
  functions: [id, tests]
# generator: the script and its --check command
generator: null
functions: []
# functions row:
# - id: module::function
#   tests: the tests that call it
"####,
    ),
    (
        "FUNCTIONALITY-CHECKLIST.yaml",
        r####"# Every feature your project has or owes, one row each, next to what the
# reference you compare with has for it (another app, a spec, an older
# version). Append-only: change a row's state in place, never delete a row.
# "No" is the only open state and this file is its only ledger; do not copy a
# No row into TODO.yaml. Flip No to Yes only when the whole feature works and
# a test proves it; partial work stays No with a reason. The owner states need
# the owner's own words in owner_decision. Keep row_count and the counts equal
# to the rows; see .github/scripts/functionality_checklist.py in the Open
# Rattle repository for a checker you can copy.
schema: functionality-checklist-v1
document: FUNCTIONALITY-CHECKLIST
enforced_by: "a functionality_checklist.py --check in CI keeps the counts and states honest"
row_shapes:
  rows: [id, area, feature, rust, openrattle]
meta:
  implementation_column: openrattle
  reference_column: rust
  allowed_states:
    - "Yes"
    - "No"
    - "Owner don't need it"
    - "Owner added function"
    - "Owner override"
    - "Others"
  sole_open_state: "No"
  areas: []
  row_count: 0
  openrattle_state_counts:
    "Yes": 0
    "No": 0
    "Owner don't need it": 0
    "Owner added function": 0
    "Owner override": 0
    "Others": 0
rows: []
# Row shape (block style, one field per line):
# - id: kebab-case-id
#   area: one of meta.areas
#   feature: "one behavior a user can test"
#   rust: "what the reference has for it"
#   openrattle: "No"          # one of meta.allowed_states
#   issue: 1                   # required for No
#   reason: "what is missing"  # required for Others; say it for partial work
#   origin: fork               # for Yes: fork (built here) or upstream
#   evidence: [src/feature.rs] # for Yes: tracked paths
#   test_file: src/tests.rs    # for a fork Yes: the test that proves it
#   test_name: the_test_name
#   achieved_at: YYYY-MM-DD    # when it became Yes
#   owner_decision: "the owner's words"  # for the owner states
"####,
    ),
    (
        "GC.yaml",
        r####"# What CI leftovers the project's collector removes on its own (runs nobody
# waits for, caches of closed pull requests), so no one clears the run queue
# by hand. Each rule names the test that proves the collector does it.
# Enforced by: check_project_yaml.py (shape); the project's collector tests
# fail a rule with no test or a limit the collector does not read
schema: gc-v1
document: GC
purpose: "What CI leftovers the collector removes on its own, and the test that proves each rule."
enforced_by: "check_project_yaml.py (shape); the collector's tests fail a rule with no test or a limit it does not read"
row_shapes:
  rules: [id, removes, action, test]
  schedulers: [id, where, runs]
# collector: the command that sweeps, e.g. python3 .github/scripts/ci_queue.py sweep
collector: null
schedulers: []
# schedulers row:
# - id: kebab-case id
#   where: the workflow file, or the desktop tool that runs the collector
#   runs: how often, and with which credential
limits: {}
# limits: integers the collector reads, e.g. max_cancels: 100
rules: []
# rules row:
# - id: kebab-case id
#   removes: what it removes
#   action: cancel, force-cancel or delete
#   test: the test that proves it
never: []
# never: what the collector must never remove, one line each
"####,
    ),
    (
        "GOVERNANCE.yaml",
        r####"# Who decides what, how a maintainer is added, and how disagreements are
# settled.
# Enforced by: check_project_yaml.py (shape); the code owners file matches the
# roles here
schema: governance-v1
document: GOVERNANCE
purpose: "Who decides what, how a maintainer is added, and how disagreements are settled."
enforced_by: "check_project_yaml.py (shape); the code owners file matches the roles here"
row_shapes:
  roles: [role, who, can]
# decisions: how a decision is made
decisions: null
roles: []
# roles row:
# - role: the role
#   who: the people or team
#   can: what the role may do
"####,
    ),
    (
        "GUIDANCE-RATIONALE.yaml",
        r####"# Why each project rule exists, so a later change keeps its purpose.
# Enforced by: check_project_yaml.py (shape); each rule here names its
# ENFORCEMENT.yaml id
schema: guidance-rationale-v1
document: GUIDANCE-RATIONALE
purpose: "Why each project rule exists, so a later change keeps its purpose."
enforced_by: "check_project_yaml.py (shape); each rule here names its ENFORCEMENT.yaml id"
row_shapes:
  rules: [id, why]
rules: []
# rules row:
# - id: the ENFORCEMENT.yaml id
#   why: the reason, often a past mistake
"####,
    ),
    (
        "HIGHER-MODEL-OPINION.yaml",
        r####"# Opinions asked of a stronger reviewer model on one question, kept with the
# commit it read.
# Enforced by: check_project_yaml.py (shape); each opinion names the commit
# and its output file
schema: higher-model-opinion-v1
document: HIGHER-MODEL-OPINION
purpose: "Opinions asked of a stronger reviewer model on one question, kept with the commit it read."
enforced_by: "check_project_yaml.py (shape); each opinion names the commit and its output file"
row_shapes:
  opinions: [id, question, commit, answer, acted_on]
opinions: []
# opinions row:
# - id: topic-YYYY-MM-DD
#   question: what was asked
#   commit: the commit it read
#   answer: the short answer
#   acted_on: what changed because of it
"####,
    ),
    (
        "LICENSES.yaml",
        r####"# The project's license and the license of everything it ships.
# Enforced by: check_project_yaml.py (shape); a check that every dependency's
# license is in allowed
schema: licenses-v1
document: LICENSES
purpose: "The project's license and the license of everything it ships."
enforced_by: "check_project_yaml.py (shape); a check that every dependency's license is in allowed"
row_shapes:
  allowed: [license, why]
# project: the project's license
project: null
allowed: []
# allowed row:
# - license: an SPDX id
#   why: why it is acceptable
"####,
    ),
    (
        "LINT-RULES.yaml",
        r####"# Every lint the project turns on or off, and why.
# Enforced by: check_project_yaml.py (shape); the lint config is generated
# from this list
schema: lint-rules-v1
document: LINT-RULES
purpose: "Every lint the project turns on or off, and why."
enforced_by: "check_project_yaml.py (shape); the lint config is generated from this list"
row_shapes:
  lints: [id, level, why]
lints: []
# lints row:
# - id: the lint name
#   level: deny, warn or allow
#   why: the reason
"####,
    ),
    (
        "MISTAKES.yaml",
        r####"# Lessons from real mistakes, each bound to a check that fails if it returns.
# A fix commit names its lesson with a "Mistake: KEY" trailer.
schema: mistakes
document: MISTAKES
enforced_by: "a mistakes.py check in CI fails on a lesson with no guard, or a guard that is gone"
# key -> the checks that fail if the mistake returns
# (test:PATH::NAME, gate:PATH, lint:PATH, workflow:PATH)
enforcement: {}
# key -> cause, prevention, guards
lessons: {}
# Example of one filled lesson:
# enforcement:
#   stale-generated-file:
#   - workflow:.github/workflows/ci.yml
# lessons:
#   stale-generated-file:
#     cause: A generated table was edited by hand and drifted from its source
#     prevention: Regenerate it; CI runs the generator in --check mode
#     guards: [tools/gen_table.py --check]
"####,
    ),
    (
        "MODIFICATION-POLICY.yaml",
        r####"# Which files may be changed by whom, and which only by a generator.
# Enforced by: check_project_yaml.py (shape); CI fails when a generated file
# differs from its generator's output
schema: modification-policy-v1
document: MODIFICATION-POLICY
purpose: "Which files may be changed by whom, and which only by a generator."
enforced_by: "check_project_yaml.py (shape); CI fails when a generated file differs from its generator's output"
row_shapes:
  paths: [path, changed_by, why]
paths: []
# paths row:
# - path: the file or glob
#   changed_by: people, a generator, or nobody
#   why: the reason
"####,
    ),
    (
        "MODULE.yaml",
        r####"# For a shared module the project publishes: its name, version, and the
# projects that use it.
# Enforced by: check_project_yaml.py (shape); the release workflow checks the
# version here matches the tag
schema: module-v1
document: MODULE
purpose: "For a shared module the project publishes: its name, version, and the projects that use it."
enforced_by: "check_project_yaml.py (shape); the release workflow checks the version here matches the tag"
row_shapes:
  consumers: [project, pinned]
# name: the module's name
name: null
# version: the current version
version: null
consumers: []
# consumers row:
# - project: the project that uses it
#   pinned: the version it pins
"####,
    ),
    (
        "MYTHOS-QUESTIONS.yaml",
        r####"# Open design questions, batched for one consultation with the strongest
# reviewer model you have (Mythos on Claude). Fold each answer into its owning
# document (OPTIMIZE, TODO, MISTAKES) and delete the row.
schema: mythos-questions
document: MYTHOS-QUESTIONS
enforced_by: "check_project_yaml.py (shape); answered rows move to their owning document"
row_shapes:
  questions: [id, question, context, urgent]
rule: Add a question here instead of asking it piecemeal. When the open questions reach batch_size, or one is
  urgent, ask once with the whole list in one self-contained brief.
row_shape:
  id: kebab-case, unique in this file
  question: the question, answerable without this session's context
  context: files, commits and constraints the answer depends on
  urgent: true only when work is blocked on the answer
  blocks: optional; the TODO id waiting on the answer
batch_size: 5
questions: []
"####,
    ),
    (
        "NAMING.yaml",
        r####"# How the project names things: words it uses, and names it retired.
# Enforced by: check_project_yaml.py (shape); a check that every folder name
# uses only listed words
schema: naming-v1
document: NAMING
purpose: "How the project names things: words it uses, and names it retired."
enforced_by: "check_project_yaml.py (shape); a check that every folder name uses only listed words"
row_shapes:
  words: [word, meaning]
  retired: [name, instead]
words: []
# words row:
# - word: the word
#   meaning: what it means here
retired: []
# retired row:
# - name: the old name
#   instead: what to use now
"####,
    ),
    (
        "OPERATIONS.yaml",
        r####"# How to run, monitor and recover the project in production.
# Enforced by: check_project_yaml.py (shape); each runbook names the alert
# that starts it
schema: operations-v1
document: OPERATIONS
purpose: "How to run, monitor and recover the project in production."
enforced_by: "check_project_yaml.py (shape); each runbook names the alert that starts it"
row_shapes:
  runbooks: [id, when, steps]
runbooks: []
# runbooks row:
# - id: kebab-case id
#   when: the alert or symptom
#   steps: what to do
"####,
    ),
    (
        "OPTIMIZE.yaml",
        r####"# The one ledger for /optimize rulings (see skills/optimize). Each finding gets
# exactly one final status: implemented, kept or rejected.
schema: optimize
document: OPTIMIZE
enforced_by: "check_project_yaml.py (shape); every finding has one final status"
row_shapes:
  rulings: [id, reviewer, repo_commit_read, findings]
about: >-
  /optimize rulings for this project. A finding is implemented only when its
  change is merged with its test passing.
rulings: []
# Ruling shape:
# - id: area-YYYY-MM-DD
#   reviewer: the model that ruled
#   repo_commit_read: the commit the reviewer read
#   findings:
#     - id: OPT-XX-001
#       ruling: change | keep | reject
#       status: implemented | kept | rejected
#       summary: what and why, with file references
#       enforced_by: the test or gate, or "judgment"
#       revisit_when: the change that would reopen it
"####,
    ),
    (
        "OWNERSHIP.yaml",
        r####"# Who owns each area of the code, for review and for questions.
# Enforced by: check_project_yaml.py (shape); the code owners file is
# generated from this list
schema: ownership-v1
document: OWNERSHIP
purpose: "Who owns each area of the code, for review and for questions."
enforced_by: "check_project_yaml.py (shape); the code owners file is generated from this list"
row_shapes:
  areas: [path, owners]
areas: []
# areas row:
# - path: the folder or glob
#   owners: people or teams
"####,
    ),
    (
        "PERFORMANCE.yaml",
        r####"# Performance budgets and the measurements against them.
# Enforced by: check_project_yaml.py (shape); a benchmark job fails when a
# budget is missed
schema: performance-v1
document: PERFORMANCE
purpose: "Performance budgets and the measurements against them."
enforced_by: "check_project_yaml.py (shape); a benchmark job fails when a budget is missed"
row_shapes:
  budgets: [id, metric, budget, last]
budgets: []
# budgets row:
# - id: kebab-case id
#   metric: what is measured, with its unit
#   budget: the limit
#   last: the last measurement and its commit
"####,
    ),
    (
        "PLAN.yaml",
        r####"# The current plan: the next milestones and what each needs.
# Enforced by: check_project_yaml.py (shape); each milestone names the TODO
# ids it needs
schema: plan-v1
document: PLAN
purpose: "The current plan: the next milestones and what each needs."
enforced_by: "check_project_yaml.py (shape); each milestone names the TODO ids it needs"
row_shapes:
  milestones: [id, goal, todo]
milestones: []
# milestones row:
# - id: kebab-case id
#   goal: what it delivers
#   todo: TODO.yaml ids
"####,
    ),
    (
        "PRIVACY.yaml",
        r####"# What personal data the project touches, where it goes, and how long it
# stays.
# Enforced by: check_project_yaml.py (shape); a test that the server logs no
# note text
schema: privacy-v1
document: PRIVACY
purpose: "What personal data the project touches, where it goes, and how long it stays."
enforced_by: "check_project_yaml.py (shape); a test that the server logs no note text"
row_shapes:
  data: [id, what, stored, kept_for, shared_with]
data: []
# data row:
# - id: kebab-case id
#   what: the data
#   stored: where
#   kept_for: how long
#   shared_with: who else sees it
"####,
    ),
    (
        "PROVIDER-SETUP.yaml",
        r####"# How each external provider is set up, so it can be rebuilt from scratch.
# Enforced by: check_project_yaml.py (shape); each step names where its secret
# is kept, never the secret
schema: provider-setup-v1
document: PROVIDER-SETUP
purpose: "How each external provider is set up, so it can be rebuilt from scratch."
enforced_by: "check_project_yaml.py (shape); each step names where its secret is kept, never the secret"
row_shapes:
  providers: [id, steps, secrets]
providers: []
# providers row:
# - id: the CLOUD.yaml id
#   steps: the setup steps
#   secrets: secret names only, from SECRETS.yaml
"####,
    ),
    (
        "REDTEST-CHECKLIST.yaml",
        r####"# Every production module mapped to the checks that test it (see skills/redtest).
# Generate this file with a script committed in your repository, and fail CI
# when the committed file differs from what the script produces.
schema: redtest-checklist-v1
document: REDTEST-CHECKLIST
enforced_by: "the generator named under generator runs with --check in CI"
row_shapes:
  modules: [id, production_files, check_ids]
  checks: [id, labels, production_refs, automatic_entry, status]
project:
  name: owner/repo
  scope: what this checklist covers
generator:
  path: tools/redtest_checklist.py
  regenerate: "python3 tools/redtest_checklist.py"
  check: "python3 tools/redtest_checklist.py --check"
inventory:
  discovery: git ls-files
  tracked_files: 0
  # every tracked file in exactly one class
  classes: {production: 0, test: 0, vendored: 0, tooling: 0, docs: 0}
  exclusions: {}
test_inventory:
  harnesses: []
  # - harness: "rattle tests"
  #   files: 0
  gaps: []
modules: []
# - id: app-core
#   production_files: 0
#   check_ids: [unit-tests]
checks: []
# - id: unit-tests
#   labels: {en: "what the check proves"}
#   production_refs: [app-core]
#   automatic_entry: "the command CI runs"
#   implementation: {product: implemented, test: implemented}
#   execution: {state: not_run, evidence: null, blocked_reason: null}
#   environment: {minimum: host}
#   negative_control: {required: true, detection: null, note: "a plausible wrong change this check must catch"}
#   freshness: {state: missing}
#   status: Not tested   # Pass | Fail | Not coded | Not tested | Needs device
summary:
  checks: 0
  status: {pass: 0, fail: 0, not_coded: 0, not_tested: 0, needs_device: 0}
  modules: 0
  modules_without_a_check: 0
  unmapped: []
  limits: Mapped is not tested; a module with a check but no current receipt is untested.
"####,
    ),
    (
        "REDTEST-RESUME.yaml",
        r####"# Where the last development-check run stopped, so the next one resumes there.
# Enforced by: check_project_yaml.py (shape); written by the check runner
schema: redtest-resume-v1
document: REDTEST-RESUME
purpose: "Where the last development-check run stopped, so the next one resumes there."
enforced_by: "check_project_yaml.py (shape); written by the check runner"
row_shapes:
  pending: [check, reason]
# last_run: the commit and date of the last run
last_run: null
pending: []
# pending row:
# - check: the REDTEST-CHECKLIST.yaml check id
#   reason: why it did not finish
"####,
    ),
    (
        "REFERENCE.yaml",
        r####"# The reference this project is measured against, and how features map to it.
# Enforced by: check_project_yaml.py (shape); FUNCTIONALITY-CHECKLIST.yaml
# compares with this reference
schema: reference-v1
document: REFERENCE
purpose: "The reference this project is measured against, and how features map to it."
enforced_by: "check_project_yaml.py (shape); FUNCTIONALITY-CHECKLIST.yaml compares with this reference"
row_shapes:
  sources: [id, where, version]
# reference: what the project matches (a spec, a language, another app)
reference: null
sources: []
# sources row:
# - id: kebab-case id
#   where: the URL or path
#   version: the version compared
"####,
    ),
    (
        "RELEASE_NOTES.yaml",
        r####"# Notes for the next release, written as changes land.
# Enforced by: check_project_yaml.py (shape); the release workflow moves them
# into CHANGELOG.yaml
schema: release_notes-v1
document: RELEASE_NOTES
purpose: "Notes for the next release, written as changes land."
enforced_by: "check_project_yaml.py (shape); the release workflow moves them into CHANGELOG.yaml"
row_shapes:
  notes: [change, pr]
# next_version: the version these notes are for
next_version: null
notes: []
# notes row:
# - change: what changed, for users
#   pr: the pull request
"####,
    ),
    (
        "REQUIRED-ASSERTIONS.yaml",
        r####"# Assertions every change must keep, each with the test that checks it.
# Enforced by: check_project_yaml.py (shape); a gate that fails when a listed
# test is missing
schema: required-assertions-v1
document: REQUIRED-ASSERTIONS
purpose: "Assertions every change must keep, each with the test that checks it."
enforced_by: "check_project_yaml.py (shape); a gate that fails when a listed test is missing"
row_shapes:
  assertions: [id, assert, test]
assertions: []
# assertions row:
# - id: kebab-case id
#   assert: what must hold
#   test: the test
"####,
    ),
    (
        "RETIREMENT.yaml",
        r####"# Features, files and services that were retired, and what replaced them.
# Enforced by: check_project_yaml.py (shape); NAMING.yaml retires the old
# names
schema: retirement-v1
document: RETIREMENT
purpose: "Features, files and services that were retired, and what replaced them."
enforced_by: "check_project_yaml.py (shape); NAMING.yaml retires the old names"
row_shapes:
  retired: [id, what, date, replaced_by]
retired: []
# retired row:
# - id: kebab-case id
#   what: what was retired
#   date: YYYY-MM-DD
#   replaced_by: what took its place
"####,
    ),
    (
        "ROADMAP.yaml",
        r####"# Where the project is going, by area, and what is done.
# Enforced by: check_project_yaml.py (shape); each area links its
# FUNCTIONALITY-CHECKLIST.yaml rows
schema: roadmap-v1
document: ROADMAP
purpose: "Where the project is going, by area, and what is done."
enforced_by: "check_project_yaml.py (shape); each area links its FUNCTIONALITY-CHECKLIST.yaml rows"
row_shapes:
  areas: [id, goal, state]
areas: []
# areas row:
# - id: kebab-case id
#   goal: what the area delivers
#   state: done, in progress or planned
"####,
    ),
    (
        "SEARCH-INDEXING.yaml",
        r####"# For a public site: which pages search engines may index, and the sitemap.
# Enforced by: check_project_yaml.py (shape); a site check that the sitemap
# lists exactly these pages
schema: search-indexing-v1
document: SEARCH-INDEXING
purpose: "For a public site: which pages search engines may index, and the sitemap."
enforced_by: "check_project_yaml.py (shape); a site check that the sitemap lists exactly these pages"
row_shapes:
  pages: [path, index, why]
# sitemap: the sitemap path
sitemap: null
pages: []
# pages row:
# - path: the page
#   index: yes or no
#   why: the reason
"####,
    ),
    (
        "SECRETS.yaml",
        r####"# Every secret the project needs: its name and where it is kept. Never the
# value.
# Enforced by: check_project_yaml.py (shape); a scan that fails when a secret
# value is committed
schema: secrets-v1
document: SECRETS
purpose: "Every secret the project needs: its name and where it is kept. Never the value."
enforced_by: "check_project_yaml.py (shape); a scan that fails when a secret value is committed"
row_shapes:
  secrets: [name, kept_in, used_by, rotate]
secrets: []
# secrets row:
# - name: the secret's name
#   kept_in: where it is stored
#   used_by: what reads it
#   rotate: when to rotate it
"####,
    ),
    (
        "SECURITY.yaml",
        r####"# How to report a security bug, what counts as one, and how reports are
# handled.
# Enforced by: check_project_yaml.py (shape); the issue forms link to the
# private report form named here
schema: security-v1
document: SECURITY
purpose: "How to report a security bug, what counts as one, and how reports are handled."
enforced_by: "check_project_yaml.py (shape); the issue forms link to the private report form named here"
row_shapes:
  counts: [id, what]
# report_at: where to report privately
report_at: null
counts: []
# counts row:
# - id: kebab-case id
#   what: a kind of bug that counts
"####,
    ),
    (
        "TEST-INVENTORY.yaml",
        r####"# Every test harness and how many tests each holds, with its run command.
# Enforced by: check_project_yaml.py (shape); a script counts the tests and CI
# fails when this differs
schema: test-inventory-v1
document: TEST-INVENTORY
purpose: "Every test harness and how many tests each holds, with its run command."
enforced_by: "check_project_yaml.py (shape); a script counts the tests and CI fails when this differs"
row_shapes:
  harnesses: [id, command, tests]
harnesses: []
# harnesses row:
# - id: kebab-case id
#   command: how to run it
#   tests: how many tests
"####,
    ),
    (
        "TODO.yaml",
        r####"# Open work only. Delete a row when its done_when command succeeds.
schema: todo
document: TODO
enforced_by: "check_project_yaml.py (shape); a scheduled job runs each done_when command"
row_shapes:
  items: [id, task, done_when, refs]
rule: Each row is open work with one done_when probe and live refs.
items: []
# Row shape:
# - id: kebab-case-id
#   task: what to do, readable without this session's context
#   done_when:
#     command: a shell command that exits 0 once the work is done
#   refs: [paths, issue links]
"####,
    ),
    (
        "UI-DESIGN.yaml",
        r####"# The visual rules of the interface: colors, type, spacing and components.
# Enforced by: check_project_yaml.py (shape); a style test that fails on a
# color not listed here
schema: ui-design-v1
document: UI-DESIGN
purpose: "The visual rules of the interface: colors, type, spacing and components."
enforced_by: "check_project_yaml.py (shape); a style test that fails on a color not listed here"
row_shapes:
  tokens: [id, value, used_for]
tokens: []
# tokens row:
# - id: token name
#   value: the value
#   used_for: where it applies
"####,
    ),
    (
        "UPSTREAM.yaml",
        r####"# For a fork: the upstream repository, how it is synced, and the last sync.
# Enforced by: check_project_yaml.py (shape); a scheduled workflow reports
# upstream commits not yet taken
schema: upstream-v1
document: UPSTREAM
purpose: "For a fork: the upstream repository, how it is synced, and the last sync."
enforced_by: "check_project_yaml.py (shape); a scheduled workflow reports upstream commits not yet taken"
row_shapes:
  rules: [id, rule]
# repository: the upstream URL, or none
repository: null
# last_sync: the upstream commit last merged
last_sync: null
rules: []
# rules row:
# - id: kebab-case id
#   rule: how syncing is done
"####,
    ),
    (
        "VERIFICATION.yaml",
        r####"# How each claim the project makes is verified, and the latest evidence.
# Enforced by: check_project_yaml.py (shape); each claim names a test or a
# receipt in AUDIT-EVIDENCE.yaml
schema: verification-v1
document: VERIFICATION
purpose: "How each claim the project makes is verified, and the latest evidence."
enforced_by: "check_project_yaml.py (shape); each claim names a test or a receipt in AUDIT-EVIDENCE.yaml"
row_shapes:
  claims: [id, claim, verified_by]
claims: []
# claims row:
# - id: kebab-case id
#   claim: what the project says
#   verified_by: the test or receipt
"####,
    ),
];

/// The root of the Git repository that holds `start`: the nearest folder at or above it
/// with a `.git`. `None` outside a repository, where nothing is written.
pub fn repository_root(start: &Path) -> Option<PathBuf> {
    let start = std::fs::canonicalize(start).ok()?;
    let mut at = if start.is_dir() {
        start.as_path()
    } else {
        start.parent()?
    };
    loop {
        if at.join(".git").exists() {
            return Some(at.to_path_buf());
        }
        at = at.parent()?;
    }
}

/// Write each file that `root` lacks, and return the names written. A file that cannot be
/// written is skipped: the notes are a help, never a reason for a check to fail.
pub fn write_missing(root: &Path) -> Vec<&'static str> {
    let mut written = Vec::new();
    for (name, text) in FILES {
        let path = root.join(name);
        if path.exists() {
            continue;
        }
        let made = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&path)
            .and_then(|mut f| std::io::Write::write_all(&mut f, text.as_bytes()));
        if made.is_ok() {
            written.push(*name);
        }
    }
    written
}

/// What `antt check` of the project file `project` does: unless turned off, write the
/// missing files at its repository's root and say which.
pub fn ensure_for(project: &Path) {
    if std::env::var_os(OFF).is_some() {
        return;
    }
    let Some(root) = repository_root(project) else {
        return;
    };
    let written = write_missing(&root);
    if !written.is_empty() {
        crate::say(format_args!(
            "antt: added the project notes {} at {} (fill them in as you work; \
             see https://github.com/openrattleorg/rattle/tree/main/docs/templates/project-yaml; \
             set {OFF}=1 to stop this)",
            written.join(", "),
            root.display()
        ));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn scratch(name: &str) -> PathBuf {
        let dir =
            std::env::temp_dir().join(format!("antt-project-yaml-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn every_missing_file_is_written_and_none_is_overwritten() {
        let dir = scratch("write");
        std::fs::write(dir.join("TODO.yaml"), "mine\n").unwrap();
        let written = write_missing(&dir);
        assert!(!written.contains(&"TODO.yaml"));
        assert_eq!(written.len(), FILES.len() - 1);
        assert_eq!(
            std::fs::read_to_string(dir.join("TODO.yaml")).unwrap(),
            "mine\n"
        );
        for (name, text) in FILES {
            if *name != "TODO.yaml" {
                assert_eq!(&std::fs::read_to_string(dir.join(name)).unwrap(), text);
            }
        }
        assert!(write_missing(&dir).is_empty());
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn the_root_is_the_nearest_folder_with_git_and_none_outside_one() {
        let dir = scratch("root");
        let inner = dir.join("a/b");
        std::fs::create_dir_all(&inner).unwrap();
        assert_eq!(
            repository_root(&inner).filter(|r| r.starts_with(std::fs::canonicalize(&dir).unwrap())),
            None
        );
        std::fs::create_dir(dir.join(".git")).unwrap();
        assert_eq!(
            repository_root(&inner),
            Some(std::fs::canonicalize(&dir).unwrap())
        );
        std::fs::remove_dir_all(&dir).unwrap();
    }

    /// The text here is the text of docs/templates/project-yaml, when that folder is there
    /// (it is in a checkout of the whole repository, not in every build).
    #[test]
    fn the_files_are_the_templates() {
        let docs =
            Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../docs/templates/project-yaml");
        if !docs.is_dir() {
            return;
        }
        let mut on_disk: Vec<String> = std::fs::read_dir(&docs)
            .unwrap()
            .filter_map(|e| e.ok()?.file_name().into_string().ok())
            .filter(|n| n.ends_with(".yaml"))
            .collect();
        on_disk.sort();
        let here: Vec<&str> = FILES.iter().map(|(n, _)| *n).collect();
        assert_eq!(
            on_disk, here,
            "a template was added or removed: update project_yaml.rs"
        );
        for (name, text) in FILES {
            assert_eq!(
                &std::fs::read_to_string(docs.join(name)).unwrap(),
                text,
                "{name} differs from its template"
            );
        }
    }
}
