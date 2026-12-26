# No-manual-access execution path

This repository supports a GitHub Actions issue queue so a connected GitHub client can submit a fixture without configuring a ChatGPT custom MCP connection, a Render bearer token, or a Football-Data.org token.

## Submit a request

Create an issue with a title beginning `[58321]` and make its entire body a JSON object:

```json
{
  "home_team_name": "Exact OpenLigaDB home team name",
  "away_team_name": "Exact OpenLigaDB away team name",
  "league_shortcut": "bl1",
  "season": 2026,
  "kickoff_utc": null
}
```

If `kickoff_utc` is null, the pipeline resolves the next future fixture for the exact home/away pairing in the specified OpenLigaDB league-season snapshot. If supplied, it must be timezone-aware ISO-8601 UTC. The workflow is triggered automatically when the issue is opened. No repository secrets or user-managed workflow dispatch are required.

The connected GitHub integration can create this issue on the user's behalf; the user does not need to open GitHub or copy a token. The issue is public because this repository is public, so submit only ordinary fixture identifiers, never private information.

## Honest execution boundary

This queue runs the existing free AMD257 results-only baseline:
- Run1 uses recent all-venue results.
- Run2-L independently uses the home team's home matches and the away team's away matches.
- It preserves the pre-Hard-Zero and conditional Run2-L vectors where the baseline produces them.
- It records a JSON artifact and posts a receipt to the issue.

It does **not** execute the AMD263/AMD255 four-engine analyst-package route. It does not create player, injury, lineup, event, xG, coach or tactical evidence from results-only records; those fields remain UNKNOWN. It does not prove exact stadium-local T−10 capture, chronological calibration, or predictive improvement. The receipt explicitly labels this boundary.

## Security and cost

- No Render bearer token is sent to GitHub Actions.
- No external provider token is required; OpenLigaDB is the free, unauthenticated results/fixtures source.
- The Render `/mcp` endpoint remains Bearer-protected; authentication is not weakened or made public.
- GitHub Actions uses its short-lived repository-scoped `GITHUB_TOKEN` only for issue comments and artifact upload.
- The workflow uses GitHub-hosted runners and open-source Python dependencies; it does not provision paid Render services or databases.

## Why this removes the repeated setup

For this supported results-only route, the connected GitHub integration is the only control plane needed: create an issue with the fixture JSON, and Actions runs it automatically. A separate ChatGPT custom-MCP connection and manually copied bearer secret are not prerequisites. Full four-engine execution remains a separate acceptance gate and is never implied by this queue.