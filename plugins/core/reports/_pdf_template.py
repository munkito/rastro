"""Plantilla HTML y CSS del informe PDF. Jinja2 con autoescape: ningún valor se interpreta.

Los datos del usuario (caso, marca, pie) van como texto en elementos «running» del margen, nunca
dentro de CSS. Colores y tipografía, de DESIGN_SYSTEM.md (tema claro, para imprimir).
"""

CSS = """
@page {
  size: A4; margin: 22mm 16mm 20mm 16mm;
  @top-center { content: element(mark); }
  @bottom-left { content: element(footer); }
  @bottom-right { font-size: 8pt; color: #5f6368; }
}
@page :first { @top-center { content: element(mark); } }
html { font-family: "Inter", "DejaVu Sans", sans-serif; font-size: 9.5pt; color: #1b1f24; }
.mark { position: running(mark); font-size: 8pt; font-weight: 700; letter-spacing: .08em;
        color: #b42318; text-align: center; }
.footer { position: running(footer); font-size: 8pt; color: #5f6368; }
h1 { font-size: 20pt; margin: 0 0 4mm; }
h2 { font-size: 13pt; margin: 8mm 0 3mm; border-bottom: 1px solid #d0d7de; padding-bottom: 1mm;
     break-after: avoid; }
h3 { font-size: 10.5pt; margin: 5mm 0 2mm; break-after: avoid; }
.cover { break-after: page; }
dl { display: grid; grid-template-columns: 38mm auto; gap: 2mm 4mm; margin: 6mm 0; }
dt { color: #5f6368; } dd { margin: 0; }
table { width: 100%; border-collapse: collapse; margin: 2mm 0 4mm; table-layout: fixed; }
th, td { border: 1px solid #d0d7de; padding: 1.2mm 1.6mm; text-align: left; vertical-align: top;
         overflow-wrap: anywhere; }
th { background: #f3f5f7; font-weight: 600; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
.mono { font-family: "DejaVu Sans Mono", monospace; font-size: 7.5pt; }
.figure { text-align: center; margin: 4mm 0; }
.figure img { max-width: 100%; max-height: 200mm; }
.muted { color: #5f6368; }
"""

HTML = """<!DOCTYPE html>
<html lang="{{ lang }}"><head><meta charset="utf-8"><title>{{ c.title }}</title>
<style>{{ css|safe }}
@page { @bottom-right { content: "{{ t.page }} " counter(page) " / " counter(pages); } }</style>
</head><body>
<div class="mark">{{ c.mark }}</div>
<div class="footer">{{ c.footer }}</div>
<section class="cover">
  <h1>{{ c.title }}</h1>
  <dl>{% for k, v in c.cover %}<dt>{{ k }}</dt><dd>{{ v }}</dd>{% endfor %}</dl>
  <h2>{{ t.summary }}</h2>
  <p>{{ t.entities }}: {{ c.n_entities }} · {{ t.links }}: {{ c.n_links }}</p>
  <table><thead><tr><th>{{ t.type }}</th><th style="width:25mm">{{ t.count }}</th></tr></thead>
  <tbody>{% for name, n in c.summary %}<tr><td>{{ name }}</td><td>{{ n }}</td></tr>
  {% endfor %}</tbody></table>
</section>
{% if image %}<h2>{{ t.image }}</h2>
<div class="figure"><img src="{{ image }}" alt="{{ t.image }}"></div>{% endif %}
<h2>{{ t.table }}</h2>
{% for g in c.groups %}<h3>{{ g.name }} ({{ g.rows|length }})</h3>
<table><thead><tr><th style="width:32%">{{ t.value }}</th><th>{{ t.properties }}</th>
{% if g.show_weight %}<th style="width:12mm">{{ t.weight }}</th>{% endif %}
<th style="width:18mm">{{ t.bookmark }}</th></tr></thead>
<tbody>{% for r in g.rows %}<tr><td>{{ r.value }}</td><td>{{ r.properties }}</td>
{% if g.show_weight %}<td>{{ r.weight }}</td>{% endif %}
<td>{{ r.bookmark }}</td></tr>{% endfor %}</tbody></table>
{% else %}<p class="muted">{{ t.none }}</p>{% endfor %}
<h2>{{ t.notes }}</h2>
{% if c.notes %}<table><thead><tr><th style="width:32%">{{ t.entity }}</th><th>{{ t.note }}</th>
</tr></thead><tbody>{% for v, n in c.notes %}<tr><td>{{ v }}</td><td>{{ n }}</td></tr>
{% endfor %}</tbody></table>{% else %}<p class="muted">{{ t.none }}</p>{% endif %}
<h2>{{ t.bookmarks }}</h2>
{% if c.bookmarks %}<table><thead><tr><th style="width:32%">{{ t.entity }}</th>
<th>{{ t.bookmark }}</th></tr></thead><tbody>{% for v, b in c.bookmarks %}<tr><td>{{ v }}</td>
<td>{{ b }}</td></tr>{% endfor %}</tbody></table>{% else %}<p class="muted">{{ t.none }}</p>
{% endif %}
<h2>{{ t.provenance }}</h2>
<p class="muted">{{ t.provenance_intro }}</p>
{% if c.provenance %}<table><thead><tr><th style="width:24%">{{ t.entity }}</th>
<th style="width:34%">{{ t.source }} · {{ t.transform }} · {{ t.when }} · {{ t.who }}</th>
<th>{{ t.url }} · {{ t.sha256 }}</th></tr></thead><tbody>{% for p in c.provenance %}<tr>
<td>{{ p.entity }}</td><td>{{ p.source }}<br>{{ p.transform }}<br>{{ p.when }}<br>{{ p.who }}</td>
<td class="mono">{{ p.url }}<br>{{ p.sha256 }}</td></tr>{% endfor %}</tbody></table>
{% else %}<p class="muted">{{ t.none }}</p>{% endif %}
{% if c.attributions %}<h2>{{ t.attributions }}</h2>
<table><thead><tr><th style="width:30%">{{ t.source }}</th><th>{{ t.attribution }}</th></tr>
</thead><tbody>{% for s, a in c.attributions %}<tr><td>{{ s }}</td><td>{{ a }}</td></tr>
{% endfor %}</tbody></table>{% endif %}
</body></html>
"""
