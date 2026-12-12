# Audio Converter API

A FastAPI service that accepts a supported video or stream URL, extracts its audio, and makes the converted file downloadable. `yt-dlp` handles supported source sites and FFmpeg performs the audio conversion.

Use this service only with media you are allowed to access and convert, and follow the source platform's terms.

## Features

- Converts supported source URLs to `mp3`, `m4a`, `opus`, or `wav`.
- Runs conversions as background jobs.
- Provides job status and a download endpoint.
- Serves a small web UI at `/`.
- Provides interactive API documentation at `/docs`.

## Run locally

Requirements: Python 3.10+ and FFmpeg installed and available on `PATH`.

```powershell
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8001
```

Open <http://127.0.0.1:8001/> for the UI or <http://127.0.0.1:8001/docs> for the interactive API docs. Open the FastAPI URL, not a separate static preview server.

Authentication is optional for local use. To enable the `X-API-Key` header in PowerShell:

```powershell
$env:API_KEY = "replace-with-a-long-random-key"
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8001
```

## API

Set `BASE_URL` to the address where the service is hosted. Include `X-API-Key` on requests if `API_KEY` is configured on the server.

### Start a conversion

`POST /convert`

```json
{
  "url": "https://www.youtube.com/watch?v=VIDEO_ID",
  "format": "mp3"
}
```

Example:

```powershell
curl.exe -X POST "$BASE_URL/convert" `
  -H "Content-Type: application/json" `
  -H "X-API-Key: replace-with-your-key" `
  -d '{"url":"https://www.youtube.com/watch?v=VIDEO_ID","format":"mp3"}'
```

The response contains a `job_id` and initial `queued` status:

```json
{"job_id":"<job-id>","status":"queued"}
```

Supported `format` values: `mp3`, `m4a`, `opus`, `wav`. It defaults to `mp3`.

### Check conversion status

`GET /jobs/{job_id}`

```powershell
curl.exe "$BASE_URL/jobs/<job-id>" -H "X-API-Key: replace-with-your-key"
```

The status is `queued`, `processing`, `done`, or `failed`. A completed job also includes its media title. Failed jobs include an `error` message.

### Download the converted audio

`GET /download/{job_id}`

```powershell
curl.exe -OJ "$BASE_URL/download/<job-id>" `
  -H "X-API-Key: replace-with-your-key"
```

Downloads are available until their job expires. A request made before completion, or after expiry, returns `404`.

### Other endpoints

- `GET /health` — basic health check.
- `GET /docs` — interactive Swagger UI.
- `GET /openapi.json` — OpenAPI schema.

## Deploy to Render

1. Push this project to a GitHub repository.
2. In Render, choose **New → Blueprint**, connect the repository, and apply the `render.yaml` configuration.
3. Render builds the Docker image and creates a public web service. Copy the service URL from its dashboard; use that as `BASE_URL`.
4. Find the generated `API_KEY` in the service's environment settings and include it as `X-API-Key` in API calls.

The Blueprint uses Render's free plan and does not attach a persistent disk. Free services can spin down, and the in-memory job list and converted files can be lost when the service restarts. For sustained use, choose a paid plan and attach a persistent disk mounted at `/data`.

## Deploy with Docker

Build the image from the project directory:

```powershell
docker build -t audio-converter-api .
```

Run it with a strong API key and a persistent directory for output files:

```powershell
docker run --name audio-converter-api `
  -p 8001:8000 `
  -e API_KEY="replace-with-a-long-random-key" `
  -e REQUIRE_API_KEY=true `
  -e CORS_ORIGINS="*" `
  -v "${PWD}/downloads:/data" `
  audio-converter-api
```

The API is then available at <http://localhost:8001>. To let a browser-based client on another origin call the API, replace `CORS_ORIGINS="*"` with a comma-separated allowlist of that client's origins. CORS is not authentication; keep an API key configured when exposing the service publicly.

For a hosting provider with Docker support, deploy this Dockerfile, expose the container's HTTP port, and configure `API_KEY` and `REQUIRE_API_KEY=true` as secrets/environment variables. If the provider supplies a `PORT` variable, the container uses it. Attach persistent storage at `/data` if converted files must survive container restarts.

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `API_KEY` | empty | When set, requests must include this value in `X-API-Key`. |
| `REQUIRE_API_KEY` | `false` | When `true`, startup fails unless `API_KEY` is configured. The Docker image enables this by default. |
| `CORS_ORIGINS` | `*` | Comma-separated browser origins allowed by CORS. |
| `DATA_DIR` | `./downloads` | Directory used to store converted files. |
| `MAX_DURATION` | `3600` | Maximum media duration in seconds. |
| `FILE_TTL` | `1800` | Seconds after job creation before completed/failed jobs and files are removed. |
| `PORT` | `8000` in Docker | HTTP port used by the container. |

## Operational notes

- Job metadata is stored in memory. Run a single application process/instance; jobs are lost when it restarts and are not shared across replicas.
- Use persistent storage for `DATA_DIR` if files must survive container restarts.
- Public hosting consumes bandwidth, CPU, and disk. Set a reasonable `MAX_DURATION`, use authentication, and monitor resource usage.
- The service needs network access to source sites and FFmpeg installed in the runtime image.
