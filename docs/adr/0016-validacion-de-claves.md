# ADR 0016 — Validación de claves de fuentes y aviso al activar paquetes

- **Estado:** aceptada (23/12/2026, F6b-2). Decisión de Claude; revisable.
- **Contexto:** F6b-2 añade una veintena de fuentes con clave. PLAN R5 descarta automatizar el alta con un navegador
  (CAPTCHA, correo, términos que solo acepta el usuario) y propone un asistente que abra la página de la clave, la
  pida con entrada oculta y la valide. Validar ejecutando el `test_call` gasta cuota y depende de una entidad de
  ejemplo; y varias fuentes (FOFA, ZoomEye, abuse.ch, OTX) tienen condiciones que el administrador debe aceptar al
  activarlas.
- **Decisión:**
  1. Cada fuente con clave declara en su manifiesto `key_url` (dónde se consigue) y `key_check` (método, URL https del
     host de la fuente, dónde va la clave, estados de «válida» y «rechazada», error en el JSON y si gasta cuota). El
     API hace la comprobación por `SafeClient`, con plazo de 10 s, y devuelve solo `valid`, `rejected`, `quota`,
     `unreachable` o `unknown`. Ni la clave ni el cuerpo de la respuesta salen en la respuesta, los logs ni la
     auditoría.
  2. Un paquete de `plugins/` con `enabled_by_default: false` y `disclaimer` se activa solo con `accept_terms: true`;
     la aceptación se audita con el hash del texto.
- **Alternativas descartadas:** validar con `test_call` (gasta cuota, falsos negativos si la entidad de ejemplo no
  existe en la fuente); automatizar el alta con navegador (frágil y prohibido: el agente no crea cuentas ni acepta
  términos); un aviso por transform solamente (lo acepta cada analista, no quien decide activar la fuente).
- **Consecuencias:** el esquema del manifiesto crece (campos opcionales, compatibles con los paquetes existentes); el
  verificador comprueba que `key_check.url` es https y su host es el de la fuente; la URL nunca la elige el navegador.
