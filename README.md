# 🎯 Bounty Radar — Dropzyra's personal agent

A personal agent built for **Fly.io Hack-mas 2026**. It lives on a Fly.io
**Sprite** and does one job well: never let a deadline slip.

- **Deadline radar** — tracks every bounty, contest, giveaway, bug-bounty
  reply check and hackathon result date its owner is waiting on, sorted by
  urgency, with a "do next" list. New deadlines can be added from the demo
  page and persist on the Sprite's disk.
- **GitHub, live** — reads the owner's GitHub account (repos, unread
  notifications, assigned issues) through the **Sprites GitHub connector**.
  The OAuth token stays in the Fly.io organization; the Sprite never holds
  it, and the code never sends an `Authorization` header — the connector
  gateway identifies the calling Sprite and attaches the credential.

Single-file Python 3, standard library only, no dependencies.

## How the connector is used

At request time the agent discovers the gateway from inside the Sprite:

```
sprite-env connectors find github
# -> {"match": "connected", "connector": {"gateway_base_url":
#      "http://sprite.internal/v1/gateway/github/<connection_id>", ...}}
```

Then it calls the GitHub REST API through that gateway with plain HTTP and
no auth header:

```
GET <gateway>/user
GET <gateway>/user/repos?sort=updated&per_page=100
GET <gateway>/notifications
GET <gateway>/issues?filter=assigned&state=open
```

Responses are cached for 5 minutes so the demo stays cheap on Sprite credit.

## Run it

On a Sprite with the GitHub connector connected and granted to the Sprite:

```
python3 app.py            # listens on $PORT (default 8080)
```

Deployed as the Sprite's `http` service with a public URL:

```
fly sprites create bounty-radar --skip-console --idle-timeout 10m
fly sprites file push -s bounty-radar app.py /home/sprite/bounty-radar/app.py
fly sprites services register -s bounty-radar http --port 8080 \
  --cwd /home/sprite/bounty-radar -- python3 app.py
fly sprites config update -s bounty-radar --url-auth public
```

Endpoints: `/` dashboard · `/api/briefing` JSON · `/healthz`

## Tests

```
python3 -m unittest discover -s tests -v
```

Tests use a mock connector gateway and assert the agent sends **no**
`Authorization` header, sorts deadlines by urgency, and renders safely.
