# mpai-publicaciones
## Token de Instagram: renovación automática

El token de Instagram (`IG_TOKEN`) caduca a los 60 días. El flujo **Renovar token de
Instagram** (`renovar-token-ig.yml`, cada lunes) lo renueva con la llamada oficial de Meta
[`refresh_access_token`](https://developers.facebook.com/docs/instagram-platform/reference/refresh_access_token)
y guarda el nuevo en el secreto `IG_TOKEN`. Cada renovación da 60 días desde ese momento.

Condiciones de Meta: el token debe tener al menos 24 horas y **no haber caducado**. Si
caduca, no se puede renovar y hay que generar otro a mano y pegarlo en `IG_TOKEN`.

Si el flujo falla, GitHub te manda un correo. Con la renovación semanal hay unas 7 semanas
de margen antes de que el token caduque de verdad.

### Puesta en marcha (una sola vez)

El token interno de GitHub Actions no puede escribir secretos, así que hace falta un token
personal de GitHub:

1. GitHub → tu foto → **Settings** → **Developer settings** → **Personal access tokens** →
   **Fine-grained tokens** → **Generate new token**.
2. *Repository access*: **Only select repositories** → `mpAI-Publicaciones`.
3. *Permissions* → *Repository permissions* → **Secrets: Read and write**. Nada más.
4. Elige la caducidad y apúntala: cuando caduque, la renovación fallará y te llegará el correo.
5. En el repositorio: **Settings** → **Secrets and variables** → **Actions** →
   **New repository secret**, nombre `GH_PAT_SECRETOS`, valor el token del paso anterior.
6. Pestaña **Actions** → **Renovar token de Instagram** → **Run workflow**. Debe terminar en
   verde diciendo cuántos días le quedan al token.

## Estadísticas de Instagram

El flujo **Estadísticas de Instagram** (`estadisticas-ig.yml`, cada lunes, o a mano) lanza
`estadisticas.py` y guarda en `estadisticas/` un informe `AAAA-MM-DD.md` (legible) y el
`AAAA-MM-DD.json` en bruto:

- **Cuenta, últimos 7 días**: alcance, visualizaciones, cuentas que interactuaron,
  interacciones, me gusta, comentarios, guardados, compartidos, respuestas, toques en
  enlaces del perfil, seguir/dejar de seguir y seguidores totales.
- **Cada pieza de los últimos 30 días**: visualizaciones, alcance, me gusta, comentarios,
  guardados, compartidos e interacciones; los carruseles añaden visitas al perfil y
  seguidores ganados, y los reels el tiempo medio de visualización y la tasa de salto.
  Cada pieza aparece con su número y tema, sacados de `registro.json` y `registro-reels.json`.

Límites de Meta ([cuenta](https://developers.facebook.com/docs/instagram-platform/api-reference/instagram-user/insights),
[piezas](https://developers.facebook.com/docs/instagram-platform/reference/instagram-media/insights)):
los datos pueden tardar hasta 48 h; si no hay dato la API devuelve vacío («—» en el
informe), no 0; `impressions` ya no existe para piezas nuevas; la demografía de
seguidores no sale con menos de 100 seguidores.

**Permiso necesario**: el token tiene que llevar `instagram_business_manage_insights`
además de `instagram_business_basic`. Para comprobarlo, lanza el flujo a mano: si falla
con un error de permisos, añade ese permiso en la app de Meta, genera un token nuevo y
pégalo en `IG_TOKEN` (una sola vez; después lo mantiene vivo la renovación semanal).
