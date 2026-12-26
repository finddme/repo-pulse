# repo-pulse

Draws one card with the last 14 days of GitHub traffic (visitors, views, cloners, clones) across several accounts. GitHub Actions redraws it every 6 hours.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="cards/traffic-wide-dark.svg">
  <img alt="Traffic across my public repositories" src="cards/traffic-wide-light.svg" width="100%">
</picture>

- Python standard library only, no third-party service.
- Public repositories only. Private repositories are never read or named.
- Light, dark and phone-width versions.
- If any account cannot be read, the run fails and the last good cards stay.

## Set up your own

1. Edit `config.json`: the accounts, the secret name for each, and repositories to leave out. Leave this repository out, because its own Actions runs may count as clones.
2. For each account or organization, create a [fine-grained token](https://github.com/settings/personal-access-tokens/new) with that account as **Resource owner**, **All repositories**, and **Administration: Read-only**.
3. Add each token under **Settings → Secrets and variables → Actions**, and list the same names in `.github/workflows/update.yml`.
4. Run **Actions → Update cards → Run workflow** once.

## Reading the numbers

GitHub reports traffic by day and the latest days arrive late. Visitors and cloners are unique per repository, so one person can be counted once in each repository they visit. Clones include bots and CI.

## Run locally

```sh
TRAFFIC_TOKEN=$(gh auth token) python3 pulse.py
python3 -m unittest discover tests
```
