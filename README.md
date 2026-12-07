# HS Gallery

A small self-hosted photo gallery (Flask + SQLite). Visitors can upload without an
account, or sign in for their own galleries; the admin controls who may upload and
whether uploads are reviewed before they go live.

## Full Disclosure

Yes this was made with AI because the gallery I had been using for one-off instances
decided to implement a bunch of dumb features and head down a road I didn't care for. 
Instead of spending hours testing other versions of other projects I set Claude to building
what I wanted without any other nonsense.  I very well could have written this from
scratch if I had the spare time and inclination, but this perfectly fit the use of AI
and gives me something I can rely on not falling prey to enshitification, begging for money,
injecting ads or otherwise doing things that make me avoid a project like the plague.

That all out of the way if you want to submit a PR go right ahead, I will review it and if it 
works I will most likely merge it.  This is an open invitation to folks who may be intimiated
by more established projects, its the perfect spot for cutting your teeth on a project where
nobody is going to rip your head off.


## Run it

```bash
pyenv activate hsdev          # the virtualenv in this directory
pip install -r requirements.txt
python run.py                 # listens on 0.0.0.0:5000 (reachable from your LAN)
```

The database, uploads and thumbnails are created under `instance/` on first start,
along with the default admin account:

| username | password |
|----------|----------|
| `admin`  | `admin`  |

Change that password at `/account` (or override `DEFAULT_ADMIN_USERNAME` /
`DEFAULT_ADMIN_PASSWORD` before the first start).

## Run it with Docker

```bash
docker compose up -d --build   # listens on port 8000
```

The image runs the app under gunicorn as an unprivileged user. Everything the
site stores lives in one Docker volume, `hs-gallery-data`, mounted at `/data`:

```
/data/gallery.db    SQLite database (users, galleries, settings)
/data/uploads/      original images
/data/thumbs/       thumbnails
/data/secret_key    session key, generated on first start unless SECRET_KEY is set
```

The container can be rebuilt or replaced freely; the data stays in the volume.
Set `DEFAULT_ADMIN_USERNAME` / `DEFAULT_ADMIN_PASSWORD` in `docker-compose.yml`
before the first start, or change the password at `/account` afterwards.

Without compose:

```bash
docker build -t hs-gallery .
docker run -d --name hs-gallery -p 8000:8000 -v hs-gallery-data:/data hs-gallery
```

### Backup and restore

Stop the container first so the SQLite database is not copied mid-write, then
archive the volume:

```bash
docker compose stop
docker run --rm -v hs-gallery-data:/data:ro -v "$PWD":/backup alpine \
    tar czf /backup/hs-gallery-$(date +%F).tar.gz -C /data .
docker compose start
```

To restore, unpack an archive into an empty volume and start the app on it:

```bash
docker compose down
docker volume rm hs-gallery-data
docker volume create hs-gallery-data
docker run --rm -v hs-gallery-data:/data -v "$PWD":/backup:ro alpine \
    tar xzf /backup/hs-gallery-YYYY-MM-DD.tar.gz -C /data
docker compose up -d
```

## Admin settings (`/admin/settings`)

- **Who may upload** — anyone without an account, or only signed-in users.
- **Approval of new uploads** — publish immediately, or hold every upload in the
  review queue (`/admin/review`) until an admin approves it. Uploads by a
  gallery's owner or an admin always publish immediately.
- **Registration** — allow or forbid visitors creating their own accounts.
- **Account approval** — when on (the default), a self-registered account cannot
  sign in until an admin approves it on `/admin/users`. The registration page tells
  the new user to contact the admin and quotes the username to ask about. Accounts
  the admin creates are approved automatically, and approval can be revoked again.
- **Site title**.

The admin console also lists every gallery and manages users: approve or revoke
pending accounts, create users, promote to admin, reset passwords and delete
(the last admin cannot be removed). Revoking approval ends that user's session
on their next request.

## Galleries

Any signed-in user can create galleries; each has one of three visibilities:

| Visibility | Listed on the home page | Who can see the photos |
|------------|-------------------------|------------------------|
| **Public** | yes | everyone |
| **Private (password)** | yes | anyone who enters the gallery password, plus the access list, owner and admin |
| **Hidden** | only for the access list, owner and admin | anyone who has the link, plus the access list, owner and admin |

Each gallery also has a **guest uploads** switch: visitors without an account may
upload to it even when the site-wide upload mode is "signed-in users only", and
those uploads *always* wait in the admin review queue before they become visible,
whatever the site-wide approval setting says. Uploads from signed-in members follow
the site-wide setting as usual, and a gallery's owner or an admin is never queued.

Each gallery has an access list of users (managed on the gallery's settings page)
who always see it and never need its password. The owner and the admin always have
full control: editing, moderating and deleting.

## Configuration

New columns added by later versions are applied to an existing SQLite database
automatically at startup (`upgrade_schema()` in `app/__init__.py`); accounts that
predate the approval feature are treated as approved.

Environment variables, read at startup (see `config.py`):

`SECRET_KEY`, `DATABASE_URL`, `UPLOAD_DIR`, `THUMB_DIR`, `MAX_UPLOAD_MB` (default 25),
`DEFAULT_ADMIN_USERNAME`, `DEFAULT_ADMIN_PASSWORD`, `HOST` (default `0.0.0.0`; set to
`127.0.0.1` to keep it local only), `PORT`, `FLASK_DEBUG`.

Set a real `SECRET_KEY` and run behind a WSGI server (e.g.
`gunicorn 'app:create_app()'`) for anything beyond local use.

## Layout

```
run.py            development entry point
Dockerfile        production image (gunicorn); data on the /data volume
docker-entrypoint.sh  session key, database setup, starts gunicorn
docker-compose.yml    service + named volume hs-gallery-data
config.py         startup configuration and setting defaults
app/models.py     User, Gallery, Photo, Setting
app/services.py   settings store, CSRF helpers, slugs, image/thumbnail handling
app/access.py     visibility, approval and permission rules
app/views/        auth, galleries + photos, admin blueprints
app/templates/    Jinja templates
tests/            end-to-end tests: pytest
```

## Tests

```bash
python -m pytest tests -q
```
