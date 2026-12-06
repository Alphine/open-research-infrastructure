# ORI web demo

Live: **https://basyid.dev/ori/**

A light front end for trying ORI in a browser: plain HTML, CSS and JavaScript (no framework, no build, no
web fonts). It has two modes:

- **Check a submission**: `ori submission validate --file … --contract … [--reference …]`
- **Kaggle dry run**: `ori kaggle simulate --file … --sample … --contract … [--board … --score … --direction …]`

The page sends the pasted text to `api/check.php`, which writes it to a new temporary folder, runs the real
CLI (`python -m ori … --json`) with a fixed argument list (no shell), returns the JSON, and deletes the folder.
Nothing is stored. Quota and run history are left out on purpose: they keep state per user.

The Streamlit page (`python -m ori_ui`) stays the local front end. It takes paths on the machine it runs on,
so it must not be exposed on a public server.

## Limits on the server

| What | Limit |
| --- | --- |
| Request body | 3 MiB (nginx: 4 MiB) |
| One CSV | 2 MiB |
| Contract | 64 KiB |
| Wall clock and CPU | 15 s (`timeout`, `prlimit --cpu`) |
| Memory | 768 MiB address space (`prlimit --as`) |
| Runs at once | 2 (others get HTTP 429) |
| Requests | 1 per second per IP, burst 6 (nginx `limit_req`) |

Only `--contract` is accepted, never a manifest (`--config`), because a manifest can name dataset paths.

## Install (Ubuntu, nginx, PHP-FPM)

```bash
# ORI itself, outside the web root, readable by the PHP user
sudo install -d -o root -g www-data -m 0750 /var/lib/basyid-data/ori
sudo git clone https://github.com/Alphine/open-research-infrastructure /var/lib/basyid-data/ori/src
sudo python3.11 -m venv /var/lib/basyid-data/ori/venv
sudo /var/lib/basyid-data/ori/venv/bin/python -m pip install /var/lib/basyid-data/ori/src
sudo chgrp -R www-data /var/lib/basyid-data/ori && sudo chmod -R g+rX,o-rwx /var/lib/basyid-data/ori

# the page and the endpoint
sudo rsync -a web/index.html web/style.css web/app.js web/favicon.svg web/api /var/www/basyid.dev/public_html/ori/

# nginx: see nginx-ori.conf, then
sudo nginx -t && sudo systemctl reload nginx
```

`check.php` expects the interpreter at `/var/lib/basyid-data/ori/venv/bin/python`. For a local test set
`ORI_DEMO_PYTHON` to your venv's Python and `ORI_DEMO_DEV=1` (runs without `timeout`/`prlimit`).
