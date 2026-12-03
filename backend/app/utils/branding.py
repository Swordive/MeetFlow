"""Small shared brand assets for backend-served browser callback pages."""

MEETFLOW_FAVICON_DATA_URI = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' rx='4' fill='%230a0a0b'/%3E"
    "%3Cpath d='M6.5 24V8.5L16 19l9.5-10.5V24' fill='none' stroke='%23ffd000' stroke-width='2.35' stroke-linecap='square' stroke-linejoin='miter'/%3E"
    "%3Cpath d='M4 16h2.5M25.5 16H28' stroke='%23ffd000' stroke-width='1.35' stroke-linecap='round' opacity='.62'/%3E"
    "%3C/svg%3E"
)
MEETFLOW_FAVICON_LINK = f'<link rel="icon" type="image/svg+xml" href="{MEETFLOW_FAVICON_DATA_URI}">'
