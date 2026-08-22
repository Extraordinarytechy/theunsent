# THE UNSENT

**An autonomous archive of conversations history never had.**

The Unsent is an autonomous creative agent. Once a day, with no one opening the
app, it wakes up, consults its own memory, deliberately chooses a perspective it
has *not* explored before, and writes an original **unsent letter** — giving a
voice to someone history never recorded: an astronaut writing to a sibling who
could never receive the message, a lighthouse keeper writing to a sailor who
never returned, an engineer writing to the city their invention would one day
power.

Each day's artifact also contains a **Missing Reply**, a short factual **Real
Story**, the **perspective** the agent chose, why it chose it (the **Agent's
Note**), and how its creative **memory** changed. The website is not where the
agent runs — it is the *result* of the agent running.

> Every letter is a **fictional reconstruction**, clearly labelled as such. The
> *Real Story* uses only conservative facts from a curated dataset. Nothing here
> is presented as a genuine historical document.

Built for the AWS Builder Center **Weekend Challenge: Set your creative app
free!**

---

## Screenshots

Today's Unsent — the letter, the missing reply, and the chosen perspective:

![Today's Unsent](docs/screenshot-today.PNG)

![Today's Unsent, continued](docs/screenshot-today2.PNG)

The archive, the Humanity Ledger coverage, and the Agent Activity panel:

![The Archive](docs/screenshot-archive.PNG)

![The Humanity Ledger](docs/screenshot-ledger.PNG)

![Agent Activity](docs/screenshot-agent.PNG)

---

## Architecture

```
                 EventBridge Scheduler  (once per day, no user needed)
                            |
                            v
                     AWS Lambda  (the agent)
        ┌───────────────────┼───────────────────────────┐
        v                   v                             v
  Curated dataset     DynamoDB                      Amazon Bedrock
 (bundled JSON,      Humanity Ledger               (Converse API,
  facts only)        (persistent memory)            structured JSON out)
        │                   │                             │
        └───────► novelty selection ◄────────────────────┘
                            |
                            v
                   self-critique (deterministic rubric)
                            |
                            v
                   DynamoDB write (idempotent)  ── REMEMBER
                            |
                            v
                    Amazon S3  (latest.json, archive/<date>.json, index.json)
                            |
                            v
          Amazon S3 (private) ──► CloudFront (HTTPS/OAC) ◄── the public archive

           CloudWatch Logs capture every step (correlated by execution id)
```

The autonomous loop:

```
DISCOVER → SELECT → CHECK MEMORY → CHOOSE NOVEL PERSPECTIVE →
GENERATE → SELF-CRITIQUE → VALIDATE → PUBLISH → REMEMBER
```

---

## Features

- **Autonomous daily generation** via EventBridge Scheduler → Lambda. No user
  interaction required.
- **Persistent Humanity Ledger** (DynamoDB) that records every perspective ever
  explored.
- **Deterministic novelty engine** — application logic (not a prompt) scores
  every candidate perspective against memory and picks the freshest one.
- **Amazon Bedrock generation** via the Converse API with **structured JSON**
  output; model id is configurable, never hard-coded.
- **Self-critique** — a deterministic rubric scores factual grounding,
  originality, creative quality, perspective consistency, and reply
  distinction, with bounded retries and corrective feedback.
- **Fact / fiction separation** — the *Real Story* uses only dataset facts; the
  letter is clearly labelled fictional.
- **Idempotent** — a repeated run for the same day never creates a duplicate.
- **Polished editorial website** — Today's Unsent, a searchable Archive, the
  Humanity Ledger visualization, and an Agent Activity panel (proof of
  autonomy), all driven by real published data.
- **Observability** — structured, correlated CloudWatch logs for every step.
- **Demo mode** — run the entire pipeline locally with no AWS calls.

---

## AWS services used

| Service | Role |
|---|---|
| **Amazon EventBridge Scheduler** | Triggers the agent once per day (`ScheduleV2`). |
| **AWS Lambda** | Runs the full autonomous loop. |
| **Amazon Bedrock** | Generates the letter/reply as structured JSON (Converse API). |
| **Amazon DynamoDB** | The persistent Humanity Ledger (memory + idempotency). |
| **Amazon S3** | Stores the generated artifacts and static site (private bucket). |
| **Amazon CloudFront** | Serves the site over HTTPS via Origin Access Control (OAC). |
| **Amazon CloudWatch** | Structured execution logs (proof of autonomy). |
| **AWS IAM** | Least-privilege role for the Lambda. |
| **AWS SAM / CloudFormation** | Infrastructure as code (`template.yaml`). |

---

## Project structure

```
the-unsent/
├── template.yaml                 # AWS SAM infrastructure
├── Makefile                      # SAM custom build (bundles dataset into Lambda)
├── requirements.txt
├── README.md
├── conftest.py                   # test import path setup
├── data/
│   └── historical_sources.json   # curated factual dataset (canonical copy)
├── src/agent/
│   ├── models.py                 # data models (SourceEvent, Perspective, ...)
│   ├── dataset.py                # dataset loader (robust path resolution)
│   ├── selector.py               # novelty scoring + perspective selection
│   ├── memory.py                 # Humanity Ledger (DynamoDB + local backends)
│   ├── generator.py              # Bedrock Converse generation + mock generator
│   ├── validator.py              # self-critique rubric
│   ├── publisher.py              # S3 + local publishing, archive index builder
│   ├── observability.py          # structured logging
│   └── app.py                    # orchestrator + Lambda handler
├── web/
│   ├── index.html                # static site
│   ├── styles.css
│   ├── app.js
│   ├── assets/favicon.svg
│   └── data/                      # generated locally by demo mode (gitignored)
├── scripts/
│   ├── run_local.py              # one-command local demo
│   ├── run_agent.py              # agent runner CLI (local mock or real Bedrock)
│   ├── healthcheck.py            # offline JSON/dataset/pipeline sanity check
│   └── check_template.py         # offline SAM template reference check
├── tests/                        # unit + integration tests
└── docs/                         # screenshots
```

> **Structure note:** the curated dataset's canonical copy lives at `data/` (as
> in the reference layout). The SAM build copies it into the Lambda package
> (`agent/data/`) so the function is self-contained at runtime; `dataset.py`
> resolves either location automatically.

---

## Local development & demo

No AWS account is needed to see the whole thing work. The demo uses an offline
mock generator that produces schema-valid artifacts and never fabricates facts.

```bash
# 1. (optional) create a virtualenv and install dev deps
python3 -m pip install -r requirements.txt

# 2. Populate a week of archive using the offline mock model
python3 scripts/run_local.py --days 7

# 3. Serve the static site (fetch() needs http, not file://)
cd web && python3 -m http.server 8000
# open http://localhost:8000
```

Run a single day, or use real Bedrock locally (requires AWS creds + model
access):

```bash
python3 scripts/run_agent.py --demo                 # one day, mock
python3 scripts/run_agent.py --bedrock              # one day, real Bedrock
python3 scripts/run_agent.py --demo --days 14 --reset
```

The same `run_agent` code path is what the Lambda runs; only the ledger and
publisher backends differ (local files vs DynamoDB/S3).

---

## Tests

```bash
python3 -m pytest -q
```

Covers source selection, novelty scoring, memory lookup, duplicate prevention,
schema validation, malformed Bedrock responses, retry behaviour, idempotency,
archive publishing, failed generation, and successful generation. Bedrock is
always mocked; the suite never makes a live model call.

---

## Environment variables

| Variable | Used by | Default | Purpose |
|---|---|---|---|
| `BEDROCK_MODEL_ID` | generator | `global.amazon.nova-2-lite-v1:0` | Bedrock model id (configurable). |
| `BEDROCK_MAX_TOKENS` | generator | `1600` | Max output tokens. |
| `BEDROCK_TEMPERATURE` | generator | `0.8` | Sampling temperature. |
| `USE_MOCK_BEDROCK` | generator | _(unset)_ | `1` forces the offline mock. |
| `LEDGER_TABLE` | memory | _(unset)_ | DynamoDB table name (production). |
| `LEDGER_LOCAL_PATH` | memory | _(unset)_ | Local ledger file (demo/tests). |
| `ARTIFACT_BUCKET` | publisher | _(unset)_ | S3 bucket for artifacts/site. |
| `ARTIFACT_PREFIX` | publisher | _(unset)_ | Key prefix (the stack sets `data`). |
| `PUBLISH_LOCAL_DIR` | publisher | _(unset)_ | Local output dir (demo/tests). |
| `SOURCE_DATASET_PATH` | dataset | _(auto)_ | Override the dataset location. |
| `QUALITY_MIN_SCORE` | validator | `6.0` | Min per-dimension score to publish. |
| `MAX_RETRIES` | app | `2` | Regeneration attempts on quality failure. |

The Lambda receives `LEDGER_TABLE`, `ARTIFACT_BUCKET`, `ARTIFACT_PREFIX`,
`BEDROCK_MODEL_ID`, `QUALITY_MIN_SCORE`, and `MAX_RETRIES` from `template.yaml`.

---

## Bedrock setup

1. In the AWS console, open **Amazon Bedrock → Model access** and enable the
   model you intend to use (default: Amazon Nova 2 Lite, via the
   `global.amazon.nova-2-lite-v1:0` inference profile).
2. Ensure you deploy in a region where that model is available.
3. The model id is a stack parameter (`BedrockModelId`); override it at deploy
   time to use a different model. The code uses the **Converse API**, so
   swapping models needs no code change.

---

## IAM (least privilege)

The agent's execution role is granted only what it needs (see `template.yaml`):

| Permission | Scope | Why |
|---|---|---|
| `DynamoDBCrudPolicy` | the Humanity Ledger table only | Read history, conditional writes, idempotency. |
| `S3CrudPolicy` | the artifact bucket only | Publish `latest.json`, `archive/<date>.json`, `index.json`. |
| `bedrock:InvokeModel` | `foundation-model/*` and `inference-profile/*` in this region | Generate the artifact via Converse. |
| CloudWatch Logs | the function's log group (managed by SAM) | Structured execution logs. |

No `AdministratorAccess`. No wildcard resource on DynamoDB or S3.

---

## Deployment

Prerequisites: an AWS account, the **AWS SAM CLI**, credentials configured, and
Bedrock model access enabled.

```bash
# Build (the Makefile bundles code + dataset into the Lambda package)
sam build

# Deploy (first time is interactive)
sam deploy --guided
# accept defaults or set: stack name, region (with Bedrock access),
# BedrockModelId, ScheduleExpression, etc.
```

After the stack is created, note the outputs:

- `ArtifactBucketName` — the private S3 bucket
- `WebsiteURL` — the public HTTPS site URL (CloudFront)
- `CloudFrontDistributionId` — used for cache invalidations
- `AgentFunctionName` — the Lambda name
- `LedgerTableName` — the DynamoDB table

Publish the website assets and generate the first artifact:

```bash
# 1. Upload the static site to the (private) bucket. This is an authenticated
#    API call, so it works even though the bucket blocks public access.
aws s3 sync web/ s3://<ArtifactBucketName>/ \
  --exclude "data/*" --exclude "*.tmp"

# 2. Run the agent once on demand (it also runs daily on the schedule)
aws lambda invoke --function-name <AgentFunctionName> /dev/stdout

# 3. (Optional) invalidate the CloudFront cache after changing site assets
aws cloudfront create-invalidation \
  --distribution-id <CloudFrontDistributionId> --paths "/*"

# 4. Open the HTTPS site
echo "<WebsiteURL>"   # e.g. https://<distribution-id>.cloudfront.net
```

> **Note on deploy permissions:** the deploying identity needs CloudFront
> permissions (e.g. `CloudFrontFullAccess`) in addition to CloudFormation,
> Lambda, S3, DynamoDB, EventBridge Scheduler, and IAM, so it can create the
> distribution and Origin Access Control.

Run the Lambda a second time on a different day to see the agent **remember**
the first perspective and deliberately choose a different one (see below).

> **Security note:** the artifact bucket is fully **private** (all public access
> blocked). It is reachable only through CloudFront using an Origin Access
> Control (OAC), which also gives the site HTTPS. The bucket holds only
> generated, non-sensitive content — no credentials or user data.

---

## Proving autonomy (the two-run demonstration)

1. Invoke for day one:
   ```bash
   aws lambda invoke --function-name <fn> \
     --payload '{"generation_date":"2026-08-22"}' --cli-binary-format raw-in-base64-out /dev/stdout
   ```
2. Invoke for day two:
   ```bash
   aws lambda invoke --function-name <fn> \
     --payload '{"generation_date":"2026-08-23"}' --cli-binary-format raw-in-base64-out /dev/stdout
   ```
3. In DynamoDB you'll see two ledger rows; in S3 two archive files; and day two's
   `perspective.source_id` differs from day one's — the agent read its memory and
   diverged. CloudWatch shows the full `START → ... → SUCCESS` trace for each run,
   with the novelty breakdown that drove the choice.

---

## Cost considerations

Designed to be very cheap for a weekend project:

- **One** scheduled generation per day → ~30 Bedrock calls/month.
- A small model (Amazon Nova 2 Lite by default) keeps per-call cost minimal.
- DynamoDB **on-demand** billing; one tiny item per day.
- S3 stores a handful of small JSON files plus static assets.
- Lambda runs for a couple of seconds per day (arm64, 256 MB).
- No image generation, no high-volume logging, no always-on compute.

Typical cost is a few cents per month plus Bedrock token usage. (Always confirm
current pricing for your region.)

---

## Troubleshooting

- **The website says "No letter has been published yet."** Run the agent at
  least once (`scripts/run_local.py` locally, or invoke the Lambda), and make
  sure you're serving over `http://` (not opening the file directly).
- **`AccessDeniedException` from Bedrock.** Enable model access in the Bedrock
  console and confirm the region supports the chosen `BedrockModelId`.
- **`sam build` doesn't include the dataset.** The build uses the `Makefile`
  target `build-AgentFunction`; ensure `make` is available on your build host.
- **Duplicate-looking artifacts.** They can't duplicate per day (idempotent),
  but if the ledger is empty every early perspective scores ~1.0 novelty; run a
  few days to see novelty adapt as memory fills.
- **ValidationException about the model id.** Some models require an inference
  profile ARN; set `BedrockModelId` accordingly. The IAM policy already allows
  `inference-profile/*`.

---

## License

Provided as-is for the AWS Builder Center Weekend Challenge submission.
