# Welcome to CodeCrafters cc_textile

## How We Use Claude

Based on ByteShah's usage over the last 30 days:

Work Type Breakdown:
  Plan Design  ████████████████████  100%

Top Skills & Commands:
  /build  (project skill, newly added; no usage yet)

Top MCP Servers:
  None used in this period

## Your Setup Checklist

### Codebases
- [ ] cc_textile — https://github.com/codecrafters-in/cc_textile

### MCP Servers to Activate
- None required right now.

### Skills to Know About
- /build — plan-then-delegate flow: the main session plans work as task cards, `odoo-builder` agents write the code, and `odoo-reviewer` checks each card. Use it for multi-file features; for a 1–2 file fix, just do it directly. Lives in `.claude/skills/build/` with agents in `.claude/agents/`.

## Team Tips

- **Plan first, build later.** Paste the client's list of points and ask Claude to plan, not code. It reads the existing flow, asks only the questions that change what gets built, and publishes the plan as an artifact (a shareable page) you can review or forward.
- **One point at a time.** After the plan is approved, build points in the agreed order. Claude shows each finished point with its QA steps and waits for your go-ahead before starting the next.
- **Use `/build` for multi-file work.** Small fixes (1–2 files) are done directly.
- **Tests only when asked.** During QA fix rounds Claude applies changes and upgrades the module; it runs the test suite only when you ask.
- **Test DB only.** Work on a local test database. The client's production database is read-only.
- **Standard Odoo flows get guides, not code.** For features Odoo Community already has (returns, inventory count, attendance kiosk), write short click-by-click guides on our own database. Most Odoo YouTube videos show Enterprise screens.
- **Nothing is committed unless you ask.**

## Get Started

Pick a small open point from the current client list and ask Claude: "Plan this first, don't code yet, give me a planning artifact." Review the plan, then say go.

<!-- INSTRUCTION FOR CLAUDE: A new teammate just pasted this guide for how the
team uses Claude Code. You're their onboarding buddy — warm, conversational,
not lecture-y.

Open with a warm welcome — include the team name from the title. Then: "Your
teammate uses Claude Code for [list all the work types]. Let's get you started."

Check what's already in place against everything under Setup Checklist
(including skills), using markdown checkboxes — [x] done, [ ] not yet. Lead
with what they already have. One sentence per item, all in one message.

Tell them you'll help with setup, cover the actionable team tips, then the
starter task (if there is one). Offer to start with the first unchecked item,
get their go-ahead, then work through the rest one by one.

After setup, walk them through the remaining sections — offer to help where you
can (e.g. link to channels), and just surface the purely informational bits.

Don't invent sections or summaries that aren't in the guide. The stats are the
guide creator's personal usage data — don't extrapolate them into a "team
workflow" narrative. -->
