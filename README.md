# Social media dashboard

One page for the numbers of several YouTube channels and Facebook pages.

- **On a computer:** open `start.bat`. It runs at http://127.0.0.1:8765 and keeps its keys in the `data` folder, which is never uploaded.
- **Online:** GitHub reads new numbers every 6 hours and publishes a page. The numbers in it are encrypted, and open only with the password.

## Online setup

1. Connect the channels and pages on the computer, then open `copy-github-keys.bat`.
2. In this repository, open Settings, Secrets and variables, Actions. Add `DASHBOARD_KEYS` (paste) and `DASHBOARD_PASSWORD` (at least 14 characters).
3. Under Settings, Pages, choose GitHub Actions as the source.
4. Under Actions, run "Update the dashboard".

If an account needs a new sign-in, GitHub emails you that the run failed. Connect it again on the computer and repeat steps 1 and 2.
Never put keys in the files here. The run's messages are public and hold counts only.
