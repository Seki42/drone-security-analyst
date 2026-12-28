# Render deployment

## Release on the existing service

1. Confirm the service is linked to the private repository and automatic deploys are off. Review and push the release commit to its linked branch.
2. To enable optional model assistance, open the service's **Environment** page and add `GROQ_API_KEY` with a Groq Free key. Use **Save only**. The server reads the variable at startup. Leave it unset to use the rule-based mode. An invalid key, rate limit, timeout or service failure falls back to local rules. [Render environment variables](https://render.com/docs/configure-environment-variables)
3. In **Deploys → Manual Deploy → Deploy a specific commit**, select the reviewed release SHA. Once it is Live, open `/health` and the dashboard signed out. Process a scenario, inspect **Intelligence → Agent Evaluation** and switch between Original and Holdout. With a key configured, an explicit AI summary and a conversational analyst question exercise the integration. [Render manual deploys](https://render.com/docs/deploys#deploying-a-specific-commit)
4. If rollback is needed, select the verified baseline commit `8d7c03aa4016d31abff52226d22c35d2a64e8151` in the same menu. A deploy can reset persisted runs on Render Free.

## Set up a new service

1. After the source review, create an empty **private** repository on GitHub. Commit and push the reviewed runtime repository to its `main` branch. Keep the GitHub repository private.
2. In the Render dashboard select **New → Blueprint**. Connect GitHub and grant Render access to the private source repository. Select that repository and the `main` branch. Render reads `render.yaml` from the repository root. [Connect GitHub to Render](https://render.com/docs/git-provider)
3. Review the proposed **Free Web Service** and apply the Blueprint. It installs `requirements.txt`, reads the Python 3.12 series from `.python-version`, and starts a single Uvicorn worker bound to `0.0.0.0` using Render's `PORT`. The health check is `/health`. Automatic deploys are off. [Render Blueprint settings](https://render.com/docs/blueprint-spec)
4. After the first deploy is live, open the service's `onrender.com` address in a signed-out or private browser window. The Web Service URL is public while GitHub source access stays private. The dashboard and API work without account sign-in. [Render Web Services](https://render.com/docs/web-services)
5. Check `/health` for HTTP 200 and `{"status":"ok","mode":"simulation"}`. At the root, run Routine patrol, Night gate and Safety monitoring. Review an incident's source frame and use Archive or Ask analyst before sharing the URL with reviewers.

The Free instance may take time to wake. Its SQLite database lives on ephemeral storage and can reset when the instance spins down, restarts or redeploys. The service initializes the database automatically on startup and includes synthetic fixtures for fresh replays. [Render Free instance limits](https://render.com/docs/free)
