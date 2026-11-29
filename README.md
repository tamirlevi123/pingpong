# pingpong

Team pages for table tennis teams, one folder per team (for example `m7/`).
Each page is served with GitHub Pages and keeps its data in Supabase.
Players open their personal link (`?p=...`) with no sign-in; the coach uses `?coach=...`.

## Daily results sync
`.github/workflows/sync.yml` runs `sync/sync.py` every morning. It reads each team in
`sync/teams.json` from tttm.co.il (fixtures, dates, results, players, set scores) and
updates Supabase. It needs one repository secret, `SUPABASE_SECRET_KEY`
(Supabase → Project Settings → API Keys → Secret key).
Run it by hand from the Actions tab → "Daily results sync" → "Run workflow".
