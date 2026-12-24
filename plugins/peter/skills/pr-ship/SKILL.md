---
name: pr-ship
description: Use when an existing PR needs to land — auto-loops wait/fix/push until Codex review and CI are clean, then squash-merges and cleans up the branch + worktree. Replaces fix-pr-reviews and fix-pr-in-worktree.
argument-hint: "[pr-number] [--confirm-merge]"
---

# Ship a PR

Take an existing GitHub PR from "Codex is reviewing" all the way to squash-merged + cleaned up. **Single invocation runs an internal loop** — do not wrap with `/loop`. The loop polls Codex review and CI checks, fixes valid feedback, pushes, repeats until clean, then squash-merges and cleans up.

**REQUIRED BACKGROUND:** Follow `superpowers:receiving-code-review` principles when evaluating feedback — verify before implementing, push back on incorrect suggestions with reasoning, no performative agreement.

See `SPEC.md` next to this file for the full design rationale.

**No bypassing.** Never merge with `--admin`, never add the `codex-override` label (only Peter may), never edit or disable a ruleset or branch protection to get a merge through. If GitHub refuses the merge, report which requirement is missing.

## Arguments

Parse `$ARGUMENTS`:
- `<pr-number>` (optional) — PR to ship. If omitted, use the PR for the current branch (`gh pr view --json number,headRefName`). If no PR is associated, stop and ask the user.
- `--confirm-merge` (optional flag) — print a one-line ready-summary and wait for `y/n` before merging. Default is auto-merge.

## High-level flow

```dot
digraph pr_ship {
  rankdir=TB;
  "Resolve PR + working dir" [shape=box];
  "Loop: settle → gather → fix" [shape=box];
  "Clean?" [shape=diamond];
  "Bail?" [shape=diamond];
  "Risky diff? Get Peter's yes" [shape=box];
  "Squash merge" [shape=box];
  "Cleanup" [shape=box];
  "Done" [shape=doublecircle];
  "Bail — hand back" [shape=doublecircle];

  "Resolve PR + working dir" -> "Loop: settle → gather → fix";
  "Loop: settle → gather → fix" -> "Clean?";
  "Clean?" -> "Bail?" [label="no"];
  "Clean?" -> "Risky diff? Get Peter's yes" [label="yes"];
  "Risky diff? Get Peter's yes" -> "Squash merge";
  "Bail?" -> "Loop: settle → gather → fix" [label="no"];
  "Bail?" -> "Bail — hand back" [label="yes"];
  "Squash merge" -> "Cleanup";
  "Cleanup" -> "Done";
}
```

## 1. Resolve PR + working directory

```bash
# 1a. PR number
PR=${ARG_PR:-$(gh pr view --json number --jq .number 2>/dev/null)}
[ -z "$PR" ] && { echo "No PR for current branch. Pass a PR number."; exit 1; }

# 1b. Head branch
HEAD_BRANCH=$(gh pr view "$PR" --json headRefName --jq .headRefName)

# 1c. Pick working dir (in order):

# (i) cwd already on the PR branch?
CURRENT=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
if [ "$CURRENT" = "$HEAD_BRANCH" ]; then
  WORK_DIR=$(pwd)
  CREATED_WORKTREE=false

# (ii) existing worktree on this branch?
elif WT=$(git worktree list --porcelain | awk -v b="refs/heads/$HEAD_BRANCH" '
        /^worktree / { p=$2 }
        $0 == "branch " b { print p; exit }
      '); [ -n "$WT" ]; then
  WORK_DIR="$WT"
  CREATED_WORKTREE=false

# (iii) create one
else
  MAIN_ROOT=$(git rev-parse --path-format=absolute --git-common-dir | xargs dirname)
  git -C "$MAIN_ROOT" fetch origin "$HEAD_BRANCH"
  WORK_DIR="$MAIN_ROOT/.worktrees/$HEAD_BRANCH"
  git -C "$MAIN_ROOT" worktree add -b "$HEAD_BRANCH" "$WORK_DIR" "origin/$HEAD_BRANCH" 2>/dev/null \
    || git -C "$MAIN_ROOT" worktree add "$WORK_DIR" "$HEAD_BRANCH"
  mkdir -p "$WORK_DIR/.claude"
  cp "$MAIN_ROOT/.claude/settings.local.json" "$WORK_DIR/.claude/settings.local.json" 2>/dev/null || true
  cp "$MAIN_ROOT/.claude/settings.json" "$WORK_DIR/.claude/settings.json" 2>/dev/null || true
  CREATED_WORKTREE=true
fi
```

All subsequent work uses `$WORK_DIR`. Use `git -C "$WORK_DIR"` defensively — Claude Code's Bash tool persists cwd, but `-C` is robust.

**Why cwd-first:** the user often checks the PR branch out in their main checkout to test the running app. Don't override that with a worktree.

## 2. The loop

### 2a. Settle phase

Poll every 30s. Settled when:

1. **All checks terminal** (queued counts as pending):
   ```bash
   gh pr checks "$PR" --json bucket --jq '[.[] | select(.bucket=="pending")] | length'
   # 0 = settled
   ```

2. **Codex has finished reviewing current HEAD SHA.** Codex (ChatGPT Codex Connector, `chatgpt-codex-connector[bot]`) keeps ONE "Codex Review Summary" issue comment per PR and edits it in place. Its body carries a hidden JSON marker `<!-- codex-review-state:v1 {...} -->` with `code_review.commit_sha` and `code_review.status` (`running`, `completed`, `failed`). Findings, when any, arrive as a separate PR review with inline comments; with no findings Codex posts nothing else and reacts 👍. So never wait on a PR review — wait on the marker:
   ```bash
   # The PR's head on GitHub, not the local one. If they differ, sync $WORK_DIR first.
   HEAD_SHA=$(gh pr view "$PR" --json headRefOid --jq .headRefOid)
   gh api --paginate "repos/{owner}/{repo}/issues/$PR/comments" --jq '
     .[] | select(.user.login=="chatgpt-codex-connector[bot]")
         | select(.body | contains("codex-review-state:v1"))
         | (.body | capture("codex-review-state:v1 (?<j>\\{.*?\\}) -->").j | fromjson).code_review
         | select(.commit_sha=="'"$HEAD_SHA"'") | .status
   '
   ```
   - `completed` → reviewed. Nothing else counts as reviewed.
   - `running` or no output → keep waiting.
   - `failed` (or any other value) → NOT reviewed. Ask once more (below) with a fresh 15 min timeout; if HEAD still isn't `completed`, bail.

   Codex reviews fire on: PR opened for review, draft marked ready, or an `@codex review` comment. A push alone does NOT trigger one. Drafts are skipped. Automatic review is enabled per repo at https://chatgpt.com/settings/code-review; on a repo without it, nothing fires on its own — ask as below.

3. **≥60s since last check completed** — gives bots time to post.

**Status updates while waiting** (every 2–3 min): `Waiting for checks... 3/7 complete | codex: reviewed HEAD ✓ | 4 min elapsed`.

**Asking Codex to review:** once per pushed commit (plus the one retry after `failed`).
```bash
gh api "repos/{owner}/{repo}/issues/$PR/comments" -f body="@codex review"
```
- **After every push that follows a completed review:** post it straight away. Same whenever the marker has finished on an older SHA (e.g. on entry), unless someone already asked since HEAD was pushed.
- **First automatic review** (no marker on the PR yet): wait 3 min, then post it.

**Timeout:** 15 min per settle phase. It never leads to a merge.
- Codex hasn't `completed` HEAD → bail (2g) and hand back.
- Codex is done but checks are still pending → continue to 2b, there may be feedback to fix. Second timeout in a row on the same HEAD → bail.

### 2b. Gather feedback (5 sources)

```bash
gh api --paginate "repos/{owner}/{repo}/pulls/$PR/comments"   # 1. review threads
gh api --paginate "repos/{owner}/{repo}/pulls/$PR/reviews"    # 2. reviews
gh api --paginate "repos/{owner}/{repo}/issues/$PR/comments"  # 3. issue comments
gh pr checks "$PR" --json name,state,bucket,link              # 4. check runs
gh pr view "$PR" --json mergeable,mergeStateStatus            # 5. mergeability
```

For check failures, fetch logs: `gh run view "$RUN_ID" --log-failed`.

**Reading the current Codex analysis:** the marker's `has_any_findings` / `has_unresolved_findings` say whether there is anything to do. The findings themselves are the `chatgpt-codex-connector[bot]` PR review whose `commit_id` == HEAD (summary in `body`, inline items in `pulls/$PR/comments` with that review's `id` as `pull_request_review_id`). From reviews of older SHAs, handle only findings whose thread is still unresolved.

Use `mcp__github__pull_request_read` if available (cleaner shape).

### 2c. Exit check (when to merge)

ALL must be true:
- No FIX items left, and every finding (Codex's on HEAD included) is fixed or has a reply.
- No unresolved review threads (query in 2g').
- Every check's `bucket` is `pass` or `skipping`; none `pending`, `fail` or `cancel`.
- Codex status for the current HEAD SHA is `completed` (re-run the 2a check now; `running`, `failed` or a review of an older SHA doesn't count).
- `mergeable == "MERGEABLE"` AND `mergeStateStatus ∈ {"CLEAN", "UNSTABLE"}`.

If true → jump to step 3 (merge). Else → 2d.

**`BLOCKED` means a rule is unmet. Find which one:**
```bash
BASE=$(gh pr view "$PR" --json baseRefName --jq .baseRefName)
gh api "repos/{owner}/{repo}/rules/branches/$BASE" --jq '.[] | {type, parameters}'
gh pr checks "$PR" --json name,bucket
gh pr view "$PR" --json reviewDecision,isDraft
```
- A required check that is absent from `gh pr checks` has not reported on this commit; it is not passing. `codex-review` appears shortly after Codex completes HEAD: if Codex is `completed` and it's still missing after 5 min, bail.
- `required_review_thread_resolution` → answer and resolve the open threads (2g').
- A required approval, or anything you can't meet or identify → bail and name it.

### 2d. Categorize feedback

Per `superpowers:receiving-code-review`:

1. Read referenced code in `$WORK_DIR`. Don't trust the reviewer.
2. Check if already fixed in subsequent commits.
3. Evaluate technically for THIS codebase (CLAUDE.md conventions).
4. Categorize each item:
   - **FIX** — valid issue, will address.
   - **SKIP-ALREADY-FIXED** — addressed in a later commit.
   - **SKIP-DESIGN-DECISION** — intentional choice; reply with reasoning.
   - **SKIP-INCORRECT** — reviewer is technically wrong; reply with reasoning.
   - **SKIP-SUBJECTIVE** — style preference without clear benefit; reply briefly.

**SKIP-\* items need no code change, but each must be replied to and its thread resolved before merging.** Priority for FIX: Security > Bugs > CLAUDE.md violations > Code quality > Style.

**Track each item by a stable fingerprint** (used by 2g bail check):
- Review-thread comment: `(file, line, comment_id)`.
- Codex review-body finding: `(file, line, normalized first ~60 chars of finding text)`.
- Check failure: `(check_name, first non-empty error line)`.

### 2e. Merge the base in (conflicts or out of date)

If `mergeable == "CONFLICTING"` or `mergeStateStatus` is `DIRTY` (conflicts) or `BEHIND` (a rule requires the branch to be up to date), do this BEFORE other fixes:

```bash
git -C "$WORK_DIR" fetch origin
BASE=$(gh pr view "$PR" --json baseRefName --jq .baseRefName)
git -C "$WORK_DIR" merge "origin/$BASE"
```

If conflicts: read each conflicted file, understand both sides, keep intent of both where possible. If base removed code → keep the removal (likely intentional). If both sides materially changed the same lines and intent isn't obvious → **bail** (2g condition 3). Once merged, run verification gates, commit if needed, push, ask Codex to review (2a), loop back to 2a.

### 2f. Fix valid issues + verify + push

For each FIX item:
1. Read the file(s) first. Don't edit blind.
2. Make minimal, focused edits — don't expand scope.

Then run CLAUDE.md verification gates from `$WORK_DIR`. For foster-clarity:
```bash
pnpm check-types && pnpm lint && pnpm test && pnpm format:check
# Plus pnpm build if apps/web was touched
```

If any gate fails → fix isn't done. Iterate until gates pass.

```bash
git -C "$WORK_DIR" add <specific files>
git -C "$WORK_DIR" commit -m "fix: address PR review comments

<one-line per fixed item>

Co-Authored-By: Claude <noreply@anthropic.com>"
git -C "$WORK_DIR" push origin "$HEAD_BRANCH"
gh api "repos/{owner}/{repo}/issues/$PR/comments" -f body="@codex review"   # straight after every push
```

### 2g'. Resolve threads / reply

#### Review threads (resolvable, inline)

**Reply first, then resolve**, for FIX and SKIP items alike. Unresolved threads block merging. Never resolve a thread without a reply saying why.

```bash
# 1. Reply: "Fixed in <sha>." or "Not addressed — <reason: e.g., intentional design choice because X>."
gh api "repos/{owner}/{repo}/pulls/$PR/comments/$COMMENT_ID/replies" -f body="$REPLY"

# 2. Unresolved threads: node ID + first comment's databaseId (= $COMMENT_ID)
gh api graphql -f query='
  query($owner:String!,$repo:String!,$pr:Int!) {
    repository(owner:$owner,name:$repo) { pullRequest(number:$pr) {
      reviewThreads(first:100) { nodes { id isResolved
        comments(first:1) { nodes { databaseId body path line } } } } } }
  }' -F owner='{owner}' -F repo='{repo}' -F pr="$PR" \
  --jq '.data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not)'

# 3. Resolve
gh api graphql -f query='
  mutation($id:ID!) { resolveReviewThread(input:{threadId:$id}) { thread { isResolved } } }
' -f id="$THREAD_NODE_ID"
```

#### Issue comments (not resolvable)

Reply once with fixed + skipped summary:
```bash
gh api "repos/{owner}/{repo}/issues/$PR/comments" -f body="$(cat <<'EOF'
Addressed the review feedback:

**Fixed:**
- <item>: <what was done>

**Not fixed (with reasoning):**
- <item>: <reason>
EOF
)"
```

Always reply, even if everything was skipped. Don't reply if the comment had no actionable feedback.

#### Review bodies

If body had actionable feedback, reply as issue comment summarizing. Skip if it was just APPROVE / "lgtm".

### 2g. Bail conditions

Check before looping back to 2a:

1. **Same feedback survived two rounds.** Compare iteration N's fingerprint set to N+1's. If any item we attempted to fix in N reappears in N+1 → bail.
2. **CI check failed AND we can repro locally.** For each red check, try to reproduce in `$WORK_DIR`. If local reproduction also fails after our fix → bail. (Vercel-only failures we can't repro → also bail; needs human to check env.) `codex-review` is not CI: 2a covers it.
3. **Merge conflict needs human judgment.** If both sides of a conflict materially changed the same lines and intent isn't obvious → bail.
4. **Codex hasn't completed HEAD** by the settle timeout, or failed twice on it.
5. **GitHub blocks or refuses the merge** for a requirement you can't meet. Name it.

**Bail action:**
1. Stop the loop. Do NOT merge.
2. Post status comment on PR:
   ```
   /pr-ship paused — needs human review:
   • <bail reason>
   • <what was attempted>
   • <what's left unresolved>
   ```
3. Print same summary to terminal + PR URL.
4. If `CREATED_WORKTREE=true`, leave the worktree in place.
5. Exit non-zero.

### Otherwise — loop back to 2a

If no bail, return to 2a, also when this round only posted replies. After a push, the next settle phase waits for that commit to be reviewed.

## 3. Squash merge

Reached only when 2c's exit check passed.

### Risk rule: ask Peter first

Read the diff (`gh pr diff "$PR"`). If it touches any of these, stop here with everything green and ask Peter for a yes before merging:
- sign-in or permissions
- payments
- database migrations or data deletion
- public uploads
- anything that sends or deletes messages

Skip the question only if he already said to merge this change; the standing "land PRs without asking" rule is not that. If you can't ask, hand back unmerged and say why.

### Default mode

```bash
# HEAD_SHA = the commit 2a saw `completed`; the merge is refused if anyone pushed since.
# Shell variables may not survive between Bash calls: set it to that literal SHA, never re-fetch it here.
gh pr merge "$PR" --squash --delete-branch --match-head-commit "${HEAD_SHA:?set to the SHA Codex completed}"
```

`--delete-branch` deletes the **remote** branch. Local + worktree cleanup is step 4.

### `--confirm-merge` mode

Print one-line summary and prompt:
```
PR #$PR is clean.
• codex ✓ on $HEAD_SHA
• <N> checks green
• <M> comments resolved (<F> fixed, <S> skipped with reasoning)
• Last commit: <abbrev SHA> "<msg>"

Squash-merge now? [y/N]
```

Wait for `y` (case-insensitive). Anything else → exit without merging, leave PR + worktree as-is.

If `y` → run the same `gh pr merge` command.

### Verify merge

```bash
gh pr view "$PR" --json state,mergedAt --jq '.state + " " + (.mergedAt // "never")'
# Expected: "MERGED <timestamp>"
```

If not merged (e.g., race condition where a check went red between exit check and merge) → report the error and the missing requirement (2c), bail, don't continue to cleanup.

## 4. Cleanup

```bash
# 4a. Find main checkout root (always first entry in worktree list)
MAIN_ROOT=$(git -C "$WORK_DIR" worktree list --porcelain | awk '/^worktree / { print $2; exit }')

# 4b. Switch to default branch in main checkout
DEFAULT=$(gh repo view --json defaultBranchRef --jq .defaultBranchRef.name)
git -C "$MAIN_ROOT" checkout "$DEFAULT"
git -C "$MAIN_ROOT" pull origin "$DEFAULT"

# 4c. Delete the worktree FIRST (if we created it), then the branch.
# Order matters: branch -D fails if the branch is checked out anywhere.
if [ "$CREATED_WORKTREE" = "true" ]; then
  git -C "$MAIN_ROOT" worktree remove "$WORK_DIR" --force
fi
git -C "$MAIN_ROOT" branch -D "$HEAD_BRANCH"

# 4d. Prune stale remote refs
git -C "$MAIN_ROOT" fetch --prune
```

If `WORK_DIR == MAIN_ROOT` (user was on the PR branch in main checkout), no worktree to remove — the `checkout DEFAULT` step already moved them off the doomed branch.

## 5. Final report

```
✓ PR #N squash-merged: <pr URL>
✓ Branch <HEAD_BRANCH> deleted (local + remote)
[✓ Worktree removed: <path>]   ← only if CREATED_WORKTREE
✓ Now on <DEFAULT> @ <new sha>

Summary:
  <N> rounds of fixes
  <F> issues fixed, <S> skipped with reasoning
  <C> checks green
  Total time: <duration>
```

## Important notes

- All file reads/edits during the loop must use paths within `$WORK_DIR`.
- Run verification gates from `$WORK_DIR`, not the main checkout.
- Don't run `pnpm dev` / `pnpm deploy:dev` from a worktree if the main checkout's dev server is running — they'll collide on ports / shared backends.
- When pushing back on a suggestion, reply with technical reasoning, not just "skipped".
- The loop is INTERNAL to one invocation. Do NOT use `/loop` to wrap this skill — `/loop` is for skills that do single passes.
- If the user is already inside a worktree on the PR branch when invoking, that worktree is preserved after merge (only the branch is deleted). They might want to keep working there.
