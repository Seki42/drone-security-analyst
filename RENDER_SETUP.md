# Render deployment

1. After the source review, create an empty **private** repository on GitHub. Commit and push the reviewed runtime repository to its `main` branch. Keep the GitHub repository private.
2. In the Render dashboard select **New → Blueprint**. Connect GitHub and grant Render access to the private source repository. Select that repository and the `main` branch. Render reads `render.yaml` from the repository root. [Connect GitHub to Render](https://render.com/docs/git-provider)
3. Review the proposed **Free Web Service** and apply the Blueprint. It installs `requirements.txt`, reads the Python 3.12 series from `.python-version`, and starts a single Uvicorn worker bound to `0.0.0.0` using Render's `PORT`. The health check is `/health`. Automatic deploys are off. [Render Blueprint settings](https://render.com/docs/blueprint-spec)
4. After the first deploy is live, open the service's `onrender.com` address in a signed-out or private browser window. The Web Service URL is public while GitHub source access stays private. The dashboard and API work without account sign-in. [Render Web Services](https://render.com/docs/web-services)
5. Check `/health` for HTTP 200 and `{"status":"ok","mode":"simulation"}`. At the root, run Routine patrol, Night gate and Safety monitoring. Review an incident's source frame and use Archive or Ask analyst before sharing the URL with reviewers.

The Free instance may take time to wake. Its SQLite database lives on ephemeral storage and can reset when the instance spins down, restarts or redeploys. The service initializes the database automatically on startup and includes synthetic fixtures for fresh replays. [Render Free instance limits](https://render.com/docs/free)
