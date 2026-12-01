// Where the page sends API requests. Empty means "the origin this page came
// from", which is how the deployed build runs (deploy/server.py serves the
// page and the API together). The development server, frontend/serve.py,
// answers this URL itself and points the page at the API on port 8000.
window.API_BASE = '';
