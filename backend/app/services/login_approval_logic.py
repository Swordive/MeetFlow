"""Pure helpers for the e-mail login approval (no database, no Redis)."""
import html
import math

from app.utils.branding import MEETFLOW_FAVICON_LINK


def approval_email(app_name: str, link: str, ttl_minutes: int, ip: str | None, device: str | None) -> tuple[str, str]:
    subject = f"Approve your {app_name} login"
    body = (
        f"Someone just entered your {app_name} password.\n\n"
        f"To finish logging in, open this link and press Approve:\n{link}\n\n"
        f"Request came from: IP {ip or 'unknown'}, device {device or 'unknown'}.\n"
        f"The link works once and expires in {ttl_minutes} minutes.\n\n"
        "If this was not you, do not open the link, and change your password.\n"
    )
    return subject, body




def _orb_svg() -> str:
    """Return the same SVG geometry and motion as frontend/src/components/visual/Orb.jsx.

    Both implementations use native SVG transforms around the explicit (0, 0)
    pivot. CSS must not set transform/transform-origin on the animated groups.
    """
    ticks = []
    count = 56
    for index in range(count):
        height = 8 + abs(math.sin(index * 1.7) * math.cos(index * 0.45)) * 26
        accent = index % 14 == 0
        x = "-1.15" if accent else "-0.8"
        width = "2.3" if accent else "1.6"
        fill = "#ffd000" if accent else "rgba(255,255,255,0.58)"
        phase = ((index * 7) % 13) * 0.17
        extension = max(1.25, height * 0.13)
        ticks.append(
            f'<g transform="rotate({index * 360 / count:.12g}) translate(0 -68)">'
            f'<rect class="orb__bar{" orb__bar--accent" if accent else ""}" '
            f'x="{x}" y="{-height:.4f}" width="{width}" height="{height:.4f}" fill="{fill}">'
            f'<animate class="orb__bar-pulse-y" attributeName="y" values="{-height:.4f}; {-height - extension:.4f}; {-height:.4f}" '
            f'keyTimes="0; 0.5; 1" keySplines="0.42 0 0.58 1; 0.42 0 0.58 1" calcMode="spline" '
            f'dur="4.2s" begin="{phase:.2f}s" repeatCount="indefinite"/>'
            f'<animate class="orb__bar-pulse-height" attributeName="height" values="{height:.4f}; {height + extension:.4f}; {height:.4f}" '
            f'keyTimes="0; 0.5; 1" keySplines="0.42 0 0.58 1; 0.42 0 0.58 1" calcMode="spline" '
            f'dur="4.2s" begin="{phase:.2f}s" repeatCount="indefinite"/>'
            '</rect></g>'
        )
    return (
        '<svg class="orb" viewBox="-110 -110 220 220" aria-hidden="true" focusable="false">'
        '<defs>'
        '<radialGradient id="orb-core" cx="35%" cy="30%" r="80%">'
        '<stop offset="0" stop-color="#29292c"/>'
        '<stop offset="0.72" stop-color="#151516"/>'
        '<stop offset="1" stop-color="#09090a"/>'
        '</radialGradient>'
        '<linearGradient id="orb-sweep" x1="0" y1="-1" x2="0" y2="1">'
        '<stop offset="0" stop-color="#ffd000" stop-opacity="0"/>'
        '<stop offset="0.52" stop-color="#ffd000" stop-opacity="0.5"/>'
        '<stop offset="1" stop-color="#ffd000" stop-opacity="0"/>'
        '</linearGradient>'
        '</defs>'
        '<circle class="orb__aura" r="72" fill="none"/>'
        '<circle class="orb__core" r="62" fill="url(#orb-core)" stroke="rgba(255,255,255,0.14)"/>'
        '<g class="orb__orbit">'
        '<animateTransform class="orb__orbit-rotation" attributeName="transform" attributeType="XML" type="rotate" '
        'from="0 0 0" to="-360 0 0" dur="42s" calcMode="linear" begin="0s" restart="always" repeatCount="indefinite"/>'
        '<circle class="orb__orbit-track" r="77" fill="none"/>'
        '<path class="orb__orbit-sweep" d="M0 -77 A77 77 0 0 1 48 -60" fill="none" stroke="url(#orb-sweep)" stroke-width="2" stroke-linecap="round"/>'
        '<circle class="orb__orbit-point" cx="0" cy="-77" r="2.1"/>'
        '</g>'
        '<g class="orb__ring">'
        '<animateTransform class="orb__ring-rotation" attributeName="transform" attributeType="XML" type="rotate" '
        'from="0 0 0" to="360 0 0" dur="90s" calcMode="linear" begin="0s" restart="always" repeatCount="indefinite"/>'
        + ''.join(ticks) +
        '</g>'
        '<circle class="orb__inner-trace" r="54" fill="none"/>'
        '<circle class="orb__core-glint" cx="-19" cy="-26" r="1.6"/>'
        '</svg>'
    )


def _page(title: str, content: str) -> str:
    """Render a small standalone page using MeetFlow's dark/yellow design system."""
    title = html.escape(title)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <meta name="theme-color" content="#0a0a0b">
  <title>{title} · MeetFlow</title>
  {MEETFLOW_FAVICON_LINK}
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter+Tight:wght@500;600&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
  <style>
    :root {{ color-scheme: dark; --bg:#0a0a0b; --panel:#121213; --raised:#18181a; --line:rgba(255,255,255,.13); --text:#f2f2ef; --muted:#a0a0a0; --accent:#ffd000; --danger:#e5484d; }}
    * {{ box-sizing:border-box; }}
    html,body {{ min-height:100%; }}
    body {{ margin:0; min-height:100vh; padding:clamp(10px,1.4vw,20px); display:grid; place-items:center; overflow-x:hidden; background:var(--bg); color:var(--text); font-family:Inter,"Helvetica Neue",Arial,sans-serif; line-height:1.55; -webkit-font-smoothing:antialiased; }}
    body::before {{ content:""; position:fixed; inset:0; pointer-events:none; opacity:.42; background-image:radial-gradient(rgba(255,255,255,.055) 1px,transparent 1px); background-size:3px 3px; }}
    .frame {{ position:relative; isolation:isolate; width:100%; max-width:none; min-height:calc(100vh - 2 * clamp(10px,1.4vw,20px)); min-height:calc(100svh - 2 * clamp(10px,1.4vw,20px)); display:grid; grid-template-columns:minmax(0,1.2fr) minmax(0,1fr); border:1px solid var(--line); background:var(--bg); }}
    .art {{ position:relative; min-width:0; min-height:100%; padding:clamp(32px,3.2vw,52px); display:flex; flex-direction:column; justify-content:space-between; overflow:hidden; border-right:1px solid var(--line); }}
    .brand {{ position:relative; z-index:2; display:inline-flex; align-items:center; gap:11px; width:max-content; font-size:14px; font-weight:600; letter-spacing:-.02em; }}
    .brand-mark {{ width:15px; height:21px; border:2px solid var(--accent); display:inline-block; }}
    /* Match frontend/src/styles/layout.css + extensions.css: same orb footprint and anchor. */
    .orb {{ position:absolute; display:block; width:clamp(260px,27vw,520px); max-width:70%; height:auto; aspect-ratio:1; right:clamp(-8px,-.4vw,0px); top:clamp(38px,4.5vh,64px); overflow:visible; pointer-events:none; }}
    /* The SVG owns its transforms and pivots. CSS deliberately does not override
       the transform property on .orb__ring or .orb__orbit. */
    .orb__bar--accent {{ filter:drop-shadow(0 0 2px rgba(255,208,0,.48)); }}
    .orb__orbit-track {{ stroke:rgba(255,255,255,.11); stroke-width:.7; stroke-dasharray:1 6; }}
    .orb__orbit-sweep {{ stroke-dasharray:20 168; opacity:.58; }}
    .orb__orbit-point {{ fill:var(--accent); filter:drop-shadow(0 0 3px rgba(255,208,0,.65)); }}
    .orb__aura {{ stroke:rgba(255,208,0,.24); stroke-width:.75; stroke-dasharray:1 8; opacity:.28; }}
    .orb__inner-trace {{ stroke:rgba(255,255,255,.055); stroke-width:.7; stroke-dasharray:1 7; }}
    .orb__core-glint {{ fill:rgba(255,255,255,.66); opacity:.52; }}
    .art-copy {{ position:relative; z-index:1; width:100%; max-width:42rem; margin-top:auto; padding-top:clamp(220px,27vh,310px); }}
    .art-copy h2 {{ display:block; width:100%; max-width:none; margin:0; padding-bottom:.08em; font-family:"Inter Tight",Inter,sans-serif; font-size:clamp(54px,5.6vw,88px); font-weight:600; letter-spacing:-.055em; line-height:1.16; overflow:visible; }}
    .art-copy p {{ display:block; margin:18px 0 0; max-width:100%; color:#a0a0a0; font-family:"JetBrains Mono",monospace; font-size:10px; letter-spacing:.1em; line-height:1.6; text-transform:uppercase; }}
    .content {{ display:flex; flex-direction:column; justify-content:center; padding:clamp(28px,4vw,56px); background:var(--panel); }}
    .eyebrow {{ margin:0 0 10px; color:var(--accent); font-size:11px; font-weight:600; letter-spacing:.12em; text-transform:uppercase; }}
    h1 {{ margin:0; font-family:"Inter Tight",Inter,sans-serif; font-size:clamp(34px,4vw,48px); font-weight:600; letter-spacing:-.045em; line-height:1.08; }}
    .copy {{ margin:12px 0 0; max-width:46ch; color:var(--muted); font-size:14px; line-height:1.55; }}
    .status {{ display:inline-flex; align-items:center; gap:9px; width:max-content; margin-top:26px; padding:9px 12px; border:1px solid var(--line); color:var(--muted); font-size:12px; }}
    .status-dot {{ width:7px; height:7px; border-radius:50%; background:var(--accent); box-shadow:0 0 12px rgba(255,208,0,.42); }}
    .status.error .status-dot {{ background:var(--danger); box-shadow:0 0 12px rgba(229,72,77,.3); }}
    form {{ margin-top:28px; }}
    button,.return-link {{ display:inline-flex; align-items:center; justify-content:center; min-height:44px; padding:0 20px; border:1px solid var(--accent); background:var(--accent); color:#0a0a0b; font:600 13px Inter,sans-serif; text-decoration:none; cursor:pointer; transition:transform .18s ease,box-shadow .18s ease,background .18s ease; }}
    button:hover,.return-link:hover {{ transform:translateY(-2px); box-shadow:0 8px 24px rgba(255,208,0,.13); }}
    .return-link {{ margin-top:24px; width:max-content; background:transparent; color:var(--text); border-color:var(--line); }}
    .return-link:hover {{ border-color:var(--accent); color:var(--accent); box-shadow:none; }}
    .fine-print {{ margin:22px 0 0; color:#858585; font-size:12px; }}
    @media(max-width:900px) {{
      .frame {{ min-height:calc(100svh - 2 * clamp(10px,1.4vw,20px)); grid-template-columns:1fr; }}
      .art {{ min-height:280px; border-right:0; border-bottom:1px solid var(--line); padding:32px; }}
      .orb {{ width:clamp(190px,32vw,300px); max-width:54%; right:2%; top:16px; opacity:.72; }}
      .art-copy {{ padding-top:136px; max-width:100%; }}
      .art-copy h2 {{ font-size:clamp(46px,8vw,64px); line-height:1.16; }}
      .art-copy p {{ margin-top:12px; font-size:9px; }}
      .content {{ padding:32px 28px 40px; min-height:340px; }}
    }}
    @media(max-width:640px) {{
      .art {{ min-height:260px; padding:24px; }}
      .orb {{ width:min(46vw,210px); max-width:52%; right:2%; top:10px; opacity:.48; }}
      .art-copy {{ padding-top:118px; }}
      .art-copy h2 {{ font-size:clamp(40px,10vw,54px); }}
      .art-copy p {{ font-size:9px; letter-spacing:.06em; }}
      .content {{ padding:28px 22px 34px; }}
    }}
    @media(prefers-reduced-motion:reduce) {{ button,.return-link {{ transition:none; }} }}
  </style>
</head>
<body>
  <main class="frame">
    <section class="art" aria-label="MeetFlow">
      <div class="brand"><span class="brand-mark" aria-hidden="true"></span><span>MeetFlow</span></div>
      {_orb_svg()}
      <div class="art-copy"><h2>From talk<br>to done.</h2><p>Meetings / decisions / follow-through</p></div>
    </section>
    <section class="content">
      {content}
    </section>
  </main>
</body>
</html>"""


def confirm_page(action_url: str, token: str, app_url: str | None = None) -> str:
    """Show an explicit approval form; GET must never approve a login by itself."""
    safe_action = html.escape(action_url, quote=True)
    safe_token = html.escape(token, quote=True)
    return_url = f"{app_url.rstrip('/')}/login" if app_url else None
    return_link = (
        f'<a class="return-link" href="{html.escape(return_url, quote=True)}">Return to MeetFlow</a>'
        if return_url else ""
    )
    content = (
        '<p class="eyebrow">Account security</p>'
        '<h1>Approve this sign-in?</h1>'
        '<p class="copy">A sign-in request is waiting for your approval. Only continue if you just entered your password in MeetFlow.</p>'
        '<div class="status"><span class="status-dot" aria-hidden="true"></span>Approval required</div>'
        f'<form method="post" action="{safe_action}">'
        f'<input type="hidden" name="token" value="{safe_token}">'
        '<button type="submit">Approve sign-in <span aria-hidden="true">&nbsp; →</span></button>'
        '</form>'
        '<p class="fine-print">If you did not initiate this request, do not approve it. This link can only be used once.</p>'
        f'{return_link}'
    )
    return _page("Approve sign-in", content)


def result_page(ok: bool, message: str, app_url: str | None = None) -> str:
    title = "Login approved" if ok else "Could not approve"
    safe_message = html.escape(message)
    return_url = f"{app_url.rstrip('/')}/login" if app_url else None
    return_link = (
        f'<a class="return-link" href="{html.escape(return_url, quote=True)}">Return to MeetFlow</a>'
        if return_url else ""
    )
    status_text = "Approval complete" if ok else "Approval link unavailable"
    content = (
        f'<p class="eyebrow">Account security</p>'
        f'<h1>{html.escape(title)}</h1>'
        f'<p class="copy">{safe_message}</p>'
        f'<div class="status {"success" if ok else "error"}"><span class="status-dot" aria-hidden="true"></span>{status_text}</div>'
        f'{return_link}'
        '<p class="fine-print">You can safely close this tab after returning to MeetFlow.</p>'
    )
    return _page(title, content)
